"""The store side of a generation resume (R-241, decision 246 d): claim, fence and listing.

Real SQLite store, no stage runs. Pre-mortem rows pinned here: RC-01 (two restarts claim one
job once), RC-02 (a cancel between listing and claiming), RC-03 (a superseded writer is
refused), RF-01 (another configuration), RD-01 (the persisted wall-clock deadline) and the
``max_resumes_per_job`` budget with its override.
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from image_correction.generation_jobs import (
    RESUMABLE_STATES,
    GenerationJobConflictError,
    GenerationJobState,
    GenerationJobStore,
)
from tests.unit.auto_reference_doubles import NOW
from tests.unit.generation_pipeline_doubles import build_store
from tests.unit.test_generation_jobs import DIGEST, LATER, OTHER, create, finalize

PNG = b"\x89PNG\r\n\x1a\n-stale-writer-bytes"

State = GenerationJobState


def resuming(tmp_path: Path, **limits: int | str) -> GenerationJobStore:
    return build_store(tmp_path, interruption_policy="resume", **limits)


def open_job(store: GenerationJobStore, state: State = State.GENERATING, key: str = "k1") -> Any:
    job, _ = create(store, key=key)
    if state is State.ACCEPTED:
        return job
    for step in (State.PLANNING, State.RETRIEVING, State.ENHANCING, State.GENERATING):
        job = store.transition(job.job_id, expected_version=job.version, to_state=step)
        if step is state:
            break
    return job


def test_a_resumable_job_is_claimed_once_and_counts_the_resume(tmp_path: Path) -> None:
    store = resuming(tmp_path)
    job = open_job(store)
    claim = store.claim_resume(
        job.job_id, expected_version=job.version, now=NOW, config_sha256=DIGEST
    )
    assert claim.terminal is None
    assert claim.job.state is State.GENERATING
    assert claim.job.record["resumes"] == 1 and claim.job.record["resumed_from"] == "generating"
    assert claim.job.version == job.version + 1


def test_two_concurrent_restarts_claim_one_job_once(tmp_path: Path) -> None:
    """RC-01: both listed the same version; only the first compare-and-set wins."""

    store = resuming(tmp_path)
    job = open_job(store)
    listed = store.resumable_jobs()
    assert [item.job_id for item in listed] == [job.job_id]
    store.claim_resume(
        job.job_id, expected_version=listed[0].version, now=NOW, config_sha256=DIGEST
    )
    with pytest.raises(GenerationJobConflictError) as second:
        store.claim_resume(
            job.job_id, expected_version=listed[0].version, now=NOW, config_sha256=DIGEST
        )
    assert second.value.code == "job_version_stale"
    assert store.get_job(job.job_id).record["resumes"] == 1


def test_a_cancel_between_listing_and_claiming_ends_the_job_cancelled(tmp_path: Path) -> None:
    """RC-02: the cancel flag is read inside the claim itself, not from the stale listing."""

    store = resuming(tmp_path)
    job = open_job(store)
    store.request_cancel(job.job_id)
    current = store.get_job(job.job_id)
    claim = store.claim_resume(
        job.job_id, expected_version=current.version, now=NOW, config_sha256=DIGEST
    )
    assert claim.terminal == (State.CANCELLED, "cancelled_by_caller")
    assert store.get_job(job.job_id).state is State.CANCELLED
    assert "resumes" not in store.get_job(job.job_id).record


def test_a_cancel_after_listing_makes_the_stale_claim_lose(tmp_path: Path) -> None:
    store = resuming(tmp_path)
    job = open_job(store)
    listed = store.resumable_jobs()[0]
    store.request_cancel(job.job_id)
    with pytest.raises(GenerationJobConflictError) as stale:
        store.claim_resume(
            job.job_id, expected_version=listed.version, now=NOW, config_sha256=DIGEST
        )
    assert stale.value.code == "job_version_stale"


def test_a_deadline_that_passed_in_the_downtime_ends_timed_out(tmp_path: Path) -> None:
    """RD-01: the persisted wall-clock deadline, not a fresh monotonic one, decides."""

    store = resuming(tmp_path)
    job = open_job(store)
    claim = store.claim_resume(
        job.job_id, expected_version=job.version, now=LATER, config_sha256=DIGEST
    )
    assert claim.terminal == (State.TIMED_OUT, "deadline_exceeded")
    ended = store.get_job(job.job_id)
    assert ended.state is State.TIMED_OUT and ended.record["failure"] == "deadline_exceeded"


def test_another_configuration_ends_the_job_failed_config_changed(tmp_path: Path) -> None:
    """RF-01."""

    store = resuming(tmp_path)
    job = open_job(store)
    claim = store.claim_resume(
        job.job_id, expected_version=job.version, now=NOW, config_sha256=OTHER
    )
    assert claim.terminal == (State.FAILED, "config_changed")


@pytest.mark.parametrize("budget", [0, 1, 2, 5])
def test_the_resume_budget_is_enforced_and_overridable(tmp_path: Path, budget: int) -> None:
    store = resuming(tmp_path, max_resumes_per_job=budget)
    job = open_job(store)
    version = job.version
    for expected in range(1, budget + 1):
        claim = store.claim_resume(
            job.job_id, expected_version=version, now=NOW, config_sha256=DIGEST
        )
        assert claim.terminal is None and claim.job.record["resumes"] == expected
        version = claim.job.version
    last = store.claim_resume(job.job_id, expected_version=version, now=NOW, config_sha256=DIGEST)
    assert last.terminal == (State.FAILED, "max_resumes_exceeded")
    assert store.get_job(job.job_id).record["failure"] == "max_resumes_exceeded"


@pytest.mark.parametrize(
    "state", [State.ACCEPTED, State.PLANNING, State.RETRIEVING, State.ENHANCING, State.GENERATING]
)
def test_every_pre_verification_stage_is_listed_and_claimable(tmp_path: Path, state: State) -> None:
    store = resuming(tmp_path)
    job = open_job(store, state)
    assert state in RESUMABLE_STATES
    assert {item.job_id for item in store.resumable_jobs()} >= {job.job_id}


@pytest.mark.parametrize(
    "state",
    [State.AWAITING_SELECTION, State.CORRECTING],
)
def test_a_stage_outside_the_allowlist_is_never_listed_or_claimable(
    tmp_path: Path, state: State
) -> None:
    """Fail-closed allowlist: waiting and correcting jobs are not resumable."""

    assert state not in RESUMABLE_STATES
    store = resuming(tmp_path)
    job = open_job(store, State.GENERATING)
    path = [State.VERIFYING, State.AWAITING_SELECTION, State.CORRECTING]
    current = job
    for step in path:
        current = store.transition(current.job_id, expected_version=current.version, to_state=step)
        if step is state:
            break
    assert store.resumable_jobs() == ()
    with pytest.raises(GenerationJobConflictError) as refused:
        store.claim_resume(
            current.job_id, expected_version=current.version, now=NOW, config_sha256=DIGEST
        )
    assert refused.value.code == "job_not_resumable"


def test_a_terminal_job_cannot_be_claimed(tmp_path: Path) -> None:
    store = resuming(tmp_path)
    job = open_job(store)
    finalize(store, job.job_id, State.FAILED)
    with pytest.raises(GenerationJobConflictError) as refused:
        store.claim_resume(job.job_id, expected_version=job.version, now=NOW, config_sha256=DIGEST)
    assert refused.value.code == "job_already_terminal"


def test_the_restart_listing_is_bounded_and_skips_the_tried_ids(tmp_path: Path) -> None:
    store = resuming(tmp_path, max_recovery_jobs=2)
    jobs = [open_job(store, key=f"k{i}") for i in range(3)]
    first = store.resumable_jobs()
    assert [item.job_id for item in first] == [jobs[0].job_id, jobs[1].job_id]
    rest = store.resumable_jobs(exclude=frozenset(item.job_id for item in first))
    assert [item.job_id for item in rest] == [jobs[2].job_id]


def test_recovery_under_resume_ends_only_what_cannot_run(tmp_path: Path) -> None:
    """The deadline, configuration and correction rules hold under either policy."""

    store = resuming(tmp_path)
    live = open_job(store, key="live")
    late, _ = store.create_job(
        actor_id="a1",
        idempotency_key="late",
        request_sha256=DIGEST,
        config_sha256=DIGEST,
        deadline_at=NOW + timedelta(seconds=1),
        now=NOW,
    )
    recovered = store.recover_interrupted(now=NOW + timedelta(seconds=5), config_sha256=DIGEST)
    assert recovered == ((late.job_id, State.TIMED_OUT, "deadline_exceeded"),)
    assert store.get_job(live.job_id).state is State.GENERATING
    # A second call never lists the open job again and never loops on it.
    assert store.recover_interrupted(now=NOW, config_sha256=DIGEST) == ()


# the epoch fence (RC-03)


def test_a_superseded_writer_is_refused_and_the_current_epoch_writes(tmp_path: Path) -> None:
    store = resuming(tmp_path)
    job = open_job(store)
    claim = store.claim_resume(
        job.job_id, expected_version=job.version, now=NOW, config_sha256=DIGEST
    )
    with pytest.raises(GenerationJobConflictError) as zombie:
        store.merge_record(job.job_id, expected_resumes=0, record_update={"progress": {"x": 1}})
    assert zombie.value.code == "job_superseded"
    assert "progress" not in store.get_job(job.job_id).record
    merged = store.merge_record(
        job.job_id, expected_resumes=1, record_update={"progress": {"x": 1}}
    )
    assert merged.record["progress"] == {"x": 1} and merged.record["resumes"] == 1
    assert merged.version == claim.job.version + 1 and merged.state is State.GENERATING


@pytest.mark.parametrize("stale", [0, 2])
def test_a_superseded_writer_cannot_finalize_and_the_current_epoch_can(
    tmp_path: Path, stale: int
) -> None:
    store = resuming(tmp_path)
    job = open_job(store)
    store.claim_resume(job.job_id, expected_version=job.version, now=NOW, config_sha256=DIGEST)
    before = store.get_job(job.job_id)
    with pytest.raises(GenerationJobConflictError) as zombie:
        store.finalize(
            job.job_id,
            expected_version=None,
            terminal_state=State.FAILED,
            reason_code="resume_stale",
            record_update={"resumes": stale, "failure": "resume_stale"},
            now=NOW,
            expected_resumes=stale,
        )
    assert zombie.value.code == "job_superseded"
    assert store.get_job(job.job_id) == before
    ended, applied = store.finalize(
        job.job_id,
        expected_version=None,
        terminal_state=State.FAILED,
        reason_code="resume_current",
        record_update={"failure": "resume_current"},
        now=NOW,
        expected_resumes=1,
    )
    assert applied and ended.state is State.FAILED and ended.record["resumes"] == 1
    # A terminal job is still reported unchanged, whatever epoch the late writer holds.
    again, applied = store.finalize(
        job.job_id,
        expected_version=None,
        terminal_state=State.FAILED,
        reason_code="resume_stale",
        record_update=None,
        now=NOW,
        expected_resumes=0,
    )
    assert not applied and again == ended


@pytest.mark.parametrize("stale", [0, 2])
def test_a_superseded_writer_cannot_index_an_artifact_and_the_current_epoch_can(
    tmp_path: Path, stale: int
) -> None:
    store = resuming(tmp_path)
    job = open_job(store)
    store.claim_resume(job.job_id, expected_version=job.version, now=NOW, config_sha256=DIGEST)
    before = store.get_job(job.job_id)
    with pytest.raises(GenerationJobConflictError) as zombie:
        store.add_artifact(
            job.job_id,
            "candidate",
            0,
            PNG,
            media_type="image/png",
            expected_resumes=stale,
        )
    assert zombie.value.code == "job_superseded"
    assert store.artifacts(job.job_id) == ()
    assert store.get_job(job.job_id) == before
    stored = store.add_artifact(
        job.job_id, "candidate", 0, PNG, media_type="image/png", expected_resumes=1
    )
    assert store.read_artifact(job.job_id, "candidate", 0)[0] == PNG
    # The writer without an epoch is unchanged (the store tests and tools that own no run).
    again = store.add_artifact(job.job_id, "candidate", 0, PNG, media_type="image/png")
    assert again == stored


def test_merging_into_a_terminal_job_is_refused(tmp_path: Path) -> None:
    store = resuming(tmp_path)
    job = open_job(store)
    finalize(store, job.job_id, State.FAILED)
    with pytest.raises(GenerationJobConflictError) as refused:
        store.merge_record(job.job_id, expected_resumes=0, record_update={"a": 1})
    assert refused.value.code == "job_already_terminal"


def test_an_unknown_job_cannot_be_claimed_or_merged(tmp_path: Path) -> None:
    store = resuming(tmp_path)
    with pytest.raises(KeyError):
        store.claim_resume("gen-" + "0" * 24, expected_version=1, now=NOW, config_sha256=DIGEST)
    with pytest.raises(KeyError):
        store.merge_record("gen-" + "0" * 24, expected_resumes=0, record_update={})


def test_the_claim_requires_a_digest_configuration(tmp_path: Path) -> None:
    store = resuming(tmp_path)
    job = open_job(store)
    with pytest.raises(ValueError, match="config_sha256"):
        store.claim_resume(
            job.job_id, expected_version=job.version, now=NOW, config_sha256="not-a-digest"
        )
