"""R3-ALWAYS-IMAGE B3b-2: the store's plan-less delivery (``transition(best_effort=True)``) and the
label it writes. Fail-closed: only an automatic job, only a retained production candidate whose
own record names exactly one best-effort token, only the raw bytes, and never a pass.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_best_effort_flow import (
    SOURCE,
    State,
    candidate_png,
    make_job,
)
from test_candidate_coordinator import job_store

from image_correction.correction_jobs import (
    CandidateAttemptRecord,
    CorrectionArtifactKind,
    CorrectionJobConflictError,
    CorrectionJobStore,
)
from image_correction.deliverable_label import (
    BEST_EFFORT_TOKENS,
    LABEL_PASSED,
    LABEL_UNVERIFIED,
    REASON_COMPLETED_WITH_DEFECTS,
    REASON_MASK_FREE_BEST_EFFORT,
    REASON_USER_MASK_BEST_EFFORT,
    REASON_USER_MASK_SOFT_GUIDE,
    edit_label_for,
)


def running_job(store: CorrectionJobStore, job_id: str, **kwargs: Any) -> Any:
    job = make_job(store, job_id, stage="queued_authorized", **kwargs)
    return store.transition(job_id, State.CANDIDATE_RUNNING, expected_etag=job.etag)


def retain(
    store: CorrectionJobStore,
    job_id: str,
    *,
    reasons: tuple[str, ...] = (REASON_MASK_FREE_BEST_EFFORT,),
    production: bool = True,
    reviewable: bool = False,
    mutate: Callable[[dict[str, Any]], None] | None = None,
) -> CandidateAttemptRecord:
    data = candidate_png()
    raw, _ = store.add_artifact(job_id, CorrectionArtifactKind.RAW_CANDIDATE, "image/png", data)
    # Record written by versions that could still produce a fallback candidate.
    digest = hashlib.sha256(data).hexdigest()
    summary: dict[str, Any] = {
        "job_id": job_id,
        "service_id": "sdxl",
        "capability_id": "sdxl-capability",
        "status": "needs_review",
        "reason_codes": list(reasons),
        "best_effort": {"trigger": "planner_incomplete", "reasons": list(reasons)},
        "candidate": {"sha256": digest, "media_type": "image/png", "width": 8, "height": 8},
        "technical_report": {
            "outcome": "needs_review",
            "candidate_sha256": digest,
            "source_sha256": hashlib.sha256(SOURCE).hexdigest(),
            "checks": ["decoded", "source_size", "sha256"],
        },
    }
    if mutate is not None:
        mutate(summary)
    encoded = json.dumps(summary, sort_keys=True).encode()
    report, _ = store.add_artifact(
        job_id, CorrectionArtifactKind.FINAL_REPORT, "application/json", encoded
    )
    record = CandidateAttemptRecord(
        job_id=job_id,
        ordinal=0,
        service_id="sdxl",
        pipeline_status="needs_review",
        result_sha256=hashlib.sha256(encoded).hexdigest(),
        result_artifact_id=report.artifact_id,
        raw_candidate_artifact_id=raw.artifact_id,
        reason_codes=reasons,
        production_eligible=production,
        evaluation_only=not production,
        reviewable=reviewable,
        created_at=datetime.now(UTC),
    )
    store.record_candidate(record)
    return record


def deliver(store: CorrectionJobStore, job_id: str, etag: str, **changes: Any) -> Any:
    return store.transition(
        job_id,
        State.COMPLETED_UNVERIFIED,
        expected_etag=etag,
        reason_code=REASON_MASK_FREE_BEST_EFFORT,
        candidate_index=0,
        best_effort=True,
        **changes,
    )


def unchanged(store: CorrectionJobStore, job_id: str, etag: str) -> None:
    job = store.get_job(job_id)
    assert job is not None and job.etag == etag and job.state is State.CANDIDATE_RUNNING
    assert store.read_deliverable(job_id) is None


def test_the_delivery_serves_the_raw_bytes_unverified_with_exactly_its_token(
    project_tmp: Path,
) -> None:
    store = job_store(project_tmp)
    job = running_job(store, "ok")
    retain(store, "ok")
    done = deliver(store, "ok", job.etag)
    assert done.state is State.COMPLETED_UNVERIFIED
    record, data = store.read_deliverable("ok")  # type: ignore[misc]
    assert data == candidate_png() and record.kind == "raw_candidate"
    assert record.label.label == LABEL_UNVERIFIED
    assert record.label.reason_codes == (REASON_MASK_FREE_BEST_EFFORT,)


def test_the_user_mask_token_and_the_soft_guide_fact_come_from_the_record(
    project_tmp: Path,
) -> None:
    store = job_store(project_tmp)
    job = running_job(store, "soft")
    retain(store, "soft", reasons=(REASON_USER_MASK_BEST_EFFORT, REASON_USER_MASK_SOFT_GUIDE))
    store.transition(
        "soft",
        State.COMPLETED_UNVERIFIED,
        expected_etag=job.etag,
        reason_code=REASON_USER_MASK_BEST_EFFORT,
        candidate_index=0,
        best_effort=True,
    )
    record, _ = store.read_deliverable("soft")  # type: ignore[misc]
    assert record.label.reason_codes == (REASON_USER_MASK_BEST_EFFORT, REASON_USER_MASK_SOFT_GUIDE)


@pytest.mark.parametrize(
    "reasons",
    [
        (),
        ("some_other_reason",),
        (REASON_MASK_FREE_BEST_EFFORT, REASON_USER_MASK_BEST_EFFORT),
    ],
)
def test_a_candidate_record_without_exactly_one_token_is_never_delivered(
    project_tmp: Path, reasons: tuple[str, ...]
) -> None:
    store = job_store(project_tmp)
    job = running_job(store, "token")
    retain(store, "token", reasons=reasons)
    with pytest.raises(CorrectionJobConflictError):
        deliver(store, "token", job.etag)
    unchanged(store, "token", job.etag)


def test_an_evaluation_only_candidate_is_never_delivered(project_tmp: Path) -> None:
    store = job_store(project_tmp)
    job = running_job(store, "eval")
    retain(store, "eval", production=False)
    with pytest.raises(CorrectionJobConflictError):
        deliver(store, "eval", job.etag)
    unchanged(store, "eval", job.etag)


def test_no_candidate_means_no_best_effort_delivery(project_tmp: Path) -> None:
    store = job_store(project_tmp)
    job = running_job(store, "none")
    with pytest.raises(CorrectionJobConflictError):
        deliver(store, "none", job.etag)
    unchanged(store, "none", job.etag)


def test_a_human_gated_job_never_takes_a_best_effort_delivery(project_tmp: Path) -> None:
    store = job_store(project_tmp)
    job = store.create_job(
        "human",
        actor_id="actor-1",
        idempotency_key="submit-human",
        request_sha256="a" * 64,
        deadline_at=datetime(2999, 1, 1, tzinfo=UTC),
    )[0]
    for state in (
        State.QUEUED,
        State.PLANNING,
        State.AWAITING_PLAN_REVIEW,
        State.CANDIDATE_QUEUED,
        State.CANDIDATE_RUNNING,
    ):
        job = store.transition("human", state, expected_etag=job.etag)
    retain(store, "human")
    with pytest.raises(CorrectionJobConflictError):
        deliver(store, "human", job.etag)


@pytest.mark.parametrize(
    "mutate",
    [
        lambda s: s["technical_report"].update(candidate_sha256="0" * 64),
        lambda s: s["technical_report"].update(source_sha256="0" * 64),
        lambda s: s["candidate"].update(sha256="0" * 64),
        lambda s: s["technical_report"].update(outcome="failed"),
        lambda s: s.update(job_id="another-job"),
    ],
)
def test_a_report_that_does_not_bind_the_served_bytes_is_never_delivered(
    project_tmp: Path, mutate: Callable[[dict[str, Any]], None]
) -> None:
    store = job_store(project_tmp)
    job = running_job(store, "report")
    retain(store, "report", mutate=mutate)
    with pytest.raises(CorrectionJobConflictError):
        deliver(store, "report", job.etag)
    unchanged(store, "report", job.etag)


@pytest.mark.parametrize(
    "changes",
    [
        {"source_deliverable_reasons": ("x_reason",)},
        {"uncertified_composite": True},
    ],
)
def test_a_best_effort_delivery_is_exclusive_with_the_other_delivery_kinds(
    project_tmp: Path, changes: dict[str, Any]
) -> None:
    store = job_store(project_tmp)
    job = running_job(store, "exclusive")
    retain(store, "exclusive")
    with pytest.raises(ValueError, match="best-effort"):
        deliver(store, "exclusive", job.etag, **changes)
    unchanged(store, "exclusive", job.etag)


@pytest.mark.parametrize("target", [State.COMPLETED, State.AWAITING_CANDIDATE_REVIEW, State.FAILED])
def test_a_best_effort_delivery_settles_completed_unverified_only(
    project_tmp: Path, target: State
) -> None:
    store = job_store(project_tmp)
    job = running_job(store, "target")
    retain(store, "target")
    with pytest.raises(ValueError, match="best-effort"):
        store.transition(
            "target", target, expected_etag=job.etag, candidate_index=0, best_effort=True
        )
    unchanged(store, "target", job.etag)


def test_a_non_boolean_flag_is_refused(project_tmp: Path) -> None:
    store = job_store(project_tmp)
    job = running_job(store, "flag")
    with pytest.raises(ValueError, match="best-effort"):
        store.transition(
            "flag",
            State.COMPLETED_UNVERIFIED,
            expected_etag=job.etag,
            candidate_index=0,
            best_effort="yes",  # type: ignore[arg-type]
        )


# --- a token-bearing record has one legal delivery (P3 round, finding 1) -----------------------


def human_running_job(store: CorrectionJobStore, job_id: str) -> Any:
    """An ``always_review`` job at ``candidate_running`` (the human-gated path)."""

    job = store.create_job(
        job_id,
        actor_id="actor-1",
        idempotency_key=f"submit-{job_id}",
        request_sha256="a" * 64,
        deadline_at=datetime(2999, 1, 1, tzinfo=UTC),
        candidate_review_mode="always_review",
    )[0]
    for state in (
        State.QUEUED,
        State.PLANNING,
        State.AWAITING_PLAN_REVIEW,
        State.CANDIDATE_QUEUED,
        State.CANDIDATE_RUNNING,
    ):
        job = store.transition(job_id, state, expected_etag=job.etag)
    return job


@pytest.mark.parametrize("mode", ["automatic", "always_review"])
@pytest.mark.parametrize("reviewable", [False, True])
@pytest.mark.parametrize(
    "target", [State.COMPLETED, State.COMPLETED_UNVERIFIED, State.AWAITING_CANDIDATE_REVIEW]
)
@pytest.mark.parametrize("token", sorted(BEST_EFFORT_TOKENS))
def test_a_token_record_is_refused_by_every_transition_that_is_not_the_best_effort_one(
    project_tmp: Path, mode: str, reviewable: bool, target: State, token: str
) -> None:
    """Finding 1: a forged reviewable record in a human-gated job must not reach ``passed``.

    The store refuses (fail closed) rather than demoting the label: an unplanned, unranked
    result is delivered only by ``best_effort=True`` (automatic job, exactly one token).
    """

    store = job_store(project_tmp)
    job = (
        running_job(store, "forged") if mode == "automatic" else human_running_job(store, "forged")
    )
    retain(store, "forged", reasons=(token,), reviewable=reviewable)
    with pytest.raises(CorrectionJobConflictError, match="best-effort"):
        store.transition(
            "forged", target, expected_etag=job.etag, reason_code="accepted", candidate_index=0
        )
    unchanged(store, "forged", job.etag)


def test_a_token_record_in_a_human_gated_job_is_never_served_as_passed(project_tmp: Path) -> None:
    """The reviewer's probe: ``completed`` after a forged reviewable record, no deliverable."""

    store = job_store(project_tmp)
    job = human_running_job(store, "probe")
    retain(store, "probe", reviewable=True)
    with pytest.raises(CorrectionJobConflictError):
        store.transition("probe", State.COMPLETED, expected_etag=job.etag, candidate_index=0)
    assert store.read_deliverable("probe") is None
    current = store.current_deliverable("probe")
    assert current is None or not current.label.is_pass


def test_a_record_without_a_token_still_completes_in_a_human_gated_job(project_tmp: Path) -> None:
    """The guard is keyed on the token only: an ordinary reviewed candidate is unchanged."""

    store = job_store(project_tmp)
    job = human_running_job(store, "ordinary")
    retain(store, "ordinary", reasons=("some_other_reason",), reviewable=True)
    done = store.transition("ordinary", State.COMPLETED, expected_etag=job.etag, candidate_index=0)
    assert done.state is State.COMPLETED


# --- the label ----------------------------------------------------------------------------------


@pytest.mark.parametrize("token", sorted(BEST_EFFORT_TOKENS))
def test_a_best_effort_token_is_never_a_pass_wherever_it_appears(token: str) -> None:
    """Defense in depth: even a ``completed`` state with the token only as the job reason."""

    for kwargs in ({"reason_code": token}, {"reason_code": None, "defect_reasons": (token,)}):
        label = edit_label_for("completed", **kwargs)  # type: ignore[arg-type]
        assert label.label != LABEL_PASSED and not label.is_pass
        assert token in label.reason_codes and REASON_COMPLETED_WITH_DEFECTS in label.reason_codes
    unverified = edit_label_for("completed_unverified", reason_code=token, defect_reasons=(token,))
    assert unverified.label == LABEL_UNVERIFIED and unverified.reason_codes == (token,)


tokens = st.sampled_from(sorted(BEST_EFFORT_TOKENS))
other_reasons = st.from_regex(r"[a-z][a-z0-9_]{0,30}", fullmatch=True)


@given(
    state=st.sampled_from(["completed", "completed_unverified", "awaiting_candidate_review"]),
    token=tokens,
    placement=st.sampled_from(["reason", "defect", "both"]),
    extra=st.lists(other_reasons, max_size=3, unique=True).map(tuple),
    unmet_available=st.booleans(),
    certified=st.booleans(),
    readable=st.booleans(),
    soft_guide=st.booleans(),
)
def test_property_a_best_effort_input_never_yields_passed(
    state: str,
    token: str,
    placement: str,
    extra: tuple[str, ...],
    unmet_available: bool,
    certified: bool,
    readable: bool,
    soft_guide: bool,
) -> None:
    label = edit_label_for(
        state,  # type: ignore[arg-type]
        reason_code=token if placement in {"reason", "both"} else None,
        defect_reasons=(*((token,) if placement in {"defect", "both"} else ()), *extra),
        unmet_list_available=unmet_available,
        composite_certified=certified,
        report_readable=readable,
        soft_guide_mask=soft_guide,
    )
    assert label.label != LABEL_PASSED and not label.is_pass
    assert token in label.reason_codes
