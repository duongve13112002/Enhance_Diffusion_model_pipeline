"""A6a fix and A7 regressions: genuine authority, real consumers, CPU transport doubles.

Attempt 7 replaced the materialized-input accessor with one release gate; every read in
this module goes through ``gate_read`` (the gate with a recording invocation) or a real
consumer's transport invocation.
"""

from __future__ import annotations

import asyncio
import base64
import dataclasses
import logging
from contextlib import contextmanager, suppress
from threading import Event
from types import SimpleNamespace

import pytest
from pydantic import TypeAdapter, ValidationError

import image_correction.auto_reference_access as access
import image_correction.gemini_editor as gemini_editor
import image_correction.openai_images_editor as openai_images_editor
from image_correction.admitted_threads import run_admitted_thread, submit_ephemeral_cpu_work
from image_correction.correction_jobs import AutoReferenceRevokedError, CorrectionArtifactKind
from image_correction.gemini_call_ledger import GeminiCallLedger
from image_correction.gemini_editor import _input_blocks
from image_correction.openai_images_editor import OpenAIImagesEditorAdapter
from image_correction.qwen_client import AsyncQwenClient, QwenClient, _build_inline_messages
from image_correction.reference_dispatch import EDIT_REFERENCE_PLAN, PlannedEditReference
from image_correction.reference_prompt_compiler import compile_gemini_instruction
from image_correction.visual_composition import QwenVisualVerifierTransport
from image_correction.visual_verifier import VisualVerifierCall, _attachment
from tests.sqlite_support import TEST_SQLITE_POLICY
from tests.unit import test_auto_reference_reader_inventory as inventory
from tests.unit import test_gemini_editor as gemini
from tests.unit import test_openai_images_editor as images
from tests.unit import test_qwen_client as qwen
from tests.unit.test_auto_reference_authority import prepared_at
from tests.unit.test_auto_reference_one_door import first_image, gate_read
from tests.unit.test_auto_reference_use_guard import check_revoked_attempt

# A hang guard, never the deadline under test.
WAIT = 30


def with_reference(request, image):
    return request.model_copy(
        update={"references": (request.references[0].model_copy(update={"image": image}),)}
    )


def assert_redacted(value, raw, caplog):
    def contains_plain(item):
        if isinstance(item, bytes):
            return item == raw
        if isinstance(item, str):
            return base64.b64encode(raw).decode("ascii") in item
        if dataclasses.is_dataclass(item):
            return any(
                contains_plain(getattr(item, field.name)) for field in dataclasses.fields(item)
            )
        if isinstance(item, dict):
            return any(contains_plain(child) for child in item.values())
        if isinstance(item, (tuple, list)):
            return any(contains_plain(child) for child in item)
        return False

    encoded = base64.b64encode(raw).decode("ascii")
    with caplog.at_level(logging.DEBUG):
        logging.getLogger(__name__).debug("prepared=%r", value)
        with pytest.raises(ValidationError) as error:
            TypeAdapter(int).validate_python(value)
        logging.getLogger(__name__).debug("errors=%r", error.value.errors())
    assert repr(raw) not in repr(value)
    assert repr(raw) not in caplog.text
    assert encoded not in caplog.text
    assert repr(raw) not in repr(error.value.errors())
    assert not contains_plain(error.value.errors()[0]["input"])
    try:
        serialized = error.value.json()
    except ValueError as failure:
        # Explicit source/mask PNG fields can fail UTF-8 JSON serialization.
        assert "invalid utf-8" in str(failure)
    else:
        assert encoded not in serialized
    return error.value.errors()[0]["input"]


@pytest.mark.parametrize("sync", [False, True])
def test_real_images_adapter_transports_automatic_input(tmp_path, sync):
    stored, _, prepared = prepared_at(tmp_path)
    image = first_image(prepared)
    request = with_reference(images.edit_request(), image)
    # Real durable preparation now yields to the transport timer; use the hang guard
    # rather than the transport-double fixture's half-second budget.
    settings = images.config(request_timeout_seconds=WAIT)
    observed = []

    def observe(kwargs):
        observed.append(kwargs["images"][1][1] == stored.built.blobs[image.blob.sha256])

    class AsyncTransport(images.FakeTransport):
        async def edit_image(self, **kwargs):
            observe(kwargs)
            return await super().edit_image(**kwargs)

    class SyncTransport(images.FakeSyncTransport):
        def edit_image(self, **kwargs):
            observe(kwargs)
            return super().edit_image(**kwargs)

    instruction = images.route_instruction(request, settings)
    if sync:
        transport = SyncTransport()
        adapter = OpenAIImagesEditorAdapter(
            settings,
            lambda: images.SECRET,
            transport=transport,
            prompt_token_counter=images.counter_for(settings),
        )
        try:
            result = prepared.use.dispatch(lambda: adapter.edit(request, instruction))
        finally:
            adapter.close()
    else:
        transport = AsyncTransport()
        adapter = images.adapter(transport, settings=settings)

        async def consume():
            try:
                return await adapter.edit(request, instruction)
            finally:
                await adapter.close()

        result = prepared.use.dispatch(lambda: asyncio.run(consume()))
    assert result.status is images.EditorResultStatus.COMPLETED, result.reason_codes
    assert observed == [True]
    assert transport.calls[0]["images"] == []


@pytest.mark.parametrize("seam", ["ephemeral", "admitted", "unowned"])
@pytest.mark.parametrize("cancel", [False, True])
def test_worker_context_and_late_read_refusal(tmp_path, seam, cancel):
    """Owned seams read while admitted; an unowned ``to_thread`` never reads at all."""

    stored, _, prepared = prepared_at(tmp_path)
    image = first_image(prepared)
    raw = stored.built.blobs[image.blob.sha256]
    entered, release, finished = Event(), Event(), Event()
    first, verified, late, errors = [], [], [], []
    loop = asyncio.new_event_loop()

    def worker():
        try:
            with suppress(AutoReferenceRevokedError):
                first.append(gate_read(image) == raw)
            with suppress(AutoReferenceRevokedError):
                # The private reader itself is admission-gated, not only the release.
                access.verify_material(image)
                verified.append(True)
            entered.set()
            assert release.wait(WAIT)
            with suppress(AutoReferenceRevokedError):
                late.append(gate_read(image))
        except BaseException as error:
            errors.append(error)
            entered.set()
        finally:
            finished.set()

    async def consume():
        if seam == "ephemeral":
            future = submit_ephemeral_cpu_work(worker)
        elif seam == "admitted":
            future = asyncio.create_task(run_admitted_thread(worker))
        else:
            future = asyncio.create_task(asyncio.to_thread(worker))
        assert await asyncio.to_thread(entered.wait, WAIT)
        if cancel:
            future.cancel()
            with pytest.raises(asyncio.CancelledError):
                await future
        # Let the thread finish only after the admitting dispatch has exited.

    try:
        prepared.use.dispatch(lambda: loop.run_until_complete(consume()))
    finally:
        release.set()
        assert finished.wait(WAIT)
        loop.run_until_complete(loop.shutdown_default_executor())
        loop.run_until_complete(asyncio.sleep(0))
        loop.close()
    assert not errors, errors
    assert first == ([] if seam == "unowned" else [True])
    assert verified == ([] if seam == "unowned" else [True])
    assert late == []


@pytest.mark.parametrize("consumer", ["images", "visual", "identity", "gemini", "qwen"])
def test_preparation_and_validation_inputs_do_not_retain_plain_bytes(tmp_path, caplog, consumer):
    stored, _, prepared = prepared_at(tmp_path)
    image = first_image(prepared)
    raw = stored.built.blobs[image.blob.sha256]
    retained = []

    def consume():
        if consumer == "images":
            request = with_reference(images.edit_request(), image)
            adapter = images.adapter(images.FakeTransport())
            value = adapter._prepare_request(request, images.route_instruction(request))
            assert not isinstance(value, str)
        elif consumer == "visual":
            value = _attachment(2, "REFERENCE:test", image)
        elif consumer == "identity":
            value = prepared.identity_items[0].judged_item()
        elif consumer == "gemini":
            request = with_reference(gemini.edit_request(), image)
            value = _input_blocks(request, compile_gemini_instruction(request))
        else:
            attachment = prepared.identity_items[0].judged_item().reference
            value = _build_inline_messages(
                qwen.QwenClientConfig(
                    base_url="http://127.0.0.1:8080/v1", expected_model="qwen-local"
                ),
                "system",
                "user",
                (attachment,),
                [],
            )

        def read():
            if consumer == "images":
                return gate_read(value.images[1][1].image)
            if consumer == "visual":
                return value.data
            if consumer == "identity":
                return value.reference.data
            if consumer == "gemini":
                block = next(
                    block
                    for block in value
                    if block.get("mime_type") == "image/png"
                    and not isinstance(block.get("data"), str)
                )
                return gate_read(block["data"].image)
            return gate_read(value[1]["content"][1]["image_url"]["url"].image)

        assert assert_redacted(value, raw, caplog) is value
        retained.append((value, read))

    prepared.use.dispatch(consume)
    assert not stored.store._auto_reference_leases
    for value, read in retained:
        assert_redacted(value, raw, caplog)
        with pytest.raises(AutoReferenceRevokedError):
            read()


@pytest.mark.parametrize("first", [False, True])
@pytest.mark.parametrize("change", ["deadline", "scope", "lease"])
def test_fresh_resolution_cannot_return_bytes_after_admission_ends(
    tmp_path, monkeypatch, first, change
):
    """A change landing inside the gate's own read is seen by its critical section."""

    stored, _, prepared = prepared_at(tmp_path)
    image = first_image(prepared)
    clock = [stored.registry.auto_reference_now()]
    stored.registry._now = lambda: clock[0]
    observed = []

    def consume():
        scope = access._SCOPE.get()
        resolve = stored.registry.resolve

        def delayed(*args, **kwargs):
            result = resolve(*args, **kwargs)
            if change == "deadline":
                clock[0] = scope.lease.deadline
            elif change == "scope":
                scope.active = False
            else:
                stored.store._auto_reference_leases.discard(scope.lease)
            return result

        if first:
            assert gate_read(image) == stored.built.blobs[image.blob.sha256]
        monkeypatch.setattr(stored.registry, "resolve", delayed)
        with suppress(AutoReferenceRevokedError):
            access.release_to_transport(
                access.ReferenceWireValue(image, "bytes"), lambda value: observed.append(value)
            )

    with suppress(AutoReferenceRevokedError):
        prepared.use.dispatch(consume)
    assert observed == []


def test_maintenance_reads_are_classified_and_export_metadata_only(tmp_path):
    expected = {
        ("correction_jobs.py", "_stage_artifact", "_read_stable_artifact"): 1,
        ("correction_jobs.py", "_drain_auto_reference_images", "_read_stable_artifact"): 1,
    }
    for site, count in expected.items():
        assert inventory.EXPECTED[site] == count
    stored, _, prepared = prepared_at(tmp_path)
    image = first_image(prepared)
    raw = stored.built.blobs[image.blob.sha256]
    duplicate = stored.store.add_artifact(
        "job-1", CorrectionArtifactKind.AUTO_REFERENCE_IMAGE, "image/png", raw
    )
    published = stored.store.add_artifact(
        "job-1", CorrectionArtifactKind.AUTO_REFERENCE_IMAGE, "image/png", raw + b"new"
    )
    purged = stored.store.purge_auto_reference_images("job-1", reason="rights_revoked")
    for result in (duplicate, published, purged):
        fields = (
            repr(dataclasses.asdict(result)) if dataclasses.is_dataclass(result) else repr(result)
        )
        assert repr(raw) not in fields
    assert duplicate[1] is False and published[1] is True
    assert purged.removed >= 2


def test_interleaving_diagnostic_names_early_result():
    result = SimpleNamespace(
        status=SimpleNamespace(value="failed"),
        terminal_stage=SimpleNamespace(value="preflight"),
        reason_codes=("early-test-stop",),
    )
    recorder = SimpleNamespace(
        revoked=False, entered=["preflight", "plan"], during=None, after="technical"
    )
    with pytest.raises(AssertionError) as error:
        check_revoked_attempt(None, recorder, result, result)
    message = str(error.value)
    assert "early-test-stop" in message
    assert "preflight" in message and "technical" in message and "plan" in message


@pytest.mark.parametrize("mode", ["identity-sync", "identity-async", "visual"])
@pytest.mark.parametrize("outcome", ["success", "error", "cancel"])
def test_qwen_transport_is_the_only_plain_encoding_lifetime(tmp_path, caplog, mode, outcome):
    stored, _, prepared = prepared_at(tmp_path)
    image = first_image(prepared)
    raw = stored.built.blobs[image.blob.sha256]
    retained, sent = [], []
    config = qwen.QwenClientConfig(base_url="http://127.0.0.1:8080/v1", expected_model="qwen-local")

    def respond(kwargs):
        messages = kwargs["messages"]
        retained.append(messages)
        url = messages[1]["content"][1]["image_url"]["url"]
        sent.append(base64.b64decode(url.split(",")[1]) == raw)
        if outcome == "error":
            raise RuntimeError("labelled transport failure")
        if outcome == "cancel":
            raise asyncio.CancelledError()
        return qwen._response('{"ok":true}', model="qwen-local")

    class SyncTransport(qwen.FakeTransport):
        def create_completion(self, **kwargs):
            return respond(kwargs)

    class AsyncTransport(qwen.AsyncFakeTransport):
        async def create_completion(self, **kwargs):
            return respond(kwargs)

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
        if mode == "identity-async":

            async def invoke():
                async with AsyncQwenClient(
                    project_root=tmp_path, config=config, transport=AsyncTransport()
                ) as client:
                    return await client.request_inline_completion(**kwargs, timeout_seconds=30)

            return asyncio.run(invoke())
        with QwenClient(project_root=tmp_path, config=config, transport=SyncTransport()) as client:
            if mode == "identity-sync":
                return client.request_inline_completion(**kwargs)

            @contextmanager
            def client_context():
                yield client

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
            assert_redacted(call, raw, caplog)
            try:
                return asyncio.run(transport(call))
            finally:
                transport.close()

    if outcome == "success":
        prepared.use.dispatch(consume)
    else:
        with pytest.raises((RuntimeError, asyncio.CancelledError, TimeoutError)):
            prepared.use.dispatch(consume)
    assert sent == [True]
    assert retained == [[]]


def hosted_images_reference_plan(request, image):
    descriptor = image.descriptor
    return (
        PlannedEditReference(
            reference_id=request.references[0].reference_id,
            automatic=True,
            original_sha256=image.blob.sha256,
            requirement_ids=(),
            sent_sha256=descriptor.sha256,
            sent_width=descriptor.size.width,
            sent_height=descriptor.size.height,
            sent_byte_count=descriptor.byte_count,
        ),
    )


@pytest.mark.parametrize("sync", [False, True])
@pytest.mark.parametrize("fails", [False, True])
def test_hosted_images_adapter_clears_the_fitted_automatic_roster(tmp_path, sync, fails):
    """An automatic reference fitted for transport must not outlive the invocation."""
    stored, _, prepared = prepared_at(tmp_path)
    image = first_image(prepared)
    request = with_reference(images.edit_request(), image)
    settings = images.config(
        capability_evidence=images.evidence(data_boundary="third_party"),
        request_timeout_seconds=WAIT,
    )
    assert settings.reference_transfer is not None
    observed = []

    def observe(kwargs):
        observed.append(kwargs["images"][1][1] == stored.built.blobs[image.blob.sha256])

    class AsyncTransport(images.FakeTransport):
        async def edit_image(self, **kwargs):
            observe(kwargs)
            return await super().edit_image(**kwargs)

    class SyncTransport(images.FakeSyncTransport):
        def edit_image(self, **kwargs):
            observe(kwargs)
            return super().edit_image(**kwargs)

    failure = RuntimeError("labelled transport failure") if fails else None
    instruction = images.route_instruction(request, settings)
    token = EDIT_REFERENCE_PLAN.set(hosted_images_reference_plan(request, image))
    try:
        if sync:
            transport = SyncTransport(failure=failure)
            adapter = OpenAIImagesEditorAdapter(
                settings,
                lambda: images.SECRET,
                transport=transport,
                prompt_token_counter=images.counter_for(settings),
            )
            try:
                result = prepared.use.dispatch(lambda: adapter.edit(request, instruction))
            finally:
                adapter.close()
        else:
            transport = AsyncTransport(failure=failure)
            adapter = images.adapter(transport, settings=settings)

            async def consume():
                try:
                    return await adapter.edit(request, instruction)
                finally:
                    await adapter.close()

            result = prepared.use.dispatch(lambda: asyncio.run(consume()))
    finally:
        EDIT_REFERENCE_PLAN.reset(token)
    assert observed == [True], result.reason_codes
    assert result.status is (
        images.EditorResultStatus.FAILED if fails else images.EditorResultStatus.COMPLETED
    ), result.reason_codes
    assert transport.calls[0]["images"] == []


@pytest.mark.parametrize("sync", [False, True], ids=["async-final-gate", "sync-material-recheck"])
def test_hosted_images_clears_fitted_media_when_postfit_authority_is_refused(
    tmp_path, monkeypatch, sync
):
    stored, _, prepared = prepared_at(tmp_path)
    image = first_image(prepared)
    raw = stored.built.blobs[image.blob.sha256]
    request = with_reference(images.edit_request(), image)
    settings = images.config(
        capability_evidence=images.evidence(data_boundary="third_party"),
        request_timeout_seconds=WAIT,
    )
    instruction = images.route_instruction(request, settings)
    retained, observations = [], []
    fit = openai_images_editor._fit_multipart_references
    verify = openai_images_editor.verify_material

    def record_fit(*args):
        wire, transfers = fit(*args)
        assert wire["images"][1][1] == raw
        retained.append(wire["images"])
        return wire, transfers

    def refuse():
        assert len(retained) == 1 and retained[0]
        raise AutoReferenceRevokedError("test post-fit refusal")

    def recheck(carrier):
        if retained:
            refuse()
        verify(carrier)

    monkeypatch.setattr(openai_images_editor, "_fit_multipart_references", record_fit)
    monkeypatch.setattr(
        openai_images_editor,
        "observe_edit_dispatch",
        lambda *args, **kwargs: observations.append(1),
    )
    token = EDIT_REFERENCE_PLAN.set(hosted_images_reference_plan(request, image))
    try:
        if sync:
            monkeypatch.setattr(openai_images_editor, "verify_material", recheck)
            transport = images.FakeSyncTransport()
            adapter = OpenAIImagesEditorAdapter(
                settings,
                lambda: images.SECRET,
                transport=transport,
                prompt_token_counter=images.counter_for(settings),
            )
            try:
                with pytest.raises(AutoReferenceRevokedError, match="test post-fit refusal"):
                    prepared.use.dispatch(adapter.edit, request, instruction)
            finally:
                adapter.close()
        else:
            monkeypatch.setattr(
                openai_images_editor, "validate_transport_release", lambda _validator: refuse()
            )
            transport = images.FakeTransport()
            adapter = images.adapter(transport, settings=settings)

            async def consume():
                try:
                    with pytest.raises(AutoReferenceRevokedError, match="test post-fit refusal"):
                        await adapter.edit(request, instruction)
                finally:
                    await adapter.close()

            prepared.use.dispatch(lambda: asyncio.run(consume()))
    finally:
        EDIT_REFERENCE_PLAN.reset(token)
    assert transport.calls == observations == []
    assert retained == [[]]


@pytest.mark.parametrize("exit_path", ["destination-refusal", "worker-cancellation"])
def test_gemini_clears_fitted_media_when_transport_does_not_start(tmp_path, monkeypatch, exit_path):
    stored, _, prepared = prepared_at(tmp_path)
    image = first_image(prepared)
    encoded = base64.b64encode(stored.built.blobs[image.blob.sha256]).decode("ascii")
    request = with_reference(gemini.edit_request(), image)
    instruction = compile_gemini_instruction(request)
    retained, media_blocks, observations = [], [], []
    fitted, finish_worker = Event(), Event()
    fit = gemini_editor._fit_reference_blocks

    def record_fit(*args):
        roster, transfers = fit(*args)
        retained.append(roster)
        media_blocks.extend(block for block in roster if block["type"] == "image")
        assert any(block["data"] == encoded for block in media_blocks)
        fitted.set()
        if exit_path == "worker-cancellation":
            assert finish_worker.wait(WAIT)
        return roster, transfers

    def refuse_destination():
        assert fitted.is_set()
        raise ValueError("test destination refusal")

    monkeypatch.setattr(gemini_editor, "_fit_reference_blocks", record_fit)
    monkeypatch.setattr(
        gemini_editor, "observe_edit_dispatch", lambda *args, **kwargs: observations.append(1)
    )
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

    async def consume():
        if exit_path == "destination-refusal":
            result = await adapter.edit(
                request, instruction, pre_dispatch_validate=refuse_destination
            )
            assert result.reason_codes == ("gemini_destination_revalidation_failed",)
            return

        active = asyncio.create_task(adapter.edit(request, instruction))
        try:
            assert await asyncio.to_thread(fitted.wait, WAIT)
            assert active.cancel()
            await asyncio.sleep(0)
            assert not active.done()
            assert any(block.get("data") == encoded for block in media_blocks)
        finally:
            finish_worker.set()
        with pytest.raises(asyncio.CancelledError):
            await active

    prepared.use.dispatch(lambda: asyncio.run(consume()))
    assert transport.calls == observations == []
    assert retained == [[]]
    assert media_blocks and all(block == {} for block in media_blocks)
    assert all(client.closed and client.aio.closed for client in factory.clients)


@pytest.mark.parametrize("outcome", ["success", "error", "cancel"])
def test_gemini_encoding_exists_only_during_real_invocation(tmp_path, outcome):
    stored, _, prepared = prepared_at(tmp_path)
    image = first_image(prepared)
    raw = stored.built.blobs[image.blob.sha256]
    retained, sent = [], []

    class Transport(gemini.FakeInteractions):
        async def create(self, **kwargs):
            blocks = kwargs["input"]
            retained.append(blocks)
            sent.append(
                any(block.get("data") == base64.b64encode(raw).decode("ascii") for block in blocks)
            )
            if outcome == "error":
                raise RuntimeError("labelled transport failure")
            if outcome == "cancel":
                raise asyncio.CancelledError()
            return await super().create(**kwargs)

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

    if outcome == "cancel":
        with pytest.raises(asyncio.CancelledError):
            prepared.use.dispatch(invoke)
    else:
        result = prepared.use.dispatch(invoke)
        assert result.status is (
            images.EditorResultStatus.COMPLETED
            if outcome == "success"
            else images.EditorResultStatus.FAILED
        ), result.reason_codes
    assert sent == [True]
    assert retained == [[]]
    assert all(client.closed and client.aio.closed for client in factory.clients)


def test_scope_exit_clears_owned_release_containers(tmp_path):
    stored, _, prepared = prepared_at(tmp_path)
    image = first_image(prepared)
    raw = stored.built.blobs[image.blob.sha256]
    retained = []

    def consume():
        # White-box: a release left open by a consumer is cleared when its scope ends.
        release = access._Release({"image": access.ReferenceWireValue(image, "bytes")})
        assert release._resolved["image"] == raw
        retained.append(release)

    prepared.use.dispatch(consume)
    assert retained[0]._resolved is None and retained[0]._owned == []
    with pytest.raises(AutoReferenceRevokedError):
        retained[0].hand_off()


@pytest.mark.parametrize("phase", ["admission", "claim", "dispatch"])
def test_gemini_sdk_body_debug_refuses_automatic_references(tmp_path, monkeypatch, phase):
    _stored, _, prepared = prepared_at(tmp_path)
    request = with_reference(gemini.edit_request(), first_image(prepared))
    monkeypatch.delenv("GOOGLE_GENAI_DEBUG", raising=False)

    class Ledger(GeminiCallLedger):
        async def claim_transport_attempt(self, reservation, *, max_attempts=1):
            result = await super().claim_transport_attempt(reservation, max_attempts=max_attempts)
            if phase == "claim":
                monkeypatch.setenv("GOOGLE_GENAI_DEBUG", "1")
            return result

    transport = gemini.FakeInteractions(gemini.interaction())
    adapter, factory, loader, _ = gemini.adapter(
        transport,
        ledger=Ledger(
            tmp_path,
            tmp_path / ".tmp/debug-ledger.sqlite3",
            busy_timeout_ms=5000,
            sqlite_policy=TEST_SQLITE_POLICY,
            image_edit_limit=5,
            planner_limit=6,
        ),
    )
    if phase == "admission":
        monkeypatch.setenv("GOOGLE_GENAI_DEBUG", "1")

    def revalidate():
        if phase == "dispatch":
            monkeypatch.setenv("GOOGLE_GENAI_DEBUG", "1")

    result = prepared.use.dispatch(
        lambda: asyncio.run(
            adapter.edit(
                request,
                compile_gemini_instruction(request),
                pre_dispatch_validate=revalidate,
            )
        )
    )
    assert result.reason_codes == ("gemini_reference_logging_unsafe",)
    assert not transport.calls
    assert bool(factory.clients) == (phase == "dispatch")
    assert loader.calls == (phase != "admission")
    assert all(client.closed and client.aio.closed for client in factory.clients)
