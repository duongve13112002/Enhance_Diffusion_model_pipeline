"""R3-ADD-EDITOR-PLACED (decisions 289a, 291a, 295): automatic exits of an editor-placed ADD.

Requirements: R-193, R-050 (no false pass), R-205. Pre-mortem rows 1.5 and 1.6. The route
returns a result of the real pipeline run in test_editor_placed_pipeline (labelled editor,
visual and judge doubles); the stored authorization is the coordinator suite's test-only
stand-in. None of this is live editor or VLM evidence.
"""

from __future__ import annotations

import json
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
    technical_failure,
)

from image_correction.candidate_coordinator import (
    COUNT_BASIS_VERIFIER_STATUS,
    COUNT_ROUTE_NONE,
    CandidateCoordinator,
    CandidateCoordinatorError,
    CandidateExecutionContext,
)
from image_correction.correction_jobs import CorrectionArtifactKind, CorrectionJobState
from image_correction.correction_pipeline import CorrectionPipelineResult, PipelineStatus
from image_correction.deterministic_composite import EDITOR_PLACED_ROUTE_MASK_BOUND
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
    project_tmp: Path,
    job_id: str,
    result: CorrectionPipelineResult,
    *,
    automatic: bool = True,
    editor_placed_count: str = "verifier_status",
) -> tuple[Any, Any]:
    """Decision 291a semantics by default (``verifier_status``, decision 317(1)); the
    ``qualified_route`` default of every committed profile is exercised explicitly."""

    store = job_store(project_tmp)
    job = queue_candidate(
        store,
        job_id,
        SERVICE,
        authorization_payload=add_authorization,
        candidate_review_mode="automatic" if automatic else None,
    )

    def execute(ctx: CandidateExecutionContext) -> CorrectionPipelineResult:
        return _with_job(result, ctx.job_id)

    coordinator = CandidateCoordinator(
        store=store,
        # A mask-free route: the only kind that may run an editor-placed plan (289a).
        routes=(route(SERVICE, execute, lambda: None, mask_free=True),),
        settings=(
            automatic_settings(SERVICE, editor_placed_count=editor_placed_count)
            if automatic
            else settings(SERVICE)
        ),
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
    record = disposition(store, final.job_id)
    assert record["passed_automated_checks"] is True
    assert COUNT_BASIS_VERIFIER_STATUS in record["reason_codes"]


@pytest.mark.asyncio
@pytest.mark.parametrize("policy", ["unverified", "visual"])
async def test_qualified_route_never_passes_an_unattested_editor_placed_count(
    project_tmp: Path, policy: str
) -> None:
    # Pre-mortem flaw 2, decisions 317(1), 320(4): under the committed qualified_route a
    # visual pass without the route's attestation ends at G17 (no route is bound here);
    # an unverified result keeps its own G38 exit and is never passed either way.
    store, final = await run(
        project_tmp,
        f"ep-qualified-{policy}",
        editor_placed_result(policy),
        editor_placed_count="qualified_route",
    )
    assert final.state is CorrectionJobState.COMPLETED_UNVERIFIED
    record = disposition(store, final.job_id)
    assert record["passed_automated_checks"] is False
    if policy == "visual":
        assert record["gate_id"] == "G17"
        assert final.reason_code == "placement_final_count_required"
        assert COUNT_ROUTE_NONE in record["reason_codes"]
    else:
        assert record["gate_id"] == "G38"
        assert final.reason_code == EDITOR_PLACED_UNVERIFIED_REASON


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


@pytest.mark.asyncio
async def test_a_placement_job_keeps_g17_for_a_stamped_editor_placed_result(
    project_tmp: Path,
) -> None:
    # The G17 bypass is for a non-placement job only: a job holding an AUTOMATIC_PLACEMENT
    # artifact (or an F4 child) keeps its hand count even with a stamped visual pass.
    result = editor_placed_result("visual")
    store = job_store(project_tmp)
    job = queue_candidate(
        store,
        "ep-placement",
        SERVICE,
        authorization_payload=add_authorization,
        candidate_review_mode="automatic",
    )
    store.add_artifact(
        job.job_id, CorrectionArtifactKind.AUTOMATIC_PLACEMENT, "application/json", b"{}"
    )

    def execute(ctx: CandidateExecutionContext) -> CorrectionPipelineResult:
        return _with_job(result, ctx.job_id)

    coordinator = CandidateCoordinator(
        store=store,
        routes=(route(SERVICE, execute, lambda: None, mask_free=True),),
        settings=automatic_settings(SERVICE),
    )
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert final.state is CorrectionJobState.COMPLETED_UNVERIFIED
    assert final.reason_code == "placement_final_count_required"
    assert disposition(store, final.job_id)["gate_id"] == "G17"


# F1 (attempt 2): the coordinator skips a mask-bound route with the operator's predicate.
# Tokens: "bound" is a mask-bound route (never called, never authorized by the operator
# mint); "fail" and "pass" are mask-free routes returning a technical failure or the
# editor-placed visual pass.
CHAINS = [
    (("bound", "pass"), ["route1"], [0], "pass"),
    (("fail", "bound"), ["route0"], [1], "exhausted"),
    (("bound", "fail", "pass"), ["route1", "route2"], [0], "pass"),
    (("fail", "bound", "pass"), ["route0", "route2"], [1], "pass"),
    (("fail", "pass", "bound"), ["route0", "route1"], [], "pass"),
    (("fail", "fail", "bound"), ["route0", "route1"], [2], "exhausted"),
    (("bound",), [], [0], "refused"),
    (("bound", "bound"), [], [0, 1], "refused"),
    (("bound", "bound", "bound"), [], [0, 1, 2], "refused"),
]


def skip_summaries(store: Any, job_id: str) -> dict[int, dict[str, Any]]:
    return {
        item.ordinal: json.loads(store.read_artifact(item.result_artifact_id))
        for item in store.candidates_for_job(job_id)
        if item.reason_codes == ("candidate_route_unsupported",)
    }


@pytest.mark.asyncio
@pytest.mark.parametrize(("tokens", "expected_calls", "skipped", "end"), CHAINS)
async def test_the_coordinator_skips_mask_bound_routes_of_an_editor_placed_chain(
    project_tmp: Path,
    tokens: tuple[str, ...],
    expected_calls: list[str],
    skipped: list[int],
    end: str,
) -> None:
    passed = editor_placed_result("visual")
    names = [f"route{index}" for index in range(len(tokens))]
    calls: list[str] = []

    def execute(ctx: CandidateExecutionContext) -> CorrectionPipelineResult:
        calls.append(ctx.service_id)
        if tokens[names.index(ctx.service_id)] == "fail":
            return technical_failure(ctx.job_id, ctx.capability_id)
        return _with_job(passed, ctx.job_id)

    free = [name for name, token in zip(names, tokens, strict=True) if token != "bound"]
    store = job_store(project_tmp)
    job_id = "ep-chain-" + "-".join(tokens)
    # As the operator mints: only mask-free routes hold an authorization. With none, the
    # stand-in authorizes every route so the coordinator's own refusal is exercised.
    job = queue_candidate(
        store,
        job_id,
        *(free or names),
        authorization_payload=add_authorization,
        candidate_review_mode="automatic",
    )
    coordinator = CandidateCoordinator(
        store=store,
        routes=tuple(
            route(name, execute, lambda: None, mask_free=token != "bound")
            for name, token in zip(names, tokens, strict=True)
        ),
        # Route skipping is under test; the count follows decision 291a (verifier_status).
        settings=automatic_settings(*names, editor_placed_count="verifier_status"),
    )
    first = names.index(free[0]) if free else None
    assert coordinator.first_eligible_route_index(job_id, start=0) == first
    for index, name in enumerate(names):
        authorize = {
            "candidate_index": 0,
            "service_id": name,
            "capability_id": f"{name}-capability",
            "authorization_id": f"auth-{job_id}-{name}",
        }
        if index == first:
            coordinator.require_current_route_authorization(job_id, **authorize)
            continue
        message = "current candidate route" if free else "no candidate route can serve"
        with pytest.raises(CandidateCoordinatorError, match=message):
            coordinator.require_current_route_authorization(job_id, **authorize)

    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)

    assert calls == expected_calls
    summaries = skip_summaries(store, job_id)
    assert sorted(summaries) == skipped
    for ordinal, summary in summaries.items():
        assert tokens[ordinal] == "bound"
        assert summary["editor_logical_calls"] == 0 == summary["editor_transport_attempts"]
        assert summary["route_ineligibility"] == {
            "refusal": EDITOR_PLACED_ROUTE_MASK_BOUND,
            "preservation_mode": None,
            "global_edit": False,
            "preservation_strategy": "native_only",
            "supports_pixel_exact": False,
            "editor_placed": True,
            "mask_free": False,
        }
    record = disposition(store, job_id)
    if end == "pass":
        assert final.state is CorrectionJobState.COMPLETED
        assert final.reason_code == "candidate_accepted_automatically"
    elif end == "exhausted":
        # An earlier real attempt exists, so the trailing skip ends G25, not G34.
        assert final.reason_code == "candidate_routes_exhausted"
        assert record["gate_id"] == "G25"
    else:
        # G34 names the same refusal the operator mint gives an all-mask-bound chain.
        assert final.state is CorrectionJobState.FAILED
        assert final.reason_code == EDITOR_PLACED_ROUTE_MASK_BOUND
        assert record["gate_id"] == "G34"
        assert record["delivered_candidate"] is None


@pytest.mark.asyncio
async def test_a_box_plan_never_skips_a_mask_bound_route(project_tmp: Path) -> None:
    # Contrast: the mask fact decides nothing for a box plan, so route 0 runs.
    store = job_store(project_tmp)
    job = queue_candidate(store, "ep-box-chain", "route0", "route1")
    calls: list[str] = []

    def execute(ctx: CandidateExecutionContext) -> CorrectionPipelineResult:
        calls.append(ctx.service_id)
        return passed_result(ctx.job_id)

    coordinator = CandidateCoordinator(
        store=store,
        routes=(
            route("route0", execute, lambda: None),
            route("route1", execute, lambda: None, mask_free=True),
        ),
        settings=settings("route0", "route1"),
    )
    assert coordinator.first_eligible_route_index(job.job_id, start=0) == 0
    await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert calls == ["route0"]
    assert skip_summaries(store, job.job_id) == {}
