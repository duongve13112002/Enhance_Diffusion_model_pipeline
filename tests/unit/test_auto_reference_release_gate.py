"""Attempt 7: the single release gate for automatic reference bytes (R2-F1, R2-F2, A7 table).

Every test here uses real stores, real registries, real consumers and labelled CPU
transport doubles. The two Sol reproductions are tracked regressions that fail on the
negative-control base (``9d362e0``) when ``gate_read`` is replaced by the old accessor.
"""

from __future__ import annotations

import asyncio
import base64
import itertools
import json
import threading
from contextlib import contextmanager, suppress
from contextvars import copy_context
from dataclasses import replace
from datetime import timedelta
from threading import Barrier, Event

import httpx
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

import image_correction.auto_reference_access as access
from image_correction import admitted_threads as admitted
from image_correction.admitted_threads import (
    _ADMISSION,
    OperationAdmission,
    submit_ephemeral_cpu_work,
)
from image_correction.auto_reference_access import (
    ReferenceWireValue,
    explicit_bytes,
    release_to_transport,
    release_to_transport_async,
)
from image_correction.auto_reference_audit import run_identity_judgement
from image_correction.correction_jobs import AutoReferencePurgeError, AutoReferenceRevokedError
from image_correction.editor_contracts import EditorResultStatus, ImageMediaType
from image_correction.gemini_call_ledger import GeminiCallLedger
from image_correction.openai_images_editor import OpenAIImagesEditorAdapter
from image_correction.qwen_client import AsyncQwenClient, InlineImageAttachment, QwenClient
from image_correction.reference_prompt_compiler import compile_gemini_instruction
from image_correction.visual_composition import QwenVisualVerifierTransport
from image_correction.visual_verifier import VisualVerifierCall, _attachment
from tests.config_factories import make_gemini_editor_settings
from tests.sqlite_support import TEST_SQLITE_POLICY
from tests.support.module_view import ModuleView
from tests.unit import test_gemini_editor as gemini
from tests.unit import test_openai_images_editor as images
from tests.unit import test_qwen_client as qwen
from tests.unit.auto_reference_doubles import inline_png
from tests.unit.test_auto_reference_authority import prepared_at
from tests.unit.test_auto_reference_consumer_lifetime import with_reference
from tests.unit.test_auto_reference_one_door import first_image, gate_read
from tests.unit.test_auto_reference_revocation import revoke

# A hang guard, never the deadline under test.
WAIT = 30
QWEN_CONFIG = qwen.QwenClientConfig(
    base_url="http://127.0.0.1:8080/v1", expected_model="qwen-local"
)


def carriers_of(prepared):
    return [entry.image for entry in prepared.images.values()]


def clock_for(stored):
    """A test-owned registry clock; the lease deadline already carries the margin."""
    clock = [stored.registry.auto_reference_now()]
    stored.registry._now = lambda: clock[0]
    return clock


def encoded(raw, encoding, media_type):
    if encoding == "bytes":
        return raw
    text = base64.b64encode(raw).decode("ascii")
    return f"data:{media_type};base64,{text}" if encoding == "url" else text


@contextmanager
def captured_releases():
    """White-box: every ``_Release`` built while active, to check its containers after."""
    created = []
    original = access._Release._resolve

    def resolve(self, value):
        if self not in created:
            created.append(self)
        return original(self, value)

    access._Release._resolve = resolve
    try:
        yield created
    finally:
        access._Release._resolve = original


def assert_cleared(releases, *, required=True):
    assert releases or not required, "no release was built"
    for release in releases:
        assert release._resolved is None and release._owned == []


# R2-F1 (ATK-CON-01, CON-06): cancellation before drain inside the dispatch.


def test_f1_cancelled_images_preflight_is_refused_while_the_owner_drains(tmp_path, monkeypatch):
    _stored, _, prepared = prepared_at(tmp_path)
    image = first_image(prepared)
    request = with_reference(images.edit_request(), image)
    config = images.config(request_timeout_seconds=WAIT)
    instruction = images.route_instruction(request, config)
    transport = images.FakeTransport()
    adapter = images.adapter(transport, settings=config)
    started, release = Event(), Event()
    observed, refused = [], []
    original = adapter._prepare_request

    def blocking_preflight(active_request, active_instruction):
        started.set()
        assert release.wait(WAIT)
        # The worker resumes after its owner was cancelled and is draining in close().
        try:
            observed.append(gate_read(image) is not None)
        except AutoReferenceRevokedError:
            refused.append(True)
        return original(active_request, active_instruction)

    monkeypatch.setattr(adapter, "_prepare_request", blocking_preflight)

    async def consume():
        active = asyncio.create_task(adapter.edit(request, instruction))
        assert await asyncio.to_thread(started.wait, WAIT)
        active.cancel()
        with pytest.raises(asyncio.CancelledError):
            await active
        closing = asyncio.create_task(adapter.close())
        await asyncio.sleep(0.02)
        assert not closing.done()
        release.set()
        await closing

    prepared.use.dispatch(lambda: asyncio.run(consume()))
    assert observed == [] and refused == [True]
    assert not transport.calls and transport.closed == 1


def test_cancelling_admitted_work_revokes_synchronously_before_any_drain(tmp_path):
    _stored, _, prepared = prepared_at(tmp_path)
    image = first_image(prepared)
    entered, release, finished = Event(), Event(), Event()
    outcome = []

    def worker():
        entered.set()
        assert release.wait(WAIT)
        try:
            outcome.append(gate_read(image) is not None)
        except AutoReferenceRevokedError:
            outcome.append("refused")
        finally:
            finished.set()

    async def consume():
        work = submit_ephemeral_cpu_work(worker)
        assert await asyncio.to_thread(entered.wait, WAIT)
        assert work.cancel() is True
        # Revoked before the owner can drain, close or even await the cancellation.
        assert not work.admission.live()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await work
        assert await asyncio.to_thread(finished.wait, WAIT)

    prepared.use.dispatch(lambda: asyncio.run(consume()))
    assert outcome == ["refused"]


def test_cancel_racing_the_gate_never_admits_after_cancel_returned(tmp_path, monkeypatch):
    """ATK-CON-03: the admission check and ``cancel()`` share the admission lock."""

    _stored, _, prepared = prepared_at(tmp_path)
    image = first_image(prepared)
    sequence = itertools.count()
    passed: list[int] = []
    original_check = access._check_release

    def check(scope, retry_deadline=None):
        original_check(scope, retry_deadline)
        passed.append(next(sequence))

    monkeypatch.setattr(access, "_check_release", check)

    async def one_round():
        barrier = Barrier(2)
        finished = Event()
        passed.clear()

        def worker():
            try:
                barrier.wait(WAIT)
                with suppress(AutoReferenceRevokedError):
                    release_to_transport(ReferenceWireValue(image, "bytes"), lambda _: None)
            finally:
                finished.set()

        work = submit_ephemeral_cpu_work(worker)

        def cancel():
            barrier.wait(WAIT)
            work.cancel()
            return next(sequence)

        cancelled_at = await asyncio.to_thread(cancel)
        assert await asyncio.to_thread(finished.wait, WAIT)
        with suppress(asyncio.CancelledError):
            await work
        return (passed[0] if passed else None, cancelled_at)

    async def consume():
        return [await one_round() for _ in range(30)]

    rounds = prepared.use.dispatch(lambda: asyncio.run(consume()))
    assert len(rounds) == 30
    # A check that passed did so before ``cancel()`` returned; a later pass is a race leak.
    assert all(passed_at is None or passed_at < cancelled_at for passed_at, cancelled_at in rounds)


# Interleavings of every revocation event with every gate phase (ATK-CON-03, TOC-01,
# TOC-02, FAIL-01, FAIL-03): the transport sees material only when nothing landed before
# the handoff, and nothing outside the dispatch ever observes bytes.

EVENTS = ("deadline", "scope", "lease", "admission", "purge")
POINTS = ("before", "read", "encode", "invoke")
_EXAMPLES = itertools.count()


def run_interleaving(root, steps, encoding, fields):
    stored, _, prepared = prepared_at(root)
    carriers = carriers_of(prepared)[:fields]
    clock = clock_for(stored)
    seen, fired = [], []
    plan = {"images": [ReferenceWireValue(carrier, encoding) for carrier in carriers], "p": 1}
    revoked = OperationAdmission()
    revoked.revoke()
    expected = [
        encoded(stored.built.blobs[c.blob.sha256], encoding, c.descriptor.media_type.value)
        for c in carriers
    ]
    results = []
    earliest = min(POINTS.index(at) for _, at in steps)

    def consume():
        scope = access._SCOPE.get()
        tokens = []

        def apply(event):
            if event == "deadline":
                clock[0] = scope.lease.deadline
            elif event == "scope":
                scope.active = False
            elif event == "lease":
                stored.store._auto_reference_leases.discard(scope.lease)
            elif event == "admission":
                tokens.append(_ADMISSION.set(revoked))
            else:
                with pytest.raises(AutoReferencePurgeError, match="active"):
                    revoke(stored)

        def fire(point):
            for event, at in steps:
                if at == point and (event, at) not in fired:
                    fired.append((event, at))
                    apply(event)

        real_resolve, real_read = stored.registry.resolve, access._read

        def resolve(*args, **kwargs):
            result = real_resolve(*args, **kwargs)
            fire("read")
            return result

        def read(image):
            data = real_read(image)
            fire("encode")
            return data

        stored.registry.resolve, access._read = resolve, read
        try:
            fire("before")

            def invoke(wire):
                fire("invoke")
                seen.append(list(wire["images"]))
                return "sent"

            with captured_releases() as releases:
                try:
                    results.append(release_to_transport(plan, invoke))
                except AutoReferenceRevokedError:
                    results.append(None)
            # An event landing before the release may refuse it before it is built.
            assert_cleared(releases, required=earliest > 0)
        finally:
            stored.registry.resolve, access._read = real_resolve, real_read
            for token in reversed(tokens):
                _ADMISSION.reset(token)

    with suppress(AutoReferenceRevokedError):
        prepared.use.dispatch(consume)
    if earliest < POINTS.index("invoke"):
        assert seen == [] and results == [None]
    else:
        assert seen == [expected] and results == ["sent"]
    # The plan is a recipe before and after: no bytes, no mutation (ATK-TOC-06).
    assert all(isinstance(item, ReferenceWireValue) for item in plan["images"])
    assert plan["p"] == 1
    for carrier in carriers:
        with pytest.raises(AutoReferenceRevokedError):
            gate_read(carrier)
    assert not stored.store._auto_reference_leases


@settings(
    max_examples=40,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture, HealthCheck.too_slow],
)
@given(
    steps=st.lists(
        st.tuples(st.sampled_from(EVENTS), st.sampled_from(POINTS)),
        min_size=1,
        max_size=3,
        unique=True,
    ),
    encoding=st.sampled_from(["bytes", "base64", "url"]),
    fields=st.integers(min_value=1, max_value=2),
)
def test_release_interleavings_property(tmp_path, steps, encoding, fields):
    run_interleaving(tmp_path / f"example-{next(_EXAMPLES)}", steps, encoding, fields)


@pytest.mark.parametrize("point", POINTS)
@pytest.mark.parametrize("event", EVENTS)
def test_every_event_at_every_point_is_pinned(tmp_path, event, point):
    """The derandomized sweep behind the property: each single-event interleaving."""
    run_interleaving(tmp_path, [(event, point)], "url", 2)


# R2-F2 (ATK-TOC-01): encoding and transport invocation after the last deadline check.


@pytest.mark.parametrize("encoding", ["base64", "url"])
def test_f2_encoding_that_crosses_the_deadline_is_refused_at_the_gate(
    tmp_path, monkeypatch, encoding
):
    stored, _, prepared = prepared_at(tmp_path)
    image = first_image(prepared)
    clock = clock_for(stored)
    observed, encodings = [], []
    real_b64encode = base64.b64encode

    def slow_b64encode(data):
        encodings.append(True)
        clock[0] = access._SCOPE.get().lease.deadline
        return real_b64encode(data)

    monkeypatch.setattr(access.base64, "b64encode", slow_b64encode)

    def consume():
        with pytest.raises(AutoReferenceRevokedError):
            release_to_transport(ReferenceWireValue(image, encoding), observed.append)

    with suppress(AutoReferenceRevokedError):
        prepared.use.dispatch(consume)
    assert encodings == [True] and observed == []


def test_f2_gemini_transport_is_not_invoked_when_encoding_crosses_the_deadline(
    tmp_path, monkeypatch
):
    stored, _, prepared = prepared_at(tmp_path)
    image = first_image(prepared)
    clock = clock_for(stored)
    sent = []
    real_b64encode = base64.b64encode

    def slow_b64encode(data):
        scope = access._SCOPE.get()
        if scope is not None:
            # The fixture encodes its own response outside any dispatch.
            clock[0] = scope.lease.deadline
        return real_b64encode(data)

    class Transport(gemini.FakeInteractions):
        async def create(self, **kwargs):
            sent.append([block.get("data") for block in kwargs["input"]])
            return await super().create(**kwargs)

    monkeypatch.setattr(access.base64, "b64encode", slow_b64encode)
    request = with_reference(gemini.edit_request(), image)
    adapter, factory, _, _ = gemini.adapter(
        Transport(gemini.interaction()),
        ledger=GeminiCallLedger(
            tmp_path,
            tmp_path / ".tmp/ledger.sqlite3",
            sqlite_policy=TEST_SQLITE_POLICY,
            image_edit_limit=5,
            planner_limit=6,
            busy_timeout_ms=5_000,
        ),
    )

    def invoke():
        return asyncio.run(adapter.edit(request, compile_gemini_instruction(request)))

    with pytest.raises(AutoReferenceRevokedError):
        prepared.use.dispatch(invoke)
    assert sent == []
    assert all(client.closed and client.aio.closed for client in factory.clients)


@pytest.mark.parametrize("mode", ["sync", "async"])
def test_f2_qwen_transport_is_not_invoked_when_encoding_crosses_the_deadline(
    tmp_path, monkeypatch, mode
):
    stored, _, prepared = prepared_at(tmp_path)
    clock = clock_for(stored)
    sent = []
    real_b64encode = base64.b64encode

    def slow_b64encode(data):
        clock[0] = access._SCOPE.get().lease.deadline
        return real_b64encode(data)

    class SyncTransport(qwen.FakeTransport):
        def create_completion(self, **kwargs):
            sent.append(kwargs["messages"])
            return qwen._response('{"ok":true}')

    class AsyncTransport(qwen.AsyncFakeTransport):
        async def create_completion(self, **kwargs):
            sent.append(kwargs["messages"])
            return qwen._response('{"ok":true}')

    monkeypatch.setattr(access.base64, "b64encode", slow_b64encode)

    def consume():
        attachment = prepared.identity_items[0].judged_item().reference
        kwargs = {
            "system_text": "system",
            "user_text": "user",
            "images": (attachment,),
            "owner_run_id": "test-identity",
            "stage": "verify",
            "response_schema": {},
        }
        if mode == "sync":
            with QwenClient(
                project_root=tmp_path, config=QWEN_CONFIG, transport=SyncTransport()
            ) as client:
                return client.request_inline_completion(**kwargs)

        async def invoke():
            async with AsyncQwenClient(
                project_root=tmp_path, config=QWEN_CONFIG, transport=AsyncTransport()
            ) as client:
                return await client.request_inline_completion(**kwargs, timeout_seconds=30)

        return asyncio.run(invoke())

    # The refusal is authority, not availability: it is never a QwenClientError.
    with pytest.raises(AutoReferenceRevokedError):
        prepared.use.dispatch(consume)
    assert sent == []


def test_multi_field_plan_is_refused_whole_and_partial_material_is_cleared(tmp_path, monkeypatch):
    """ATK-TOC-02 and FAIL-01: the clock crosses between two automatic fields."""

    stored, _, prepared = prepared_at(tmp_path)
    first, second = carriers_of(prepared)[:2]
    clock = clock_for(stored)
    observed, reads = [], []
    real_read = access._read

    def read(image):
        reads.append(True)
        data = real_read(image)
        if len(reads) == 1:
            # The clock crosses after the first field's bytes exist, before the second's.
            clock[0] = access._SCOPE.get().lease.deadline
        return data

    monkeypatch.setattr(access, "_read", read)

    def consume():
        plan = {"images": [ReferenceWireValue(first, "bytes"), ReferenceWireValue(second, "url")]}
        with captured_releases() as releases, pytest.raises(AutoReferenceRevokedError):
            release_to_transport(plan, observed.append)
        assert_cleared(releases)

    with suppress(AutoReferenceRevokedError):
        prepared.use.dispatch(consume)
    assert observed == [] and len(reads) == 2


@pytest.mark.parametrize("expire", [False, True])
def test_gemini_retry_passes_the_gate_again_or_is_refused(tmp_path, expire):
    """ATK-CON-04 and TOC-03: attempt 1 is a fresh release, never attempt 0's payload."""

    stored, _, prepared = prepared_at(tmp_path)
    image = first_image(prepared)
    raw = stored.built.blobs[image.blob.sha256]
    clock = clock_for(stored)
    sent, retained = [], []

    class Ledger(GeminiCallLedger):
        async def mark_retryable_failure(self, reservation, reason):
            if expire:
                clock[0] = access._SCOPE.get().lease.deadline
            return await super().mark_retryable_failure(reservation, reason)

    class Transport(gemini.ScriptedInteractions):
        async def create(self, **kwargs):
            blocks = kwargs["input"]
            retained.append(blocks)
            sent.append(
                any(block.get("data") == base64.b64encode(raw).decode("ascii") for block in blocks)
            )
            return await super().create(**kwargs)

    failure = gemini.genai_errors.APIError(
        429,
        {"status": "RESOURCE_EXHAUSTED", "message": gemini.DUMMY_KEY},
        httpx.Response(429, headers={"Retry-After": "0"}),
    )
    request = with_reference(gemini.edit_request(), image)
    adapter, factory, _, _ = gemini.adapter(
        Transport([failure, gemini.interaction()]),
        ledger=Ledger(
            tmp_path,
            tmp_path / ".tmp/retry-ledger.sqlite3",
            busy_timeout_ms=5000,
            sqlite_policy=TEST_SQLITE_POLICY,
            image_edit_limit=5,
            planner_limit=6,
        ),
        settings=make_gemini_editor_settings(max_safe_transport_attempts=2),
    )

    def invoke():
        return asyncio.run(adapter.edit(request, compile_gemini_instruction(request)))

    if expire:
        with pytest.raises(AutoReferenceRevokedError):
            prepared.use.dispatch(invoke)
        assert sent == [True] and retained == [[]]
    else:
        result = prepared.use.dispatch(invoke)
        assert result.status is EditorResultStatus.COMPLETED, result.reason_codes
        assert sent == [True, True] and retained == [[], []]
    assert all(client.closed and client.aio.closed for client in factory.clients)


@pytest.mark.parametrize("outcome", ["complete", "cancel"])
def test_async_invocation_follows_the_handoff_and_is_cleared_after_awaiting(tmp_path, outcome):
    """ATK-TOC-04 and CON-05: the awaitable sees the bytes; cancellation clears them."""

    stored, _, prepared = prepared_at(tmp_path)
    image = first_image(prepared)
    raw = stored.built.blobs[image.blob.sha256]
    seen = []

    def consume():
        gate = asyncio.Event()

        def invoke(wire):
            async def send():
                await gate.wait()
                seen.append(wire["images"][0] == raw)
                return "sent"

            return send()

        async def run():
            with captured_releases() as releases:
                task = asyncio.create_task(
                    release_to_transport_async(
                        {"images": [ReferenceWireValue(image, "bytes")]}, invoke
                    )
                )
                await asyncio.sleep(0.01)
                assert not task.done()
                if outcome == "cancel":
                    task.cancel()
                    with pytest.raises(asyncio.CancelledError):
                        await task
                else:
                    gate.set()
                    assert await task == "sent"
            assert_cleared(releases)

        asyncio.run(run())

    prepared.use.dispatch(consume)
    assert seen == ([True] if outcome == "complete" else [])


def test_handoff_commits_under_the_lock_and_a_scope_exit_leaves_handed_releases_owned(tmp_path):
    """ATK-TOC-05 (A7 fix): the handoff is the ordering point; the transport runs unlocked.

    A scope exit after the handoff neither waits for the transport nor clears the
    buffers it still reads; the release clears them when the invocation returns.
    """

    stored, _, prepared = prepared_at(tmp_path)
    image = first_image(prepared)
    raw = stored.built.blobs[image.blob.sha256]
    in_invoke, release, finished = Event(), Event(), Event()
    seen, locks = [], []

    def worker():
        def invoke(wire):
            in_invoke.set()
            assert release.wait(WAIT)
            # The dispatch has exited by now; the handed container is still intact.
            seen.append(wire["images"] == [raw])
            return "sent"

        try:
            with captured_releases() as releases:
                plan = {"images": [ReferenceWireValue(image, "bytes")]}
                seen.append(release_to_transport(plan, invoke))
            assert_cleared(releases)
        finally:
            finished.set()

    async def consume():
        submit_ephemeral_cpu_work(worker)
        assert await asyncio.to_thread(in_invoke.wait, WAIT)
        locks.append(admitted.AUTHORITY_LOCK.acquire(blocking=False))
        if locks[-1]:
            admitted.AUTHORITY_LOCK.release()

    dispatcher = threading.Thread(
        target=lambda: prepared.use.dispatch(lambda: asyncio.run(consume()))
    )
    dispatcher.start()
    assert in_invoke.wait(WAIT)
    dispatcher.join(WAIT)
    assert not dispatcher.is_alive(), "dispatch exit waited for an in-flight transport"
    release.set()
    assert finished.wait(WAIT)
    assert locks == [True] and seen == [True, "sent"]


@pytest.mark.parametrize("interrupt", [KeyboardInterrupt, SystemExit, asyncio.CancelledError])
def test_base_exceptions_propagate_unchanged_and_clear_the_release(tmp_path, interrupt):
    """ATK-CON-07 (T3): exact type, lock released, containers cleared."""

    _stored, _, prepared = prepared_at(tmp_path)
    image = first_image(prepared)

    def consume():
        def invoke(wire):
            raise interrupt()

        with captured_releases() as releases, pytest.raises(interrupt):
            release_to_transport({"images": [ReferenceWireValue(image, "bytes")]}, invoke)
        assert_cleared(releases)
        assert admitted.AUTHORITY_LOCK.acquire(blocking=False)
        admitted.AUTHORITY_LOCK.release()

    prepared.use.dispatch(consume)


def test_admitted_worker_thread_ends_after_its_work(tmp_path):
    """ATK-CON-08: the one-worker executor is released once the work settles."""

    _stored, _, prepared = prepared_at(tmp_path)
    image = first_image(prepared)

    async def consume():
        assert await submit_ephemeral_cpu_work(gate_read, image)
        for _ in range(WAIT * 100):
            names = [t.name for t in threading.enumerate() if t.name.startswith("admitted-cpu")]
            if not names:
                return
            await asyncio.sleep(0.01)
        pytest.fail(f"lingering admitted worker threads: {names}")

    prepared.use.dispatch(lambda: asyncio.run(consume()))


def test_concurrent_admissions_are_distinct(tmp_path):
    """ATK-ID-01: cancelling one owned worker never touches a sibling's admission."""

    stored, _, prepared = prepared_at(tmp_path)
    image = first_image(prepared)
    raw = stored.built.blobs[image.blob.sha256]
    entered = [Event(), Event()]
    release = Event()
    outcomes = {}

    def worker(index):
        entered[index].set()
        assert release.wait(WAIT)
        try:
            outcomes[index] = gate_read(image) == raw
        except AutoReferenceRevokedError:
            outcomes[index] = "refused"

    async def consume():
        first = submit_ephemeral_cpu_work(worker, 0)
        second = submit_ephemeral_cpu_work(worker, 1)
        for event in entered:
            assert await asyncio.to_thread(event.wait, WAIT)
        first.cancel()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await first
        await second

    prepared.use.dispatch(lambda: asyncio.run(consume()))
    assert outcomes == {0: "refused", 1: True}


def test_finished_admission_and_copied_worker_context_are_refused(tmp_path):
    """ATK-ID-02 and ID-03: a closed token or a worker's retained context admits nothing."""

    _stored, _, prepared = prepared_at(tmp_path)
    image = first_image(prepared)
    contexts = []

    async def consume():
        work = submit_ephemeral_cpu_work(lambda: contexts.append(copy_context()))
        await work
        assert not work.admission.live()
        assert gate_read(image)
        with pytest.raises(AutoReferenceRevokedError):
            contexts[0].run(gate_read, image)
        token = _ADMISSION.set(work.admission)
        try:
            with pytest.raises(AutoReferenceRevokedError):
                gate_read(image)
        finally:
            _ADMISSION.reset(token)
        assert gate_read(image)

    prepared.use.dispatch(lambda: asyncio.run(consume()))


def test_sync_images_transport_failure_clears_the_multipart_parts(tmp_path):
    """ATK-PRO-06: a transport exception leaves no released bytes behind."""

    _stored, _, prepared = prepared_at(tmp_path)
    image = first_image(prepared)
    request = with_reference(images.edit_request(), image)
    config = images.config(request_timeout_seconds=WAIT)
    transport = images.FakeSyncTransport(failure=RuntimeError("labelled transport failure"))
    adapter = OpenAIImagesEditorAdapter(
        config,
        lambda: images.SECRET,
        transport=transport,
        prompt_token_counter=images.counter_for(config),
    )
    try:
        with captured_releases() as releases:
            result = prepared.use.dispatch(
                lambda: adapter.edit(request, images.route_instruction(request, config))
            )
        assert_cleared(releases)
    finally:
        adapter.close()
    assert result.status is EditorResultStatus.FAILED
    assert transport.calls[0]["images"] == []


def test_visual_verifier_timeout_refuses_the_late_qwen_call(tmp_path):
    """ATK-PRO-03 and CON-02: the owned worker outlives ``wait_for`` but releases nothing."""

    _stored, _, prepared = prepared_at(tmp_path)
    image = first_image(prepared)
    block, finished = Event(), Event()
    sent = []

    class SyncTransport(qwen.FakeTransport):
        def create_completion(self, **kwargs):
            sent.append(kwargs["messages"])
            return qwen._response('{"ok":true}')

    def consume():
        with QwenClient(
            project_root=tmp_path, config=QWEN_CONFIG, transport=SyncTransport()
        ) as client:

            @contextmanager
            def client_context():
                assert block.wait(WAIT)
                try:
                    yield client
                finally:
                    finished.set()

            transport = QwenVisualVerifierTransport(
                client_context=client_context, expected_model_id="qwen-local"
            )
            call = VisualVerifierCall(
                request_id="test-visual",
                evidence_source="local_live",
                model_id="qwen-local",
                system_text="system",
                user_text="user",
                prompt_sha256="a" * 64,
                image_manifest_sha256="b" * 64,
                images=(_attachment(0, "REFERENCE:test", image),),
                response_schema={},
            )

            async def run():
                with pytest.raises(TimeoutError):
                    await asyncio.wait_for(transport(call), timeout=0.05)
                block.set()
                assert await asyncio.to_thread(finished.wait, WAIT)

            try:
                asyncio.run(run())
            finally:
                transport.close()

    prepared.use.dispatch(consume)
    assert sent == []


def test_identity_split_calls_each_pass_the_gate(tmp_path):
    """ATK-PRO-04: the second split call is refused once the lease deadline passed."""

    stored, _, prepared = prepared_at(tmp_path)
    clock = clock_for(stored)
    sent = []
    # One matched keyword exists; a second item over the same carrier forces a split.
    item = prepared.identity_items[0].judged_item()
    items = (item, replace(item, keyword_id="K2"))

    class Transport(qwen.FakeTransport):
        def create_completion(self, **kwargs):
            sent.append(len(kwargs["messages"][1]["content"]))
            clock[0] = access._SCOPE.get().lease.deadline
            return qwen._response(json.dumps({"verdicts": []}))

    def consume():
        with QwenClient(project_root=tmp_path, config=QWEN_CONFIG, transport=Transport()) as client:

            def judge(**kwargs):
                raw = client.request_inline_completion(**kwargs, stage="reference_identity")
                return raw.content, raw.sha256

            return run_identity_judgement(
                judge,
                candidate=inline_png("CANDIDATE", "candidate", 7),
                items=items,
                max_references_per_call=1,
                max_extra_calls=1,
                owner_run_id="test-identity",
            )

    with pytest.raises(AutoReferenceRevokedError):
        prepared.use.dispatch(consume)
    assert len(sent) == 1


@pytest.mark.parametrize("offset_us", [-1, 0])
def test_release_boundary_is_exactly_the_lease_deadline(tmp_path, monkeypatch, offset_us):
    """ATK-PRO-05: ``now < deadline`` with the margin already inside the deadline."""

    stored, _, prepared = prepared_at(tmp_path)
    image = first_image(prepared)
    clock = clock_for(stored)
    observed = []
    real_read = access._read
    # Isolate the aware-clock boundary from elapsed validation time. A9 separately
    # advances monotonic time during validation and proves that cap refuses H.
    monkeypatch.setattr(access, "time", ModuleView(access.time, monotonic=lambda: 100.0))

    def read(carrier):
        # The clock lands after the store door's own checks, so only the gate decides.
        data = real_read(carrier)
        clock[0] = access._SCOPE.get().lease.deadline + timedelta(microseconds=offset_us)
        return data

    monkeypatch.setattr(access, "_read", read)

    def consume():
        release_to_transport(ReferenceWireValue(image, "bytes"), observed.append)

    if offset_us < 0:
        with suppress(AutoReferenceRevokedError):
            prepared.use.dispatch(consume)
        assert observed == [stored.built.blobs[image.blob.sha256]]
    else:
        with pytest.raises(AutoReferenceRevokedError):
            prepared.use.dispatch(consume)
        assert observed == []


@pytest.mark.parametrize(
    "consumer", ["images-async", "images-sync", "qwen-sync", "qwen-async", "gemini"]
)
def test_release_refusals_are_never_masked_as_consumer_failures(tmp_path, consumer):
    """ATK-FAIL-02: every consumer re-raises the refusal instead of mapping it."""

    stored, _, prepared = prepared_at(tmp_path)
    image = first_image(prepared)
    clock = clock_for(stored)
    calls, raised_by_consumer = [], []

    def expire():
        clock[0] = access._SCOPE.get().lease.deadline

    def consume():
        # The consumer call itself must raise the refusal; the dispatch exit recheck
        # raising later would hide a consumer that mapped it to its own failure code.
        with pytest.raises(AutoReferenceRevokedError):
            invoke_consumer()
        raised_by_consumer.append(True)

    def invoke_consumer():
        expire()
        if consumer.startswith("images"):
            request = with_reference(images.edit_request(), image)
            config = images.config(request_timeout_seconds=WAIT)
            instruction = images.route_instruction(request, config)
            if consumer == "images-sync":
                transport = images.FakeSyncTransport()
                adapter = OpenAIImagesEditorAdapter(
                    config,
                    lambda: images.SECRET,
                    transport=transport,
                    prompt_token_counter=images.counter_for(config),
                )
                calls.append(transport.calls)
                try:
                    return adapter.edit(request, instruction)
                finally:
                    adapter.close()
            transport = images.FakeTransport()
            adapter = images.adapter(transport, settings=config)
            calls.append(transport.calls)

            async def run():
                try:
                    return await adapter.edit(request, instruction)
                finally:
                    await adapter.close()
                    assert adapter._active_requests == 0

            return asyncio.run(run())
        if consumer == "gemini":
            request = with_reference(gemini.edit_request(), image)
            transport = gemini.FakeInteractions(gemini.interaction())
            adapter, factory, _, _ = gemini.adapter(
                transport,
                ledger=GeminiCallLedger(
                    tmp_path,
                    tmp_path / ".tmp/ledger.sqlite3",
                    sqlite_policy=TEST_SQLITE_POLICY,
                    image_edit_limit=5,
                    planner_limit=6,
                    busy_timeout_ms=5_000,
                ),
            )
            calls.append(transport.calls)
            try:
                return asyncio.run(adapter.edit(request, compile_gemini_instruction(request)))
            finally:
                assert all(client.closed and client.aio.closed for client in factory.clients)
        attachment = prepared.identity_items[0].judged_item().reference
        kwargs = {
            "system_text": "system",
            "user_text": "user",
            "images": (attachment,),
            "owner_run_id": "test-identity",
            "stage": "verify",
            "response_schema": {},
        }
        if consumer == "qwen-sync":
            transport = qwen.FakeTransport([qwen._response("{}")])
            calls.append(transport.calls)
            with QwenClient(
                project_root=tmp_path, config=QWEN_CONFIG, transport=transport
            ) as client:
                return client.request_inline_completion(**kwargs)
        async_transport = qwen.AsyncFakeTransport([qwen._response("{}")])
        calls.append(async_transport.calls)

        async def invoke():
            async with AsyncQwenClient(
                project_root=tmp_path, config=QWEN_CONFIG, transport=async_transport
            ) as client:
                return await client.request_inline_completion(**kwargs, timeout_seconds=30)

        return asyncio.run(invoke())

    with suppress(AutoReferenceRevokedError):
        prepared.use.dispatch(consume)
    assert raised_by_consumer == [True] and calls == [[]]


def test_refusal_releases_the_lease_so_a_purge_can_proceed(tmp_path):
    """ATK-FAIL-03: a refused release holds nothing after the dispatch drains."""

    stored, _, prepared = prepared_at(tmp_path)
    image = first_image(prepared)
    clock = clock_for(stored)

    def consume():
        clock[0] = access._SCOPE.get().lease.deadline
        with pytest.raises(AutoReferenceRevokedError):
            release_to_transport(ReferenceWireValue(image, "bytes"), lambda _: None)

    with pytest.raises(AutoReferenceRevokedError):
        prepared.use.dispatch(consume)
    assert not stored.store._auto_reference_leases
    purged = stored.store.purge_auto_reference_images("job-1", reason="rights_revoked")
    assert purged.removed >= 1


def test_admission_state_machine_is_thread_safe_and_irreversible():
    """ATK-FAIL-04: revoke and close race from many threads; revoked always wins."""

    for order in ("revoke-close", "close-revoke"):
        admission = OperationAdmission()
        barrier = Barrier(10)

        def race(index, admission=admission, barrier=barrier, order=order):
            barrier.wait(WAIT)
            first, second = (admission.revoke, admission.close)
            if order == "close-revoke":
                first, second = second, first
            (first if index % 2 else second)()
            (second if index % 2 else first)()

        threads = [threading.Thread(target=race, args=(index,)) for index in range(10)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(WAIT)
        assert admission._state == "revoked" and not admission.live()
    closed = OperationAdmission()
    closed.close()
    assert closed._state == "closed" and not closed.live()
    closed.revoke()
    assert closed._state == "revoked"
    parent, child = OperationAdmission(), OperationAdmission(parent=OperationAdmission())
    assert parent.live() and child.live()
    child._parent.revoke()
    assert not child.live()


@pytest.mark.parametrize("forgery", ["digest", "media_type", "transform"])
def test_refusal_errors_carry_no_reference_bytes(tmp_path, forgery):
    """ATK-FAIL-05 and TOC-06: forged provenance is refused with byte-free errors."""

    stored, _, prepared = prepared_at(tmp_path)
    image = first_image(prepared)
    raw = stored.built.blobs[image.blob.sha256]
    canaries = (repr(raw), base64.b64encode(raw).decode("ascii"), raw.hex())
    if forgery == "digest":
        forged = replace(image, descriptor=image.descriptor.model_copy(update={"sha256": "0" * 64}))
    elif forgery == "media_type":
        forged = replace(
            image,
            descriptor=image.descriptor.model_copy(update={"media_type": ImageMediaType.JPEG}),
        )
    else:
        forged = replace(
            image,
            transforms=(access.ReferenceTransform("lanczos", 1, 1, 16, 0, "0" * 64, None),),
        )
    observed = []

    def consume():
        with pytest.raises(AutoReferenceRevokedError) as error:
            release_to_transport(ReferenceWireValue(forged, "url"), observed.append)
        chain, cursor = [], error.value
        while cursor is not None and cursor not in chain:
            chain.append(cursor)
            cursor = cursor.__cause__ or cursor.__context__
        for item in chain:
            text = repr(item) + str(item) + repr(item.args)
            assert not any(canary in text for canary in canaries)

    prepared.use.dispatch(consume)
    assert observed == []


def test_no_accessor_outside_the_gate_returns_automatic_bytes(tmp_path):
    """ATK-BYP-01 and BYP-04: carriers, attachments and byte helpers refuse everywhere."""

    _stored, _, prepared = prepared_at(tmp_path)
    image = first_image(prepared)

    def probe():
        with pytest.raises(AttributeError):
            _ = image.data
        with pytest.raises(AutoReferenceRevokedError):
            explicit_bytes(image)
        inline = prepared.identity_items[0].judged_item().reference
        assert isinstance(inline, InlineImageAttachment)
        with pytest.raises(AutoReferenceRevokedError):
            _ = inline.data
        wire = ReferenceWireValue(image, "bytes")
        assert not any(name.endswith("data") for name in dir(wire))
        assert "redacted" in repr(wire)

    probe()
    prepared.use.dispatch(probe)

    def visual_probe():
        attachment = _attachment(2, "REFERENCE:test", image)
        with pytest.raises(AutoReferenceRevokedError):
            _ = attachment.data

    prepared.use.dispatch(visual_probe)
