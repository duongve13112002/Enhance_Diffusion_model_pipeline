"""WP12-A2 hardening P3-f: animated or multi-frame images are never read as frame 0."""

from __future__ import annotations

import hashlib
import io
import struct
import zlib

import pytest
from PIL import Image
from test_images_edit_endpoint import (
    KEY,
    SIZE,
    Settings,
    _alpha_mask,
    _form,
    _png,
    _post,
    _qwen_capabilities,
    _record,
    _sdxl_app,
    _service,
)

from image_correction.contracts import ImageSize
from image_correction.correction_pipeline import SourceGeometryBounds, route_size_multiple
from image_correction.editor_contracts import (
    ImageDescriptor,
    ImageMediaType,
    ImagePayload,
    ImageRole,
)
from image_correction.editor_service import create_editor_app
from image_correction.image_headers import read_webp_animated, require_single_frame_image
from image_correction.local_editor import _decode_image
from image_correction.qwen21_editor import QWEN21_MODEL_ID


def _png_chunk(kind: bytes, body: bytes) -> bytes:
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))


def _still(image_format: str = "PNG", size: tuple[int, int] = SIZE) -> bytes:
    buffer = io.BytesIO()
    options = {"lossless": True} if image_format == "WEBP" else {}
    Image.new("RGB", size, (9, 8, 7)).save(buffer, format=image_format, **options)
    return buffer.getvalue()


def _single_frame_apng(size: tuple[int, int] = SIZE) -> bytes:
    """One ``acTL``/``fcTL`` pair: Pillow reports this APNG as a single frame."""

    png = _still("PNG", size)
    control = _png_chunk(b"acTL", struct.pack(">II", 1, 0))
    frame = _png_chunk(b"fcTL", struct.pack(">IIIIIHHBB", 0, *size, 0, 0, 1, 1, 0, 0))
    return png[:33] + control + frame + png[33:]


def _two_frames(image_format: str, size: tuple[int, int] = SIZE) -> bytes:
    frames = [Image.new("RGB", size, color) for color in ((255, 0, 0), (0, 255, 0))]
    buffer = io.BytesIO()
    options = {"lossless": True} if image_format == "WEBP" else {}
    frames[0].save(buffer, format=image_format, save_all=True, append_images=frames[1:], **options)
    return buffer.getvalue()


def _riff_chunk(kind: bytes, body: bytes) -> bytes:
    return kind + len(body).to_bytes(4, "little") + body + (b"\0" if len(body) % 2 else b"")


def _single_frame_animated_webp(size: tuple[int, int] = SIZE) -> bytes:
    """VP8X animation flag, ``ANIM`` and one ``ANMF``: Pillow reports one frame."""

    frame = _still("WEBP", size)[12:]
    width, height = (size[0] - 1).to_bytes(3, "little"), (size[1] - 1).to_bytes(3, "little")
    vp8x = _riff_chunk(b"VP8X", bytes([0x02, 0, 0, 0]) + width + height)
    anim = _riff_chunk(b"ANIM", bytes(6))
    anmf = _riff_chunk(
        b"ANMF", bytes(6) + width + height + (100).to_bytes(3, "little") + b"\0" + frame
    )
    body = b"WEBP" + vp8x + anim + anmf
    return b"RIFF" + len(body).to_bytes(4, "little") + body


ANIMATED = {
    "two-frame-apng": lambda: _two_frames("PNG"),
    "single-frame-apng": _single_frame_apng,
    "two-frame-webp": lambda: _two_frames("WEBP"),
    "single-frame-animated-webp": _single_frame_animated_webp,
}


def test_pillow_hides_single_frame_animation_behind_n_frames() -> None:
    # The reason the structure is read directly (Pillow 12.3.0 behavior).
    for data in (_single_frame_apng(), _single_frame_animated_webp()):
        with Image.open(io.BytesIO(data)) as opened:
            assert getattr(opened, "n_frames", 1) == 1
            opened.load()


@pytest.mark.parametrize("name", sorted(ANIMATED))
def test_require_single_frame_refuses_every_animation(name: str) -> None:
    with pytest.raises(ValueError, match="single still frame"):
        require_single_frame_image(ANIMATED[name]())


@pytest.mark.parametrize("image_format", ["PNG", "JPEG", "WEBP"])
def test_require_single_frame_accepts_still_images(image_format: str) -> None:
    require_single_frame_image(_still(image_format))


def test_require_single_frame_refuses_undecodable_bytes() -> None:
    with pytest.raises(ValueError, match="could not be decoded"):
        require_single_frame_image(b"not an image")


def test_webp_structure_reader_walks_every_chunk_and_refuses_malformed_streams() -> None:
    still = _still("WEBP")
    assert read_webp_animated(still) is False
    assert read_webp_animated(_two_frames("WEBP")) is True
    assert read_webp_animated(_single_frame_animated_webp()) is True
    # A VP8X canvas without the animation flag but with an ANMF chunk is still animated.
    flagless = bytearray(_single_frame_animated_webp())
    flagless[20] = 0
    assert read_webp_animated(bytes(flagless)) is True
    # The VP8X animation flag alone marks the stream animated.
    size = (SIZE[0] - 1).to_bytes(3, "little") + (SIZE[1] - 1).to_bytes(3, "little")
    flagged = b"WEBP" + _riff_chunk(b"VP8X", bytes([0x02, 0, 0, 0]) + size) + still[12:]
    riff = b"RIFF" + len(flagged).to_bytes(4, "little") + flagged
    assert read_webp_animated(riff) is True
    unflagged = b"WEBP" + _riff_chunk(b"VP8X", bytes(4) + size) + still[12:]
    assert read_webp_animated(b"RIFF" + len(unflagged).to_bytes(4, "little") + unflagged) is False
    body = still[8:]
    for malformed in (
        b"",
        b"RIFX" + still[4:],
        still[:8] + b"WEBQ" + still[12:],
        still[:-4],
        b"RIFF" + (4).to_bytes(4, "little") + b"WEBP",
        b"RIFF" + (len(body) + 4).to_bytes(4, "little") + body + b"VP8 ",
        b"RIFF"
        + (len(body) + 8).to_bytes(4, "little")
        + body
        + b"ANIM"
        + (9).to_bytes(4, "little"),
        b"RIFF"
        + (14).to_bytes(4, "little")
        + b"WEBP"
        + b"VP8X"
        + (2).to_bytes(4, "little")
        + b"\0\0",
    ):
        with pytest.raises(ValueError):
            read_webp_animated(malformed)
    with pytest.raises(ValueError):
        read_webp_animated(bytearray(still))  # type: ignore[arg-type]


def _payload(data: bytes, media: ImageMediaType, size: tuple[int, int] = SIZE) -> ImagePayload:
    return ImagePayload(
        descriptor=ImageDescriptor(
            image_id="decode-input",
            role=ImageRole.SOURCE,
            sha256=hashlib.sha256(data).hexdigest(),
            media_type=media,
            size=ImageSize(width=size[0], height=size[1]),
            byte_count=len(data),
        ),
        data=data,
    )


@pytest.mark.parametrize("name", sorted(ANIMATED))
def test_local_editor_input_decode_refuses_animation(name: str) -> None:
    """The shared SDXL/FLUX/Qwen input decode never reads frame 0 of an animation."""

    media = ImageMediaType.WEBP if "webp" in name else ImageMediaType.PNG
    with pytest.raises(ValueError, match="single still frame"):
        _decode_image(_payload(ANIMATED[name](), media), "RGB")
    assert _decode_image(_payload(_still(), ImageMediaType.PNG), "RGB").size == SIZE


@pytest.mark.parametrize("name", sorted(ANIMATED))
@pytest.mark.asyncio
async def test_served_endpoint_refuses_an_animated_source(name: str) -> None:
    record = _record()
    app, managed = _sdxl_app(record)
    media = "image/webp" if "webp" in name else "image/png"
    try:
        data, files = _form(images=(("000-source", ANIMATED[name](), media),), mask=_alpha_mask())
        response = await _post(app, data, files)
        assert response.status_code == 400, response.text
        assert response.json()["error"]["code"] == "image_not_single_frame"
        assert not record["batches"]
        # The same still source is accepted, so the refusal is the frame structure alone.
        data, files = _form(mask=_alpha_mask())
        assert (await _post(app, data, files)).status_code == 200
    finally:
        managed.close()


@pytest.mark.parametrize("name", sorted(ANIMATED))
@pytest.mark.asyncio
async def test_served_endpoint_refuses_an_animated_reference(name: str) -> None:
    record = _record()
    managed = _service(record, _qwen_capabilities(), references=2)
    app = create_editor_app(
        managed,
        authorization_value=KEY,
        images_edit=Settings("none", ("seed",)),  # type: ignore[arg-type]
    )
    media = "image/webp" if "webp" in name else "image/png"
    try:
        data, files = _form(
            fields={"model": QWEN21_MODEL_ID},
            images=(
                ("000-source.png", _png(SIZE, (1, 2, 3)), "image/png"),
                ("001-reference.png", _png((2, 2), (200, 0, 0)), "image/png"),
                ("002-reference", ANIMATED[name](), media),
            ),
        )
        response = await _post(app, data, files)
        assert response.status_code == 400, response.text
        assert response.json()["error"]["code"] == "image_not_single_frame"
        assert not record["batches"]
    finally:
        managed.close()


def test_route_size_multiple_comes_only_from_the_route_geometry() -> None:
    """Hardening P3-e: one helper derives every route's multiple."""

    assert route_size_multiple(None) == 1
    bounds = SourceGeometryBounds(min_side=1, max_side=64, max_pixels=4096, size_multiple=16)
    assert route_size_multiple(bounds) == 16
    with pytest.raises(TypeError):
        route_size_multiple(object())  # type: ignore[arg-type]
