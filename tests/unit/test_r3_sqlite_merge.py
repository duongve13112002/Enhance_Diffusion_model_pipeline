"""A3 / SQLite merge regressions with real stores and labelled SDK doubles."""

from __future__ import annotations

import asyncio
import threading
from contextlib import contextmanager

import pytest

from image_correction import auto_reference_access as access
from image_correction.admitted_threads import current_admission
from image_correction.correction_jobs import AutoReferenceRevokedError
from image_correction.editor_contracts import EditorResultStatus
from image_correction.gemini_call_ledger import GeminiCallLedger
from image_correction.reference_prompt_compiler import compile_gemini_instruction
from tests.sqlite_support import TEST_SQLITE_POLICY
from tests.unit import test_gemini_editor as gemini
from tests.unit.test_auto_reference_authority import prepared_at
from tests.unit.test_auto_reference_consumer_lifetime import with_reference
from tests.unit.test_auto_reference_one_door import first_image
from tests.unit.test_auto_reference_release_gate import clock_for


@pytest.mark.parametrize(
    "invalidate", ["none", "operation", "scope", "lease", "lease_deadline", "request_deadline"]
)
def test_gemini_union_gate_after_owned_preparation(tmp_path, monkeypatch, invalidate):
    stored, _, prepared = prepared_at(tmp_path)
    image = first_image(prepared)
    clock = clock_for(stored)
    transport = gemini.FakeInteractions(gemini.interaction())
    adapter, factory, _, _ = gemini.adapter(
        transport,
        ledger=GeminiCallLedger(
            tmp_path,
            tmp_path / ".tmp/merge-ledger.sqlite3",
            sqlite_policy=TEST_SQLITE_POLICY,
            image_edit_limit=5,
            planner_limit=6,
            busy_timeout_ms=5_000,
        ),
    )
    request = with_reference(gemini.edit_request(), image)
    order = []
    checks = []
    loop_thread = None
    connect = stored.store._connection
    reserve = stored.store._handoff_reservation
    check_release = access._check_release

    def counted_check(*args, **kwargs):
        checks.append(threading.get_ident())
        return check_release(*args, **kwargs)

    @contextmanager
    def off_loop_connection(*args, **kwargs):
        assert threading.get_ident() != loop_thread, "SQLite I/O on Gemini event loop"
        with connect(*args, **kwargs) as connection:
            yield connection

    @contextmanager
    def counted_reservation():
        order.append("H")
        with reserve():
            yield

    monkeypatch.setattr(stored.store, "_connection", off_loop_connection)
    monkeypatch.setattr(stored.store, "_handoff_reservation", counted_reservation)
    monkeypatch.setattr(access, "_check_release", counted_check)

    def consume():
        async def run():
            nonlocal loop_thread
            loop_thread = threading.get_ident()
            scope = access._SCOPE.get()
            assert scope is not None

            def prepare_destination():
                assert threading.get_ident() != loop_thread
                assert order == ["H"]
                order.append("prepare")
                if invalidate == "operation":
                    admission = current_admission()
                    assert admission is not None
                    admission.revoke()
                elif invalidate == "scope":
                    scope.active = False
                elif invalidate == "lease":
                    stored.store._auto_reference_leases.discard(scope.lease)
                elif invalidate == "lease_deadline":
                    clock[0] = scope.lease.deadline
                elif invalidate == "request_deadline":
                    clock[0] = stored.store.get_job(scope.lease.job_id).deadline_at

            def admit_destination():
                assert threading.get_ident() == loop_thread
                order.append("admit")
                asyncio.get_running_loop().call_soon(order.append, "scheduled")

            try:
                return await adapter.edit(
                    request,
                    compile_gemini_instruction(request),
                    pre_dispatch_prepare=prepare_destination,
                    pre_dispatch_validate=admit_destination,
                )
            finally:
                loop_thread = None

        return asyncio.run(run())

    if invalidate == "none":
        result = prepared.use.dispatch(consume)
        assert result.status is EditorResultStatus.COMPLETED
        assert len(transport.calls) == 1
    else:
        with pytest.raises(AutoReferenceRevokedError):
            prepared.use.dispatch(consume)
        assert not transport.calls
    assert order == ["H", "prepare", "admit", "scheduled"]
    assert len(checks) == 2  # One durable H check and one final local admission.
    assert checks[0] != checks[1]
    assert all(client.closed and client.aio.closed for client in factory.clients)


def test_cancel_during_reference_worker_revokes_and_drains(tmp_path, monkeypatch):
    _stored, _, prepared = prepared_at(tmp_path)
    transport = gemini.FakeInteractions(gemini.interaction())
    adapter, _, _, _ = gemini.adapter(
        transport,
        ledger=GeminiCallLedger(
            tmp_path,
            tmp_path / ".tmp/cancel-ledger.sqlite3",
            sqlite_policy=TEST_SQLITE_POLICY,
            image_edit_limit=5,
            planner_limit=6,
            busy_timeout_ms=5_000,
        ),
    )
    request = with_reference(gemini.edit_request(), first_image(prepared))
    entered = threading.Event()
    resume = threading.Event()
    captured = []
    original = access._Release.hand_off

    def paused_handoff(release):
        captured.append((release, current_admission()))
        entered.set()
        assert resume.wait(30)
        return original(release)

    monkeypatch.setattr(access._Release, "hand_off", paused_handoff)

    async def run():
        task = asyncio.create_task(adapter.edit(request, compile_gemini_instruction(request)))
        # A loaded CI runner can take long to reach the hand-off; a missed wait must fail as
        # such, not as "DID NOT RAISE" after the uncancelled edit finishes normally.
        reached = await asyncio.to_thread(entered.wait, 120)
        try:
            assert reached, "the reference worker never reached the hand-off"
            task.cancel()
            assert not captured[0][1].live()
            await asyncio.sleep(0)
            assert not task.done()
        finally:
            resume.set()
            if not reached:
                task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    prepared.use.dispatch(lambda: asyncio.run(run()))
    release = captured[0][0]
    assert not release.handed and not release._owned and release._resolved is None
    assert not transport.calls


@pytest.mark.asyncio
async def test_explicit_gemini_operation_close_in_final_destination_guard(tmp_path):
    transport = gemini.FakeInteractions(gemini.interaction())
    adapter, factory, _, _ = gemini.adapter(
        transport,
        ledger=GeminiCallLedger(
            tmp_path,
            tmp_path / ".tmp/explicit-ledger.sqlite3",
            sqlite_policy=TEST_SQLITE_POLICY,
            image_edit_limit=5,
            planner_limit=6,
            busy_timeout_ms=5_000,
        ),
    )
    request = gemini.edit_request()
    with pytest.raises(AutoReferenceRevokedError):
        await adapter.edit(
            request,
            compile_gemini_instruction(request),
            pre_dispatch_validate=adapter._operations.begin_close,
        )
    assert not transport.calls
    assert all(client.closed and client.aio.closed for client in factory.clients)
