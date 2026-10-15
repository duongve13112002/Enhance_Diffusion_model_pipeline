"""R-193/R-190/R-163: how the runtime and coordinator treat an automatic ADD job.

The acceptor is a labelled double (its real behaviour is tested in
``test_automatic_add_record.py``); the job store, runtime settle path and candidate
coordinator are the real implementations.
"""

from __future__ import annotations

import hashlib
import logging
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from image_correction.automatic_placement import REASON_COUNT_MISMATCH, REASON_PROTECTED_OVERLAP
from image_correction.automatic_review import AutomaticRefusal
from image_correction.candidate_coordinator import (
    PLACEMENT_FALLBACK_NOT_APPLICABLE,
    PLACEMENT_FINAL_COUNT_REQUIRED,
)
from image_correction.correction_gate import PreEditorStatus
from image_correction.correction_jobs import CorrectionArtifactKind, CorrectionJobState
from image_correction.correction_runtime import CorrectionRuntimeError
from tests.unit.test_automatic_add_record import automatic_job
from tests.unit.test_automatic_coordinator import build
from tests.unit.test_automatic_dispatch import automatic_runtime
from tests.unit.test_automatic_mode import disposition
from tests.unit.test_candidate_coordinator import job_store
from tests.unit.test_correction_runtime import png_bytes, request

HUMAN_STATES = frozenset(
    {
        CorrectionJobState.NEEDS_REVIEW,
        CorrectionJobState.AWAITING_ROUTE_AUTHORIZATION,
        CorrectionJobState.AWAITING_CANDIDATE_REVIEW,
    }
)


def planning_job(runtime: Any, key: str) -> Any:
    source = png_bytes()
    submission = runtime.submit(
        request(source),
        actor_id="actor-1",
        source_bytes=source,
        source_media_type="image/png",
        reference_bundle=None,
        idempotency_key=key,
        evaluated_at=datetime.now(UTC),
    )
    return runtime.store.transition(
        submission.job.job_id,
        CorrectionJobState.PLANNING,
        expected_etag=submission.job.etag,
    )


def needs_review_outcome() -> Any:
    return SimpleNamespace(
        status=PreEditorStatus.NEEDS_REVIEW,
        placement_proposal=object(),
        review_bundle=None,
        reason_codes=(),
    )


@pytest.mark.asyncio
async def test_a_refused_selection_ends_terminal_with_its_own_reason(project_tmp: Path) -> None:
    runtime = automatic_runtime(project_tmp, [])

    def refuse(_job: Any, _outcome: Any) -> Any:
        raise AutomaticRefusal("G02", REASON_COUNT_MISMATCH)

    runtime._automatic_placement_acceptor = refuse
    job = planning_job(runtime, "add-refused")
    settled = runtime._settle_planning_outcome(job.job_id, needs_review_outcome())
    assert settled.state is CorrectionJobState.FAILED
    assert settled.reason_code == REASON_COUNT_MISMATCH
    assert disposition(runtime.store, job.job_id)["gate_id"] == "G02"
    assert settled.state not in HUMAN_STATES
    await runtime.close()


@pytest.mark.asyncio
async def test_an_accepted_selection_stores_the_bundle_and_awaits_the_mint(
    project_tmp: Path, tmp_path: Path
) -> None:
    runtime = automatic_runtime(project_tmp, [])
    bundle = automatic_job(tmp_path).accept()
    runtime._automatic_placement_acceptor = lambda _job, _outcome: bundle
    job = planning_job(runtime, "add-accepted")
    settled = runtime._settle_planning_outcome(job.job_id, needs_review_outcome())
    assert settled.state is CorrectionJobState.AWAITING_PLAN_REVIEW
    stored = [
        item
        for item in runtime.store.artifacts_for_job(job.job_id)
        if item.kind is CorrectionArtifactKind.PLAN_REVIEW_BUNDLE
    ]
    assert len(stored) == 1
    assert stored[0].sha256 == hashlib.sha256(bundle.model_dump_json().encode()).hexdigest()
    await runtime.close()


@pytest.mark.asyncio
async def test_an_acceptor_that_returns_something_else_is_a_runtime_error(
    project_tmp: Path,
) -> None:
    runtime = automatic_runtime(project_tmp, [])
    runtime._automatic_placement_acceptor = lambda _job, _outcome: object()
    job = planning_job(runtime, "add-invalid")
    with pytest.raises(CorrectionRuntimeError):
        runtime._settle_planning_outcome(job.job_id, needs_review_outcome())
    await runtime.close()


@pytest.mark.asyncio
async def test_a_stop_without_a_proposal_keeps_the_planner_reason(project_tmp: Path) -> None:
    runtime = automatic_runtime(project_tmp, [])
    runtime._automatic_placement_acceptor = lambda _job, _outcome: pytest.fail("no proposal")
    job = planning_job(runtime, "add-no-proposal")
    outcome = SimpleNamespace(
        status=PreEditorStatus.NEEDS_REVIEW,
        placement_proposal=None,
        review_bundle=None,
        reason_codes=(REASON_PROTECTED_OVERLAP,),
        ledger=None,
    )
    settled = runtime._settle_planning_outcome(job.job_id, outcome)
    assert settled.state is CorrectionJobState.FAILED
    assert disposition(runtime.store, job.job_id)["gate_id"] == "G01"
    await runtime.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("state", "observed"),
    [(CorrectionJobState.COMPLETED_UNVERIFIED, 1), (CorrectionJobState.COMPLETED, 0)],
)
async def test_the_terminal_observer_sees_only_unverified_completions(
    project_tmp: Path, state: CorrectionJobState, observed: int
) -> None:
    runtime = automatic_runtime(project_tmp, [])
    seen: list[str] = []
    runtime._terminal_observer = lambda job: seen.append(job.job_id)
    fake = SimpleNamespace(job_id="job-1", state=state)

    async def done(_job_id: str, *, expected_etag: str) -> Any:
        return fake

    runtime._run_candidates = done
    result = await runtime.run_candidates("job-1", expected_etag="etag")
    assert result is fake
    assert len(seen) == observed
    await runtime.close()


@pytest.mark.asyncio
async def test_a_failing_observer_never_changes_the_settled_job(
    project_tmp: Path, caplog: pytest.LogCaptureFixture
) -> None:
    runtime = automatic_runtime(project_tmp, [])

    def broken(_job: Any) -> None:
        raise OSError("disk gone")

    runtime._terminal_observer = broken
    fake = SimpleNamespace(job_id="job-1", state=CorrectionJobState.COMPLETED_UNVERIFIED)

    async def done(_job_id: str, *, expected_etag: str) -> Any:
        return fake

    runtime._run_candidates = done
    with caplog.at_level(logging.ERROR):
        result = await runtime.run_candidates("job-1", expected_etag="etag")
    assert result is fake
    assert any(r.getMessage() == "terminal_observer_failed" for r in caplog.records)
    await runtime.close()


def add_placement_record(store: Any, job_id: str) -> None:
    store.add_artifact(
        job_id,
        CorrectionArtifactKind.AUTOMATIC_PLACEMENT,
        "application/json",
        b"{}",
    )


@pytest.mark.asyncio
async def test_an_automatic_placement_job_runs_one_route_and_ends_unverified(
    project_tmp: Path,
) -> None:
    store = job_store(project_tmp)
    job, coordinator, calls = build(store, "auto-add-two-routes", ("passed", "passed"))
    add_placement_record(store, job.job_id)
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert final.state is CorrectionJobState.COMPLETED_UNVERIFIED
    assert final.reason_code == PLACEMENT_FINAL_COUNT_REQUIRED
    assert calls == ["route0"]
    assert disposition(store, job.job_id)["passed_automated_checks"] is False


@pytest.mark.asyncio
async def test_the_same_job_without_a_placement_record_may_pass(project_tmp: Path) -> None:
    store = job_store(project_tmp)
    job, coordinator, calls = build(store, "auto-plain", ("passed",))
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert final.state is CorrectionJobState.COMPLETED
    assert calls == ["route0"]


@pytest.mark.asyncio
async def test_a_placement_job_exhausting_its_route_ends_terminal_not_in_review(
    project_tmp: Path,
) -> None:
    store = job_store(project_tmp)
    job, coordinator, calls = build(store, "auto-add-technical", ("technical_failure", "passed"))
    add_placement_record(store, job.job_id)
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert final.state is CorrectionJobState.FAILED
    assert calls == ["route0"]
    assert final.state not in HUMAN_STATES


def event_reasons(store: Any, job_id: str, to_state: CorrectionJobState) -> list[str | None]:
    """Reason codes of one state's timeline events (test-only SQL read)."""

    with store._connection() as connection:
        rows = connection.execute(
            "SELECT reason_code FROM correction_events WHERE job_id = ? AND to_state = ? "
            "ORDER BY job_version",
            (job_id, to_state.value),
        ).fetchall()
    return [row[0] for row in rows]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("kinds", "state"),
    [
        (("technical_failure", "passed"), CorrectionJobState.FAILED),
        (("passed", "passed", "passed"), CorrectionJobState.COMPLETED_UNVERIFIED),
        (("unsupported", "passed"), CorrectionJobState.FAILED),
    ],
)
async def test_a_configured_fallback_on_a_placement_job_is_skipped_by_name(
    project_tmp: Path, kinds: tuple[str, ...], state: CorrectionJobState
) -> None:
    # RR1: the fallback routes never run, and the timeline and disposition both say why.
    store = job_store(project_tmp)
    job, coordinator, calls = build(store, f"auto-add-fallback-{len(kinds)}-{kinds[0]}", kinds)
    add_placement_record(store, job.job_id)
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert final.state is state
    assert calls == ([] if kinds[0] == "unsupported" else ["route0"])
    assert event_reasons(store, job.job_id, CorrectionJobState.CANDIDATE_RUNNING) == [
        PLACEMENT_FALLBACK_NOT_APPLICABLE
    ]
    assert PLACEMENT_FALLBACK_NOT_APPLICABLE in disposition(store, job.job_id)["reason_codes"]


@pytest.mark.asyncio
@pytest.mark.parametrize("placement", [True, False])
async def test_no_fallback_note_without_a_fallback_or_a_placement(
    project_tmp: Path, placement: bool
) -> None:
    # One configured route has nothing to skip; a plain job may use every fallback.
    store = job_store(project_tmp)
    kinds = ("technical_failure",) if placement else ("technical_failure", "technical_failure")
    job, coordinator, calls = build(store, f"auto-no-note-{placement}", kinds)
    if placement:
        add_placement_record(store, job.job_id)
    await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert calls == [f"route{index}" for index in range(len(kinds))]
    assert set(event_reasons(store, job.job_id, CorrectionJobState.CANDIDATE_RUNNING)) == {None}
    assert PLACEMENT_FALLBACK_NOT_APPLICABLE not in disposition(store, job.job_id)["reason_codes"]
