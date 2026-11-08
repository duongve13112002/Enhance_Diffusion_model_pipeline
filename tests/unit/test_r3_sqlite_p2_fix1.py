"""Tracked Sol/Claude review probes; native CPU stores and labelled SDK doubles."""

from __future__ import annotations

import asyncio
import base64
import threading
import time
from contextlib import contextmanager, suppress

import pytest

from image_correction import auto_reference_access as access
from image_correction.admitted_threads import (
    OperationAdmission,
    OperationGroup,
    current_admission,
)
from image_correction.correction_jobs import (
    AutoReferenceHandoffBusyError,
    AutoReferenceRevokedError,
)
from image_correction.gemini_call_ledger import GeminiCallLedger
from image_correction.reference_prompt_compiler import compile_gemini_instruction
from tests.sqlite_support import TEST_SQLITE_POLICY
from tests.unit import test_gemini_editor as gemini
from tests.unit import test_openai_images_editor as images
from tests.unit.test_auto_reference_authority import prepared_at
from tests.unit.test_auto_reference_consumer_lifetime import with_reference
from tests.unit.test_auto_reference_one_door import first_image

WAIT = 30


def test_images_request_timeout_covers_worker_handoff_preparation(tmp_path, monkeypatch):
    _stored, _, prepared = prepared_at(tmp_path)
    settings = images.config(request_timeout_seconds=2.0)
    transport = images.FakeTransport()
    adapter = images.adapter(transport, settings=settings)
    request = with_reference(images.edit_request(), first_image(prepared))
    instruction = images.route_instruction(request, settings)
    resume = threading.Event()
    admissions = []
    original = access._Release.__init__

    async def run():
        entered = asyncio.Event()
        loop = asyncio.get_running_loop()

        def prepare(release, plan):
            admissions.append(current_admission())
            loop.call_soon_threadsafe(entered.set)
            assert resume.wait(WAIT)
            original(release, plan)

        monkeypatch.setattr(access._Release, "__init__", prepare)
        task = asyncio.create_task(adapter.edit(request, instruction))
        try:
            async with asyncio.timeout(WAIT):
                await entered.wait()
                result = await task
            assert result.status is images.EditorResultStatus.TIMED_OUT
            assert result.reason_codes == ("openai_images_timeout_ambiguous",)
            assert not admissions[0].live()
            assert not transport.calls
        finally:
            resume.set()
            async with asyncio.timeout(WAIT):
                if not task.done():
                    task.cancel()
                    with suppress(asyncio.CancelledError):
                        await task
                await adapter.close()

    prepared.use.dispatch(lambda: asyncio.run(run()))
    assert not transport.calls and transport.closed


async def checkpoint():
    event = asyncio.Event()
    asyncio.get_running_loop().call_soon(event.set)
    await event.wait()


@pytest.mark.parametrize("outcome", ["success", "error", "cancel"])
def test_async_plan_off_loop_lifetime_and_reset(tmp_path, monkeypatch, outcome):
    stored, _, prepared = prepared_at(tmp_path)
    image = first_image(prepared)
    raw = stored.built.blobs[image.blob.sha256]
    captured = []
    loop_thread = None
    connect = stored.store._connection
    hand_off = access._Release.hand_off

    @contextmanager
    def connection(*args, **kwargs):
        assert threading.get_ident() != loop_thread
        with connect(*args, **kwargs) as conn:
            yield conn

    def capture(release):
        captured.append(release)
        return hand_off(release)

    monkeypatch.setattr(stored.store, "_connection", connection)
    monkeypatch.setattr(access._Release, "hand_off", capture)
    plan = {
        "nested": [
            (
                access.ReferenceWireValue(image, "bytes"),
                access.ReferenceWireValue(image, "base64"),
                access.ReferenceWireValue(image, "url"),
            )
        ]
    }

    async def consume():
        nonlocal loop_thread
        loop_thread = threading.get_ident()
        try:

            async def invoke(resolved):
                assert access._TRANSPORT_RELEASE.get() is captured[0]
                encoded = base64.b64encode(raw).decode("ascii")
                assert resolved["nested"][0] == (raw, encoded, "data:image/png;base64," + encoded)
                await checkpoint()
                assert resolved["nested"]
                if outcome == "error":
                    raise ValueError("labelled transport failure")
                if outcome == "cancel":
                    raise asyncio.CancelledError()
                return 17

            with OperationGroup().operation():
                if outcome == "success":
                    assert await access.release_to_transport_async(plan, invoke) == 17
                else:
                    with pytest.raises(
                        ValueError if outcome == "error" else asyncio.CancelledError
                    ):
                        await access.release_to_transport_async(plan, invoke)
            assert access._TRANSPORT_RELEASE.get() is None
        finally:
            loop_thread = None

    prepared.use.dispatch(lambda: asyncio.run(consume()))
    assert len(captured) == 1
    assert captured[0]._owned == [] and captured[0]._resolved is None


def test_nested_explicit_plan_shadows_outer_release(tmp_path):
    _stored, _, prepared = prepared_at(tmp_path)
    plan = [access.ReferenceWireValue(first_image(prepared), "bytes")]

    async def run():
        with OperationGroup().operation():

            async def outer(resolved):
                current = access._TRANSPORT_RELEASE.get()
                assert current is not None
                explicit = {"text": "public"}

                async def inner(value):
                    assert access._TRANSPORT_RELEASE.get() is None
                    assert value is explicit
                    access.validate_transport_release()
                    return 3

                assert await access.release_to_transport_async(explicit, inner) == 3
                assert access._TRANSPORT_RELEASE.get() is current
                assert resolved

            await access.release_to_transport_async(plan, outer)
        assert access._TRANSPORT_RELEASE.get() is None

    prepared.use.dispatch(lambda: asyncio.run(run()))


@pytest.mark.parametrize("action", ["double_cancel", "close"])
def test_prepare_waiter_terminal_drain_and_close(tmp_path, monkeypatch, action):
    _stored, _, prepared = prepared_at(tmp_path)
    resume = threading.Event()
    captured = []
    original = access._Release.hand_off
    group = OperationGroup()
    sent = []

    async def run():
        entered = asyncio.Event()
        loop = asyncio.get_running_loop()

        def hand_off(release):
            captured.append((release, current_admission()))
            loop.call_soon_threadsafe(entered.set)
            assert resume.wait(WAIT)
            return original(release)

        monkeypatch.setattr(access._Release, "hand_off", hand_off)

        async def invoke(value):
            sent.append(value)

        async def operation():
            with group.operation():
                await access.release_to_transport_async(
                    [access.ReferenceWireValue(first_image(prepared), "bytes")], invoke
                )

        task = asyncio.create_task(operation())
        try:
            async with asyncio.timeout(WAIT):
                await entered.wait()
                if action == "double_cancel":
                    task.cancel()
                    assert not captured[0][1].live()
                    await checkpoint()
                    task.cancel()
                    await checkpoint()
                else:
                    group.begin_close()
                assert not task.done()
        finally:
            resume.set()
            with pytest.raises(
                asyncio.CancelledError if action == "double_cancel" else AutoReferenceRevokedError
            ):
                await task

    prepared.use.dispatch(lambda: asyncio.run(run()))
    assert not sent
    assert captured[0][0]._owned == []


@pytest.mark.parametrize("invalidate", ["lease", "scope", "operation"])
def test_default_guard_refuses_invalidation_after_worker_handoff(tmp_path, monkeypatch, invalidate):
    stored, _, prepared = prepared_at(tmp_path)
    original = access._Release.hand_off
    group = OperationGroup()
    calls = []

    def hand_off_then_invalidate(release):
        resolved = original(release)
        # Local invalidation after the worker's H, before its loop-side caller resumes.
        if invalidate == "lease":
            stored.store._auto_reference_leases.discard(release._scope.lease)
        elif invalidate == "scope":
            release._scope.active = False
        else:
            group.begin_close()
        return resolved

    monkeypatch.setattr(access._Release, "hand_off", hand_off_then_invalidate)

    async def invoke(resolved):
        calls.append(len(resolved))
        return "sent"

    async def run():
        with group.operation():
            return await access.release_to_transport_async(
                [access.ReferenceWireValue(first_image(prepared), "bytes")], invoke
            )

    with pytest.raises(AutoReferenceRevokedError):
        prepared.use.dispatch(lambda: asyncio.run(run()))
    assert not calls


@pytest.mark.parametrize("action", ["cancel", "group_close", "parent_revoke", "parent_close"])
def test_handoff_backoff_interruptible_on_cancellation_or_close(tmp_path, monkeypatch, action):
    stored, _, prepared = prepared_at(tmp_path)
    limits = stored.store._limits.model_dump()
    limits.update(handoff_max_attempts=3, handoff_retry_backoff_seconds=10.0)
    stored.store._limits = type(stored.store._limits).model_validate(limits)
    attempts = []
    admissions = []

    @contextmanager
    def busy():
        attempts.append("H")
        raise AutoReferenceHandoffBusyError("handoff_busy")
        yield  # pragma: no cover

    monkeypatch.setattr(stored.store, "_handoff_reservation", busy)
    transport = gemini.FakeInteractions(gemini.interaction())
    adapter, _, _, _ = gemini.adapter(
        transport,
        ledger=GeminiCallLedger(
            tmp_path,
            tmp_path / ".tmp/backoff.sqlite3",
            sqlite_policy=TEST_SQLITE_POLICY,
            image_edit_limit=5,
            planner_limit=6,
            busy_timeout_ms=5_000,
        ),
    )
    request = with_reference(gemini.edit_request(), first_image(prepared))
    original = OperationAdmission.wait_revoked

    async def run():
        waiting = asyncio.Event()
        loop = asyncio.get_running_loop()

        def observed_wait(admission, timeout):
            assert timeout == 10.0
            admissions.append(admission)
            loop.call_soon_threadsafe(waiting.set)
            return original(admission, timeout)

        monkeypatch.setattr(OperationAdmission, "wait_revoked", observed_wait)
        task = asyncio.create_task(adapter.edit(request, compile_gemini_instruction(request)))
        try:
            async with asyncio.timeout(WAIT):
                await waiting.wait()
            started = time.monotonic()
            if action == "cancel":
                task.cancel()
            elif action == "group_close":
                adapter._operations.begin_close()
            elif action == "parent_revoke":
                admissions[0]._parent.revoke()
            else:
                admissions[0]._parent.close()
            with pytest.raises(
                asyncio.CancelledError if action == "cancel" else AutoReferenceRevokedError
            ):
                await task
            assert time.monotonic() - started < 1.0, "cancellation waited out the 10s backoff"
        finally:
            if not task.done():
                task.cancel()
                with suppress(asyncio.CancelledError, AutoReferenceRevokedError):
                    await task

    prepared.use.dispatch(lambda: asyncio.run(run()))
    assert attempts == ["H"]
    assert not transport.calls


@pytest.mark.parametrize("phase", ["before_sleep", "before_retry"])
def test_revoked_worker_neither_sleeps_nor_retries(tmp_path, monkeypatch, phase):
    stored, _, prepared = prepared_at(tmp_path)
    attempts = []
    waits = []

    @contextmanager
    def busy():
        attempts.append("H")
        if phase == "before_sleep":
            current_admission().revoke()
        raise AutoReferenceHandoffBusyError("handoff_busy")
        yield  # pragma: no cover

    def expired_wait(admission, timeout):
        waits.append(timeout)
        admission.revoke()
        # Simulate revocation winning immediately after a timeout result.
        return False

    monkeypatch.setattr(stored.store, "_handoff_reservation", busy)
    monkeypatch.setattr(OperationAdmission, "wait_revoked", expired_wait)
    calls = []

    async def invoke(value):
        calls.append(value)

    async def run():
        with OperationGroup().operation():
            await access.release_to_transport_async(
                [access.ReferenceWireValue(first_image(prepared), "bytes")], invoke
            )

    with pytest.raises(AutoReferenceRevokedError, match="worker admission refused"):
        prepared.use.dispatch(lambda: asyncio.run(run()))
    assert attempts == ["H"]
    assert len(waits) == (0 if phase == "before_sleep" else 1)
    assert not calls
