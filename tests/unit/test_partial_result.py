"""R3-POLICY-CHOICES decision 321(3): the labelled partial result of an unmet job.

Requirements: R-070, R-072 (unverified is returned, never passed), R-074. A partial result
needs the deployment to permit it and the request to ask; it is delivered
``completed_unverified`` with the verified part, every unmet requirement and never a pass.
Bug classes: a request the deployment did not open; a label without a request; a label that
reads as a pass; verified credit for an untrusted verifier.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_automatic_mode import add_candidate, automatic_running_job, disposition
from test_candidate_coordinator import job_store
from test_correction_runtime import composed_runtime, png_bytes, request

from image_correction.automatic_review import (
    PARTIAL_RESULT_DELIVERED,
    PARTIAL_RESULT_NOTHING_VERIFIED,
    AutomaticReviewError,
    partial_result_requested,
    read_partial_result,
    settle_automatic_exit,
    write_disposition,
)
from image_correction.contracts import CorrectionPolicy
from image_correction.correction_jobs import CorrectionArtifactKind, CorrectionJobState
from image_correction.correction_runtime import CorrectionRuntimeError
from image_correction.generation_correction import verified_automatic_pass


def _request_artifact(store, job_id: str, *, partial: bool) -> None:
    body = json.dumps({"policy": {"allow_partial_result": partial}}).encode()
    store.add_artifact(job_id, CorrectionArtifactKind.REQUEST, "application/json", body)


def _unmet_job(store, job_id: str, *, partial: bool | None, scope: str = "trust_all"):
    job = automatic_running_job(store, job_id)
    if partial is not None:
        _request_artifact(store, job_id, partial=partial)
    add_candidate(store, job_id, 0, satisfied=2, violated=1, unverifiable=1, scope=scope)
    return job


def test_permitted_and_requested_returns_the_verified_part_labelled_partial(project_tmp) -> None:
    store = job_store(project_tmp)
    job = _unmet_job(store, "job-partial-yes", partial=True)
    settled = settle_automatic_exit(
        store, job.job_id, gate_id="G25", reason_code="candidate_routes_exhausted"
    )
    assert settled.state is CorrectionJobState.COMPLETED_UNVERIFIED
    record = disposition(store, job.job_id)
    partial = record["partial_result"]
    assert partial["label"] == "partial" and partial["passed"] is False
    assert partial["verified_requirement_ids"] == ["q0", "q1"]
    # Every unmet requirement is listed: the violated one and the unverifiable one.
    assert partial["unmet_requirement_ids"] == ["q2", "q3"]
    assert partial["candidate_sha256"] == record["delivered_candidate"]["candidate_sha256"]
    assert PARTIAL_RESULT_DELIVERED in record["reason_codes"]
    assert record["passed_automated_checks"] is False
    assert record["terminal_state"] == "completed_unverified"
    assert read_partial_result(store, settled) == partial


def test_permitted_but_not_requested_delivers_no_partial_label(project_tmp) -> None:
    store = job_store(project_tmp)
    for index, partial in enumerate((False, None)):
        job = _unmet_job(store, f"job-partial-no-{index}", partial=partial)
        settled = settle_automatic_exit(
            store, job.job_id, gate_id="G25", reason_code="candidate_routes_exhausted"
        )
        assert settled.state is CorrectionJobState.COMPLETED_UNVERIFIED
        record = disposition(store, job.job_id)
        assert "partial_result" not in record
        assert PARTIAL_RESULT_DELIVERED not in record["reason_codes"]
        assert read_partial_result(store, settled) is None
        assert not partial_result_requested(store, job.job_id)


def test_a_verifier_that_is_not_trusted_gives_no_verified_part(project_tmp) -> None:
    store = job_store(project_tmp)
    job = _unmet_job(store, "job-partial-untrusted", partial=True, scope="model")
    settle_automatic_exit(
        store, job.job_id, gate_id="G25", reason_code="candidate_routes_exhausted"
    )
    partial = disposition(store, job.job_id)["partial_result"]
    assert partial["label"] == "nothing_verified"
    assert partial["verified_requirement_ids"] == []
    assert partial["unmet_requirement_ids"] == ["q2", "q3", "q0", "q1"]
    assert PARTIAL_RESULT_NOTHING_VERIFIED in partial["reason_codes"]


def test_a_partial_result_is_never_a_pass(project_tmp) -> None:
    store = job_store(project_tmp)
    job = _unmet_job(store, "job-partial-pass", partial=True)
    settled = settle_automatic_exit(
        store, job.job_id, gate_id="G25", reason_code="candidate_routes_exhausted"
    )
    artifacts = store.artifacts_for_job(job.job_id)
    assert verified_automatic_pass(store, settled, job.job_id, artifacts, [])[0] is None
    # The job is not completed, so either guard of the writer refuses the pass flag.
    with pytest.raises(AutomaticReviewError, match="pass"):
        write_disposition(
            store,
            settled,
            gate_id="G25",
            outcome="completed_unverified",
            pool=None,
            delivered=None,
            reason_codes=("x_reason",),
            passed_automated_checks=True,
            partial_result={"label": "partial"},
        )


def test_a_partial_record_on_a_failed_job_is_refused(project_tmp) -> None:
    store = job_store(project_tmp)
    job = automatic_running_job(store, "job-partial-failed")
    failed = store.transition(job.job_id, CorrectionJobState.FAILED, expected_etag=job.etag)
    with pytest.raises(AutomaticReviewError, match="never a pass"):
        write_disposition(
            store,
            failed,
            gate_id="G25",
            outcome="terminal",
            pool=None,
            delivered=None,
            reason_codes=("x_reason",),
            passed_automated_checks=False,
            partial_result={"label": "partial"},
        )


@given(
    statuses=st.lists(
        st.sampled_from(["satisfied", "violated", "unverifiable"]), min_size=1, max_size=6
    ),
    trusted=st.booleans(),
)
def test_property_every_applicable_requirement_is_verified_or_unmet(statuses, trusted) -> None:
    """Invariant: verified and unmet partition the applicable requirements; a pass is never set."""

    from image_correction.automatic_review import CandidateRanking, partial_result_record

    ids = [f"q{index}" for index in range(len(statuses))]
    satisfied = tuple(i for i, s in zip(ids, statuses, strict=True) if s == "satisfied")
    unmet = tuple(i for i, s in zip(ids, statuses, strict=True) if s != "satisfied")
    ranking = CandidateRanking(
        ordinal=0,
        service_id="sdxl",
        pipeline_status="not_completed",
        requirements_total=len(ids),
        requirements_satisfied=len(satisfied),
        requirements_violated=0,
        requirements_unverifiable=0,
        mandatory_total=len(ids),
        mandatory_satisfied=len(satisfied),
        mandatory_violated=0,
        mandatory_unverifiable=0,
        preservation_failed=0,
        mandatory_preservation_failed=0,
        preservation_unverifiable=0,
        outside_support_change_ratio=None,
        candidate_sha256="a" * 64,
        result_artifact_id="a",
        result_sha256="0" * 64,
        violated_requirement_ids=(),
        failed_preservation_ids=(),
        verifier={"trusted": trusted},
        satisfied_requirement_ids=satisfied,
        unmet_requirement_ids=unmet,
    )
    record = partial_result_record(ranking, ())
    verified, missing = record["verified_requirement_ids"], record["unmet_requirement_ids"]
    assert sorted([*verified, *missing]) == ids and not set(verified) & set(missing)
    assert record["passed"] is False
    assert (record["label"] == "partial") == bool(verified)
    assert not trusted or set(verified) == set(satisfied)
    assert trusted or verified == []


@pytest.mark.asyncio
async def test_a_deployment_that_does_not_permit_it_refuses_the_request(project_tmp: Path) -> None:
    runtime = composed_runtime(project_tmp)
    source = png_bytes()
    asking = request(source).model_copy(
        update={"policy": CorrectionPolicy(allow_partial_result=True, max_extra_vlm_calls=0)}
    )
    with pytest.raises(CorrectionRuntimeError, match="partial result permission exceeds"):
        runtime.submit(
            asking,
            actor_id="actor-1",
            source_bytes=source,
            source_media_type="image/png",
            reference_bundle=None,
            idempotency_key="partial-policy-rejected",
            evaluated_at=datetime.now(UTC),
        )
    assert runtime.store.get_job(asking.request_id) is None
    await runtime.close()


@pytest.mark.asyncio
async def test_a_permitting_deployment_admits_the_request_and_stores_the_ask(
    project_tmp: Path,
) -> None:
    runtime = composed_runtime(project_tmp, allow_partial_result=True)
    source = png_bytes()
    asking = request(source).model_copy(
        update={"policy": CorrectionPolicy(allow_partial_result=True, max_extra_vlm_calls=0)}
    )
    submission = runtime.submit(
        asking,
        actor_id="actor-1",
        source_bytes=source,
        source_media_type="image/png",
        reference_bundle=None,
        idempotency_key="partial-policy-admitted",
        evaluated_at=datetime.now(UTC),
    )
    assert partial_result_requested(runtime.store, submission.job.job_id)
    await runtime.close()


def test_the_status_response_lists_the_unmet_requirements_and_no_pass(project_tmp) -> None:
    from types import SimpleNamespace

    from image_correction.correction_jobs_api import _job_response, _partial_result

    store = job_store(project_tmp)
    job = _unmet_job(store, "job-partial-status", partial=True)
    settled = settle_automatic_exit(
        store, job.job_id, gate_id="G25", reason_code="candidate_routes_exhausted"
    )
    limits = SimpleNamespace(max_response_bytes=100_000)
    partial = _partial_result(store, settled)
    body = json.loads(_job_response(settled, 200, limits, partial).body)  # type: ignore[arg-type]
    assert body["state"] == "completed_unverified"
    assert body["partial_result"]["label"] == "partial"
    assert body["partial_result"]["passed"] is False
    assert body["partial_result"]["unmet_requirement_ids"] == ["q2", "q3"]
    plain = automatic_running_job(store, "job-partial-status-plain")
    add_candidate(store, plain.job_id, 0, satisfied=1, violated=1)
    done = settle_automatic_exit(
        store, plain.job_id, gate_id="G25", reason_code="candidate_routes_exhausted"
    )
    none = _partial_result(store, done)
    absent = json.loads(_job_response(done, 200, limits, none).body)  # type: ignore[arg-type]
    assert "partial_result" not in absent
