"""Strict no-network tests for the Gemini Flash Lite editor adapter."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import inspect
import io
import json
import random
from contextvars import ContextVar
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx
import pytest
from google import genai
from google.genai import errors as genai_errors
from google.genai import interactions, types
from google.genai._gaos.google_genai import (
    AsyncGeminiNextGenInteractions,
    _translate_retry_config,
)
from google.genai._gaos.lib import compat_errors as nextgen_errors
from PIL import Image
from pydantic import ValidationError

from image_correction import gemini_editor as gemini_editor_module
from image_correction.contracts import CloudLogicalCallCapabilityError, ImageSize
from image_correction.edit_compiler import compile_edit_instruction
from image_correction.editor_contracts import (
    CancellationSupport,
    CanvasMode,
    CanvasRequest,
    CapabilityEvidenceBinding,
    ConcurrencyEvidence,
    ConcurrencyMode,
    EditBinding,
    EditorCapabilities,
    EditorReferenceBinding,
    EditorRequest,
    EditorResultStatus,
    IdempotencySupport,
    ImageDescriptor,
    ImageMediaType,
    ImagePayload,
    ImageRole,
    MaskTransport,
    PreservationBinding,
    PreservationMode,
    ReferenceSupport,
    RegionBinding,
    RegionGuideBinding,
    RegionSupportKind,
    RequirementBinding,
    RequirementDisposition,
)
from image_correction.gemini_call_ledger import (
    GEMINI_CALL_LIMIT_STORAGE_BOUND,
    GeminiCallLedger,
    GeminiCallReservation,
    GeminiCallRole,
)
from image_correction.gemini_editor import (
    GeminiEditorAdapter,
    GeminiEditorSettings,
    gemini_adapter_settings_from_runtime,
    gemini_editor_capabilities_from_settings,
)
from image_correction.reference_dispatch import EDIT_REFERENCE_PLAN, PlannedEditReference
from image_correction.reference_prompt_compiler import compile_gemini_instruction
from image_correction.references import ReferenceRole
from image_correction.secrets import LoadedSecret
from tests.config_factories import GEMINI_FLASH_LITE_IMAGE_MODEL, make_gemini_editor_settings
from tests.sqlite_support import TEST_SQLITE_POLICY

DUMMY_KEY = "unit-test-key-never-sent"
_LEDGER_PATH: ContextVar[Path] = ContextVar("gemini_test_ledger_path")
_LEDGER_ROOT: ContextVar[Path] = ContextVar("gemini_test_ledger_root")


@pytest.fixture(autouse=True)
def _project_local_ledger_path(project_root: Path, project_tmp: Path) -> Any:
    path_token = _LEDGER_PATH.set(project_tmp / "gemini-call-ledger.sqlite3")
    root_token = _LEDGER_ROOT.set(project_root)
    try:
        yield
    finally:
        _LEDGER_ROOT.reset(root_token)
        _LEDGER_PATH.reset(path_token)


def encoded_image(image_format: str = "PNG", *, color: str = "black") -> bytes:
    image = Image.new("RGB", (4, 3), color)
    with io.BytesIO() as output:
        image.save(output, format=image_format)
        return output.getvalue()


def image_payload(image_id: str, role: ImageRole, *, color: str) -> ImagePayload:
    data = encoded_image(color=color)
    return ImagePayload(
        descriptor=ImageDescriptor(
            image_id=image_id,
            role=role,
            sha256=hashlib.sha256(data).hexdigest(),
            media_type=ImageMediaType.PNG,
            size=ImageSize(width=4, height=3),
            byte_count=len(data),
        ),
        data=data,
    )


def capabilities() -> EditorCapabilities:
    evidence = CapabilityEvidenceBinding(
        evidence_id="gemini-evidence",
        report_sha256="e" * 64,
        backend_id="gemini-interactions",
        model_revision="flash-lite-current",
        runtime_revision="google-genai-2.23.0",
    )
    return EditorCapabilities(
        reference_manifest_required=False,
        capability_id="gemini-capability",
        backend_id="gemini-interactions",
        provider_id="gemini",
        model_id=GEMINI_FLASH_LITE_IMAGE_MODEL,
        model_revision="flash-lite-current",
        runtime_revision="google-genai-2.23.0",
        mask_transport=MaskTransport.VISUAL_HINT,
        reference_support=ReferenceSupport.MULTIPLE,
        max_reference_images=4,
        canvas_modes=frozenset({CanvasMode.FIXED_SIZE}),
        cancellation=CancellationSupport.NONE,
        idempotency=IdempotencySupport.NONE,
        concurrency_mode=ConcurrencyMode.REQUEST_OVERLAP,
        max_concurrent_requests=2,
        raw_candidate_output=True,
        concurrency_evidence=ConcurrencyEvidence(
            binding=evidence,
            mode=ConcurrencyMode.REQUEST_OVERLAP,
            observed_concurrent_requests=2,
        ),
    )


def edit_request() -> EditorRequest:
    source = image_payload("source-image", ImageRole.SOURCE, color="black")
    reference = EditorReferenceBinding(
        reference_id="reference-1",
        image=image_payload("reference-image", ImageRole.REFERENCE, color="blue"),
        role=ReferenceRole.COMPONENT_EVIDENCE,
        role_description="Use only the approved emblem geometry.",
        requirement_ids=("requirement-1",),
        edit_ids=("edit-1",),
        region_ids=("region-1",),
        allowed_transfers=("emblem geometry",),
        do_not_transfer=("face", "background", "camera angle"),
        subject="approved emblem",
    )
    guide = RegionGuideBinding(
        image=image_payload("guide-image", ImageRole.REGION_GUIDE, color="white"),
        region_ids=("region-1",),
        edit_ids=("edit-1",),
    )
    return EditorRequest(
        request_id="request-1",
        plan_id="plan-1",
        plan_sha256="a" * 64,
        source=source,
        requirements=(
            RequirementBinding(
                requirement_id="requirement-1",
                text="The cap has the approved emblem.",
                disposition=RequirementDisposition.REPAIR,
                mandatory=True,
            ),
            RequirementBinding(
                requirement_id="requirement-2",
                text="Identity remains recognizable.",
                disposition=RequirementDisposition.PROTECT,
                mandatory=True,
            ),
        ),
        preservation=(
            PreservationBinding(
                preservation_id="preserve-1",
                text="Preserve the face and background.",
                mandatory=True,
            ),
        ),
        regions=(
            RegionBinding(
                region_id="region-1",
                support_kind=RegionSupportKind.VISIBLE,
                requirement_ids=("requirement-1",),
                edit_ids=("edit-1",),
                source_sha256=source.descriptor.sha256,
                description="Only the visible cap emblem area.",
            ),
        ),
        edits=(
            EditBinding(
                edit_id="edit-1",
                requirement_ids=("requirement-1",),
                region_ids=("region-1",),
                reference_ids=("reference-1",),
                preservation_ids=("preserve-1",),
                change_instruction="Regenerate only the emblem.",
            ),
        ),
        references=(reference,),
        selected_mask_transport=MaskTransport.VISUAL_HINT,
        region_guide=guide,
        preservation_mode=PreservationMode.SEMANTIC,
        canvas=CanvasRequest(mode=CanvasMode.FIXED_SIZE),
        capabilities=capabilities(),
    )


def instruction_only_request(active_capabilities: EditorCapabilities) -> EditorRequest:
    payload = edit_request().model_dump(mode="python")
    payload["request_id"] = "instruction-only-request"
    payload["selected_mask_transport"] = MaskTransport.NONE
    payload["region_guide"] = None
    payload["capabilities"] = active_capabilities
    if active_capabilities.max_reference_images == 0:
        payload["references"] = ()
        payload["edits"][0]["reference_ids"] = ()
    return EditorRequest.model_validate(payload)


def interaction(
    images: tuple[tuple[bytes, str], ...] = ((encoded_image("JPEG", color="red"), "image/jpeg"),),
    *,
    status: str = "completed",
    text_only: bool = False,
    with_error: bool = False,
) -> interactions.Interaction:
    content: list[dict[str, Any]] = []
    if text_only:
        content.append({"type": "text", "text": "No image returned."})
    for data, mime_type in images:
        content.append(
            {
                "type": "image",
                "data": base64.b64encode(data).decode("ascii"),
                "mime_type": mime_type,
            }
        )
    step: dict[str, Any] = {"type": "model_output", "content": content}
    if with_error:
        step["error"] = {"code": 7, "message": "blocked"}
    return interactions.Interaction.model_validate(
        {
            "id": "provider/response/1",
            "status": status,
            "steps": [step],
        }
    )


class FakeSecretLoader:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.calls = 0

    def load(self, path: str) -> LoadedSecret:
        self.calls += 1
        assert path == ".secrets/gemini.api-key"
        if self.fail:
            raise RuntimeError(f"secret failure {DUMMY_KEY}")
        return LoadedSecret(DUMMY_KEY)


class FakeInteractions:
    def __init__(
        self,
        response: object,
        *,
        failure: BaseException | None = None,
        delay: float = 0.0,
        overlap_barrier_size: int = 0,
    ) -> None:
        self.response = response
        self.failure = failure
        self.delay = delay
        self.overlap_barrier_size = overlap_barrier_size
        self.overlap_barrier = asyncio.Event()
        self.calls: list[dict[str, Any]] = []
        self.active = 0
        self.peak_active = 0

    async def create(self, **kwargs: Any) -> object:
        self.calls.append(kwargs)
        self.active += 1
        self.peak_active = max(self.peak_active, self.active)
        try:
            if self.overlap_barrier_size:
                if self.active >= self.overlap_barrier_size:
                    self.overlap_barrier.set()
                await asyncio.wait_for(self.overlap_barrier.wait(), timeout=1.0)
            if self.delay:
                await asyncio.sleep(self.delay)
            if self.failure is not None:
                raise self.failure
            return self.response
        finally:
            self.active -= 1


class ScriptedInteractions(FakeInteractions):
    def __init__(self, script: list[object]) -> None:
        super().__init__(interaction())
        self.script = script

    async def create(self, **kwargs: Any) -> object:
        self.calls.append(kwargs)
        step = self.script.pop(0)
        if isinstance(step, BaseException):
            raise step
        return step


class FakeAsyncClient:
    def __init__(self, interactions_client: FakeInteractions) -> None:
        self.interactions = interactions_client
        self.closed = False

    async def aclose(self) -> None:
        self.closed = True


class FakeClient:
    def __init__(self, interactions_client: FakeInteractions) -> None:
        self.aio = FakeAsyncClient(interactions_client)
        self.closed = False

    def close(self) -> None:
        self.closed = True


class FakeClientFactory:
    def __init__(self, interactions_client: FakeInteractions) -> None:
        self.interactions = interactions_client
        self.keys: list[str] = []
        self.http_options: list[types.HttpOptions] = []
        self.clients: list[FakeClient] = []

    def __call__(self, *, api_key: str, http_options: types.HttpOptions) -> FakeClient:
        self.keys.append(api_key)
        self.http_options.append(http_options)
        client = FakeClient(self.interactions)
        self.clients.append(client)
        return client


def adapter(
    interactions_client: FakeInteractions,
    *,
    ledger: GeminiCallLedger | None = None,
    loader: FakeSecretLoader | None = None,
    settings: GeminiEditorSettings | None = None,
) -> tuple[GeminiEditorAdapter, FakeClientFactory, FakeSecretLoader, GeminiCallLedger]:
    actual_loader = loader or FakeSecretLoader()
    actual_ledger = ledger or GeminiCallLedger(
        _LEDGER_ROOT.get(),
        _LEDGER_PATH.get(),
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )
    factory = FakeClientFactory(interactions_client)
    instance = GeminiEditorAdapter(
        settings or make_gemini_editor_settings(),
        actual_loader,  # type: ignore[arg-type]
        actual_ledger,
        client_factory=factory,
    )
    return instance, factory, actual_loader, actual_ledger


@pytest.mark.asyncio
async def test_settlement_failure_cannot_return_a_successful_candidate_or_retry() -> None:
    class FailingSettlementLedger(GeminiCallLedger):
        async def settle(self, reservation, outcome: str) -> None:  # type: ignore[no-untyped-def]
            raise RuntimeError("test-owned settlement failure")

    request = edit_request()
    transport = FakeInteractions(interaction())
    ledger = FailingSettlementLedger(
        _LEDGER_ROOT.get(),
        _LEDGER_PATH.get(),
        busy_timeout_ms=5000,
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
    )
    instance, _, _, _ = adapter(transport, ledger=ledger)

    with pytest.raises(RuntimeError, match="settlement failure"):
        await instance.edit(request, compile_gemini_instruction(request))
    second = await instance.edit(request, compile_gemini_instruction(request))

    assert second.status is EditorResultStatus.FAILED
    assert second.reason_codes == ("gemini_call_already_attempted",)
    assert len(transport.calls) == 1
    assert await ledger.used(GeminiCallRole.IMAGE_EDIT) == 1


@pytest.mark.asyncio
async def test_pre_dispatch_rights_expiry_after_claim_charges_without_provider_send() -> None:
    class ExpiringLedger(GeminiCallLedger):
        rights_valid = True

        async def claim_transport_attempt(self, reservation: Any, *, max_attempts: int = 1) -> Any:
            claimed = await super().claim_transport_attempt(reservation, max_attempts=max_attempts)
            self.rights_valid = False
            return claimed

    request = edit_request()
    transport = FakeInteractions(interaction())
    ledger = ExpiringLedger(
        _LEDGER_ROOT.get(),
        _LEDGER_PATH.get(),
        busy_timeout_ms=5000,
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
    )
    instance, factory, _, _ = adapter(transport, ledger=ledger)

    def validate_rights() -> None:
        if not ledger.rights_valid:
            raise ValueError("test-owned rights expired")

    result = await instance.edit(
        request,
        compile_gemini_instruction(request),
        pre_dispatch_validate=validate_rights,
    )
    replay = await instance.edit(
        request,
        compile_gemini_instruction(request),
        pre_dispatch_validate=validate_rights,
    )

    assert result.status is EditorResultStatus.FAILED
    assert result.reason_codes == ("gemini_destination_revalidation_failed",)
    assert replay.reason_codes == ("gemini_call_already_attempted",)
    assert len(transport.calls) == 0
    assert len(factory.clients) == 1
    assert factory.clients[0].closed and factory.clients[0].aio.closed
    assert await ledger.used(GeminiCallRole.IMAGE_EDIT) == 1
    reservation = await ledger.reserve(GeminiCallRole.IMAGE_EDIT, request.request_id)
    assert await ledger.attempts_used(reservation) == 1


@pytest.mark.asyncio
async def test_preflight_reports_local_refusals_without_key_ledger_or_dispatch() -> None:
    request = edit_request()
    instruction = compile_gemini_instruction(request)
    transport = FakeInteractions(interaction())
    valid, _, valid_loader, valid_ledger = adapter(transport)
    assert valid.preflight(request, instruction) is None
    # A non-default byte ceiling is refused with the same reason that `edit` reports.
    tiny, _, tiny_loader, tiny_ledger = adapter(
        transport,
        ledger=GeminiCallLedger(
            _LEDGER_ROOT.get(),
            _LEDGER_PATH.get().with_name("tiny.sqlite3"),
            sqlite_policy=TEST_SQLITE_POLICY,
            image_edit_limit=5,
            planner_limit=6,
            busy_timeout_ms=5_000,
        ),
        settings=make_gemini_editor_settings(max_input_image_bytes=1),
    )
    assert tiny.preflight(request, instruction) == "gemini_input_image_too_large"
    refused = await tiny.edit(request, instruction)
    assert refused.reason_codes == ("gemini_input_image_too_large",)
    invalid = tiny.preflight(request, object())  # type: ignore[arg-type]
    assert invalid == "gemini_instruction_invalid"
    with pytest.raises(TypeError):
        tiny.preflight(object(), instruction)  # type: ignore[arg-type]
    assert valid_loader.calls == tiny_loader.calls == 0 and not transport.calls
    assert await valid_ledger.used(GeminiCallRole.IMAGE_EDIT) == 0
    assert await tiny_ledger.used(GeminiCallRole.IMAGE_EDIT) == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("sync_close_fails", [False, True])
async def test_any_unverified_sdk_transport_close_retains_raw_but_fails_candidate(
    sync_close_fails: bool,
) -> None:
    request = edit_request()
    transport = FakeInteractions(interaction())
    close_calls: list[str] = []

    class AsyncClient:
        interactions = transport

        async def aclose(self) -> None:
            close_calls.append("async")
            raise RuntimeError("test-owned async close failure")

    class Client:
        aio = AsyncClient()

        def close(self) -> None:
            close_calls.append("sync")
            if sync_close_fails:
                raise RuntimeError("test-owned sync close failure")

    ledger = GeminiCallLedger(
        _LEDGER_ROOT.get(),
        _LEDGER_PATH.get(),
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )
    instance = GeminiEditorAdapter(
        make_gemini_editor_settings(),
        FakeSecretLoader(),  # type: ignore[arg-type]
        ledger,
        client_factory=lambda **_kwargs: Client(),  # type: ignore[arg-type]
    )

    result = await instance.edit(request, compile_gemini_instruction(request))
    replay = await instance.edit(request, compile_gemini_instruction(request))

    assert result.status is EditorResultStatus.FAILED
    assert result.reason_codes == ("gemini_client_cleanup_unverified",)
    assert result.candidate is not None and result.provenance is not None
    assert result.provenance.raw_candidate_sha256 == result.candidate.descriptor.sha256
    assert close_calls == ["async", "sync"]
    assert replay.reason_codes == ("gemini_call_already_attempted",)
    assert len(transport.calls) == 1
    assert await ledger.used(GeminiCallRole.IMAGE_EDIT) == 1


@pytest.mark.asyncio
async def test_cancellation_during_sdk_close_attempts_both_and_keeps_charge() -> None:
    request = edit_request()
    transport = FakeInteractions(interaction())
    close_started = asyncio.Event()
    sync_closed: list[bool] = []

    class AsyncClient:
        interactions = transport

        async def aclose(self) -> None:
            close_started.set()
            await asyncio.Event().wait()

    class Client:
        aio = AsyncClient()

        def close(self) -> None:
            sync_closed.append(True)

    ledger = GeminiCallLedger(
        _LEDGER_ROOT.get(),
        _LEDGER_PATH.get(),
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )
    instance = GeminiEditorAdapter(
        make_gemini_editor_settings(),
        FakeSecretLoader(),  # type: ignore[arg-type]
        ledger,
        client_factory=lambda **_kwargs: Client(),  # type: ignore[arg-type]
    )
    task = asyncio.create_task(instance.edit(request, compile_gemini_instruction(request)))
    await asyncio.wait_for(close_started.wait(), timeout=1)
    task.cancel()
    result = await asyncio.wait_for(task, timeout=2)

    assert result.status is EditorResultStatus.FAILED
    assert result.reason_codes == ("gemini_client_cleanup_unverified",)
    assert result.candidate is not None and result.provenance is not None
    assert sync_closed == [True]
    assert len(transport.calls) == 1
    assert await ledger.used(GeminiCallRole.IMAGE_EDIT) == 1


@pytest.mark.asyncio
async def test_cancellation_waits_for_ledger_settlement_without_second_send() -> None:
    class SlowSettlementLedger(GeminiCallLedger):
        def __init__(self, *args, **kwargs):  # type: ignore[no-untyped-def]
            super().__init__(*args, **kwargs)
            self.started = asyncio.Event()
            self.release = asyncio.Event()

        async def settle(self, reservation, outcome: str) -> None:  # type: ignore[no-untyped-def]
            self.started.set()
            await self.release.wait()
            await super().settle(reservation, outcome)

    request = edit_request()
    transport = FakeInteractions(interaction())
    ledger = SlowSettlementLedger(
        _LEDGER_ROOT.get(),
        _LEDGER_PATH.get(),
        busy_timeout_ms=5000,
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
    )
    instance, _, _, _ = adapter(transport, ledger=ledger)
    task = asyncio.create_task(instance.edit(request, compile_gemini_instruction(request)))
    await asyncio.wait_for(ledger.started.wait(), timeout=1)
    task.cancel()
    assert not task.done()
    ledger.release.set()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, timeout=2)
    replay = await instance.edit(request, compile_gemini_instruction(request))

    assert replay.reason_codes == ("gemini_call_already_attempted",)
    assert len(transport.calls) == 1
    assert await ledger.used(GeminiCallRole.IMAGE_EDIT) == 1


def test_installed_interactions_api_and_retry_controls_match_adapter_contract() -> None:
    assert genai.__version__ == "2.23.0"
    assert "api_key" in inspect.signature(genai.Client).parameters
    assert "http_options" in inspect.signature(genai.Client).parameters
    create_parameters = inspect.signature(AsyncGeminiNextGenInteractions.create).parameters
    assert "timeout" in create_parameters and "body" in create_parameters
    retry = types.HttpOptions(retry_options=types.HttpRetryOptions(attempts=-1))
    assert retry.retry_options is not None and retry.retry_options.attempts == -1
    assert _translate_retry_config(retry).max_retries == -1
    response_format = interactions.ImageResponseFormat(
        image_size="1K",
        mime_type="image/jpeg",
    )
    assert response_format.type == "image" and response_format.delivery is None
    create_record = interactions.CreateModelInteraction.model_validate(
        {
            "model": GEMINI_FLASH_LITE_IMAGE_MODEL,
            "input": [{"type": "text", "text": "edit"}],
            "response_format": {"type": "image", "image_size": "1K"},
        }
    )
    assert create_record.model == GEMINI_FLASH_LITE_IMAGE_MODEL
    assert not issubclass(nextgen_errors.APIError, genai_errors.APIError)
    with pytest.raises(ValueError, match=f"one and {GEMINI_CALL_LIMIT_STORAGE_BOUND}"):
        GeminiCallLedger(
            _LEDGER_ROOT.get(),
            _LEDGER_PATH.get(),
            image_edit_limit=GEMINI_CALL_LIMIT_STORAGE_BOUND + 1,
            sqlite_policy=TEST_SQLITE_POLICY,
            planner_limit=6,
            busy_timeout_ms=5_000,
        )


@pytest.mark.asyncio
async def test_nextgen_bridge_observes_exactly_one_transport_attempt() -> None:
    attempts: list[httpx.Request] = []

    async def failing_transport(request: httpx.Request) -> httpx.Response:
        attempts.append(request)
        return httpx.Response(500, json={"error": {"message": DUMMY_KEY}}, request=request)

    client = genai.Client(
        api_key=DUMMY_KEY,
        http_options=types.HttpOptions(
            retry_options=types.HttpRetryOptions(attempts=-1),
            async_client_args={"transport": httpx.MockTransport(failing_transport)},
        ),
    )
    try:
        with pytest.raises(nextgen_errors.APIError):
            await client.aio.interactions.create(
                model=GEMINI_FLASH_LITE_IMAGE_MODEL,
                input=[{"type": "text", "text": "unit-test"}],
                response_format={"type": "image", "image_size": "1K"},
                background=False,
                store=False,
                stream=False,
                timeout=1.0,
            )
    finally:
        await client.aio.aclose()
        client.close()
    assert len(attempts) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("manifest_required", [False, True])
async def test_request_order_config_raw_output_and_client_cleanup(manifest_required) -> None:
    from image_correction.editor_contracts import reference_input_manifest

    request = edit_request()
    request = request.model_copy(
        update={
            "capabilities": request.capabilities.model_copy(
                update={"reference_manifest_required": manifest_required}
            )
        }
    )
    compiled = compile_gemini_instruction(request)
    interactions_client = FakeInteractions(interaction())
    instance, factory, loader, ledger = adapter(
        interactions_client,
        settings=make_gemini_editor_settings(reference_manifest_required=manifest_required),
    )

    result = await instance.edit(request, compiled)

    assert result.status is EditorResultStatus.COMPLETED
    assert result.candidate is not None
    assert result.candidate.data == encoded_image("JPEG", color="red")
    assert result.candidate.descriptor.media_type is ImageMediaType.JPEG
    assert result.provenance is not None
    assert result.provenance.client_postprocessing == "none"
    assert result.provenance.reference_inputs == (
        reference_input_manifest(request) if manifest_required else ()
    )
    assert loader.calls == 1 and await ledger.used(GeminiCallRole.IMAGE_EDIT) == 1
    assert factory.keys == [DUMMY_KEY]
    assert all(client.closed and client.aio.closed for client in factory.clients)

    call = interactions_client.calls[0]
    assert call["model"] == GEMINI_FLASH_LITE_IMAGE_MODEL
    assert call["store"] is False and call["stream"] is False
    assert "previous_interaction_id" not in call
    assert call["response_format"] == {
        "type": "image",
        "image_size": "1K",
        "mime_type": "image/jpeg",
    }
    assert call["generation_config"] == {"thinking_level": "minimal"}
    blocks = call["input"]
    assert [block["type"] for block in blocks] == [
        "text",
        "image",
        "text",
        "image",
        "text",
        "image",
        "text",
    ]
    # R3-A1: each image follows its compiled caption and the final text is the exact
    # compiled instruction; no plan, request or asset identifier is sent.
    assert blocks[0]["text"] == "IMAGE 1 OF 3: the image to edit."
    assert blocks[2]["text"] == "IMAGE 2 OF 3: reference for the approved emblem."
    assert blocks[4]["text"] == "IMAGE 3 OF 3: spatial guide for the areas to change."
    assert blocks[6]["text"] == compiled.text
    assert "Image 2 shows the approved emblem." in compiled.text
    assert "Image 3 is a spatial guide in image 1's coordinates" in compiled.text
    sent_text = "\n".join(block["text"] for block in blocks if block["type"] == "text")
    for identifier in ("reference-1", "request-1", "plan-1", "region-1", "edit-1"):
        assert identifier not in sent_text
    assert base64.b64decode(blocks[1]["data"]) == request.source.data
    assert base64.b64decode(blocks[3]["data"]) == request.references[0].image.data
    expected_guide = request.region_guide.image.data  # type: ignore[union-attr]
    assert base64.b64decode(blocks[5]["data"]) == expected_guide
    options = factory.http_options[0]
    assert options.retry_options is not None and options.retry_options.attempts == -1
    assert options.client_args == {"follow_redirects": False, "trust_env": False}
    assert options.async_client_args == {"follow_redirects": False, "trust_env": False}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("fit", "policy"), [(True, "upright"), (False, "upright"), (True, "preserve_bytes")]
)
async def test_hosted_editor_fits_only_after_original_reference_binding(
    fit: bool, policy: str
) -> None:
    request = edit_request()
    exif = Image.Exif()
    exif[274] = 6
    with io.BytesIO() as target:
        Image.new("RGB", (3, 4), "purple").save(target, format="PNG", exif=exif)
        rotated = target.getvalue()
    source = ImagePayload(
        data=rotated,
        descriptor=request.source.descriptor.model_copy(
            update={"sha256": hashlib.sha256(rotated).hexdigest(), "byte_count": len(rotated)}
        ),
    )
    request = request.model_copy(update={"source": source})
    settings = make_gemini_editor_settings(edit_source_orientation=policy)
    transfer = settings.reference_transfer.model_copy(
        update={
            "max_edge_px": 3,
            "max_aspect_error": 0.15,
            **({} if fit else {"max_transfer_bytes": 1}),
        }
    )
    settings = settings.model_copy(update={"reference_transfer": transfer})
    fake = FakeInteractions(interaction())
    instance, _, _, ledger = adapter(fake, settings=settings)

    result = await instance.edit(request, compile_gemini_instruction(request))
    if policy == "preserve_bytes":
        assert result.reason_codes == ("gemini_input_image_invalid",)
        assert not fake.calls
        assert await ledger.used(GeminiCallRole.IMAGE_EDIT) == 0
        return
    if not fit:
        assert result.reason_codes == ("gemini_reference_transfer_invalid",)
        assert not fake.calls
        assert await ledger.used(GeminiCallRole.IMAGE_EDIT) == 0
        return

    assert result.provenance is not None
    assert result.provenance.source_orientation is not None
    assert result.provenance.source_orientation.original_size == (3, 4)
    assert result.provenance.source_orientation.sent_size == (4, 3)
    (reference,) = result.provenance.reference_transfers
    sent = base64.b64decode(fake.calls[0]["input"][3]["data"])
    assert reference.original_sha256 == request.references[0].image.descriptor.sha256
    assert reference.transfer_sha256 == hashlib.sha256(sent).hexdigest()
    assert (reference.transfer_width, reference.transfer_height) == (3, 2)


@pytest.mark.asyncio
@pytest.mark.parametrize("inline_room", [12_000, 128])
async def test_inline_budget_includes_prompt_source_guide_and_base64(
    monkeypatch: pytest.MonkeyPatch, inline_room: int
) -> None:
    settings = make_gemini_editor_settings()
    monkeypatch.setattr(gemini_editor_module, "GEMINI_INLINE_REQUEST_BYTE_LIMIT", inline_room)
    request = edit_request()
    binding = request.references[0]
    with (
        Image.frombytes("RGB", (192, 192), random.Random(42).randbytes(192 * 192 * 3)) as image,
        io.BytesIO() as target,
    ):
        image.save(target, "PNG")
        data = target.getvalue()
    reference = binding.image.model_copy(
        update={
            "data": data,
            "descriptor": binding.image.descriptor.model_copy(
                update={
                    "size": ImageSize(width=192, height=192),
                    "sha256": hashlib.sha256(data).hexdigest(),
                    "byte_count": len(data),
                }
            ),
        }
    )
    request = request.model_copy(
        update={"references": (binding.model_copy(update={"image": reference}),)}
    )
    transport = FakeInteractions(interaction())
    instance, _, _, ledger = adapter(transport, settings=settings)
    result = await instance.edit(request, compile_gemini_instruction(request))
    if inline_room == 128:
        assert result.reason_codes == ("gemini_reference_transfer_invalid",)
        assert not transport.calls and await ledger.used(GeminiCallRole.IMAGE_EDIT) == 0
        return
    (call,) = transport.calls
    body = {key: value for key, value in call.items() if key != "timeout"}
    body["input"] = [{"type": "user_input", "content": body["input"]}]
    wire_bytes = len(json.dumps(body, separators=(",", ":")).encode())
    assert wire_bytes == gemini_editor_module._inline_request_size(settings, call["input"])
    assert wire_bytes <= inline_room
    assert result.provenance is not None
    (record,) = result.provenance.reference_transfers
    assert record.original_sha256 == reference.descriptor.sha256
    assert record.transfer_sha256 != record.original_sha256
    assert await ledger.used(GeminiCallRole.IMAGE_EDIT) == 1


@pytest.mark.asyncio
async def test_gemini_input_pixel_limit_refuses_before_the_call() -> None:
    request = edit_request()
    settings = make_gemini_editor_settings(max_input_pixels=11)
    transport = FakeInteractions(interaction())
    instance, _, loader, ledger = adapter(transport, settings=settings)

    result = await instance.edit(request, compile_gemini_instruction(request))

    assert result.reason_codes == ("gemini_input_image_invalid",)
    assert not transport.calls and loader.calls == 0
    assert await ledger.used(GeminiCallRole.IMAGE_EDIT) == 0


@pytest.mark.asyncio
async def test_preflight_client_builds_the_edit_client_and_closes_it_without_spending() -> None:
    interactions_client = FakeInteractions(interaction())
    instance, factory, loader, ledger = adapter(interactions_client)
    await instance.preflight_client()
    assert loader.calls == 1 and factory.keys == [DUMMY_KEY]
    assert len(factory.clients) == 1
    assert factory.clients[0].closed and factory.clients[0].aio.closed
    assert not interactions_client.calls
    assert await ledger.used(GeminiCallRole.IMAGE_EDIT) == 0
    options = factory.http_options[0]
    assert options.retry_options is not None and options.retry_options.attempts == -1
    assert options.client_args == {"follow_redirects": False, "trust_env": False}
    assert options.async_client_args == {"follow_redirects": False, "trust_env": False}


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["secret", "construction", "cleanup"])
async def test_preflight_client_failures_are_raised_without_a_reservation(failure: str) -> None:
    interactions_client = FakeInteractions(interaction())
    loader = FakeSecretLoader(fail=failure == "secret")
    instance, factory, _, ledger = adapter(interactions_client, loader=loader)
    if failure == "construction":

        def broken(**kwargs: object) -> object:
            raise RuntimeError("test-only construction failure")

        instance._client_factory = broken  # type: ignore[assignment]
    elif failure == "cleanup":
        real = factory.__call__

        def unclosable(**kwargs: Any) -> FakeClient:
            client = real(**kwargs)

            def fail_close() -> None:
                raise RuntimeError("test-only cleanup failure")

            client.close = fail_close  # type: ignore[method-assign]
            return client

        instance._client_factory = unclosable  # type: ignore[assignment]
    with pytest.raises(RuntimeError):
        await instance.preflight_client()
    assert not interactions_client.calls
    assert await ledger.used(GeminiCallRole.IMAGE_EDIT) == 0


@pytest.mark.asyncio
async def test_non_default_image_limits_reach_adapter_and_fail_before_provider(
    project_root: Path,
) -> None:
    from image_correction.config import (
        RuntimeSettings,
        load_runtime_settings,
        resolve_runtime_settings,
    )

    payload = load_runtime_settings("configs/dev.yaml", project_root).settings.model_dump(
        mode="python"
    )
    gemini = payload["editor"]["gemini"]
    assert isinstance(gemini, dict)
    request = edit_request()
    gemini.update(
        max_reference_images=0,
        max_image_bytes=len(request.source.data) - 1,
        max_output_pixels=12,
    )
    gemini["reference_transfer"]["max_transfer_bytes"] = gemini["max_image_bytes"]
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(payload), project_root)
    mapped = gemini_adapter_settings_from_runtime(resolved)
    instance, _, loader, ledger = adapter(
        FakeInteractions(interaction()),
        settings=mapped,
    )

    assert mapped.max_reference_images == 0
    assert mapped.max_input_image_bytes == len(request.source.data) - 1
    assert mapped.max_output_pixels == 12
    capabilities_without_references = gemini_editor_capabilities_from_settings(
        resolved,
        mask_transport=MaskTransport.VISUAL_HINT,
    )
    assert capabilities_without_references.reference_support is ReferenceSupport.NONE
    rejected = await instance.edit(request, compile_gemini_instruction(request))
    assert rejected.reason_codes == ("gemini_reference_limit_exceeded",)
    assert loader.calls == 0
    assert await ledger.used(GeminiCallRole.IMAGE_EDIT) == 0

    # The copy also drops the edit's reference binding: the compiler refuses an edit
    # that names a reference the request does not send.
    no_reference_edits = tuple(
        edit.model_copy(update={"reference_ids": ()}) for edit in request.edits
    )
    no_reference = request.model_copy(update={"references": (), "edits": no_reference_edits})
    rejected = await instance.edit(no_reference, compile_gemini_instruction(no_reference))
    assert rejected.reason_codes == ("gemini_input_image_too_large",)
    assert loader.calls == 0
    assert await ledger.used(GeminiCallRole.IMAGE_EDIT) == 0


_REFERENCE_COLORS = (
    "blue", "red", "green", "yellow", "purple", "orange", "pink",
    "cyan", "magenta", "brown", "gray", "navy", "olive",
)  # fmt: skip


def _request_with_references(count: int) -> EditorRequest:
    """A soft-guide request carrying ``count`` distinct ordered references."""

    payload = edit_request().model_dump(mode="python")
    template = payload["references"][0]
    references = []
    for index in range(count):
        reference = dict(template)
        reference["reference_id"] = f"reference-{index + 1}"
        reference["image"] = image_payload(
            f"reference-image-{index + 1}",
            ImageRole.REFERENCE,
            color=_REFERENCE_COLORS[index],
        ).model_dump(mode="python")
        references.append(reference)
    payload["references"] = references
    payload["edits"][0]["reference_ids"] = tuple(item["reference_id"] for item in references)
    payload["capabilities"] = capabilities().model_copy(update={"max_reference_images": count})
    return EditorRequest.model_validate(payload)


@pytest.mark.asyncio
async def test_reference_plan_mismatch_precedes_reservation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = FakeInteractions(interaction())
    instance, factory, _, ledger = adapter(fake)
    request = edit_request()
    ref = request.references[0]
    descriptor = ref.image.descriptor
    other = image_payload("other", ImageRole.REFERENCE, color="white").descriptor
    assert other.sha256 != descriptor.sha256
    row = PlannedEditReference(
        reference_id=ref.reference_id,
        automatic=False,
        requirement_ids=ref.requirement_ids,
        original_sha256=descriptor.sha256,
        sent_sha256=other.sha256,
        sent_width=descriptor.size.width,
        sent_height=descriptor.size.height,
        sent_byte_count=descriptor.byte_count,
    )
    reserve_calls: list[tuple[GeminiCallRole, str]] = []
    reserve = ledger.reserve

    async def record_reservation(
        role: GeminiCallRole, logical_call_id: str, *, expected_sequence: int | None = None
    ) -> GeminiCallReservation:
        reserve_calls.append((role, logical_call_id))
        return await reserve(role, logical_call_id, expected_sequence=expected_sequence)

    monkeypatch.setattr(ledger, "reserve", record_reservation)
    token = EDIT_REFERENCE_PLAN.set((row,))
    try:
        result = await instance.edit(request, compile_gemini_instruction(request))
    finally:
        EDIT_REFERENCE_PLAN.reset(token)

    assert await ledger.used(GeminiCallRole.IMAGE_EDIT) == 0, (
        "mismatched plan charged a transport attempt"
    )
    assert not reserve_calls, "mismatched plan reserved an attempt"
    assert result.status is EditorResultStatus.FAILED
    assert result.reason_codes == ("edit_reference_plan_mismatch",)
    assert not factory.clients
    assert not fake.calls


def test_reference_ceiling_follows_the_documented_input_image_limit(project_root: Path) -> None:
    from image_correction.config import (
        RuntimeSettings,
        load_runtime_settings,
        resolve_runtime_settings,
    )
    from image_correction.generation_registry import (
        GEMINI_FLASH_LITE_MAX_EXTRA_REFERENCES,
        GEMINI_FLASH_LITE_MAX_INPUT_IMAGES,
    )

    assert GEMINI_FLASH_LITE_MAX_INPUT_IMAGES == 14
    assert GEMINI_FLASH_LITE_MAX_EXTRA_REFERENCES == 13
    assert make_gemini_editor_settings(max_reference_images=13).max_reference_images == 13
    with pytest.raises(ValidationError):
        make_gemini_editor_settings(max_reference_images=14)

    payload = load_runtime_settings("configs/dev.yaml", project_root).settings.model_dump(
        mode="python"
    )
    gemini = payload["editor"]["gemini"]
    gemini["max_reference_images"] = 9
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(payload), project_root)
    assert gemini_adapter_settings_from_runtime(resolved).max_reference_images == 9
    assert (
        gemini_editor_capabilities_from_settings(
            resolved, mask_transport=MaskTransport.VISUAL_HINT
        ).max_reference_images
        == 0  # D2: configuration alone is not reference-influence evidence.
    )
    gemini["max_reference_images"] = 14
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(payload)


@pytest.mark.asyncio
async def test_source_guide_and_references_share_the_input_image_limit() -> None:
    instance, _, loader, ledger = adapter(
        FakeInteractions(interaction()),
        settings=make_gemini_editor_settings(max_reference_images=13),
    )

    # SOURCE + 13 references + the soft guide is 15 input images, one over the limit.
    over = _request_with_references(13)
    rejected = await instance.edit(over, compile_gemini_instruction(over))
    assert rejected.reason_codes == ("gemini_input_image_limit_exceeded",)
    assert loader.calls == 0
    assert await ledger.used(GeminiCallRole.IMAGE_EDIT) == 0

    # SOURCE + 12 references + the guide is exactly 14 and passes this check.
    at_limit = _request_with_references(12)
    result = await instance.edit(at_limit, compile_gemini_instruction(at_limit))
    assert "gemini_input_image_limit_exceeded" not in result.reason_codes
    assert "gemini_reference_limit_exceeded" not in result.reason_codes


@pytest.mark.asyncio
async def test_instruction_only_profile_omits_guide_and_keeps_source_reference_order() -> None:
    evidence = CapabilityEvidenceBinding(
        evidence_id="instruction-evidence",
        report_sha256="f" * 64,
        backend_id="gemini-interactions",
        model_revision="flash-lite-current",
        runtime_revision="google-genai-2.23.0",
    )
    instruction_capabilities = EditorCapabilities(
        reference_manifest_required=False,
        capability_id="gemini-instruction-capability",
        backend_id="gemini-interactions",
        provider_id="gemini",
        model_id=GEMINI_FLASH_LITE_IMAGE_MODEL,
        model_revision="flash-lite-current",
        runtime_revision="google-genai-2.23.0",
        mask_transport=MaskTransport.NONE,
        reference_support=ReferenceSupport.MULTIPLE,
        max_reference_images=4,
        canvas_modes=frozenset({CanvasMode.FIXED_SIZE}),
        cancellation=CancellationSupport.NONE,
        idempotency=IdempotencySupport.NONE,
        concurrency_mode=ConcurrencyMode.REQUEST_OVERLAP,
        max_concurrent_requests=2,
        raw_candidate_output=True,
        concurrency_evidence=ConcurrencyEvidence(
            binding=evidence,
            mode=ConcurrencyMode.REQUEST_OVERLAP,
            observed_concurrent_requests=2,
        ),
    )
    request = instruction_only_request(instruction_capabilities)
    interactions_client = FakeInteractions(interaction())
    instance, _, _, ledger = adapter(interactions_client)

    result = await instance.edit(request, compile_gemini_instruction(request))

    assert result.status is EditorResultStatus.COMPLETED
    assert await ledger.used(GeminiCallRole.IMAGE_EDIT) == 1
    blocks = interactions_client.calls[0]["input"]
    assert [block["type"] for block in blocks] == ["text", "image", "text", "image", "text"]
    assert blocks[0]["text"] == "IMAGE 1 OF 2: the image to edit."
    assert blocks[2]["text"] == "IMAGE 2 OF 2: reference for the approved emblem."
    assert blocks[4]["text"] == compile_gemini_instruction(request).text
    assert "spatial guide" not in "\n".join(
        block["text"] for block in blocks if block["type"] == "text"
    )


def test_prelive_capability_factory_exposes_distinct_capacity_one_profiles(
    project_root,
) -> None:
    from image_correction.config import load_runtime_settings

    resolved = load_runtime_settings("configs/dev.yaml", project_root)
    instruction = gemini_editor_capabilities_from_settings(
        resolved,
        mask_transport=MaskTransport.NONE,
    )
    guide = gemini_editor_capabilities_from_settings(
        resolved,
        mask_transport=MaskTransport.VISUAL_HINT,
    )

    assert instruction.mask_transport is MaskTransport.NONE
    assert guide.mask_transport is MaskTransport.VISUAL_HINT
    assert instruction.capability_id != guide.capability_id
    assert instruction.concurrency_mode is guide.concurrency_mode is ConcurrencyMode.CAPACITY_ONE
    assert instruction.max_concurrent_requests == guide.max_concurrent_requests == 1
    assert instruction.concurrency_evidence is guide.concurrency_evidence is None
    assert instruction.mask_execution_evidence is guide.mask_execution_evidence is None
    assert instruction.pixel_exact_evidence is guide.pixel_exact_evidence is None
    assert instruction.canvas_modes == guide.canvas_modes == frozenset({CanvasMode.FIXED_SIZE})


@pytest.mark.asyncio
async def test_high_thinking_is_sent_exactly_and_flash_image_cannot_be_selected() -> None:
    request = edit_request()
    interactions_client = FakeInteractions(interaction())
    instance, _, _, _ = adapter(
        interactions_client,
        settings=make_gemini_editor_settings(thinking_level="high"),
    )
    result = await instance.edit(request, compile_gemini_instruction(request))
    assert result.status is EditorResultStatus.COMPLETED
    assert interactions_client.calls[0]["generation_config"] == {"thinking_level": "high"}

    with pytest.raises(ValueError):
        make_gemini_editor_settings(model_id="gemini-3.1-flash-image")  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_shared_budget_is_atomic_while_two_provider_calls_overlap() -> None:
    request = edit_request()
    requests = tuple(
        request.model_copy(update={"request_id": f"concurrent-request-{index}"})
        for index in range(3)
    )
    interactions_client = FakeInteractions(interaction(), overlap_barrier_size=2)
    shared_ledger = GeminiCallLedger(
        _LEDGER_ROOT.get(),
        _LEDGER_PATH.get(),
        image_edit_limit=2,
        sqlite_policy=TEST_SQLITE_POLICY,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )
    instance, factory, _, _ = adapter(interactions_client, ledger=shared_ledger)

    results = await asyncio.gather(
        *(instance.edit(item, compile_gemini_instruction(item)) for item in requests)
    )

    assert [item.status for item in results].count(EditorResultStatus.COMPLETED) == 2
    assert [item.reason_codes for item in results].count(("gemini_call_budget_exhausted",)) == 1
    assert len(interactions_client.calls) == 2
    assert interactions_client.peak_active == 2
    assert await shared_ledger.used(GeminiCallRole.IMAGE_EDIT) == 2
    assert len(factory.clients) == 2
    assert all(client.closed and client.aio.closed for client in factory.clients)


@pytest.mark.asyncio
async def test_timeout_is_not_retried_consumes_budget_and_closes_client() -> None:
    request = edit_request()
    interactions_client = FakeInteractions(interaction(), failure=TimeoutError(DUMMY_KEY))
    instance, factory, _, ledger = adapter(interactions_client)

    result = await instance.edit(request, compile_gemini_instruction(request))

    assert result.status is EditorResultStatus.TIMED_OUT
    assert result.reason_codes == ("gemini_timeout_ambiguous",)
    assert len(interactions_client.calls) == 1
    assert await ledger.used(GeminiCallRole.IMAGE_EDIT) == 1
    assert factory.clients[0].closed and factory.clients[0].aio.closed
    assert DUMMY_KEY not in repr(result)


@pytest.mark.asyncio
async def test_nextgen_timeout_and_connection_errors_are_redacted_and_bounded() -> None:
    request = edit_request()
    provider_request = httpx.Request("POST", "https://provider.invalid/interactions")
    timeout = nextgen_errors.APITimeoutError(provider_request)
    timed, _, _, ledger = adapter(FakeInteractions(interaction(), failure=timeout))

    timeout_result = await timed.edit(request, compile_gemini_instruction(request))

    connection = nextgen_errors.APIConnectionError(message=DUMMY_KEY, request=provider_request)
    connected_request = request.model_copy(update={"request_id": "connection-error-request"})
    connected, _, _, _ = adapter(
        FakeInteractions(interaction(), failure=connection),
        ledger=ledger,
    )
    connection_result = await connected.edit(
        connected_request,
        compile_gemini_instruction(connected_request),
    )

    assert timeout_result.status is EditorResultStatus.TIMED_OUT
    assert timeout_result.reason_codes == ("gemini_timeout_ambiguous",)
    assert connection_result.status is EditorResultStatus.FAILED
    assert connection_result.reason_codes == ("gemini_connection_failed",)
    assert DUMMY_KEY not in repr(timeout_result)
    assert DUMMY_KEY not in repr(connection_result)
    assert await ledger.used(GeminiCallRole.IMAGE_EDIT) == 2


@pytest.mark.asyncio
async def test_editor_retries_only_explicit_safe_status_and_counts_each_attempt() -> None:
    request = edit_request()
    failure = genai_errors.APIError(
        429,
        {"status": "RESOURCE_EXHAUSTED", "message": DUMMY_KEY},
        httpx.Response(429, headers={"Retry-After": "0"}),
    )
    interactions_client = ScriptedInteractions([failure, interaction()])
    instance, factory, _, ledger = adapter(
        interactions_client,
        settings=make_gemini_editor_settings(max_safe_transport_attempts=3),
    )

    result = await instance.edit(request, compile_gemini_instruction(request))
    reservation = await ledger.reserve(GeminiCallRole.IMAGE_EDIT, request.request_id)

    assert result.status is EditorResultStatus.COMPLETED
    assert len(interactions_client.calls) == 2
    assert len(factory.clients) == 2
    assert all(client.closed and client.aio.closed for client in factory.clients)
    assert await ledger.attempts_used(reservation) == 2


@pytest.mark.asyncio
async def test_editor_does_not_retry_ambiguous_timeout_with_three_attempt_budget() -> None:
    request = edit_request().model_copy(update={"request_id": "ambiguous-three-attempts"})
    provider_request = httpx.Request("POST", "https://provider.invalid/interactions")
    interactions_client = ScriptedInteractions(
        [nextgen_errors.APITimeoutError(provider_request), interaction()]
    )
    instance, _, _, ledger = adapter(
        interactions_client,
        settings=make_gemini_editor_settings(max_safe_transport_attempts=3),
    )

    result = await instance.edit(request, compile_gemini_instruction(request))
    reservation = await ledger.reserve(GeminiCallRole.IMAGE_EDIT, request.request_id)

    assert result.status is EditorResultStatus.TIMED_OUT
    assert len(interactions_client.calls) == 1
    assert await ledger.attempts_used(reservation) == 1


@pytest.mark.asyncio
async def test_editor_does_not_retry_ambiguous_provider_5xx() -> None:
    request = edit_request().model_copy(update={"request_id": "ambiguous-provider-5xx"})
    failure = genai_errors.APIError(
        503,
        {"status": "UNAVAILABLE", "message": DUMMY_KEY},
    )
    interactions_client = ScriptedInteractions([failure, interaction()])
    instance, _, _, ledger = adapter(
        interactions_client,
        settings=make_gemini_editor_settings(max_safe_transport_attempts=3),
    )

    result = await instance.edit(request, compile_gemini_instruction(request))
    reservation = await ledger.reserve(GeminiCallRole.IMAGE_EDIT, request.request_id)

    assert result.status is EditorResultStatus.FAILED
    assert result.reason_codes == ("gemini_provider_unavailable",)
    assert len(interactions_client.calls) == 1
    assert await ledger.attempts_used(reservation) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status_code", "expected_status", "reason"),
    [
        (400, EditorResultStatus.FAILED, "gemini_request_rejected"),
        (401, EditorResultStatus.FAILED, "gemini_credential_rejected"),
        (403, EditorResultStatus.FAILED, "gemini_permission_denied"),
        (404, EditorResultStatus.FAILED, "gemini_model_unavailable"),
        (408, EditorResultStatus.TIMED_OUT, "gemini_timeout_ambiguous"),
        (409, EditorResultStatus.FAILED, "gemini_request_conflict"),
        (422, EditorResultStatus.FAILED, "gemini_request_unprocessable"),
        (429, EditorResultStatus.FAILED, "gemini_rate_limited"),
        (500, EditorResultStatus.FAILED, "gemini_provider_unavailable"),
        (399, EditorResultStatus.FAILED, "gemini_api_failed"),
    ],
)
@pytest.mark.parametrize("nextgen", [False, True])
async def test_provider_api_errors_are_classified_without_response_details(
    status_code: int,
    expected_status: EditorResultStatus,
    reason: str,
    nextgen: bool,
) -> None:
    request = edit_request()
    if nextgen:
        provider_request = httpx.Request("POST", "https://provider.invalid/interactions")
        provider_response = httpx.Response(status_code, request=provider_request)
        failure = nextgen_errors.APIError.generate(
            status_code,
            {"status": "SECRET_STATUS", "message": DUMMY_KEY},
            DUMMY_KEY,
            provider_response,
        )
    else:
        failure = genai_errors.APIError(
            status_code,
            {"status": "SECRET_STATUS", "message": DUMMY_KEY},
        )
    interactions_client = FakeInteractions(interaction(), failure=failure)
    instance, factory, _, ledger = adapter(interactions_client)

    result = await instance.edit(request, compile_gemini_instruction(request))

    assert result.status is expected_status
    assert result.reason_codes == (reason,)
    assert DUMMY_KEY not in repr(result)
    assert await ledger.used(GeminiCallRole.IMAGE_EDIT) == 1
    assert factory.clients[0].closed and factory.clients[0].aio.closed


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("response", "reason"),
    [
        (interaction(images=(), text_only=True), "gemini_image_missing"),
        (
            interaction(
                images=(
                    (encoded_image("JPEG", color="red"), "image/jpeg"),
                    (encoded_image("JPEG", color="blue"), "image/jpeg"),
                )
            ),
            "gemini_multiple_images",
        ),
        (
            interaction(images=((encoded_image("PNG", color="red"), "image/png"),)),
            "gemini_image_mime_invalid",
        ),
        (interaction(status="failed", with_error=True), "gemini_provider_blocked"),
    ],
)
async def test_absent_multiple_wrong_mime_and_provider_block_are_explicit(
    response: object,
    reason: str,
) -> None:
    request = edit_request()
    instance, _, _, _ = adapter(FakeInteractions(response))
    result = await instance.edit(request, compile_gemini_instruction(request))

    assert result.status is not EditorResultStatus.COMPLETED
    assert result.candidate is None
    assert result.reason_codes == (reason,)


@pytest.mark.asyncio
async def test_oversized_or_corrupt_image_is_not_promoted() -> None:
    request = edit_request()
    candidate = encoded_image("JPEG", color="red")
    too_small = make_gemini_editor_settings(max_candidate_bytes=len(candidate) - 1)
    instance, _, _, _ = adapter(FakeInteractions(interaction()), settings=too_small)
    oversized = await instance.edit(request, compile_gemini_instruction(request))
    assert oversized.reason_codes == ("gemini_image_size_invalid",)

    corrupt_response = interactions.Interaction.model_validate(
        {
            "status": "completed",
            "steps": [
                {
                    "type": "model_output",
                    "content": [
                        {
                            "type": "image",
                            "data": base64.b64encode(b"not-jpeg").decode("ascii"),
                            "mime_type": "image/jpeg",
                        }
                    ],
                }
            ],
        }
    )
    corrupt_request = request.model_copy(update={"request_id": "corrupt-response-request"})
    instance, _, _, _ = adapter(FakeInteractions(corrupt_response))
    corrupt = await instance.edit(corrupt_request, compile_gemini_instruction(corrupt_request))
    assert corrupt.reason_codes == ("gemini_image_decode_invalid",)


@pytest.mark.asyncio
async def test_invalid_instruction_and_secret_fail_without_exposing_secret() -> None:
    request = edit_request()
    compiled = compile_gemini_instruction(request)
    invalid = replace(compiled, text=compiled.text + " invented")
    interactions_client = FakeInteractions(interaction())
    instance, _, loader, ledger = adapter(interactions_client)

    rejected = await instance.edit(request, invalid)
    assert rejected.status is EditorResultStatus.FAILED
    assert not interactions_client.calls and loader.calls == 0
    assert await ledger.used(GeminiCallRole.IMAGE_EDIT) == 0
    # R3-A1: the earlier V06 instruction is no longer the Gemini prompt either.
    v06 = await instance.edit(request, compile_edit_instruction(request))
    assert v06.reason_codes == ("gemini_instruction_binding_invalid",)
    assert not interactions_client.calls and loader.calls == 0

    failing_loader = FakeSecretLoader(fail=True)
    instance, _, _, ledger = adapter(interactions_client, loader=failing_loader)
    failed = await instance.edit(request, compiled)
    assert failed.reason_codes == ("gemini_request_failed",)
    assert DUMMY_KEY not in repr(failed)
    assert DUMMY_KEY not in repr(instance)
    assert not interactions_client.calls
    assert await ledger.used(GeminiCallRole.IMAGE_EDIT) == 0


@pytest.mark.asyncio
async def test_provider_mask_and_pixel_exact_mismatches_stop_before_paid_work() -> None:
    request = edit_request()
    interactions_client = FakeInteractions(interaction())
    instance, _, loader, ledger = adapter(interactions_client)

    wrong_provider = request.model_copy(
        update={"capabilities": request.capabilities.model_copy(update={"provider_id": "other"})}
    )
    wrong_mask = request.model_copy(update={"selected_mask_transport": MaskTransport.NONE})
    pixel_exact = request.model_copy(update={"preservation_mode": PreservationMode.PIXEL_EXACT})

    # The original request's instruction: wrong_mask has no compiled Gemini form.
    for invalid in (wrong_provider, wrong_mask, pixel_exact):
        result = await instance.edit(invalid, compile_gemini_instruction(request))
        assert result.status is EditorResultStatus.UNSUPPORTED
    assert not interactions_client.calls and loader.calls == 0
    assert await ledger.used(GeminiCallRole.IMAGE_EDIT) == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["revoked", "cancel_flag", "deadline", "operation_token"])
async def test_final_dispatch_admission_refuses_after_preparation(project_tmp, mode):
    import threading

    loop = asyncio.get_running_loop()
    loop_thread = threading.get_ident()
    valid = True
    order = []
    instance, factory, _, ledger = adapter(FakeInteractions(interaction()))
    request = edit_request()

    def invalidate():
        nonlocal valid
        valid = False
        order.append(mode)

    def prepare():
        assert threading.get_ident() != loop_thread
        order.append("prepared")
        loop.call_soon_threadsafe(invalidate)

    def admit():
        assert threading.get_ident() == loop_thread
        order.append("admit")
        if not valid:
            raise ValueError("test-owned invalid authority")

    result = await instance.edit(
        request,
        compile_gemini_instruction(request),
        pre_dispatch_prepare=prepare,
        pre_dispatch_validate=admit,
    )
    assert result.reason_codes == ("gemini_destination_revalidation_failed",)
    assert order == ["prepared", mode, "admit"]
    assert not factory.clients[0].aio.interactions.calls
    assert all(client.closed and client.aio.closed for client in factory.clients)
    assert await ledger.used(GeminiCallRole.IMAGE_EDIT) == 1


@pytest.mark.asyncio
async def test_final_admission_checks_pending_task_cancel():
    instance, factory, _, _ = adapter(FakeInteractions(interaction()))
    request = edit_request()
    task = asyncio.current_task()
    assert task is not None

    def cancel():
        task.cancel()

    try:
        with pytest.raises(asyncio.CancelledError):
            await instance.edit(
                request, compile_gemini_instruction(request), pre_dispatch_validate=cancel
            )
    finally:
        task.uncancel()
    assert not factory.clients[0].aio.interactions.calls
    assert all(client.closed and client.aio.closed for client in factory.clients)


@pytest.mark.asyncio
async def test_final_admission_and_dispatch_have_no_loop_gap():
    import threading

    loop = asyncio.get_running_loop()
    thread = threading.get_ident()
    order = []

    class Transport(FakeInteractions):
        async def create(self, **kwargs):
            assert threading.get_ident() == thread
            order.append("dispatch")
            return await super().create(**kwargs)

    instance, _, _, _ = adapter(Transport(interaction()))
    request = edit_request()

    def admit():
        assert threading.get_ident() == thread
        order.append("admit")
        loop.call_soon(order.append, "scheduled")

    result = await instance.edit(
        request, compile_gemini_instruction(request), pre_dispatch_validate=admit
    )
    assert result.status is EditorResultStatus.COMPLETED
    assert order == ["admit", "dispatch", "scheduled"]


@pytest.mark.asyncio
async def test_preparation_failure_refuses_and_closes():
    instance, factory, _, _ = adapter(FakeInteractions(interaction()))
    request = edit_request()

    def prepare():
        raise ValueError("test-owned failed ledger witness")

    result = await instance.edit(
        request, compile_gemini_instruction(request), pre_dispatch_prepare=prepare
    )
    assert result.reason_codes == ("gemini_destination_revalidation_failed",)
    assert not factory.clients[0].aio.interactions.calls
    assert all(client.closed and client.aio.closed for client in factory.clients)


@pytest.mark.asyncio
async def test_final_admission_pending_cancel_without_callback():
    request = edit_request()
    instance, factory, _, _ = adapter(FakeInteractions(interaction()))
    original_factory = instance._client_factory
    task = asyncio.current_task()
    assert task is not None

    def cancelling_factory(**kwargs):
        client = original_factory(**kwargs)
        task.cancel()
        return client

    instance._client_factory = cancelling_factory
    try:
        with pytest.raises(asyncio.CancelledError):
            await instance.edit(request, compile_gemini_instruction(request))
    finally:
        task.uncancel()
    assert not factory.clients[0].aio.interactions.calls
    assert all(client.closed and client.aio.closed for client in factory.clients)


@pytest.mark.asyncio
async def test_cancel_during_preparation_drains_without_dispatch():
    import threading

    entered = threading.Event()
    released = threading.Event()
    drained = threading.Event()
    instance, factory, _, _ = adapter(FakeInteractions(interaction()))
    request = edit_request()

    def prepare():
        entered.set()
        assert released.wait(30)
        drained.set()

    task = asyncio.create_task(
        instance.edit(request, compile_gemini_instruction(request), pre_dispatch_prepare=prepare)
    )
    async with asyncio.timeout(30):
        while not entered.is_set():
            await asyncio.sleep(0)
    task.cancel()
    await asyncio.sleep(0)
    assert not task.done()
    released.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert drained.is_set()
    assert not factory.clients[0].aio.interactions.calls
    assert all(client.closed and client.aio.closed for client in factory.clients)


@pytest.mark.asyncio
async def test_safe_retry_repeats_preparation_and_final_admission():
    import threading

    failure = genai_errors.APIError(
        429, {"status": "RESOURCE_EXHAUSTED"}, httpx.Response(429, headers={"Retry-After": "0"})
    )
    transport = ScriptedInteractions([failure, interaction()])
    instance, factory, _, ledger = adapter(
        transport, settings=make_gemini_editor_settings(max_safe_transport_attempts=3)
    )
    request = edit_request()
    thread = threading.get_ident()
    prepared = 0
    admitted = 0

    def prepare():
        nonlocal prepared
        assert threading.get_ident() != thread
        prepared += 1

    def admit():
        nonlocal admitted
        assert threading.get_ident() == thread
        admitted += 1
        if admitted == 2:
            raise ValueError("test-owned revocation before retry")

    result = await instance.edit(
        request,
        compile_gemini_instruction(request),
        pre_dispatch_prepare=prepare,
        pre_dispatch_validate=admit,
    )
    assert result.reason_codes == ("gemini_destination_revalidation_failed",)
    assert prepared == admitted == 2
    assert len(transport.calls) == 1
    assert len(factory.clients) == 2
    assert all(client.closed and client.aio.closed for client in factory.clients)
    # The retry was claimed before final admission refused its send. The claim stays counted.
    assert await ledger.used(GeminiCallRole.IMAGE_EDIT) == 2


@pytest.mark.asyncio
async def test_editor_retry_after_outside_deadline_retains_rate_limit() -> None:
    failure = genai_errors.APIError(
        429, {"status": "RESOURCE_EXHAUSTED"}, httpx.Response(429, headers={"Retry-After": "60"})
    )
    transport = ScriptedInteractions([failure, interaction()])
    instance, factory, _, ledger = adapter(
        transport, settings=make_gemini_editor_settings(max_safe_transport_attempts=2)
    )
    request = edit_request()
    result = await instance.edit(
        request,
        compile_gemini_instruction(request),
        deadline=asyncio.get_running_loop().time() + 30,
    )
    assert result.reason_codes == ("gemini_rate_limited",)
    assert len(transport.calls) == await ledger.used(GeminiCallRole.IMAGE_EDIT) == 1
    assert factory.clients[0].closed


@pytest.mark.asyncio
async def test_editor_retry_skips_wait_at_paid_cap(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    failure = genai_errors.APIError(
        429, {"status": "RESOURCE_EXHAUSTED"}, httpx.Response(429, headers={"Retry-After": "3"})
    )
    ledger = GeminiCallLedger(
        project_tmp,
        ".tmp/gemini-edit-paid-cap.sqlite3",
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=1,
        planner_limit=1,
        busy_timeout_ms=5_000,
    )
    transport = ScriptedInteractions([failure])
    instance, _, _, _ = adapter(
        transport,
        ledger=ledger,
        settings=make_gemini_editor_settings(max_safe_transport_attempts=2),
    )
    waits = []

    async def wait(retry_at: float | None, deadline: float) -> bool:
        waits.append((retry_at, deadline))
        return True

    monkeypatch.setattr("image_correction.gemini_editor.wait_for_gemini_retry", wait)
    request = edit_request()
    result = await instance.edit(request, compile_gemini_instruction(request))
    assert result.reason_codes == ("gemini_call_budget_exhausted",)
    assert len(transport.calls) == await ledger.used(GeminiCallRole.IMAGE_EDIT) == 1
    assert waits == []


def test_unsupported_editor_logical_calls_are_refused_by_settings_builder(
    project_root: Path,
) -> None:
    from image_correction.config import (
        RuntimeSettings,
        load_runtime_settings,
        resolve_runtime_settings,
    )

    payload = load_runtime_settings("configs/dev.yaml", project_root).settings.model_dump(
        mode="python"
    )
    payload["correction"]["cloud_budget"]["max_editor_logical_calls"] = 2
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(payload), project_root)
    with pytest.raises(CloudLogicalCallCapabilityError, match="Gemini cloud editor"):
        gemini_adapter_settings_from_runtime(resolved)
