"""A8 authority schedules: real SQLite processes, synthetic bytes, no provider calls."""

from __future__ import annotations

import asyncio
import inspect
import json
import os
import queue
import subprocess
import sys
import threading
from collections.abc import Callable
from concurrent.futures import Future
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from hypothesis import settings
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule, run_state_machine_as_test

from image_correction import admitted_threads as admitted
from image_correction import auto_reference_access as access
from image_correction.correction_jobs import AutoReferenceRevokedError, CorrectionJobStore
from tests.support.source_root import source_environment
from tests.unit.test_auto_reference_authority import prepared_at
from tests.unit.test_auto_reference_one_door import first_image, gate_read

WAIT = 30  # Test-only hang guard; ordering always uses acknowledgements.


class Peer:
    def __init__(self, store):
        self.process = subprocess.Popen(
            [sys.executable, "-s", "-B", "-m", "tests.unit.auto_reference_a8_peer"],
            cwd=Path(__file__).resolve().parents[2],
            env=source_environment(),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            close_fds=True,
        )
        self.lines: queue.Queue[str] = queue.Queue()
        self.reader = threading.Thread(target=self._read)
        self.reader.start()
        self.send(
            json.dumps(
                {
                    "root": str(store._project_root),
                    "database": str(store.database_path),
                    "artifacts": str(store.artifact_root),
                    "limits": store._limits.model_dump(),
                }
            )
        )
        assert self.receive() == "ready"  # Initialization writes finish BEFORE B.

    def _read(self):
        assert self.process.stdout is not None
        for line in self.process.stdout:
            self.lines.put(line.strip())

    def send(self, command):
        assert self.process.stdin is not None
        self.process.stdin.write(command + "\n")
        self.process.stdin.flush()

    def receive(self):
        return self.lines.get(timeout=WAIT)

    def call(self, command):
        self.send(command)
        return self.receive()

    def close(self):
        if self.process.poll() is None:
            self.send("quit")
        try:
            self.process.wait(WAIT)
        finally:
            if self.process.poll() is None:
                self.process.kill()
                self.process.wait(WAIT)
            self.reader.join(WAIT)
        assert not self.reader.is_alive()
        assert self.process.stderr is not None
        error = self.process.stderr.read()
        for stream in (self.process.stdin, self.process.stdout, self.process.stderr):
            assert stream is not None
            stream.close()
        assert self.process.returncode in (0, 23), error


@contextmanager
def peer_for(store):
    peer = Peer(store)
    try:
        yield peer
    finally:
        peer.close()


@pytest.mark.parametrize(
    "event", ["admission", "ancestor", "group", "scope", "lease", "grant", "owner", "comparison"]
)
def test_reentrant_clock_rechecks_every_local_conjunct(tmp_path, monkeypatch, event):
    stored, _, prepared = prepared_at(tmp_path)
    sent: list[object] = []
    original = stored.registry.auto_reference_now
    group = admitted.OperationGroup()

    def consume():
        with group.operation() as parent, group.operation() as token:

            def clock():
                frame = inspect.currentframe()
                assert frame is not None and frame.f_back is not None
                if frame.f_back.f_code.co_name == "_check_release":
                    scope = access._SCOPE.get()
                    assert scope is not None
                    if event == "admission":
                        token.revoke()
                    elif event == "ancestor":
                        parent.revoke()
                    elif event == "group":
                        getattr(group, "begin_close", group.revoke_all)()
                    elif event == "scope":
                        scope.active = False
                    elif event == "lease":
                        stored.store._auto_reference_leases.discard(scope.lease)
                    elif event == "grant":
                        stored.registry._auto_reference_uses.pop(prepared.use)
                    elif event == "comparison":

                        class ClockSample(datetime):
                            def __ge__(self, other):
                                token.revoke()
                                return False

                        value = original()
                        return ClockSample.fromtimestamp(value.timestamp(), value.tzinfo)
                    else:
                        stored.registry._auto_reference_grant(prepared.use).dispatch_owner.clear()
                return original()

            monkeypatch.setattr(stored.registry, "auto_reference_now", clock)
            access.release_to_transport(
                access.ReferenceWireValue(first_image(prepared), "bytes"), sent.append
            )

    with pytest.raises(AutoReferenceRevokedError):
        prepared.use.dispatch(consume)
    assert sent == []


@pytest.mark.parametrize("action", ["purge", "locked-purge", "write", "cancel"])
def test_real_peer_cannot_commit_between_validation_and_handoff(tmp_path, monkeypatch, action):
    stored, _, prepared = prepared_at(tmp_path)
    sent, outcomes = [], []
    original = stored.registry.auto_reference_now
    with peer_for(stored.store) as peer:

        def clock():
            frame = inspect.currentframe()
            assert frame is not None and frame.f_back is not None
            if frame.f_back.f_code.co_name == "_check_release":
                outcomes.append(peer.call(action))
            return original()

        monkeypatch.setattr(stored.registry, "auto_reference_now", clock)
        prepared.use.dispatch(
            lambda: access.release_to_transport(
                access.ReferenceWireValue(first_image(prepared), "bytes"),
                lambda value: sent.append(bool(value)),
            )
        )
        assert outcomes == (["not_committed"] if "purge" in action else ["busy"])
        assert sent == [True]
        assert peer.call(action) == "committed"
        if "purge" in action:
            with pytest.raises(AutoReferenceRevokedError):
                prepared.use.dispatch(lambda: gate_read(first_image(prepared)))


def test_d_before_h_and_h_before_d_have_distinct_outcomes(tmp_path, monkeypatch):
    stored, _, prepared = prepared_at(tmp_path)
    sent: list[object] = []
    with peer_for(stored.store) as peer:
        original = access._Release.hand_off

        def after_h(release):
            value = original(release)
            assert peer.call("purge") == "revoked_drain_incomplete"
            return value

        monkeypatch.setattr(access._Release, "hand_off", after_h)
        with pytest.raises(AutoReferenceRevokedError):
            prepared.use.dispatch(
                lambda: access.release_to_transport(
                    access.ReferenceWireValue(first_image(prepared), "bytes"),
                    lambda value: sent.append(bool(value)),
                )
            )
        assert sent == [True]  # A8-11 allowed; dispatch rejects the result after D.
        assert peer.call("purge") == "committed"
        with pytest.raises(AutoReferenceRevokedError):
            prepared.use.dispatch(lambda: sent.append("late"))
        assert sent == [True]


@pytest.mark.parametrize("backing", ["task", "thread"])
@pytest.mark.parametrize("outcome", ["value", "error", "cancel"])
@pytest.mark.asyncio
async def test_backing_terminal_is_consumable_before_copy_callback(backing, outcome):
    loop = asyncio.get_running_loop()
    admission = admitted.OperationAdmission()
    work: admitted.AdmittedWork[str] | admitted.AdmittedTask[str]
    if backing == "thread":
        inner: Future[str] = Future()
        work = admitted.AdmittedWork(admission, inner, loop)
        if outcome == "value":
            inner.set_result("done")
        elif outcome == "error":
            inner.set_exception(ValueError("synthetic"))
        else:
            inner.cancel()
    else:

        async def complete() -> str:
            if outcome == "error":
                raise ValueError("synthetic")
            if outcome == "cancel":
                raise asyncio.CancelledError
            return "done"

        task = loop.create_task(complete())
        await asyncio.sleep(0)
        assert task.done()
        work = admitted.AdmittedTask(admission, task, loop)
    assert await work.wait(0)
    assert work.done()
    if outcome == "cancel":
        assert work.cancelled()
        with pytest.raises(asyncio.CancelledError):
            work.result()
    elif outcome == "error":
        assert isinstance(work.exception(), ValueError)
        with pytest.raises(ValueError, match="synthetic"):
            work.result()
    else:
        assert work.result() == "done" and work.exception() is None
    await asyncio.sleep(0)  # Idempotent late callback.


@pytest.mark.asyncio
async def test_cancelled_running_thread_retains_ownership_until_backing_done():
    inner: Future[str] = Future()
    assert inner.set_running_or_notify_cancel()
    work = admitted.AdmittedWork(admitted.OperationAdmission(), inner, asyncio.get_running_loop())
    callbacks: list[bool] = []
    work.add_done_callback(lambda result: callbacks.append(result.done()))
    assert work.cancel()
    await asyncio.sleep(0)
    await asyncio.sleep(0)  # Drain both the terminal notifier and its queued callback.
    assert callbacks == []
    assert not work.done() and not work.admission.live()
    inner.set_result("finished")
    assert await work.wait(0)
    with pytest.raises(asyncio.CancelledError):
        work.result()
    assert not work.admission.live()
    await asyncio.sleep(0)
    assert callbacks == [True]


@pytest.mark.parametrize("kind", ["task", "thread"])
@pytest.mark.asyncio
async def test_pending_at_expiry_but_terminal_at_owner_resumption(kind, monkeypatch):
    loop = asyncio.get_running_loop()
    callbacks: list[Callable[[], None]] = []
    later = loop.call_later

    def record(delay, callback, *args, **kwargs):
        if callback.__name__ == "expire":
            callbacks.append(callback)
        return later(delay, callback, *args, **kwargs)

    monkeypatch.setattr(loop, "call_later", record)
    admission = admitted.OperationAdmission()
    work: admitted.AdmittedTask[str] | admitted.AdmittedWork[str]
    response: asyncio.Future[None] = loop.create_future()
    inner: Future[str] = Future()

    async def complete() -> str:
        await response
        return "finished"

    if kind == "task":
        work = admitted.AdmittedTask(admission, loop.create_task(complete()), loop)
    else:
        work = admitted.AdmittedWork(admission, inner, loop)
    owner = loop.create_task(work.wait(WAIT))
    await asyncio.sleep(0)
    assert len(callbacks) == 1
    if kind == "task":
        response.set_result(None)  # Queue backing before the owner, still pending now.
    callbacks[0]()
    assert not admission.live()
    if kind == "thread":
        inner.set_result("finished")
    assert await owner and work.result() == "finished"
    assert not admission.live()


@pytest.mark.asyncio
async def test_backing_notification_preserves_registration_context():
    context: ContextVar[str] = ContextVar("a8-test-owner", default="outside")
    inner: Future[str] = Future()
    work = admitted.AdmittedWork(admitted.OperationAdmission(), inner, asyncio.get_running_loop())
    observed: list[str] = []
    token = context.set("owner")
    work.add_done_callback(lambda _: observed.append(context.get()))
    context.reset(token)
    inner.set_result("finished")
    assert await work.wait(0) and work.result() == "finished"
    await asyncio.sleep(0)
    assert observed == ["owner"]


def test_group_close_is_irreversible_and_explicit_plan_remains_usable():
    group = admitted.OperationGroup()
    getattr(group, "begin_close", group.revoke_all)()
    for _ in range(3):
        with group.operation() as token:
            assert not token.live()
            explicit = {"image": b"explicit"}

            def identity(value: object, expected: object = explicit) -> bool:
                return value is expected

            assert access.release_to_transport(explicit, identity)


def test_reservation_rolls_back_without_generation_and_counts_busy(tmp_path):
    stored, _, _ = prepared_at(tmp_path)
    store = stored.store

    def snapshot():
        with store._connection() as connection:
            return connection.execute(
                "SELECT * FROM correction_store_meta"
            ).fetchall(), connection.execute("SELECT * FROM correction_commit_tokens").fetchall()

    before = snapshot()
    with (
        store._handoff_reservation(),
        pytest.raises(AutoReferenceRevokedError, match="handoff_busy"),
        store._handoff_reservation(),
    ):
        pytest.fail("nested reservation")
    assert snapshot() == before and store._handoff_busy_count == 1


def test_crash_releases_reservation_and_committed_d_survives_restart(tmp_path):
    stored, _, prepared = prepared_at(tmp_path)
    store = stored.store
    with peer_for(store) as peer:
        assert peer.call("crash-b") == "B"
        peer.send("exit")
        assert peer.process.wait(WAIT) == 23
    with store._handoff_reservation():
        prepared.use.require_current()
    with peer_for(store) as peer:
        assert peer.call("purge") == "committed"
    reopened = CorrectionJobStore(
        store._project_root, store.database_path, store.artifact_root, store._limits
    )
    assert reopened.auto_reference_purge_state("job-1") == "completed"


@pytest.mark.skipif(
    sys.platform != "linux",
    reason="not applicable: Linux fork inheritance; Windows uses spawned-peer controls",
)
def test_linux_fork_cannot_use_inherited_authority_or_unlock_parent(tmp_path):
    stored, _, prepared = prepared_at(tmp_path)
    group = admitted.OperationGroup()
    parent_read, child_write = os.pipe()
    child_read, parent_write = os.pipe()

    def consume():
        with group.operation():
            fork = getattr(os, "fork", None)
            assert fork is not None
            child = fork()
            if child == 0:
                os.close(parent_read)
                os.close(parent_write)
                try:
                    assert os.read(child_read, 1) == b"C"
                    try:
                        gate_read(first_image(prepared))
                    except AutoReferenceRevokedError:
                        os.write(child_write, b"R")
                    else:
                        os.write(child_write, b"H")
                finally:
                    os._exit(0)  # Never unwind/unlock the inherited parent's U.
            os.close(child_read)
            os.close(child_write)
            try:
                getattr(group, "begin_close", group.revoke_all)()
                os.write(parent_write, b"C")
                import select

                assert select.select([parent_read], [], [], WAIT)[0]
                assert os.read(parent_read, 1) == b"R"
                assert os.waitpid(child, 0)[1] == 0
                with (
                    pytest.raises(Exception, match="still active"),
                    stored.store._auto_reference_lease("job-1"),
                ):
                    pytest.fail("parent U was released")
            finally:
                os.close(parent_read)
                os.close(parent_write)

    prepared.use.dispatch(consume)


class AuthorityModel(RuleBasedStateMachine):
    """Pure history model; the bounded implementation driver below uses real peers."""

    def __init__(self):
        super().__init__()
        self.open = True
        self.revoked = False
        self.expired = False
        self.parent_live = True
        self.reserved = False
        self.handed = 0
        self.events = []

    @rule()
    def reserve(self):
        self.reserved = True

    @rule()
    def release(self):
        self.reserved = False

    @rule()
    def close(self):
        self.open = False
        self.events.append("C")

    @rule()
    def purge(self):
        if not self.reserved:
            self.revoked = True
            self.events.append("D")

    @rule()
    def handoff(self):
        if (
            self.reserved
            and self.open
            and not self.revoked
            and not self.expired
            and self.parent_live
        ):
            self.handed += 1
            self.events.append("H")

    @rule()
    def cancel_parent(self):
        self.parent_live = False
        self.events.append("C")

    @rule()
    def expire(self):
        self.expired = True
        self.events.append("C")

    @invariant()
    def no_handoff_after_revocation(self):
        ended = False
        for event in self.events:
            if event in ("C", "D"):
                ended = True
            if event == "H":
                assert not ended


TestAuthorityModel = AuthorityModel.TestCase
TestAuthorityModel.settings = settings(max_examples=30, stateful_step_count=20)


def test_bounded_real_two_process_state_machine(tmp_path):
    counter = iter(range(100))

    class RealDriver(RuleBasedStateMachine):
        def __init__(self):
            super().__init__()
            stored, _, self.prepared = prepared_at(tmp_path / str(next(counter)))
            self.store = stored.store
            self.registry = stored.registry  # Keep issuer alive.
            self.peer = Peer(self.store)
            self.group = admitted.OperationGroup()
            self.parent = admitted.OperationAdmission()
            self.open = True
            self.revoked = False
            self.expired = False
            self.reservation = None
            self.events = []

        @rule()
        def reserve(self):
            if self.reservation is None:
                self.reservation = self.store._handoff_reservation()
                self.reservation.__enter__()

        @rule()
        def release(self):
            if self.reservation is not None:
                self.reservation.__exit__(None, None, None)
                self.reservation = None

        @rule()
        def close(self):
            self.group.begin_close()
            self.open = False
            self.events.append("C")

        @rule()
        def cancel_parent(self):
            self.parent.revoke()
            self.events.append("C")

        @rule()
        def expire(self):
            expiry = self.registry._auto_reference_grant(
                self.prepared.use
            ).material.bundle.expires_at
            self.registry._now = lambda: expiry + timedelta(seconds=1)
            self.expired = True
            self.events.append("C")

        @rule()
        def purge(self):
            result = self.peer.call("purge")
            if self.reservation is not None and not self.revoked:
                assert result == "not_committed"
            elif self.reservation is None:
                assert result == "committed"
                self.revoked = True
                self.events.append("D")

        @rule()
        def handoff(self):
            sent: list[object] = []

            def consume():
                token = admitted._ADMISSION.set(self.parent)
                try:
                    with self.group.operation():
                        access.release_to_transport(
                            access.ReferenceWireValue(first_image(self.prepared), "bytes"),
                            lambda _: sent.append("H"),
                        )
                finally:
                    admitted._ADMISSION.reset(token)

            with suppress(AutoReferenceRevokedError):
                self.prepared.use.dispatch(consume)
            assert bool(sent) == (
                self.open
                and not self.revoked
                and not self.expired
                and self.parent.live()
                and self.reservation is None
            )
            self.events.extend(sent)

        @invariant()
        def no_revoked_h(self):
            ended = False
            for event in self.events:
                if event in ("D", "C"):
                    ended = True
                elif event == "H":
                    assert not ended

        def teardown(self):
            self.release()
            self.peer.close()

    run_state_machine_as_test(RealDriver, settings=settings(max_examples=4, stateful_step_count=6))
