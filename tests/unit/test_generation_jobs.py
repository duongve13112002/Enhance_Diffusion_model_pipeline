"""Durable generation job store: idempotency, transitions, recovery, artifacts, integrity.

Fail-closed invariant: a job has exactly one terminal state, written by one winner; a pass
needs its proof; artifact bytes are served only after re-hashing against the committed digest;
every file stays under the validated project root.
"""

from __future__ import annotations

import hashlib
import sqlite3
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from image_correction.generation_jobs import (
    MAX_RECORD_BYTES,
    TERMINAL_STATES,
    GenerationArtifactError,
    GenerationJobConflictError,
    GenerationJobState,
    GenerationJobStore,
    GenerationJobStoreError,
    GenerationStoreLimits,
    legal_transition,
    new_job_id,
    read_verified_bundle,
)
from image_correction.generation_pipeline import _Run, _SupersededError
from tests.sqlite_support import TEST_SQLITE_POLICY
from tests.unit.auto_reference_doubles import NOW
from tests.unit.generation_pipeline_doubles import build_store, make_service
from tests.unit.test_generation_pipeline_failures import (
    dated,
    finished,
    retrieval_setup,
)

State = GenerationJobState
DIGEST = "a" * 64
OTHER = "b" * 64
LATER = NOW + timedelta(minutes=5)


@pytest.mark.asyncio
async def test_runner_advance_is_atomic_with_concurrent_progress(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings, stages, _ = retrieval_setup()
    service, _, store = dated(tmp_path, settings, stages)
    job, _ = create(store)
    read = store.get_job
    raced = 0

    def read_before_progress(job_id: str) -> Any:
        nonlocal raced
        stale = read(job_id)
        raced += 1
        store.merge_record(job_id, expected_resumes=0, record_update={"raced": raced})
        return stale

    monkeypatch.setattr(store, "get_job", read_before_progress)
    run = cast(_Run, SimpleNamespace(job_id=job.job_id, record={}, resumes=0, caps=set()))
    store.request_cancel(job.job_id)
    try:
        await service._advance(run, State.PLANNING, {"advanced": True})
        moved = read(job.job_id)
        assert moved is not None
        assert moved.state is State.PLANNING and moved.cancel_requested
        assert moved.record["advanced"] is True
        assert raced == 0

        store.merge_record(job.job_id, expected_resumes=0, record_update={"resumes": 1})
        with pytest.raises(_SupersededError):
            await service._advance(run, State.GENERATING, {"stale": True})
        run.resumes = 1
        await service._advance(run, State.PLANNING, {"resumed": True})
        resumed = read(job.job_id)
        assert resumed is not None and resumed.state is State.PLANNING
        assert resumed.record["resumed"] and "stale" not in resumed.record
    finally:
        await service.aclose()


def create(
    store: GenerationJobStore,
    *,
    key: str = "k1",
    actor: str = "a1",
    request: str = DIGEST,
    now: Any = NOW,
    job_id: str | None = None,
) -> tuple[Any, bool]:
    return store.create_job(
        actor_id=actor,
        idempotency_key=key,
        request_sha256=request,
        config_sha256=DIGEST,
        deadline_at=LATER,
        now=now,
        job_id=job_id,
    )


def finalize(store: GenerationJobStore, job_id: str, state: State, **extra: Any) -> Any:
    update = {"pass_proof": {"ok": True}} if state is State.COMPLETED else {}
    return store.finalize(
        job_id,
        expected_version=extra.get("expected_version"),
        terminal_state=state,
        reason_code="done",
        record_update=update,
        now=NOW,
    )


# --- idempotency (ID-05, UN rows) ---------------------------------------------------------------


def test_a_repeated_key_replays_the_same_job_and_a_changed_request_conflicts(
    tmp_path: Path,
) -> None:
    store = build_store(tmp_path)
    job, created = create(store)
    again, created_again = create(store)
    assert created and not created_again and again.job_id == job.job_id
    with pytest.raises(GenerationJobConflictError) as raised:
        create(store, request=OTHER)
    assert raised.value.code == "idempotency_key_reused"
    assert (
        store.lookup_replay(
            actor_id="a1", idempotency_key="k1", request_sha256=DIGEST, now=NOW
        ).job_id
        == job.job_id
    )
    with pytest.raises(GenerationJobConflictError):
        store.lookup_replay(actor_id="a1", idempotency_key="k1", request_sha256=OTHER, now=NOW)
    assert (
        store.lookup_replay(actor_id="a1", idempotency_key="unseen", request_sha256=DIGEST, now=NOW)
        is None
    )


def test_the_idempotency_key_is_scoped_to_the_actor(tmp_path: Path) -> None:
    store = build_store(tmp_path)
    first, _ = create(store, actor="a1")
    second, created = create(store, actor="a2", request=OTHER)
    assert created and second.job_id != first.job_id
    # Each actor replays only its own job; the other actor's digest conflicts, never leaks.
    replay = store.lookup_replay(actor_id="a2", idempotency_key="k1", request_sha256=OTHER, now=NOW)
    assert replay.job_id == second.job_id
    with pytest.raises(GenerationJobConflictError):
        store.lookup_replay(actor_id="a2", idempotency_key="k1", request_sha256=DIGEST, now=NOW)


def test_an_expired_key_is_released_and_starts_a_new_job(tmp_path: Path) -> None:
    store = build_store(tmp_path, idempotency_ttl_seconds=60)
    first, _ = create(store)
    assert (
        store.lookup_replay(
            actor_id="a1",
            idempotency_key="k1",
            request_sha256=DIGEST,
            now=NOW + timedelta(seconds=59),
        )
        is not None
    )
    late = NOW + timedelta(seconds=60)
    assert (
        store.lookup_replay(actor_id="a1", idempotency_key="k1", request_sha256=DIGEST, now=late)
        is None
    )
    second, created = create(store, now=late, request=OTHER)
    assert created and second.job_id != first.job_id


@pytest.mark.parametrize("key", ["", " ", "a b", "../x", "k" * 129, "é", "-lead", "a\x00b"])
def test_unsafe_idempotency_keys_are_refused(tmp_path: Path, key: str) -> None:
    store = build_store(tmp_path)
    with pytest.raises(ValueError, match="idempotency_key"):
        create(store, key=key)
    assert store.count_open() == 0


def test_job_ids_are_server_generated_lowercase_hex(tmp_path: Path) -> None:
    store = build_store(tmp_path)
    assert new_job_id() != new_job_id()
    for bad in ("../escape", "gen-ABC", "gen-" + "g" * 24, "x"):
        with pytest.raises(ValueError, match="job_id"):
            create(store, job_id=bad)
    job, _ = create(store)
    assert job.job_id.startswith("gen-") and len(job.job_id) == 28


# --- transitions and the terminal invariant (single writer) ---------------------------------------


def test_transitions_are_forward_only_compare_and_set(tmp_path: Path) -> None:
    store = build_store(tmp_path)
    job, _ = create(store)
    moved = store.transition(job.job_id, expected_version=job.version, to_state=State.PLANNING)
    with pytest.raises(GenerationJobConflictError) as stale:
        store.transition(job.job_id, expected_version=job.version, to_state=State.RETRIEVING)
    assert stale.value.code == "job_version_stale"
    with pytest.raises(GenerationJobStoreError):
        store.transition(job.job_id, expected_version=moved.version, to_state=State.ACCEPTED)
    with pytest.raises(GenerationJobStoreError) as terminal:
        store.transition(job.job_id, expected_version=moved.version, to_state=State.FAILED)
    assert terminal.value.code == "use_finalize_for_terminal_states"
    assert legal_transition(State.ACCEPTED, State.GENERATING)
    assert not legal_transition(State.GENERATING, State.PLANNING)
    assert not any(legal_transition(old, new) for old in TERMINAL_STATES for new in State)


def test_completed_requires_a_pass_proof_and_a_terminal_job_never_changes(tmp_path: Path) -> None:
    store = build_store(tmp_path)
    job, _ = create(store)
    for update in (None, {}, {"pass_proof": None}, {"pass_proof": {}}):
        with pytest.raises(GenerationJobStoreError) as refused:
            store.finalize(
                job.job_id,
                expected_version=None,
                terminal_state=State.COMPLETED,
                reason_code="done",
                record_update=update,
                now=NOW,
            )
        assert refused.value.code == "completed_requires_pass_proof"
    assert store.get_job(job.job_id).state is State.ACCEPTED
    done, applied = finalize(store, job.job_id, State.COMPLETED)
    assert applied and done.state is State.COMPLETED and done.terminal_at == NOW
    # A late writer loses: exactly one terminal state is ever written.
    kept, applied = finalize(store, job.job_id, State.CANCELLED)
    assert not applied and kept.state is State.COMPLETED
    with pytest.raises(GenerationJobConflictError):
        finalize(store, job.job_id, State.FAILED, expected_version=done.version)
    with pytest.raises(GenerationJobStoreError):
        finalize(store, job.job_id, State.PLANNING)


def test_a_database_trigger_refuses_changes_that_bypass_the_store(tmp_path: Path) -> None:
    store = build_store(tmp_path)
    job, _ = create(store)
    finalize(store, job.job_id, State.FAILED)
    connection = sqlite3.connect(store.database_path, isolation_level=None)
    try:
        for statement in (
            "UPDATE generation_jobs SET state = 'completed' WHERE job_id = ?",
            "DELETE FROM generation_jobs WHERE job_id = ?",
        ):
            with pytest.raises(sqlite3.DatabaseError):
                connection.execute(statement, (job.job_id,))
    finally:
        connection.close()
    other, _ = create(store, key="k2")
    connection = sqlite3.connect(store.database_path, isolation_level=None)
    try:
        with pytest.raises(sqlite3.DatabaseError):
            connection.execute(
                "UPDATE generation_jobs SET state = 'bogus' WHERE job_id = ?", (other.job_id,)
            )
    finally:
        connection.close()
    assert store.get_job(job.job_id).state is State.FAILED


def test_a_cancel_request_is_recorded_once_and_ignored_on_a_terminal_job(tmp_path: Path) -> None:
    store = build_store(tmp_path)
    job, _ = create(store)
    flagged = store.request_cancel(job.job_id)
    assert flagged.cancel_requested and store.request_cancel(job.job_id).version == flagged.version
    done, _ = finalize(store, job.job_id, State.CANCELLED)
    after = store.request_cancel(job.job_id)
    assert after.terminal and after.version == done.version


def test_count_open_ignores_terminal_jobs(tmp_path: Path) -> None:
    store = build_store(tmp_path)
    first, _ = create(store, key="k1")
    create(store, key="k2")
    assert store.count_open() == 2
    finalize(store, first.job_id, State.TIMED_OUT)
    assert store.count_open() == 1


# --- recovery (PM-2: no automatic resume) ---------------------------------------------------------


def test_recovery_turns_every_open_job_into_a_terminal_non_pass(tmp_path: Path) -> None:
    store = build_store(tmp_path)
    plain, _ = create(store, key="plain")
    waiting, _ = create(store, key="waiting")
    done, _ = create(store, key="done")
    changed, _ = store.create_job(
        actor_id="a1",
        idempotency_key="changed",
        request_sha256=DIGEST,
        config_sha256=OTHER,
        deadline_at=LATER,
        now=NOW,
    )
    finalize(store, done.job_id, State.CANCELLED)
    verifying = store.transition(
        waiting.job_id, expected_version=waiting.version, to_state=State.VERIFYING
    )
    store.transition(
        waiting.job_id, expected_version=verifying.version, to_state=State.AWAITING_SELECTION
    )

    result = {
        item[0]: item[1:] for item in store.recover_interrupted(now=NOW, config_sha256=DIGEST)
    }
    # Decision 245 (fail): a job interrupted while a stage ran ends failed; a job that only
    # waits for a manual selection runs nothing, so it is left open for the service.
    assert result == {
        plain.job_id: (State.FAILED, "interrupted"),
        changed.job_id: (State.FAILED, "config_changed"),
    }
    assert store.count_open() == 1 and store.get_job(done.job_id).state is State.CANCELLED
    assert store.get_job(waiting.job_id).state is State.AWAITING_SELECTION
    assert [item.job_id for item in store.waiting_selection_jobs()] == [waiting.job_id]
    assert State.COMPLETED not in {state for state, _ in result.values()}
    assert store.get_job(plain.job_id).record == {"recovered": True, "failure": "interrupted"}
    # Idempotent: a second restart finds nothing left to recover (the wait stays open).
    assert store.recover_interrupted(now=LATER, config_sha256=DIGEST) == ()
    assert store.get_job(waiting.job_id).state is State.AWAITING_SELECTION


def test_recovery_after_the_deadline_is_timed_out(tmp_path: Path) -> None:
    store = build_store(tmp_path)
    expired, _ = create(store)
    recovered = store.recover_interrupted(now=LATER, config_sha256=DIGEST)
    assert recovered == ((expired.job_id, State.TIMED_OUT, "deadline_exceeded"),)


def test_recovery_before_the_deadline_is_interrupted_and_pages_are_bounded(tmp_path: Path) -> None:
    store = build_store(tmp_path, max_recovery_jobs=2)
    ids = [create(store, key=f"k{index}")[0].job_id for index in range(5)]
    recovered = store.recover_interrupted(now=NOW, config_sha256=DIGEST)
    assert sorted(item[0] for item in recovered) == sorted(ids)
    assert {(item[1], item[2]) for item in recovered} == {(State.FAILED, "interrupted")}
    assert all(
        store.get_job(item).record == {"recovered": True, "failure": "interrupted"} for item in ids
    )


# --- artifacts ------------------------------------------------------------------------------------


def test_artifacts_are_content_addressed_rehashed_on_read_and_never_overwritten(
    tmp_path: Path,
) -> None:
    store = build_store(tmp_path)
    job, _ = create(store)
    data = b"candidate-bytes"
    artifact = store.add_artifact(job.job_id, "candidate", 0, data, media_type="image/png")
    assert artifact.sha256 == hashlib.sha256(data).hexdigest() and artifact.byte_size == len(data)
    assert store.add_artifact(job.job_id, "candidate", 0, data, media_type="image/png") == artifact
    with pytest.raises(GenerationJobConflictError) as taken:
        store.add_artifact(job.job_id, "candidate", 0, b"other", media_type="image/png")
    assert taken.value.code == "artifact_ordinal_taken"
    assert store.read_artifact(job.job_id, "candidate", 0)[0] == data
    path = store.artifact_root / artifact.relative_path
    assert path.is_file() and tmp_path.resolve() in path.resolve().parents
    path.write_bytes(b"tampered-bytes")
    with pytest.raises(GenerationArtifactError) as tampered:
        store.read_artifact(job.job_id, "candidate", 0)
    assert tampered.value.code == "artifact_tampered"
    path.write_bytes(data[:-1] + b"X")
    with pytest.raises(GenerationArtifactError) as same_size:
        store.read_artifact(job.job_id, "candidate", 0)
    assert same_size.value.code == "artifact_tampered"
    path.unlink()
    with pytest.raises(GenerationArtifactError) as missing:
        store.read_artifact(job.job_id, "candidate", 0)
    assert missing.value.code == "artifact_missing"
    with pytest.raises(GenerationArtifactError) as unknown:
        store.read_artifact(job.job_id, "candidate", 9)
    assert unknown.value.code == "artifact_unknown"


@pytest.mark.parametrize(
    ("kind", "media", "ordinal", "data"),
    [
        ("secret", "image/png", 0, b"x"),
        ("candidate", "text/html", 0, b"x"),
        ("candidate", "image/png", -1, b"x"),
        ("candidate", "image/png", 0, b""),
        ("candidate", "image/png", 0, "text"),
    ],
)
def test_invalid_artifact_arguments_are_refused(
    tmp_path: Path, kind: str, media: str, ordinal: int, data: Any
) -> None:
    store = build_store(tmp_path)
    job, _ = create(store)
    with pytest.raises(ValueError, match="artifact"):
        store.add_artifact(job.job_id, kind, ordinal, data, media_type=media)
    assert store.artifacts(job.job_id) == ()


def test_retention_purges_image_bytes_but_keeps_the_evidence_documents(tmp_path: Path) -> None:
    store = build_store(tmp_path, retention_seconds=120)
    job, _ = create(store)
    store.add_artifact(job.job_id, "candidate", 0, b"img", media_type="image/png")
    store.add_artifact(job.job_id, "reference", 0, b"ref", media_type="image/png")
    store.add_artifact(job.job_id, "request_image", 0, b"in", media_type="image/jpeg")
    store.add_artifact(job.job_id, "verdicts", 0, b"{}", media_type="application/json")
    assert store.sweep_expired(LATER) == 0  # an open job has no purge time yet
    finalize(store, job.job_id, State.FAILED)
    assert store.sweep_expired(NOW + timedelta(seconds=119)) == 0
    assert store.sweep_expired(NOW + timedelta(seconds=120)) == 3
    for kind in ("candidate", "reference", "request_image"):
        with pytest.raises(GenerationArtifactError) as purged:
            store.read_artifact(job.job_id, kind, 0)
        assert purged.value.code == "artifact_purged"
    assert store.read_artifact(job.job_id, "verdicts", 0)[0] == b"{}"
    assert store.sweep_expired(LATER + timedelta(days=1)) == 0


def test_a_purge_time_set_at_write_is_honoured(tmp_path: Path) -> None:
    store = build_store(tmp_path)
    job, _ = create(store)
    store.add_artifact(
        job.job_id,
        "candidate",
        0,
        b"img",
        media_type="image/png",
        purge_at=NOW + timedelta(seconds=1),
    )
    assert store.sweep_expired(NOW + timedelta(seconds=1)) == 1


# --- containment and limits -----------------------------------------------------------------------


def test_store_paths_outside_the_project_root_are_refused(tmp_path: Path) -> None:
    limits = GenerationStoreLimits(5_000, 60, 60, 10, "fail", 2, max_resumes_bound=10)
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside"
    with pytest.raises(GenerationJobStoreError) as refused:
        GenerationJobStore(
            root, outside / "jobs.sqlite3", root / "artifacts", limits, TEST_SQLITE_POLICY
        )
    assert refused.value.code == "store_path_outside_project"
    with pytest.raises(GenerationJobStoreError) as other:
        GenerationJobStore(root, root / "jobs.sqlite3", outside, limits, TEST_SQLITE_POLICY)
    assert other.value.code == "store_path_outside_project"
    with pytest.raises(GenerationJobStoreError) as same:
        GenerationJobStore(root, root / "same", root / "same", limits, TEST_SQLITE_POLICY)
    assert same.value.code == "store_paths_must_differ"
    assert not outside.exists()


@pytest.mark.parametrize(
    "values",
    [
        (0, 60, 60, 10, "fail", 2),
        (5_000, 0, 60, 10, "fail", 2),
        (5_000, 60, -1, 10, "fail", 2),
        (5_000, 60, 0, 10, "fail", 2),
        (5_000, 60, 60, 0, "fail", 2),
        (True, 60, 60, 10, "fail", 2),
        (5_000, 60.5, 60, 10, "fail", 2),
        (5_000, 60, 60, 10, "pause", 2),
        (5_000, 60, 60, 10, None, 2),
        (5_000, 60, 60, 10, "resume", -1),
        (5_000, 60, 60, 10, "resume", True),
        (5_000, 60, 60, 10, "resume", 2.0),
    ],
)
def test_invalid_store_limits_are_refused(values: tuple[Any, ...]) -> None:
    with pytest.raises(ValueError, match="limits"):
        GenerationStoreLimits(*values, max_resumes_bound=10)


def test_resume_limit_has_no_source_ceiling() -> None:
    # A value above the former safety bound of 10 is a profile choice (decision 315).
    assert (
        GenerationStoreLimits(
            5_000, 60, 60, 10, "resume", 25, max_resumes_bound=25
        ).max_resumes_per_job
        == 25
    )


def test_the_store_writes_nothing_outside_its_root(tmp_path: Path) -> None:
    root = tmp_path / "root"
    store = build_store(root)
    job, _ = create(store)
    store.add_artifact(job.job_id, "candidate", 0, b"img", media_type="image/png")
    finalize(store, job.job_id, State.FAILED)
    store.sweep_expired(LATER + timedelta(days=1))
    assert {item.name for item in tmp_path.iterdir()} == {"root"}


# --- N2: a stored bundle is re-verified before it is served ---------------------------------------


@pytest.mark.asyncio
async def test_n2_a_rewritten_bundle_is_an_integrity_error_never_a_served_result(
    tmp_path: Path,
) -> None:
    settings, stages, _ = retrieval_setup()
    service, _, store = dated(tmp_path, settings, stages)
    job = await finished(service, n=1)
    bundle = read_verified_bundle(store, job.job_id)
    assert bundle.job_id == job.job_id and bundle.sha256 == job.record["retrieval"]["bundle_sha256"]
    artifact = store.artifacts(job.job_id, "bundle")[0]
    path = store.artifact_root / artifact.relative_path
    original = path.read_bytes()
    # A consistent rewrite (new digest, same shape) changes the bytes the row committed.
    path.write_bytes(original.replace(b'"local"', b'"locax"'))
    with pytest.raises(GenerationArtifactError):
        read_verified_bundle(store, job.job_id)
    path.write_bytes(original)
    assert read_verified_bundle(store, job.job_id).sha256 == bundle.sha256
    with pytest.raises(GenerationArtifactError) as unknown:
        read_verified_bundle(store, "gen-" + "0" * 24)
    assert unknown.value.code == "job_unknown"
    await service.aclose()


@pytest.mark.asyncio
async def test_n2_a_genuine_bundle_that_the_job_head_never_recorded_is_not_served(
    tmp_path: Path,
) -> None:
    """The bundle digest is unkeyed: a well-formed bundle needs the digest frozen in the job
    record, or any rewrite that keeps the same job id would be served."""

    settings, stages, _ = retrieval_setup()
    service, _, store = dated(tmp_path / "a", settings, stages)
    job = await finished(service, n=1)
    genuine, _ = store.read_artifact(job.job_id, "bundle", 0)
    other = build_store(tmp_path / "b")
    head, _ = create(other, job_id=job.job_id)
    other.add_artifact(head.job_id, "bundle", 0, genuine, media_type="application/json")
    with pytest.raises(GenerationArtifactError) as unrecorded:
        read_verified_bundle(other, head.job_id)
    assert unrecorded.value.code == "bundle_integrity_failed"
    await service.aclose()


def test_make_service_uses_a_store_inside_the_given_root(tmp_path: Path) -> None:
    service, _, store = make_service(tmp_path)
    assert tmp_path.resolve() in store.database_path.resolve().parents
    del service


# --- interruption policy, record bound, retention floor (attempt 2) -----------------------------


def test_the_resume_policy_is_accepted_with_its_resume_budget(tmp_path: Path) -> None:
    store = build_store(tmp_path, interruption_policy="resume", max_resumes_per_job=5)
    assert store.limits.interruption_policy == "resume"
    assert store.limits.max_resumes_per_job == 5


def test_recovery_of_a_record_at_its_bound_still_ends_the_job(tmp_path: Path) -> None:
    store = build_store(tmp_path)
    job, _ = create(store)
    filler = "x" * (MAX_RECORD_BYTES - 30)
    nearly_full = store.transition(
        job.job_id,
        expected_version=job.version,
        to_state=State.PLANNING,
        record_update={"f": filler},
    )
    assert nearly_full.state is State.PLANNING
    # "recovered" and "failure" no longer fit next to the filler: the record is replaced.
    recovered = store.recover_interrupted(now=NOW, config_sha256=DIGEST)
    assert recovered == ((job.job_id, State.FAILED, "interrupted"),)
    final = store.get_job(job.job_id)
    assert final.state is State.FAILED and final.record == {
        "recovered": True,
        "failure": "interrupted",
    }
    assert store.count_open() == 0


def test_a_terminal_write_can_replace_an_oversized_record(tmp_path: Path) -> None:
    store = build_store(tmp_path)
    job, _ = create(store)
    big = {"blob": "y" * (MAX_RECORD_BYTES + 1)}
    with pytest.raises(GenerationJobStoreError) as refused:
        store.finalize(
            job.job_id,
            expected_version=None,
            terminal_state=State.FAILED,
            reason_code="x_failed",
            record_update=big,
            now=NOW,
        )
    assert refused.value.code == "record_too_large"
    assert store.get_job(job.job_id).state is State.ACCEPTED
    done, applied = store.finalize(
        job.job_id,
        expected_version=None,
        terminal_state=State.FAILED,
        reason_code="x_failed",
        record_update={"failure": "x_failed"},
        now=NOW,
        replace_record=True,
    )
    assert applied and done.record == {"failure": "x_failed"}


def test_the_store_clock_stamps_updates(tmp_path: Path) -> None:
    root = tmp_path
    store = GenerationJobStore(
        root,
        root / "jobs.sqlite3",
        root / "artifacts",
        GenerationStoreLimits(5_000, 60, 60, 10, "fail", 2, max_resumes_bound=10),
        TEST_SQLITE_POLICY,
        clock=lambda: LATER,
    )
    job, _ = create(store)
    moved = store.transition(job.job_id, expected_version=job.version, to_state=State.PLANNING)
    assert moved.updated_at == LATER
