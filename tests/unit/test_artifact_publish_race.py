"""R3-STORE-1: content-addressed publication never replaces a name (CI run 37556172005).

Two writers of the same job, kind and digest could both see the blob as absent and both
replace it; the first writer's post-publish identity check then found the second inode.
Publication is now no-clobber: the writer that loses the race treats the name as existing
and verifies the winner's contained bytes. The interleavings below are forced with
barriers around the operating-system publish call, so they are deterministic. The module
level imports only names the pre-fix code also had, so the forced-interleaving tests can
be replayed against it.
"""

from __future__ import annotations

import errno
import hashlib
import os
import threading
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from image_correction.audit_service import AuditExecutionError, QwenAuditService
from image_correction.correction_jobs import (
    CorrectionArtifactKind,
    CorrectionArtifactRecord,
    CorrectionJobConflictError,
    CorrectionJobStore,
    CorrectionJobStoreError,
    CorrectionStoreLimits,
)

# Test-only bounds: a broken interleaving fails within these instead of hanging CI.
_BARRIER_TIMEOUT_SECONDS = 30.0
_JOIN_TIMEOUT_SECONDS = 120.0
_PUBLISH_PRIMITIVES = ("replace", "link", "rename")


def _store(project_tmp: Path, name: str = "publish-race") -> CorrectionJobStore:
    return CorrectionJobStore(
        Path(__file__).resolve().parents[2],
        project_tmp / f"{name}.sqlite3",
        project_tmp / f"{name}.artifacts",
        CorrectionStoreLimits(
            busy_timeout_ms=10_000,
            handoff_max_attempts=3,
            handoff_retry_backoff_seconds=0.05,
            max_transaction_records=3,
            max_recovery_jobs=5,
            retention_seconds=60,
        ),
    )


def _job(job_store: CorrectionJobStore, job_id: str | None = None) -> str:
    job_id = job_id or f"race-{uuid4().hex[:12]}"
    job_store.create_job(
        job_id,
        actor_id="actor-1",
        idempotency_key=f"submit-{job_id}",
        request_sha256=hashlib.sha256(job_id.encode()).hexdigest(),
        deadline_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    return job_id


def _blob(
    job_store: CorrectionJobStore, job_id: str, kind: CorrectionArtifactKind, data: bytes
) -> Path:
    digest = hashlib.sha256(data).hexdigest()
    return job_store.artifact_root / job_id / f"{kind.value}-{digest}.blob"


def _staging_leftovers(job_store: CorrectionJobStore) -> tuple[Path, ...]:
    return tuple(job_store.artifact_root.glob(".artifact-*.tmp"))


class _PublishBarrier:
    """Test-only hook: every writer reaches the OS publish call before any makes it, and
    every writer has made it before any continues to verification.

    This is the CI 37556172005 interleaving: with a check-then-replace, both writers
    decide that the blob is absent and both replace it before either re-reads it.
    """

    def __init__(self, monkeypatch: pytest.MonkeyPatch, parties: int, suffix: str) -> None:
        self.before = threading.Barrier(parties, timeout=_BARRIER_TIMEOUT_SECONDS)
        self.after = threading.Barrier(parties, timeout=_BARRIER_TIMEOUT_SECONDS)
        self.calls: list[str] = []
        self._lock = threading.Lock()
        for name in _PUBLISH_PRIMITIVES:
            monkeypatch.setattr(os, name, self._wrap(getattr(os, name), name, suffix))

    def _wrap(self, real: Callable[..., Any], name: str, suffix: str) -> Callable[..., Any]:
        def publish(source: Any, destination: Any, *args: Any, **kwargs: Any) -> Any:
            if not os.fspath(destination).endswith(suffix):
                return real(source, destination, *args, **kwargs)
            self.before.wait()
            try:
                return real(source, destination, *args, **kwargs)
            finally:
                with self._lock:
                    self.calls.append(name)
                self.after.wait()

        return publish


def _run_concurrently(
    count: int, action: Callable[[int], Any]
) -> tuple[list[Any], list[BaseException | None]]:
    results: list[Any] = [None] * count
    errors: list[BaseException | None] = [None] * count

    def run(index: int) -> None:
        try:
            results[index] = action(index)
        except Exception as error:  # the test inspects every writer's outcome
            errors[index] = error

    threads = [threading.Thread(target=run, args=(index,)) for index in range(count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=_JOIN_TIMEOUT_SECONDS)
    assert not any(thread.is_alive() for thread in threads)
    return results, errors


def _assert_single_durable_record(
    job_store: CorrectionJobStore,
    job_id: str,
    kind: CorrectionArtifactKind,
    data: bytes,
    outcomes: list[tuple[CorrectionArtifactRecord, bool]],
) -> None:
    records = {record for record, _created in outcomes}
    assert len(records) == 1
    assert sum(created for _record, created in outcomes) == 1
    (record,) = records
    assert job_store.artifacts_for_job(job_id) == (record,)
    assert job_store.read_artifact(record.artifact_id) == data
    blob = _blob(job_store, job_id, kind, data)
    assert blob.read_bytes() == data
    assert tuple((job_store.artifact_root / job_id).iterdir()) == (blob,)
    assert _staging_leftovers(job_store) == ()


@pytest.mark.parametrize(
    "kind",
    [CorrectionArtifactKind.REQUEST, CorrectionArtifactKind.SUPPORT_PREVIEW],
    ids=["request", "support-preview-seal"],
)
def test_identical_writers_that_both_decide_before_either_publishes_all_succeed(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, kind: CorrectionArtifactKind
) -> None:
    job_store = _store(project_tmp)
    job_id = _job(job_store)
    data = b'{"test_owned":"identical concurrent artifact"}'
    hook = _PublishBarrier(monkeypatch, 2, ".blob")

    results, errors = _run_concurrently(
        2, lambda _index: job_store.add_artifact(job_id, kind, "application/json", data)
    )

    assert errors == [None, None], errors
    assert len(hook.calls) == 2
    _assert_single_durable_record(job_store, job_id, kind, data, results)


def test_audit_raw_response_loser_accepts_identical_bytes_only(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_once = QwenAuditService._write_private_file_once
    identical = project_tmp / "vlm" / "audit_plan-01-identical.txt"
    identical.parent.mkdir(parents=True)
    content = b"test-owned identical raw response"
    hook = _PublishBarrier(monkeypatch, 2, ".txt")

    _results, errors = _run_concurrently(2, lambda _index: write_once(identical, content))

    assert errors == [None, None], [getattr(error, "code", error) for error in errors]
    assert len(hook.calls) == 2
    assert identical.read_bytes() == content
    assert tuple(identical.parent.iterdir()) == (identical,)

    # Same forced interleaving (the barriers are cyclic), different bytes for one name.
    different = project_tmp / "vlm" / "audit_plan-01-different.txt"
    payloads = (b"test-owned reply A", b"test-owned reply B")
    hook.calls.clear()
    _results, errors = _run_concurrently(2, lambda index: write_once(different, payloads[index]))

    assert len(hook.calls) == 2

    refused = [error for error in errors if error is not None]
    assert len(refused) == 1
    assert isinstance(refused[0], AuditExecutionError)
    assert refused[0].code == "raw-response-path-conflict"
    assert different.read_bytes() == payloads[errors.index(None)]
    assert sorted(path.name for path in identical.parent.iterdir()) == sorted(
        (identical.name, different.name)
    )


def test_audit_raw_response_existing_name_is_verified_before_any_write(project_tmp: Path) -> None:
    write_once = QwenAuditService._write_private_file_once
    directory = project_tmp / "vlm"
    directory.mkdir()
    existing = directory / "audit_plan-01-existing.txt"
    existing.write_bytes(b"test-owned earlier reply")

    write_once(existing, b"test-owned earlier reply")
    with pytest.raises(AuditExecutionError) as refused:
        write_once(existing, b"test-owned different reply")
    assert refused.value.code == "raw-response-path-conflict"
    occupied = directory / "audit_plan-02-occupied.txt"
    occupied.mkdir()
    with pytest.raises(AuditExecutionError) as refused:
        write_once(occupied, b"test-owned reply")
    assert refused.value.code == "raw-response-path-conflict"

    assert existing.read_bytes() == b"test-owned earlier reply"
    assert sorted(path.name for path in directory.iterdir()) == sorted(
        (existing.name, occupied.name)
    )


@pytest.fixture(params=["posix-link", "windows-rename"])
def publisher(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """Select one no-clobber adapter; the rename adapter replaces on POSIX, so it is
    exercised only where ``os.rename`` refuses an existing destination."""

    import image_correction.safe_artifact_io as safe_io

    if request.param == "windows-rename" and os.name != "nt":
        pytest.skip("os.rename replaces an existing destination on POSIX")
    adapter = {
        "posix-link": safe_io._link_without_replace,
        "windows-rename": safe_io._rename_without_replace,
    }[request.param]
    monkeypatch.setitem(safe_io._NO_CLOBBER_PUBLISHERS, os.name, adapter)
    yield request.param


@settings(max_examples=25, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(
    writers=st.integers(min_value=2, max_value=5),
    data=st.binary(min_size=1, max_size=256),
    kind=st.sampled_from((CorrectionArtifactKind.REQUEST, CorrectionArtifactKind.SUPPORT_PREVIEW)),
)
def test_property_n_concurrent_identical_writers_bind_one_record(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    publisher: str,
    writers: int,
    data: bytes,
    kind: CorrectionArtifactKind,
) -> None:
    job_store = _store(project_tmp, f"property-{publisher}")
    job_id = _job(job_store)
    with monkeypatch.context() as scoped:
        hook = _PublishBarrier(scoped, writers, ".blob")
        results, errors = _run_concurrently(
            writers,
            lambda _index: job_store.add_artifact(job_id, kind, "application/octet-stream", data),
        )
    assert errors == [None] * writers, errors
    assert len(hook.calls) == writers
    _assert_single_durable_record(job_store, job_id, kind, data, results)


@settings(max_examples=50, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(existing=st.binary(min_size=1, max_size=64), data=st.binary(min_size=1, max_size=64))
def test_property_an_existing_name_is_accepted_only_with_identical_bytes(
    project_tmp: Path, existing: bytes, data: bytes
) -> None:
    """The loser path never accepts different bytes and never rewrites the name."""

    job_store = _store(project_tmp, "existing-name")
    job_id = _job(job_store)
    kind = CorrectionArtifactKind.REQUEST
    blob = _blob(job_store, job_id, kind, data)
    blob.parent.mkdir(exist_ok=True)
    blob.write_bytes(existing)
    if existing == data:
        record, created = job_store.add_artifact(job_id, kind, "application/octet-stream", data)
        assert created is True  # the durable record is new even though the name existed
        assert job_store.read_artifact(record.artifact_id) == data
    else:
        with pytest.raises(CorrectionJobStoreError):
            job_store.add_artifact(job_id, kind, "application/octet-stream", data)
        assert job_store.artifacts_for_job(job_id) == ()
    assert blob.read_bytes() == existing
    assert _staging_leftovers(job_store) == ()


def test_publish_no_clobber_never_replaces_an_existing_name(
    project_tmp: Path, publisher: str
) -> None:
    from image_correction.safe_artifact_io import publish_no_clobber

    staging = project_tmp / "staging.tmp"
    target = project_tmp / "target.blob"
    staging.write_bytes(b"new")
    target.write_bytes(b"old")
    assert publish_no_clobber(staging, target) is False
    assert target.read_bytes() == b"old"
    assert staging.read_bytes() == b"new"  # the caller owns staging cleanup

    target.unlink()
    staged = staging.stat()
    assert publish_no_clobber(staging, target) is True
    assert target.read_bytes() == b"new"
    assert os.path.samestat(staged, target.stat())
    # The link adapter leaves staging as a second name of the published file.
    assert staging.exists() is (publisher == "posix-link")


@pytest.mark.parametrize(
    ("code", "unsupported"),
    [
        (errno.EPERM, True),
        (errno.EOPNOTSUPP, True),
        (errno.ENOTSUP, True),
        (errno.ENOSYS, True),
        (errno.EXDEV, False),
        (errno.EACCES, False),
    ],
)
def test_link_adapter_classifies_a_filesystem_without_hard_links(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, code: int, unsupported: bool
) -> None:
    import image_correction.safe_artifact_io as safe_io

    def refuse(*_args: Any, **_kwargs: Any) -> None:
        raise OSError(code, os.strerror(code))

    monkeypatch.setattr(safe_io.os, "link", refuse)
    with pytest.raises(OSError) as raised:
        safe_io._link_without_replace(project_tmp / "staging", project_tmp / "target")
    assert isinstance(raised.value, safe_io.NoClobberPublishUnsupportedError) is unsupported
    assert raised.value.errno == code


def test_platform_adapters_never_select_a_replacing_rename() -> None:
    """Safety-bound mapping: POSIX ``rename(2)`` replaces silently, so POSIX must link.
    Pinned here so that the mapping is checked on every host, not only on POSIX CI."""

    import image_correction.safe_artifact_io as safe_io

    expected = {"nt": safe_io._rename_without_replace, "posix": safe_io._link_without_replace}
    assert expected == safe_io._NO_CLOBBER_PUBLISHERS


def test_unknown_platform_has_no_publisher(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import image_correction.safe_artifact_io as safe_io

    monkeypatch.delitem(safe_io._NO_CLOBBER_PUBLISHERS, os.name)
    with pytest.raises(safe_io.NoClobberPublishUnsupportedError):
        safe_io.publish_no_clobber(project_tmp / "staging", project_tmp / "target")


def test_link_adapter_refuses_a_platform_that_cannot_link_without_following(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import image_correction.safe_artifact_io as safe_io

    def unavailable(*_args: Any, **_kwargs: Any) -> None:
        raise NotImplementedError("link: follow_symlinks unavailable on this platform")

    monkeypatch.setattr(safe_io.os, "link", unavailable)
    with pytest.raises(safe_io.NoClobberPublishUnsupportedError) as raised:
        safe_io._link_without_replace(project_tmp / "staging", project_tmp / "target")
    assert raised.value.errno == errno.ENOSYS


@pytest.mark.parametrize(
    ("failure", "message"),
    [
        (OSError(errno.EPERM, os.strerror(errno.EPERM)), "cannot publish without replacing"),
        (NotImplementedError("follow_symlinks unavailable"), "cannot publish without replacing"),
        (OSError(errno.EXDEV, os.strerror(errno.EXDEV)), "could not be published"),
    ],
    ids=["no-hard-links", "no-linkat", "cross-device"],
)
def test_add_artifact_fails_closed_when_no_clobber_publication_is_unavailable(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, failure: Exception, message: str
) -> None:
    import image_correction.safe_artifact_io as safe_io

    job_store = _store(project_tmp)
    job_id = _job(job_store)
    data = b"test-owned artifact"

    def refuse(*_args: Any, **_kwargs: Any) -> None:
        raise failure

    monkeypatch.setitem(safe_io._NO_CLOBBER_PUBLISHERS, os.name, safe_io._link_without_replace)
    monkeypatch.setattr(safe_io.os, "link", refuse)
    with pytest.raises(CorrectionJobStoreError, match=message):
        job_store.add_artifact(job_id, CorrectionArtifactKind.REQUEST, "text/plain", data)
    assert not _blob(job_store, job_id, CorrectionArtifactKind.REQUEST, data).exists()
    assert _staging_leftovers(job_store) == ()
    assert job_store.artifacts_for_job(job_id) == ()


def test_existing_name_that_is_a_link_is_refused(project_tmp: Path) -> None:
    job_store = _store(project_tmp)
    job_id = _job(job_store)
    data = b"test-owned linked artifact"
    kind = CorrectionArtifactKind.REQUEST
    blob = _blob(job_store, job_id, kind, data)
    blob.parent.mkdir(exist_ok=True)
    elsewhere = blob.parent / "identical-elsewhere.bin"
    elsewhere.write_bytes(data)
    try:
        blob.symlink_to(elsewhere)
    except OSError:
        pytest.skip("file links are unavailable on this test host")
    with pytest.raises(CorrectionJobStoreError, match="destination changed during its write"):
        job_store.add_artifact(job_id, kind, "text/plain", data)
    assert blob.is_symlink()
    assert job_store.artifacts_for_job(job_id) == ()
    assert _staging_leftovers(job_store) == ()


def test_existing_name_that_resolves_elsewhere_is_refused(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Labelled double for hosts without symlink privilege: the existing name resolves to
    another identical regular file, as a file link would. The destination check, not a
    later read, must refuse it."""

    from image_correction import correction_jobs

    job_store = _store(project_tmp)
    job_id = _job(job_store)
    data = b"test-owned artifact behind a redirected name"
    kind = CorrectionArtifactKind.REQUEST
    blob = _blob(job_store, job_id, kind, data)
    blob.parent.mkdir(exist_ok=True)
    blob.write_bytes(data)
    elsewhere = blob.parent / "identical-elsewhere.bin"
    elsewhere.write_bytes(data)
    real_resolve = correction_jobs.resolve_project_path

    def redirected(root: Any, candidate: Any, **kwargs: Any) -> Path:
        resolved = real_resolve(root, candidate, **kwargs)
        return elsewhere.resolve() if resolved == blob.resolve() else resolved

    monkeypatch.setattr(correction_jobs, "resolve_project_path", redirected)
    with pytest.raises(CorrectionJobStoreError, match="destination changed during its write"):
        job_store.add_artifact(job_id, kind, "text/plain", data)
    assert blob.read_bytes() == data
    assert job_store.artifacts_for_job(job_id) == ()
    assert _staging_leftovers(job_store) == ()


def test_support_preview_conflict_removes_only_a_name_this_writer_created(
    project_tmp: Path,
) -> None:
    job_store = _store(project_tmp)
    job_id = _job(job_store)
    kind = CorrectionArtifactKind.SUPPORT_PREVIEW
    sealed, created = job_store.add_artifact(job_id, kind, "application/json", b'{"seal":1}')
    assert created

    # Another identical writer already published this name, so this writer did not
    # create it and must not remove it when the seal refuses it.
    foreign = b'{"seal":2}'
    planted = _blob(job_store, job_id, kind, foreign)
    planted.write_bytes(foreign)
    with pytest.raises(CorrectionJobConflictError, match="already sealed"):
        job_store.add_artifact(job_id, kind, "application/json", foreign)
    assert planted.read_bytes() == foreign

    # A name this writer created is removed with the refusal.
    own = b'{"seal":3}'
    with pytest.raises(CorrectionJobConflictError, match="already sealed"):
        job_store.add_artifact(job_id, kind, "application/json", own)
    assert not _blob(job_store, job_id, kind, own).exists()
    assert job_store.artifacts_for_job(job_id) == (sealed,)
    assert _staging_leftovers(job_store) == ()
