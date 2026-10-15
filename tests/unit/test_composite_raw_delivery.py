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
from datetime import UTC, datetime
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_automatic_mode import _report, automatic_running_job, disposition, visited_states
from test_candidate_coordinator import (
    _with_job,
    composite_result,
    composite_route,
    job_store,
    queue_candidate,
    settings,
)

from image_correction.automatic_review import (
    AutomaticReviewError,
    CandidateRanking,
    _bound_to_served,
    partial_result_record,
    read_partial_result,
    settle_automatic_exit,
)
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


def _composite_job(
    project_tmp,
    result: CorrectionPipelineResult,
    source: bytes | None = None,
    **route_changes: Any,
):
    """An automatic job over one composite route that returns ``result``.

    The stored source is the one the pipeline fixtures read unless ``source`` replaces it.
    """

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
    store.add_artifact(
        job.job_id, CorrectionArtifactKind.SOURCE_IMAGE, "image/png", source or SOURCE
    )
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
    ordinal: int = 0,
    technical_source_sha: str | None = None,
    with_source: bool = True,
    registries: bool = True,
) -> str:
    """Retain a candidate with a raw image and a hash-bound report (labelled test double)."""

    raw_bytes = b"\x89PNG\r\n\x1a\nb5-raw-" + job_id.encode() + b"-" + str(ordinal).encode()
    raw_id = None
    sha = hashlib.sha256(raw_bytes).hexdigest()
    if with_raw:
        raw, _ = store.add_artifact(
            job_id, CorrectionArtifactKind.RAW_CANDIDATE, "image/png", raw_bytes
        )
        raw_id = raw.artifact_id
    sources = _artifacts(store, job_id, CorrectionArtifactKind.SOURCE_IMAGE)
    if with_source and not sources:
        source, _ = store.add_artifact(
            job_id,
            CorrectionArtifactKind.SOURCE_IMAGE,
            "image/png",
            b"b5-source-" + job_id.encode(),
        )
        sources = [source]
    summary = _report(job_id, candidate_sha=candidate_sha or sha, registries=registries)
    summary["technical_report"] = {
        **summary["technical_report"],
        "outcome": technical,
        "candidate_sha256": technical_sha or sha,
        "source_sha256": technical_source_sha or (sources[0].sha256 if sources else "0" * 64),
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
            ordinal=ordinal,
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
        {"technical_source_sha": "0" * 64},
        {"with_source": False},
    ],
    ids=[
        "technical_failed",
        "technical_outcome_unknown",
        "report_names_other_bytes",
        "summary_names_other_bytes",
        "not_production",
        "evaluation_only",
        "no_raw_artifact",
        "report_names_other_source",
        "no_stored_source",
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


def _request_with_partial_result(store: CorrectionJobStore, job_id: str) -> None:
    store.add_artifact(
        job_id,
        CorrectionArtifactKind.REQUEST,
        "application/json",
        json.dumps({"policy": {"allow_partial_result": True}}).encode(),
    )


def _assert_evidence_names_the_served_bytes(
    store: CorrectionJobStore, job_id: str, served_sha256: str, *, credit: bool = False
) -> dict[str, Any]:
    """Every delivered-candidate record names the served digest; the verifier credit of a
    different artifact (the composite) never transfers (``credit`` only when the ranked
    report is itself about the served bytes)."""

    recorded = disposition(store, job_id)
    delivered = recorded["delivered_candidate"]
    assert delivered is not None
    assert delivered["candidate_sha256"] == served_sha256
    assert recorded["passed_automated_checks"] is False
    partial = recorded.get("partial_result")
    if credit:
        return recorded
    assert delivered["requirements_satisfied"] == 0 and delivered["mandatory_satisfied"] == 0
    assert delivered["satisfied_requirement_ids"] == []
    # P3-4: the status of the served bytes, never the attempt's ``passed_automated_checks``.
    assert delivered["pipeline_status"] == "completed_unverified"
    assert recorded["verifier_relation"] is None
    if partial is not None:
        assert partial["candidate_sha256"] == served_sha256
        assert partial["verified_requirement_ids"] == [] and partial["passed"] is False
        assert partial["label"] == "nothing_verified"
    return recorded


@pytest.mark.asyncio
@pytest.mark.parametrize("partial", [False, True], ids=["plain", "allow_partial_result"])
async def test_g21_evidence_names_the_served_raw_bytes_and_credits_nothing(
    project_tmp, monkeypatch: pytest.MonkeyPatch, partial: bool
) -> None:
    """P2-1: the disposition and the API partial result never name or credit the composite."""

    result = composite_result("b5-bound")
    assert result.composite is not None
    store, job, coordinator = _composite_job(project_tmp, result)
    if partial:
        _request_with_partial_result(store, job.job_id)
    for name in ("_has_automatic_composite_evidence", "_has_automatic_global_evidence"):
        monkeypatch.setattr(CandidateCoordinator, name, lambda *_a, **_k: False)
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert final.state is CorrectionJobState.COMPLETED_UNVERIFIED
    record, data = store.read_deliverable(job.job_id)  # type: ignore[misc]
    served = hashlib.sha256(data).hexdigest()
    assert served == record.sha256 != hashlib.sha256(result.composite.final.data).hexdigest()
    recorded = _assert_evidence_names_the_served_bytes(store, job.job_id, served)
    if partial:
        assert read_partial_result(store, final) == recorded["partial_result"]


_SHA = st.text(alphabet="0123456789abcdef", min_size=64, max_size=64)
_IDS = st.lists(st.sampled_from(["q0", "q1", "q2", "q3"]), unique=True, max_size=4)


@given(
    ranked_sha=st.one_of(st.none(), _SHA),
    served=st.one_of(st.none(), _SHA),
    satisfied=_IDS,
    unmet=_IDS,
    trusted=st.booleans(),
)
def test_property_every_delivered_record_names_the_served_bytes(
    ranked_sha: str | None,
    served: str | None,
    satisfied: list[str],
    unmet: list[str],
    trusted: bool,
) -> None:
    """Invariant: a delivered-candidate record's digest is the served digest; credit survives
    only when the ranked artifact is the served one, never when the served bytes are unproven."""

    ranking = CandidateRanking(
        ordinal=3,
        service_id="sdxl",
        pipeline_status="not_completed",
        requirements_total=len(satisfied) + len(unmet),
        requirements_satisfied=len(satisfied),
        requirements_violated=0,
        requirements_unverifiable=len(unmet),
        mandatory_total=len(satisfied) + len(unmet),
        mandatory_satisfied=len(satisfied),
        mandatory_violated=0,
        mandatory_unverifiable=len(unmet),
        preservation_failed=0,
        mandatory_preservation_failed=0,
        preservation_unverifiable=0,
        outside_support_change_ratio=0.0,
        candidate_sha256=ranked_sha,
        result_artifact_id="report",
        result_sha256="0" * 64,
        violated_requirement_ids=(),
        failed_preservation_ids=(),
        verifier={"trusted": trusted},
        satisfied_requirement_ids=tuple(satisfied),
        unmet_requirement_ids=tuple(unmet),
    )
    bound = _bound_to_served(ranking, None, served)
    assert bound is not None and bound.candidate_sha256 == served
    partial = partial_result_record(bound, ())
    assert partial["candidate_sha256"] == served and partial["passed"] is False
    if served is not None and served == ranked_sha:
        assert bound == ranking
    else:
        assert bound.requirements_satisfied == 0 and bound.mandatory_satisfied == 0
        assert bound.satisfied_requirement_ids == () and bound.verifier is None
        assert bound.pipeline_status == "completed_unverified"
        assert partial["verified_requirement_ids"] == [] and partial["label"] == "nothing_verified"
        assert set(satisfied) <= set(bound.unmet_requirement_ids)


def test_an_unreadable_raw_report_still_names_the_delivered_candidate(project_tmp) -> None:
    """P3-3: no null delivered candidate next to a served image; nothing is credited.

    The raw delivery stays (decision 376a: always an image); the record is the minimal one
    for the attempt and the served digest.
    """

    store = job_store(project_tmp)
    job = automatic_running_job(store, "b5-unranked")
    # A report without frozen registries cannot be ranked.
    sha = _raw_candidate(store, job.job_id, registries=False)
    _request_with_partial_result(store, job.job_id)
    settled = settle_automatic_exit(
        store, job.job_id, gate_id="G21", reason_code="composite_evidence_unbound", raw_ordinal=0
    )
    assert settled.state is CorrectionJobState.COMPLETED_UNVERIFIED
    recorded = _assert_evidence_names_the_served_bytes(store, job.job_id, sha)
    assert recorded["delivered_candidate"]["ordinal"] == 0
    assert recorded["partial_result"]["label"] == "nothing_verified"


def test_the_named_attempt_is_served_and_no_other_attempts_bytes(project_tmp) -> None:
    """P3-1: with two attempts the raw bytes of the named ordinal are served (store level)."""

    store = job_store(project_tmp)
    job = automatic_running_job(store, "b5-two")
    first = _raw_candidate(store, job.job_id, ordinal=0)
    second = _raw_candidate(store, job.job_id, ordinal=1)
    assert first != second
    settled = settle_automatic_exit(
        store, job.job_id, gate_id="G21", reason_code="composite_evidence_unbound", raw_ordinal=1
    )
    assert settled.state is CorrectionJobState.COMPLETED_UNVERIFIED
    assert settled.candidate_index == 1
    record, data = store.read_deliverable(job.job_id)  # type: ignore[misc]
    assert record.sha256 == second == hashlib.sha256(data).hexdigest() != first
    assert record.candidate_index == 1
    recorded = _assert_evidence_names_the_served_bytes(store, job.job_id, second, credit=True)
    assert recorded["delivered_candidate"]["ordinal"] == 1


@pytest.mark.asyncio
async def test_g21_after_a_normal_attempt_serves_the_second_attempts_raw_bytes(
    project_tmp, monkeypatch: pytest.MonkeyPatch
) -> None:
    """P3-1: a normal first attempt (ordinal 0), then a G21 attempt (ordinal 1)."""

    from test_automatic_coordinator import behaviour
    from test_candidate_coordinator import route
    from test_support_assembly import SOURCE

    result = composite_result("b5-second")
    assert result.editor_result is not None and result.editor_result.candidate is not None
    raw_bytes = result.editor_result.candidate.data
    store = job_store(project_tmp)
    capability = result.replay_key.capability_id
    first = replace(
        route("route0", behaviour("not_completed", []), lambda: None), capability_id=capability
    )
    second = replace(composite_route(lambda _ctx: result), capability_id=capability)
    job = queue_candidate(
        store,
        result.job_id,
        "route0",
        second.service_id,
        capability_id=capability,
        candidate_review_mode="automatic",
    )
    store.add_artifact(job.job_id, CorrectionArtifactKind.SOURCE_IMAGE, "image/png", SOURCE)
    for name in ("_has_automatic_composite_evidence", "_has_automatic_global_evidence"):
        monkeypatch.setattr(CandidateCoordinator, name, lambda *_a, **_k: False)
    coordinator = CandidateCoordinator(
        store=store,
        routes=(first, second),
        settings=settings("route0", second.service_id, review_mode=CandidateReviewMode.AUTOMATIC),
    )
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert final.state is CorrectionJobState.COMPLETED_UNVERIFIED
    attempts = store.candidates_for_job(job.job_id)
    assert [item.ordinal for item in attempts] == [0, 1]
    assert final.candidate_index == 1
    record, data = store.read_deliverable(job.job_id)  # type: ignore[misc]
    assert data == raw_bytes and record.candidate_index == 1 and record.kind == "raw_candidate"
    assert attempts[0].raw_candidate_artifact_id != attempts[1].raw_candidate_artifact_id
    _assert_evidence_names_the_served_bytes(store, job.job_id, record.sha256)


def test_an_uncertified_composite_delivered_by_a_ranked_gate_names_the_raw_bytes(
    project_tmp,
) -> None:
    """P2-1 sibling (B3a): a ranked, reviewable candidate whose composite is uncertified is
    served as its raw image; the disposition and partial result must name those bytes."""

    store = job_store(project_tmp)
    job = automatic_running_job(store, "b5-ranked")
    raw_bytes = b"\x89PNG\r\n\x1a\nb5-ranked-raw"
    raw, _ = store.add_artifact(
        job.job_id, CorrectionArtifactKind.RAW_CANDIDATE, "image/png", raw_bytes
    )
    raw_sha = hashlib.sha256(raw_bytes).hexdigest()
    final, _ = store.add_artifact(
        job.job_id, CorrectionArtifactKind.COMPOSITE_CANDIDATE, "image/png", b"b5-ranked-final"
    )
    mask, _ = store.add_artifact(
        job.job_id, CorrectionArtifactKind.SUPPORT_MASK, "image/png", b"b5-ranked-mask"
    )
    composite_sha = final.sha256
    # A stored composite whose report carries no passed technical proof: the store cannot
    # certify it and serves the raw image, while the ranking names the composite it verified.
    summary = _report(job.job_id, candidate_sha=raw_sha, same_model=False)
    summary["composite"] = {
        "artifact_id": final.artifact_id,
        "support_mask_artifact_id": mask.artifact_id,
        "provenance": {
            "final_sha256": final.sha256,
            "support_mask_sha256": mask.sha256,
            "raw_candidate_sha256": raw_sha,
        },
    }
    report, _ = store.add_artifact(
        job.job_id,
        CorrectionArtifactKind.FINAL_REPORT,
        "application/json",
        json.dumps(summary).encode(),
    )
    store.record_candidate(
        CandidateAttemptRecord(
            job_id=job.job_id,
            ordinal=0,
            service_id="sdxl",
            pipeline_status="not_completed",
            result_sha256=report.sha256,
            result_artifact_id=report.artifact_id,
            raw_candidate_artifact_id=raw.artifact_id,
            reason_codes=("candidate_rejected_by_gate",),
            production_eligible=True,
            evaluation_only=False,
            reviewable=True,
            created_at=datetime.now(UTC),
        )
    )
    _request_with_partial_result(store, job.job_id)
    settled = settle_automatic_exit(
        store, job.job_id, gate_id="G05", reason_code="candidate_run_failed"
    )
    assert settled.state is CorrectionJobState.COMPLETED_UNVERIFIED
    served, data = store.read_deliverable(job.job_id)  # type: ignore[misc]
    assert data == raw_bytes and served.kind == "raw_candidate"
    recorded = _assert_evidence_names_the_served_bytes(store, job.job_id, raw_sha)
    # The ranking entry still names the verified artifact it ranked, never a delivery claim.
    assert [item["candidate_sha256"] for item in recorded["ranking"]] == [composite_sha]
    assert read_partial_result(store, settled) == recorded["partial_result"]


def test_several_stored_sources_fail_closed(project_tmp) -> None:
    """P3-5: the raw report cannot be bound to a source when the job stores more than one."""

    store = job_store(project_tmp)
    job = automatic_running_job(store, "b5-two-sources")
    _raw_candidate(store, job.job_id)
    store.add_artifact(
        job.job_id, CorrectionArtifactKind.SOURCE_IMAGE, "image/png", b"b5-second-source"
    )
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


def _real_route_result(monkeypatch: pytest.MonkeyPatch, route: str) -> CorrectionPipelineResult:
    """A real pipeline result of one composite route shape (labelled editor and VLM doubles).

    ``plain``: the stored source is sent as it is. ``downscaled`` (decision 35): the editor
    is sent a smaller canvas and its raw report names that sent source. ``chain`` (decision
    301d): a 2-pass chain whose last pass's raw report names the previous pass's final.
    """

    import test_support_assembly as assembly_fixtures
    from test_composite_transforms import MAX_RESOLUTION
    from test_composite_transforms import SOURCE as LARGE_SOURCE
    from test_composite_transforms import _compose as compose_scaled
    from test_composite_transforms import _strategy as scaled_strategy

    if route == "plain":
        return composite_result(f"b5-{route}")
    if route == "downscaled":
        monkeypatch.setattr(assembly_fixtures, "SOURCE", LARGE_SOURCE)
        monkeypatch.setattr(
            assembly_fixtures, "SOURCE_SHA", hashlib.sha256(LARGE_SOURCE).hexdigest()
        )
        binding, _editor, _visual = compose_scaled(scaled_strategy(max_resolution=MAX_RESOLUTION))
        result = _with_job(binding.runner(binding.work), f"b5-{route}")
        assert result.composite is not None
        assert result.composite.provenance.sent_source_sha256 is not None
        return result
    from test_edit_batching_execution import BoxEditor, BoxVisual, batching, independent_request

    from tests.unit.test_reference_pass_execution import execute

    chained, *_ = execute(
        monkeypatch,
        support_override=independent_request(),
        edit_batching=batching(maximum=1),
        editor=BoxEditor(),
        visual=BoxVisual(),
    )
    assert chained.chained_support == "whole" and len(chained.multipass) == 2
    return _with_job(chained, f"b5-{route}")


def _force_g21(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("_has_automatic_composite_evidence", "_has_automatic_global_evidence"):
        monkeypatch.setattr(CandidateCoordinator, name, lambda *_a, **_k: False)


@pytest.mark.asyncio
@pytest.mark.parametrize("route", ["downscaled", "chain"])
async def test_g21_delivers_the_raw_candidate_of_a_downscaled_or_chained_composite(
    project_tmp, monkeypatch: pytest.MonkeyPatch, route: str
) -> None:
    """P2-2: the raw report of these routes names the sent source or the pass source, not the
    stored one; the composite provenance and the stored chain link it back, so the raw
    candidate is still delivered ``unverified`` (real pipeline objects, not byte doubles)."""

    result = _real_route_result(monkeypatch, route)
    assert result.composite is not None
    from test_support_assembly import SOURCE

    # The trap: the raw report's source is not the stored source on either route.
    assert result.composite.raw_technical_report.source_sha256 != hashlib.sha256(SOURCE).hexdigest()
    store, job, coordinator = _composite_job(project_tmp, result)
    _force_g21(monkeypatch)
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert final.state is CorrectionJobState.COMPLETED_UNVERIFIED, final.reason_code
    assert final.reason_code == "composite_evidence_unbound"
    record, data = store.read_deliverable(job.job_id)  # type: ignore[misc]
    (attempt,) = store.candidates_for_job(job.job_id)
    assert attempt.raw_candidate_artifact_id is not None
    assert data == store.read_artifact(attempt.raw_candidate_artifact_id)
    assert record.artifact_id == attempt.raw_candidate_artifact_id
    # The chain double paints only inside the support, so its raw and final bytes can be equal;
    # the served artifact is still the raw one, never a composite artifact.
    composites = _artifacts(store, job.job_id, CorrectionArtifactKind.COMPOSITE_CANDIDATE)
    assert composites and record.artifact_id not in {item.artifact_id for item in composites}
    assert record.kind == "raw_candidate" and record.label.label == LABEL_UNVERIFIED
    assert REASON_COMPOSITE_NOT_CERTIFIED in record.label.reason_codes
    # Credit survives only if the verified final and the served raw are the same bytes.
    same_bytes = record.sha256 == result.composite.provenance.final_sha256
    _assert_evidence_names_the_served_bytes(store, job.job_id, record.sha256, credit=same_bytes)


@pytest.mark.asyncio
@pytest.mark.parametrize("route", ["plain", "downscaled", "chain"])
async def test_a_foreign_stored_source_still_refuses_the_raw_delivery(
    project_tmp, monkeypatch: pytest.MonkeyPatch, route: str
) -> None:
    """P2-2 negative: the provenance and the chain bind the source the job stored; a job
    that stored another image gets no raw delivery (no image-less completion)."""

    result = _real_route_result(monkeypatch, route)
    store, job, coordinator = _composite_job(
        project_tmp, result, source=b"\x89PNG\r\n\x1a\nforeign-source"
    )
    _force_g21(monkeypatch)
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert final.state is CorrectionJobState.FAILED
    assert final.reason_code == "composite_evidence_unbound"
    _no_deliverable(store, job.job_id)


def _tamper_technical(summary: dict[str, Any], route: str) -> None:
    summary["composite"]["raw_technical_report"]["source_sha256"] = "0" * 64


def _tamper_provenance_source(summary: dict[str, Any], route: str) -> None:
    summary["composite"]["provenance"]["source_sha256"] = "0" * 64


def _tamper_chain_origin(summary: dict[str, Any], route: str) -> None:
    summary["replay_key"]["source_sha256"] = "0" * 64


def _drop_chain_marker(summary: dict[str, Any], route: str) -> None:
    del summary["chained_support"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("route", "tamper"),
    [
        ("plain", None),
        ("downscaled", None),
        ("chain", None),
        ("plain", _tamper_technical),
        ("downscaled", _tamper_technical),
        ("chain", _tamper_technical),
        ("plain", _tamper_provenance_source),
        ("downscaled", _tamper_provenance_source),
        ("chain", _tamper_chain_origin),
        ("chain", _drop_chain_marker),
    ],
)
async def test_the_stored_report_source_binding_holds_exactly_for_the_untampered_report(
    project_tmp, monkeypatch: pytest.MonkeyPatch, route: str, tamper: Any
) -> None:
    """The store predicate over a real stored report: true as stored, false for each link cut."""

    from image_correction.correction_jobs import (
        _raw_candidate_structurally_verified,
        _stored_source_sha256,
    )

    result = _real_route_result(monkeypatch, route)
    store, job, coordinator = _composite_job(project_tmp, result)
    _force_g21(monkeypatch)
    await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    (attempt,) = store.candidates_for_job(job.job_id)
    artifacts = {item.artifact_id: item for item in store.artifacts_for_job(job.job_id)}
    assert attempt.raw_candidate_artifact_id is not None
    raw = artifacts[attempt.raw_candidate_artifact_id]
    summary = json.loads(store.read_artifact(attempt.result_artifact_id))
    stored = _stored_source_sha256(artifacts.values())
    assert stored is not None
    if tamper is not None:
        tamper(summary, route)
    assert _raw_candidate_structurally_verified(summary, raw, stored) is (tamper is None)
