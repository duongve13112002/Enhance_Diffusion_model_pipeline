"""Attempt 7 fix: one linearization protocol for the handoff, cancel, close and purge.

Every Sol round-1 reproduction (A7-SOL-F1, F2, F3) is a tracked regression here, with
real stores, registries and consumers and labelled CPU doubles; the F3 test drives the
installed OpenAI SDK and HTTP stack over a test-owned socket double, offline. The
declared boundary is asserted, never assumed: an event linearized after the handoff
addresses a copy already handed to the transport, so exactly one send is observed; an
event linearized before the handoff refuses it and nothing is sent.

``OperationGroup`` and ``AUTHORITY_LOCK`` are reached through the module object so
that, on the attempt-7 base, the F1 and F2 regressions fail on behaviour rather than at
import time (negative control recorded in the task file).
"""

from __future__ import annotations

import asyncio
import base64
import inspect
import itertools
import json
import threading
import time
from contextlib import contextmanager, suppress
from threading import Event

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from image_correction import admitted_threads as admitted
from image_correction.admitted_threads import (
    _ADMISSION,
    OperationAdmission,
    current_admission,
    run_admitted_thread,
    submit_ephemeral_cpu_work,
)
from image_correction.auto_reference_access import ReferenceWireValue, release_to_transport
from image_correction.correction_jobs import AutoReferencePurgeError, AutoReferenceRevokedError
from image_correction.openai_images_editor import OpenAIImagesEditorAdapter
from image_correction.qwen_client import AsyncQwenClient, QwenClient
from image_correction.visual_composition import QwenVisualVerifierTransport
from image_correction.visual_verifier import VisualVerifierCall, _attachment
from tests.unit import test_openai_images_editor as images
from tests.unit import test_qwen_client as qwen
from tests.unit.test_auto_reference_authority import prepared_at
from tests.unit.test_auto_reference_consumer_lifetime import with_reference
from tests.unit.test_auto_reference_one_door import first_image, gate_read
from tests.unit.test_auto_reference_release_gate import (
    QWEN_CONFIG,
    assert_cleared,
    captured_releases,
    encoded,
)
from tests.unit.test_auto_reference_revocation import revoke

# A hang guard, never the deadline under test.
WAIT = 30
# How long the watchdog lets an issuer block on the lock before resuming the check.
WATCHDOG_DELAY = 0.05


def wait_any(*events: Event, timeout: float = WAIT) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if any(event.is_set() for event in events):
            return True
        time.sleep(0.002)
    return False


def wait_until(predicate, timeout: float = WAIT) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.002)
    return False


def data_url(raw: bytes, media_type: str = "image/png") -> str:
    return f"data:{media_type};base64,{base64.b64encode(raw).decode('ascii')}"


def pausing_check_clock(stored, *, paused, resume, marks, sequence):
    """Pause the gate's final clock read (under the lock) and mark when it returns."""

    original = stored.registry.auto_reference_now

    def clock():
        frame = inspect.currentframe()
        caller = frame.f_back.f_code.co_name if frame is not None and frame.f_back else ""
        if caller == "_check_release":
            if paused is not None:
                paused.set()
                assert resume.wait(WAIT)
            marks.append(("check", next(sequence)))
        return original()

    stored.registry.auto_reference_now = clock


def issue_while_the_check_is_paused(apply, *, resume):
    """Issue revocations on the calling thread while the gate holds the lock.

    A watchdog resumes the paused check only after the issuer started, so the issuer
    can complete only once the handoff committed: that ordering is the invariant.
    """

    attempting = Event()

    def watchdog():
        attempting.wait(WAIT)
        time.sleep(WATCHDOG_DELAY)
        resume.set()

    thread = threading.Thread(target=watchdog, name="linearization-watchdog")
    thread.start()
    attempting.set()
    try:
        apply()
    finally:
        resume.set()
        thread.join(WAIT)


def identity_kwargs(prepared):
    return {
        "system_text": "system",
        "user_text": "user",
        "images": (prepared.identity_items[0].judged_item().reference,),
        "owner_run_id": "test-linearization",
        "stage": "verify",
        "response_schema": {},
    }


def visual_call(image):
    return VisualVerifierCall(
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


def carries(messages, url):
    return any(block.get("image_url", {}).get("url") == url for block in messages[1]["content"])


# A7-SOL-F1: cancellation and close end admission synchronously, before any drain.


@pytest.mark.parametrize("seam", ["ephemeral", "admitted-thread", "images-async"])
def test_task_cancel_revokes_before_the_owner_resumes(tmp_path, monkeypatch, seam):
    """``Task.cancel()`` revokes inside the call; the worker finishes before the owner resumes.

    On f053381 the token was revoked only in the owner's cancellation handler, so the
    worker released the approved bytes in this schedule.
    """

    stored, _, prepared = prepared_at(tmp_path)
    image = first_image(prepared)
    raw = stored.built.blobs[image.blob.sha256]
    entered, resume, finished = Event(), Event(), Event()
    observed, refused = [], []
    transport = images.FakeTransport()
    # The deadline is not under test; the carrier encoding must never trip it here.
    adapter = images.adapter(transport, settings=images.config(request_timeout_seconds=WAIT))
    original = adapter._prepare_request

    def worker(*args):
        entered.set()
        assert resume.wait(WAIT)
        try:
            observed.append(gate_read(image) == raw)
        except AutoReferenceRevokedError:
            refused.append(True)
        finally:
            finished.set()
        return original(*args) if args else None

    async def consume():
        if seam == "images-async":
            monkeypatch.setattr(adapter, "_prepare_request", worker)
            request = with_reference(images.edit_request(), image)
            instruction = images.route_instruction(request, images.config())
            task = asyncio.create_task(adapter.edit(request, instruction))
        else:

            async def operation():
                if seam == "ephemeral":
                    return await submit_ephemeral_cpu_work(worker)
                return await run_admitted_thread(worker)

            task = asyncio.create_task(operation())
        assert await asyncio.to_thread(entered.wait, WAIT)
        try:
            assert task.cancel()
            resume.set()
            # The owner loop is held here on purpose: the worker runs to its end
            # before the cancelled owner task can resume.
            assert finished.wait(WAIT)
            with pytest.raises(asyncio.CancelledError):
                await task
        finally:
            resume.set()
            await adapter.close()

    prepared.use.dispatch(lambda: asyncio.run(consume()))
    assert observed == [] and refused == [True]
    assert transport.calls == [] and transport.closed == 1
    assert not stored.store._auto_reference_leases


def test_lapsed_wait_revokes_before_the_owner_resumes(tmp_path):
    """F1 sibling: an owner whose bounded wait lapsed has already revoked the work."""

    _stored, _, prepared = prepared_at(tmp_path)
    image = first_image(prepared)
    entered, resume, finished = Event(), Event(), Event()
    outcome = []

    def worker():
        entered.set()
        assert resume.wait(WAIT)
        try:
            outcome.append(gate_read(image) is not None)
        except AutoReferenceRevokedError:
            outcome.append("refused")
        finally:
            finished.set()

    async def consume():
        work = submit_ephemeral_cpu_work(worker)
        assert await asyncio.to_thread(entered.wait, WAIT)
        assert await work.wait(0.01) is False
        assert not work.admission.live()
        resume.set()
        assert await asyncio.to_thread(finished.wait, WAIT)
        assert await work.wait(None) is True and await work is None

    prepared.use.dispatch(lambda: asyncio.run(consume()))
    assert outcome == ["refused"]


@pytest.mark.parametrize("event", ["cancel-before-resume", "close"])
def test_visual_lifetime_end_refuses_the_late_qwen_call(tmp_path, event):
    """The real visual transport plus real sync Qwen client: nothing leaves after the end."""

    stored, _, prepared = prepared_at(tmp_path)
    image = first_image(prepared)
    url = data_url(stored.built.blobs[image.blob.sha256])
    entered, resume, finished = Event(), Event(), Event()
    sent = []

    class Transport(qwen.FakeTransport):
        def create_completion(self, **kwargs):
            sent.append(carries(kwargs["messages"], url))
            return qwen._response("{}")

    def consume():
        with QwenClient(project_root=tmp_path, config=QWEN_CONFIG, transport=Transport()) as client:

            @contextmanager
            def client_context():
                entered.set()
                assert resume.wait(WAIT)
                try:
                    yield client
                finally:
                    finished.set()

            visual = QwenVisualVerifierTransport(
                client_context=client_context, expected_model_id="qwen-local"
            )

            async def run():
                task = asyncio.create_task(visual(visual_call(image)))
                assert await asyncio.to_thread(entered.wait, WAIT)
                try:
                    if event == "cancel-before-resume":
                        assert task.cancel()
                        resume.set()
                        assert finished.wait(WAIT)
                        with pytest.raises(asyncio.CancelledError):
                            await task
                    else:
                        visual.close()
                        assert visual._closed
                        resume.set()
                        with pytest.raises(AutoReferenceRevokedError):
                            await task
                finally:
                    resume.set()
                    visual.close()

            asyncio.run(run())

    prepared.use.dispatch(consume)
    assert sent == [] and finished.is_set()
    assert not stored.store._auto_reference_leases


@pytest.mark.parametrize("phase", ["preflight", "transport"])
def test_images_close_refuses_release_before_any_drain(tmp_path, monkeypatch, phase):
    """``close()`` revokes the whole operation, transport phase included, before draining.

    No cancellation of the edit is needed. In the ``transport`` phase the preflight has
    already read and verified the material; on f053381 the transport phase then ran on
    the dispatch thread without any token and sent it.
    """

    stored, _, prepared = prepared_at(tmp_path)
    image = first_image(prepared)
    entered, resume = Event(), Event()
    transport = images.FakeTransport()
    # The deadline is not under test; the carrier encoding must never trip it here.
    adapter = images.adapter(transport, settings=images.config(request_timeout_seconds=WAIT))
    original = adapter._prepare_request

    def preflight(*args):
        prepared_edit = original(*args) if phase == "transport" else None
        entered.set()
        assert resume.wait(WAIT)
        return prepared_edit if phase == "transport" else original(*args)

    monkeypatch.setattr(adapter, "_prepare_request", preflight)

    async def consume():
        request = with_reference(images.edit_request(), image)
        instruction = images.route_instruction(request, images.config())
        active = asyncio.create_task(adapter.edit(request, instruction))
        assert await asyncio.to_thread(entered.wait, WAIT)
        closing = asyncio.create_task(adapter.close())
        await asyncio.sleep(0)
        assert adapter._closed and not closing.done()
        resume.set()
        try:
            with pytest.raises(AutoReferenceRevokedError):
                await active
        finally:
            await closing
        assert adapter._active_requests == 0

    prepared.use.dispatch(lambda: asyncio.run(consume()))
    assert transport.calls == [] and transport.closed == 1
    assert not stored.store._auto_reference_leases


@pytest.mark.parametrize(
    "consumer", ["images-async", "images-sync", "qwen-sync", "qwen-async", "visual"]
)
def test_every_consumer_close_revokes_its_live_operation(tmp_path, consumer):
    """F1 sibling sweep: each consumer's ``close()`` revokes the in-flight operation token.

    The transport double captures the token after the handoff and, once the consumer's
    ``close()`` has begun, observes that the token is already dead while the call is
    still in flight; the call then completes (declared boundary). On ``f053381`` the
    token stays live until the operation ends, so every consumer fails here.
    """

    stored, _, prepared = prepared_at(tmp_path)
    image = first_image(prepared)
    entered, closed = Event(), Event()
    gate = asyncio.Event()
    captured, live_after_close, results = [], [], []
    # The sync transports return only once the consumer's close() has begun.
    close_began: list = []

    def capture():
        admission = current_admission()
        assert admission is not None and admission.live()
        captured.append(admission)
        entered.set()

    def observe_after_close():
        live_after_close.append(captured[0].live())

    class SyncQwenTransport(qwen.FakeTransport):
        def create_completion(self, **kwargs):
            capture()
            assert wait_until(lambda: self.closed or closed.is_set())
            observe_after_close()
            return qwen._response("{}")

    class AsyncQwenTransport(qwen.AsyncFakeTransport):
        async def create_completion(self, **kwargs):
            capture()
            await gate.wait()
            observe_after_close()
            return qwen._response("{}")

    class SyncImagesTransport(images.FakeSyncTransport):
        def edit_image(self, **kwargs):
            capture()
            assert wait_until(close_began[0])
            observe_after_close()
            return super().edit_image(**kwargs)

    class AsyncImagesTransport(images.FakeTransport):
        async def edit_image(self, **kwargs):
            capture()
            await gate.wait()
            observe_after_close()
            return await super().edit_image(**kwargs)

    def close_from_a_helper_thread(closer):
        def run():
            assert entered.wait(WAIT)
            closer()

        thread = threading.Thread(target=run)
        thread.start()
        return thread

    def consume():
        if consumer == "qwen-sync":
            client = QwenClient(
                project_root=tmp_path, config=QWEN_CONFIG, transport=SyncQwenTransport()
            )
            thread = close_from_a_helper_thread(client.close)
            results.append(client.request_inline_completion(**identity_kwargs(prepared)).content)
            thread.join(WAIT)
        elif consumer == "images-sync":
            config = images.config()
            adapter = OpenAIImagesEditorAdapter(
                config,
                lambda: images.SECRET,
                transport=SyncImagesTransport(),
                prompt_token_counter=images.counter_for(config),
            )
            close_began.append(lambda: adapter._sync_closed)
            request = with_reference(images.edit_request(), image)
            thread = close_from_a_helper_thread(adapter.close)
            results.append(adapter.edit(request, images.route_instruction(request, config)))
            thread.join(WAIT)
            assert adapter._sync_transport_closed
        elif consumer == "visual":
            client = QwenClient(
                project_root=tmp_path, config=QWEN_CONFIG, transport=SyncQwenTransport()
            )
            visual = QwenVisualVerifierTransport(
                client_context=lambda: client, expected_model_id="qwen-local"
            )

            async def run():
                task = asyncio.create_task(visual(visual_call(image)))
                assert await asyncio.to_thread(entered.wait, WAIT)
                visual.close()
                closed.set()
                results.append(await task)

            asyncio.run(run())
            client.close()
        else:

            async def run():
                if consumer == "qwen-async":
                    client = AsyncQwenClient(
                        project_root=tmp_path, config=QWEN_CONFIG, transport=AsyncQwenTransport()
                    )
                    active = asyncio.create_task(
                        client.request_inline_completion(
                            **identity_kwargs(prepared), timeout_seconds=30
                        )
                    )
                    closer = client.close
                else:
                    # The deadline is not under test; the carrier encoding must never
                    # trip it before close() has begun.
                    config = images.config(request_timeout_seconds=WAIT)
                    adapter = images.adapter(AsyncImagesTransport(), settings=config)
                    request = with_reference(images.edit_request(), image)
                    active = asyncio.create_task(
                        adapter.edit(request, images.route_instruction(request, config))
                    )
                    closer = adapter.close
                assert await asyncio.to_thread(entered.wait, WAIT)
                closing = asyncio.create_task(closer())
                await asyncio.sleep(0)
                gate.set()
                results.append(await active)
                await closing

            asyncio.run(run())

    prepared.use.dispatch(consume)
    assert len(captured) == 1 and live_after_close == [False]
    assert len(results) == 1 and not captured[0].live()
    assert not stored.store._auto_reference_leases


def test_operation_group_revokes_children_and_marks_normal_completion_closed():
    group = admitted.OperationGroup()
    with group.operation() as first:
        child = OperationAdmission(parent=_ADMISSION.get())
        assert _ADMISSION.get() is first and child.live()
        group.revoke_all()
        assert not first.live() and not child.live()
    assert _ADMISSION.get() is None and not group._live
    with group.operation() as second:
        assert second.live()
    assert second._state == "closed" and not second.live()
    with pytest.raises(RuntimeError, match="labelled"), group.operation() as third:
        raise RuntimeError("labelled failure")
    assert third._state == "revoked"


# A7-SOL-F2: cancel or purge during the final check is linearized with the handoff.


@pytest.mark.parametrize("consumer", ["images-sync", "qwen-sync"])
@pytest.mark.parametrize("event", ["cancel", "purge"])
def test_revocation_racing_the_final_check_is_linearized(tmp_path, consumer, event):
    """A revocation issued while the final check is paused lands after the handoff.

    The check runs under ``AUTHORITY_LOCK``, so the issuer cannot complete until the
    handoff committed; the single send is the declared boundary. On f053381 the event
    completed during the pause and the transport still sent (check after event).
    """

    stored, _, prepared = prepared_at(tmp_path)
    image = first_image(prepared)
    raw = stored.built.blobs[image.blob.sha256]
    paused, resume, finished = Event(), Event(), Event()
    sequence = itertools.count()
    marks, sent = [], []
    pausing_check_clock(stored, paused=paused, resume=resume, marks=marks, sequence=sequence)

    if consumer == "images-sync":

        class ImagesTransport:
            def edit_image(self, **kwargs):
                sent.append(kwargs["images"][1][1] == raw)
                return images.provider_response()

            def close(self):
                pass

        config = images.config()
        adapter = OpenAIImagesEditorAdapter(
            config,
            lambda: images.SECRET,
            transport=ImagesTransport(),
            prompt_token_counter=images.counter_for(config),
        )
        request = with_reference(images.edit_request(), image)

        def worker():
            try:
                return adapter.edit(request, images.route_instruction(request, config))
            finally:
                adapter.close()
                finished.set()

    else:
        url = data_url(raw)

        class QwenTransport(qwen.FakeTransport):
            def create_completion(self, **kwargs):
                sent.append(carries(kwargs["messages"], url))
                return qwen._response("{}")

        def worker():
            try:
                with QwenClient(
                    project_root=tmp_path, config=QWEN_CONFIG, transport=QwenTransport()
                ) as client:
                    return client.request_inline_completion(**identity_kwargs(prepared))
            finally:
                finished.set()

    def apply():
        if event == "cancel":
            work.cancel()
            assert not work.admission.live()
        else:
            with pytest.raises(AutoReferencePurgeError, match="active"):
                revoke(stored)
            assert stored.store.auto_reference_purge_state("job-1") != "none"
        marks.append(("event", next(sequence)))

    async def consume():
        nonlocal work
        work = submit_ephemeral_cpu_work(worker)
        try:
            assert await asyncio.to_thread(wait_any, paused, finished)
            assert paused.is_set(), "the gate never reached its final check"
            issue_while_the_check_is_paused(apply, resume=resume)
            assert await asyncio.to_thread(finished.wait, WAIT)
            with suppress(asyncio.CancelledError, AutoReferenceRevokedError):
                await work
        finally:
            resume.set()

    work = None
    with suppress(AutoReferenceRevokedError):
        prepared.use.dispatch(lambda: asyncio.run(consume()))
    assert [kind for kind, _ in marks] == ["check", "event"], marks
    assert sent == [True]
    assert not stored.store._auto_reference_leases


# The property: every lifetime event, from the owner side, at every phase of the handoff.

EVENTS = ("cancel", "close", "purge", "parent")
POINTS = ("before", "check", "invoke")
_EXAMPLES = itertools.count()


def run_lifetime_interleaving(root, steps, encoding):
    """Invariant: an event completed before the commit refuses; one after sees one send."""

    stored, _, prepared = prepared_at(root)
    image = first_image(prepared)
    raw = stored.built.blobs[image.blob.sha256]
    expected = encoded(raw, encoding, image.descriptor.media_type.value)
    sequence = itertools.count()
    marks, sent, results = [], [], []
    ready, start, paused, resume, in_invoke, proceed, finished = (Event() for _ in range(7))
    by_point = {point: [event for event, at in steps if at == point] for point in POINTS}
    group = admitted.OperationGroup()
    parent = OperationAdmission()
    pausing_check_clock(
        stored,
        paused=paused if by_point["check"] else None,
        resume=resume,
        marks=marks,
        sequence=sequence,
    )

    def invoke(wire):
        if by_point["invoke"]:
            in_invoke.set()
            assert proceed.wait(WAIT)
        sent.append(wire == expected)
        return "sent"

    def worker():
        try:
            with group.operation():
                ready.set()
                assert start.wait(WAIT)
                with captured_releases() as releases:
                    try:
                        results.append(
                            release_to_transport(ReferenceWireValue(image, encoding), invoke)
                        )
                    except AutoReferenceRevokedError:
                        results.append(None)
                assert_cleared(releases, required=False)
        finally:
            finished.set()

    def apply(event):
        if event == "cancel":
            work.cancel()
        elif event == "close":
            group.revoke_all()
        elif event == "parent":
            parent.revoke()
        else:
            with pytest.raises(AutoReferencePurgeError, match="active"):
                revoke(stored)
        marks.append(("event", next(sequence)))

    async def consume():
        nonlocal work
        token = _ADMISSION.set(parent)
        try:
            work = submit_ephemeral_cpu_work(worker)
            assert await asyncio.to_thread(ready.wait, WAIT)
            for event in by_point["before"]:
                apply(event)
            start.set()
            if by_point["check"]:
                assert await asyncio.to_thread(wait_any, paused, finished)
                if paused.is_set():
                    issue_while_the_check_is_paused(
                        lambda: [apply(event) for event in by_point["check"]], resume=resume
                    )
            if by_point["invoke"]:
                assert await asyncio.to_thread(wait_any, in_invoke, finished)
                if in_invoke.is_set():
                    for event in by_point["invoke"]:
                        apply(event)
                proceed.set()
            assert await asyncio.to_thread(finished.wait, WAIT)
            with suppress(asyncio.CancelledError, AutoReferenceRevokedError):
                await work
        finally:
            start.set()
            resume.set()
            proceed.set()
            _ADMISSION.reset(token)

    work = None
    with suppress(AutoReferenceRevokedError):
        prepared.use.dispatch(lambda: asyncio.run(consume()))
    commit = next((at for kind, at in marks if kind == "check"), None)
    events = [at for kind, at in marks if kind == "event"]
    assert len(events) == len(steps) or commit is None, marks
    if commit is None or any(at < commit for at in events):
        assert sent == [] and results == [None], (marks, sent, results)
    else:
        assert sent == [True] and results == ["sent"], (marks, sent, results)
    assert not stored.store._auto_reference_leases


@settings(
    max_examples=30,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture, HealthCheck.too_slow],
)
@given(
    steps=st.lists(
        st.tuples(st.sampled_from(EVENTS), st.sampled_from(POINTS)),
        min_size=1,
        max_size=2,
        unique=True,
    ),
    encoding=st.sampled_from(["bytes", "base64", "url"]),
)
def test_handoff_linearization_property(tmp_path, steps, encoding):
    run_lifetime_interleaving(tmp_path / f"example-{next(_EXAMPLES)}", steps, encoding)


@pytest.mark.parametrize("point", POINTS)
@pytest.mark.parametrize("event", EVENTS)
def test_every_lifetime_event_at_every_point_is_pinned(tmp_path, event, point):
    """The derandomized sweep behind the property: each single-event interleaving."""

    run_lifetime_interleaving(tmp_path, [(event, point)], "url")


# A7-SOL-F3: no lock is held across network I/O whose SDK timeout is per read.


def test_sync_sdk_receives_span_many_read_timeouts_while_the_lock_stays_free(tmp_path):
    """The real sync Qwen path over the installed SDK and HTTP stack, offline.

    Twelve chunked whitespace reads each stay inside the configured per-read timeout
    while the whole call exceeds it many times over; another thread acquires
    ``AUTHORITY_LOCK`` during the reads because the handoff released it. On f053381
    the scope lock stayed held for the entire call (A7-SOL-F3).
    """

    import httpcore
    import httpx
    import openai
    from httpcore._backends.sync import SyncStream
    from httpcore._sync.http11 import HTTP11Connection

    from image_correction.qwen_client import _OfficialOpenAITransport

    stored, _, prepared = prepared_at(tmp_path)
    configured_timeout = 0.02
    per_receive_delay = 0.01
    payload = json.dumps(qwen._response("{}")).encode()

    def chunk(data: bytes) -> bytes:
        return f"{len(data):x}\r\n".encode() + data + b"\r\n"

    class Socket:
        """A test-owned socket double; no socket or connection is ever opened."""

        def __init__(self):
            head = (
                b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
                b"Transfer-Encoding: chunked\r\n\r\n"
            )
            self.parts = iter(
                [head, *[chunk(b" ") for _ in range(12)], chunk(payload), b"0\r\n\r\n"]
            )
            self.timeouts = []
            self.receive_times = []
            self.lock_observations = []

        def settimeout(self, value):
            self.timeouts.append(value)

        def recv(self, count):
            self.receive_times.append(time.monotonic())
            if not self.lock_observations:

                def observe():
                    acquired = admitted.AUTHORITY_LOCK.acquire(blocking=False)
                    self.lock_observations.append(acquired)
                    if acquired:
                        admitted.AUTHORITY_LOCK.release()

                observer = threading.Thread(target=observe)
                observer.start()
                observer.join(WAIT)
            time.sleep(per_receive_delay)
            return next(self.parts)

        def send(self, data):
            return len(data)

        def close(self):
            pass

    sock = Socket()

    class OfflineTransport(httpx.BaseTransport):
        def handle_request(self, request):
            connection = HTTP11Connection(
                httpcore.Origin(scheme=b"http", host=b"127.0.0.1", port=8080), SyncStream(sock)
            )
            core_request = httpcore.Request(
                method=request.method,
                url=str(request.url),
                headers=request.headers.raw,
                content=request.stream,
                extensions=request.extensions,
            )
            response = connection.handle_request(core_request)

            class Body(httpx.SyncByteStream):
                def __iter__(self):
                    yield from response.iter_stream()

                def close(self):
                    response.close()

            return httpx.Response(response.status, headers=response.headers, stream=Body())

    config = qwen.QwenClientConfig(
        base_url="http://127.0.0.1:8080/v1",
        expected_model="qwen-local",
        timeout_seconds=configured_timeout,
    )
    transport = _OfficialOpenAITransport.__new__(_OfficialOpenAITransport)
    transport._config = config
    transport._client = openai.OpenAI(
        api_key="test-owned-dummy",
        base_url=config.base_url,
        max_retries=0,
        timeout=configured_timeout,
        http_client=httpx.Client(transport=OfflineTransport(), timeout=configured_timeout),
    )

    def consume():
        with QwenClient(project_root=tmp_path, config=config, transport=transport) as client:
            return client.request_inline_completion(**identity_kwargs(prepared)).content

    assert prepared.use.dispatch(consume) == "{}"
    assert configured_timeout in sock.timeouts
    receive_span = sock.receive_times[-1] - sock.receive_times[0]
    assert len(sock.receive_times) >= 14 and receive_span > 4 * configured_timeout
    assert sock.lock_observations == [True]
    assert not stored.store._auto_reference_leases
