"""Edit deliverable record: written with the state, bound to bytes, never stale or invented."""

from __future__ import annotations

import hashlib
import json
import threading
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from test_automatic_mode import _report
from test_candidate_coordinator import (
    composite_result,
    composite_route,
    job_store,
    passed_result,
    queue_candidate,
    route,
    settings,
    technical_failure,
)

from image_correction.candidate_coordinator import (
    CandidateCoordinator,
    CandidateReviewDecision,
    CandidateReviewMode,
)
from image_correction.correction_jobs import (
    CandidateAttemptRecord,
    CorrectionArtifactKind,
    CorrectionJobConflictError,
    CorrectionJobIntegrityError,
    CorrectionJobLimitError,
    CorrectionJobState,
    CorrectionJobStore,
    CorrectionStoreLimits,
    _certified_composite,
    correction_request_digest,
)
from image_correction.deliverable_label import (
    LABEL_AWAITING_REVIEW,
    LABEL_NOT_EDITED,
    LABEL_NOT_MET,
    LABEL_PASSED,
    LABEL_UNVERIFIED,
    MAX_HEADER_VALUE_BYTES,
    MAX_UNMET_REQUIREMENTS,
    REASON_CANDIDATE_REPORT_UNREADABLE,
    REASON_COMPOSITE_NOT_CERTIFIED,
    REASON_UNMET_LIST_TRUNCATED,
    REASON_UNMET_LIST_UNAVAILABLE,
)
from tests.support.tracked_configs import tracked_configs

REQUEST_BYTES = b'{"request":"test-only"}'
SOURCE_BYTES = b"\x89PNG\r\n\x1a\ntest-only-source"


def coordinator_for(store: CorrectionJobStore, execute, *, automatic: bool = False):
    return CandidateCoordinator(
        store=store,
        routes=(route("sdxl", execute, lambda: None),),
        settings=settings(
            "sdxl",
            review_mode=(
                CandidateReviewMode.AUTOMATIC if automatic else CandidateReviewMode.ALWAYS_REVIEW
            ),
        ),
    )


async def parked_job(store: CorrectionJobStore, job_id: str):
    job = queue_candidate(store, job_id, "sdxl")
    coordinator = coordinator_for(store, lambda ctx: passed_result(ctx.job_id))
    paused = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert paused.state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW
    return coordinator, paused


def deliverable_records(store: CorrectionJobStore, job_id: str) -> list:
    return [
        item
        for item in store.artifacts_for_job(job_id)
        if item.kind is CorrectionArtifactKind.DELIVERABLE
    ]


def event_versions(store: CorrectionJobStore, job_id: str) -> list[int]:
    """Every event version of the job (test-only SQL read of the append-only log)."""

    with store._connection() as connection:
        rows = connection.execute(
            "SELECT job_version FROM correction_events WHERE job_id = ? ORDER BY job_version",
            (job_id,),
        ).fetchall()
    return [int(row[0]) for row in rows]


def latest_event_version(store: CorrectionJobStore, job_id: str) -> int:
    return event_versions(store, job_id)[-1]


def source_job(
    store: CorrectionJobStore,
    job_id: str,
    *,
    digest: str | None = None,
    with_source: bool = True,
    with_request: bool = True,
):
    """A planning-state job whose request digest names the stored request and source."""

    job = store.create_job(
        job_id,
        actor_id="actor-1",
        idempotency_key=f"submit-{job_id}",
        request_sha256=digest or correction_request_digest(REQUEST_BYTES, SOURCE_BYTES, b""),
        deadline_at=datetime.now(UTC) + timedelta(minutes=5),
    )[0]
    if with_request:
        store.add_artifact(
            job_id, CorrectionArtifactKind.REQUEST, "application/json", REQUEST_BYTES
        )
    if with_source:
        store.add_artifact(job_id, CorrectionArtifactKind.SOURCE_IMAGE, "image/png", SOURCE_BYTES)
    for state in (CorrectionJobState.QUEUED, CorrectionJobState.PLANNING):
        job = store.transition(job_id, state, expected_etag=job.etag)
    return job


@pytest.mark.asyncio
async def test_review_pause_and_accept_write_their_deliverable_with_the_state(project_tmp) -> None:
    store = job_store(project_tmp)
    coordinator, paused = await parked_job(store, "job-1")

    parked = store.current_deliverable("job-1")
    assert parked is not None
    assert parked.label.label == LABEL_AWAITING_REVIEW
    assert parked.state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW
    assert parked.kind == "raw_candidate"
    assert parked.transition_version == paused.version == latest_event_version(store, "job-1")
    assert parked.candidate_index == paused.candidate_index
    record, data = store.read_deliverable("job-1")  # type: ignore[misc]
    candidate = store.candidates_for_job("job-1")[0]
    assert record.artifact_id == candidate.raw_candidate_artifact_id
    assert hashlib.sha256(data).hexdigest() == record.sha256

    accepted = coordinator.review_candidate(
        "job-1", decision=CandidateReviewDecision.ACCEPT, expected_etag=paused.etag
    )
    assert accepted.state is CorrectionJobState.COMPLETED
    final = store.current_deliverable("job-1")
    assert final is not None
    assert final.label.label == LABEL_PASSED and final.label.reason_codes == ()
    assert final.transition_version == accepted.version == latest_event_version(store, "job-1")
    assert final.sha256 == record.sha256
    assert len(deliverable_records(store, "job-1")) == 2


@pytest.mark.asyncio
async def test_state_and_deliverable_commit_together_or_not_at_all(
    project_tmp, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = job_store(project_tmp)
    _coordinator, paused = await parked_job(store, "job-1")
    events_before = event_versions(store, "job-1")
    blobs_before = sorted(path.name for path in Path(store.artifact_root).rglob("*.blob"))
    original = store._insert_staged_artifact

    def failing(connection, job_id, kind, *args, **kwargs):
        if kind is CorrectionArtifactKind.DELIVERABLE:
            raise CorrectionJobIntegrityError("injected failure after the state update")
        return original(connection, job_id, kind, *args, **kwargs)

    monkeypatch.setattr(store, "_insert_staged_artifact", failing)
    with pytest.raises(CorrectionJobIntegrityError, match="injected"):
        store.transition(
            "job-1",
            CorrectionJobState.COMPLETED,
            expected_etag=paused.etag,
            reason_code="candidate_accepted",
        )
    # The state update and its event rolled back with the failed deliverable insert.
    job = store.get_job("job-1")
    assert job is not None and job.etag == paused.etag
    assert job.state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW
    assert event_versions(store, "job-1") == events_before
    # The rolled-back deliverable leaves no unreferenced blob behind.
    assert sorted(path.name for path in Path(store.artifact_root).rglob("*.blob")) == blobs_before
    assert len(deliverable_records(store, "job-1")) == 1
    still = store.current_deliverable("job-1")
    assert still is not None and still.label.label == LABEL_AWAITING_REVIEW

    monkeypatch.undo()
    done = store.transition(
        "job-1",
        CorrectionJobState.COMPLETED,
        expected_etag=paused.etag,
        reason_code="candidate_accepted",
    )
    current = store.current_deliverable("job-1")
    assert current is not None and current.transition_version == done.version


@pytest.mark.asyncio
async def test_a_stale_deliverable_is_not_served_after_the_job_moves_on(project_tmp) -> None:
    store = job_store(project_tmp)
    job = queue_candidate(store, "job-1", "sdxl", "flux")
    coordinator = CandidateCoordinator(
        store=store,
        routes=(
            route(
                "sdxl",
                lambda ctx: technical_failure(ctx.job_id, ctx.capability_id),
                lambda: None,
            ),
            route("flux", lambda ctx: passed_result(ctx.job_id), lambda: None),
        ),
        settings=settings("sdxl", "flux"),
    )
    paused = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert store.current_deliverable("job-1") is not None
    resumed = coordinator.review_candidate(
        "job-1", decision=CandidateReviewDecision.REJECT, expected_etag=paused.etag
    )
    assert resumed.state is not CorrectionJobState.AWAITING_CANDIDATE_REVIEW
    assert store.current_deliverable("job-1") is None
    assert store.read_deliverable("job-1") is None
    exhausted = await coordinator.run_until_pause("job-1", expected_etag=resumed.etag)
    assert exhausted.state is CorrectionJobState.NEEDS_REVIEW
    assert store.current_deliverable("job-1") is None


@pytest.mark.asyncio
async def test_automatic_completion_delivers_a_passed_raw_candidate(project_tmp) -> None:
    store = job_store(project_tmp)
    job = queue_candidate(store, "automatic-job", "sdxl")
    coordinator = coordinator_for(store, lambda ctx: passed_result(ctx.job_id), automatic=True)
    outcome = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert outcome.state is CorrectionJobState.COMPLETED
    record = store.current_deliverable("automatic-job")
    assert record is not None
    assert record.label.label == LABEL_PASSED
    assert record.kind == "raw_candidate"
    assert record.transition_version == outcome.version


@pytest.mark.asyncio
async def test_automatic_composite_delivers_the_certified_composite_final(project_tmp) -> None:
    from test_support_assembly import SOURCE

    result = composite_result("automatic-composite")
    store = job_store(project_tmp)
    selected = composite_route(lambda _ctx: result)
    from dataclasses import replace

    selected = replace(selected, capability_id=result.replay_key.capability_id)
    job = queue_candidate(store, result.job_id, capability_id=selected.capability_id)
    store.add_artifact(job.job_id, CorrectionArtifactKind.SOURCE_IMAGE, "image/png", SOURCE)
    coordinator = CandidateCoordinator(
        store=store,
        routes=(selected,),
        settings=settings("sdxl", review_mode=CandidateReviewMode.AUTOMATIC),
    )
    outcome = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert outcome.state is CorrectionJobState.COMPLETED
    delivered = store.current_deliverable(job.job_id)
    assert delivered is not None and delivered.label.label == LABEL_PASSED
    assert delivered.kind == "composite_candidate"
    assert result.composite is not None
    assert delivered.sha256 == result.composite.provenance.final_sha256
    _, data = store.read_deliverable(job.job_id)  # type: ignore[misc]
    assert hashlib.sha256(data).hexdigest() == delivered.sha256

    # Any evidence that does not prove a zero-mismatch composite withholds the composite.
    record = store.candidates_for_job(job.job_id)[0]
    summary = json.loads(store.read_artifact(record.result_artifact_id))
    artifacts = {item.artifact_id: item for item in store.artifacts_for_job(job.job_id)}
    assert _certified_composite(summary, artifacts) is not None
    tampers = {
        "outside_mismatch": lambda s: s["composite"]["provenance"].update(
            outside_mismatch_pixels=1
        ),
        "core_mismatch": lambda s: s["composite"]["provenance"].update(core_mismatch_pixels=1),
        "band_range": lambda s: s["composite"]["provenance"].update(band_out_of_range_pixels=1),
        "outside_changed": lambda s: s["technical_report"]["pixel_metrics"].update(
            outside_support_changed_pixels=1
        ),
        "no_op": lambda s: s["composite"]["provenance"].update(outcome="no_op"),
        "schema": lambda s: s["composite"]["provenance"].update(verification_schema="other"),
        "editor_claim": lambda s: s["composite"]["provenance"].update(
            editor_outside_preservation_claimed=True
        ),
        "technical": lambda s: s["technical_report"].update(outcome="failed"),
        "digest": lambda s: s["composite"]["provenance"].update(final_sha256="0" * 64),
        "artifact": lambda s: s["composite"].update(artifact_id="missing-artifact"),
        "bool_count": lambda s: s["composite"]["provenance"].update(outside_mismatch_pixels=False),
        "no_composite": lambda s: s.pop("composite"),
        "no_metrics": lambda s: s["technical_report"].pop("pixel_metrics"),
    }
    for name, tamper in tampers.items():
        copy = json.loads(json.dumps(summary))
        tamper(copy)
        assert _certified_composite(copy, artifacts) is None, name


def test_source_deliverable_needs_the_proof_that_the_source_matches_the_request(
    project_tmp,
) -> None:
    store = job_store(project_tmp)
    job = source_job(store, "source-job")
    done = store.transition(
        "source-job",
        CorrectionJobState.COMPLETED_UNVERIFIED,
        expected_etag=job.etag,
        reason_code="planning_no_edit",
        source_deliverable_reasons=("no_edit_requested",),
    )
    record, data = store.read_deliverable("source-job")  # type: ignore[misc]
    assert done.state is CorrectionJobState.COMPLETED_UNVERIFIED
    assert data == SOURCE_BYTES
    assert record.kind == "source"
    assert record.label.label == LABEL_NOT_EDITED
    assert record.label.reason_codes == ("planning_no_edit", "no_edit_requested")
    assert record.transition_version == done.version == latest_event_version(store, "source-job")


@pytest.mark.parametrize(
    "defect",
    ["digest_mismatch", "source_missing", "request_missing", "second_source", "cancelled"],
)
def test_no_not_edited_without_the_source_proof(project_tmp, defect: str) -> None:
    store = job_store(project_tmp)
    if defect == "digest_mismatch":
        job = source_job(store, "source-job", digest="e" * 64)
    elif defect == "source_missing":
        job = source_job(store, "source-job", with_source=False)
    elif defect == "request_missing":
        job = source_job(store, "source-job", with_request=False)
    elif defect == "second_source":
        job = source_job(store, "source-job")
        store.add_artifact(
            "source-job", CorrectionArtifactKind.SOURCE_IMAGE, "image/png", SOURCE_BYTES + b"x"
        )
    else:
        job = source_job(store, "source-job")
        job = store.request_cancel("source-job", expected_etag=job.etag)
    events = event_versions(store, "source-job")
    with pytest.raises(CorrectionJobConflictError):
        store.transition(
            "source-job",
            CorrectionJobState.COMPLETED_UNVERIFIED,
            expected_etag=job.etag,
            reason_code="planning_no_edit",
            source_deliverable_reasons=("no_edit_requested",),
        )
    current = store.get_job("source-job")
    assert current is not None and current.state is CorrectionJobState.PLANNING
    assert event_versions(store, "source-job") == events
    assert deliverable_records(store, "source-job") == []


def test_completed_unverified_without_a_source_deliverable_stays_illegal_from_planning(
    project_tmp,
) -> None:
    store = job_store(project_tmp)
    job = source_job(store, "source-job")
    with pytest.raises(CorrectionJobConflictError):
        store.transition(
            "source-job",
            CorrectionJobState.COMPLETED_UNVERIFIED,
            expected_etag=job.etag,
            reason_code="planning_no_edit",
        )
    for bad in (
        {"to_state": CorrectionJobState.COMPLETED, "source_deliverable_reasons": ("why",)},
        {
            "to_state": CorrectionJobState.COMPLETED_UNVERIFIED,
            "source_deliverable_reasons": (),
        },
        {
            "to_state": CorrectionJobState.COMPLETED_UNVERIFIED,
            "source_deliverable_reasons": ["why"],
        },
    ):
        with pytest.raises(ValueError):
            store.transition("source-job", expected_etag=job.etag, **bad)  # type: ignore[arg-type]


def test_planning_that_concludes_without_an_edit_delivers_the_proven_source(project_tmp) -> None:
    store = job_store(project_tmp)
    job = source_job(store, "source-job")
    done = store.transition(
        "source-job", CorrectionJobState.COMPLETED, expected_etag=job.etag, reason_code="no_op"
    )
    record, data = store.read_deliverable("source-job")  # type: ignore[misc]
    assert data == SOURCE_BYTES and record.kind == "source"
    assert record.label.label == LABEL_PASSED
    assert record.transition_version == done.version

    unproven = source_job(store, "tampered-job", digest="d" * 64)
    store.transition("tampered-job", CorrectionJobState.COMPLETED, expected_etag=unproven.etag)
    assert store.current_deliverable("tampered-job") is None


@pytest.mark.asyncio
@pytest.mark.parametrize("final", [CorrectionJobState.CANCELLED, CorrectionJobState.TIMED_OUT])
async def test_a_job_that_ends_without_an_image_has_no_deliverable(
    project_tmp, final: CorrectionJobState
) -> None:
    store = job_store(project_tmp)
    _coordinator, paused = await parked_job(store, "job-1")
    etag = paused.etag
    if final is CorrectionJobState.CANCELLED:
        etag = store.request_cancel("job-1", expected_etag=etag).etag
    store.transition("job-1", final, expected_etag=etag, reason_code="ended")
    assert store.current_deliverable("job-1") is None
    assert store.read_deliverable("job-1") is None


@pytest.mark.asyncio
async def test_completion_after_a_cancel_request_never_writes_a_deliverable(project_tmp) -> None:
    store = job_store(project_tmp)
    _coordinator, paused = await parked_job(store, "job-1")
    cancelling = store.request_cancel("job-1", expected_etag=paused.etag)
    before = len(deliverable_records(store, "job-1"))
    with pytest.raises(CorrectionJobConflictError):
        store.transition("job-1", CorrectionJobState.COMPLETED, expected_etag=paused.etag)
    store.transition(
        "job-1", CorrectionJobState.COMPLETED, expected_etag=cancelling.etag, reason_code="done"
    )
    assert len(deliverable_records(store, "job-1")) == before
    assert store.current_deliverable("job-1") is None


@pytest.mark.asyncio
async def test_cancel_versus_conclude_race_ends_in_one_state(project_tmp) -> None:
    store = job_store(project_tmp)
    for index in range(8):
        job_id = f"race-{index}"
        _coordinator, paused = await parked_job(store, job_id)
        barrier = threading.Barrier(2, timeout=30)
        outcomes: dict[str, object] = {}

        def conclude(job_id=job_id, etag=paused.etag, barrier=barrier, outcomes=outcomes) -> None:
            barrier.wait()
            try:
                outcomes["conclude"] = store.transition(
                    job_id, CorrectionJobState.COMPLETED, expected_etag=etag, reason_code="done"
                )
            except CorrectionJobConflictError as error:
                outcomes["conclude"] = error

        def cancel(job_id=job_id, etag=paused.etag, barrier=barrier, outcomes=outcomes) -> None:
            barrier.wait()
            try:
                outcomes["cancel"] = store.request_cancel(job_id, expected_etag=etag)
            except CorrectionJobConflictError as error:
                outcomes["cancel"] = error

        threads = [threading.Thread(target=conclude), threading.Thread(target=cancel)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)
        wins = [name for name, value in outcomes.items() if not isinstance(value, Exception)]
        assert len(wins) == 1, outcomes
        job = store.get_job(job_id)
        assert job is not None
        delivered = store.current_deliverable(job_id)
        if wins == ["conclude"]:
            assert job.state is CorrectionJobState.COMPLETED and not job.cancel_requested
            assert delivered is not None and delivered.label.label == LABEL_PASSED
        else:
            assert (
                job.cancel_requested and job.state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW
            )
            assert delivered is not None and delivered.label.label == LABEL_AWAITING_REVIEW


def test_deliverable_record_needs_transaction_capacity_for_all_three_records(
    project_tmp,
) -> None:
    small = CorrectionJobStore(
        Path(__file__).resolve().parents[2],
        project_tmp / "small.sqlite3",
        project_tmp / "small-artifacts",
        CorrectionStoreLimits(
            busy_timeout_ms=500,
            handoff_max_attempts=3,
            handoff_retry_backoff_seconds=0.05,
            max_transaction_records=2,
            max_recovery_jobs=5,
            retention_seconds=60,
        ),
    )
    job = source_job(small, "source-job")
    with pytest.raises(CorrectionJobLimitError):
        small.transition(
            "source-job",
            CorrectionJobState.COMPLETED_UNVERIFIED,
            expected_etag=job.etag,
            source_deliverable_reasons=("no_edit_requested",),
        )
    current = small.get_job("source-job")
    assert current is not None and current.state is CorrectionJobState.PLANNING


@pytest.mark.asyncio
async def test_tampered_deliverable_bytes_are_refused_by_the_store(project_tmp) -> None:
    store = job_store(project_tmp)
    await parked_job(store, "job-1")
    record = store.current_deliverable("job-1")
    assert record is not None
    image = next(
        item for item in store.artifacts_for_job("job-1") if item.artifact_id == record.artifact_id
    )
    path = Path(store.artifact_root) / image.relative_path
    path.write_bytes(path.read_bytes() + b"tamper")
    with pytest.raises((CorrectionJobIntegrityError, CorrectionJobConflictError)):
        store.read_deliverable("job-1")


@pytest.mark.asyncio
async def test_job_end_purge_and_retention_window_keep_a_live_deliverable(project_tmp) -> None:
    store = job_store(project_tmp)
    coordinator, paused = await parked_job(store, "job-1")
    accepted = coordinator.review_candidate(
        "job-1", decision=CandidateReviewDecision.ACCEPT, expected_etag=paused.etag
    )
    before = store.read_deliverable("job-1")
    assert before is not None
    # The job-end purge removes automatic reference inputs only, never the deliverable.
    store.purge_auto_reference_images("job-1", reason="job_ended")
    after = store.read_deliverable("job-1")
    assert after is not None and after[1] == before[1] and after[0] == before[0]
    # A job inside its retention window is not offered to the retention action.
    assert store.retention_candidates(now=accepted.updated_at + timedelta(seconds=30)) == ()
    expired = store.retention_candidates(now=accepted.updated_at + timedelta(seconds=61))
    assert expired == ("job-1",)
    assert store.read_deliverable("job-1") is not None


@pytest.mark.asyncio
async def test_a_rights_purge_withdraws_the_deliverable_instead_of_serving_it(
    project_tmp,
) -> None:
    from image_correction.correction_jobs import AutoReferenceRevokedError

    store = job_store(project_tmp)
    coordinator, paused = await parked_job(store, "job-1")
    coordinator.review_candidate(
        "job-1", decision=CandidateReviewDecision.ACCEPT, expected_etag=paused.etag
    )
    store.purge_auto_reference_images("job-1", reason="rights_revoked")
    with pytest.raises(AutoReferenceRevokedError):
        store.read_deliverable("job-1")


def test_unedited_source_is_the_only_label_that_reports_the_source(project_tmp) -> None:
    store = job_store(project_tmp)
    job = source_job(store, "source-job")
    store.transition(
        "source-job",
        CorrectionJobState.COMPLETED_UNVERIFIED,
        expected_etag=job.etag,
        source_deliverable_reasons=("no_edit_requested",),
    )
    record = store.current_deliverable("source-job")
    assert record is not None
    assert record.label.label not in {LABEL_PASSED, LABEL_UNVERIFIED}
    assert REASON_COMPOSITE_NOT_CERTIFIED not in record.label.reason_codes


@pytest.mark.asyncio
async def test_source_deliverable_is_refused_once_a_candidate_is_retained(project_tmp) -> None:
    store = job_store(project_tmp)
    _coordinator, paused = await parked_job(store, "job-1")
    store.add_artifact("job-1", CorrectionArtifactKind.REQUEST, "application/json", REQUEST_BYTES)
    store.add_artifact("job-1", CorrectionArtifactKind.SOURCE_IMAGE, "image/png", SOURCE_BYTES)
    with pytest.raises(CorrectionJobConflictError):
        store.transition(
            "job-1",
            CorrectionJobState.COMPLETED_UNVERIFIED,
            expected_etag=paused.etag,
            source_deliverable_reasons=("no_edit_requested",),
        )
    job = store.get_job("job-1")
    assert job is not None and job.state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW
    current = store.current_deliverable("job-1")
    assert current is not None and current.label.label == LABEL_AWAITING_REVIEW


def servable_candidate(store: CorrectionJobStore, job_id: str, *, mutate=None, **report) -> str:
    """Retain one reviewable production candidate with a raw image and a stored report."""

    raw, _ = store.add_artifact(
        job_id, CorrectionArtifactKind.RAW_CANDIDATE, "image/png", SOURCE_BYTES + b"-raw"
    )
    summary = _report(job_id, candidate_sha=raw.sha256, **report)
    if mutate is not None:
        mutate(summary)
    stored, _ = store.add_artifact(
        job_id,
        CorrectionArtifactKind.FINAL_REPORT,
        "application/json",
        json.dumps(summary).encode(),
    )
    store.record_candidate(
        CandidateAttemptRecord(
            job_id=job_id,
            ordinal=0,
            service_id="sdxl",
            pipeline_status="not_completed",
            result_sha256=stored.sha256,
            result_artifact_id=stored.artifact_id,
            raw_candidate_artifact_id=raw.artifact_id,
            reason_codes=("candidate_rejected_by_gate",),
            production_eligible=True,
            evaluation_only=False,
            reviewable=True,
            created_at=datetime.now(UTC),
        )
    )
    return raw.sha256


@pytest.mark.parametrize(
    ("report", "label", "unmet", "reason"),
    [
        ({"violated": 1}, LABEL_NOT_MET, ("q1",), "candidate_routes_exhausted"),
        ({"unverifiable": 1}, LABEL_UNVERIFIED, (), "candidate_routes_exhausted"),
        ({"registries": False}, LABEL_UNVERIFIED, (), REASON_UNMET_LIST_UNAVAILABLE),
        (
            {"satisfied": 0, "violated": MAX_UNMET_REQUIREMENTS + 1},
            LABEL_UNVERIFIED,
            (),
            REASON_UNMET_LIST_UNAVAILABLE,
        ),
    ],
    ids=["violated", "unverifiable", "ranking-unreadable", "unmet-list-too-long"],
)
def test_automatic_unverified_delivery_names_what_is_unmet_or_says_it_cannot(
    project_tmp, report: dict, label: str, unmet: tuple[str, ...], reason: str
) -> None:
    store = job_store(project_tmp)
    job = queue_candidate(store, "auto-job", "sdxl", candidate_review_mode="automatic")
    raw_sha256 = servable_candidate(store, job.job_id, **report)
    settled = store.transition(
        job.job_id,
        CorrectionJobState.COMPLETED_UNVERIFIED,
        expected_etag=job.etag,
        reason_code="candidate_routes_exhausted",
    )
    record, data = store.read_deliverable(job.job_id)  # type: ignore[misc]
    assert record.sha256 == raw_sha256 == hashlib.sha256(data).hexdigest()
    assert record.label.label == label and not record.label.is_pass
    assert record.label.unmet_requirement_ids == unmet
    assert reason in record.label.reason_codes
    assert record.transition_version == settled.version


def test_a_long_unmet_list_is_kept_whole_in_the_stored_record(project_tmp) -> None:
    # 128-character ids: n of them take 129 * n - 1 bytes, so one more than fits is cut.
    whole = (MAX_HEADER_VALUE_BYTES + 1) // 129
    count = whole + 1
    wanted = tuple(f"{index:03d}".ljust(128, "x") for index in range(count))

    def long_ids(summary: dict) -> None:
        for item in summary["frozen_registries"]["requirements"]:
            item["requirement_id"] = wanted[int(item["requirement_id"][1:])]
        for check in summary["visual_report"]["payload"]["checks"]:
            check["requirement_id"] = wanted[int(check["requirement_id"][1:])]

    store = job_store(project_tmp)
    job = queue_candidate(store, "auto-job", "sdxl", candidate_review_mode="automatic")
    servable_candidate(store, job.job_id, mutate=long_ids, satisfied=0, violated=count)
    store.transition(
        job.job_id,
        CorrectionJobState.COMPLETED_UNVERIFIED,
        expected_etag=job.etag,
        reason_code="candidate_routes_exhausted",
    )
    record, _data = store.read_deliverable(job.job_id)  # type: ignore[misc]
    assert record.label.label == LABEL_NOT_MET
    assert record.label.unmet_requirement_ids == wanted
    assert REASON_UNMET_LIST_TRUNCATED in record.label.reason_codes
    headers = record.label.headers(record.sha256)
    assert headers["X-Image-Unmet-Requirements"].split(",") == list(wanted[:whole])
    assert headers["X-Image-Unmet-Truncated"] == str(count)
    assert REASON_UNMET_LIST_TRUNCATED in headers["X-Image-Reason-Codes"].split(",")


def automatic_completed(store: CorrectionJobStore, job_id: str, **report):
    job = queue_candidate(store, job_id, "sdxl", candidate_review_mode="automatic")
    job = store.transition(job_id, CorrectionJobState.CANDIDATE_RUNNING, expected_etag=job.etag)
    servable_candidate(store, job_id, **report)
    store.transition(
        job_id,
        CorrectionJobState.COMPLETED,
        expected_etag=job.etag,
        reason_code="candidate_accepted_automatically",
    )
    record = store.current_deliverable(job_id)
    assert record is not None
    return record


def test_an_automatic_completed_job_with_an_unreadable_report_is_never_passed(
    project_tmp,
) -> None:
    store = job_store(project_tmp)
    readable = automatic_completed(store, "readable-job")
    assert readable.label.label == LABEL_PASSED
    unreadable = automatic_completed(store, "unreadable-job", registries=False)
    assert unreadable.state is CorrectionJobState.COMPLETED
    assert unreadable.label.label == LABEL_UNVERIFIED
    assert REASON_CANDIDATE_REPORT_UNREADABLE in unreadable.label.reason_codes
    job = store.get_job("unreadable-job")
    assert job is not None and job.state is CorrectionJobState.COMPLETED


@pytest.mark.parametrize(
    "mutate",
    [
        lambda summary: summary.update(frozen_registries={"requirements": "not-a-list"}),
        lambda summary: summary["frozen_registries"].update(requirements=[]),
    ],
    ids=["registries-malformed", "registries-do-not-cover-the-checks"],
)
def test_a_human_gated_report_that_carries_registries_must_rank(project_tmp, mutate) -> None:
    store = job_store(project_tmp)
    job = queue_candidate(store, "manual-job", "sdxl")
    job = store.transition(
        "manual-job", CorrectionJobState.CANDIDATE_RUNNING, expected_etag=job.etag
    )
    servable_candidate(store, "manual-job", mutate=mutate)
    parked = store.transition(
        "manual-job", CorrectionJobState.AWAITING_CANDIDATE_REVIEW, expected_etag=job.etag
    )
    store.transition(
        "manual-job",
        CorrectionJobState.COMPLETED,
        expected_etag=parked.etag,
        reason_code="candidate_accepted",
    )
    record = store.current_deliverable("manual-job")
    assert record is not None and record.state is CorrectionJobState.COMPLETED
    assert record.label.label == LABEL_UNVERIFIED
    assert REASON_CANDIDATE_REPORT_UNREADABLE in record.label.reason_codes


def test_a_human_gated_report_without_registries_keeps_the_human_decision(project_tmp) -> None:
    # Manual reports carry no frozen registries by design (candidate_coordinator), so the
    # accepted candidate is not downgraded for a ranking that never existed.
    store = job_store(project_tmp)
    job = queue_candidate(store, "manual-job", "sdxl")
    job = store.transition(
        "manual-job", CorrectionJobState.CANDIDATE_RUNNING, expected_etag=job.etag
    )
    servable_candidate(store, "manual-job", registries=False)
    parked = store.transition(
        "manual-job", CorrectionJobState.AWAITING_CANDIDATE_REVIEW, expected_etag=job.etag
    )
    store.transition(
        "manual-job",
        CorrectionJobState.COMPLETED,
        expected_etag=parked.etag,
        reason_code="candidate_accepted",
    )
    record = store.current_deliverable("manual-job")
    assert record is not None and record.label.label == LABEL_PASSED


@pytest.mark.parametrize("state", ["candidate_queued", "candidate_running"])
def test_source_deliverable_is_refused_while_a_candidate_is_retained(
    project_tmp, state: str
) -> None:
    store = job_store(project_tmp)
    job = source_job(store, "source-job")
    for step in (CorrectionJobState.AWAITING_PLAN_REVIEW, CorrectionJobState.CANDIDATE_QUEUED):
        job = store.transition("source-job", step, expected_etag=job.etag)
    if state == "candidate_running":
        job = store.transition(
            "source-job", CorrectionJobState.CANDIDATE_RUNNING, expected_etag=job.etag
        )
    servable_candidate(store, "source-job")
    events = event_versions(store, "source-job")
    with pytest.raises(CorrectionJobConflictError, match="retained candidate"):
        store.transition(
            "source-job",
            CorrectionJobState.COMPLETED_UNVERIFIED,
            expected_etag=job.etag,
            source_deliverable_reasons=("no_edit_requested",),
        )
    current = store.get_job("source-job")
    assert current is not None and current.state.value == state
    assert event_versions(store, "source-job") == events
    assert deliverable_records(store, "source-job") == []


def test_a_candidate_retained_between_planning_and_commit_refuses_the_source(
    project_tmp, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = job_store(project_tmp)
    job = source_job(store, "source-job")
    original = store._plan_source_deliverable

    def plan_then_retain(*args, **kwargs):
        plan = original(*args, **kwargs)
        servable_candidate(store, "source-job")
        return plan

    monkeypatch.setattr(store, "_plan_source_deliverable", plan_then_retain)
    with pytest.raises(CorrectionJobConflictError, match="retained before commit"):
        store.transition(
            "source-job",
            CorrectionJobState.COMPLETED_UNVERIFIED,
            expected_etag=job.etag,
            source_deliverable_reasons=("no_edit_requested",),
        )
    current = store.get_job("source-job")
    assert current is not None and current.state is CorrectionJobState.PLANNING
    assert deliverable_records(store, "source-job") == []


@pytest.mark.asyncio
async def test_the_recorded_sha256_is_checked_against_the_bytes_independently(
    project_tmp, monkeypatch: pytest.MonkeyPatch
) -> None:
    from dataclasses import replace

    store = job_store(project_tmp)
    await parked_job(store, "job-1")
    real = store.current_deliverable("job-1")
    assert real is not None
    monkeypatch.setattr(
        store, "current_deliverable", lambda _job_id: replace(real, sha256="0" * 64)
    )
    with pytest.raises(CorrectionJobIntegrityError, match="recorded sha256"):
        store.read_deliverable("job-1")


@pytest.mark.asyncio
async def test_a_job_that_completed_before_a_cancel_request_keeps_its_deliverable(
    project_tmp,
) -> None:
    store = job_store(project_tmp)
    coordinator, paused = await parked_job(store, "job-1")
    done = coordinator.review_candidate(
        "job-1", decision=CandidateReviewDecision.ACCEPT, expected_etag=paused.etag
    )
    assert done.state is CorrectionJobState.COMPLETED
    # Completion won the race; a later cancel request is refused or changes no state.
    with suppress(CorrectionJobConflictError):
        store.request_cancel("job-1", expected_etag=done.etag)
    after = store.get_job("job-1")
    assert after is not None and after.state is CorrectionJobState.COMPLETED
    record, data = store.read_deliverable("job-1")  # type: ignore[misc]
    assert record.label.label == LABEL_PASSED
    assert hashlib.sha256(data).hexdigest() == record.sha256


def _store_profile() -> dict:
    import yaml

    root = Path(__file__).resolve().parents[2]
    return yaml.safe_load((root / "configs" / "dev.yaml").read_text(encoding="utf-8"))[
        "correction"
    ]["store"]


@pytest.mark.parametrize("value", [3, 4, 100, 1000])
def test_profile_accepts_a_transaction_bound_that_covers_a_deliverable(value: int) -> None:
    from image_correction.config import CorrectionStoreSettings

    payload = _store_profile() | {"max_transaction_records": value}
    assert CorrectionStoreSettings.model_validate(payload).max_transaction_records == value


@pytest.mark.parametrize("value", [2, 1, 0, -1, True, 2.0, "3", None])
def test_profile_refuses_a_transaction_bound_below_three(value: object) -> None:
    from pydantic import ValidationError

    from image_correction.config import CorrectionStoreSettings

    payload = _store_profile() | {"max_transaction_records": value}
    with pytest.raises(ValidationError):
        CorrectionStoreSettings.model_validate(payload)


@pytest.mark.parametrize("value", [2, 1])
def test_the_refusal_states_its_reason(value: int) -> None:
    from pydantic import ValidationError

    from image_correction.config import CorrectionStoreSettings

    payload = _store_profile() | {"max_transaction_records": value}
    with pytest.raises(ValidationError, match=r"at least 3.*deliverable"):
        CorrectionStoreSettings.model_validate(payload)


def test_a_profile_without_the_bound_is_refused() -> None:
    from pydantic import ValidationError

    from image_correction.config import CorrectionStoreSettings

    payload = _store_profile()
    del payload["max_transaction_records"]
    with pytest.raises(ValidationError):
        CorrectionStoreSettings.model_validate(payload)


def test_every_committed_profile_meets_the_transaction_minimum() -> None:
    import re

    root = Path(__file__).resolve().parents[2]
    values = [
        int(match)
        for path in tracked_configs(root, "*.yaml")
        for match in re.findall(
            r"^\s*max_transaction_records:\s*(\d+)\s*$", path.read_text(encoding="utf-8"), re.M
        )
    ]
    assert values and min(values) >= 3


@pytest.mark.asyncio
async def test_re_parking_the_same_candidate_serves_only_the_newest_record(project_tmp) -> None:
    store = job_store(project_tmp)
    _coordinator, paused = await parked_job(store, "job-1")
    first = store.current_deliverable("job-1")
    assert first is not None
    job = paused
    for state in (
        CorrectionJobState.CANDIDATE_QUEUED,
        CorrectionJobState.CANDIDATE_RUNNING,
        CorrectionJobState.AWAITING_CANDIDATE_REVIEW,
    ):
        job = store.transition("job-1", state, expected_etag=job.etag, reason_code="re_parked")
        if state is CorrectionJobState.CANDIDATE_QUEUED:
            assert store.current_deliverable("job-1") is None
    second = store.current_deliverable("job-1")
    assert second is not None
    assert second.transition_version == job.version > first.transition_version
    assert second.record_artifact_id != first.record_artifact_id
    assert len(deliverable_records(store, "job-1")) == 2


def test_source_deliverable_is_legal_from_the_states_before_any_candidate(project_tmp) -> None:
    store = job_store(project_tmp)
    job = source_job(store, "queued-job")
    for state in (CorrectionJobState.AWAITING_PLAN_REVIEW, CorrectionJobState.CANDIDATE_QUEUED):
        job = store.transition("queued-job", state, expected_etag=job.etag)
    done = store.transition(
        "queued-job",
        CorrectionJobState.COMPLETED_UNVERIFIED,
        expected_etag=job.etag,
        source_deliverable_reasons=("no_edit_requested",),
    )
    assert done.state is CorrectionJobState.COMPLETED_UNVERIFIED
    record = store.current_deliverable("queued-job")
    assert record is not None and record.label.label == LABEL_NOT_EDITED

    # A state that is neither a pre-candidate state nor an automatic settle refuses it.
    waiting = source_job(store, "review-job")
    waiting = store.transition(
        "review-job", CorrectionJobState.AWAITING_PLAN_REVIEW, expected_etag=waiting.etag
    )
    with pytest.raises(CorrectionJobConflictError, match="cannot transition"):
        store.transition(
            "review-job",
            CorrectionJobState.COMPLETED_UNVERIFIED,
            expected_etag=waiting.etag,
            source_deliverable_reasons=("no_edit_requested",),
        )
