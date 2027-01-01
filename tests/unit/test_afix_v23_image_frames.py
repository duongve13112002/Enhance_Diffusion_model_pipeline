"""CPU fixtures for the displayed color frame and strict mask frame."""

import hashlib
import io

import pytest
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image, PngImagePlugin

from image_correction.config import GenerationRequestImagesSettings
from image_correction.correction_pipeline import SourceGeometryBounds
from image_correction.deterministic_composite import CompositeRefusalError, canonical_rgba8
from image_correction.editor_contracts import ImageRole
from image_correction.generation_pipeline import RequestImage
from image_correction.generation_request_images import (
    EditSourceEnvelope,
    RequestImageError,
    prepare_edit_source,
)
from image_correction.global_structure_metrics import _decode_rgb
from image_correction.image_headers import (
    MAX_EXIF_BYTES,
    ImageFrameError,
    ImageOrientationError,
    ImagePixelBoundError,
    read_encoded_image_header,
    read_exif_orientation,
    require_single_frame_image,
)
from image_correction.images_edit_endpoint import build_image_payload
from image_correction.local_editor import _decode_image
from image_correction.technical_verifier import _decode_full_image
from tests.unit.test_generation_request_images import (
    declared_png,
    encoded,
    png_chunk,
    riff_chunk,
    single_frame_apng,
)


def oriented_png(image: Image.Image, orientation: int, *, late: bool = False) -> bytes:
    exif = Image.Exif()
    exif[274] = orientation
    if not late:
        return encoded(image, "PNG", exif=exif)
    data = encoded(image, "PNG")
    return data[:-12] + png_chunk(b"eXIf", exif.tobytes()[6:]) + data[-12:]


def test_header_reads_png_exif_after_idat_without_pixel_load(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    data = oriented_png(Image.new("RGB", (6, 4)), 6, late=True)
    with Image.open(io.BytesIO(data)) as opened:
        assert "exif" not in opened.info
        assert opened.getexif()[274] == 6

    def unexpected_load(_image: Image.Image) -> None:
        pytest.fail("header must not load pixels")

    monkeypatch.setattr(PngImagePlugin.PngImageFile, "load", unexpected_load)
    header = read_encoded_image_header(data, max_image_pixels=24)
    assert (header.width, header.height) == (4, 6)


@given(
    st.integers(min_value=2, max_value=14),
    st.integers(min_value=2, max_value=14),
    st.integers(min_value=1, max_value=8),
    st.booleans(),
)
def test_displayed_frame_matches_independent_table_for_all_eight_orientations(
    width: int, height: int, orientation: int, late: bool
) -> None:
    raster = Image.new("RGB", (width, height))
    raster.putpixel((0, 0), (255, 0, 0))
    data = oriented_png(raster, orientation, late=late)
    payload = build_image_payload(
        data,
        media="image/png",
        image_id="test",
        role=ImageRole.SOURCE,
        max_image_pixels=width * height,
    )
    display = _decode_image(payload, "RGB")
    x, y = width - 1, height - 1
    corners = ((0, 0), (x, 0), (x, y), (0, y), (0, 0), (y, 0), (y, x), (0, x))
    assert display.size == ((width, height) if orientation <= 4 else (height, width))
    assert display.getpixel(corners[orientation - 1]) == (255, 0, 0)


def test_native_mask_with_nonidentity_exif_refused_not_transposed() -> None:
    data = oriented_png(Image.new("L", (6, 4)), 2, late=True)
    payload = build_image_payload(
        data, media="image/png", image_id="mask", role=ImageRole.NATIVE_MASK, max_image_pixels=24
    )
    with pytest.raises(ValueError, match="orientation"):
        _decode_image(payload, "L")


def test_deterministic_composite_refuses_post_idat_exif() -> None:
    data = oriented_png(Image.new("RGB", (6, 4)), 6, late=True)
    with pytest.raises(CompositeRefusalError, match="composite_source_exif_ambiguous"):
        canonical_rgba8(data, max_image_pixels=24, role="source")


def test_conflicting_png_orientation_sources_refused() -> None:
    data = oriented_png(Image.new("RGB", (6, 4)), 1)
    exif = Image.Exif()
    exif[274] = 6
    conflicting = data[:-12] + png_chunk(b"eXIf", exif.tobytes()[6:]) + data[-12:]
    with pytest.raises(ValueError, match="EXIF"):
        read_encoded_image_header(conflicting, max_image_pixels=24)


@pytest.mark.parametrize("format_name", ["JPEG", "WEBP"])
def test_duplicate_exif_metadata_is_refused(format_name: str) -> None:
    raster = Image.new("RGB", (6, 4))
    exif = Image.Exif()
    exif[274] = 6
    data = encoded(raster, format_name, exif=exif)
    header = read_encoded_image_header(data, max_image_pixels=24)
    assert (header.width, header.height) == (4, 6)
    if format_name == "JPEG":
        payload = exif.tobytes()
        marker = b"\xff\xe1" + (len(payload) + 2).to_bytes(2, "big") + payload
        conflicting = data[:2] + marker + data[2:]
    else:
        body = data[8:] + riff_chunk(b"EXIF", exif.tobytes())
        conflicting = b"RIFF" + len(body).to_bytes(4, "little") + body
    with pytest.raises(ImageOrientationError, match="duplicated"):
        read_encoded_image_header(conflicting, max_image_pixels=24)


def test_header_bounds_do_not_decode_pixels(monkeypatch: pytest.MonkeyPatch) -> None:
    def unexpected_load(_image: Image.Image) -> None:
        pytest.fail("header must not load pixels")

    monkeypatch.setattr(PngImagePlugin.PngImageFile, "load", unexpected_load)
    with pytest.raises(ImagePixelBoundError):
        read_encoded_image_header(declared_png(100_000, 100_000), max_image_pixels=24)
    data = declared_png(6, 4)
    metadata = png_chunk(b"eXIf", bytes(MAX_EXIF_BYTES + 1))
    with pytest.raises(ImageOrientationError):
        read_encoded_image_header(data[:-12] + metadata + data[-12:], max_image_pixels=24)


@given(st.integers(min_value=0, max_value=25))
def test_truncated_exif_directory_is_refused(cutoff: int) -> None:
    exif = Image.Exif()
    exif[274] = 6
    payload = exif.tobytes()[6:]
    assert len(payload) == 26
    with pytest.raises(ValueError, match="EXIF"):
        read_exif_orientation(payload[:cutoff])


def test_single_frame_apng_with_late_exif_is_refused() -> None:
    data = single_frame_apng()
    exif = Image.Exif()
    exif[274] = 6
    data = data[:-12] + png_chunk(b"eXIf", exif.tobytes()[6:]) + data[-12:]
    with pytest.raises(ImageFrameError):
        require_single_frame_image(data)


def test_late_exif_gives_color_consumers_the_same_displayed_frame() -> None:
    raster = Image.new("RGB", (6, 4))
    raster.putpixel((0, 0), (255, 0, 0))
    data = oriented_png(raster, 6, late=True)
    with _decode_full_image(data, max_image_pixels=24) as decoded:
        assert decoded.size == (4, 6)
        assert decoded.getpixel((3, 0)) == (255, 0, 0)
    metric_pixels = _decode_rgb(data, 24)
    assert metric_pixels.shape == (6, 4, 3)
    assert tuple(metric_pixels[0, 3]) == (255, 0, 0)

    declared = RequestImage(hashlib.sha256(data).hexdigest(), "image/png")
    prepared = prepare_edit_source(
        data,
        declared,
        GenerationRequestImagesSettings(
            edit_source_long_side=4,
            reference_as_canvas="off",
            canvas_roles=(),
            outside_user_mask_change="deliver_unverified",
        ),
        max_decode_pixels=24,
        max_pixels=24,
    )
    header = read_encoded_image_header(prepared.data, max_image_pixels=12)
    assert (header.width, header.height) == (3, 4)
    assert prepared.document["original_sha256"] == declared.sha256
    assert prepared.document["sent_sha256"] != declared.sha256


def test_resize_refuses_silent_sixteen_bit_narrowing() -> None:
    from image_correction.generation_request_images import _resize_png

    data = encoded(Image.new("I;16", (6, 4), 4096), "PNG")
    with pytest.raises(RequestImageError, match="edit_source_pixel_format_unsupported"):
        _resize_png(data, (3, 2), 24)


@pytest.mark.parametrize(
    ("original", "expected"), [((1500, 1000), (1024, 672)), ((1000, 1500), (672, 1024))]
)
def test_edit_source_resize_fits_receiving_grid(
    original: tuple[int, int], expected: tuple[int, int]
) -> None:
    data = encoded(Image.new("RGB", original), "PNG")
    source = RequestImage(hashlib.sha256(data).hexdigest(), "image/png")
    settings = GenerationRequestImagesSettings(
        edit_source_long_side=1024,
        reference_as_canvas="off",
        canvas_roles=(),
        outside_user_mask_change="deliver_unverified",
    )
    geometry = SourceGeometryBounds(
        min_side=32, max_side=1536, max_pixels=1_048_576, size_multiple=32
    )
    envelope = EditSourceEnvelope("managed-editor", geometry, 0.02, "preserve_bytes")
    transformed = prepare_edit_source(
        data,
        source,
        settings,
        max_decode_pixels=2_000_000,
        max_pixels=1_048_576,
        envelope=envelope,
    )
    assert transformed.document["editor_route_id"] == "managed-editor"
    assert transformed.document["original_sha256"] == source.sha256
    assert transformed.sha256 != source.sha256
    with Image.open(io.BytesIO(transformed.data)) as image:
        assert image.size == expected
        assert geometry.admits(*image.size)
        other_grid = SourceGeometryBounds(
            min_side=64, max_side=1536, max_pixels=1_048_576, size_multiple=64
        )
        assert not other_grid.admits(*image.size)


@pytest.mark.parametrize(
    ("original", "geometry_pixels", "request_pixels", "expected"),
    [
        ((96, 96), 4_096, 9_216, (64, 64)),
        ((96, 64), 4_096, 9_216, (48, 32)),
        ((64, 96), 4_096, 9_216, (32, 48)),
        ((96, 96), 9_216, 4_096, (64, 64)),
    ],
)
def test_edit_source_fit_respects_both_pixel_bounds(
    original: tuple[int, int],
    geometry_pixels: int,
    request_pixels: int,
    expected: tuple[int, int],
) -> None:
    geometry = SourceGeometryBounds(
        min_side=16, max_side=96, max_pixels=geometry_pixels, size_multiple=16
    )
    envelope = EditSourceEnvelope("managed-editor", geometry, 0.02, "preserve_bytes")

    width, height = envelope.fit(*original, max(original), request_pixels)

    assert width * height <= min(geometry_pixels, request_pixels), (
        "fit exceeded the effective pixel bound"
    )
    assert geometry.admits(width, height)
    assert (width, height) == expected


@pytest.mark.parametrize("width", [64, 65])
def test_equal_long_side_checks_preserved_bytes_against_receiving_grid(width: int) -> None:
    data = encoded(Image.new("RGB", (width, 96)), "PNG")
    source = RequestImage(hashlib.sha256(data).hexdigest(), "image/png")
    settings = GenerationRequestImagesSettings(
        edit_source_long_side=96,
        reference_as_canvas="off",
        canvas_roles=(),
        outside_user_mask_change="deliver_unverified",
    )
    geometry = SourceGeometryBounds(min_side=32, max_side=96, max_pixels=96**2, size_multiple=32)
    envelope = EditSourceEnvelope("managed-editor", geometry, 0.02, "preserve_bytes")
    if width == 64:
        prepared = prepare_edit_source(
            data, source, settings, max_decode_pixels=96**2, max_pixels=96**2, envelope=envelope
        )
        assert prepared.data == data and prepared.sha256 == source.sha256
    else:
        with pytest.raises(RequestImageError, match="edit_source_not_fittable"):
            prepare_edit_source(
                data,
                source,
                settings,
                max_decode_pixels=96**2,
                max_pixels=96**2,
                envelope=envelope,
            )
