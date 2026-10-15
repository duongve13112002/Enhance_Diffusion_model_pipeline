"""E10: an uncertified composite delivers the raw editor candidate, never the composite.

Requirements: R-261, decisions 375, 376, 378, 382. Pixel integrity: the deliverable bytes are the
raw candidate bytes and differ from the composite bytes; the label is ``unverified`` with
``composite_not_certified``, never ``passed``. Rights and permission refusals (G34) are unchanged.
All pipeline results come from the real composite pipeline over a labelled editor double.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from typing import Any

import pytest
from test_automatic_mode import _report, automatic_running_job, disposition, visited_states
from test_candidate_coordinator import (
    _with_job,
    composite_result,
    composite_route,
    job_store,
    queue_candidate,
    settings,
)

from image_correction.automatic_review import AutomaticReviewError, settle_automatic_exit
from image_correction.candidate_coordinator import CandidateCoordinator, CandidateReviewMode
from image_correction.correction_jobs import (
    CandidateAttemptRecord,
    CorrectionArtifactKind,
    CorrectionJobConflictError,
    CorrectionJobState,
    CorrectionJobStore,
)
from image_correction.correction_pipeline import CorrectionPipelineResult, PipelineStatus
from image_correction.deliverable_label import (
    LABEL_AWAITING_REVIEW,
    LABEL_PASSED,
    LABEL_UNVERIFIED,
    REASON_COMPOSITE_NOT_CERTIFIED,
)
from image_correction.deterministic_composite import PreservationStrategyName
from image_correction.technical_verifier import TechnicalOutcome

# The queue helper passes plan review during setup, so only the post-candidate pauses count.
HUMAN_STATES = {"needs_review", "awaiting_route_authorization"}


def _failed_composite(job_id: str, mode: str = "leak") -> CorrectionPipelineResult:
    """A real pipeline result whose composite final failed verification (raw still verified)."""

    from test_composite_pipeline import _compose, _direct, _FinalVerifier, _strategy

    work = _compose(_strategy())[0].work
    result, _ = _direct(_strategy(), work, technical=_FinalVerifier(_strategy(), mode))
    assert result.status is PipelineStatus.FAILED and result.composite is None
    return _with_job(result, job_id)


def _composite_job(project_tmp, result: CorrectionPipelineResult, **route_changes: Any):
    """An automatic job over one composite route that returns ``result``."""

    from test_support_assembly import SOURCE

    store = job_store(project_tmp)
    selected = replace(
        composite_route(lambda _ctx: result),
        capability_id=result.replay_key.capability_id,
        **route_changes,
    )
    job = queue_candidate(
        store,
        result.job_id,
        capability_id=selected.capability_id,
        candidate_review_mode="automatic",
    )
    store.add_artifact(job.job_id, CorrectionArtifactKind.SOURCE_IMAGE, "image/png", SOURCE)
    coordinator = CandidateCoordinator(
        store=store,
        routes=(selected,),
        settings=replace(
            settings("sdxl", review_mode=CandidateReviewMode.AUTOMATIC),
        ),
    )
    return store, job, coordinator


def _artifacts(store: CorrectionJobStore, job_id: str, kind: CorrectionArtifactKind) -> list:
    return [item for item in store.artifacts_for_job(job_id) if item.kind is kind]


def _no_deliverable(store: CorrectionJobStore, job_id: str) -> None:
    assert store.current_deliverable(job_id) is None
    assert store.read_deliverable(job_id) is None
    assert not _artifacts(store, job_id, CorrectionArtifactKind.DELIVERABLE)


@pytest.mark.asyncio
async def test_g21_delivers_the_raw_candidate_bytes_and_never_the_composite(
    project_tmp, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = composite_result("b5-g21")
    assert result.composite is not None and result.editor_result is not None
    assert result.editor_result.candidate is not None
    raw_bytes = result.editor_result.candidate.data
    composite_bytes = result.composite.final.data
    assert raw_bytes != composite_bytes
    store, job, coordinator = _composite_job(project_tmp, result)
    for name in ("_has_automatic_composite_evidence", "_has_automatic_global_evidence"):
        monkeypatch.setattr(CandidateCoordinator, name, lambda *_a, **_k: False)

    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)

    # State choice: the existing automatic edge into completed_unverified, with the reason kept.
    assert final.state is CorrectionJobState.COMPLETED_UNVERIFIED
    assert final.reason_code == "composite_evidence_unbound"
    assert not HUMAN_STATES & set(visited_states(store, job.job_id))
    delivered = store.read_deliverable(job.job_id)
    assert delivered is not None
    record, data = delivered
    assert record.kind == "raw_candidate"
    assert data == raw_bytes and data != composite_bytes
    assert hashlib.sha256(data).hexdigest() == record.sha256
    assert record.label.label == LABEL_UNVERIFIED and not record.label.is_pass
    assert REASON_COMPOSITE_NOT_CERTIFIED in record.label.reason_codes
    assert "composite_evidence_unbound" in record.label.reason_codes
    assert record.label.label != LABEL_PASSED
    assert record.transition_version == final.version
    # The composite stays retained for audit and is never the deliverable.
    (retained,) = _artifacts(store, job.job_id, CorrectionArtifactKind.COMPOSITE_CANDIDATE)
    assert store.read_artifact(retained.artifact_id) == composite_bytes
    assert record.artifact_id != retained.artifact_id
    recorded = disposition(store, job.job_id)
    assert recorded["gate_id"] == "G21" and recorded["outcome"] == "completed_unverified"
    assert recorded["passed_automated_checks"] is False
    assert REASON_COMPOSITE_NOT_CERTIFIED in recorded["reason_codes"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("mode", "reason"),
    [
        ("raise", "composite_final_verifier_failed"),
        ("object", "composite_verification_failed"),
        ("leak", "composite_verification_failed"),
    ],
)
async def test_failed_composite_verification_delivers_the_raw_candidate(
    project_tmp, mode: str, reason: str
) -> None:
    result = _failed_composite(f"b5-verify-{mode}", mode)
    assert result.editor_result is not None and result.editor_result.candidate is not None
    raw_bytes = result.editor_result.candidate.data
    store, job, coordinator = _composite_job(project_tmp, result)

    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)

    assert final.state is CorrectionJobState.COMPLETED_UNVERIFIED
    assert not HUMAN_STATES & set(visited_states(store, job.job_id))
    record, data = store.read_deliverable(job.job_id)  # type: ignore[misc]
    assert record.kind == "raw_candidate" and data == raw_bytes
    assert hashlib.sha256(data).hexdigest() == record.sha256
    assert record.label.label == LABEL_UNVERIFIED
    assert {REASON_COMPOSITE_NOT_CERTIFIED, "composite_evidence_unbound"} <= set(
        record.label.reason_codes
    )
    # No composite exists for this attempt, so none can be served.
    assert not _artifacts(store, job.job_id, CorrectionArtifactKind.COMPOSITE_CANDIDATE)
    recorded = disposition(store, job.job_id)
    assert recorded["gate_id"] == "G21" and recorded["passed_automated_checks"] is False
    assert reason in recorded["reason_codes"]
    (candidate,) = store.candidates_for_job(job.job_id)
    assert not candidate.reviewable  # the human path never reviews a failed composite


@pytest.mark.asyncio
async def test_g15_without_a_retained_candidate_record_stays_a_refusal(
    project_tmp, monkeypatch: pytest.MonkeyPatch
) -> None:
    """G15: the record write is the failure, so the store has no raw candidate to serve."""

    result = composite_result("b5-g15")
    store, job, coordinator = _composite_job(project_tmp, result)

    def record_failure(_record: Any) -> None:
        raise OSError("test-owned store failure")

    monkeypatch.setattr(store, "record_candidate", record_failure)
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert final.state is CorrectionJobState.FAILED
    assert final.reason_code == "composite_evidence_unbound"
    assert disposition(store, job.job_id)["gate_id"] == "G15"
    _no_deliverable(store, job.job_id)


def _weaken_technical(result: CorrectionPipelineResult) -> CorrectionPipelineResult:
    assert result.technical_report is not None
    return result.model_copy(
        update={
            "technical_report": result.technical_report.model_copy(
                update={"outcome": TechnicalOutcome.FAILED}
            )
        }
    )


def _foreign_technical(result: CorrectionPipelineResult) -> CorrectionPipelineResult:
    assert result.technical_report is not None
    return result.model_copy(
        update={
            "technical_report": result.technical_report.model_copy(
                update={"candidate_sha256": "0" * 64}
            )
        }
    )


def _foreign_source(result: CorrectionPipelineResult) -> CorrectionPipelineResult:
    assert result.technical_report is not None
    return result.model_copy(
        update={
            "technical_report": result.technical_report.model_copy(
                update={"source_sha256": "1" * 64}
            )
        }
    )


def _unretained_raw(result: CorrectionPipelineResult) -> CorrectionPipelineResult:
    assert result.editor_result is not None and result.editor_result.provenance is not None
    provenance = result.editor_result.provenance.model_copy(
        update={"raw_candidate_retained": False}
    )
    return result.model_copy(
        update={"editor_result": result.editor_result.model_copy(update={"provenance": provenance})}
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "tamper",
    [_weaken_technical, _foreign_technical, _foreign_source, _unretained_raw],
    ids=["raw_technical_failed", "report_names_other_bytes", "other_source", "raw_not_retained"],
)
async def test_a_failed_composite_that_is_not_proven_stays_a_refusal(project_tmp, tamper) -> None:
    result = tamper(_failed_composite("b5-unproven"))
    store, job, coordinator = _composite_job(project_tmp, result)

    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)

    assert final.state is CorrectionJobState.FAILED
    # The predicate itself declines: the failure keeps its own reason, not the G21 delivery path.
    assert final.reason_code != "composite_evidence_unbound"
    _no_deliverable(store, job.job_id)
    assert disposition(store, job.job_id)["passed_automated_checks"] is False


@pytest.mark.asyncio
async def test_a_native_route_composite_failure_is_not_a_composite_delivery(project_tmp) -> None:
    result = _failed_composite("b5-native")
    store, job, coordinator = _composite_job(
        project_tmp, result, preservation_strategy=PreservationStrategyName.NATIVE_ONLY
    )
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert final.state is CorrectionJobState.FAILED
    _no_deliverable(store, job.job_id)


@pytest.mark.asyncio
async def test_a_hard_refusal_without_a_composite_stays_imageless(project_tmp) -> None:
    """G34-class refusals never deliver: the raw ordinal is accepted by the composite gates only."""

    store = job_store(project_tmp)
    job = automatic_running_job(store, "b5-g34")
    _raw_candidate(store, job.job_id)
    with pytest.raises(AutomaticReviewError, match="composite gate"):
        settle_automatic_exit(
            store,
            job.job_id,
            gate_id="G34",
            reason_code="global_edit_not_permitted",
            raw_ordinal=0,
        )
    settled = settle_automatic_exit(
        store, job.job_id, gate_id="G34", reason_code="global_edit_not_permitted"
    )
    assert settled.state is CorrectionJobState.FAILED
    _no_deliverable(store, job.job_id)


def _raw_candidate(
    store: CorrectionJobStore,
    job_id: str,
    *,
    technical: str = "passed",
    technical_sha: str | None = None,
    candidate_sha: str | None = None,
    reviewable: bool = False,
    production_eligible: bool = True,
    evaluation_only: bool = False,
    with_raw: bool = True,
) -> str:
    """Retain a candidate with a raw image and a hash-bound report (labelled test double)."""

    raw_bytes = b"\x89PNG\r\n\x1a\nb5-raw-" + job_id.encode()
    raw_id = None
    sha = hashlib.sha256(raw_bytes).hexdigest()
    if with_raw:
        raw, _ = store.add_artifact(
            job_id, CorrectionArtifactKind.RAW_CANDIDATE, "image/png", raw_bytes
        )
        raw_id = raw.artifact_id
    summary = _report(job_id, candidate_sha=candidate_sha or sha)
    summary["technical_report"] = {
        **summary["technical_report"],
        "outcome": technical,
        "candidate_sha256": technical_sha or sha,
    }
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
            pipeline_status="failed",
            result_sha256=stored.sha256,
            result_artifact_id=stored.artifact_id,
            raw_candidate_artifact_id=raw_id,
            reason_codes=("composite_verification_failed",),
            production_eligible=production_eligible,
            evaluation_only=evaluation_only,
            reviewable=reviewable,
            created_at=__import__("datetime").datetime.now(__import__("datetime").UTC),
        )
    )
    return sha


@pytest.mark.parametrize("technical", ["passed", "not_completed", "needs_review"])
def test_the_store_serves_the_raw_bytes_and_labels_them_uncertified(
    project_tmp, technical: str
) -> None:
    store = job_store(project_tmp)
    job = automatic_running_job(store, "b5-store")
    sha = _raw_candidate(store, job.job_id, technical=technical)
    settled = store.transition(
        job.job_id,
        CorrectionJobState.COMPLETED_UNVERIFIED,
        expected_etag=job.etag,
        reason_code="composite_evidence_unbound",
        candidate_index=0,
        uncertified_composite=True,
    )
    record, data = store.read_deliverable(job.job_id)  # type: ignore[misc]
    assert record.sha256 == sha == hashlib.sha256(data).hexdigest()
    assert record.kind == "raw_candidate"
    assert record.label.label == LABEL_UNVERIFIED and not record.label.is_pass
    assert REASON_COMPOSITE_NOT_CERTIFIED in record.label.reason_codes
    assert record.transition_version == settled.version


@pytest.mark.parametrize(
    "case",
    [
        {"technical": "failed"},
        {"technical": "unknown_outcome"},
        {"technical_sha": "0" * 64},
        {"candidate_sha": "0" * 64},
        {"production_eligible": False},
        {"production_eligible": False, "evaluation_only": True},
        {"with_raw": False},
    ],
    ids=[
        "technical_failed",
        "technical_outcome_unknown",
        "report_names_other_bytes",
        "summary_names_other_bytes",
        "not_production",
        "evaluation_only",
        "no_raw_artifact",
    ],
)
def test_an_unverifiable_raw_candidate_is_refused_and_the_job_does_not_move(
    project_tmp, case: dict[str, Any]
) -> None:
    store = job_store(project_tmp)
    job = automatic_running_job(store, "b5-refused")
    _raw_candidate(store, job.job_id, **case)
    with pytest.raises(CorrectionJobConflictError):
        store.transition(
            job.job_id,
            CorrectionJobState.COMPLETED_UNVERIFIED,
            expected_etag=job.etag,
            reason_code="composite_evidence_unbound",
            candidate_index=0,
            uncertified_composite=True,
        )
    assert store.get_job(job.job_id) == job
    _no_deliverable(store, job.job_id)


def test_no_candidate_record_means_no_uncertified_completion(project_tmp) -> None:
    store = job_store(project_tmp)
    job = automatic_running_job(store, "b5-none")
    with pytest.raises(CorrectionJobConflictError):
        store.transition(
            job.job_id,
            CorrectionJobState.COMPLETED_UNVERIFIED,
            expected_etag=job.etag,
            candidate_index=0,
            uncertified_composite=True,
        )
    assert store.get_job(job.job_id) == job


def test_a_reviewable_flag_is_not_enough_without_the_flag_for_an_unreviewed_candidate(
    project_tmp,
) -> None:
    """Without ``uncertified_composite`` a non-reviewable candidate still cannot complete."""

    store = job_store(project_tmp)
    job = automatic_running_job(store, "b5-plain")
    _raw_candidate(store, job.job_id)
    with pytest.raises(CorrectionJobConflictError):
        store.transition(
            job.job_id,
            CorrectionJobState.COMPLETED_UNVERIFIED,
            expected_etag=job.etag,
            candidate_index=0,
        )
    assert store.get_job(job.job_id) == job


@pytest.mark.parametrize(
    ("to_state", "extra"),
    [
        (CorrectionJobState.COMPLETED, {}),
        (CorrectionJobState.FAILED, {}),
        (CorrectionJobState.NEEDS_REVIEW, {}),
        (CorrectionJobState.COMPLETED_UNVERIFIED, {"source_deliverable_reasons": ("no_edit",)}),
        (CorrectionJobState.COMPLETED_UNVERIFIED, {"uncertified_composite": 1}),
    ],
    ids=["completed", "failed", "needs_review", "with_source", "not_a_bool"],
)
def test_the_uncertified_flag_is_only_legal_where_a_candidate_is_delivered(
    project_tmp, to_state: CorrectionJobState, extra: dict[str, Any]
) -> None:
    store = job_store(project_tmp)
    job = automatic_running_job(store, "b5-args")
    _raw_candidate(store, job.job_id)
    kwargs = {"uncertified_composite": True, **extra}
    with pytest.raises(ValueError, match="uncertified composite"):
        store.transition(job.job_id, to_state, expected_etag=job.etag, candidate_index=0, **kwargs)
    assert store.get_job(job.job_id) == job


def test_a_cancel_request_wins_over_an_uncertified_delivery(project_tmp) -> None:
    store = job_store(project_tmp)
    job = automatic_running_job(store, "b5-cancel")
    _raw_candidate(store, job.job_id)
    cancelling = store.request_cancel(job.job_id, expected_etag=job.etag)
    settled = settle_automatic_exit(
        store, job.job_id, gate_id="G21", reason_code="composite_evidence_unbound", raw_ordinal=0
    )
    assert settled.state is CorrectionJobState.CANCELLED
    assert cancelling.cancel_requested
    _no_deliverable(store, job.job_id)


def test_the_settler_delivers_the_raw_candidate_of_the_named_attempt(project_tmp) -> None:
    store = job_store(project_tmp)
    job = automatic_running_job(store, "b5-settle")
    sha = _raw_candidate(store, job.job_id)
    settled = settle_automatic_exit(
        store, job.job_id, gate_id="G21", reason_code="composite_evidence_unbound", raw_ordinal=0
    )
    assert settled.state is CorrectionJobState.COMPLETED_UNVERIFIED
    record, data = store.read_deliverable(job.job_id)  # type: ignore[misc]
    assert record.sha256 == sha and hashlib.sha256(data).hexdigest() == sha
    assert REASON_COMPOSITE_NOT_CERTIFIED in record.label.reason_codes
    # Without the named attempt the same gate is still the refusal it always was.
    other = automatic_running_job(store, "b5-settle-refusal")
    _raw_candidate(store, other.job_id)
    refused = settle_automatic_exit(
        store, other.job_id, gate_id="G21", reason_code="composite_evidence_unbound"
    )
    assert refused.state is CorrectionJobState.FAILED
    _no_deliverable(store, other.job_id)


@pytest.mark.parametrize("raw_ordinal", [-1, True, 1.0, "0"])
def test_the_raw_ordinal_must_be_a_non_negative_integer(project_tmp, raw_ordinal: Any) -> None:
    store = job_store(project_tmp)
    job = automatic_running_job(store, "b5-ordinal")
    with pytest.raises(AutomaticReviewError):
        settle_automatic_exit(
            store,
            job.job_id,
            gate_id="G21",
            reason_code="composite_evidence_unbound",
            raw_ordinal=raw_ordinal,
        )


@pytest.mark.asyncio
async def test_g21_on_a_job_without_a_frozen_automatic_mode_shows_the_raw_candidate(
    project_tmp, monkeypatch: pytest.MonkeyPatch
) -> None:
    """E9 and E10 together: a row with no frozen mode takes the review route at G21.

    The reviewer sees the raw bytes labelled ``awaiting_review`` plus the uncertified reason.
    """

    from test_support_assembly import SOURCE

    result = composite_result("b5-review-g21")
    assert result.composite is not None and result.editor_result is not None
    assert result.editor_result.candidate is not None
    raw_bytes = result.editor_result.candidate.data
    store = job_store(project_tmp)
    selected = replace(
        composite_route(lambda _ctx: result), capability_id=result.replay_key.capability_id
    )
    job = queue_candidate(store, result.job_id, capability_id=selected.capability_id)
    assert job.candidate_review_mode is None
    store.add_artifact(job.job_id, CorrectionArtifactKind.SOURCE_IMAGE, "image/png", SOURCE)
    for name in ("_has_automatic_composite_evidence", "_has_automatic_global_evidence"):
        monkeypatch.setattr(CandidateCoordinator, name, lambda *_a, **_k: False)
    coordinator = CandidateCoordinator(
        store=store,
        routes=(selected,),
        settings=settings("sdxl", review_mode=CandidateReviewMode.AUTOMATIC),
    )
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert final.state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW
    assert final.reason_code == "composite_evidence_unbound"
    record, data = store.read_deliverable(job.job_id)  # type: ignore[misc]
    assert data == raw_bytes and record.kind == "raw_candidate"
    assert data != result.composite.final.data
    assert record.label.label == LABEL_AWAITING_REVIEW
    assert REASON_COMPOSITE_NOT_CERTIFIED in record.label.reason_codes
