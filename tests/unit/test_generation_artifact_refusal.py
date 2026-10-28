"""A refused artifact write leaves nothing behind (decision 499, resume-fence P3 items 7-9).

Real SQLite store. Pinned: a terminal job takes no artifact (``job_already_terminal``); a write
that a later resume superseded is refused before any byte is written, and a refusal that lands
after the bytes were published removes the file again unless a row uses it; the identical-bytes
race between a refused and a valid writer ends with the valid writer's row and file intact;
``start`` never lists a job that a successor ended as one this process ended.
"""

from __future__ import annotations

import asyncio
import hashlib
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from image_correction.generation_jobs import (
    ARTIFACT_KINDS,
    GenerationArtifactError,
    GenerationJobConflictError,
    GenerationJobState,
    GenerationJobStore,
)
from image_correction.generation_pipeline import StageFailureError
from image_correction.generation_resume import ResumeRefusedError
from tests.unit.auto_reference_doubles import NOW
from tests.unit.generation_pipeline_doubles import ScriptedStages, make_service
from tests.unit.test_generation_jobs import DIGEST, finalize
from tests.unit.test_generation_resume_pipeline import (
    CONFIG,
    crash,
    job_of,
    restart,
    waiting_under_resume,
)
from tests.unit.test_generation_resume_store import PNG, open_job, resuming

State = GenerationJobState


def files_of(store: GenerationJobStore, job_id: str) -> list[str]:
    directory = store.artifact_root / job_id
    return sorted(item.name for item in directory.iterdir()) if directory.exists() else []


def claim(store: GenerationJobStore, job_id: str) -> None:
    job = store.get_job(job_id)
    assert job is not None
    store.claim_resume(job_id, expected_version=job.version, now=NOW, config_sha256=DIGEST)


def test_a_terminal_job_takes_no_artifact_and_no_file(tmp_path: Path) -> None:
    store = resuming(tmp_path)
    job = open_job(store)
    finalize(store, job.job_id, State.FAILED)
    before = store.get_job(job.job_id)
    with pytest.raises(GenerationJobConflictError) as refused:
        store.add_artifact(job.job_id, "candidate", 0, PNG, media_type="image/png")
    assert refused.value.code == "job_already_terminal"
    assert store.artifacts(job.job_id) == () and files_of(store, job.job_id) == []
    assert store.get_job(job.job_id) == before


def test_a_terminal_job_wins_over_a_stale_epoch(tmp_path: Path) -> None:
    store = resuming(tmp_path)
    job = open_job(store)
    claim(store, job.job_id)
    finalize(store, job.job_id, State.CANCELLED)
    with pytest.raises(GenerationJobConflictError) as refused:
        store.add_artifact(
            job.job_id, "candidate", 0, PNG, media_type="image/png", expected_resumes=0
        )
    assert refused.value.code == "job_already_terminal"


def test_a_job_that_ended_between_the_check_and_the_commit_leaves_no_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = resuming(tmp_path)
    job = open_job(store)
    publish = store._publish_bytes

    def publish_then_end(*args: Any) -> bool:
        created = publish(*args)
        finalize(store, job.job_id, State.FAILED)
        return created

    monkeypatch.setattr(store, "_publish_bytes", publish_then_end)
    with pytest.raises(GenerationJobConflictError) as refused:
        store.add_artifact(job.job_id, "candidate", 0, PNG, media_type="image/png")
    assert refused.value.code == "job_already_terminal"
    assert store.artifacts(job.job_id) == () and files_of(store, job.job_id) == []


def test_a_superseded_write_leaves_no_file_before_or_after_the_publish(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = resuming(tmp_path)
    job = open_job(store)
    claim(store, job.job_id)
    with pytest.raises(GenerationJobConflictError) as early:
        store.add_artifact(
            job.job_id, "candidate", 0, PNG, media_type="image/png", expected_resumes=0
        )
    assert early.value.code == "job_superseded" and files_of(store, job.job_id) == []
    # The claim lands after the first check and the publish: the committing transaction refuses.
    publish = store._publish_bytes

    def publish_then_claim(*args: Any) -> bool:
        created = publish(*args)
        claim(store, job.job_id)
        return created

    monkeypatch.setattr(store, "_publish_bytes", publish_then_claim)
    with pytest.raises(GenerationJobConflictError) as late:
        store.add_artifact(
            job.job_id, "candidate", 0, PNG, media_type="image/png", expected_resumes=1
        )
    assert late.value.code == "job_superseded"
    assert store.artifacts(job.job_id) == () and files_of(store, job.job_id) == []


def test_a_refused_write_keeps_a_file_that_another_row_uses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Content-named files are shared across ordinals: the refusal removes only its own."""

    store = resuming(tmp_path)
    job = open_job(store)
    kept = store.add_artifact(job.job_id, "candidate", 0, PNG, media_type="image/png")
    publish = store._publish_bytes

    def publish_then_claim(*args: Any) -> bool:
        created = publish(*args)
        claim(store, job.job_id)
        return created

    monkeypatch.setattr(store, "_publish_bytes", publish_then_claim)
    with pytest.raises(GenerationJobConflictError):
        store.add_artifact(
            job.job_id, "candidate", 1, PNG, media_type="image/png", expected_resumes=0
        )
    assert store.read_artifact(job.job_id, "candidate", 0)[0] == PNG
    assert [item.ordinal for item in store.artifacts(job.job_id)] == [0]
    assert files_of(store, job.job_id) == [Path(kept.relative_path).name]


def test_a_failing_cleanup_still_raises_the_refusal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = resuming(tmp_path)
    job = open_job(store)
    publish = store._publish_bytes

    def publish_then_end(*args: Any) -> bool:
        created = publish(*args)
        finalize(store, job.job_id, State.FAILED)
        return created

    original = Path.unlink

    def unlink_refused(self: Path, *args: Any, **kwargs: Any) -> None:
        if self.suffix == ".bin":
            raise PermissionError("held open")
        original(self, *args, **kwargs)

    monkeypatch.setattr(store, "_publish_bytes", publish_then_end)
    monkeypatch.setattr(Path, "unlink", unlink_refused)
    with pytest.raises(GenerationJobConflictError) as refused:
        store.add_artifact(job.job_id, "candidate", 0, PNG, media_type="image/png")
    assert refused.value.code == "job_already_terminal"
    monkeypatch.undo()
    assert store.artifacts(job.job_id) == ()


@pytest.mark.parametrize("valid_checks_first", [True, False])
def test_identical_bytes_race_between_a_refused_and_a_valid_writer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, valid_checks_first: bool
) -> None:
    """Both write the same content-named file. The refused writer's cleanup may run before the
    valid writer commits (it must publish the file again) or after (the row keeps the file)."""

    store = resuming(tmp_path)
    job = open_job(store)
    claim(store, job.job_id)
    name = ""
    commit = store._commit_artifact

    def cleanup_between_verify_and_commit(*args: Any, **kwargs: Any) -> Any:
        nonlocal name
        name = kwargs["target"].name
        if valid_checks_first:
            # The valid writer holds the file; a refused writer of the same bytes cleans up
            # (no row uses it yet) before the valid writer's transaction starts.
            store._discard_unindexed(kwargs["target"], kwargs["relative"])
            assert files_of(store, job.job_id) == []
        return commit(*args, **kwargs)

    monkeypatch.setattr(store, "_commit_artifact", cleanup_between_verify_and_commit)
    stored = store.add_artifact(
        job.job_id, "candidate", 0, PNG, media_type="image/png", expected_resumes=1
    )
    if not valid_checks_first:
        store._discard_unindexed(store.artifact_root / stored.relative_path, stored.relative_path)
    assert store.read_artifact(job.job_id, "candidate", 0)[0] == PNG
    assert files_of(store, job.job_id) == [name]


def test_a_tampered_name_is_refused_not_overwritten(tmp_path: Path) -> None:
    store = resuming(tmp_path)
    job = open_job(store)
    stored = store.add_artifact(job.job_id, "candidate", 0, PNG, media_type="image/png")
    path = store.artifact_root / stored.relative_path
    path.write_bytes(b"X" * len(PNG))
    with pytest.raises(GenerationArtifactError):
        store.add_artifact(job.job_id, "candidate", 1, PNG, media_type="image/png")
    assert path.read_bytes() == b"X" * len(PNG)


@settings(max_examples=25, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(
    data=st.binary(min_size=1, max_size=64),
    kind=st.sampled_from(sorted(ARTIFACT_KINDS)),
    ordinal=st.integers(min_value=0, max_value=3),
    epoch=st.one_of(st.none(), st.integers(min_value=0, max_value=3)),
)
def test_property_a_terminal_job_always_refuses_and_changes_nothing(
    tmp_path: Path, data: bytes, kind: str, ordinal: int, epoch: int | None
) -> None:
    store = resuming(tmp_path / uuid4().hex)
    job = open_job(store)
    finalize(store, job.job_id, State.FAILED)
    before = (store.get_job(job.job_id), store.artifacts(job.job_id), files_of(store, job.job_id))
    with pytest.raises(GenerationJobConflictError) as refused:
        store.add_artifact(
            job.job_id, kind, ordinal, data, media_type="image/png", expected_resumes=epoch
        )
    assert refused.value.code == "job_already_terminal"
    assert (
        store.get_job(job.job_id),
        store.artifacts(job.job_id),
        files_of(store, job.job_id),
    ) == before


# --- the pipeline side -------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_stale_claimant_does_not_list_a_job_a_successor_ended(tmp_path: Path) -> None:
    """The claimant's re-check refuses, but a successor already ended the job: its terminal
    write is a no-op, so ``start`` reports nothing and the successor's state stands."""

    crashed = await crash(tmp_path, at="generate2", seed=40)
    second = ScriptedStages(crashed.settings)
    service, _, _ = make_service(
        tmp_path, second, settings=crashed.settings, store=crashed.store, config_sha256=CONFIG
    )

    async def successor_cancels_then_refuse(_job: Any) -> None:
        finalize(crashed.store, crashed.job_id, State.CANCELLED)
        raise ResumeRefusedError("resume_check_failed")

    service._restore_run = successor_cancels_then_refuse  # type: ignore[method-assign]
    assert await service.start() == ()
    final = job_of(crashed)
    assert final.state is State.CANCELLED and final.reason_code == "done"
    await service.aclose()


@pytest.mark.asyncio
async def test_a_refusal_with_no_successor_is_still_listed_failed(tmp_path: Path) -> None:
    crashed = await crash(tmp_path, at="generate2", seed=40)
    second = ScriptedStages(crashed.settings)
    service, _, _ = make_service(
        tmp_path, second, settings=crashed.settings, store=crashed.store, config_sha256=CONFIG
    )

    async def refuse(_job: Any) -> None:
        raise ResumeRefusedError("resume_check_failed")

    service._restore_run = refuse  # type: ignore[method-assign]
    assert await service.start() == ((crashed.job_id, State.FAILED, "resume_check_failed"),)
    await service.aclose()


@pytest.mark.asyncio
async def test_a_restored_wait_ended_by_a_successor_is_not_listed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    crashed = await waiting_under_resume(tmp_path)
    original = crashed.store.finalize
    calls: list[str] = []

    def successor_first(job_id: str, **kwargs: Any) -> Any:
        if not calls:
            calls.append(job_id)
            finalize(crashed.store, job_id, State.CANCELLED)
        return original(job_id, **kwargs)

    monkeypatch.setattr(crashed.store, "finalize", successor_first)
    service, _, recovered = await restart(
        crashed, tmp_path, config_sha256="d" * 64, clock=lambda: NOW
    )
    assert recovered == () and calls == [crashed.job_id]
    assert job_of(crashed).state is State.CANCELLED
    await service.aclose()


@pytest.mark.asyncio
async def test_a_restored_wait_that_this_process_ends_is_listed(tmp_path: Path) -> None:
    crashed = await waiting_under_resume(tmp_path)
    service, _, recovered = await restart(
        crashed, tmp_path, config_sha256="d" * 64, clock=lambda: NOW
    )
    assert recovered == ((crashed.job_id, State.NEEDS_REVIEW, "config_changed"),)
    await service.aclose()


@pytest.mark.asyncio
async def test_a_stage_artifact_write_on_an_ended_job_fails_the_stage_not_the_store(
    tmp_path: Path,
) -> None:
    crashed = await crash(tmp_path, at="generate2", seed=40)
    second = ScriptedStages(crashed.settings)
    service, _, _ = make_service(
        tmp_path, second, settings=crashed.settings, store=crashed.store, config_sha256=CONFIG
    )
    finalize(crashed.store, crashed.job_id, State.CANCELLED)
    stored = crashed.store.artifacts(crashed.job_id)
    files = files_of(crashed.store, crashed.job_id)

    class Run:
        job_id = crashed.job_id
        resumes = 0

    with pytest.raises(StageFailureError) as ended:
        await service._put_artifact(
            Run(),  # type: ignore[arg-type]
            "candidate",
            9,
            PNG,
            media_type="image/png",
        )
    assert ended.value.code == "job_already_terminal"
    assert crashed.store.artifacts(crashed.job_id) == stored
    assert files_of(crashed.store, crashed.job_id) == files
    await asyncio.wait_for(service.aclose(), timeout=30)


# --- pre-mortem rows CF-7 and CF-8 -------------------------------------------------------------


def test_cf7_a_file_removed_between_the_publish_and_the_verify_is_published_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A refused writer of the same bytes removes the shared file after this call saw it exist:
    the read that follows must publish it again, never leak a raw ``FileNotFoundError``."""

    store = resuming(tmp_path)
    job = open_job(store)
    original = GenerationJobStore._read_file
    removed: list[Path] = []

    def vanishing(path: Path, expected_size: int) -> bytes:
        if not removed:
            removed.append(path)
            path.unlink()
        return original(path, expected_size)

    # The shared file exists before this call (another writer published it).
    directory = store.artifact_root / job.job_id
    directory.mkdir(parents=True)
    digest = hashlib.sha256(PNG).hexdigest()
    (directory / f"candidate-{digest}.bin").write_bytes(PNG)
    monkeypatch.setattr(GenerationJobStore, "_read_file", staticmethod(vanishing))
    stored = store.add_artifact(job.job_id, "candidate", 0, PNG, media_type="image/png")
    monkeypatch.undo()
    assert removed and store.read_artifact(job.job_id, "candidate", 0)[0] == PNG
    assert files_of(store, job.job_id) == [Path(stored.relative_path).name]


@pytest.mark.asyncio
async def test_cf8_an_error_after_the_commit_still_counts_as_this_writers_row(
    tmp_path: Path,
) -> None:
    """The first attempt commits and then raises; the second attempt finds the job terminal. The
    row is this writer's own, so the outcome is ``written`` and is announced."""

    crashed = await crash(tmp_path, at="generate2", seed=40)
    service, _, _ = make_service(
        tmp_path,
        ScriptedStages(crashed.settings),
        settings=crashed.settings,
        store=crashed.store,
        config_sha256=CONFIG,
    )
    store = crashed.store
    real = store.finalize
    calls: list[int] = []

    def commit_then_fail(*args: Any, **kwargs: Any) -> Any:
        calls.append(1)
        result = real(*args, **kwargs)
        if len(calls) == 1:
            raise RuntimeError("connection lost after the commit")
        return result

    store.finalize = commit_then_fail  # type: ignore[method-assign]
    attempts = [
        (State.FAILED, "first", {}, False),
        (State.FAILED, "second", {}, True),
    ]
    outcome = await service._write_terminal(crashed.job_id, attempts, 0)
    assert outcome == "written" and len(calls) == 2
    assert job_of(crashed).reason_code == "first"
    # With no earlier unknown error, a job that a successor ended stays "already_terminal".
    store.finalize = real  # type: ignore[method-assign]
    again = await service._write_terminal(crashed.job_id, attempts, 0)
    assert again == "already_terminal"
    await asyncio.wait_for(service.aclose(), timeout=30)


@pytest.mark.asyncio
@pytest.mark.parametrize("successor", ["other_writer", "resumed_run"])
async def test_r1_5_an_error_before_a_successor_ends_the_job_is_not_this_writers_row(
    tmp_path: Path, successor: str
) -> None:
    """The first attempt raises without committing; a successor then ends the job. The
    second attempt sees a terminal job, but the row is not this writer's (another state or
    reason, or another resume epoch), so it is ``already_terminal`` and nothing is announced."""

    crashed = await crash(tmp_path, at="generate2", seed=40)
    service, _, _ = make_service(
        tmp_path,
        ScriptedStages(crashed.settings),
        settings=crashed.settings,
        store=crashed.store,
        config_sha256=CONFIG,
    )
    store = crashed.store
    real = store.finalize
    calls: list[int] = []

    def successor_ends_then_raise(*args: Any, **kwargs: Any) -> Any:
        calls.append(1)
        if len(calls) == 1:
            if successor == "other_writer":
                real(
                    crashed.job_id,
                    expected_version=None,
                    terminal_state=State.CANCELLED,
                    reason_code="done",
                    record_update=None,
                    now=NOW,
                )
            else:
                # A later resume owns the job and ends it with the very state and reason the
                # stale writer tried: only the resume epoch tells the rows apart.
                job = store.get_job(crashed.job_id)
                assert job is not None
                store.claim_resume(
                    crashed.job_id, expected_version=job.version, now=NOW, config_sha256=CONFIG
                )
                real(
                    crashed.job_id,
                    expected_version=None,
                    terminal_state=State.FAILED,
                    reason_code="first",
                    record_update={},
                    now=NOW,
                    expected_resumes=1,
                )
            raise RuntimeError("connection lost before the commit")
        return real(*args, **kwargs)

    store.finalize = successor_ends_then_raise  # type: ignore[method-assign]
    attempts = [
        (State.FAILED, "first", {}, False),
        (State.FAILED, "second", {}, True),
    ]
    outcome = await service._write_terminal(crashed.job_id, attempts, 0)
    assert outcome == "already_terminal" and len(calls) == 2
    stored = job_of(crashed)
    assert stored.terminal and stored.reason_code != "second"
    store.finalize = real  # type: ignore[method-assign]
    await asyncio.wait_for(service.aclose(), timeout=30)
