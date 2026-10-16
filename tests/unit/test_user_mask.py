"""Strict decode, refusal vocabulary and digest binding of the user mask (decision 384)."""

from __future__ import annotations

import hashlib
import io
import struct
import zlib

import pytest
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image, PngImagePlugin

from image_correction.correction_jobs import correction_request_digest
from image_correction.deliverable_label import (
    LABEL_NOT_EDITED,
    LABEL_UNVERIFIED,
    edit_label_for,
)
from image_correction.user_mask import (
    MASK_EMPTY,
    MASK_GEOMETRY_MISMATCH,
    MASK_MEDIA_TYPE_INVALID,
    MASK_METADATA_MISMATCH,
    MASK_MULTI_FRAME,
    MASK_NOT_AN_IMAGE,
    MASK_NOT_BINARY,
    MASK_ORIENTATION_NOT_IDENTITY,
    REFERENCE_SENT_AS_MASK,
    USER_MASK_REFUSAL_CODES,
    UserMaskError,
    user_mask_part_issue,
    validate_user_mask,
)

WIDTH, HEIGHT = 8, 6
LIMIT = 10_000


def mask_png(
    pixels: list[int] | None = None,
    *,
    size: tuple[int, int] = (WIDTH, HEIGHT),
    mode: str = "L",
    fmt: str = "PNG",
) -> bytes:
    count = size[0] * size[1]
    values = pixels if pixels is not None else [255 if index < 4 else 0 for index in range(count)]
    image = Image.new(mode, size)
    if mode == "L":
        image.putdata(values)
    output = io.BytesIO()
    image.save(output, format=fmt)
    return output.getvalue()


def decode(data: bytes) -> list[int]:
    with Image.open(io.BytesIO(data)) as image:
        return list(image.convert("L").tobytes())


def check(data: bytes, *, width: int = WIDTH, height: int = HEIGHT) -> object:
    return validate_user_mask(
        data, source_width=width, source_height=height, max_image_pixels=LIMIT
    )


def refused(data: object) -> str:
    with pytest.raises(UserMaskError) as caught:
        validate_user_mask(
            data,  # type: ignore[arg-type]
            source_width=WIDTH,
            source_height=HEIGHT,
            max_image_pixels=LIMIT,
        )
    return caught.value.code


def test_binary_mask_is_accepted_and_keeps_the_uploaded_pixels() -> None:
    data = mask_png()
    accepted = check(data)
    assert accepted.sha256 == hashlib.sha256(data).hexdigest()  # type: ignore[attr-defined]
    assert (accepted.width, accepted.height) == (WIDTH, HEIGHT)  # type: ignore[attr-defined]
    assert accepted.editable_pixels == 4  # type: ignore[attr-defined]


def test_apng_is_refused_as_multi_frame() -> None:
    frames = [Image.new("L", (WIDTH, HEIGHT), value) for value in (0, 255)]
    output = io.BytesIO()
    frames[0].save(output, format="PNG", save_all=True, append_images=frames[1:])
    assert refused(output.getvalue()) == MASK_MULTI_FRAME


def test_other_image_formats_and_garbage_are_named() -> None:
    assert refused(mask_png(fmt="BMP")) == MASK_MEDIA_TYPE_INVALID
    assert refused(mask_png(fmt="GIF")) == MASK_MEDIA_TYPE_INVALID
    assert refused(b"") == MASK_NOT_AN_IMAGE
    assert refused(b"not an image") == MASK_NOT_AN_IMAGE
    assert refused(mask_png()[:40]) == MASK_NOT_AN_IMAGE
    assert refused("str") == MASK_NOT_AN_IMAGE
    assert refused(bytearray(mask_png())) == MASK_NOT_AN_IMAGE


@pytest.mark.parametrize(
    "size",
    [(WIDTH + 1, HEIGHT), (WIDTH, HEIGHT - 1), (HEIGHT, WIDTH), (1, 1), (WIDTH * 2, HEIGHT * 2)],
)
def test_size_must_equal_the_source_exactly(size: tuple[int, int]) -> None:
    assert refused(mask_png(size=size)) == MASK_GEOMETRY_MISMATCH


def test_pixel_budget_is_enforced_with_the_geometry_code() -> None:
    with pytest.raises(UserMaskError) as caught:
        validate_user_mask(
            mask_png(),
            source_width=WIDTH,
            source_height=HEIGHT,
            max_image_pixels=WIDTH * HEIGHT - 1,
        )
    assert caught.value.code == MASK_GEOMETRY_MISMATCH


@pytest.mark.parametrize("mode", ["RGB", "RGBA", "P", "1", "LA"])
def test_non_grey_modes_are_not_binary(mode: str) -> None:
    assert refused(mask_png(mode=mode)) == MASK_NOT_BINARY


def test_sixteen_bit_mask_is_not_binary() -> None:
    image = Image.new("I;16", (WIDTH, HEIGHT), 65535)
    output = io.BytesIO()
    image.save(output, format="PNG")
    assert refused(output.getvalue()) == MASK_NOT_BINARY


@pytest.mark.parametrize("grey", [1, 127, 128, 254])
def test_grey_values_are_refused_never_thresholded(grey: int) -> None:
    pixels = [255] * 4 + [grey] + [0] * (WIDTH * HEIGHT - 5)
    assert refused(mask_png(pixels)) == MASK_NOT_BINARY


def test_all_preserved_mask_is_empty_and_all_editable_is_accepted() -> None:
    assert refused(mask_png([0] * (WIDTH * HEIGHT))) == MASK_EMPTY
    full = check(mask_png([255] * (WIDTH * HEIGHT)))
    assert full.editable_pixels == WIDTH * HEIGHT  # type: ignore[attr-defined]


def oriented_png(orientation: int | None, *, exif: bytes | None = None) -> bytes:
    image = Image.new("L", (WIDTH, HEIGHT), 0)
    image.paste(255, (0, 0, 4, 3))
    if exif is None and orientation is not None:
        tags = Image.Exif()
        tags[274] = orientation
        exif = tags.tobytes()
    output = io.BytesIO()
    image.save(output, format="PNG", **({} if exif is None else {"exif": exif}))
    return output.getvalue()


def test_identity_orientation_is_accepted_and_any_other_is_named() -> None:
    assert check(oriented_png(None)) and check(oriented_png(1))
    for orientation in range(2, 9):
        assert refused(oriented_png(orientation)) == MASK_ORIENTATION_NOT_IDENTITY, orientation


def test_a_malformed_exif_orientation_is_not_an_image() -> None:
    assert refused(oriented_png(None, exif=b"Exif\x00\x00garbage-not-tiff")) == MASK_NOT_AN_IMAGE


def text_oriented_png(source: str, orientation: int) -> bytes:
    """A mask whose orientation sits in a text chunk, not in an ``eXIf`` chunk (F2).

    Pillow 12.3.0 ``Image.getexif`` falls back to a ``Raw profile type exif`` text chunk (the
    hex payload after three header lines) and then to the XMP ``tiff:Orientation`` attribute.
    """

    info = PngImagePlugin.PngInfo()
    if source == "raw_profile":
        tags = Image.Exif()
        tags[274] = orientation
        payload = tags.tobytes()
        info.add_text("Raw profile type exif", f"\nexif\n{len(payload):8d}\n{payload.hex()}")
    else:
        description = f'<rdf:Description tiff:Orientation="{orientation}"/>'
        info.add_itxt(
            "XML:com.adobe.xmp", f'<x:xmpmeta xmlns:x="adobe:ns:meta/">{description}</x:xmpmeta>'
        )
    image = Image.new("L", (WIDTH, HEIGHT), 0)
    image.paste(255, (0, 0, 4, 3))
    output = io.BytesIO()
    image.save(output, format="PNG", pnginfo=info)
    return output.getvalue()


@pytest.mark.parametrize("source", ["raw_profile", "xmp"])
def test_an_orientation_outside_the_exif_chunk_is_refused_like_one_inside_it(source: str) -> None:
    for orientation in range(2, 9):
        assert refused(text_oriented_png(source, orientation)) == MASK_ORIENTATION_NOT_IDENTITY, (
            source,
            orientation,
        )
    assert check(text_oriented_png(source, 1))


@pytest.mark.parametrize(
    "body",
    [
        "\nexif\n       4\nzzzz",
        "\nexif\n       4\ndeadbeef",
        "\nexif\n       8\n4949" + "2a00" + "08000000",
    ],
)
def test_a_malformed_raw_profile_exif_chunk_is_a_named_refusal(body: str) -> None:
    info = PngImagePlugin.PngInfo()
    info.add_text("Raw profile type exif", body)
    image = Image.new("L", (WIDTH, HEIGHT), 255)
    output = io.BytesIO()
    image.save(output, format="PNG", pnginfo=info)
    assert refused(output.getvalue()) in {MASK_NOT_AN_IMAGE, MASK_ORIENTATION_NOT_IDENTITY}


@pytest.mark.parametrize("value", ["0", "9"])
def test_an_out_of_range_xmp_orientation_is_not_the_identity(value: str) -> None:
    info = PngImagePlugin.PngInfo()
    info.add_itxt("XML:com.adobe.xmp", f'<rdf:Description tiff:Orientation="{value}"/>')
    image = Image.new("L", (WIDTH, HEIGHT), 255)
    output = io.BytesIO()
    image.save(output, format="PNG", pnginfo=info)
    assert refused(output.getvalue()) == MASK_ORIENTATION_NOT_IDENTITY


def test_the_source_reads_the_same_exif_orientation_the_mask_refuses() -> None:
    """The source swaps its dimensions for orientations 5-8; the mask must not diverge."""

    from image_correction.image_headers import read_encoded_image_header

    for orientation in (1, 3, 6, 8):
        header = read_encoded_image_header(oriented_png(orientation), max_image_pixels=LIMIT)
        swapped = orientation in {5, 6, 7, 8}
        assert (header.width, header.height) == ((HEIGHT, WIDTH) if swapped else (WIDTH, HEIGHT))


def test_decompression_bomb_header_is_a_geometry_refusal() -> None:
    def chunk(kind: bytes, body: bytes) -> bytes:
        crc = zlib.crc32(kind + body) & 0xFFFFFFFF
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", crc)

    header = struct.pack(">IIBBBBB", 40_000, 40_000, 8, 0, 0, 0, 0)
    data = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(b"\x00"))
        + chunk(b"IEND", b"")
    )
    assert refused(data) == MASK_GEOMETRY_MISMATCH


def test_refusal_vocabulary_is_closed() -> None:
    with pytest.raises(ValueError, match="not registered"):
        UserMaskError("anything_else")
    assert len(USER_MASK_REFUSAL_CODES) == len(set(USER_MASK_REFUSAL_CODES))
    for code in (
        "mask_geometry_mismatch",
        "mask_multi_frame",
        "mask_not_an_image",
        "mask_media_type_invalid",
        "mask_not_binary",
        "mask_orientation_not_identity",
        "mask_empty",
        "mask_in_reference_slot",
        "reference_part_not_accepted",
        "reference_sent_as_mask",
        "mask_metadata_mismatch",
    ):
        assert code in USER_MASK_REFUSAL_CODES


def test_part_issue_names_every_declaration_disagreement() -> None:
    data = mask_png()
    digest = hashlib.sha256(data).hexdigest()
    ok = ("mask", "image/png", len(data), digest)
    assert user_mask_part_issue(*ok, part_media_type="image/png", data=data) is None
    assert (
        user_mask_part_issue(
            "reference", "image/png", len(data), digest, part_media_type="image/png", data=data
        )
        == REFERENCE_SENT_AS_MASK
    )
    assert (
        user_mask_part_issue(
            "other", "image/png", len(data), digest, part_media_type="image/png", data=data
        )
        == MASK_METADATA_MISMATCH
    )
    assert (
        user_mask_part_issue(*ok, part_media_type="image/jpeg", data=data)
        == MASK_MEDIA_TYPE_INVALID
    )
    assert (
        user_mask_part_issue(
            "mask", "image/jpeg", len(data), digest, part_media_type="image/png", data=data
        )
        == MASK_MEDIA_TYPE_INVALID
    )
    assert (
        user_mask_part_issue(
            "mask", "image/png", len(data) + 1, digest, part_media_type="image/png", data=data
        )
        == MASK_METADATA_MISMATCH
    )
    assert (
        user_mask_part_issue(
            "mask", "image/png", len(data), "0" * 64, part_media_type="image/png", data=data
        )
        == MASK_METADATA_MISMATCH
    )


pixel_values = st.sampled_from([0, 255])


@given(
    st.integers(1, 12),
    st.integers(1, 12),
    st.lists(st.sampled_from([0, 1, 127, 254, 255]), min_size=144, max_size=144),
    st.integers(-1, 1),
    st.integers(-1, 1),
)
def test_decode_yields_the_upload_pixels_or_an_allowlisted_refusal(
    width: int, height: int, values: list[int], dw: int, dh: int
) -> None:
    size = (max(1, width + dw), max(1, height + dh))
    pixels = values[: size[0] * size[1]]
    data = mask_png(pixels, size=size)
    try:
        accepted = validate_user_mask(
            data, source_width=width, source_height=height, max_image_pixels=LIMIT
        )
    except UserMaskError as error:
        assert error.code in USER_MASK_REFUSAL_CODES
        return
    assert size == (width, height)
    assert decode(data) == pixels
    assert set(pixels) <= {0, 255}
    assert accepted.editable_pixels == pixels.count(255) >= 1


@given(st.binary(max_size=200))
def test_arbitrary_bytes_never_escape_the_closed_vocabulary(data: bytes) -> None:
    try:
        validate_user_mask(data, source_width=WIDTH, source_height=HEIGHT, max_image_pixels=LIMIT)
    except UserMaskError as error:
        assert error.code in USER_MASK_REFUSAL_CODES
    else:  # pragma: no cover - random bytes are never a valid mask
        raise AssertionError("random bytes were accepted as a mask")


@given(st.binary(max_size=64), st.binary(max_size=64), st.binary(max_size=64))
def test_digest_without_a_mask_is_the_pre_mask_digest_and_a_mask_changes_it(
    request_bytes: bytes, source: bytes, bundle: bytes
) -> None:
    bare = correction_request_digest(request_bytes, source, bundle)
    assert bare == correction_request_digest(request_bytes, source, bundle, b"")
    with_mask = correction_request_digest(request_bytes, source, bundle, b"\x01")
    assert with_mask != bare
    assert with_mask != correction_request_digest(request_bytes, source, bundle, b"\x02")


def test_one_pixel_flip_changes_the_digest() -> None:
    first = mask_png()
    pixels = decode(first)
    pixels[-1] = 255 if pixels[-1] == 0 else 0
    second = mask_png(pixels)
    assert correction_request_digest(b"r", b"s", b"b", first) != correction_request_digest(
        b"r", b"s", b"b", second
    )


def test_no_mask_digest_is_the_frozen_pre_mask_value() -> None:
    # Independent re-statement of the pre-mask protocol: a request without a mask must hash
    # exactly as it did before decision 384, so stored jobs keep verifying.
    expected = hashlib.sha256(
        b"correction-request-v1\0"
        + b"request"
        + b"\0"
        + hashlib.sha256(b"source").digest()
        + b"\0"
        + hashlib.sha256(b"bundle").digest()
    ).hexdigest()
    assert correction_request_digest(b"request", b"source", b"bundle") == expected


@given(st.sampled_from([False, True]), st.sampled_from(["completed_unverified", "completed"]))
def test_mask_reasons_never_yield_passed(source_unedited: bool, state: str) -> None:
    excludes = edit_label_for(
        "completed_unverified", reason_code="user_mask_excludes_plan", source_unedited=True
    )
    assert (excludes.label, excludes.reason_codes) == (
        LABEL_NOT_EDITED,
        ("user_mask_excludes_plan",),
    )
    soft = edit_label_for(
        "completed_unverified", reason_code="user_mask_soft_guide", source_unedited=source_unedited
    )
    assert soft.label in {LABEL_UNVERIFIED, LABEL_NOT_EDITED}
    assert "user_mask_soft_guide" in soft.reason_codes
    if state == "completed":
        # The recorded fact, not a caller-supplied defect list, holds the pass back; the
        # property over every input is in test_user_mask_soft_guide.py.
        contradicted = edit_label_for(
            "completed", reason_code="user_mask_soft_guide", soft_guide_mask=True
        )
        assert contradicted.label == LABEL_UNVERIFIED
