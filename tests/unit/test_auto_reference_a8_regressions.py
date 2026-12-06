"""Tracked FIX-F1/F3 reproductions from the Sol A7-fix review; CPU doubles."""

import asyncio
import threading
from contextlib import contextmanager
from types import SimpleNamespace
from typing import Any

import pytest

from image_correction import admitted_threads as admitted
from image_correction.correction_jobs import AutoReferenceRevokedError
from image_correction.openai_images_editor import OpenAIImagesEditorAdapter
from image_correction.visual_composition import QwenVisualVerifierTransport
from tests.unit import test_openai_images_editor as images
from tests.unit import test_qwen_client as qwen
from tests.unit.test_auto_reference_authority import prepared_at
from tests.unit.test_auto_reference_consumer_lifetime import with_reference
from tests.unit.test_auto_reference_linearization import (
    carries,
    data_url,
    identity_kwargs,
    visual_call,
)
from tests.unit.test_auto_reference_one_door import first_image

WAIT = 30


def dispatch_or_refusal(use, consumer):
    try:
        return use.dispatch(consumer)
    except AutoReferenceRevokedError:
        return SimpleNamespace(content=None, status="refused")


@pytest.mark.parametrize("entry", ["visual-call", "visual-inline"])
def test_visual_close_between_check_and_registration(tmp_path, monkeypatch, entry):
    stored, _, prepared = prepared_at(tmp_path)
    image = first_image(prepared)
    sent = []

    class Transport(qwen.FakeTransport):
        def create_completion(self, **kwargs):
            sent.append(
                carries(
                    kwargs["messages"],
                    data_url(stored.built.blobs[first_image(prepared).blob.sha256]),
                )
            )
            return qwen._response("{}")

    with qwen.QwenClient(
        project_root=tmp_path,
        config=qwen.QwenClientConfig(
            base_url="http://127.0.0.1:8080/v1", expected_model="qwen-local"
        ),
        transport=Transport(),
    ) as client:
        visual = QwenVisualVerifierTransport(
            client_context=lambda: client, expected_model_id="qwen-local"
        )
        original = admitted.OperationGroup.operation

        @contextmanager
        def interleave(group):
            if group is visual._operations:
                closer = threading.Thread(target=visual.close)
                closer.start()
                closer.join(WAIT)
                assert not closer.is_alive() and visual._closed
            with original(group) as admission:
                yield admission

        monkeypatch.setattr(admitted.OperationGroup, "operation", interleave)

        def consume():
            if entry == "visual-call":
                return asyncio.run(visual(visual_call(image)))
            kwargs = identity_kwargs(prepared)
            kwargs.pop("stage")
            return visual.complete_inline(**kwargs)

        result = dispatch_or_refusal(prepared.use, consume)
    print("VISUAL_REGISTER_AFTER_CLOSE", entry, "sent", sent, "result", result)
    assert sent == [], (
        "automatic transport invoked after close returned before admission registered"
    )


def test_sync_images_close_between_revocation_and_closed_flag(tmp_path, monkeypatch):
    stored, _, prepared = prepared_at(tmp_path)
    image = first_image(prepared)
    revoked, finish_close, preflight, resume = (threading.Event() for _ in range(4))
    sent = []

    class Transport(images.FakeSyncTransport):
        def edit_image(self, **kwargs):
            sent.append(kwargs["images"][1][1] == stored.built.blobs[image.blob.sha256])
            return super().edit_image(**kwargs)

    transport = Transport()
    config = images.config()
    adapter = OpenAIImagesEditorAdapter(
        config,
        lambda: "dummy",
        transport=transport,
        prompt_token_counter=images.counter_for(config),
    )
    close_method = (
        "begin_close" if hasattr(admitted.OperationGroup, "begin_close") else "revoke_all"
    )
    original_revoke = getattr(admitted.OperationGroup, close_method)

    def pause_revoke(group):
        original_revoke(group)
        if group is adapter._sync_operations:
            revoked.set()
            assert finish_close.wait(WAIT)

    monkeypatch.setattr(admitted.OperationGroup, close_method, pause_revoke)
    original_prepare = adapter._prepare_request

    def pause_prepare(*args):
        preflight.set()
        assert resume.wait(WAIT)
        return original_prepare(*args)

    monkeypatch.setattr(adapter, "_prepare_request", pause_prepare)
    closer = threading.Thread(target=adapter.close)
    closer.start()
    assert revoked.wait(WAIT)

    def coordinate():
        assert preflight.wait(WAIT)
        finish_close.set()
        with adapter._sync_condition:
            adapter._sync_condition.wait_for(lambda: adapter._sync_closed, timeout=WAIT)
        assert adapter._sync_closed
        resume.set()

    coordinator = threading.Thread(target=coordinate)
    coordinator.start()
    request = with_reference(images.edit_request(), image)
    try:
        result = dispatch_or_refusal(
            prepared.use, lambda: adapter.edit(request, images.route_instruction(request, config))
        )
    finally:
        finish_close.set()
        resume.set()
        coordinator.join(WAIT)
        closer.join(WAIT)
    print(
        "IMAGES_ADMITTED_AFTER_CLOSE_REVOKE",
        len(transport.calls),
        result.status,
        "exact_bytes",
        sent,
    )
    assert not coordinator.is_alive() and not closer.is_alive()
    assert transport.calls == [], "late admitted automatic operation escaped the close revocation"


@pytest.mark.parametrize("timeout", [0, 1e-9])
@pytest.mark.asyncio
async def test_admitted_task_settled_before_due_timer(timeout):
    async def instant():
        return "finished"

    work = admitted.admit_task(instant())
    done = await work.wait(timeout)
    assert done, "completed task reported timed out because wrapper copy callback was still queued"
    assert work.result() == "finished"


@pytest.mark.asyncio
async def test_explicit_images_completed_task_matches_asyncio_wait_base():
    class ImmediateCpuTransport(images.FakeTransport):
        async def edit_image(self, **kwargs):
            self.calls.append(kwargs)
            return images.provider_response()

    # Base uses asyncio.wait on the transport task; pin that result with identical work.
    async def same_completion():
        return "finished"

    task = asyncio.create_task(same_completion())
    base_done, _ = await asyncio.wait((task,), timeout=0)
    assert task in base_done
    transport = ImmediateCpuTransport()
    config = images.config(request_timeout_seconds=1e-9)
    adapter = images.adapter(transport, settings=config)
    request = images.edit_request()
    try:
        result = await adapter.edit(request, images.route_instruction(request, config))
    finally:
        await adapter.close()
    print(
        "EXPLICIT_IMAGES_TIMER",
        result.status,
        result.reason_codes,
        "calls",
        len(transport.calls),
        "base_done",
        task in base_done,
    )
    assert result.status.value == "completed", (
        "explicit completed response regressed from asyncio.wait semantics"
    )


@pytest.mark.asyncio
async def test_explicit_images_same_tick_completion_at_ordinary_deadline(monkeypatch):
    loop = asyncio.get_running_loop()
    now = loop.time()
    timeout = 0.02
    monkeypatch.setattr(loop, "time", lambda: now)

    async def response_at_deadline():
        response = loop.create_future()

        def make_ready_and_advance_clock():
            nonlocal now
            # Queue the transport resume before the due timer joins the ready queue.
            response.set_result(images.provider_response())
            now += 2 * timeout

        loop.call_soon(make_ready_and_advance_clock)
        return await response

    class Transport(images.FakeTransport):
        async def edit_image(self, **kwargs):
            self.calls.append(kwargs)
            self.admission = admitted.current_admission()
            return await response_at_deadline()

    task = asyncio.create_task(response_at_deadline())
    base_done, _ = await asyncio.wait((task,), timeout=timeout)
    assert task in base_done
    transport = Transport()
    config = images.config(request_timeout_seconds=timeout)
    adapter = images.adapter(transport, settings=config)
    request = images.edit_request()
    try:
        result = await adapter.edit(request, images.route_instruction(request, config))
    finally:
        await adapter.close()
    print(
        "ORDINARY_DEADLINE_COMPLETION",
        result.status,
        result.reason_codes,
        "calls",
        len(transport.calls),
        "base_done",
        task in base_done,
    )
    assert result.status.value == "completed", (
        "completed transport task lost to its pending wrapper callback"
    )
    assert transport.admission is not None and transport.admission._state == "closed"


@pytest.mark.parametrize("consumer", ["qwen-sync", "qwen-async"])
def test_qwen_close_before_new_operation_registration(tmp_path, monkeypatch, consumer):
    stored, _, prepared = prepared_at(tmp_path)
    sent = []

    class SyncTransport(qwen.FakeTransport):
        def create_completion(self, **kwargs):
            sent.append(
                carries(
                    kwargs["messages"],
                    data_url(stored.built.blobs[first_image(prepared).blob.sha256]),
                )
            )
            return qwen._response("{}")

    class AsyncTransport(qwen.AsyncFakeTransport):
        async def create_completion(self, **kwargs):
            sent.append(
                carries(
                    kwargs["messages"],
                    data_url(stored.built.blobs[first_image(prepared).blob.sha256]),
                )
            )
            return qwen._response("{}")

    config = qwen.QwenClientConfig(base_url="http://127.0.0.1:8080/v1", expected_model="qwen-local")
    client: Any = (
        qwen.QwenClient(project_root=tmp_path, config=config, transport=SyncTransport())
        if consumer == "qwen-sync"
        else qwen.AsyncQwenClient(project_root=tmp_path, config=config, transport=AsyncTransport())
    )
    original = admitted.OperationGroup.operation

    @contextmanager
    def interleave(group):
        if group is client._operations:
            closer = threading.Thread(
                target=client.close
                if consumer == "qwen-sync"
                else lambda: asyncio.run(client.close())
            )
            closer.start()
            closer.join(WAIT)
            assert not closer.is_alive()
        with original(group) as admission:
            yield admission

    monkeypatch.setattr(admitted.OperationGroup, "operation", interleave)

    def consume():
        if consumer == "qwen-sync":
            return client.request_inline_completion(**identity_kwargs(prepared))
        return asyncio.run(
            client.request_inline_completion(**identity_kwargs(prepared), timeout_seconds=30)
        )

    result = dispatch_or_refusal(prepared.use, consume)
    print("QWEN_REGISTER_AFTER_CLOSE", consumer, "sent", sent, result.content)
    assert sent == [], "automatic transport invoked after close returned before registration"
