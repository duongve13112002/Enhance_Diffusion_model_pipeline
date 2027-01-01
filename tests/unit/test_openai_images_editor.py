"""No-network contract tests for the OpenAI-compatible Images Edit adapter."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import json
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import openai
import pytest
from PIL import Image
from prompt_token_fakes import counter_for, fake_contract, fake_counter
from pydantic import ValidationError

from image_correction import openai_images_editor as images_module
from image_correction.config import FLUX_IMAGES_MODEL_VARIANTS, load_runtime_settings
from image_correction.contracts import ImageSize
from image_correction.edit_compiler import (
    CompiledEditorInstruction,
    compile_edit_instruction,
    compile_flux_correction_edit_instruction,
)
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
    MaskExecutionEvidence,
    MaskTransport,
    NativeMaskBinding,
    PreservationBinding,
    PreservationMode,
    ReferenceSupport,
    RegionBinding,
    RegionSupportKind,
    RequirementBinding,
    RequirementDisposition,
)
from image_correction.flux_prompt_tokens import FluxPromptTokenCounter
from image_correction.openai_images_editor import (
    AsyncOpenAIImagesEditorAdapter,
    OpenAIImagesEditCapabilityEvidence,
    OpenAIImagesEditConfig,
    OpenAIImagesEditorAdapter,
    OpenAIImagesLifecycleError,
    openai_images_capabilities_from_config,
)
from image_correction.openai_transport_safety import FORBIDDEN_AMBIENT_OPENAI_VARIABLES
from image_correction.references import ReferenceRole

SECRET = "unit-test-secret-never-expose"
REPORT_SHA256 = "e" * 64


def encoded_image(
    image_format: str = "PNG",
    *,
    color: str = "black",
    size: tuple[int, int] = (4, 3),
) -> bytes:
    image = Image.new("RGB", size, color)
    with io.BytesIO() as output:
        image.save(output, format=image_format)
        return output.getvalue()


def image_payload(
    image_id: str,
    role: ImageRole,
    *,
    color: str,
    image_format: str = "PNG",
    size: tuple[int, int] = (4, 3),
) -> ImagePayload:
    data = encoded_image(image_format, color=color, size=size)
    media_type = {
        "PNG": ImageMediaType.PNG,
        "JPEG": ImageMediaType.JPEG,
        "WEBP": ImageMediaType.WEBP,
    }[image_format]
    return ImagePayload(
        descriptor=ImageDescriptor(
            image_id=image_id,
            role=role,
            sha256=hashlib.sha256(data).hexdigest(),
            media_type=media_type,
            size=ImageSize(width=size[0], height=size[1]),
            byte_count=len(data),
        ),
        data=data,
    )


def mask_png(size: tuple[int, int] = (4, 3), box: tuple[int, int, int, int] | None = None) -> bytes:
    """Return a project binary mask: single-channel PNG, 255 marks editable pixels."""

    image = Image.new("L", size, 0 if box is not None else 255)
    if box is not None:
        for x in range(box[0], box[2]):
            for y in range(box[1], box[3]):
                image.putpixel((x, y), 255)
    with io.BytesIO() as output:
        image.save(output, format="PNG")
        return output.getvalue()


def mask_payload(
    size: tuple[int, int] = (4, 3), box: tuple[int, int, int, int] | None = None
) -> ImagePayload:
    data = mask_png(size, box)
    return ImagePayload(
        descriptor=ImageDescriptor(
            image_id="mask-image",
            role=ImageRole.NATIVE_MASK,
            sha256=hashlib.sha256(data).hexdigest(),
            media_type=ImageMediaType.PNG,
            size=ImageSize(width=size[0], height=size[1]),
            byte_count=len(data),
        ),
        data=data,
    )


def evidence(**overrides: Any) -> OpenAIImagesEditCapabilityEvidence:
    values: dict[str, Any] = {
        "reference_manifest_required": False,
        "evidence_revision": "openai_images_edit_probe_v5",
        "report_sha256": REPORT_SHA256,
        "protocol": "openai_images_edit",
        "protocol_revision": "openai-3.13.0",
        "endpoint_route": "/images/edits",
        "base_url": "https://images.internal.example:8443/v1",
        "data_boundary": "self_hosted",
        "model": "reviewed-image-edit-model",
        "model_variant": "flux2-klein-4b",
        "provider_id": "openai-compatible",
        "capability_id": "openai-images-native-mask-v1",
        "backend_id": "reviewed-images-backend",
        "model_revision": "reviewed-model-revision",
        "runtime_id": "reviewed-runtime",
        "runtime_revision": "reviewed-runtime-revision",
        "mask_transport": MaskTransport.NATIVE_MASK,
        "mask_encoding": "binary",
        "extension_fields_tested": frozenset(),
        "source_size_multiple": 1,
        "qualification_kind": "contract_probe",
        "production_qualified": False,
        "reference_support": ReferenceSupport.SINGLE,
        "max_reference_images": 1,
        "canvas_modes": frozenset({CanvasMode.SOURCE_SIZE}),
        "fixed_output_size": None,
        "cancellation": CancellationSupport.NONE,
        "idempotency": IdempotencySupport.NONE,
        "concurrency_mode": ConcurrencyMode.REQUEST_OVERLAP,
        "output_format": "png",
        "source_edit_tested": True,
        "base64_output_tested": True,
        "model_identity_verified": True,
        "mask_empty_full_partial_tested": True,
        "mask_source_canvas_tested": True,
        "observed_reference_images": 1,
        "observed_concurrent_requests": 2,
        "capacity_rejection_observed": False,
        "managed_listener_budget": None,
    }
    if overrides.get("mask_transport") is MaskTransport.NONE:
        values["mask_encoding"] = "none"
    values.update(overrides)
    values.setdefault(
        "reference_prompt_projection",
        expected_reference_projection(values["model_variant"], values["max_reference_images"]),
    )
    projection = (
        "flux_correction_compact_v1"
        if values["model_variant"] in FLUX_IMAGES_MODEL_VARIANTS
        and values["max_reference_images"] == 0
        else values["reference_prompt_projection"] or "edit_instruction_v06"
    )
    values.setdefault("prompt_projection", projection)
    values.setdefault(
        "prompt_contract",
        fake_contract() if values["model_variant"] in FLUX_IMAGES_MODEL_VARIANTS else None,
    )
    return OpenAIImagesEditCapabilityEvidence.model_validate(values)


def expected_reference_projection(model_variant: str, max_reference_images: int) -> str | None:
    """Return the projection v4 evidence binds for this variant and reference limit."""

    if max_reference_images == 0:
        return None
    if model_variant in FLUX_IMAGES_MODEL_VARIANTS:
        return "flux_reference_compact_v2"
    # R3-A1: a Qwen route names its inputs by position; no other variant may carry
    # references, so its evidence is refused (the V06 value keeps that refusal).
    if model_variant == "qwen-image-2.1":
        return "qwen_image_indexed_v1"
    return "edit_instruction_v06"


def route_projection(selected: OpenAIImagesEditCapabilityEvidence) -> str:
    """Return the route projection that the selected evidence exercised."""

    return selected.prompt_projection or "edit_instruction_v06"


def config(**overrides: Any) -> OpenAIImagesEditConfig:
    selected_evidence = overrides.pop("capability_evidence", evidence())
    values: dict[str, Any] = {
        "edit_source_orientation": "preserve_bytes",
        "reference_transfer": None,
        "reference_manifest_required": False,
        "reference_long_side": None,
        "protocol": "openai_images_edit",
        "protocol_revision": "openai-3.13.0",
        "endpoint_route": "/images/edits",
        "base_url": "https://images.internal.example:8443/v1",
        "data_boundary": selected_evidence.data_boundary,
        "model": "reviewed-image-edit-model",
        "model_variant": selected_evidence.model_variant,
        "provider_id": "openai-compatible",
        "runtime_id": "reviewed-runtime",
        "runtime_revision": "reviewed-runtime-revision",
        "mask_encoding": selected_evidence.mask_encoding,
        "extension_fields": frozenset(),
        "source_size_multiple": selected_evidence.source_size_multiple,
        "reference_max_aspect_error": 0.02,
        "production_qualification": (
            "live_endpoint" if selected_evidence.production_qualified else "none"
        ),
        "output_format": "png",
        "fixed_output_size": None,
        "max_reference_images": 1,
        "max_concurrent_requests": 2,
        "request_timeout_seconds": 0.5,
        "max_input_image_bytes": 1_024,
        "max_total_input_bytes": 3_072,
        "max_input_pixels": 100,
        "max_response_bytes": 4_096,
        "max_candidate_bytes": 1_024,
        "max_output_pixels": 100,
        "max_prompt_characters": 16_384,
        "transport_retries": 0,
        "backend_extension_policy": "forbid",
        "prompt_projection": route_projection(selected_evidence),
        "prompt_contract": selected_evidence.prompt_contract,
        "capability_evidence": selected_evidence,
    }
    values.update(overrides)
    if values["data_boundary"] == "third_party" and "reference_transfer" not in overrides:
        values["reference_transfer"] = {
            "max_edge_px": 10,
            "min_edge_px": 1,
            "max_pixels": values["max_input_pixels"],
            "max_transfer_bytes": values["max_input_image_bytes"],
            "max_total_transfer_bytes": values["max_total_input_bytes"],
            "max_original_bytes": 10_000,
            "max_decode_pixels": 10_000,
            "max_total_decode_pixels": 20_000,
            "max_aspect_error": 0.02,
        }
    # WP12-B2c QA P3-3 and decision 63: exactly a FLUX.2 Klein reference route declares a
    # cap and its raw ceiling; the default admits the whole 100-pixel input budget.
    flux_references = (
        values["model_variant"] in FLUX_IMAGES_MODEL_VARIANTS
        and values["max_reference_images"] >= 1
    )
    values.setdefault(
        "reference_max_pixels", values["max_input_pixels"] if flux_references else None
    )
    values.setdefault(
        "max_raw_reference_pixels", values["max_input_pixels"] if flux_references else None
    )
    # Decision 447: the size policy is declared exactly with the cap.
    values.setdefault(
        "reference_size_policy", None if values["reference_max_pixels"] is None else "one_size"
    )
    return OpenAIImagesEditConfig.model_validate(values)


def capabilities(**overrides: Any) -> EditorCapabilities:
    binding = CapabilityEvidenceBinding(
        evidence_id="openai-images-evidence",
        report_sha256=REPORT_SHA256,
        backend_id="reviewed-images-backend",
        model_revision="reviewed-model-revision",
        runtime_revision="reviewed-runtime-revision",
    )
    values: dict[str, Any] = {
        "reference_manifest_required": False,
        "capability_id": "openai-images-native-mask-v1",
        "backend_id": "reviewed-images-backend",
        "provider_id": "openai-compatible",
        "model_id": "reviewed-image-edit-model",
        "model_revision": "reviewed-model-revision",
        "runtime_revision": "reviewed-runtime-revision",
        "mask_transport": MaskTransport.NATIVE_MASK,
        "reference_support": ReferenceSupport.SINGLE,
        "max_reference_images": 1,
        "canvas_modes": frozenset({CanvasMode.SOURCE_SIZE}),
        "cancellation": CancellationSupport.NONE,
        "idempotency": IdempotencySupport.NONE,
        "concurrency_mode": ConcurrencyMode.REQUEST_OVERLAP,
        "max_concurrent_requests": 2,
        "raw_candidate_output": True,
        "mask_execution_evidence": MaskExecutionEvidence(
            binding=binding,
            convention="white pixels identify editable source pixels",
            empty_full_partial_tested=True,
            source_canvas_tested=True,
        ),
        "concurrency_evidence": ConcurrencyEvidence(
            binding=binding,
            mode=ConcurrencyMode.REQUEST_OVERLAP,
            observed_concurrent_requests=2,
        ),
    }
    values.update(overrides)
    return EditorCapabilities.model_validate(values)


def edit_request(**overrides: Any) -> EditorRequest:
    source = image_payload("source-image", ImageRole.SOURCE, color="black")
    reference = EditorReferenceBinding(
        reference_id="reference-1",
        image=image_payload("reference-image", ImageRole.REFERENCE, color="blue"),
        role=ReferenceRole.COMPONENT_EVIDENCE,
        role_description="Use only the reviewed emblem geometry.",
        requirement_ids=("requirement-1",),
        edit_ids=("edit-1",),
        region_ids=("region-1",),
        allowed_transfers=("emblem geometry",),
        do_not_transfer=("face", "background", "camera angle"),
        subject="reviewed emblem",
    )
    native_mask = NativeMaskBinding(
        image=mask_payload(),
        region_ids=("region-1",),
        edit_ids=("edit-1",),
    )
    values: dict[str, Any] = {
        "request_id": "request-1",
        "plan_id": "plan-1",
        "plan_sha256": "a" * 64,
        "source": source,
        "requirements": (
            RequirementBinding(
                requirement_id="requirement-1",
                text="The cap has the reviewed emblem.",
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
        "preservation": (
            PreservationBinding(
                preservation_id="preserve-1",
                text="Preserve the face and background.",
                mandatory=True,
            ),
        ),
        "regions": (
            RegionBinding(
                region_id="region-1",
                support_kind=RegionSupportKind.VISIBLE,
                requirement_ids=("requirement-1",),
                edit_ids=("edit-1",),
                source_sha256=source.descriptor.sha256,
                description="Only the visible cap emblem area.",
            ),
        ),
        "edits": (
            EditBinding(
                edit_id="edit-1",
                requirement_ids=("requirement-1",),
                region_ids=("region-1",),
                reference_ids=("reference-1",),
                preservation_ids=("preserve-1",),
                change_instruction="Regenerate only the emblem.",
            ),
        ),
        "references": (reference,),
        "selected_mask_transport": MaskTransport.NATIVE_MASK,
        "native_mask": native_mask,
        "preservation_mode": PreservationMode.SEMANTIC,
        "canvas": CanvasRequest(mode=CanvasMode.SOURCE_SIZE),
        "capabilities": capabilities(),
    }
    values.update(overrides)
    return EditorRequest.model_validate(values)


def request_without_mask_or_references(
    active_capabilities: EditorCapabilities,
    canvas: CanvasRequest,
) -> EditorRequest:
    payload = edit_request().model_dump(mode="python")
    payload["request_id"] = "request-without-mask"
    payload["references"] = ()
    payload["edits"][0]["reference_ids"] = ()
    payload["selected_mask_transport"] = MaskTransport.NONE
    payload["native_mask"] = None
    payload["canvas"] = canvas
    payload["capabilities"] = active_capabilities
    return EditorRequest.model_validate(payload)


def provider_response(
    *,
    items: tuple[dict[str, object], ...] | None = None,
    candidate: bytes | None = None,
    **extra: object,
) -> dict[str, object]:
    output = candidate or encoded_image("PNG", color="red")
    return {
        "data": list(
            items
            if items is not None
            else ({"b64_json": base64.b64encode(output).decode("ascii"), "url": None},)
        ),
        **extra,
    }


class FakeTransport:
    def __init__(
        self,
        result: object | None = None,
        *,
        failure: Exception | None = None,
        delay: float = 0.0,
    ) -> None:
        self.result = result or provider_response()
        self.failure = failure
        self.delay = delay
        self.calls: list[dict[str, object]] = []
        self.active = 0
        self.peak_active = 0
        self.closed = 0

    async def edit_image(self, **kwargs: Any) -> object:
        self.calls.append(kwargs)
        self.active += 1
        self.peak_active = max(self.peak_active, self.active)
        try:
            if self.delay:
                await asyncio.sleep(self.delay)
            if self.failure is not None:
                raise self.failure
            return self.result
        finally:
            self.active -= 1

    async def close(self) -> None:
        self.closed += 1


class GatedTransport(FakeTransport):
    """Holds every call open until ``release`` is set, so overlap needs no wall-clock delay."""

    def __init__(self) -> None:
        super().__init__()
        self.release = asyncio.Event()

    async def edit_image(self, **kwargs: Any) -> object:
        self.calls.append(kwargs)
        await self.release.wait()
        return self.result


class FakeSyncTransport:
    def __init__(self, *, delay: float = 0.0, failure: Exception | None = None) -> None:
        self.delay = delay
        self.failure = failure
        self.calls: list[dict[str, object]] = []
        self.active = 0
        self.peak_active = 0
        self.closed = 0
        self.lock = threading.Lock()

    def edit_image(self, **kwargs: Any) -> object:
        with self.lock:
            self.calls.append(kwargs)
            self.active += 1
            self.peak_active = max(self.peak_active, self.active)
        try:
            if self.delay:
                time.sleep(self.delay)
            if self.failure is not None:
                raise self.failure
            return provider_response()
        finally:
            with self.lock:
                self.active -= 1

    def close(self) -> None:
        self.closed += 1


def adapter(
    transport: FakeTransport,
    *,
    settings: OpenAIImagesEditConfig | None = None,
) -> AsyncOpenAIImagesEditorAdapter:
    selected = settings or config()
    # Decision 64: the default route is an external FLUX.2 Klein runtime, so it carries
    # a (test-only) prompt token counter.
    return AsyncOpenAIImagesEditorAdapter(
        selected,
        lambda: SECRET,
        transport=transport,
        prompt_token_counter=counter_for(selected),
    )


def route_instruction(
    request: EditorRequest, settings: OpenAIImagesEditConfig | None = None
) -> CompiledEditorInstruction:
    """R3-A1: the instruction a route admits is its own compiled projection."""

    selected = settings or config()
    return images_module.compile_images_edit_instruction(
        request,
        projection=selected.prompt_projection,
        reference_tag_style=selected.reference_tag_style,
    )


def test_configuration_and_evidence_are_explicit_strict_and_identity_bound() -> None:
    with pytest.raises(ValidationError):
        OpenAIImagesEditConfig.model_validate({})
    with pytest.raises(ValidationError):
        config(base_url="http://remote.example:8080/v1")
    for retries in (-1, True, 1.0, "1"):
        with pytest.raises(ValidationError):
            config(transport_retries=retries)
    assert config(transport_retries=2).transport_retries == 2
    paid = evidence(
        model_variant="operator-declared",
        data_boundary="third_party",
        mask_transport=MaskTransport.NONE,
        reference_support=ReferenceSupport.NONE,
        max_reference_images=0,
        canvas_modes=frozenset({CanvasMode.EXPLICIT_SIZE}),
        mask_empty_full_partial_tested=False,
        mask_source_canvas_tested=False,
        observed_reference_images=0,
    )
    paid_config = {"capability_evidence": paid, "max_reference_images": 0}
    assert config(**paid_config, transport_retries=0).transport_retries == 0
    with pytest.raises(ValidationError, match="third-party Images Edit binding cannot set"):
        config(**paid_config, transport_retries=1)
    with pytest.raises(ValidationError):
        config(backend_extension_policy="allow")
    with pytest.raises(ValidationError):
        config(max_concurrent_requests=1)
    with pytest.raises(ValidationError):
        config(max_concurrent_requests=3)
    with pytest.raises(ValidationError):
        config(capability_evidence=evidence(model="other-model"))
    with pytest.raises(ValidationError):
        evidence(model_identity_verified=False)
    with pytest.raises(ValidationError):
        evidence(mask_empty_full_partial_tested=False)
    with pytest.raises(ValidationError):
        evidence(observed_reference_images=0)

    overridden_evidence = evidence(observed_concurrent_requests=3)
    overridden = config(
        capability_evidence=overridden_evidence,
        max_concurrent_requests=3,
        request_timeout_seconds=1.25,
        max_input_image_bytes=2_048,
        max_total_input_bytes=6_144,
        max_response_bytes=8_192,
        max_candidate_bytes=2_048,
    )
    assert overridden.max_concurrent_requests == 3
    assert overridden.request_timeout_seconds == 1.25

    for invalid in (
        {"model": ""},
        {"max_reference_images": -1},
        {"max_input_image_bytes": 0},
        {"max_total_input_bytes": 1},
        {"request_timeout_seconds": float("inf")},
    ):
        with pytest.raises(ValidationError):
            config(**invalid)
    with pytest.raises(ValidationError):
        evidence(mask_transport=MaskTransport.VISUAL_HINT)
    with pytest.raises(ValidationError):
        evidence(source_edit_tested=False)
    with pytest.raises(ValidationError):
        evidence(observed_concurrent_requests=1)
    with pytest.raises(ValidationError):
        evidence(max_reference_images=2, observed_reference_images=1)
    with pytest.raises(ValidationError):
        evidence(concurrency_mode=ConcurrencyMode.MICRO_BATCH)
    with pytest.raises(ValidationError):
        evidence(cancellation=CancellationSupport.CONFIRMED)
    with pytest.raises(ValidationError):
        evidence(idempotency=IdempotencySupport.PROVIDER_KEY)
    with pytest.raises(ValidationError):
        config(model="org/model", capability_evidence=evidence(model="org/model"))
    with pytest.raises(ValidationError):
        config(max_input_image_bytes=0)
    with pytest.raises(ValidationError):
        config(max_candidate_bytes=0)
    # Decision 315: the byte budgets are profile values; the readers cap what they allocate.
    large = config(max_input_image_bytes=67_108_865, max_total_input_bytes=134_217_730)
    assert large.max_input_image_bytes == 67_108_865
    assert config(max_candidate_bytes=67_108_865).max_candidate_bytes == 67_108_865
    with pytest.raises(ValidationError):
        config(capability_evidence=evidence(canvas_modes=frozenset({CanvasMode.FIXED_SIZE})))
    with pytest.raises(ValidationError):
        config(
            fixed_output_size=ImageSize(width=4, height=3),
            max_output_pixels=11,
        )
    fixed_evidence = evidence(
        mask_transport=MaskTransport.NONE,
        reference_support=ReferenceSupport.NONE,
        max_reference_images=0,
        canvas_modes=frozenset({CanvasMode.FIXED_SIZE}),
        fixed_output_size=ImageSize(width=4, height=3),
        mask_empty_full_partial_tested=False,
        mask_source_canvas_tested=False,
        observed_reference_images=0,
    )
    with pytest.raises(ValidationError, match="another endpoint profile"):
        config(
            capability_evidence=fixed_evidence,
            fixed_output_size=ImageSize(width=5, height=3),
            max_reference_images=0,
        )


def test_constructor_rejects_non_contract_inputs() -> None:
    with pytest.raises(TypeError):
        AsyncOpenAIImagesEditorAdapter(object(), lambda: SECRET)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        AsyncOpenAIImagesEditorAdapter(config(), None)  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_valid_native_mask_reference_request_uses_ordered_memory_tuples() -> None:
    request = edit_request()
    transport = FakeTransport()
    instance = adapter(transport)

    result = await instance.edit(request, route_instruction(request))

    assert result.status is EditorResultStatus.COMPLETED
    assert result.candidate is not None
    assert result.candidate.descriptor.media_type is ImageMediaType.PNG
    assert result.candidate.descriptor.size == request.source.descriptor.size
    assert result.provenance is not None
    assert result.provenance.client_postprocessing == "none"
    call = transport.calls[0]
    assert call["model"] == "reviewed-image-edit-model"
    assert call["output_format"] == "png"
    assert call["size"] == "4x3"
    assert call["timeout_seconds"] == 0.5
    images = call["images"]
    assert isinstance(images, tuple) and len(images) == 2
    assert images[0] == ("000-source.png", request.source.data, "image/png")
    assert images[1][0] == "001-reference.png"
    assert call["mask"] == ("000-native-mask.png", request.native_mask.image.data, "image/png")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("policy", "profile"),
    [
        pytest.param("preserve_bytes", None, id="preserve"),
        pytest.param("upright", None, id="upright"),
        pytest.param(None, "configs/dev.yaml", id="dev"),
        pytest.param(None, "configs/evaluation/r3-gen-8gb.example.yaml", id="gen-8gb"),
        pytest.param(
            None, "configs/evaluation/r3-gen-8gb-correction.example.yaml", id="correction-8gb"
        ),
    ],
)
async def test_multipart_source_orientation_uses_the_binding_policy(
    policy: str | None, profile: str | None
) -> None:
    from test_editor_client import rotated_request

    request = rotated_request(edit_request())
    original = request.source.data
    if profile is not None:
        root = Path(__file__).resolve().parents[2]
        editor = load_runtime_settings(profile, root).settings.editor
        policy = editor.openai_images_routes["sdxl-images-edit"].edit_source_orientation
        assert editor.local_services["sdxl"].edit_source_orientation == policy == "upright"
    assert policy is not None
    settings = config(edit_source_orientation=policy)
    transport = FakeTransport()
    client = adapter(transport, settings=settings)
    result = await client.edit(request, route_instruction(request, settings))

    if policy == "preserve_bytes":
        assert result.reason_codes == ("openai_images_mask_geometry_invalid",)
        assert not transport.calls
        return
    assert result.status is EditorResultStatus.COMPLETED and result.provenance is not None
    record = result.provenance.source_orientation
    assert record is not None
    actual = transport.calls[0]["images"][0][1]
    assert record.original_sha256 == hashlib.sha256(original).hexdigest()
    assert record.sent_sha256 == hashlib.sha256(actual).hexdigest()
    assert record.original_size == (3, 4) and record.displayed_size == (4, 3)
    assert actual != original
    assert request.native_mask is not None
    sent_mask = transport.calls[0]["mask"][1]
    assert sent_mask == request.native_mask.image.data
    with Image.open(io.BytesIO(actual)) as image, Image.open(io.BytesIO(sent_mask)) as mask:
        assert image.size == mask.size == (4, 3) and not image.getexif()


def test_pipeline_sends_third_party_reference_from_its_ordered_original(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import test_correction_pipeline as pipeline_fixtures
    from test_correction_pipeline import (
        NATIVE_ONLY_PRESERVATION,
        CorrectionPipeline,
        pipeline_input,
        technical_report,
        visual_report,
    )

    from image_correction.reference_downscale import ReferenceCap

    # The transport decodes real PNGs. The generic pipeline fixtures use opaque byte strings.
    for label, color in (("SOURCE", "black"), ("CANDIDATE", "red")):
        data = encoded_image("PNG", color=color)
        monkeypatch.setattr(pipeline_fixtures, f"{label}_BYTES", data)
        monkeypatch.setattr(pipeline_fixtures, f"{label}_SHA256", hashlib.sha256(data).hexdigest())
    selected = config(
        capability_evidence=evidence(
            data_boundary="third_party",
            mask_transport=MaskTransport.NONE,
            mask_empty_full_partial_tested=False,
            mask_source_canvas_tested=False,
        ),
        reference_max_pixels=16,
        max_raw_reference_pixels=400,
    )
    work = pipeline_input()
    request = work.edit_request
    assert request is not None and work._edit_reference_plan is None
    ref = image_payload("reference-image", ImageRole.REFERENCE, color="blue", size=(20, 20))
    binding = (
        edit_request()
        .references[0]
        .model_copy(
            update={
                "image": ref,
                "requirement_ids": (request.requirements[0].requirement_id,),
                "edit_ids": (request.edits[0].edit_id,),
                "region_ids": (request.regions[0].region_id,),
            }
        )
    )
    dispatch = request.model_copy(
        update={
            "capabilities": openai_images_capabilities_from_config(selected),
            "references": (binding,),
            "edits": (
                request.edits[0].model_copy(update={"reference_ids": (binding.reference_id,)}),
            ),
        }
    )
    requested_sizes: list[tuple[tuple[int, int], ...]] = []
    original_check = FluxPromptTokenCounter.check_sent

    def check_sent(self: FluxPromptTokenCounter, prompt: str, **kwargs: Any) -> Any:
        requested_sizes.append(tuple(kwargs["sizes"]))
        return original_check(self, prompt, **kwargs)

    monkeypatch.setattr(FluxPromptTokenCounter, "check_sent", check_sent)
    transport = FakeSyncTransport()
    adapter = OpenAIImagesEditorAdapter(
        selected, lambda: SECRET, transport=transport, prompt_token_counter=counter_for(selected)
    )
    try:
        result = CorrectionPipeline(
            editor=adapter,
            compiler=lambda request: route_instruction(request, selected),
            technical_verifier=lambda _request, _result: technical_report(),
            visual_verifier=lambda _request, _result, _technical: visual_report(),
            preservation=NATIVE_ONLY_PRESERVATION,
            reference_cap=ReferenceCap(
                max_pixels=16,
                size_multiple=1,
                max_decode_pixels=400,
                max_aspect_error=0.02,
                size_policy="per_reference",
                long_side=4,
                shrink=True,
            ),
            reference_transfer_at_editor=True,
        ).run(
            work.model_copy(
                update={"edit_request": dispatch, "user_reference_ids": (binding.reference_id,)}
            )
        )
    finally:
        adapter.close()

    assert result.editor_result is not None, result.reason_codes
    assert result.editor_result.status is EditorResultStatus.COMPLETED, (
        result.editor_result.reason_codes
    )
    (call,) = transport.calls
    _, (_, sent, _) = call["images"]  # type: ignore[misc]
    assert requested_sizes == [((4, 3), (4, 4))]
    with Image.open(io.BytesIO(sent)) as opened:
        assert opened.size == (4, 4)
    assert result.editor_result.provenance is not None
    (transfer,) = result.editor_result.provenance.reference_transfers
    assert transfer.original_sha256 == ref.descriptor.sha256
    assert transfer.transfer_sha256 == hashlib.sha256(sent).hexdigest()


@pytest.mark.asyncio
async def test_evidence_bound_instruction_only_fixed_canvas_profile() -> None:
    selected_evidence = evidence(
        model_variant="operator-declared",
        data_boundary="third_party",
        mask_transport=MaskTransport.NONE,
        reference_support=ReferenceSupport.NONE,
        max_reference_images=0,
        canvas_modes=frozenset({CanvasMode.FIXED_SIZE}),
        fixed_output_size=ImageSize(width=4, height=3),
        output_format="jpeg",
        mask_empty_full_partial_tested=False,
        mask_source_canvas_tested=False,
        observed_reference_images=0,
    )
    active_capabilities = capabilities(
        mask_transport=MaskTransport.NONE,
        reference_support=ReferenceSupport.NONE,
        max_reference_images=0,
        canvas_modes=frozenset({CanvasMode.FIXED_SIZE}),
        mask_execution_evidence=None,
    )
    settings = config(
        capability_evidence=selected_evidence,
        output_format="jpeg",
        fixed_output_size=ImageSize(width=4, height=3),
        max_reference_images=0,
    )
    request = request_without_mask_or_references(
        active_capabilities,
        CanvasRequest(mode=CanvasMode.FIXED_SIZE),
    )
    transport = FakeTransport(provider_response(candidate=encoded_image("JPEG", color="red")))
    result = await adapter(transport, settings=settings).edit(
        request,
        route_instruction(request, settings),
    )

    assert result.status is EditorResultStatus.COMPLETED
    assert result.candidate is not None
    assert result.candidate.descriptor.media_type is ImageMediaType.JPEG
    assert transport.calls[0]["mask"] is None
    assert len(transport.calls[0]["images"]) == 1
    assert transport.calls[0]["size"] == "4x3"


@pytest.mark.asyncio
async def test_evidence_bound_explicit_canvas_profile() -> None:
    selected_evidence = evidence(
        model_variant="operator-declared",
        data_boundary="third_party",
        mask_transport=MaskTransport.NONE,
        reference_support=ReferenceSupport.NONE,
        max_reference_images=0,
        canvas_modes=frozenset({CanvasMode.EXPLICIT_SIZE}),
        mask_empty_full_partial_tested=False,
        mask_source_canvas_tested=False,
        observed_reference_images=0,
    )
    active_capabilities = capabilities(
        mask_transport=MaskTransport.NONE,
        reference_support=ReferenceSupport.NONE,
        max_reference_images=0,
        canvas_modes=frozenset({CanvasMode.EXPLICIT_SIZE}),
        mask_execution_evidence=None,
    )
    settings = config(
        capability_evidence=selected_evidence,
        max_reference_images=0,
    )
    request = request_without_mask_or_references(
        active_capabilities,
        CanvasRequest(
            mode=CanvasMode.EXPLICIT_SIZE,
            size=ImageSize(width=4, height=3),
        ),
    )
    result = await adapter(FakeTransport(), settings=settings).edit(
        request,
        route_instruction(request, settings),
    )
    assert result.status is EditorResultStatus.COMPLETED


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("items", "reason"),
    [
        ((), "openai_images_candidate_count_invalid"),
        (
            (
                {"b64_json": base64.b64encode(encoded_image()).decode("ascii"), "url": None},
                {"b64_json": base64.b64encode(encoded_image()).decode("ascii"), "url": None},
            ),
            "openai_images_candidate_count_invalid",
        ),
        (
            ({"b64_json": None, "url": "https://result.invalid/image.png"},),
            "openai_images_url_output_forbidden",
        ),
        (({"b64_json": "not-base64!", "url": None},), "openai_images_base64_output_invalid"),
        (({"b64_json": None, "url": None},), "openai_images_base64_output_required"),
    ],
)
async def test_missing_multiple_url_only_and_malformed_base64_fail(
    items: tuple[dict[str, object], ...],
    reason: str,
) -> None:
    request = edit_request()
    result = await adapter(FakeTransport(provider_response(items=items))).edit(
        request,
        route_instruction(request),
    )
    assert result.status is EditorResultStatus.FAILED
    assert result.reason_codes == (reason,)
    assert result.candidate is None


@pytest.mark.asyncio
async def test_non_mapping_typed_response_and_unmeasurable_response_paths() -> None:
    request = edit_request()
    candidate = encoded_image("PNG", color="red")

    class TypedResponse:
        def __init__(self) -> None:
            self.data = [
                SimpleNamespace(
                    b64_json=base64.b64encode(candidate).decode("ascii"),
                    url=None,
                )
            ]

        def model_dump_json(self) -> str:
            return '{"data":[{"b64_json":"bounded","url":null}]}'

    completed = await adapter(FakeTransport(TypedResponse())).edit(
        request,
        route_instruction(request),
    )
    assert completed.status is EditorResultStatus.COMPLETED

    malformed = SimpleNamespace(data=[SimpleNamespace(b64_json={object()}, url=None)])
    rejected = await adapter(FakeTransport(malformed)).edit(
        request,
        route_instruction(request),
    )
    assert rejected.reason_codes == ("openai_images_response_invalid",)

    unbounded = SimpleNamespace(data=(item for item in ()))
    rejected = await adapter(FakeTransport(unbounded)).edit(
        request,
        route_instruction(request),
    )
    assert rejected.reason_codes == ("openai_images_response_invalid",)


@pytest.mark.asyncio
async def test_oversized_response_and_candidate_fail_with_distinct_reasons() -> None:
    request = edit_request()
    oversized_response = provider_response(padding="x" * 5_000)
    result = await adapter(FakeTransport(oversized_response)).edit(
        request,
        route_instruction(request),
    )
    assert result.reason_codes == ("openai_images_response_too_large",)

    candidate = encoded_image("PNG", color="red")
    settings = config(max_candidate_bytes=len(candidate) - 1)
    instance = adapter(
        FakeTransport(provider_response(candidate=candidate)),
        settings=settings,
    )
    result = await instance.edit(
        request,
        route_instruction(request),
    )
    assert result.reason_codes == ("openai_images_candidate_too_large",)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("candidate", "reason"),
    [
        (encoded_image("JPEG", color="red"), "openai_images_output_format_mismatch"),
        (
            encoded_image("PNG", color="red", size=(5, 3)),
            "openai_images_output_geometry_mismatch",
        ),
        (b"not-an-image", "openai_images_candidate_invalid"),
    ],
)
async def test_wrong_media_geometry_and_corrupt_candidate_fail(
    candidate: bytes,
    reason: str,
) -> None:
    request = edit_request()
    result = await adapter(FakeTransport(provider_response(candidate=candidate))).edit(
        request,
        route_instruction(request),
    )
    assert result.reason_codes == (reason,)


@pytest.mark.asyncio
async def test_provider_model_and_capability_identity_mismatch_stop_before_transport() -> None:
    request = edit_request()
    transport = FakeTransport()
    instance = adapter(transport)
    cases = (
        (
            request.model_copy(
                update={
                    "capabilities": request.capabilities.model_copy(
                        update={"provider_id": "another-provider"}
                    )
                }
            ),
            "openai_images_provider_mismatch",
        ),
        (
            request.model_copy(
                update={
                    "capabilities": request.capabilities.model_copy(
                        update={"model_id": "another-model"}
                    )
                }
            ),
            "openai_images_model_mismatch",
        ),
        (
            request.model_copy(
                update={
                    "capabilities": request.capabilities.model_copy(
                        update={"capability_id": "another-capability"}
                    )
                }
            ),
            "openai_images_capability_mismatch",
        ),
    )
    for invalid, reason in cases:
        result = await instance.edit(invalid, route_instruction(request))
        assert result.status is EditorResultStatus.UNSUPPORTED
        assert result.reason_codes == (reason,)
    assert not transport.calls


@pytest.mark.asyncio
async def test_unsupported_profiles_stop_before_transport() -> None:
    request = edit_request()
    transport = FakeTransport()
    instance = adapter(transport)
    second_reference = request.references[0].model_copy(update={"reference_id": "reference-2"})
    cases = (
        (
            request.model_copy(
                update={"selected_mask_transport": MaskTransport.NONE, "native_mask": None}
            ),
            "openai_images_mask_profile_mismatch",
        ),
        (
            request.model_copy(update={"native_mask": None}),
            "openai_images_native_mask_required",
        ),
        (
            request.model_copy(update={"references": (*request.references, second_reference)}),
            "openai_images_reference_limit_exceeded",
        ),
        (
            request.model_copy(
                update={
                    "canvas": CanvasRequest(
                        mode=CanvasMode.EXPLICIT_SIZE,
                        size=ImageSize(width=4, height=3),
                    )
                }
            ),
            "openai_images_canvas_unsupported",
        ),
        (request.model_copy(update={"seed": 7}), "openai_images_seed_not_allowed"),
        (
            request.model_copy(update={"preservation_mode": PreservationMode.PIXEL_EXACT}),
            "openai_images_pixel_exact_unsupported",
        ),
    )
    for invalid, reason in cases:
        result = await instance.edit(invalid, route_instruction(request))
        assert result.status is EditorResultStatus.UNSUPPORTED
        assert result.reason_codes == (reason,)
    assert not transport.calls


def test_evidence_binds_the_capacity_rejection_to_the_concurrency_mode() -> None:
    """Independent QA (WP12-B2b): the evidence model itself, not only the driver.

    Capacity-one evidence needs an observed 429; overlap evidence must not claim one.
    A capacity-one endpoint advertises one request and no concurrency evidence.
    """

    capacity_one = evidence(
        concurrency_mode=ConcurrencyMode.CAPACITY_ONE,
        observed_concurrent_requests=1,
        capacity_rejection_observed=True,
    )
    assert capacity_one.capacity_rejection_observed is True
    advertised = openai_images_capabilities_from_config(
        config(capability_evidence=capacity_one, max_concurrent_requests=1)
    )
    assert advertised.concurrency_mode is ConcurrencyMode.CAPACITY_ONE
    assert advertised.max_concurrent_requests == 1
    assert advertised.concurrency_evidence is None
    overlap = openai_images_capabilities_from_config(config())
    assert overlap.concurrency_evidence is not None
    assert overlap.concurrency_evidence.observed_concurrent_requests == 2
    for overrides in (
        {
            "concurrency_mode": ConcurrencyMode.CAPACITY_ONE,
            "observed_concurrent_requests": 1,
            "capacity_rejection_observed": False,
        },
        {
            "concurrency_mode": ConcurrencyMode.CAPACITY_ONE,
            "observed_concurrent_requests": 2,
            "capacity_rejection_observed": True,
        },
        {"capacity_rejection_observed": True},
    ):
        with pytest.raises(ValidationError):
            evidence(**overrides)


@pytest.mark.asyncio
async def test_reference_above_the_client_cap_is_refused_before_transport() -> None:
    """Independent QA (WP12-B2b): the adapter's own cap check, not only the pipeline's.

    The pipeline downscales first, so the pipeline tests never reach this refusal. The
    4x3 reference (12 pixels) is refused under an 11-pixel cap and sent under a 12-pixel one.
    A reference above the cap means the pipeline skipped its downscale, so it is a failure.
    """

    request = edit_request()
    transport = FakeTransport()
    refused = await adapter(
        transport, settings=config(reference_max_pixels=11, max_raw_reference_pixels=100)
    ).edit(request, route_instruction(request))
    assert refused.status is EditorResultStatus.FAILED
    assert refused.reason_codes == ("openai_images_reference_too_large",)
    assert not transport.calls

    await adapter(
        transport, settings=config(reference_max_pixels=12, max_raw_reference_pixels=12)
    ).edit(request, route_instruction(request))
    assert len(transport.calls) == 1


def test_raw_reference_ceiling_is_split_from_the_downscale_target() -> None:
    """Decision 63: the raw ceiling exists exactly with a cap and is at least the cap.

    Decision 315: the profile chooses how large a raw reference it decodes, so the former 64 MP
    source bound is gone.
    """

    split = config(reference_max_pixels=12, max_raw_reference_pixels=100)
    assert (split.reference_max_pixels, split.max_raw_reference_pixels) == (12, 100)
    large = config(reference_max_pixels=12, max_raw_reference_pixels=67_108_865)
    assert large.max_raw_reference_pixels == 67_108_865
    for invalid in (
        {"reference_max_pixels": 12, "max_raw_reference_pixels": None},
        {"reference_max_pixels": None, "max_raw_reference_pixels": 100},
        {"reference_max_pixels": 12, "max_raw_reference_pixels": 11},
        {"reference_max_pixels": 12, "max_raw_reference_pixels": 0},
        # The downscale target never exceeds what the route may send.
        {"reference_max_pixels": 101, "max_raw_reference_pixels": 200},
        # Decision 447: the size policy exists exactly with the cap and is a known value.
        {
            "reference_max_pixels": 12,
            "max_raw_reference_pixels": 100,
            "reference_size_policy": None,
        },
        {
            "reference_max_pixels": None,
            "max_raw_reference_pixels": None,
            "reference_size_policy": "one_size",
        },
        {
            "reference_max_pixels": 12,
            "max_raw_reference_pixels": 100,
            "reference_size_policy": "uniform",
        },
    ):
        with pytest.raises(ValidationError):
            config(**invalid)
    for per_reference in (
        config(
            reference_max_pixels=12,
            max_raw_reference_pixels=100,
            reference_size_policy="per_reference",
        ),
    ):
        assert per_reference.reference_size_policy == "per_reference"
    for missing in ("reference_max_pixels", "max_raw_reference_pixels", "reference_size_policy"):
        values = config().model_dump(mode="python")
        del values[missing]
        with pytest.raises(ValidationError):
            OpenAIImagesEditConfig.model_validate(values)


@pytest.mark.asyncio
async def test_external_flux_prompt_token_guard_refuses_before_transport() -> None:
    """Decision 64: count the exact sent prompt; over the limit or unset fails closed."""

    from image_correction.flux_reference_prompt import compile_flux_reference_instruction

    request = edit_request()
    prompt = route_instruction(request)
    settings = config()
    assert settings.requires_prompt_token_guard
    # R3-A1: the bound instruction is the projection actually sent and counted, not
    # the reviewed V06 instruction.
    assert settings.prompt_projection == "flux_reference_compact_v2"
    assert prompt.text == compile_flux_reference_instruction(request)
    words = len(prompt.text.split())
    assert words != len(compile_edit_instruction(request).text.split())
    transport = FakeTransport()
    # Exactly at the limit (words plus the fake chat wrapper) passes.
    at_limit = AsyncOpenAIImagesEditorAdapter(
        config(
            capability_evidence=evidence(prompt_contract=fake_contract(words + 2)),
            prompt_contract=fake_contract(words + 2),
        ),
        lambda: SECRET,
        transport=transport,
        prompt_token_counter=fake_counter(limit=words + 2),
    )
    assert (await at_limit.edit(request, prompt)).status is EditorResultStatus.COMPLETED
    assert len(transport.calls) == 1
    over = AsyncOpenAIImagesEditorAdapter(
        config(
            capability_evidence=evidence(prompt_contract=fake_contract(words + 1)),
            prompt_contract=fake_contract(words + 1),
        ),
        lambda: SECRET,
        transport=transport,
        prompt_token_counter=fake_counter(limit=words + 1),
    )
    refused = await over.edit(request, prompt)
    assert refused.status is EditorResultStatus.UNSUPPORTED
    assert refused.reason_codes == ("openai_images_prompt_too_long",)
    assert len(transport.calls) == 1

    class BrokenTokenizer:
        def apply_chat_template(self, *_args: object, **_kwargs: object) -> str:
            raise ValueError("synthetic tokenizer failure")

        def __call__(self, *_args: object, **_kwargs: object) -> dict[str, list[int]]:
            return {"input_ids": []}

    broken = AsyncOpenAIImagesEditorAdapter(
        settings,
        lambda: SECRET,
        transport=transport,
        prompt_token_counter=FluxPromptTokenCounter(
            model_variant="flux2-klein-4b",
            manifest_sha256=settings.prompt_contract.tokenizer.manifest_sha256,
            tokenizer=BrokenTokenizer(),
            # The counter's limit is required (no source default): the contract's own budget.
            limit=settings.prompt_contract.max_prompt_tokens,
        ),
    )
    failed = await broken.edit(request, prompt)
    assert failed.reason_codes == ("openai_images_prompt_tokenizer_setup_required",)
    assert failed.status is EditorResultStatus.FAILED
    assert len(transport.calls) == 1
    # The route cannot be built without its counter, with a foreign one, or with a
    # counter it does not need.
    with pytest.raises(images_module.PromptCounterSetupError):
        AsyncOpenAIImagesEditorAdapter(settings, lambda: SECRET, transport=transport)
    with pytest.raises(images_module.PromptCounterSetupError):
        AsyncOpenAIImagesEditorAdapter(
            settings,
            lambda: SECRET,
            transport=transport,
            prompt_token_counter=fake_counter("flux2-klein-9b"),
        )
    with pytest.raises(images_module.PromptCounterSetupError):
        OpenAIImagesEditorAdapter(
            settings,
            lambda: SECRET,
            transport=transport,
            prompt_token_counter=object(),  # type: ignore[arg-type]
        )
    # The managed listener no longer exempts the correction client from exact counting.
    relabelled = config(
        runtime_id="editor-serve",
        capability_evidence=evidence(runtime_id="editor-serve"),
    )
    assert relabelled.requires_prompt_token_guard
    with pytest.raises(images_module.PromptCounterSetupError):
        AsyncOpenAIImagesEditorAdapter(relabelled, lambda: SECRET, transport=transport)
    with pytest.raises(ValueError, match=r"only a self-hosted FLUX\.2 Klein editor-serve route"):
        config(served_by_managed_flux_listener=True)
    managed = config(
        runtime_id="editor-serve",
        capability_evidence=evidence(runtime_id="editor-serve"),
        served_by_managed_flux_listener=True,
    )
    assert managed.requires_prompt_token_guard
    with pytest.raises(images_module.PromptCounterSetupError):
        AsyncOpenAIImagesEditorAdapter(managed, lambda: SECRET, transport=transport)
    managed_adapter = AsyncOpenAIImagesEditorAdapter(
        managed, lambda: SECRET, transport=transport, prompt_token_counter=fake_counter()
    )
    assert (await managed_adapter.edit(request, prompt)).status is EditorResultStatus.COMPLETED


@pytest.mark.asyncio
async def test_compact_flux_check_b_refuses_before_network_dispatch() -> None:
    payload = edit_request().model_dump(mode="python")
    payload["references"] = ()
    payload["edits"][0]["reference_ids"] = ()
    payload["capabilities"] = capabilities(
        reference_support=ReferenceSupport.NONE, max_reference_images=0
    )
    request = EditorRequest.model_validate(payload)
    instruction = compile_flux_correction_edit_instruction(request)
    selected = evidence(
        reference_support=ReferenceSupport.NONE,
        max_reference_images=0,
        observed_reference_images=0,
        prompt_contract=fake_contract(12),
    )
    settings = config(
        capability_evidence=selected,
        max_reference_images=0,
        prompt_contract=fake_contract(12),
    )
    transport = FakeTransport()
    adapter_instance = AsyncOpenAIImagesEditorAdapter(
        settings,
        lambda: SECRET,
        transport=transport,
        prompt_token_counter=fake_counter(limit=12),
    )
    result = await adapter_instance.edit(request, instruction)
    assert result.status is EditorResultStatus.UNSUPPORTED
    assert result.reason_codes == ("openai_images_prompt_too_long",)
    assert transport.calls == []


def test_flux_listener_capability_identity_mismatch_is_rejected() -> None:
    listener = evidence(prompt_contract=fake_contract(384))
    with pytest.raises(ValidationError, match="prompt contract differs from listener capability"):
        config(capability_evidence=listener, prompt_contract=fake_contract(383))
    historical = evidence(
        evidence_revision="openai_images_edit_probe_v4",
        prompt_projection=None,
        prompt_contract=None,
    )
    with pytest.raises(ValidationError, match="prompt contract differs from listener capability"):
        config(
            capability_evidence=historical,
            prompt_contract=fake_contract(),
            prompt_projection="flux_reference_compact_v2",
        )


@pytest.mark.asyncio
async def test_visual_guide_and_input_bounds_fail_before_transport() -> None:
    request = edit_request()
    transport = FakeTransport()
    guide_request = request.model_copy(update={"region_guide": object()})
    result = await adapter(transport).edit(guide_request, route_instruction(request))
    assert result.reason_codes == ("openai_images_visual_guide_unsupported",)

    per_image_settings = config(max_input_image_bytes=len(request.source.data) - 1)
    result = await adapter(transport, settings=per_image_settings).edit(
        request,
        route_instruction(request),
    )
    assert result.reason_codes == ("openai_images_input_too_large",)

    input_images = [request.source, request.references[0].image, request.native_mask.image]
    max_input_size = max(len(image.data) for image in input_images)
    total_size = sum(len(image.data) for image in input_images)
    total_settings = config(
        max_input_image_bytes=max_input_size,
        max_total_input_bytes=total_size - 1,
    )
    result = await adapter(transport, settings=total_settings).edit(
        request,
        route_instruction(request),
    )
    assert result.reason_codes == ("openai_images_input_too_large",)
    assert not transport.calls


@pytest.mark.asyncio
async def test_mask_format_geometry_and_output_pixel_bounds_fail_before_transport() -> None:
    request = edit_request()
    transport = FakeTransport()
    jpeg_mask = image_payload(
        "jpeg-mask",
        ImageRole.NATIVE_MASK,
        color="white",
        image_format="JPEG",
    )
    wrong_format = request.model_copy(
        update={"native_mask": request.native_mask.model_copy(update={"image": jpeg_mask})}
    )
    result = await adapter(transport).edit(wrong_format, route_instruction(wrong_format))
    assert result.reason_codes == ("openai_images_mask_format_unsupported",)

    wide_mask = image_payload(
        "wide-mask",
        ImageRole.NATIVE_MASK,
        color="white",
        size=(5, 3),
    )
    wrong_geometry = request.model_copy(
        update={"native_mask": request.native_mask.model_copy(update={"image": wide_mask})}
    )
    result = await adapter(transport).edit(
        wrong_geometry,
        route_instruction(wrong_geometry),
    )
    assert result.reason_codes == ("openai_images_mask_geometry_invalid",)

    pixel_settings = config(max_output_pixels=11)
    result = await adapter(transport, settings=pixel_settings).edit(
        request,
        route_instruction(request),
    )
    assert result.reason_codes == ("openai_images_canvas_unsupported",)
    assert not transport.calls


@pytest.mark.asyncio
async def test_invalid_instruction_and_input_bytes_fail_before_transport() -> None:
    request = edit_request()
    transport = FakeTransport()
    instance = adapter(transport)
    instruction = route_instruction(request)
    wrong_instruction = replace(instruction, text=f"{instruction.text}\ninvented change")
    result = await instance.edit(request, wrong_instruction)
    assert result.reason_codes == ("openai_images_instruction_invalid",)
    # R3-A1: the reviewed V06 instruction is not this route's projection, so it is
    # refused rather than projected again by the adapter.
    result = await instance.edit(request, compile_edit_instruction(request))
    assert result.reason_codes == ("openai_images_instruction_invalid",)

    corrupt_source = request.source.model_copy(update={"data": b"not-an-image"})
    corrupt_request = request.model_copy(update={"source": corrupt_source})
    result = await instance.edit(corrupt_request, instruction)
    assert result.reason_codes == ("openai_images_input_invalid",)
    assert not transport.calls


@pytest.mark.asyncio
async def test_provider_exception_and_timeout_are_redacted_and_not_retried() -> None:
    request = edit_request()
    failed_transport = FakeTransport(failure=RuntimeError(SECRET))
    failed = adapter(failed_transport)
    result = await failed.edit(request, route_instruction(request))
    assert result.reason_codes == ("openai_images_request_failed",)
    assert SECRET not in repr(result) and SECRET not in repr(failed)
    assert len(failed_transport.calls) == 1

    timeout_transport = FakeTransport(failure=TimeoutError(SECRET))
    timed = adapter(timeout_transport)
    result = await timed.edit(request, route_instruction(request))
    assert result.status is EditorResultStatus.TIMED_OUT
    assert result.reason_codes == ("openai_images_timeout_ambiguous",)
    assert SECRET not in repr(result)
    assert len(timeout_transport.calls) == 1


@pytest.mark.asyncio
async def test_two_requests_overlap_and_concurrency_bound_is_enforced() -> None:
    request = edit_request()
    transport = FakeTransport(delay=0.05)
    # The 0.5 s default bound is not the subject here and starves under GIL contention.
    instance = adapter(transport, settings=config(request_timeout_seconds=30.0))

    results = await asyncio.gather(
        *(instance.edit(request, route_instruction(request)) for _ in range(4))
    )

    assert sum(result.status is EditorResultStatus.COMPLETED for result in results) == 2
    assert sum(result.reason_codes == ("openai_images_overloaded",) for result in results) == 2
    assert transport.peak_active == 2
    assert len(transport.calls) == 2


@pytest.mark.asyncio
async def test_cancellation_releases_capacity_and_close_is_idempotent() -> None:
    request = edit_request()
    transport = FakeTransport(delay=0.2)
    instance = adapter(transport)
    task = asyncio.create_task(instance.edit(request, route_instruction(request)))
    await asyncio.sleep(0.02)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    transport.delay = 0.0
    assert (
        await instance.edit(request, route_instruction(request))
    ).status is EditorResultStatus.COMPLETED
    await instance.close()
    await instance.close()
    assert transport.closed == 1
    closed_result = await instance.edit(request, route_instruction(request))
    assert closed_result.reason_codes == ("openai_images_client_closed",)


@pytest.mark.asyncio
async def test_cancelled_close_continues_one_shared_transport_shutdown() -> None:
    started = asyncio.Event()
    release = asyncio.Event()

    class SlowCloseTransport(FakeTransport):
        async def close(self) -> None:
            started.set()
            await release.wait()
            self.closed += 1

    transport = SlowCloseTransport()
    instance = adapter(transport)
    closing = asyncio.create_task(instance.close())
    await started.wait()
    closing.cancel()
    with pytest.raises(asyncio.CancelledError):
        await closing
    release.set()
    await instance.close()
    assert transport.closed == 1


@pytest.mark.asyncio
async def test_async_close_redacts_failure_and_retries_cleanup() -> None:
    class FlakyCloseTransport(FakeTransport):
        def __init__(self) -> None:
            super().__init__()
            self.close_attempts = 0

        async def close(self) -> None:
            self.close_attempts += 1
            if self.close_attempts == 1:
                raise RuntimeError(SECRET)
            self.closed += 1

    transport = FlakyCloseTransport()
    instance = adapter(transport)
    with pytest.raises(OpenAIImagesLifecycleError) as caught:
        await instance.close()
    assert caught.value.code == "openai_images_close_failed"
    assert caught.value.__cause__ is None
    assert SECRET not in "".join(traceback.format_exception(caught.value))

    await instance.close()
    assert transport.close_attempts == 2
    assert transport.closed == 1


@pytest.mark.asyncio
async def test_close_waits_for_active_requests_and_rejects_queued_request() -> None:
    request = edit_request()
    transport = FakeTransport(delay=0.05)
    instance = adapter(transport, settings=config(request_timeout_seconds=30.0))
    active = [
        asyncio.create_task(instance.edit(request, route_instruction(request))) for _ in range(2)
    ]
    await asyncio.sleep(0.01)
    overloaded = await instance.edit(request, route_instruction(request))
    closing = asyncio.create_task(instance.close())

    active_results = await asyncio.gather(*active)
    assert all(result.status is EditorResultStatus.COMPLETED for result in active_results)
    assert overloaded.reason_codes == ("openai_images_overloaded",)
    await closing
    assert transport.closed == 1


@pytest.mark.asyncio
async def test_async_context_manager_closes_transport_and_rejects_wrong_types() -> None:
    request = edit_request()
    transport = FakeTransport()
    async with adapter(transport) as instance:
        assert (
            await instance.edit(request, route_instruction(request))
        ).status is EditorResultStatus.COMPLETED
        with pytest.raises(TypeError):
            await instance.edit(  # type: ignore[arg-type]
                object(), route_instruction(request)
            )
        rejected = await instance.edit(request, object())  # type: ignore[arg-type]
        assert rejected.reason_codes == ("openai_images_instruction_invalid",)
    assert transport.closed == 1


@pytest.mark.asyncio
async def test_official_transport_uses_exact_allowlisted_fields_and_closes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    instances: list[Any] = []
    calls: list[dict[str, Any]] = []
    credential_reads = 0

    class Images:
        def __init__(self, owner: Any) -> None:
            self.owner = owner

        async def edit(self, **kwargs: Any) -> object:
            calls.append(kwargs)
            assert self.owner.arguments["api_key"] == SECRET
            return provider_response()

    class FakeAsyncOpenAI:
        def __init__(self, **kwargs: Any) -> None:
            self.arguments = kwargs
            self.images = Images(self)
            self.closed = False
            instances.append(self)

        async def close(self) -> None:
            self.closed = True

    def credential() -> str:
        nonlocal credential_reads
        credential_reads += 1
        return SECRET

    monkeypatch.setattr(openai, "AsyncOpenAI", FakeAsyncOpenAI)
    monkeypatch.setattr(
        openai,
        "DefaultAsyncHttpxClient",
        lambda **kwargs: SimpleNamespace(arguments=kwargs),
    )
    transport = images_module._OfficialAsyncImagesEditTransport(
        config(transport_retries=2), credential
    )
    image = ("000-source.png", encoded_image(), "image/png")
    mask = ("000-native-mask.png", encoded_image(color="white"), "image/png")
    assert credential_reads == 1
    await transport.edit_image(
        images=(image,),
        prompt="bounded unit-test prompt",
        mask=mask,
        model="reviewed-image-edit-model",
        output_format="png",
        size="4x3",
        timeout_seconds=0.5,
        extension_fields={},
    )
    released_images = [image]
    await transport.edit_image(
        images=released_images,
        prompt="instruction-only prompt",
        mask=None,
        model="reviewed-image-edit-model",
        output_format="png",
        size="4x3",
        timeout_seconds=0.5,
        extension_fields={"seed": 7},
    )
    assert calls[1]["image"] is released_images
    for rejected in ({"strength": 1}, {"seed": "7"}, {"seed": True}):
        with pytest.raises(ValueError, match="extension field"):
            await transport.edit_image(
                images=(image,),
                prompt="rejected extension",
                mask=None,
                model="reviewed-image-edit-model",
                output_format="png",
                size="4x3",
                timeout_seconds=0.5,
                extension_fields=rejected,
            )
    await transport.close()

    assert credential_reads == 1
    # The configured retry count reaches the SDK's documented ``max_retries``.
    assert instances[0].arguments["max_retries"] == 2
    assert instances[0].arguments["http_client"].arguments == {
        "follow_redirects": False,
        "trust_env": False,
        # Default trust store; a configured CA bundle passes a verifying context.
        "verify": True,
    }
    assert calls == [
        {
            "image": [image],
            "prompt": "bounded unit-test prompt",
            "model": "reviewed-image-edit-model",
            "n": 1,
            "output_format": "png",
            "response_format": "b64_json",
            "size": "4x3",
            "stream": False,
            "timeout": 0.5,
            "mask": mask,
        },
        {
            "image": [image],
            "prompt": "instruction-only prompt",
            "model": "reviewed-image-edit-model",
            "n": 1,
            "output_format": "png",
            "response_format": "b64_json",
            "size": "4x3",
            "stream": False,
            "timeout": 0.5,
            "extra_body": {"seed": 7},
        },
    ]
    assert "extra_body" not in calls[0]
    assert all("extra_query" not in call for call in calls)
    assert "mask" not in calls[1]
    assert instances[0].closed


def test_official_async_images_transport_redacts_eager_credential_load_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in FORBIDDEN_AMBIENT_OPENAI_VARIABLES:
        monkeypatch.delenv(name, raising=False)

    def credential() -> str:
        raise RuntimeError(SECRET)

    with pytest.raises(ValueError, match="could not load") as caught:
        images_module._OfficialAsyncImagesEditTransport(config(), credential)
    assert caught.value.__cause__ is None
    assert SECRET not in "".join(traceback.format_exception(caught.value))


@pytest.mark.asyncio
async def test_async_deadline_and_overload_cover_transport_and_preflight_order() -> None:
    request = edit_request()
    instruction = route_instruction(request)
    slow_transport = FakeTransport(delay=0.2)
    slow = adapter(
        slow_transport,
        settings=config(request_timeout_seconds=0.02),
    )
    timed = await slow.edit(request, instruction)
    assert timed.status is EditorResultStatus.TIMED_OUT
    assert timed.reason_codes == ("openai_images_timeout_ambiguous",)

    # Both admitted edits wait in the transport until the overload probe has run, so the check
    # depends on neither a timer nor the transport bound: with 6 busy threads competing for the
    # GIL, 12 of 200 overlapped edits hit the old 0.5 s bound on a 0.05 s fake transport.
    overlap_transport = GatedTransport()
    overlap = adapter(overlap_transport, settings=config(request_timeout_seconds=30.0))
    active = tuple(asyncio.create_task(overlap.edit(request, instruction)) for _ in range(2))
    deadline = time.monotonic() + 10.0
    while len(overlap_transport.calls) < 2 and time.monotonic() < deadline:
        await asyncio.sleep(0.005)
    assert len(overlap_transport.calls) == 2
    invalid = replace(instruction, text="x" * 16_385)
    overloaded = await overlap.edit(request, invalid)
    assert overloaded.reason_codes == ("openai_images_overloaded",)
    overlap_transport.release.set()
    assert all(
        result.status is EditorResultStatus.COMPLETED for result in await asyncio.gather(*active)
    )
    await slow.close()
    await overlap.close()


@pytest.mark.asyncio
async def test_async_deadline_returns_while_cancel_suppressing_edit_remains_owned() -> None:
    class StubbornTransport(FakeTransport):
        async def edit_image(self, **kwargs: Any) -> object:
            self.calls.append(kwargs)
            try:
                await asyncio.sleep(1.0)
            except asyncio.CancelledError:
                await asyncio.sleep(0.12)
            return provider_response()

    request = edit_request()
    instruction = route_instruction(request)
    transport = StubbornTransport()
    instance = adapter(transport, settings=config(request_timeout_seconds=0.02))
    started = time.monotonic()
    results = await asyncio.gather(
        instance.edit(request, instruction),
        instance.edit(request, instruction),
    )
    assert all(result.status is EditorResultStatus.TIMED_OUT for result in results)
    assert time.monotonic() - started < 0.1
    overloaded = await instance.edit(request, instruction)
    assert overloaded.reason_codes == ("openai_images_overloaded",)

    closing = asyncio.create_task(instance.close())
    await asyncio.sleep(0.02)
    assert not closing.done()
    await closing
    assert transport.closed == 1


@pytest.mark.asyncio
async def test_cancelled_async_image_preflight_remains_owned_until_worker_exits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = edit_request()
    instruction = route_instruction(request)
    started = threading.Event()
    release = threading.Event()
    transport = FakeTransport()
    instance = adapter(transport)
    original = instance._prepare_request

    def blocking_preflight(
        active_request: EditorRequest,
        active_instruction: Any,
    ) -> object:
        started.set()
        assert release.wait(timeout=1.0)
        return original(active_request, active_instruction)

    monkeypatch.setattr(instance, "_prepare_request", blocking_preflight)
    active = asyncio.create_task(instance.edit(request, instruction))
    deadline = time.monotonic() + 1.0
    while not started.is_set() and time.monotonic() < deadline:
        await asyncio.sleep(0.005)
    assert started.is_set()
    active.cancel()
    with pytest.raises(asyncio.CancelledError):
        await active

    closing = asyncio.create_task(instance.close())
    await asyncio.sleep(0.02)
    assert not closing.done()
    release.set()
    await closing
    assert not transport.calls
    assert transport.closed == 1


def test_synchronous_editor_threads_overlap_and_enforce_bound() -> None:
    request = edit_request()
    instruction = route_instruction(request)
    transport = FakeSyncTransport(delay=0.05)
    instance = OpenAIImagesEditorAdapter(
        config(), lambda: SECRET, transport=transport, prompt_token_counter=fake_counter()
    )

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: instance(request, instruction), range(4)))

    assert sum(result.status is EditorResultStatus.COMPLETED for result in results) == 2
    assert sum(result.reason_codes == ("openai_images_overloaded",) for result in results) == 2
    assert transport.peak_active == 2
    with instance:
        assert instance.edit(request, instruction).status is EditorResultStatus.COMPLETED
    assert transport.closed == 1
    assert instance.edit(request, instruction).reason_codes == ("openai_images_client_closed",)


def test_synchronous_overload_precedes_rejected_image_preflight() -> None:
    request = edit_request()
    instruction = route_instruction(request)
    transport = FakeSyncTransport(delay=0.1)
    instance = OpenAIImagesEditorAdapter(
        config(), lambda: SECRET, transport=transport, prompt_token_counter=fake_counter()
    )
    with ThreadPoolExecutor(max_workers=2) as pool:
        active = tuple(pool.submit(instance.edit, request, instruction) for _ in range(2))
        deadline = time.monotonic() + 1.0
        while transport.active != 2 and time.monotonic() < deadline:
            time.sleep(0.005)
        assert transport.active == 2
        invalid = replace(instruction, text="x" * 16_385)
        overloaded = instance.edit(request, invalid)
        assert overloaded.reason_codes == ("openai_images_overloaded",)
        assert all(
            call.result(timeout=1.0).status is EditorResultStatus.COMPLETED for call in active
        )
    instance.close()


def test_synchronous_editor_redacts_provider_failures_without_retry() -> None:
    request = edit_request()
    transport = FakeSyncTransport(failure=RuntimeError(SECRET))
    instance = OpenAIImagesEditorAdapter(
        config(), lambda: SECRET, transport=transport, prompt_token_counter=fake_counter()
    )
    result = instance.edit(request, route_instruction(request))
    assert result.reason_codes == ("openai_images_request_failed",)
    assert SECRET not in repr(result) and SECRET not in repr(instance)
    assert len(transport.calls) == 1


def test_sync_close_waits_until_candidate_validation_finishes() -> None:
    request = edit_request()
    instruction = route_instruction(request)
    parse_started = threading.Event()
    release_parse = threading.Event()
    payload = provider_response()

    class BlockingResponse:
        data = payload["data"]

        def model_dump_json(self) -> str:
            parse_started.set()
            assert release_parse.wait(timeout=2.0)
            return json.dumps(payload)

    class Transport(FakeSyncTransport):
        def edit_image(self, **kwargs: Any) -> object:
            self.calls.append(kwargs)
            return BlockingResponse()

    transport = Transport()
    instance = OpenAIImagesEditorAdapter(
        config(), lambda: SECRET, transport=transport, prompt_token_counter=fake_counter()
    )
    with ThreadPoolExecutor(max_workers=2) as pool:
        edit = pool.submit(instance.edit, request, instruction)
        assert parse_started.wait(timeout=1.0)
        closing = pool.submit(instance.close)
        time.sleep(0.02)
        assert not closing.done()
        release_parse.set()
        assert edit.result(timeout=1.0).status is EditorResultStatus.COMPLETED
        closing.result(timeout=1.0)
    assert transport.closed == 1


def test_sync_close_redacts_failure_and_retries_cleanup() -> None:
    class FlakyCloseTransport(FakeSyncTransport):
        def __init__(self) -> None:
            super().__init__()
            self.close_attempts = 0

        def close(self) -> None:
            self.close_attempts += 1
            if self.close_attempts == 1:
                raise RuntimeError(SECRET)
            self.closed += 1

    transport = FlakyCloseTransport()
    instance = OpenAIImagesEditorAdapter(
        config(), lambda: SECRET, transport=transport, prompt_token_counter=fake_counter()
    )
    with pytest.raises(OpenAIImagesLifecycleError) as caught:
        instance.close()
    assert caught.value.code == "openai_images_close_failed"
    assert caught.value.__cause__ is None
    assert SECRET not in "".join(traceback.format_exception(caught.value))

    instance.close()
    assert transport.close_attempts == 2
    assert transport.closed == 1


@pytest.mark.parametrize("credential", [None, "", 123, "bad\ncredential"])
def test_sync_credential_callback_fails_closed(credential: object) -> None:
    with pytest.raises(ValueError, match="invalid credential"):
        images_module._validated_credential(credential)


@pytest.mark.asyncio
async def test_prompt_bound_fails_before_transport() -> None:
    request = edit_request()
    transport = FakeTransport()
    # R3-A1: the adapter recompiles the bound instruction, so the bound is exercised
    # with the real compiled text, one character over the configured maximum.
    instruction = route_instruction(request)
    settings = config(max_prompt_characters=len(instruction.text) - 1)
    result = await adapter(transport, settings=settings).edit(
        request,
        instruction,
    )
    assert result.status is EditorResultStatus.FAILED
    assert result.reason_codes == ("openai_images_prompt_too_large",)
    assert not transport.calls


@pytest.mark.parametrize("released", [False, True])
def test_official_synchronous_images_transport_forbids_extensions_and_redirects(
    monkeypatch: pytest.MonkeyPatch,
    released: bool,
) -> None:
    calls: list[dict[str, Any]] = []
    instances: list[Any] = []

    class Images:
        def __init__(self, owner: Any) -> None:
            self.owner = owner

        def edit(self, **kwargs: Any) -> object:
            assert self.owner.arguments["api_key"] == SECRET
            calls.append(kwargs)
            return provider_response()

    class FakeOpenAI:
        def __init__(self, **kwargs: Any) -> None:
            self.arguments = kwargs
            self.images = Images(self)
            self.closed = False
            instances.append(self)

        def close(self) -> None:
            self.closed = True

    monkeypatch.setattr(openai, "OpenAI", FakeOpenAI)
    monkeypatch.setattr(
        openai,
        "DefaultHttpxClient",
        lambda **kwargs: SimpleNamespace(arguments=kwargs),
    )
    transport = images_module._OfficialImagesEditTransport(
        config(transport_retries=1), lambda: SECRET
    )
    image = ("000-source.png", encoded_image(), "image/png")
    roster = [image] if released else (image,)
    transport.edit_image(
        images=roster,
        prompt="bounded prompt",
        mask=None,
        model="reviewed-image-edit-model",
        output_format="png",
        size="4x3",
        timeout_seconds=0.5,
        extension_fields={},
    )
    transport.close()
    assert calls[0]["image"] == [image]
    if released:
        assert calls[0]["image"] is roster

    # The configured retry count reaches the SDK's documented ``max_retries``.
    assert instances[0].arguments["max_retries"] == 1
    assert instances[0].arguments["http_client"].arguments == {
        "follow_redirects": False,
        "trust_env": False,
        # Default trust store; a configured CA bundle passes a verifying context.
        "verify": True,
    }
    assert "extra_body" not in calls[0] and "extra_query" not in calls[0]
    assert "mask" not in calls[0]
    assert instances[0].closed


def test_official_async_images_transport_passes_the_configured_retries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Gemini review G1: the async transport forwards ``transport_retries`` as the SDK's
    # ``max_retries`` with the same redirect and proxy settings as the sync transport.
    instances: list[Any] = []

    class FakeAsyncOpenAI:
        def __init__(self, **kwargs: Any) -> None:
            self.arguments = kwargs
            instances.append(self)

    monkeypatch.setattr(openai, "AsyncOpenAI", FakeAsyncOpenAI)
    monkeypatch.setattr(
        openai, "DefaultAsyncHttpxClient", lambda **kwargs: SimpleNamespace(arguments=kwargs)
    )
    images_module._OfficialAsyncImagesEditTransport(config(transport_retries=3), lambda: SECRET)

    assert instances[0].arguments["max_retries"] == 3
    assert instances[0].arguments["api_key"] == SECRET
    assert instances[0].arguments["http_client"].arguments == {
        "follow_redirects": False,
        "trust_env": False,
        "verify": True,
    }


def test_official_images_transports_reject_ambient_sdk_configuration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in FORBIDDEN_AMBIENT_OPENAI_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("OPENAI_CUSTOM_HEADERS", f"Authorization: Bearer {SECRET}")

    for transport in (
        images_module._OfficialImagesEditTransport,
        images_module._OfficialAsyncImagesEditTransport,
    ):
        with pytest.raises(RuntimeError, match="Ambient OpenAI SDK configuration"):
            transport(config(), lambda: SECRET)
