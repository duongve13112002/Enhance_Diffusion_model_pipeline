"""A8 review regressions: real stores/peers and labelled offline transport doubles."""

from __future__ import annotations

import asyncio
import inspect
import random
import sqlite3
import threading
from concurrent.futures import Future
from contextlib import contextmanager
from datetime import timedelta

import httpx
import pytest
from pydantic import ValidationError

from image_correction import admitted_threads as admitted
from image_correction import auto_reference_access as access
from image_correction import correction_jobs_api as api
from image_correction.correction_jobs import (
    AUTO_REFERENCE_PURGE_COMPLETED_MEDIA_TYPE,
    AUTO_REFERENCE_PURGE_STARTED_MEDIA_TYPE,
    AutoReferencePurgeError,
    AutoReferencePurgeNotCommittedError,
    AutoReferenceRevokedError,
    CorrectionArtifactKind,
    CorrectionJobStoreError,
    CorrectionStoreLimits,
)
from tests.config_factories import make_gemini_editor_settings
from tests.support.module_view import ModuleView
from tests.unit.test_auto_reference_a8 import WAIT, peer_for
from tests.unit.test_auto_reference_authority import prepared_at
from tests.unit.test_auto_reference_one_door import first_image, gate_read
from tests.unit.test_correction_jobs_api import api_limits
from tests.unit.test_correction_runtime import composed_runtime


@contextmanager
def contention(store, peer, monkeypatch, phase):
    held = False

    def hold():
        nonlocal held
        assert not held
        assert peer.call("hold-b") == "B"
        held = True

    if phase == "retry":
        store._mark_auto_reference_purge("job-1", "rights_revoked")
    if phase in {"before", "retry"}:
        hold()
    elif phase == "second":
        original = store._auto_reference_lease

        @contextmanager
        def lease(job):
            hold()  # First marker is committed, before the helper's former re-mark.
            with original(job):
                yield

        monkeypatch.setattr(store, "_auto_reference_lease", lease)
    elif phase == "completed":
        original = store.add_artifact

        def add(job, kind, media, data):
            if media == AUTO_REFERENCE_PURGE_COMPLETED_MEDIA_TYPE:
                hold()
            return original(job, kind, media, data)

        monkeypatch.setattr(store, "add_artifact", add)
    try:
        yield
    finally:
        if held:
            assert peer.call("release-b") == "released"


@pytest.mark.parametrize("phase", ["before", "second", "retry", "completed"])
@pytest.mark.parametrize("via_api", [False, True])
def test_real_peer_purge_phase_outcomes(tmp_path, monkeypatch, phase, via_api):
    stored, _, prepared = prepared_at(tmp_path / "authority")
    store = stored.store
    store._limits = store._limits.model_copy(update={"busy_timeout_ms": 20})
    job = store.get_job("job-1")
    assert job is not None
    with peer_for(store) as peer, contention(store, peer, monkeypatch, phase):
        if via_api:
            response = asyncio.run(revoke_http(tmp_path, store, job.etag))
            assert response.status_code == 409
            assert response.json() == {
                "error": "auto_reference_revocation_not_committed"
                if phase == "before"
                else "auto_reference_revocation_incomplete"
            }
        else:
            expected = (
                AutoReferencePurgeNotCommittedError
                if phase == "before"
                else AutoReferencePurgeError
            )
            with pytest.raises(expected) as refusal:
                store.purge_auto_reference_images("job-1", reason="rights_revoked")
            assert refusal.value.reason_code == (
                "not_committed" if phase == "before" else "revoked_drain_incomplete"
            )
    assert store.auto_reference_purge_state("job-1") == ("none" if phase == "before" else "started")
    if phase == "before":
        prepared.use.require_current()
    else:
        with pytest.raises(AutoReferenceRevokedError):
            prepared.use.require_current()
    # Recovery retains D and can finish once the peer releases B.
    monkeypatch.undo()
    assert not store.purge_auto_reference_images("job-1", reason="rights_revoked").already_complete
    assert store.auto_reference_purge_state("job-1") == "completed"


async def revoke_http(root, store, etag, job_id="job-1"):
    owned = root / ".tmp/tests/runtime"
    owned.mkdir(parents=True, exist_ok=True)
    runtime = composed_runtime(owned)
    runtime._store = store
    app = api.create_correction_jobs_app(
        runtime=runtime,
        limits=api_limits(),
        planning_factory=lambda *_: None,
        review_resolver=lambda *_: None,
        review_importer=lambda *_: ("unused", False),
        authorize_request=lambda _: store.get_job("job-1").actor_id,
    )
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://in-memory-test"
        ) as client:
            return await client.post(
                f"/v1/correction/jobs/{job_id}/automatic-references/revoke",
                json={"expected_etag": etag},
            )
    finally:
        await runtime.close()


@pytest.mark.parametrize("failure", ["stale", "missing", "capacity", "unreadable"])
def test_pre_d_api_failures_never_claim_revoked(tmp_path, failure):
    stored, _, prepared = prepared_at(tmp_path / "authority")
    store = stored.store
    job = store.get_job("job-1")
    assert job is not None
    if failure == "capacity":
        # Defensive bound fault: normal validated profiles require at least one row.
        store._limits = store._limits.model_copy(update={"max_transaction_records": 0})
    elif failure == "unreadable":
        store.add_artifact(
            "job-1",
            CorrectionArtifactKind.AUTO_REFERENCE_PURGE,
            AUTO_REFERENCE_PURGE_STARTED_MEDIA_TYPE,
            b"not-a-valid-marker",
        )
    response = asyncio.run(
        revoke_http(
            tmp_path,
            store,
            "0" * 64 if failure == "stale" else job.etag,
            "missing-job" if failure == "missing" else "job-1",
        )
    )
    assert response.status_code == (503 if failure == "unreadable" else 409)
    assert response.json() == {
        "error": "auto_reference_revocation_state_unknown"
        if failure == "unreadable"
        else "auto_reference_revocation_not_committed"
    }
    if failure == "unreadable":
        with pytest.raises(CorrectionJobStoreError):
            store.auto_reference_purge_state("job-1")
    else:
        assert store.auto_reference_purge_state("job-1") == "none"
        prepared.use.require_current()


@pytest.mark.parametrize("phase", ["enumeration", "completion", "after-commit", "lease-cleanup"])
def test_every_post_d_ordinary_failure_is_drain_incomplete(tmp_path, monkeypatch, phase):
    stored, _, _ = prepared_at(tmp_path)
    store = stored.store
    if phase == "enumeration":
        original = store._purge_auto_reference_images_locked

        def fail(*args, **kwargs):
            raise OSError("test-owned enumeration failure")

        monkeypatch.setattr(store, "_purge_auto_reference_images_locked", fail)
    elif phase == "lease-cleanup":
        original = store._auto_reference_lease

        @contextmanager
        def lease(job):
            with original(job):
                yield
            raise OSError("test-owned lease cleanup failure")

        monkeypatch.setattr(store, "_auto_reference_lease", lease)
    else:
        original = store.add_artifact

        def add(job, kind, media, data):
            if phase == "completion" and media == AUTO_REFERENCE_PURGE_COMPLETED_MEDIA_TYPE:
                raise OSError("test-owned completed publication failure")
            result = original(job, kind, media, data)
            if phase == "after-commit" and media == AUTO_REFERENCE_PURGE_STARTED_MEDIA_TYPE:
                raise OSError("test-owned post-COMMIT cleanup failure")
            return result

        monkeypatch.setattr(store, "add_artifact", add)
    with pytest.raises(AutoReferencePurgeError):
        store.purge_auto_reference_images("job-1", reason="rights_revoked")
    assert store.auto_reference_purge_state("job-1") != "none"


def test_existing_marker_publication_is_nonwriting(tmp_path, monkeypatch):
    stored, _, _ = prepared_at(tmp_path)
    store = stored.store
    store._mark_auto_reference_purge("job-1", "rights_revoked")
    monkeypatch.setattr(store, "add_artifact", lambda *_: pytest.fail("redundant writer"))
    with peer_for(store) as peer:
        assert peer.call("hold-b") == "B"
        try:
            store._mark_auto_reference_purge("job-1", "rights_revoked")
        finally:
            assert peer.call("release-b") == "released"


@pytest.mark.parametrize("kind", [KeyboardInterrupt, SystemExit, asyncio.CancelledError])
def test_purge_first_interrupt_survives_lease_cleanup_failure(tmp_path, monkeypatch, kind):
    stored, _, _ = prepared_at(tmp_path)
    store = stored.store
    first = kind("test-owned first interrupt")
    original = store._auto_reference_lease

    @contextmanager
    def lease(job):
        try:
            with original(job):
                yield
        finally:
            raise OSError("test-owned cleanup failure")

    def interrupted(*args, **kwargs):
        raise first

    monkeypatch.setattr(store, "_auto_reference_lease", lease)
    monkeypatch.setattr(store, "_purge_auto_reference_images_locked", interrupted)
    with pytest.raises(kind) as failure:
        store.purge_auto_reference_images("job-1", reason="rights_revoked")
    assert failure.value is first
    assert store.auto_reference_purge_state("job-1") == "started"


def test_peer_during_prepublication_failure_is_reconciled(tmp_path, monkeypatch):
    stored, _, _ = prepared_at(tmp_path)
    store = stored.store
    store._limits = store._limits.model_copy(update={"max_transaction_records": 1})
    original = store._require_transaction_capacity
    with peer_for(store) as peer:

        def capacity(records):
            assert peer.call("purge") == "committed"
            original(records + 1)  # Real configured limit failure after the peer's D.

        monkeypatch.setattr(store, "_require_transaction_capacity", capacity)
        with pytest.raises(AutoReferencePurgeError):
            store.purge_auto_reference_images("job-1", reason="rights_revoked")
    assert store.auto_reference_purge_state("job-1") == "completed"


def test_randomized_two_process_phase_outcomes(tmp_path, monkeypatch):
    rng = random.Random(176)
    phases = ["before", "second", "retry", "completed"] * 2
    rng.shuffle(phases)
    for index, phase in enumerate(phases):
        with monkeypatch.context() as patch:
            test_real_peer_purge_phase_outcomes(tmp_path / str(index), patch, phase, False)


def test_marker_io_never_blocks_local_close(tmp_path, monkeypatch):
    """MR2: pause inside real marker add_artifact; another thread must acquire L."""
    stored, _, _ = prepared_at(tmp_path)
    store = stored.store
    entered, resume, closed = threading.Event(), threading.Event(), threading.Event()
    errors = []
    original = store.add_artifact

    def add(*args):
        if args[2] == AUTO_REFERENCE_PURGE_STARTED_MEDIA_TYPE:
            entered.set()
            assert resume.wait(WAIT)
        return original(*args)

    def purge():
        try:
            store.purge_auto_reference_images("job-1", reason="rights_revoked")
        except BaseException as error:
            errors.append(error)

    group = admitted.OperationGroup()

    def close():
        group.begin_close()
        closed.set()

    monkeypatch.setattr(store, "add_artifact", add)
    writer = threading.Thread(target=purge)
    closer = threading.Thread(target=close)
    writer.start()
    try:
        assert entered.wait(WAIT)
        closer.start()
        assert closed.wait(WAIT), "marker I/O holds L and blocks local revocation"
    finally:
        resume.set()
        writer.join(WAIT)
        if closer.ident is not None:
            closer.join(WAIT)
    assert not writer.is_alive() and not closer.is_alive() and not errors


def test_during_durable_validation_peer_cannot_commit_d(tmp_path, monkeypatch):
    """MR1 behavioral pin: attempt real D inside the final durable validator."""
    stored, _, prepared = prepared_at(tmp_path)
    store = stored.store
    store._limits = store._limits.model_copy(update={"busy_timeout_ms": 20})
    original = type(prepared.use).require_current
    outcomes = []
    with peer_for(store) as peer:

        def validate(use):
            original(use)
            caller = inspect.currentframe().f_back
            if caller.f_code.co_name == "hand_off":
                outcomes.append(peer.call("purge"))

        monkeypatch.setattr(type(prepared.use), "require_current", validate)
        prepared.use.dispatch(lambda: gate_read(first_image(prepared)))
    assert outcomes == ["not_committed"]
    assert store.auto_reference_purge_state("job-1") == "none"


@pytest.mark.asyncio
async def test_off_loop_cancel_mutates_proxy_only_on_owner_loop():
    """MR3: observe actual proxy mutation thread, with owner loop paused."""
    loop = asyncio.get_running_loop()
    owner = threading.get_ident()
    mutations = []

    class ObservedFuture(asyncio.Future):
        def cancel(self, msg=None):
            mutations.append(threading.get_ident())
            return super().cancel(msg)

    inner = Future()
    inner.set_running_or_notify_cancel()
    work = admitted.AdmittedWork(admitted.OperationAdmission(), inner, loop)
    work._result = ObservedFuture(loop=loop)
    results = []
    thread = threading.Thread(target=lambda: results.append(work.cancel()))
    thread.start()
    thread.join(WAIT)
    assert not thread.is_alive()
    before_owner_resumes = list(mutations)
    await asyncio.sleep(0)
    inner.set_result("done")
    assert await work.wait(None)
    assert results == [True] and before_owner_resumes == []
    assert mutations == [owner]


@pytest.mark.asyncio
async def test_wait_none_after_cancel_waits_for_backing_termination():
    inner = Future()
    inner.set_running_or_notify_cancel()
    work = admitted.AdmittedWork(admitted.OperationAdmission(), inner, asyncio.get_running_loop())
    thread = threading.Thread(target=work.cancel)
    thread.start()
    thread.join(WAIT)
    waiter = asyncio.create_task(work.wait(None))
    for _ in range(4):
        await asyncio.sleep(0)
    pending = not waiter.done()
    inner.set_result("done")
    assert await waiter
    assert pending, "wait(None) returned while backing work was running"
    assert work.cancelled() and not work.admission.live()


@pytest.mark.asyncio
async def test_pending_cancel_returns_true():
    inner = Future()
    work = admitted.AdmittedWork(admitted.OperationAdmission(), inner, asyncio.get_running_loop())
    assert work.cancel()
    assert inner.cancelled() and work.cancelled() and await work.wait(None)


@pytest.mark.asyncio
async def test_off_loop_cancel_of_terminal_backing_returns_false_despite_copy_lag():
    inner = Future()
    work = admitted.AdmittedWork(admitted.OperationAdmission(), inner, asyncio.get_running_loop())
    inner.set_result("finished")
    result = []
    worker = threading.Thread(target=lambda: result.append(work.cancel()))
    worker.start()
    worker.join(WAIT)
    assert not worker.is_alive()
    await asyncio.sleep(0)
    assert result == [False] and work.result() == "finished"


def test_private_connection_open_failure_is_release_refusal(tmp_path, monkeypatch):
    stored, _, prepared = prepared_at(tmp_path)
    original = stored.store._connection
    sent = []

    @contextmanager
    def connection(*, nonblocking=False):
        if nonblocking:
            raise CorrectionJobStoreError("test-owned private connection open failure")
        with original() as value:
            yield value

    monkeypatch.setattr(stored.store, "_connection", connection)
    with pytest.raises(AutoReferenceRevokedError) as failure:
        prepared.use.dispatch(
            lambda: access.release_to_transport(
                access.ReferenceWireValue(first_image(prepared), "bytes"),
                sent.append,
            )
        )
    assert access.is_release_refusal(failure.value) and not sent


def test_wrapped_open_busy_is_retryable_but_cleanup_busy_is_not(tmp_path, monkeypatch):
    from image_correction.correction_jobs import AutoReferenceHandoffBusyError

    stored, _, _ = prepared_at(tmp_path)
    store = stored.store
    original = store._connection
    with peer_for(store) as peer:
        assert peer.call("hold-b") == "B"
        try:
            with (
                pytest.raises(sqlite3.OperationalError) as busy,
                original(nonblocking=True) as conn,
            ):
                conn.execute("BEGIN IMMEDIATE")
        finally:
            assert peer.call("release-b") == "released"

    @contextmanager
    def refused_open(*, nonblocking=False):
        if nonblocking:
            raise CorrectionJobStoreError("test-owned WAL recovery refusal") from busy.value
        with original() as conn:
            yield conn

    monkeypatch.setattr(store, "_connection", refused_open)
    with pytest.raises(AutoReferenceHandoffBusyError), store._handoff_reservation():
        pytest.fail("unopened reservation yielded")
    assert store._handoff_busy_count == 1

    @contextmanager
    def failed_cleanup(*, nonblocking=False):
        with original(nonblocking=nonblocking) as conn:
            yield conn
        raise CorrectionJobStoreError("test-owned cleanup refusal") from busy.value

    monkeypatch.setattr(store, "_connection", failed_cleanup)
    with pytest.raises(AutoReferenceRevokedError) as failure, store._handoff_reservation():
        pass
    assert not isinstance(failure.value, AutoReferenceHandoffBusyError)
    assert store._handoff_busy_count == 1


def test_unobservable_publication_result_has_explicit_unknown_api_outcome(tmp_path, monkeypatch):
    stored, _, _ = prepared_at(tmp_path / "authority")
    store = stored.store
    original_add = store.add_artifact
    original_read = store._auto_reference_purge_reasons
    failed = False

    def add(*args):
        nonlocal failed
        original_add(*args)
        failed = True
        raise OSError("test-owned post-commit publication failure")

    def read(job):
        if failed:
            raise CorrectionJobStoreError("test-owned unavailable commit observation")
        return original_read(job)

    monkeypatch.setattr(store, "add_artifact", add)
    monkeypatch.setattr(store, "_auto_reference_purge_reasons", read)
    response = asyncio.run(revoke_http(tmp_path, store, store.get_job("job-1").etag))
    assert response.status_code == 503
    assert response.json() == {"error": "auto_reference_revocation_state_unknown"}
    monkeypatch.undo()
    assert store.auto_reference_purge_state("job-1") == "started"


@pytest.mark.parametrize("asynchronous", [False, True])
@pytest.mark.parametrize("release_peer", [False, True])
def test_configured_handoff_retry_precedes_transport(
    tmp_path, monkeypatch, asynchronous, release_peer
):
    stored, _, prepared = prepared_at(tmp_path)
    store = stored.store
    limits = store._limits.model_dump()
    limits.update(handoff_max_attempts=4, handoff_retry_backoff_seconds=0.012)
    store._limits = CorrectionStoreLimits.model_validate(limits)
    delays, sent = [], []
    with peer_for(store) as peer:
        assert peer.call("hold-b") == "B"
        held = True

        def sleep(delay):
            nonlocal held
            assert not sent
            delays.append(delay)
            if release_peer and len(delays) == 2:
                assert peer.call("release-b") == "released"
                held = False

        async def asleep(delay):
            sleep(delay)

        def wait_revoked(admission, delay):
            assert admission.live()
            sleep(delay)
            return not admission.live()

        monkeypatch.setattr(access, "time", ModuleView(access.time, sleep=sleep))
        monkeypatch.setattr(access, "asyncio", ModuleView(access.asyncio, sleep=asleep))
        monkeypatch.setattr(admitted.OperationAdmission, "wait_revoked", wait_revoked)
        plan = access.ReferenceWireValue(first_image(prepared), "bytes")

        async def invoke(value):
            sent.append(bool(value))

        def consume():
            if asynchronous:
                return asyncio.run(access.release_to_transport_async(plan, invoke))
            return access.release_to_transport(plan, lambda value: sent.append(bool(value)))

        try:
            if release_peer:
                prepared.use.dispatch(consume)
            else:
                with pytest.raises(AutoReferenceRevokedError, match="handoff_busy"):
                    prepared.use.dispatch(consume)
        finally:
            if held:
                assert peer.call("release-b") == "released"
    assert delays == [0.012] * (2 if release_peer else 3)
    assert sent == ([True] if release_peer else [])
    assert store._handoff_busy_count == (2 if release_peer else 4)


def test_retry_backoff_is_capped_by_request_deadline(tmp_path, monkeypatch):
    stored, _, prepared = prepared_at(tmp_path)
    store = stored.store
    now = stored.registry.auto_reference_now()
    job = store.get_job("job-1")
    assert job is not None
    # Real durable request deadline, still valid during dispatch setup.
    with store._write_transaction() as connection:
        connection.execute(
            "UPDATE correction_jobs SET deadline_at = ? WHERE job_id = ?",
            ((now + timedelta(seconds=0.02)).isoformat(), "job-1"),
        )
    delays = []
    sent = []
    monotonic = [100.0]

    def sleep(delay):
        delays.append(delay)
        monotonic[0] += delay
        stored.registry._now = lambda: now + timedelta(seconds=1)

    monkeypatch.setattr(
        access,
        "time",
        ModuleView(access.time, sleep=sleep, monotonic=lambda: monotonic[0]),
    )
    with peer_for(store) as peer:
        assert peer.call("hold-b") == "B"
        try:
            with pytest.raises(AutoReferenceRevokedError):
                prepared.use.dispatch(
                    lambda: access.release_to_transport(
                        access.ReferenceWireValue(first_image(prepared), "bytes"),
                        sent.append,
                    )
                )
        finally:
            assert peer.call("release-b") == "released"
    assert len(delays) == 1 and 0 < delays[0] <= 0.02 and not sent
    assert store._handoff_busy_count == 1


@pytest.mark.parametrize(
    "field,value",
    [
        ("handoff_max_attempts", 0),
        ("handoff_max_attempts", True),
        ("handoff_max_attempts", -1),
        ("handoff_max_attempts", "3"),
        ("handoff_max_attempts", None),
        ("handoff_retry_backoff_seconds", 0.0),
        ("handoff_retry_backoff_seconds", float("nan")),
        ("handoff_retry_backoff_seconds", float("inf")),
    ],
)
def test_handoff_retry_configuration_rejects_invalid_values(field, value):
    from pathlib import Path

    import yaml

    from image_correction.config import CorrectionStoreSettings

    payload = yaml.safe_load(Path("configs/dev.yaml").read_text(encoding="utf-8"))["correction"][
        "store"
    ]
    payload[field] = value
    with pytest.raises(ValidationError):
        CorrectionStoreSettings.model_validate(payload)
    limits = {key: payload[key] for key in CorrectionStoreLimits.model_fields}
    with pytest.raises(ValidationError):
        CorrectionStoreLimits.model_validate(limits)


@pytest.mark.parametrize("attempts", [101, 10**6, 10**18])
def test_handoff_attempts_are_a_profile_value_without_a_source_ceiling(attempts):
    from pathlib import Path

    import yaml

    from image_correction.config import CorrectionStoreSettings

    payload = yaml.safe_load(Path("configs/dev.yaml").read_text(encoding="utf-8"))["correction"][
        "store"
    ]
    payload["handoff_max_attempts"] = attempts
    assert CorrectionStoreSettings.model_validate(payload).handoff_max_attempts == attempts
    limits = {key: payload[key] for key in CorrectionStoreLimits.model_fields}
    assert CorrectionStoreLimits.model_validate(limits).handoff_max_attempts == attempts


def test_retry_profile_override_reaches_store_factory(monkeypatch):
    from dataclasses import replace
    from pathlib import Path

    from image_correction import correction_runtime as runtime
    from image_correction.config import RuntimeSettings, load_runtime_settings

    resolved = load_runtime_settings("configs/dev.yaml", Path.cwd())
    payload = resolved.settings.model_dump(mode="python")
    payload["correction"]["store"].update(
        handoff_max_attempts=7, handoff_retry_backoff_seconds=0.123
    )
    service = payload["correction"]["service"]
    service.update(max_placement_proposal_bytes=32_768, max_stopped_placement_evidence_bytes=65_536)
    configured = replace(resolved, settings=RuntimeSettings.model_validate(payload))

    def capture_limits(
        *args,
        max_placement_proposal_bytes: int,
        max_stopped_placement_evidence_bytes: int,
        vlm_backend_sharing,
    ):
        assert vlm_backend_sharing == configured.settings.vlm_backend_sharing()
        assert max_placement_proposal_bytes == service["max_placement_proposal_bytes"]
        assert (
            max_stopped_placement_evidence_bytes == service["max_stopped_placement_evidence_bytes"]
        )
        return args[-1]

    monkeypatch.setattr(runtime, "CorrectionJobStore", capture_limits)
    limits = runtime.correction_store_from_runtime(configured)
    assert limits.handoff_max_attempts == 7
    assert limits.handoff_retry_backoff_seconds == 0.123


@pytest.mark.parametrize("failure", ["busy", "open"])
def test_gemini_pre_h_refusal_spends_no_reference_evidence_or_attempt(
    tmp_path, monkeypatch, failure
):
    from image_correction.gemini_call_ledger import GeminiCallLedger, GeminiCallRole
    from image_correction.gemini_editor import GeminiEditorAdapter
    from image_correction.reference_prompt_compiler import compile_gemini_instruction
    from tests.sqlite_support import TEST_SQLITE_POLICY
    from tests.unit import test_gemini_editor as gemini
    from tests.unit.test_auto_reference_consumer_lifetime import with_reference

    stored, _, prepared = prepared_at(tmp_path / "authority")
    store = stored.store
    request = with_reference(gemini.edit_request(), first_image(prepared))
    transport = gemini.FakeInteractions(gemini.interaction())
    factory = gemini.FakeClientFactory(transport)
    ledger = GeminiCallLedger(
        tmp_path,
        tmp_path / ".tmp/ledger.sqlite3",
        sqlite_policy=TEST_SQLITE_POLICY,
        reference_evidence_limit=1,
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )
    role = GeminiCallRole.REFERENCE_EVIDENCE
    adapter = GeminiEditorAdapter(
        make_gemini_editor_settings(),
        gemini.FakeSecretLoader(),
        ledger,
        client_factory=factory,
        call_role=role,
    )
    original = store._connection

    @contextmanager
    def connection(*, nonblocking=False):
        if nonblocking:
            raise CorrectionJobStoreError("test-owned private connection failure")
        with original() as value:
            yield value

    with peer_for(store) as peer:
        if failure == "busy":
            assert peer.call("hold-b") == "B"
        else:
            monkeypatch.setattr(store, "_connection", connection)
        try:
            with pytest.raises(AutoReferenceRevokedError):
                prepared.use.dispatch(
                    lambda: asyncio.run(adapter.edit(request, compile_gemini_instruction(request)))
                )
            assert asyncio.run(ledger.used(role)) == 0
            assert not transport.calls and not factory.clients
        finally:
            if failure == "busy":
                assert peer.call("release-b") == "released"
            monkeypatch.setattr(store, "_connection", original)
    # The same single evidence call is still available, and claims exactly once.
    result = prepared.use.dispatch(
        lambda: asyncio.run(adapter.edit(request, compile_gemini_instruction(request)))
    )
    assert result.status is gemini.EditorResultStatus.COMPLETED
    reservation = asyncio.run(ledger.reserve(role, request.request_id))
    assert asyncio.run(ledger.used(role)) == 1
    assert asyncio.run(ledger.attempts_used(reservation)) == 1
    assert len(transport.calls) == 1
