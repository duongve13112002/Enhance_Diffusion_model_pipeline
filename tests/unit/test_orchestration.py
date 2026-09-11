from __future__ import annotations

from datetime import UTC, datetime

import pytest

from image_correction.orchestration import (
    ArtifactKind,
    ArtifactRecord,
    ArtifactRegistrationError,
    ArtifactRegistry,
    CorrectionResult,
    InMemoryJobQueue,
    JobState,
    JobStateMachine,
    JobTransitionError,
    QueueCapacityError,
)


def test_state_machine_records_terminal_completion() -> None:
    machine = JobStateMachine(clock=lambda: datetime(2026, 9, 11, tzinfo=UTC))
    record = machine.create("job-1")
    record = machine.transition(record, JobState.QUEUED)
    record = machine.transition(record, JobState.RUNNING)
    record = machine.transition(record, JobState.COMPLETED, reason="checks-passed")

    assert record.state is JobState.COMPLETED
    assert record.state.is_terminal
    assert [item.to_state for item in record.transitions] == [
        JobState.QUEUED,
        JobState.RUNNING,
        JobState.COMPLETED,
    ]


@pytest.mark.parametrize(
    "terminal_state",
    [
        JobState.NO_OP,
        JobState.NEEDS_REVIEW,
        JobState.UNSUPPORTED,
        JobState.FAILED,
        JobState.CANCELLED,
    ],
)
def test_all_non_completion_terminal_states_are_valid(terminal_state: JobState) -> None:
    machine = JobStateMachine()
    record = machine.transition(machine.create("job-1"), terminal_state)

    assert record.state is terminal_state
    assert record.state.is_terminal


def test_terminal_and_skipped_transitions_are_rejected() -> None:
    machine = JobStateMachine()
    completed = machine.transition(machine.create("job-1"), JobState.NO_OP)

    with pytest.raises(JobTransitionError, match="cannot transition"):
        machine.transition(completed, JobState.RUNNING)
    with pytest.raises(JobTransitionError, match="cannot transition"):
        machine.transition(machine.create("job-2"), JobState.COMPLETED)


def test_one_worker_queue_is_bounded_and_has_explicit_completion() -> None:
    queue = InMemoryJobQueue(max_pending=1)
    queue.submit("job-1")

    with pytest.raises(QueueCapacityError):
        queue.submit("job-2")

    running = queue.acquire_next()
    assert running is not None and running.state is JobState.RUNNING
    result = queue.complete("job-1", JobState.NEEDS_REVIEW, reason="approval-needed")
    assert result.state is JobState.NEEDS_REVIEW
    assert queue.queue_depth == 0


def test_one_worker_queue_does_not_acquire_two_running_jobs() -> None:
    queue = InMemoryJobQueue(max_pending=2)
    queue.submit("job-1")
    queue.submit("job-2")

    first = queue.acquire_next()
    blocked = queue.acquire_next()
    assert first is not None and first.job_id == "job-1"
    assert blocked is None

    queue.complete("job-1", JobState.COMPLETED)
    second = queue.acquire_next()
    assert second is not None and second.job_id == "job-2"


def test_invalid_completion_is_atomic_and_preserves_queue_order() -> None:
    queue = InMemoryJobQueue(max_pending=2)
    queue.submit("job-1")
    queue.submit("job-2")

    with pytest.raises(JobTransitionError):
        queue.complete("job-1", JobState.COMPLETED)

    assert queue.queue_depth == 2
    acquired = queue.acquire_next()
    assert acquired is not None and acquired.job_id == "job-1"


def test_running_cancel_holds_worker_until_physical_shutdown_is_acknowledged() -> None:
    queue = InMemoryJobQueue(max_pending=2)
    queue.submit("job-1")
    queue.submit("job-2")
    queue.acquire_next()

    cancelled = queue.cancel("job-1", reason="caller-cancelled")
    assert cancelled.state is JobState.CANCELLED
    assert queue.acquire_next() is None

    queue.acknowledge_cancelled_work_stopped("job-1")
    acquired = queue.acquire_next()
    assert acquired is not None and acquired.job_id == "job-2"


def test_transition_reasons_are_bounded_codes_not_free_text() -> None:
    machine = JobStateMachine()
    record = machine.create("job-1")
    with pytest.raises(ValueError, match="machine-readable") as error:
        machine.transition(record, JobState.FAILED, reason="private value with spaces")
    assert "private value with spaces" not in str(error.value)


def test_artifact_registry_binds_output_path_and_owner_without_overwrite() -> None:
    artifact = ArtifactRecord(
        artifact_id="artifact-1",
        owner_job_id="job-1",
        kind=ArtifactKind.CORRECTED_IMAGE,
        run_directory="runs/job-1",
        relative_path="runs/job-1/corrected.png",
        sha256="a" * 64,
    )
    registry = ArtifactRegistry()
    registry.register(artifact)
    result = CorrectionResult(
        job_id="job-1", state=JobState.COMPLETED, artifacts=(artifact,)
    )

    assert result.artifacts == (artifact,)
    assert registry.for_job("job-1") == (artifact,)
    with pytest.raises(ArtifactRegistrationError, match="already registered"):
        registry.register(
            ArtifactRecord(
                artifact_id="artifact-2",
                owner_job_id="job-1",
                kind=ArtifactKind.DIAGNOSTIC,
                run_directory="runs/job-1",
                relative_path="runs/job-1/corrected.png",
                sha256="b" * 64,
            )
        )
    with pytest.raises(ArtifactRegistrationError, match="owning run"):
        ArtifactRecord(
            artifact_id="artifact-3",
            owner_job_id="job-1",
            kind=ArtifactKind.DIAGNOSTIC,
            run_directory="runs/job-1",
            relative_path="runs/job-2/report.json",
            sha256="c" * 64,
        )


def test_artifact_registry_canonicalizes_paths_before_duplicate_check() -> None:
    registry = ArtifactRegistry()
    registry.register(
        ArtifactRecord(
            artifact_id="artifact-1",
            owner_job_id="req:1",
            kind=ArtifactKind.DIAGNOSTIC,
            run_directory="runs/custom",
            relative_path="runs/custom/report.json",
            sha256="a" * 64,
        )
    )
    with pytest.raises(ArtifactRegistrationError, match="already registered"):
        registry.register(
            ArtifactRecord(
                artifact_id="artifact-2",
                owner_job_id="req:1",
                kind=ArtifactKind.DIAGNOSTIC,
                run_directory="runs\\custom",
                relative_path="runs\\custom\\.\\REPORT.json",
                sha256="b" * 64,
            )
        )
