"""R3-AUTO-MODE: the runtime and dispatcher run an automatic job end to end without a person.

Requirements: R-070 (no human step), R-072, R-074 (every gate has an automatic outcome),
and PM rules 2, 3 and 6 (the runtime mints its own authorization; a pre-candidate refusal
is terminal; an ambiguous outcome is never re-dispatched).
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from test_automatic_mode import disposition, visited_states
from test_candidate_coordinator import passed_result
from test_correction_gate import ScriptedAuditor
from test_correction_jobs_api import (
    metadata,
    register_route_authorization,
    reviewed_dispatcher,
)
from test_correction_runtime import (
    candidate_settings,
    composed_runtime,
    gate_invocation,
    png_bytes,
    request,
)

import image_correction.correction_jobs as jobs_module
from image_correction.automatic_review import AutomaticAuthorizationResult, AutomaticRefusal
from image_correction.candidate_coordinator import (
    CandidateCoordinator,
    CandidateReviewMode,
    CandidateRoute,
)
from image_correction.correction_gate import PreEditorStatus
from image_correction.correction_jobs import CorrectionArtifactKind, CorrectionJobState
from image_correction.correction_jobs_api import CorrectionJobSubmissionEnvelope
from image_correction.correction_runtime import CorrectionRuntimeError
from image_correction.deterministic_composite import PreservationStrategyName

LATER_HUMAN = {"needs_review", "awaiting_route_authorization", "awaiting_candidate_review"}


def automatic_runtime(
    project_tmp: Path,
    calls: list[str],
    *,
    authorizer: Any = "mint",
    auditor: ScriptedAuditor | None = None,
    execute: Any = None,
):
    """A composed runtime whose jobs freeze as automatic; ``execute`` is a labelled double."""

    runtime = composed_runtime(project_tmp, auditor=auditor)
    runtime._candidates = CandidateCoordinator(
        store=runtime.store,
        routes=(
            CandidateRoute(
                service_id="sdxl",
                capability_id="sdxl-capability",
                production_eligible=True,
                evaluation_only=False,
                resource_domain="test-editor-domain",
                preservation_strategy=PreservationStrategyName.NATIVE_ONLY,
                supports=lambda _job_id: True,
                execute=execute
                or (
                    lambda context: (
                        calls.append(context.authorization_id) or passed_result(context.job_id)
                    )
                ),
                cancel_and_cleanup=lambda _job_id: None,
            ),
        ),
        settings=replace(
            candidate_settings(),
            review_mode=CandidateReviewMode.AUTOMATIC,
            automatic_global_pass="completed_unverified_only",
        ),
    )
    if authorizer == "mint":

        def mint(job):  # type: ignore[no-untyped-def]
            record = register_route_authorization(runtime, job.job_id)
            assert record.expires_at is not None
            return AutomaticAuthorizationResult(
                authorization_ids=(record.authorization_id,),
                service_ids=("sdxl",),
                capability_ids=("sdxl-capability",),
                scope_expires_at=record.expires_at.isoformat(),
                protected_evidence="deployment_attests_no_masks",
                config_sha256=record.config_sha256,
            )

        authorizer = mint
    runtime._automatic_authorizer = authorizer
    return runtime


async def run_to_end(runtime, project_tmp: Path, job_id: str):
    dispatcher = reviewed_dispatcher(runtime, project_tmp)
    source = png_bytes()
    envelope = CorrectionJobSubmissionEnvelope.model_validate_json(metadata(source, job_id))
    try:
        await dispatcher.submit(envelope, source, "actor-1")
        deadline = time.monotonic() + 15.0
        while time.monotonic() < deadline:
            job = runtime.store.get_job(job_id)
            if job is not None and job.state.is_terminal:
                return job
            await asyncio.sleep(0.01)
        raise AssertionError("automatic job did not reach a terminal state")
    finally:
        await dispatcher.close()


@pytest.mark.asyncio
async def test_automatic_job_plans_authorizes_and_completes_without_a_person(
    project_tmp: Path,
) -> None:
    calls: list[str] = []
    runtime = automatic_runtime(project_tmp, calls)
    final = await run_to_end(runtime, project_tmp, "auto-e2e")
    assert final.state is CorrectionJobState.COMPLETED
    assert final.reason_code == "candidate_accepted_automatically"
    assert calls == ["route-authorization-auto-e2e"]
    assert not LATER_HUMAN & set(visited_states(runtime.store, "auto-e2e"))
    reviewed = [
        item
        for item in runtime.store.artifacts_for_job("auto-e2e")
        if item.kind is CorrectionArtifactKind.REVIEWED_PLAN
    ]
    assert len(reviewed) == 1
    stored = json.loads(runtime.store.read_artifact(reviewed[0].artifact_id))
    assert stored["automatic"]["authorized_by"] == "automatic-mode"
    assert [item["service_id"] for item in stored["automatic"]["routes"]] == ["sdxl"]
    assert disposition(runtime.store, "auto-e2e")["passed_automated_checks"] is True


@pytest.mark.asyncio
async def test_automatic_job_without_an_authorizer_fails_before_any_candidate(
    project_tmp: Path,
) -> None:
    calls: list[str] = []
    runtime = automatic_runtime(project_tmp, calls, authorizer=None)
    final = await run_to_end(runtime, project_tmp, "auto-no-authorizer")
    assert final.state is CorrectionJobState.FAILED
    assert final.reason_code == "automatic_authorizer_unavailable"
    assert calls == []
    assert disposition(runtime.store, "auto-no-authorizer")["gate_id"] == "G35"


@pytest.mark.parametrize(
    ("gate", "reason"),
    [
        ("G28", "automatic_protected_evidence_unattested"),
        ("G29", "automatic_plural_approval_unavailable"),
        ("G30", "automatic_sam_selection_ambiguous"),
        ("G31", "automatic_placement_attestation_unavailable"),
        ("G32", "automatic_relation_approval_unavailable"),
        ("G34", "global_edit_not_permitted"),
        ("G36", "automatic_authorization_refused"),
    ],
)
@pytest.mark.asyncio
async def test_pre_candidate_refusal_ends_failed_with_its_gate_reason(
    project_tmp: Path, gate: str, reason: str
) -> None:
    """D-A2: a gate before any candidate is a terminal non-success, never unverified."""

    def refuse(_job: object) -> AutomaticAuthorizationResult:
        raise AutomaticRefusal(gate, reason)

    calls: list[str] = []
    runtime = automatic_runtime(project_tmp, calls, authorizer=refuse)
    final = await run_to_end(runtime, project_tmp, f"auto-refuse-{gate}")
    assert final.state is CorrectionJobState.FAILED
    assert final.reason_code == reason
    assert calls == []
    record = disposition(runtime.store, final.job_id)
    assert record["gate_id"] == gate and record["passed_automated_checks"] is False
    assert not LATER_HUMAN & set(visited_states(runtime.store, final.job_id))


@pytest.mark.asyncio
async def test_unexpected_authorizer_error_is_terminal_and_logs_only_the_class(
    project_tmp: Path, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(_job: object) -> AutomaticAuthorizationResult:
        raise RuntimeError("secret-looking-detail /private/path")

    calls: list[str] = []
    runtime = automatic_runtime(project_tmp, calls, authorizer=broken)
    with caplog.at_level(logging.ERROR):
        final = await run_to_end(runtime, project_tmp, "auto-broken-authorizer")
    assert final.state is CorrectionJobState.FAILED
    assert final.reason_code == "automatic_authorization_refused"
    assert calls == []
    assert "secret-looking-detail" not in caplog.text and "/private/path" not in caplog.text
    assert any(getattr(item, "exception_class", None) == "RuntimeError" for item in caplog.records)


@pytest.mark.asyncio
async def test_ambiguous_editor_failure_is_never_redispatched(project_tmp: Path) -> None:
    """Rule 6: a crash after dispatch settles the job; it is never retried."""

    calls: list[str] = []

    def crash(context):  # type: ignore[no-untyped-def]
        calls.append(context.authorization_id)
        raise RuntimeError("labelled injected editor crash")

    runtime = automatic_runtime(project_tmp, calls, execute=crash)
    final = await run_to_end(runtime, project_tmp, "auto-crash")
    assert final.state is CorrectionJobState.FAILED
    assert final.reason_code == "candidate_outcome_ambiguous"
    assert calls == ["route-authorization-auto-crash"]
    assert not LATER_HUMAN & set(visited_states(runtime.store, "auto-crash"))


@pytest.mark.asyncio
async def test_planner_review_stop_fails_terminally(project_tmp: Path) -> None:
    """G01: a planner that cannot produce a plan ends failed, not in needs_review."""

    calls: list[str] = []
    runtime = automatic_runtime(project_tmp, calls, auditor=ScriptedAuditor(mode="fail"))
    final = await run_to_end(runtime, project_tmp, "auto-planner-stop")
    assert final.state is CorrectionJobState.FAILED
    assert final.reason_code == "planning_requires_review"
    assert calls == []
    assert disposition(runtime.store, "auto-planner-stop")["gate_id"] == "G01"


@pytest.mark.asyncio
async def test_add_parent_fails_with_the_placement_reason(project_tmp: Path) -> None:
    """G02/R-163: an ADD parent needs a human placement attestation that is never minted."""

    calls: list[str] = []
    runtime = automatic_runtime(project_tmp, calls)
    source = png_bytes()
    submission = runtime.submit(
        request(source),
        actor_id="actor-1",
        source_bytes=source,
        source_media_type="image/png",
        reference_bundle=None,
        idempotency_key="add-parent",
        evaluated_at=datetime.now(UTC),
    )
    runtime.store.transition(
        submission.job.job_id,
        CorrectionJobState.PLANNING,
        expected_etag=submission.job.etag,
    )
    outcome = SimpleNamespace(
        status=PreEditorStatus.NEEDS_REVIEW,
        placement_proposal=object(),
        review_bundle=None,
        reason_codes=(),
        clarification=None,
    )
    settled = runtime._settle_planning_outcome(
        submission.job.job_id,
        outcome,  # type: ignore[arg-type]
        generation_leg=False,
    )
    assert settled.state is CorrectionJobState.FAILED
    assert settled.reason_code == "placement_attestation_unavailable_automatic"
    await runtime.close()


@pytest.mark.parametrize("state", ["planning", "running", "waiting"])
@pytest.mark.asyncio
async def test_background_failure_settles_without_a_human_state(
    project_tmp: Path, state: str
) -> None:
    calls: list[str] = []
    runtime = automatic_runtime(project_tmp, calls)
    source = png_bytes()
    submission = runtime.submit(
        request(source),
        actor_id="actor-1",
        source_bytes=source,
        source_media_type="image/png",
        reference_bundle=None,
        idempotency_key=f"background-{state}",
        evaluated_at=datetime.now(UTC),
    )
    job = runtime.store.transition(
        submission.job.job_id, CorrectionJobState.PLANNING, expected_etag=submission.job.etag
    )
    if state != "planning":
        job = runtime.store.transition(
            job.job_id, CorrectionJobState.AWAITING_PLAN_REVIEW, expected_etag=job.etag
        )
    if state == "running":
        job = runtime.store.transition(
            job.job_id, CorrectionJobState.CANDIDATE_QUEUED, expected_etag=job.etag
        )
        job = runtime.store.transition(
            job.job_id, CorrectionJobState.CANDIDATE_RUNNING, expected_etag=job.etag
        )
    settled = runtime.record_background_failure(job.job_id)
    assert settled is not None and settled.state is CorrectionJobState.FAILED
    assert settled.reason_code == (
        "background_task_failed" if state == "waiting" else "background_outcome_ambiguous"
    )
    interrupted = runtime.record_interrupt_failure(job.job_id)
    assert interrupted is not None and interrupted.state is CorrectionJobState.FAILED
    await runtime.close()


@pytest.mark.asyncio
async def test_non_automatic_job_cannot_use_the_automatic_authorizer(project_tmp: Path) -> None:
    runtime = composed_runtime(project_tmp)
    source = png_bytes()
    submission = runtime.submit(
        request(source),
        actor_id="actor-1",
        source_bytes=source,
        source_media_type="image/png",
        reference_bundle=None,
        idempotency_key="human-job",
        evaluated_at=datetime.now(UTC),
    )
    with pytest.raises(CorrectionRuntimeError, match="only an automatic job"):
        runtime.authorize_automatically(submission.job.job_id)
    await runtime.close()


@pytest.mark.asyncio
async def test_restart_recovers_an_automatic_job_resting_at_plan_review(
    project_tmp: Path,
) -> None:
    """A restart never leaves an automatic job waiting: it mints and completes."""

    calls: list[str] = []
    runtime = automatic_runtime(project_tmp, calls)
    source = png_bytes()
    correction_request = request(source).model_copy(
        update={"request_id": "auto-rest", "output_dir": "runs/auto-rest"}
    )
    submission = runtime.submit(
        correction_request,
        actor_id="actor-1",
        source_bytes=source,
        source_media_type="image/png",
        reference_bundle=None,
        idempotency_key="submit-auto-rest",
        evaluated_at=datetime.now(UTC),
    )
    planned, outcome = await runtime.execute_planning(
        submission, gate_invocation(project_tmp, correction_request, source)
    )
    assert planned.state is CorrectionJobState.AWAITING_PLAN_REVIEW and outcome is not None
    dispatcher = reviewed_dispatcher(runtime, project_tmp)
    try:
        await dispatcher.recover()
        deadline = time.monotonic() + 15.0
        while time.monotonic() < deadline:
            final = runtime.store.get_job("auto-rest")
            assert final is not None
            if final.state.is_terminal:
                break
            await asyncio.sleep(0.01)
        else:
            raise AssertionError("recovered automatic job did not finish")
        assert final.state is CorrectionJobState.COMPLETED
        assert calls == ["route-authorization-auto-rest"]
    finally:
        await dispatcher.close()


@pytest.mark.parametrize("with_candidate", [False, True])
@pytest.mark.asyncio
async def test_restart_settles_a_legacy_candidate_pause_of_an_automatic_job(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, with_candidate: bool
) -> None:
    """G26: an automatic job left at candidate review by an older binary is settled."""

    from test_automatic_mode import add_candidate

    calls: list[str] = []
    runtime = automatic_runtime(project_tmp, calls)
    source = png_bytes()
    submission = runtime.submit(
        request(source),
        actor_id="actor-1",
        source_bytes=source,
        source_media_type="image/png",
        reference_bundle=None,
        idempotency_key=f"legacy-pause-{with_candidate}",
        evaluated_at=datetime.now(UTC),
    )
    job = submission.job
    for state in (
        CorrectionJobState.PLANNING,
        CorrectionJobState.AWAITING_PLAN_REVIEW,
        CorrectionJobState.CANDIDATE_QUEUED,
        CorrectionJobState.CANDIDATE_RUNNING,
    ):
        job = runtime.store.transition(job.job_id, state, expected_etag=job.etag)
    if with_candidate:
        add_candidate(runtime.store, job.job_id, 0)
    # Labelled legacy simulation: lift the store guard only to build the old resting row.
    monkeypatch.setattr(jobs_module, "_AUTOMATIC_FORBIDDEN_TARGETS", frozenset())
    resting = runtime.store.transition(
        job.job_id,
        CorrectionJobState.AWAITING_CANDIDATE_REVIEW,
        expected_etag=job.etag,
        reason_code="candidate_review_required",
    )
    monkeypatch.undo()
    assert [item.job_id for item in runtime.store.automatic_resting_jobs()] == [resting.job_id]
    settled = runtime.settle_resting_automatic(resting)
    assert settled.state is (
        CorrectionJobState.COMPLETED_UNVERIFIED if with_candidate else CorrectionJobState.FAILED
    )
    assert settled.reason_code == "candidate_review_required"
    assert disposition(runtime.store, resting.job_id)["gate_id"] == "G26"
    await runtime.close()
