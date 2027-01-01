"""Durable correction job, artifact, recovery, and concurrency tests."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from image_correction.correction_jobs import (
    CandidateAttemptRecord,
    CorrectionArtifactKind,
    CorrectionArtifactRecord,
    CorrectionAuthorizationRecord,
    CorrectionJobConflictError,
    CorrectionJobLimitError,
    CorrectionJobState,
    CorrectionJobStore,
    CorrectionJobStoreError,
    CorrectionStoreLimits,
    DurableCorrectionJob,
    correction_request_digest,
)


def store(
    project_tmp: Path,
    *,
    transaction_records: int = 3,
    retention_seconds: int = 60,
    database_name: str = "jobs.sqlite3",
    max_recovery_jobs: int = 5,
) -> CorrectionJobStore:
    return CorrectionJobStore(
        Path(__file__).resolve().parents[2],
        project_tmp / database_name,
        project_tmp / f"{database_name}.artifacts",
        CorrectionStoreLimits(
            busy_timeout_ms=321,
            handoff_max_attempts=3,
            handoff_retry_backoff_seconds=0.05,
            max_transaction_records=transaction_records,
            max_recovery_jobs=max_recovery_jobs,
            retention_seconds=retention_seconds,
        ),
    )


def create_job(job_store: CorrectionJobStore, job_id: str = "job-1") -> DurableCorrectionJob:
    return job_store.create_job(
        job_id,
        actor_id="actor-1",
        idempotency_key=f"submit-{job_id}",
        request_sha256=hashlib.sha256(job_id.encode()).hexdigest(),
        deadline_at=datetime.now(UTC) + timedelta(minutes=5),
    )[0]


def test_depth_refused_final_report_never_inserts_candidate(project_tmp) -> None:
    job_store = store(project_tmp)
    job = create_job(job_store)
    report, _ = job_store.add_artifact(
        job.job_id,
        CorrectionArtifactKind.FINAL_REPORT,
        "application/json",
        b"[" * 65 + b"0" + b"]" * 65,
    )
    record = CandidateAttemptRecord(
        job_id=job.job_id,
        ordinal=0,
        service_id="sdxl",
        pipeline_status="passed",
        result_sha256=report.sha256,
        result_artifact_id=report.artifact_id,
        raw_candidate_artifact_id=None,
        reason_codes=(),
        production_eligible=True,
        evaluation_only=False,
        reviewable=True,
        created_at=datetime.now(UTC),
    )
    before = job_store._max_seen_generation
    with pytest.raises(CorrectionJobStoreError, match="nesting is invalid"):
        job_store.record_candidate(record)
    assert job_store.candidates_for_job(job.job_id) == ()
    assert job_store._max_seen_generation == before


def test_wal_idempotency_etag_and_append_only_artifacts(project_tmp: Path) -> None:
    job_store = store(project_tmp)
    job, created = job_store.create_job(
        "job-1",
        actor_id="actor-1",
        idempotency_key="submit-1",
        request_sha256="a" * 64,
        deadline_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    replay, replay_created = job_store.create_job(
        "job-1",
        actor_id="actor-1",
        idempotency_key="submit-1",
        request_sha256="a" * 64,
        deadline_at=datetime.now(UTC) + timedelta(minutes=5),
    )

    assert created is True
    assert replay_created is False
    assert replay == job
    assert job_store.journal_mode == "wal"

    queued = job_store.transition(
        job.job_id,
        CorrectionJobState.QUEUED,
        expected_etag=job.etag,
    )
    with pytest.raises(CorrectionJobConflictError, match="ETag"):
        job_store.transition(
            job.job_id,
            CorrectionJobState.PLANNING,
            expected_etag=job.etag,
        )
    assert queued.etag != job.etag

    artifact, artifact_created = job_store.add_artifact(
        job.job_id,
        CorrectionArtifactKind.REQUEST,
        "application/json",
        b'{"request":1}',
    )
    repeated, repeated_created = job_store.add_artifact(
        job.job_id,
        CorrectionArtifactKind.REQUEST,
        "application/json",
        b'{"request":1}',
    )
    assert artifact_created is True
    assert repeated_created is False
    assert repeated == artifact
    assert job_store.read_artifact(artifact.artifact_id) == b'{"request":1}'

    path = job_store.artifact_path(artifact.artifact_id)
    path.write_bytes(b"x" * 1_000_000)
    with pytest.raises(CorrectionJobStoreError, match="integrity"):
        job_store.read_artifact(artifact.artifact_id)

    with (
        closing(sqlite3.connect(job_store.database_path)) as connection,
        connection,
        pytest.raises(sqlite3.IntegrityError, match="immutable"),
    ):
        connection.execute(
            "UPDATE correction_artifacts SET media_type = 'text/plain' WHERE artifact_id = ?",
            (artifact.artifact_id,),
        )


def test_artifact_write_rejects_replaced_job_directory_link(project_tmp: Path) -> None:
    job_store = store(project_tmp)
    job = create_job(job_store)
    job_directory = job_store.artifact_root / job.job_id
    outside = project_tmp / "link-target"
    outside.mkdir()
    try:
        job_directory.symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("directory links are unavailable on this test host")

    with pytest.raises(CorrectionJobStoreError, match="cannot be a link"):
        job_store.add_artifact(
            job.job_id,
            CorrectionArtifactKind.REQUEST,
            "application/json",
            b'{"request":1}',
        )
    assert tuple(outside.iterdir()) == ()


def test_artifact_write_rejects_same_size_staging_replacement_after_close(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    job_store = store(project_tmp, database_name="artifact-staging-swap.sqlite3")
    job = create_job(job_store, "artifact-staging-swap")
    trusted = b"trusted"
    hostile = b"hostile"
    replacement = project_tmp / "hostile-staging-replacement.blob"
    replacement.write_bytes(hostile)
    original_close = os.close
    replaced_path = None

    def replace_staging_after_close(descriptor: int) -> None:
        nonlocal replaced_path
        original_close(descriptor)
        if replaced_path is None:
            staging_paths = tuple(job_store.artifact_root.glob(".artifact-*.tmp"))
            assert len(staging_paths) == 1
            replaced_path = staging_paths[0]
            os.replace(replacement, replaced_path)

    monkeypatch.setattr(os, "close", replace_staging_after_close)
    with pytest.raises(CorrectionJobStoreError, match="staging path changed"):
        job_store.add_artifact(
            job.job_id,
            CorrectionArtifactKind.REQUEST,
            "application/octet-stream",
            trusted,
        )

    assert replaced_path is not None
    assert replaced_path.read_bytes() == hostile
    digest = hashlib.sha256(trusted).hexdigest()
    assert not (job_store.artifact_root / job.job_id / f"request-{digest}.blob").exists()
    assert job_store.artifacts_for_job(job.job_id) == ()


def test_database_parent_replacement_is_rejected_before_reopen(project_tmp: Path) -> None:
    database_parent = project_tmp / "database-live"
    database_parent.mkdir()
    job_store = CorrectionJobStore(
        Path(__file__).resolve().parents[2],
        database_parent / "jobs.sqlite3",
        project_tmp / "database-parent-artifacts",
        CorrectionStoreLimits(
            busy_timeout_ms=321,
            handoff_max_attempts=3,
            handoff_retry_backoff_seconds=0.05,
            max_transaction_records=2,
            max_recovery_jobs=5,
            retention_seconds=60,
        ),
    )
    moved = project_tmp / "database-moved"
    database_parent.rename(moved)
    database_parent.mkdir()

    with pytest.raises(CorrectionJobStoreError, match="parent changed after startup"):
        job_store.get_job("missing-job")
    assert not (database_parent / "jobs.sqlite3").exists()


def test_database_atomic_replacement_cannot_reset_job_state(project_tmp: Path) -> None:
    job_store = store(project_tmp, database_name="identity-live.sqlite3")
    job = create_job(job_store, "identity-job")
    replacement = store(project_tmp, database_name="identity-empty.sqlite3")
    assert replacement.get_job(job.job_id) is None

    os.replace(replacement.database_path, job_store.database_path)
    with pytest.raises(CorrectionJobStoreError, match="changed after startup"):
        job_store.get_job(job.job_id)

    current = job_store.database_path.lstat()
    job_store._database_identity = (current.st_dev, current.st_ino)
    with pytest.raises(CorrectionJobStoreError, match="instance changed"):
        job_store.get_job(job.job_id)


def test_database_schema_four_migrates_identity_and_newer_schema_is_rejected(
    project_tmp: Path,
) -> None:
    original = store(project_tmp, database_name="schema-migration.sqlite3")
    job = create_job(original, "migration-job")
    with closing(sqlite3.connect(original.database_path)) as connection, connection:
        # A schema 4 file predates the generation counter and the commit token table.
        connection.execute("DROP TRIGGER correction_commit_tokens_no_update")
        connection.execute("DROP TRIGGER correction_commit_tokens_no_delete")
        connection.execute("DROP TABLE correction_commit_tokens")
        connection.execute(
            "UPDATE correction_store_meta "
            "SET schema_version = 4, store_instance_id = NULL, commit_generation = NULL"
        )

    migrated = store(project_tmp, database_name="schema-migration.sqlite3")
    assert migrated.get_job(job.job_id) is not None
    with closing(sqlite3.connect(migrated.database_path)) as connection, connection:
        meta = connection.execute(
            "SELECT schema_version, store_instance_id, commit_generation FROM correction_store_meta"
        ).fetchone()
        connection.execute("UPDATE correction_store_meta SET schema_version = 11")
    assert meta is not None
    assert meta[0] == 10
    assert isinstance(meta[1], str) and len(meta[1]) == 32
    assert type(meta[2]) is int and meta[2] >= 1

    with pytest.raises(CorrectionJobStoreError, match="schema is incompatible"):
        store(project_tmp, database_name="schema-migration.sqlite3")


def _downgrade_to_schema_five(database_path: Path) -> tuple[int, int]:
    """Rebuild a pre-token (schema 5) database the way the previous release left it."""

    with closing(sqlite3.connect(database_path)) as connection, connection:
        connection.execute("DROP TRIGGER correction_commit_tokens_no_update")
        connection.execute("DROP TRIGGER correction_commit_tokens_no_delete")
        connection.execute("DROP TABLE correction_commit_tokens")
        connection.execute("UPDATE correction_store_meta SET schema_version = 5")
        generation = connection.execute(
            "SELECT commit_generation FROM correction_store_meta"
        ).fetchone()[0]
        jobs = connection.execute("SELECT COUNT(*) FROM correction_jobs").fetchone()[0]
    return int(generation), int(jobs)


def test_schema_five_store_migrates_additively_and_keeps_its_records(project_tmp: Path) -> None:
    original = store(project_tmp, database_name="schema-five.sqlite3")
    job = create_job(original, "schema-five-job")
    artifact, _ = original.add_artifact(
        job.job_id,
        CorrectionArtifactKind.SOURCE_IMAGE,
        "image/png",
        b"schema-five-source",
    )
    before = original.get_job(job.job_id)
    generation, jobs = _downgrade_to_schema_five(original.database_path)

    migrated = store(project_tmp, database_name="schema-five.sqlite3")

    assert migrated.get_job(job.job_id) == before
    assert migrated.read_artifact(artifact.artifact_id) == b"schema-five-source"
    with closing(sqlite3.connect(migrated.database_path)) as connection, connection:
        meta = connection.execute(
            "SELECT schema_version, commit_generation FROM correction_store_meta"
        ).fetchone()
        tokens = connection.execute(
            "SELECT generation, token FROM correction_commit_tokens ORDER BY generation"
        ).fetchall()
        assert connection.execute("SELECT COUNT(*) FROM correction_jobs").fetchone()[0] == jobs
    assert meta[0] == 10
    assert meta[1] == generation + 1
    # Only the migration commit has a token; earlier generations stay unverifiable.
    assert [row[0] for row in tokens] == [generation + 1]
    assert len(tokens[0][1]) == 32


def test_schema_six_store_without_its_current_token_fails_closed(project_tmp: Path) -> None:
    original = store(project_tmp, database_name="token-missing.sqlite3")
    create_job(original, "token-missing-job")
    with closing(sqlite3.connect(original.database_path)) as connection, connection:
        connection.execute("DROP TRIGGER correction_commit_tokens_no_delete")
        connection.execute("DELETE FROM correction_commit_tokens")

    with pytest.raises(CorrectionJobStoreError, match="commit token is missing"):
        store(project_tmp, database_name="token-missing.sqlite3")
    with pytest.raises(CorrectionJobStoreError, match="commit token is missing"):
        original.get_job("token-missing-job")


@pytest.mark.parametrize(
    ("schema_version", "message"),
    [(99, "schema is incompatible"), (6, "commit token is missing")],
    ids=["newer_schema", "schema_six_without_token_table"],
)
def test_unknown_schema_is_refused_before_any_ddl(
    project_tmp: Path,
    schema_version: int,
    message: str,
) -> None:
    """QA P3-1: the autocommitting DDL never runs against a file it cannot open."""

    database_path = project_tmp / f"pre-ddl-{schema_version}.sqlite3"
    with closing(sqlite3.connect(database_path)) as connection, connection:
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute(
            "CREATE TABLE correction_store_meta (schema_version INTEGER PRIMARY KEY, "
            "store_instance_id TEXT, commit_generation INTEGER)"
        )
        connection.execute(
            "INSERT INTO correction_store_meta VALUES (?, ?, 0)",
            (schema_version, "a" * 32),
        )
    connection.close()

    with pytest.raises(CorrectionJobStoreError, match=message):
        store(project_tmp, database_name=database_path.name)
    with closing(sqlite3.connect(database_path)) as connection, connection:
        names = connection.execute("SELECT name FROM sqlite_master ORDER BY name").fetchall()
    connection.close()
    assert names == [("correction_store_meta",)]


def test_older_build_write_without_a_token_is_named_by_generation(project_tmp: Path) -> None:
    """QA P3-2: a build without tokens writing after the upgrade is reported precisely."""

    job_store = store(project_tmp, database_name="older-writer.sqlite3")
    job = create_job(job_store, "older-writer-job")
    with closing(sqlite3.connect(job_store.database_path)) as connection, connection:
        # What a schema-5 process still running after the upgrade does on each commit.
        generation = connection.execute(
            "UPDATE correction_store_meta SET commit_generation = commit_generation + 1 "
            "RETURNING commit_generation"
        ).fetchone()[0]
    connection.close()

    expected = rf"commit token is missing at generation {generation};.*older build"
    with pytest.raises(CorrectionJobStoreError, match=expected):
        job_store.get_job(job.job_id)
    with pytest.raises(CorrectionJobStoreError, match=expected):
        store(project_tmp, database_name="older-writer.sqlite3")


def test_commit_tokens_are_immutable(project_tmp: Path) -> None:
    job_store = store(project_tmp, database_name="token-immutable.sqlite3")
    create_job(job_store, "token-immutable-job")
    with closing(sqlite3.connect(job_store.database_path)) as connection, connection:
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            connection.execute("UPDATE correction_commit_tokens SET token = ?", ("0" * 32,))
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            connection.execute("DELETE FROM correction_commit_tokens")


def _backup(source_path: Path, destination_path: Path) -> None:
    with (
        closing(sqlite3.connect(source_path)) as source,
        source,
        closing(sqlite3.connect(destination_path)) as destination,
        destination,
    ):
        source.backup(destination)


@pytest.mark.parametrize("later_writes", [1, 2])
def test_restored_generation_reached_again_by_another_instance_is_detected(
    project_tmp: Path,
    later_writes: int,
) -> None:
    # P3-1 regression (generation reuse, ABA): the live instance saw generation N.
    # The file is restored to N - 1 in place, and another instance commits until it
    # reaches N (or passes it). A counter-only check accepts that snapshot and the lost
    # commit disappears silently; the per-commit token detects it.
    job_store = store(project_tmp, database_name=f"aba-{later_writes}.sqlite3")
    job = create_job(job_store, f"aba-job-{later_writes}")
    snapshot = project_tmp / f"aba-snapshot-{later_writes}.sqlite3"
    _backup(job_store.database_path, snapshot)
    lost = job_store.transition(
        job.job_id,
        CorrectionJobState.QUEUED,
        expected_etag=job.etag,
    )
    seen_generation = job_store._max_seen_generation
    _backup(snapshot, job_store.database_path)

    other = store(project_tmp, database_name=f"aba-{later_writes}.sqlite3")
    for index in range(later_writes - 1):
        create_job(other, f"aba-other-{later_writes}-{index}")
    assert other._max_seen_generation == seen_generation + later_writes - 1
    restored = other.get_job(job.job_id)
    assert restored is not None and restored.state is not lost.state

    with pytest.raises(CorrectionJobStoreError, match=r"generation was reused \(generation \d+\)"):
        job_store.get_job(job.job_id)


def test_database_disappearance_fails_without_recreating_state(project_tmp: Path) -> None:
    job_store = store(project_tmp, database_name="missing-live.sqlite3")
    create_job(job_store, "missing-job")
    job_store.database_path.unlink()

    with pytest.raises(CorrectionJobStoreError, match="changed after startup"):
        job_store.get_job("missing-job")
    assert not job_store.database_path.exists()


def test_database_path_must_be_a_regular_file(project_tmp: Path) -> None:
    database_directory = project_tmp / "not-a-database.sqlite3"
    database_directory.mkdir()

    with pytest.raises(CorrectionJobStoreError, match="regular file"):
        store(project_tmp, database_name=database_directory.name)


def test_database_open_race_is_mapped_to_store_error(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    job_store = store(project_tmp, database_name="open-race.sqlite3")

    def fail_connect(*args: object, **kwargs: object) -> None:
        raise FileNotFoundError("simulated replacement race")

    monkeypatch.setattr(sqlite3, "connect", fail_connect)
    with pytest.raises(CorrectionJobStoreError, match="opened safely"):
        job_store.get_job("missing-job")


def test_database_instance_is_revalidated_after_each_use(project_tmp: Path) -> None:
    job_store = store(project_tmp, database_name="at-use-identity.sqlite3")

    with (
        pytest.raises(CorrectionJobStoreError, match="instance changed"),
        job_store._connection(),
        closing(sqlite3.connect(job_store.database_path)) as external,
        external,
    ):
        external.execute(
            "UPDATE correction_store_meta SET store_instance_id = ?",
            ("f" * 32,),
        )


def test_same_inode_same_instance_snapshot_rollback_is_rejected(project_tmp: Path) -> None:
    job_store = store(project_tmp, database_name="generation-live.sqlite3")
    job = create_job(job_store, "generation-job")
    snapshot = project_tmp / "generation-snapshot.sqlite3"
    with (
        closing(sqlite3.connect(job_store.database_path)) as source,
        source,
        closing(sqlite3.connect(snapshot)) as destination,
        destination,
    ):
        source.backup(destination)
    job_store.transition(
        job.job_id,
        CorrectionJobState.QUEUED,
        expected_etag=job.etag,
    )
    identity_before = job_store.database_path.lstat()

    with (
        closing(sqlite3.connect(snapshot)) as source,
        source,
        closing(sqlite3.connect(job_store.database_path)) as destination,
        destination,
    ):
        source.backup(destination)
    identity_after = job_store.database_path.lstat()
    assert (identity_after.st_dev, identity_after.st_ino) == (
        identity_before.st_dev,
        identity_before.st_ino,
    )

    with pytest.raises(CorrectionJobStoreError, match="generation moved backwards"):
        job_store.get_job(job.job_id)


def test_concurrent_commits_may_observe_own_generations_out_of_order(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    job_store = store(project_tmp, database_name="generation-concurrent.sqlite3")
    baseline = job_store._max_seen_generation
    first_commit_waiting = threading.Event()
    release_first_commit = threading.Event()
    original_record = job_store._record_committed_generation

    def record_out_of_order(generation: int, **kwargs: str) -> None:
        if generation == baseline + 1:
            first_commit_waiting.set()
            assert release_first_commit.wait(timeout=2)
        original_record(generation, **kwargs)

    monkeypatch.setattr(job_store, "_record_committed_generation", record_out_of_order)
    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(create_job, job_store, "generation-first")
        assert first_commit_waiting.wait(timeout=2)
        second = executor.submit(create_job, job_store, "generation-second")
        try:
            second.result(timeout=2)
        finally:
            release_first_commit.set()
        first.result(timeout=2)

    assert job_store.get_job("generation-first") is not None
    assert job_store.get_job("generation-second") is not None
    assert job_store._max_seen_generation >= baseline + 2


def test_read_snapshot_older_than_a_concurrent_commit_is_not_a_rollback(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Regression for the R2 flaky sibling-cancel test: a reader read the generation,
    # another thread committed and recorded a newer one, and the reader's check then
    # reported a rollback that never happened.
    job_store = store(project_tmp, database_name="generation-reader.sqlite3")
    job = create_job(job_store, "generation-reader")
    reader_fetched = threading.Event()
    commit_recorded = threading.Event()
    paused: list[int] = []
    original_observe = job_store._observe_generation

    def observe_after_concurrent_commit(generation: int, **kwargs: Any) -> None:
        if threading.current_thread().name == "generation-reader" and not paused:
            paused.append(generation)
            reader_fetched.set()
            assert commit_recorded.wait(timeout=5)
        original_observe(generation, **kwargs)

    monkeypatch.setattr(job_store, "_observe_generation", observe_after_concurrent_commit)
    outcome: list[object] = []

    def read() -> None:
        try:
            outcome.append(job_store.get_job(job.job_id))
        except BaseException as error:
            outcome.append(error)

    reader = threading.Thread(target=read, name="generation-reader")
    reader.start()
    try:
        assert reader_fetched.wait(timeout=5)
        queued = job_store.transition(
            job.job_id,
            CorrectionJobState.QUEUED,
            expected_etag=job.etag,
        )
        assert job_store._max_seen_generation > paused[0]
    finally:
        commit_recorded.set()
        reader.join(timeout=5)
    assert not reader.is_alive()
    assert len(outcome) == 1 and not isinstance(outcome[0], BaseException)
    assert job_store.get_job(job.job_id) == queued


def test_artifact_root_replacement_blocks_reads_and_writes(project_tmp: Path) -> None:
    job_store = store(project_tmp, database_name="artifact-root-swap.sqlite3")
    job = create_job(job_store, "artifact-root-swap")
    artifact, _ = job_store.add_artifact(
        job.job_id,
        CorrectionArtifactKind.REQUEST,
        "application/json",
        b'{"request":1}',
    )
    moved = project_tmp / "artifact-root-moved"
    job_store.artifact_root.rename(moved)
    job_store.artifact_root.mkdir()

    with pytest.raises(CorrectionJobStoreError, match="root changed after startup"):
        job_store.read_artifact(artifact.artifact_id)
    with pytest.raises(CorrectionJobStoreError, match="root changed after startup"):
        job_store.add_artifact(
            job.job_id,
            CorrectionArtifactKind.FINAL_REPORT,
            "application/json",
            b'{"report":1}',
        )
    assert tuple(job_store.artifact_root.iterdir()) == ()


def test_idempotency_conflict_and_transaction_bound_fail_closed(project_tmp: Path) -> None:
    job_store = store(project_tmp)
    create_job(job_store)
    with pytest.raises(CorrectionJobConflictError, match="another correction request"):
        job_store.create_job(
            "job-2",
            actor_id="actor-1",
            idempotency_key="submit-job-1",
            request_sha256="f" * 64,
            deadline_at=datetime.now(UTC) + timedelta(minutes=5),
        )

    undersized = store(project_tmp, transaction_records=1, database_name="bounded.sqlite3")
    with pytest.raises(CorrectionJobLimitError, match="transaction"):
        create_job(undersized, "bounded-job")


def test_restart_recovery_pauses_ambiguous_work_and_keeps_safe_queue(project_tmp: Path) -> None:
    job_store = store(project_tmp)
    planning = create_job(job_store, "planning-job")
    planning = job_store.transition(
        planning.job_id,
        CorrectionJobState.QUEUED,
        expected_etag=planning.etag,
    )
    planning = job_store.transition(
        planning.job_id,
        CorrectionJobState.PLANNING,
        expected_etag=planning.etag,
    )
    queued = create_job(job_store, "queued-job")
    queued = job_store.transition(
        queued.job_id,
        CorrectionJobState.QUEUED,
        expected_etag=queued.etag,
    )

    reopened = CorrectionJobStore(
        Path(__file__).resolve().parents[2],
        job_store.database_path,
        job_store.artifact_root,
        CorrectionStoreLimits(
            busy_timeout_ms=321,
            handoff_max_attempts=3,
            handoff_retry_backoff_seconds=0.05,
            max_transaction_records=3,
            max_recovery_jobs=5,
            retention_seconds=60,
        ),
    )
    recovered = reopened.recover_interrupted()

    assert len(recovered) == 1
    assert recovered[0].job_id == planning.job_id
    assert recovered[0].state is CorrectionJobState.NEEDS_REVIEW
    assert recovered[0].reason_code == "restart_after_ambiguous_work"
    assert [item.job_id for item in reopened.runnable_jobs()] == [queued.job_id]


def test_restart_recovers_complete_submission_and_fails_incomplete_one(project_tmp: Path) -> None:
    job_store = store(project_tmp)
    request_bytes = b'{"request":1}'
    source_bytes = b"not-decoded-at-store-boundary"
    complete, _ = job_store.create_job(
        "complete-submission",
        actor_id="actor-1",
        idempotency_key="submit-complete-submission",
        request_sha256=correction_request_digest(request_bytes, source_bytes, b""),
        deadline_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    job_store.add_artifact(
        complete.job_id,
        CorrectionArtifactKind.REQUEST,
        "application/json",
        request_bytes,
    )
    job_store.add_artifact(
        complete.job_id,
        CorrectionArtifactKind.SOURCE_IMAGE,
        "image/png",
        source_bytes,
    )
    incomplete = create_job(job_store, "incomplete-submission")
    missing_bundle = create_job(job_store, "missing-reference-bundle")
    job_store.add_artifact(
        missing_bundle.job_id,
        CorrectionArtifactKind.REQUEST,
        "application/json",
        b'{"schema_version":"0.6","reference_bundle":{"bundle_id":"required"}}',
    )
    job_store.add_artifact(
        missing_bundle.job_id,
        CorrectionArtifactKind.SOURCE_IMAGE,
        "image/png",
        b"source-present-before-crash",
    )

    recovered = job_store.recover_interrupted()
    by_id = {item.job_id: item for item in recovered}

    assert by_id[complete.job_id].state is CorrectionJobState.QUEUED
    assert by_id[complete.job_id].reason_code == "submission_recovered"
    assert by_id[incomplete.job_id].state is CorrectionJobState.FAILED
    assert by_id[incomplete.job_id].reason_code == "incomplete_submission_recovered"
    assert by_id[missing_bundle.job_id].state is CorrectionJobState.FAILED
    assert by_id[missing_bundle.job_id].reason_code == "incomplete_submission_recovered"


def test_submission_finalization_refuses_foreign_bindings_and_an_unqueued_job(
    project_tmp: Path,
) -> None:
    job_store = store(project_tmp)
    request_bytes, source_bytes = b'{"request":1}', b"source"
    job, _ = job_store.create_job(
        "finalize-bindings",
        actor_id="actor-1",
        idempotency_key="exact-key",
        request_sha256=correction_request_digest(request_bytes, source_bytes, b""),
        deadline_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    job_store.add_artifact(
        job.job_id, CorrectionArtifactKind.REQUEST, "application/json", request_bytes
    )
    job_store.add_artifact(
        job.job_id, CorrectionArtifactKind.SOURCE_IMAGE, "image/png", source_bytes
    )
    for snapshot, key in (
        (job, "another-key"),
        (replace(job, actor_id="actor-2"), "exact-key"),
        (replace(job, request_sha256="0" * 64), "exact-key"),
    ):
        with pytest.raises(CorrectionJobConflictError, match="submission binding differs"):
            job_store.finalize_submission(snapshot, idempotency_key=key)
        assert job_store.get_job(job.job_id) == job
    stopped = job_store.transition(job.job_id, CorrectionJobState.CANCELLED, expected_etag=job.etag)
    with pytest.raises(CorrectionJobConflictError, match="ETag is stale"):
        job_store.finalize_submission(job, idempotency_key="exact-key")
    assert job_store.get_job(job.job_id) == stopped
    assert job_store.runnable_jobs() == ()


@pytest.mark.parametrize(
    "request_bytes",
    (
        b'{"schema_version":"0.6","schema_version":"0.5"}',
        b'{"schema_version":"0.6","value":NaN}',
        b"[]",
        b"not-json",
    ),
)
def test_restart_fails_submitted_job_with_invalid_immutable_request(
    project_tmp: Path, request_bytes: bytes
) -> None:
    job_store = store(project_tmp)
    job = create_job(job_store, "invalid-restart-request")
    job_store.add_artifact(
        job.job_id,
        CorrectionArtifactKind.REQUEST,
        "application/json",
        request_bytes,
    )
    job_store.add_artifact(
        job.job_id,
        CorrectionArtifactKind.SOURCE_IMAGE,
        "image/png",
        b"synthetic-source",
    )

    reopened = store(project_tmp)
    recovered = reopened.recover_interrupted()
    assert len(recovered) == 1
    assert recovered[0].job_id == job.job_id
    assert recovered[0].state is CorrectionJobState.FAILED
    assert recovered[0].reason_code == "incomplete_submission_recovered"
    assert reopened.runnable_jobs() == ()
    assert reopened.get_job(job.job_id) == recovered[0]


def test_restart_pauses_running_candidate_and_does_not_resume_cancel_requested_queue(
    project_tmp: Path,
) -> None:
    job_store = store(project_tmp)
    running = create_job(job_store, "candidate-running-restart")
    for state in (
        CorrectionJobState.QUEUED,
        CorrectionJobState.PLANNING,
        CorrectionJobState.AWAITING_PLAN_REVIEW,
        CorrectionJobState.CANDIDATE_QUEUED,
        CorrectionJobState.CANDIDATE_RUNNING,
    ):
        running = job_store.transition(running.job_id, state, expected_etag=running.etag)
    cancelled_queue = create_job(job_store, "cancel-requested-queue")
    cancelled_queue = job_store.transition(
        cancelled_queue.job_id,
        CorrectionJobState.QUEUED,
        expected_etag=cancelled_queue.etag,
    )
    cancelled_queue = job_store.request_cancel(
        cancelled_queue.job_id, expected_etag=cancelled_queue.etag
    )

    reopened = store(project_tmp)
    recovered = reopened.recover_interrupted()
    assert len(recovered) == 1
    assert recovered[0].job_id == running.job_id
    assert recovered[0].state is CorrectionJobState.NEEDS_REVIEW
    assert recovered[0].reason_code == "restart_after_ambiguous_work"
    assert recovered[0].version == running.version + 1
    assert reopened.runnable_jobs() == ()
    assert reopened.get_job(cancelled_queue.job_id) == cancelled_queue


def test_invalid_and_terminal_transitions_leave_head_and_journal_unchanged(
    project_tmp: Path,
) -> None:
    job_store = store(project_tmp)
    submitted = create_job(job_store, "terminal-transition")
    with pytest.raises(CorrectionJobConflictError, match="cannot transition"):
        job_store.transition(
            submitted.job_id,
            CorrectionJobState.CANDIDATE_RUNNING,
            expected_etag=submitted.etag,
        )
    assert job_store.get_job(submitted.job_id) == submitted

    terminal = job_store.transition(
        submitted.job_id,
        CorrectionJobState.CANCELLED,
        expected_etag=submitted.etag,
    )
    assert job_store.request_cancel(terminal.job_id, expected_etag=terminal.etag) == terminal
    with pytest.raises(CorrectionJobConflictError, match="ETag"):
        job_store.request_cancel(terminal.job_id, expected_etag=submitted.etag)
    with pytest.raises(CorrectionJobConflictError, match="cannot transition"):
        job_store.transition(
            terminal.job_id,
            CorrectionJobState.QUEUED,
            expected_etag=terminal.etag,
        )
    assert job_store.get_job(terminal.job_id) == terminal
    with closing(sqlite3.connect(job_store.database_path)) as connection, connection:
        events = connection.execute(
            "SELECT to_state, job_version FROM correction_events WHERE job_id = ? "
            "ORDER BY sequence_number",
            (terminal.job_id,),
        ).fetchall()
    assert events == [("submitted", 1), ("cancelled", 2)]


def test_candidate_evidence_cannot_reference_another_jobs_artifacts(project_tmp: Path) -> None:
    job_store = store(project_tmp)
    owner = create_job(job_store, "candidate-owner")
    other = create_job(job_store, "candidate-other")
    final_report, _ = job_store.add_artifact(
        owner.job_id,
        CorrectionArtifactKind.FINAL_REPORT,
        "application/json",
        b'{"status":"passed"}',
    )
    other_raw, _ = job_store.add_artifact(
        other.job_id,
        CorrectionArtifactKind.RAW_CANDIDATE,
        "image/png",
        b"synthetic-raw-candidate",
    )
    attempt = CandidateAttemptRecord(
        job_id=other.job_id,
        ordinal=0,
        service_id="sdxl",
        pipeline_status="passed",
        result_sha256=final_report.sha256,
        result_artifact_id=final_report.artifact_id,
        raw_candidate_artifact_id=None,
        reason_codes=(),
        production_eligible=True,
        evaluation_only=False,
        reviewable=True,
        created_at=datetime.now(UTC),
    )
    with pytest.raises(CorrectionJobConflictError, match="result artifact"):
        job_store.record_candidate(attempt)
    with pytest.raises(CorrectionJobConflictError, match="raw artifact"):
        job_store.record_candidate(
            CandidateAttemptRecord(
                job_id=owner.job_id,
                ordinal=0,
                service_id="sdxl",
                pipeline_status="passed",
                result_sha256=final_report.sha256,
                result_artifact_id=final_report.artifact_id,
                raw_candidate_artifact_id=other_raw.artifact_id,
                reason_codes=(),
                production_eligible=True,
                evaluation_only=False,
                reviewable=True,
                created_at=datetime.now(UTC),
            )
        )
    assert job_store.candidates_for_job(owner.job_id) == ()
    assert job_store.candidates_for_job(other.job_id) == ()


def test_composite_candidate_binding_is_checked_like_the_raw_artifact(project_tmp: Path) -> None:
    job_store = store(project_tmp)
    owner = create_job(job_store, "composite-owner")
    other = create_job(job_store, "composite-other")

    def artifact(
        job_id: str, kind: CorrectionArtifactKind, data: bytes
    ) -> CorrectionArtifactRecord:
        return job_store.add_artifact(job_id, kind, "image/png", data)[0]

    raw = artifact(owner.job_id, CorrectionArtifactKind.RAW_CANDIDATE, b"synthetic-raw")
    final = artifact(owner.job_id, CorrectionArtifactKind.COMPOSITE_CANDIDATE, b"synthetic-final")
    mask = artifact(owner.job_id, CorrectionArtifactKind.SUPPORT_MASK, b"synthetic-mask")
    foreign_mask = artifact(other.job_id, CorrectionArtifactKind.SUPPORT_MASK, b"synthetic-mask")
    valid = {
        "artifact_id": final.artifact_id,
        "support_mask_artifact_id": mask.artifact_id,
        "provenance": {
            "final_sha256": final.sha256,
            "support_mask_sha256": mask.sha256,
            "raw_candidate_sha256": raw.sha256,
        },
    }

    def attempt(composite: object, raw_id: str | None = raw.artifact_id) -> CandidateAttemptRecord:
        body = json.dumps({"status": "passed", "composite": composite}, sort_keys=True)
        report = job_store.add_artifact(
            owner.job_id, CorrectionArtifactKind.FINAL_REPORT, "application/json", body.encode()
        )[0]
        return CandidateAttemptRecord(
            job_id=owner.job_id,
            ordinal=0,
            service_id="sdxl",
            pipeline_status="passed",
            result_sha256=report.sha256,
            result_artifact_id=report.artifact_id,
            raw_candidate_artifact_id=raw_id,
            reason_codes=(),
            production_eligible=True,
            evaluation_only=False,
            reviewable=True,
            created_at=datetime.now(UTC),
        )

    provenance = valid["provenance"]
    assert isinstance(provenance, dict)
    forged = (
        # The composite id names the raw artifact: wrong kind.
        {**valid, "artifact_id": raw.artifact_id},
        # The mask belongs to another job.
        {**valid, "support_mask_artifact_id": foreign_mask.artifact_id},
        # A digest in the report disagrees with the stored artifact.
        {**valid, "provenance": {**provenance, "final_sha256": raw.sha256}},
        {**valid, "provenance": {**provenance, "raw_candidate_sha256": final.sha256}},
        {**valid, "support_mask_artifact_id": None},
        {**valid, "artifact_id": "artifact-missing"},
        "not-a-composite",
    )
    for composite in forged:
        with pytest.raises(CorrectionJobConflictError, match="composite artifacts"):
            job_store.record_candidate(attempt(composite))
    with pytest.raises(CorrectionJobConflictError, match="composite artifacts"):
        job_store.record_candidate(attempt(valid, raw_id=None))
    assert job_store.candidates_for_job(owner.job_id) == ()
    stored, created = job_store.record_candidate(attempt(valid))
    assert created and job_store.candidates_for_job(owner.job_id) == (stored,)


def test_authorization_binding_and_idempotency_cannot_cross_job_evidence(project_tmp: Path) -> None:
    job_store = store(project_tmp)
    owner = create_job(job_store, "authorization-owner")
    other = create_job(job_store, "authorization-other")
    payload, _ = job_store.add_artifact(
        owner.job_id,
        CorrectionArtifactKind.REVIEWED_AUTHORIZATION,
        "application/json",
        b'{"reviewed":true}',
    )
    other_payload, _ = job_store.add_artifact(
        other.job_id,
        CorrectionArtifactKind.REVIEWED_AUTHORIZATION,
        "application/json",
        b'{"reviewed":"other"}',
    )
    wrong_kind, _ = job_store.add_artifact(
        owner.job_id,
        CorrectionArtifactKind.REQUEST,
        "application/json",
        b'{"request":true}',
    )
    now = datetime.now(UTC)
    record = CorrectionAuthorizationRecord(
        authorization_id="authorization-owner-1",
        job_id=owner.job_id,
        actor_id=owner.actor_id,
        service_id="sdxl",
        capability_id="sdxl-capability",
        request_sha256=owner.request_sha256,
        review_bundle_sha256="b" * 64,
        config_sha256="c" * 64,
        payload_artifact_id=payload.artifact_id,
        etag=owner.etag,
        expires_at=now + timedelta(minutes=5),
        created_at=now,
    )
    for invalid in (
        replace(record, actor_id="another-actor"),
        replace(record, request_sha256="f" * 64),
        replace(record, payload_artifact_id=other_payload.artifact_id),
        replace(record, payload_artifact_id=wrong_kind.artifact_id),
    ):
        with pytest.raises(CorrectionJobConflictError, match="does not match"):
            job_store.register_authorization(invalid, idempotency_key="reviewed-owner")
    assert job_store.get_authorization(record.authorization_id) is None

    saved, created = job_store.register_authorization(record, idempotency_key="reviewed-owner")
    replay, replay_created = job_store.register_authorization(
        record, idempotency_key="reviewed-owner"
    )
    assert (saved, created) == (record, True)
    assert (replay, replay_created) == (record, False)
    assert job_store.get_authorization(record.authorization_id) == record
    assert job_store.authorization_for_idempotency_key("reviewed-owner") == record
    assert job_store.authorization_for_job_route(owner.job_id, "sdxl") == record

    with pytest.raises(CorrectionJobConflictError, match="different evidence"):
        job_store.register_authorization(
            replace(record, capability_id="different-capability"),
            idempotency_key="reviewed-owner",
        )
    with pytest.raises(CorrectionJobConflictError, match="route already"):
        job_store.register_authorization(
            replace(record, authorization_id="authorization-owner-2"),
            idempotency_key="reviewed-owner-2",
        )
    assert job_store.authorization_for_job_route(owner.job_id, "sdxl") == record


def test_same_size_artifact_tamper_fails_read_and_path_resolution(project_tmp: Path) -> None:
    job_store = store(project_tmp)
    job = create_job(job_store, "same-size-artifact")
    artifact, _ = job_store.add_artifact(
        job.job_id,
        CorrectionArtifactKind.REQUEST,
        "application/json",
        b'{"trusted":true}',
    )
    path = job_store.artifact_path(artifact.artifact_id)
    path.write_bytes(b'{"trusted":null}')
    assert path.stat().st_size == artifact.size_bytes
    with pytest.raises(CorrectionJobStoreError, match="integrity"):
        job_store.read_artifact(artifact.artifact_id)
    with pytest.raises(CorrectionJobStoreError, match="integrity"):
        job_store.artifact_path(artifact.artifact_id)


def test_runnable_recovery_fails_instead_of_silently_truncating(project_tmp: Path) -> None:
    job_store = store(project_tmp, max_recovery_jobs=1)
    for job_id in ("queued-1", "queued-2"):
        job = create_job(job_store, job_id)
        job_store.transition(
            job_id,
            CorrectionJobState.QUEUED,
            expected_etag=job.etag,
        )

    with pytest.raises(CorrectionJobLimitError, match="runnable correction recovery"):
        job_store.runnable_jobs()


def test_cancel_candidate_evidence_and_retention_zero(project_tmp: Path) -> None:
    job_store = store(project_tmp, retention_seconds=0)
    job = create_job(job_store)
    job = job_store.transition(
        job.job_id,
        CorrectionJobState.QUEUED,
        expected_etag=job.etag,
    )
    cancelled = job_store.request_cancel(job.job_id, expected_etag=job.etag)
    assert cancelled.cancel_requested is True
    assert job_store.request_cancel(job.job_id, expected_etag=cancelled.etag) == cancelled

    result_artifact, _ = job_store.add_artifact(
        job.job_id,
        CorrectionArtifactKind.FINAL_REPORT,
        "application/json",
        b'{"status":"unsupported"}',
    )
    attempt = CandidateAttemptRecord(
        job_id=job.job_id,
        ordinal=0,
        service_id="sdxl",
        pipeline_status="unsupported",
        result_sha256=result_artifact.sha256,
        result_artifact_id=result_artifact.artifact_id,
        raw_candidate_artifact_id=None,
        reason_codes=("editor_unsupported",),
        production_eligible=True,
        evaluation_only=False,
        reviewable=False,
        created_at=datetime.now(UTC),
    )
    stored, created = job_store.record_candidate(attempt)
    replay, replay_created = job_store.record_candidate(attempt)
    assert created is True
    assert replay_created is False
    assert stored == replay
    assert job_store.candidates_for_job(job.job_id) == (attempt,)
    assert job_store.retention_candidates(now=datetime.now(UTC) + timedelta(days=365)) == ()


def test_nonzero_retention_lists_only_expired_terminal_jobs(project_tmp: Path) -> None:
    job_store = store(project_tmp, retention_seconds=37)
    job = create_job(job_store, "retention-job")
    job = job_store.transition(
        job.job_id,
        CorrectionJobState.CANCELLED,
        expected_etag=job.etag,
    )

    assert job_store.retention_candidates(now=job.updated_at + timedelta(seconds=37)) == ()
    assert job_store.retention_candidates(now=job.updated_at + timedelta(seconds=38)) == (
        job.job_id,
    )
