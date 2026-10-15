"""Front-side image intake: bounds, frame, alpha, orientation, shrink-only resize."""

from __future__ import annotations

import base64
import io
from typing import Any

import pytest
from PIL import Image

from image_correction.ocr_contracts import OcrError
from image_correction.ocr_image import OcrImageLimits, prepare_images

LIMITS = OcrImageLimits(
    max_image_bytes=1_000_000,
    max_image_pixels=40_000,
    allowed_media_types=frozenset({"image/png", "image/jpeg", "image/webp"}),
    max_long_side=100,
    exif_orientation="ignore",
    alpha_background=(255, 255, 255),
)


def uri(image: Image.Image, fmt: str = "PNG", media: str | None = None, **save: Any) -> str:
    buffer = io.BytesIO()
    image.save(buffer, format=fmt, **save)
    media_type = media or f"image/{fmt.lower()}"
    return f"data:{media_type};base64," + base64.b64encode(buffer.getvalue()).decode()


def with_limits(**changes: Any) -> OcrImageLimits:
    values = {
        "max_image_bytes": LIMITS.max_image_bytes,
        "max_image_pixels": LIMITS.max_image_pixels,
        "allowed_media_types": LIMITS.allowed_media_types,
        "max_long_side": LIMITS.max_long_side,
        "exif_orientation": LIMITS.exif_orientation,
        "alpha_background": LIMITS.alpha_background,
    }
    values.update(changes)
    return OcrImageLimits(**values)


def reader_png(prepared: Any) -> Image.Image:
    return Image.open(io.BytesIO(prepared.png))


def test_small_image_is_passed_through_at_its_own_size() -> None:
    (prepared,) = prepare_images([uri(Image.new("RGB", (60, 40), (9, 8, 7)))], LIMITS)
    assert prepared.original == prepared.reader_input == (60, 40)
    assert prepared.frame == "stored_pixels"
    assert reader_png(prepared).getpixel((0, 0)) == (9, 8, 7)
    assert len(prepared.sha256) == 64


def test_large_image_is_shrunk_to_the_configured_long_side_only() -> None:
    (prepared,) = prepare_images([uri(Image.new("RGB", (200, 100)))], LIMITS)
    assert prepared.original == (200, 100) and prepared.reader_input == (100, 50)
    assert reader_png(prepared).size == (100, 50)
    (bigger,) = prepare_images([uri(Image.new("RGB", (200, 100)))], with_limits(max_long_side=150))
    assert bigger.reader_input == (150, 75)
    (never_enlarged,) = prepare_images(
        [uri(Image.new("RGB", (30, 20)))], with_limits(max_long_side=500)
    )
    assert never_enlarged.reader_input == (30, 20)


def test_alpha_is_composited_over_the_configured_background() -> None:
    clear = Image.new("RGBA", (10, 10), (0, 0, 0, 0))
    (white,) = prepare_images([uri(clear)], LIMITS)
    assert reader_png(white).getpixel((0, 0)) == (255, 255, 255)
    (red,) = prepare_images([uri(clear)], with_limits(alpha_background=(250, 0, 0)))
    assert reader_png(red).getpixel((0, 0)) == (250, 0, 0)


def test_exif_orientation_is_applied_only_when_configured() -> None:
    image = Image.new("RGB", (60, 20), (1, 2, 3))
    exif = Image.Exif()
    exif[274] = 6  # rotate 90 degrees clockwise on display
    data = uri(image, "JPEG", exif=exif)
    (ignored,) = prepare_images([data], LIMITS)
    assert ignored.original == (60, 20) and ignored.frame == "stored_pixels"
    (applied,) = prepare_images([data], with_limits(exif_orientation="apply"))
    assert applied.original == (20, 60) and applied.frame == "oriented_pixels"


def test_order_is_kept_for_several_images() -> None:
    first, second = prepare_images(
        [uri(Image.new("RGB", (10, 20))), uri(Image.new("RGB", (30, 40)))], LIMITS
    )
    assert (first.original, second.original) == ((10, 20), (30, 40))


@pytest.mark.parametrize(
    "bad",
    [
        "not a data uri",
        "data:image/png;base64,@@@@",
        "data:image/png;base64," + base64.b64encode(b"garbage").decode(),
        "data:image/gif;base64,R0lGODlhAQABAAAAACw=",
        "data:text/plain;base64,aGk=",
        5,
        None,
    ],
)
def test_invalid_images_are_image_invalid(bad: object) -> None:
    with pytest.raises(OcrError) as caught:
        prepare_images([bad], LIMITS)
    assert caught.value.code in {"image_invalid", "image_too_large"}


def test_media_type_must_match_the_content_and_the_allowlist() -> None:
    png_as_jpeg = uri(Image.new("RGB", (10, 10)), "PNG", media="image/jpeg")
    with pytest.raises(OcrError) as caught:
        prepare_images([png_as_jpeg], LIMITS)
    assert caught.value.code == "image_invalid"
    with pytest.raises(OcrError):
        prepare_images(
            [uri(Image.new("RGB", (10, 10)))],
            with_limits(allowed_media_types=frozenset({"image/jpeg"})),
        )


def test_pixel_and_byte_limits_are_refused_before_decoding() -> None:
    with pytest.raises(OcrError) as caught:
        prepare_images([uri(Image.new("RGB", (300, 300)))], LIMITS)
    assert caught.value.code == "image_too_large"
    with pytest.raises(OcrError) as caught:
        prepare_images([uri(Image.new("RGB", (60, 40)))], with_limits(max_image_bytes=20))
    assert caught.value.code == "image_too_large"


def test_animated_images_are_refused() -> None:
    frames = [Image.new("RGB", (10, 10), (index * 40, 0, 0)) for index in range(3)]
    buffer = io.BytesIO()
    frames[0].save(buffer, format="WEBP", save_all=True, append_images=frames[1:], duration=50)
    data = "data:image/webp;base64," + base64.b64encode(buffer.getvalue()).decode()
    with pytest.raises(OcrError) as caught:
        prepare_images([data], LIMITS)
    assert caught.value.code == "image_invalid"


def test_the_first_bad_image_rejects_the_whole_request() -> None:
    with pytest.raises(OcrError):
        prepare_images([uri(Image.new("RGB", (10, 10))), "data:image/png;base64,AAAA"], LIMITS)
