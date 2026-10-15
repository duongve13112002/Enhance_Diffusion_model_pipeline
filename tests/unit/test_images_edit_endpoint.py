"""R2 WP12-A2: the OpenAI Images Edit endpoint served by a managed ``editor-serve``.

The backends are explicit test doubles; no model runs. The SDK tests drive the real
OpenAI 3.13.0 async adapter against a real loopback uvicorn listener.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import struct
import threading
import time
import zlib
from typing import Any

import httpx
import pytest
from PIL import Image
from test_editor_service import _deadline_rounding_clock_reading
from test_local_editor import capabilities as sdxl_capabilities
from test_openai_images_editor import config as images_config
from test_openai_images_editor import edit_request, mask_payload
from test_openai_images_editor import evidence as images_evidence
from wp12_tls_material import loopback_server

from image_correction.editor_contracts import (
    MAX_TRANSPORT_PROMPT,
    EditorCapabilities,
    EditorResult,
    EditorResultStatus,
    EditRequest,
    ImageDescriptor,
    ImageMediaType,
    ImagePayload,
    ImageRole,
    MaskTransport,
    NativeMaskBinding,
    RawCandidateProvenance,
    ReferenceSupport,
    reference_input_manifest,
)
from image_correction.editor_service import (
    EditorManagedService,
    create_editor_app,
)
from image_correction.images_edit_endpoint import (
    ImagesEditEndpointConfig,
    ImagesEditInputError,
    decode_route_mask,
)
from image_correction.local_editor import (
    SDXL_MODEL_ID,
    EditorBackendRegistry,
    EditorWorkItem,
    sdxl_native_prompt,
)
from image_correction.openai_images_editor import (
    AsyncOpenAIImagesEditorAdapter,
    compile_images_edit_instruction,
    openai_images_capabilities_from_config,
)
from image_correction.qwen21_editor import (
    QWEN21_BACKEND_ID,
    QWEN21_MODEL_ID,
    QWEN21_PROVIDER_ID,
    QWEN21_REVISION,
    QWEN21_RUNTIME_REVISION,
)
from image_correction.qwen_prompt_contract import (
    QWEN_PROCESSOR_FILES_SHA256,
    QWEN_PROCESSOR_MANIFEST_SHA256,
    QwenPromptContract,
)
from image_correction.references import ReferenceRole
from tests.config_factories import make_editor_service_config

KEY = "images-edit-test-key-0123456789abcdef"
BEARER = {"Authorization": f"Bearer {KEY}"}
SIZE = (4, 3)


class Settings:
    """Duck-typed ``ManagedImagesEditSettings`` for app construction."""

    def __init__(self, mask_encoding: str, extension_fields: tuple[str, ...]) -> None:
        self.mask_encoding = mask_encoding
        self.extension_fields = extension_fields


class RecordingBackend:
    """Test double: record each request and return a source-size PNG candidate."""

    def __init__(self, backend_id: str, record: dict[str, Any]) -> None:
        self.backend_id = backend_id
        self.record = record
        self.loaded = False

    def compatibility_key(self, request: EditRequest) -> tuple[object, ...]:
        return self.backend_id, request.capabilities.capability_id, request.strength

    def edit_batch(self, work_items: tuple[EditorWorkItem, ...]) -> tuple[EditorResult, ...]:
        with self.record["lock"]:
            self.record["batches"].append(tuple(item.request for item in work_items))
        self.loaded = True
        time.sleep(self.record.get("delay", 0.0))
        outcome = self.record.get("outcome", "complete")
        # Optional per-seed outcomes (R3-FIX-282-B D3 n > 1 item failures).
        outcomes = self.record.get("outcomes", {})
        return tuple(
            _result(item.request, outcomes.get(item.request.seed, outcome)) for item in work_items
        )

    def unload(self) -> None:
        self.loaded = False


def _png(size: tuple[int, int], color: tuple[int, int, int], image_format: str = "PNG") -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, format=image_format)
    return buffer.getvalue()


def _result(request: EditRequest, outcome: str) -> EditorResult:
    if outcome in {"complete", "seeded"}:
        size = request.source.descriptor.size
        # ``seeded``: the candidate depends on the seed, as a diffusion backend's does.
        blue = 7 if outcome == "complete" else (request.seed or 0) % 256
        data = _png((size.width, size.height), (9, 8, blue))
        digest = hashlib.sha256(data).hexdigest()
        return EditorResult(
            request_id=request.request_id,
            capability_id=request.capabilities.capability_id,
            status=EditorResultStatus.COMPLETED,
            candidate=ImagePayload(
                descriptor=ImageDescriptor(
                    image_id=f"{request.request_id}-candidate",
                    role=ImageRole.CANDIDATE,
                    sha256=digest,
                    media_type=ImageMediaType.PNG,
                    size=size,
                    byte_count=len(data),
                ),
                data=data,
            ),
            provenance=RawCandidateProvenance(
                provenance_id=f"{request.request_id}-provenance",
                request_id=request.request_id,
                capability_id=request.capabilities.capability_id,
                raw_candidate_image_id=f"{request.request_id}-candidate",
                raw_candidate_sha256=digest,
                raw_candidate_byte_count=len(data),
                raw_candidate_retained=True,
                reference_inputs=reference_input_manifest(request),
            ),
        )
    if outcome == "wrong_size":
        data = _png((2, 2), (1, 1, 1))
        digest = hashlib.sha256(data).hexdigest()
        return EditorResult(
            request_id=request.request_id,
            capability_id=request.capabilities.capability_id,
            status=EditorResultStatus.COMPLETED,
            candidate=ImagePayload(
                descriptor=ImageDescriptor(
                    image_id=f"{request.request_id}-candidate",
                    role=ImageRole.CANDIDATE,
                    sha256=digest,
                    media_type=ImageMediaType.PNG,
                    size={"width": 2, "height": 2},
                    byte_count=len(data),
                ),
                data=data,
            ),
            provenance=RawCandidateProvenance(
                provenance_id=f"{request.request_id}-provenance",
                request_id=request.request_id,
                capability_id=request.capabilities.capability_id,
                raw_candidate_image_id=f"{request.request_id}-candidate",
                raw_candidate_sha256=digest,
                raw_candidate_byte_count=len(data),
                raw_candidate_retained=True,
            ),
        )
    status = {
        "unsupported": EditorResultStatus.UNSUPPORTED,
        "timed_out": EditorResultStatus.TIMED_OUT,
    }.get(outcome, EditorResultStatus.FAILED)
    return EditorResult(
        request_id=request.request_id,
        capability_id=request.capabilities.capability_id,
        status=status,
        reason_codes=(f"test_{outcome}",),
    )


def _record() -> dict[str, Any]:
    return {"lock": threading.Lock(), "batches": []}


def _qwen_capabilities(max_references: int = 2) -> EditorCapabilities:
    payload = sdxl_capabilities().model_dump(mode="python")
    binding = payload["concurrency_evidence"]["binding"]
    binding.update(
        backend_id=QWEN21_BACKEND_ID,
        model_revision=QWEN21_REVISION,
        runtime_revision=QWEN21_RUNTIME_REVISION,
    )
    payload.update(
        capability_id="qwen21-references-endpoint-test",
        backend_id=QWEN21_BACKEND_ID,
        provider_id=QWEN21_PROVIDER_ID,
        model_id=QWEN21_MODEL_ID,
        model_revision=QWEN21_REVISION,
        runtime_revision=QWEN21_RUNTIME_REVISION,
        mask_transport=MaskTransport.NONE,
        mask_execution_evidence=None,
        reference_support=ReferenceSupport.MULTIPLE,
        max_reference_images=max_references,
        qwen_prompt_contract=QwenPromptContract(
            processor_repository="Qwen/Qwen-Image-2.1",
            processor_revision="b3179ad355be050328e483a9dfdd9e60cd62adfa",
            processor_manifest_sha256=QWEN_PROCESSOR_MANIFEST_SHA256,
            processor_files_sha256=QWEN_PROCESSOR_FILES_SHA256,
            algorithm_revision="qwen21-raw-template-rope-v1",
            max_prompt_tokens=2048,
            condition_resolution=1024,
        ),
    )
    return EditorCapabilities.model_validate(payload)


def _service(
    record: dict[str, Any],
    capabilities: EditorCapabilities,
    *,
    batch_window_seconds: float = 0.02,
    references: int = 0,
    request_deadline_seconds: float = 5.0,
) -> EditorManagedService:
    def factory(_slot: int) -> EditorBackendRegistry:
        registry = EditorBackendRegistry()
        registry.register(RecordingBackend(capabilities.backend_id, record))
        return registry

    return EditorManagedService(
        make_editor_service_config(
            max_image_bytes=100_000,
            max_image_pixels=1_000_000,
            max_request_body_bytes=400_000,
            max_output_bytes=100_000,
            max_queue_size=8,
            max_batch_size=2,
            max_concurrent_requests=2,
            batch_window_seconds=batch_window_seconds,
            request_deadline_seconds=request_deadline_seconds,
            worker_startup_timeout_seconds=5.0,
            worker_count=1,
            reference_evaluation_enabled=references > 0,
            reference_hard_limit=references,
            reference_soft_limit=references,
            max_total_reference_pixels=1_000_000,
        ),
        capabilities,
        factory,
    )


def _alpha_mask(size: tuple[int, int] = SIZE, *, editable_box: tuple[int, ...] = (1, 1, 3, 2)):
    image = Image.new("RGBA", size, (0, 0, 0, 255))
    for x in range(editable_box[0], editable_box[2]):
        for y in range(editable_box[1], editable_box[3]):
            image.putpixel((x, y), (0, 0, 0, 0))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _form(
    *,
    fields: dict[str, str] | None = None,
    images: tuple[tuple[str, bytes, str], ...] | None = None,
    mask: bytes | None = None,
    image_field: str = "image[]",
) -> tuple[dict[str, str], list[tuple[str, tuple[str, bytes, str]]]]:
    data = {
        "prompt": "Paint the mug cobalt blue.",
        "model": SDXL_MODEL_ID,
        "n": "1",
        "response_format": "b64_json",
        "output_format": "png",
        "size": f"{SIZE[0]}x{SIZE[1]}",
        "stream": "false",
    }
    data.update(fields or {})
    parts = [
        (image_field, item)
        for item in (images or (("000-source.png", _png(SIZE, (1, 2, 3)), "image/png"),))
    ]
    if mask is not None:
        parts.append(("mask", ("000-native-mask.png", mask, "image/png")))
    return {key: value for key, value in data.items() if value is not None}, parts


async def _post(app: Any, data: Any, files: Any, headers: Any = None) -> httpx.Response:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.post(
            "/v1/images/edits", data=data, files=files, headers=headers or BEARER
        )


def _sdxl_app(record: dict[str, Any], **service_kwargs: Any) -> tuple[Any, EditorManagedService]:
    managed = _service(record, sdxl_capabilities(), **service_kwargs)
    app = create_editor_app(
        managed,
        authorization_value=KEY,
        images_edit=Settings("openai_alpha", ("seed", "strength")),  # type: ignore[arg-type]
    )
    return app, managed


@pytest.mark.asyncio
async def test_served_endpoint_forwards_prompt_mask_seed_and_strength_verbatim() -> None:
    record = _record()
    app, managed = _sdxl_app(record)
    try:
        data, files = _form(fields={"seed": "42", "strength": "0.75"}, mask=_alpha_mask())
        response = await _post(app, data, files)
        assert response.status_code == 200, response.text
        body = response.json()
        assert set(body) == {"created", "data", "output_format"}
        assert body["output_format"] == "png"
        candidate = base64.b64decode(body["data"][0]["b64_json"])
        with Image.open(io.BytesIO(candidate)) as image:
            assert image.size == SIZE
        (batch,) = record["batches"]
        (received,) = batch
        assert received.transport_prompt == "Paint the mug cobalt blue."
        assert received.seed == 42 and received.strength == 0.75
        assert received.schema_version == "0.1" and not received.references
        assert received.source.data == files[0][1][1]
        assert received.native_mask is not None
        with Image.open(io.BytesIO(received.native_mask.image.data)) as mask:
            assert mask.mode == "L"
            editable = {(x, y) for x in range(4) for y in range(3) if mask.getpixel((x, y))}
        assert editable == {(1, 1), (2, 1)}
        info = await _get_info(app)
        assert info["images_edit"] == {
            "path": "/v1/images/edits",
            "model": SDXL_MODEL_ID,
            "mask_encoding": "openai_alpha",
            "extension_fields": ["seed", "strength"],
            "max_reference_images": 0,
            "response_format": "b64_json",
            "output_format": "png",
        }
    finally:
        managed.close()


async def _get_info(app: Any) -> dict[str, Any]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/v1/service-info", headers={"Authorization": KEY})
    assert response.status_code == 200
    return response.json()


@pytest.mark.parametrize(
    ("fields", "code", "status"),
    [
        ({"quality": "high"}, "unsupported_field", 400),
        ({"model": "another-model"}, "model_mismatch", 400),
        ({"n": "0"}, "n_invalid", 400),
        ({"n": "02"}, "n_invalid", 400),
        ({"n": "-1"}, "n_invalid", 400),
        ({"n": "2.0"}, "n_invalid", 400),
        ({"n": "1234567"}, "n_invalid", 400),
        ({"response_format": "url"}, "response_format_unsupported", 400),
        ({"output_format": "jpeg"}, "output_format_unsupported", 400),
        ({"stream": "true"}, "stream_unsupported", 400),
        ({"size": "8x6"}, "size_mismatch", 400),
        ({"size": "auto"}, "size_mismatch", 400),
        ({"seed": "-1"}, "seed_invalid", 400),
        ({"seed": "99999999999999999999"}, "seed_invalid", 400),
        ({"strength": "1.0"}, "strength_invalid", 400),
        ({"strength": "0"}, "strength_invalid", 400),
        ({"strength": "nan"}, "strength_invalid", 400),
        ({"prompt": "   "}, "prompt_required", 400),
        ({"prompt": "bad\x00prompt"}, "prompt_required", 400),
        ({"prompt": None}, "prompt_required", 400),
    ],
)
@pytest.mark.asyncio
async def test_invalid_form_fields_are_rejected_before_the_service(
    fields: dict[str, Any], code: str, status: int
) -> None:
    record = _record()
    app, managed = _sdxl_app(record)
    try:
        data, files = _form(fields=fields, mask=_alpha_mask())
        response = await _post(app, data, files)
        assert response.status_code == status, response.text
        assert response.json()["error"]["code"] == code
        assert response.json()["error"]["message"] == "Images Edit request failed."
        assert not record["batches"]
    finally:
        managed.close()


@pytest.mark.asyncio
async def test_extension_fields_follow_the_route_allowlist() -> None:
    record = _record()
    managed = _service(record, sdxl_capabilities())
    app = create_editor_app(
        managed,
        authorization_value=KEY,
        images_edit=Settings("openai_alpha", ("seed",)),  # type: ignore[arg-type]
    )
    try:
        data, files = _form(fields={"strength": "0.5"}, mask=_alpha_mask())
        refused = await _post(app, data, files)
        assert refused.status_code == 400
        assert refused.json()["error"]["code"] == "unsupported_field"
        data, files = _form(fields={"seed": "3"}, mask=_alpha_mask())
        accepted = await _post(app, data, files)
        assert accepted.status_code == 200, accepted.text
        assert record["batches"][0][0].seed == 3
        assert record["batches"][0][0].strength is None
    finally:
        managed.close()


def _rgba(
    alpha_values: dict[tuple[int, int], int], size: tuple[int, int] = SIZE, base: int = 255
) -> bytes:
    image = Image.new("RGBA", size, (0, 0, 0, base))
    for position, alpha in alpha_values.items():
        image.putpixel(position, (0, 0, 0, alpha))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _mode_png(mode: str, size: tuple[int, int] = SIZE, color: Any = 255) -> bytes:
    buffer = io.BytesIO()
    Image.new(mode, size, color).save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.mark.parametrize(
    ("mask", "code"),
    [
        (None, "mask_required"),
        (_rgba({(1, 1): 128}), "mask_invalid"),
        # Exactly two alpha values with one editable pixel: the mask would be non-empty
        # and two-valued, so only the strict 0/255 check rejects the partial alpha.
        (_rgba({(0, 0): 0}, base=128), "mask_invalid"),
        (_rgba({}), "mask_invalid"),
        (_mode_png("RGB", color=(255, 255, 255)), "mask_invalid"),
        (_mode_png("L"), "mask_invalid"),
        (_rgba({(0, 0): 0}, size=(5, 3)), "mask_geometry_mismatch"),
        (b"not a png", "mask_invalid"),
    ],
)
@pytest.mark.asyncio
async def test_openai_alpha_mask_is_strict(mask: bytes | None, code: str) -> None:
    record = _record()
    app, managed = _sdxl_app(record)
    try:
        data, files = _form(mask=mask)
        response = await _post(app, data, files)
        assert response.status_code == 400, response.text
        assert response.json()["error"]["code"] == code
        assert not record["batches"]
    finally:
        managed.close()


def test_mask_decoding_per_route_encoding() -> None:
    binary = Image.new("L", SIZE, 0)
    binary.putpixel((0, 0), 255)
    buffer = io.BytesIO()
    binary.save(buffer, format="PNG")
    decoded = decode_route_mask(buffer.getvalue(), encoding="binary", width=4, height=3)
    with Image.open(io.BytesIO(decoded)) as image:
        assert image.mode == "L" and image.getpixel((0, 0)) == 255 and image.getpixel((1, 0)) == 0
    for rejected, encoding in (
        (_alpha_mask(), "binary"),
        (buffer.getvalue(), "openai_alpha"),
        (_mode_png("L", color=128), "binary"),
    ):
        with pytest.raises(ImagesEditInputError) as caught:
            decode_route_mask(rejected, encoding=encoding, width=4, height=3)
        assert caught.value.code == "mask_invalid"
    la = Image.new("LA", SIZE, (0, 255))
    la.putpixel((3, 2), (0, 0))
    la_buffer = io.BytesIO()
    la.save(la_buffer, format="PNG")
    decoded_la = decode_route_mask(la_buffer.getvalue(), encoding="openai_alpha", width=4, height=3)
    with Image.open(io.BytesIO(decoded_la)) as image:
        assert image.getpixel((3, 2)) == 255 and image.getpixel((0, 0)) == 0


def _png_chunk(kind: bytes, body: bytes) -> bytes:
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))


def _raw_png(
    bit_depth: int, color_type: int, rows: list[bytes], size: tuple[int, int] = SIZE
) -> bytes:
    """Encode unfiltered rows directly, so the declared IHDR bit depth is exact."""

    header = struct.pack(">IIBBBBB", size[0], size[1], bit_depth, color_type, 0, 0, 0)
    scanlines = b"".join(b"\x00" + row for row in rows)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", header)
        + _png_chunk(b"IDAT", zlib.compress(scanlines))
        + _png_chunk(b"IEND", b"")
    )


def _rgba16_partial_alpha_mask() -> bytes:
    """16-bit RGBA whose partial alphas Pillow narrows to exactly 0 and 255."""

    opaque = struct.pack(">4H", 0, 0, 0, 0xFFFF)
    rows = [opaque * SIZE[0] for _ in range(SIZE[1])]
    # High bytes 0x00 and 0xFF: the 8-bit narrowing yields a clean 0/255 mask.
    rows[0] = struct.pack(">4H", 0, 0, 0, 0x0080) + struct.pack(">4H", 0, 0, 0, 0xFF40) + opaque * 2
    return _raw_png(16, 6, rows)


def _single_frame_apng(png: bytes) -> bytes:
    """Insert ``acTL``/``fcTL`` so the default image is the one and only APNG frame."""

    control = _png_chunk(b"acTL", struct.pack(">II", 1, 0))
    frame = _png_chunk(b"fcTL", struct.pack(">IIIIIHHBB", 0, SIZE[0], SIZE[1], 0, 0, 1, 1, 0, 0))
    return png[:33] + control + frame + png[33:]


def _two_frame_mask() -> bytes:
    frames = [Image.open(io.BytesIO(_alpha_mask())).convert("RGBA") for _ in range(2)]
    frames[1].putpixel((0, 0), (0, 0, 0, 0))
    buffer = io.BytesIO()
    frames[0].save(buffer, format="PNG", save_all=True, append_images=frames[1:])
    return buffer.getvalue()


def test_png_structure_reader_walks_every_chunk_and_refuses_malformed_streams() -> None:
    """QA P2-1: the chunk walk reads the declared depth and any APNG chunk exactly."""

    from image_correction.image_headers import read_png_structure

    rows8 = [bytes((0, 0, 0, 255)) * SIZE[0] for _ in range(SIZE[1])]
    still = _raw_png(8, 6, rows8)
    structure = read_png_structure(still)
    assert (structure.bit_depth, structure.animated) == (8, False)
    assert read_png_structure(_single_frame_apng(still)).animated is True
    signature, ihdr = still[:8], still[8:33]
    iend = _png_chunk(b"IEND", b"")
    # An fdAT chunk alone also marks the stream animated.
    assert read_png_structure(signature + ihdr + _png_chunk(b"fdAT", b"x") + iend).animated
    for malformed in (
        b"",
        still[1:],
        signature + ihdr[:10],
        signature + ihdr + _png_chunk(b"IDAT", b"abc")[:-2],
        signature + ihdr,
        signature + _png_chunk(b"acTL", b"12345678") + ihdr + iend,
        signature + _png_chunk(b"IHDR", b"123456789012") + iend,
    ):
        with pytest.raises(ValueError):
            read_png_structure(malformed)
    with pytest.raises(ValueError):
        read_png_structure(bytearray(still))  # type: ignore[arg-type]


def test_route_masks_refuse_non_8_bit_and_apng_structure() -> None:
    # QA P2-1: Pillow narrows 16-bit samples and hides APNG frames; both passed before.
    wide = _rgba16_partial_alpha_mask()
    with Image.open(io.BytesIO(wide)) as opened:
        assert opened.mode == "RGBA"
        assert sorted(value for _, value in opened.getchannel("A").getcolors()) == [0, 255]
    single = _single_frame_apng(_alpha_mask())
    with Image.open(io.BytesIO(single)) as opened:
        assert getattr(opened, "n_frames", 1) == 1
    two = _two_frame_mask()
    with Image.open(io.BytesIO(two)) as opened:
        assert opened.n_frames == 2
    binary = Image.new("L", SIZE, 0)
    binary.putpixel((0, 0), 255)
    binary_buffer = io.BytesIO()
    binary.save(binary_buffer, format="PNG")
    one_bit = Image.new("1", SIZE, 0)
    one_bit.putpixel((0, 0), 1)
    one_bit_buffer = io.BytesIO()
    one_bit.save(one_bit_buffer, format="PNG")
    la16_rows = [struct.pack(">2H", 0xFFFF, 0xFFFF) * SIZE[0] for _ in range(SIZE[1])]
    la16_rows[0] = struct.pack(">2H", 0, 0x0010) + struct.pack(">2H", 0xFFFF, 0xFFFF) * 3
    cases = (
        (wide, "openai_alpha"),
        (_raw_png(16, 4, la16_rows), "openai_alpha"),
        (single, "openai_alpha"),
        (two, "openai_alpha"),
        (_single_frame_apng(binary_buffer.getvalue()), "binary"),
        (one_bit_buffer.getvalue(), "binary"),
        (_raw_png(16, 0, [struct.pack(">4H", 0xFFFF, 0, 0, 0)] * SIZE[1]), "binary"),
    )
    for rejected, encoding in cases:
        with pytest.raises(ImagesEditInputError) as caught:
            decode_route_mask(rejected, encoding=encoding, width=4, height=3)
        assert caught.value.code == "mask_invalid"
    # Positive controls: the same builders at 8 bits and without APNG chunks decode.
    rows8 = [bytes((0, 0, 0, 255)) * SIZE[0] for _ in range(SIZE[1])]
    rows8[0] = bytes((0, 0, 0, 0)) + bytes((0, 0, 0, 255)) * 3
    decoded = decode_route_mask(_raw_png(8, 6, rows8), encoding="openai_alpha", width=4, height=3)
    with Image.open(io.BytesIO(decoded)) as image:
        assert image.getpixel((0, 0)) == 255 and image.getpixel((1, 0)) == 0
    assert decode_route_mask(binary_buffer.getvalue(), encoding="binary", width=4, height=3)


@pytest.mark.asyncio
async def test_an_oversized_prompt_is_refused_naming_the_transport_limit() -> None:
    # P2: the limit is the named transport bound; the body carries numbers, never the prompt.
    app, managed = _sdxl_app(_record())
    try:
        text = "p" * (MAX_TRANSPORT_PROMPT + 1)
        data, files = _form(fields={"prompt": text}, mask=_alpha_mask())
        response = await _post(app, data, files)
        assert response.status_code == 400
        error = response.json()["error"]
        assert error["code"] == "prompt_too_large"
        assert error["message"] == (
            "Images Edit request failed: prompt: "
            f"{MAX_TRANSPORT_PROMPT + 1} requested, character limit {MAX_TRANSPORT_PROMPT}"
        )
        assert text not in response.text
    finally:
        managed.close()


@pytest.mark.asyncio
async def test_multipart_structure_is_strict() -> None:
    record = _record()
    app, managed = _sdxl_app(record)
    source = _png(SIZE, (1, 2, 3))
    try:
        # A second prompt part.
        _, files = _form(mask=_alpha_mask())
        # httpx writes a ``(None, value)`` file tuple as a plain text part.
        duplicate = await _post(
            app,
            {"model": SDXL_MODEL_ID},
            [("prompt", (None, b"a")), ("prompt", (None, b"b")), *files],
        )
        assert duplicate.json()["error"]["code"] == "duplicate_field"
        # ``image`` and ``image[]`` together make the order ambiguous.
        data, files = _form(mask=_alpha_mask())
        files.insert(1, ("image", ("001-reference.png", source, "image/png")))
        mixed = await _post(app, data, files)
        assert mixed.json()["error"]["code"] == "invalid_image_part"
        # References beyond the served capability.
        data, files = _form(
            images=(
                ("000-source.png", source, "image/png"),
                ("001-reference.png", source, "image/png"),
            ),
            mask=_alpha_mask(),
        )
        extra = await _post(app, data, files)
        assert extra.json()["error"]["code"] == "reference_limit_exceeded"
        # R2: the refusal names the limit that stopped the upload.
        assert extra.json()["error"]["message"] == (
            "Images Edit request failed: images: more than 1 uploaded, upload limit 1"
        )
        # A declared media type that differs from the bytes.
        data, files = _form(images=(("000-source.jpg", source, "image/jpeg"),), mask=_alpha_mask())
        mislabeled = await _post(app, data, files)
        assert mislabeled.json()["error"]["code"] == "image_media_type_mismatch"
        # An unsupported image media type.
        data, files = _form(images=(("000-source.gif", source, "image/gif"),), mask=_alpha_mask())
        gif = await _post(app, data, files)
        assert gif.json()["error"]["code"] == "invalid_image_part"
        # A text field sent as a file part.
        data, files = _form(mask=_alpha_mask())
        files.append(("seed", ("seed.txt", b"5", "text/plain")))
        as_file = await _post(app, data, files)
        assert as_file.json()["error"]["code"] == "invalid_text_part"
        # One oversized source part.
        data, files = _form(
            images=(("000-source.png", b"\x89PNG" + b"0" * 100_001, "image/png"),),
            mask=_alpha_mask(),
        )
        oversized = await _post(app, data, files)
        assert oversized.status_code == 413
        assert oversized.json()["error"]["code"] == "part_too_large"
        # Not a multipart body.
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            as_json = await client.post("/v1/images/edits", json={"prompt": "x"}, headers=BEARER)
        assert as_json.status_code == 400
        assert as_json.json()["error"]["code"] == "invalid_content_type"
        # A missing image part.
        no_image = await _post(
            app,
            {"prompt": "x", "model": SDXL_MODEL_ID},
            [("mask", ("000-native-mask.png", _alpha_mask(), "image/png"))],
        )
        assert no_image.json()["error"]["code"] == "invalid_multipart"
        assert not record["batches"]
    finally:
        managed.close()


@pytest.mark.asyncio
async def test_bearer_key_is_required_and_the_raw_editor_key_is_not_a_bearer() -> None:
    record = _record()
    app, managed = _sdxl_app(record)
    try:
        for headers in ({}, {"Authorization": KEY}, {"Authorization": "Bearer wrong-key"}):
            data, files = _form(mask=_alpha_mask())
            response = await _post(app, data, files, headers=headers or {"X": "y"})
            assert response.status_code == 401
            assert response.json()["error"]["code"] == "unauthorized"
        assert not record["batches"]
    finally:
        managed.close()


@pytest.mark.parametrize(
    ("outcome", "status", "code"),
    [
        ("failed", 500, "test_failed"),
        ("unsupported", 422, "test_unsupported"),
        ("timed_out", 504, "test_timed_out"),
        ("wrong_size", 500, "invalid_output"),
    ],
)
@pytest.mark.asyncio
async def test_non_completed_results_map_to_openai_errors(
    outcome: str, status: int, code: str
) -> None:
    record = _record()
    record["outcome"] = outcome
    app, managed = _sdxl_app(record)
    try:
        data, files = _form(mask=_alpha_mask())
        response = await _post(app, data, files)
        assert response.status_code == status, response.text
        assert response.json()["error"]["code"] == code
    finally:
        managed.close()


@pytest.mark.asyncio
async def test_endpoint_is_absent_without_images_edit_settings() -> None:
    record = _record()
    managed = _service(record, sdxl_capabilities())
    app = create_editor_app(managed, authorization_value=KEY)
    try:
        data, files = _form(mask=_alpha_mask())
        response = await _post(app, data, files)
        assert response.status_code == 404
        assert (await _get_info(app))["images_edit"] is None
    finally:
        managed.close()


def test_mask_encoding_must_match_the_editor_mask_capability() -> None:
    record = _record()
    managed = _service(record, sdxl_capabilities())
    qwen = _service(record, _qwen_capabilities(), references=2)
    try:
        with pytest.raises(ValueError, match="mask encoding differs"):
            create_editor_app(managed, images_edit=Settings("none", ()))  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="mask encoding differs"):
            create_editor_app(
                qwen,
                images_edit=Settings("openai_alpha", ()),  # type: ignore[arg-type]
            )
    finally:
        managed.close()
        qwen.close()
    with pytest.raises(ValueError, match="extension fields"):
        ImagesEditEndpointConfig(mask_encoding="binary", extension_fields=frozenset({"guidance"}))


@pytest.mark.asyncio
async def test_instruction_only_route_forwards_ordered_references_and_refuses_a_mask() -> None:
    record = _record()
    managed = _service(record, _qwen_capabilities(), references=2)
    app = create_editor_app(
        managed,
        authorization_value=KEY,
        images_edit=Settings("none", ("seed",)),  # type: ignore[arg-type]
    )
    source = _png(SIZE, (1, 2, 3))
    first = _png((2, 2), (200, 0, 0))
    second = _png((3, 3), (0, 200, 0), "JPEG")
    try:
        data, files = _form(
            fields={"model": QWEN21_MODEL_ID},
            images=(
                ("000-source.png", source, "image/png"),
                ("001-reference.png", first, "image/png"),
                ("002-reference.jpg", second, "image/jpeg"),
            ),
        )
        response = await _post(app, data, files)
        assert response.status_code == 200, response.text
        received = record["batches"][0][0]
        assert received.schema_version == "0.2" and received.native_mask is None
        assert [item.image.data for item in received.references] == [first, second]
        assert {item.role for item in received.references} == {ReferenceRole.ILLUSTRATION}
        assert received.edits[0].reference_ids == tuple(
            item.reference_id for item in received.references
        )
        data, files = _form(fields={"model": QWEN21_MODEL_ID}, mask=_alpha_mask())
        masked = await _post(app, data, files)
        assert masked.status_code == 400
        assert masked.json()["error"]["code"] == "mask_unsupported"
        data, files = _form(fields={"model": QWEN21_MODEL_ID, "strength": "0.5"})
        strength = await _post(app, data, files)
        assert strength.json()["error"]["code"] == "unsupported_field"
    finally:
        managed.close()


def test_same_tick_deadline_rounding_is_clamped_on_the_images_route(monkeypatch) -> None:
    # R2 P2-B on the served Images Edit route: a control reading, then a rounding one.
    record = _record()
    app, managed = _sdxl_app(record)
    budget = managed.config.end_to_end_deadline_seconds
    control_reading = 2_040.0
    rounding = _deadline_rounding_clock_reading(budget)
    # QA P3-9: the control reading is exact; the rounding one exceeds the budget.
    assert (control_reading + budget) - control_reading == budget
    assert (rounding + budget) - rounding > budget
    seen: list[float] = []
    original_edit = managed.edit

    def spy_edit(request, *, timeout_seconds):  # type: ignore[no-untyped-def]
        seen.append(timeout_seconds)
        return original_edit(request, timeout_seconds=timeout_seconds)

    monkeypatch.setattr(managed, "edit", spy_edit)

    async def post_at(reading: float) -> httpx.Response:
        monkeypatch.setattr(asyncio.get_running_loop(), "time", lambda: reading)
        data, files = _form(mask=_alpha_mask())
        return await _post(app, data, files)

    try:
        control = asyncio.run(post_at(control_reading))
        assert control.status_code == 200, control.text
        clamped = asyncio.run(post_at(rounding))
        assert clamped.status_code == 200, clamped.text
        assert seen == [budget, budget]
    finally:
        managed.close()


def _client_config(base_url: str) -> Any:
    evidence = images_evidence(
        base_url=f"{base_url}/v1",
        model=SDXL_MODEL_ID,
        model_variant="sdxl-inpaint-0.1",
        mask_encoding="openai_alpha",
        extension_fields_tested=frozenset({"seed"}),
        reference_support=ReferenceSupport.NONE,
        max_reference_images=0,
        observed_reference_images=0,
    )
    return images_config(
        base_url=f"{base_url}/v1",
        model=SDXL_MODEL_ID,
        prompt_projection="sdxl_clip_v1",
        extension_fields=frozenset({"seed"}),
        max_reference_images=0,
        request_timeout_seconds=20.0,
        capability_evidence=evidence,
    )


def _route_instruction(config: Any, request: EditRequest) -> Any:
    """R3-A1: the adapter sends only the text its own route projection compiles."""

    return compile_images_edit_instruction(
        request,
        projection=config.prompt_projection,
        reference_tag_style=config.reference_tag_style,
    )


def _client_request(config: Any, request_id: str, *, seed: int | None = 7) -> EditRequest:
    payload = edit_request().model_dump(mode="python")
    payload["request_id"] = request_id
    payload["references"] = ()
    payload["edits"][0]["reference_ids"] = ()
    payload["capabilities"] = openai_images_capabilities_from_config(config)
    payload["native_mask"] = NativeMaskBinding(
        image=mask_payload(box=(1, 1, 3, 2)), region_ids=("region-1",), edit_ids=("edit-1",)
    )
    payload["seed"] = seed
    return EditRequest.model_validate(payload)


@pytest.mark.asyncio
async def test_the_served_422_code_survives_on_the_correction_path() -> None:
    """QA P3-2: the client keeps the fixed code the served endpoint returned."""

    record = _record()
    record["outcome"] = "unsupported"
    app, managed = _sdxl_app(record)
    try:
        with loopback_server(app) as base_url:
            config = _client_config(base_url)
            request = _client_request(config, "sdk-unsupported")
            async with AsyncOpenAIImagesEditorAdapter(config, lambda: KEY) as adapter:
                result = await adapter.edit(request, _route_instruction(config, request))
    finally:
        managed.close()
    assert result.status is EditorResultStatus.FAILED
    assert result.reason_codes == (
        "openai_images_request_unprocessable",
        "openai_images_server_code_test_unsupported",
    )


def test_only_a_short_snake_case_server_code_is_kept() -> None:
    from openai import UnprocessableEntityError

    from image_correction.openai_images_editor import _transport_failure

    config = _client_config("http://127.0.0.1:9")
    request = _client_request(config, "code-filter")
    http_request = httpx.Request("POST", "http://127.0.0.1:9/v1/images/edits")
    for code, expected in (
        ("prompt_too_long", ("openai_images_server_code_prompt_too_long",)),
        ("Prompt Too Long", ()),
        ("x" * 65, ()),
        (7, ()),
        (None, ()),
    ):
        error = UnprocessableEntityError(
            "rejected",
            response=httpx.Response(422, request=http_request),
            body={"code": code, "message": f"private {KEY}"},
        )
        result = _transport_failure(request, error)
        assert result.reason_codes == ("openai_images_request_unprocessable", *expected)
        assert KEY not in repr(result)


@pytest.mark.asyncio
async def test_real_openai_sdk_adapter_round_trips_through_a_loopback_listener() -> None:
    record = _record()
    app, managed = _sdxl_app(record, batch_window_seconds=0.3)
    try:
        with loopback_server(app) as base_url:
            config = _client_config(base_url)
            first = _client_request(config, "sdk-request-1")
            second = _client_request(config, "sdk-request-2", seed=None)
            async with AsyncOpenAIImagesEditorAdapter(config, lambda: KEY) as adapter:
                results = await asyncio.gather(
                    adapter.edit(first, _route_instruction(config, first)),
                    adapter.edit(second, _route_instruction(config, second)),
                )
            async with AsyncOpenAIImagesEditorAdapter(config, lambda: "wrong-key-0123") as bad:
                refused = await bad.edit(first, _route_instruction(config, first))
    finally:
        managed.close()
    assert [item.status for item in results] == [EditorResultStatus.COMPLETED] * 2
    assert refused.reason_codes == ("openai_images_http_error",)
    # Both concurrent callers were admitted and served in one micro-batch.
    assert len(record["batches"]) == 1 and len(record["batches"][0]) == 2
    received = sorted(record["batches"][0], key=lambda item: item.seed is None)
    assert received[0].seed == 7 and received[1].seed is None
    for item, sent in zip(received, (first, second), strict=True):
        assert item.transport_prompt == sdxl_native_prompt(sent)
        assert item.source.data == sent.source.data
        assert item.native_mask is not None and sent.native_mask is not None
        with (
            Image.open(io.BytesIO(item.native_mask.image.data)) as got,
            Image.open(io.BytesIO(sent.native_mask.image.data)) as want,
        ):
            assert got.tobytes() == want.convert("L").tobytes()
