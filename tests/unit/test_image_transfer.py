"""Provider-neutral VLM image transfer fit (run 439, ``req-gen-02``)."""

from __future__ import annotations

import hashlib
import io
from typing import Any

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from PIL import Image
from pydantic import ValidationError

from image_correction.image_transfer import (
    IMAGE_TRANSFER_TOTAL_UNFITTABLE,
    IMAGE_TRANSFER_UNDECODABLE,
    IMAGE_TRANSFER_UNFITTABLE,
    ImageTransferError,
    ImageTransferSettings,
    encode_png,
    fit_decoded,
    fit_encoded_image,
    fit_total,
)

RAW: dict[str, Any] = {
    "max_transfer_bytes": 200_000,
    "max_edge_px": 4096,
    "min_edge_px": 64,
    "max_aspect_error": 0.01,
}


def bound(**updates: Any) -> ImageTransferSettings:
    return ImageTransferSettings.model_validate({**RAW, **updates})


def noisy(width: int, height: int, seed: int = 7) -> Image.Image:
    rng = np.random.default_rng(seed)
    array = rng.integers(0, 256, size=(height, width, 3), dtype=np.uint8)
    return Image.fromarray(array, "RGB")


def as_png(image: Image.Image) -> bytes:
    return encode_png(image)


def aspect_error(original: tuple[int, int], sent: tuple[int, int]) -> float:
    return abs((sent[0] / sent[1]) / (original[0] / original[1]) - 1)


@pytest.mark.parametrize(
    "key,override,invalid",
    [
        ("max_transfer_bytes", 3_000_000, 0),
        ("max_edge_px", 2000, 0),
        ("min_edge_px", 32, 0),
        ("max_aspect_error", 0.05, 0.0),
        ("max_aspect_error", 0.05, 1.0),
        ("max_aspect_error", 0.05, float("nan")),
    ],
)
def test_every_setting_has_a_non_default_override_and_a_refusal(
    key: str, override: Any, invalid: Any
) -> None:
    assert getattr(bound(**{key: override}), key) == override
    with pytest.raises(ValidationError):
        bound(**{key: invalid})


@pytest.mark.parametrize("missing", sorted(RAW))
def test_a_missing_setting_is_refused(missing: str) -> None:
    raw = {key: value for key, value in RAW.items() if key != missing}
    with pytest.raises(ValidationError, match="explicitly"):
        ImageTransferSettings.model_validate(raw)


def test_an_unknown_or_wrongly_typed_setting_is_refused() -> None:
    with pytest.raises(ValidationError):
        bound(extra=1)
    with pytest.raises(ValidationError):
        bound(max_transfer_bytes="200000")
    with pytest.raises(ValidationError):
        bound(max_transfer_bytes=True)
    with pytest.raises(ValidationError, match="min_edge_px"):
        bound(min_edge_px=5000)


def test_an_image_within_the_bound_passes_through_unchanged() -> None:
    data = as_png(Image.new("RGB", (64, 32), "red"))
    sent = fit_encoded_image(data, "image/png", bound())
    assert sent.data == data and sent.media_type == "image/png"
    assert (sent.width, sent.height) == (64, 32)
    digest = hashlib.sha256(data).hexdigest()
    assert sent.record.original_sha256 == sent.record.transfer_sha256 == digest
    assert not sent.record.scaled


def test_an_oversized_image_is_scaled_uniformly_and_both_digests_are_recorded() -> None:
    with noisy(600, 400) as image:
        data = as_png(image)
    assert len(data) > RAW["max_transfer_bytes"]
    sent = fit_encoded_image(data, "image/png", bound())
    assert len(sent.data) <= RAW["max_transfer_bytes"]
    assert sent.media_type == "image/png"
    assert max(sent.width, sent.height) < 600
    assert aspect_error((600, 400), (sent.width, sent.height)) <= 0.01
    with Image.open(io.BytesIO(sent.data)) as decoded:
        assert decoded.size == (sent.width, sent.height)
    record = sent.record.as_dict()
    assert record["original_sha256"] == hashlib.sha256(data).hexdigest()
    assert record["transfer_sha256"] == hashlib.sha256(sent.data).hexdigest()
    assert record["original_sha256"] != record["transfer_sha256"]
    assert record["original_bytes"] == len(data) and record["transfer_bytes"] == len(sent.data)
    assert (record["original_width"], record["original_height"]) == (600, 400)
    assert record["transfer_scaled"] is True


def test_the_byte_bound_is_inclusive() -> None:
    with noisy(200, 100) as image:
        data = as_png(image)
    exact = fit_encoded_image(data, "image/png", bound(max_transfer_bytes=len(data)))
    assert exact.data == data
    over = fit_encoded_image(data, "image/png", bound(max_transfer_bytes=len(data) - 1))
    assert over.data != data and len(over.data) <= len(data) - 1
    # The decoded fit (the Claude path) has the same inclusive bound.
    with noisy(200, 100) as image:
        same = fit_decoded(image, bound(max_transfer_bytes=len(data)), encode=as_png)
        smaller = fit_decoded(image, bound(max_transfer_bytes=len(data) - 1), encode=as_png)
    assert (same.width, same.height) == (200, 100)
    assert smaller.width < 200


def test_the_edge_cap_scales_a_small_file_down_to_the_cap_without_a_crop() -> None:
    data = as_png(Image.new("RGB", (1000, 500), "blue"))
    sent = fit_encoded_image(data, "image/png", bound(), edge_cap=400)
    assert (sent.width, sent.height) == (400, 200)


def test_an_image_is_never_upscaled() -> None:
    with Image.new("RGB", (100, 50), "green") as image:
        fitted = fit_decoded(image, bound(), encode=as_png)
    assert (fitted.width, fitted.height) == (100, 50)


def test_an_image_that_cannot_fit_above_the_floor_is_refused_with_a_closed_code() -> None:
    with noisy(300, 300) as image:
        data = as_png(image)
    with pytest.raises(ImageTransferError) as caught:
        fit_encoded_image(data, "image/png", bound(max_transfer_bytes=2_000, min_edge_px=200))
    assert caught.value.code == IMAGE_TRANSFER_UNFITTABLE
    message = str(caught.value)
    assert "300" not in message and hashlib.sha256(data).hexdigest() not in message


def test_extreme_aspect_that_cannot_keep_the_ratio_is_refused_not_distorted() -> None:
    # 1500x1: any smaller long edge has a 1-pixel short side, a ratio error far over 1%.
    with Image.new("RGB", (1500, 1), "white") as image:
        fitted = fit_decoded(image, bound(max_edge_px=4096), encode=as_png)
        assert (fitted.width, fitted.height) == (1500, 1)
        with pytest.raises(ImageTransferError):
            fit_decoded(image, bound(), encode=as_png, edge_cap=1000)
    # 1000x3 can still be scaled uniformly to 333x1 (error 0.1%), so it is not refused.
    with Image.new("RGB", (1000, 3), "white") as image:
        fitted = fit_decoded(image, bound(), encode=as_png, edge_cap=500)
        assert aspect_error((1000, 3), (fitted.width, fitted.height)) <= 0.01


def test_opaque_bytes_within_the_bound_pass_through_and_over_the_bound_are_refused() -> None:
    opaque = b"\x89PNG\r\n\x1a\ntest-image"
    sent = fit_encoded_image(opaque, "image/png", bound())
    assert sent.data == opaque and (sent.width, sent.height) == (0, 0)
    with pytest.raises(ImageTransferError) as caught:
        fit_encoded_image(opaque, "image/png", bound(max_transfer_bytes=4))
    assert caught.value.code == IMAGE_TRANSFER_UNDECODABLE


def test_exif_orientation_is_applied_when_an_image_is_re_encoded() -> None:
    with noisy(300, 200) as image:
        exif = Image.Exif()
        exif[274] = 6
        with io.BytesIO() as output:
            image.save(output, format="JPEG", quality=100, exif=exif)
            data = output.getvalue()
    sent = fit_encoded_image(data, "image/jpeg", bound(max_transfer_bytes=30_000))
    assert sent.height > sent.width
    # The record binds the original in the oriented (displayed) frame, so its aspect is derivable.
    record = sent.record
    assert (record.original_width, record.original_height) == (200, 300)
    assert (record.transfer_width, record.transfer_height) == (sent.width, sent.height)
    assert aspect_error((200, 300), (sent.width, sent.height)) <= 0.01
    assert record.scaled is True and 0 < record.scale < 1


def _mode_array(mode: str, width: int, height: int, seed: int) -> Image.Image:
    rng = np.random.default_rng(seed)
    if mode == "I;16":
        values = rng.integers(0, 65_536, size=(height, width), dtype=np.uint16)
        return Image.fromarray(values)
    if mode == "P":
        return noisy(width, height, seed).convert("P", palette=Image.Palette.ADAPTIVE, colors=64)
    channels = {"L": 1, "LA": 2, "RGBA": 4, "CMYK": 4}[mode]
    shape = (height, width) if channels == 1 else (height, width, channels)
    return Image.fromarray(rng.integers(0, 256, size=shape, dtype=np.uint8), mode)


@settings(max_examples=60, deadline=None)
@given(
    mode=st.sampled_from(["L", "LA", "P", "RGBA", "I;16", "CMYK"]),
    orientation=st.integers(1, 8),
    width=st.integers(8, 400),
    height=st.integers(8, 400),
    limit=st.integers(400, 40_000),
    seed=st.integers(0, 3),
)
def test_every_mode_and_orientation_keeps_the_record_aspect_and_tone(
    mode: str, orientation: int, width: int, height: int, limit: int, seed: int
) -> None:
    exif = Image.Exif()
    exif[274] = orientation
    # Only the admitted media types: PNG, and JPEG for CMYK (PNG cannot store it).
    format_name = "JPEG" if mode == "CMYK" else "PNG"
    with _mode_array(mode, width, height, seed) as image, io.BytesIO() as output:
        image.save(output, format=format_name, exif=exif)
        data = output.getvalue()
    expected = (height, width) if orientation in (5, 6, 7, 8) else (width, height)
    configured = bound(max_transfer_bytes=limit, min_edge_px=1, max_edge_px=1200)
    try:
        sent = fit_encoded_image(data, f"image/{format_name.lower()}", configured)
    except ImageTransferError as error:
        assert error.code == IMAGE_TRANSFER_UNFITTABLE
        return
    record = sent.record
    assert (record.original_width, record.original_height) == expected
    assert (record.transfer_width, record.transfer_height) == (sent.width, sent.height)
    assert record.original_bytes == len(data) and record.transfer_bytes == len(sent.data)
    if sent.data == data:
        return  # Passed through unchanged: nothing was re-encoded or oriented.
    assert len(sent.data) <= limit
    assert aspect_error(expected, (sent.width, sent.height)) <= 0.01
    with Image.open(io.BytesIO(sent.data)) as decoded:
        assert decoded.size == (sent.width, sent.height)
        assert ("A" in decoded.getbands()) == (mode in {"LA", "RGBA"})
        if mode == "I;16":
            # A value-range rescale, not a clip: the mean of a uniform 16-bit image stays mid-scale.
            assert 100 <= float(np.asarray(decoded.convert("L")).mean()) <= 155


@settings(max_examples=40, deadline=None)
@given(
    width=st.integers(1, 1500),
    height=st.integers(1, 1500),
    limit=st.integers(300, 60_000),
    floor=st.integers(1, 64),
    cap=st.one_of(st.none(), st.integers(1, 1200)),
    seed=st.integers(0, 3),
)
def test_a_result_fits_the_bound_or_is_refused_never_distorted_or_enlarged(
    width: int, height: int, limit: int, floor: int, cap: int | None, seed: int
) -> None:
    configured = bound(max_transfer_bytes=limit, min_edge_px=floor, max_edge_px=1200)
    with noisy(width, height, seed) as image:
        try:
            fitted = fit_decoded(image, configured, encode=as_png, edge_cap=cap)
        except ImageTransferError as error:
            assert error.code == IMAGE_TRANSFER_UNFITTABLE
            return
    assert len(fitted.data) <= limit
    assert fitted.width <= width and fitted.height <= height
    assert max(fitted.width, fitted.height) <= min(1200, cap or 1200)
    assert aspect_error((width, height), (fitted.width, fitted.height)) <= 0.01
    if (fitted.width, fitted.height) != (width, height):
        assert max(fitted.width, fitted.height) >= floor
    with Image.open(io.BytesIO(fitted.data)) as decoded:
        assert decoded.size == (fitted.width, fitted.height)


def vision_payload() -> dict[str, Any]:
    from tests.config_factories import managed_vision_payload

    return {**managed_vision_payload()}


@pytest.mark.parametrize(
    "key,override,invalid",
    [
        ("max_transfer_bytes", 3_000_000, 0),
        ("max_edge_px", 2000, 0),
        ("min_edge_px", 100, 0),
        ("max_aspect_error", 0.05, 1.5),
    ],
)
def test_the_vision_profile_value_has_an_override_and_a_refusal(
    key: str, override: Any, invalid: Any
) -> None:
    from image_correction.config import VisionSettings

    payload = vision_payload()
    payload["image_transfer"] = {**payload["image_transfer"], key: override}
    assert getattr(VisionSettings.model_validate(payload).image_transfer, key) == override
    payload["image_transfer"] = {**payload["image_transfer"], key: invalid}
    with pytest.raises(ValidationError):
        VisionSettings.model_validate(payload)


def test_the_vision_profile_refuses_a_missing_block_and_a_bound_over_the_image_budget() -> None:
    from image_correction.config import VisionSettings

    payload = vision_payload()
    payload.pop("image_transfer")
    with pytest.raises(ValidationError, match="explicitly"):
        VisionSettings.model_validate(payload)
    payload = vision_payload()
    payload["max_image_bytes"] = 1_000_000
    payload["max_total_image_bytes"] = 1_000_000
    payload["image_transfer"] = {**payload["image_transfer"], "max_transfer_bytes": 1_000_001}
    with pytest.raises(ValidationError, match="per-image byte budget"):
        VisionSettings.model_validate(payload)


@settings(max_examples=200, deadline=None)
@given(
    sizes=st.lists(st.integers(1, 5_000), min_size=1, max_size=6),
    budget=st.integers(1, 20_000),
    fixed=st.integers(0, 2_000),
)
def test_fit_total_keeps_every_image_within_the_total_and_above_an_equal_share(
    sizes: list[int], budget: int, fixed: int
) -> None:
    def refit(index: int, share: int) -> int:
        return min(sizes[index], share)

    try:
        fitted = fit_total(sizes, size_of=int, refit=refit, budget=budget, fixed_bytes=fixed)
    except ImageTransferError as error:
        assert error.code == IMAGE_TRANSFER_TOTAL_UNFITTABLE
        # Refused only when the set is over the bound and the room is under a byte per image.
        assert sum(sizes) + fixed > budget
        return
    assert len(fitted) == len(sizes)  # None dropped.
    assert sum(fitted) + fixed <= budget
    equal_share = (budget - fixed) // len(sizes)
    for original, kept in zip(sizes, fitted, strict=True):
        assert kept <= original
        # No image is scaled below what an exact proportional share needs.
        assert kept >= min(original, equal_share)
    assert fitted == fit_total(sizes, size_of=int, refit=refit, budget=budget, fixed_bytes=fixed)


def test_fit_total_gives_the_room_a_small_image_leaves_to_the_large_one() -> None:
    sizes = [1_400, 30]
    # The equal share of 700 over two images is 350; the 30-byte image leaves 320 to the other.
    fitted = fit_total(
        sizes, size_of=int, refit=lambda index, share: min(sizes[index], share), budget=700
    )
    assert fitted == [670, 30]


@settings(max_examples=25, deadline=None)
@given(
    shapes=st.lists(st.tuples(st.integers(40, 260), st.integers(40, 260)), min_size=2, max_size=4),
    budget=st.integers(6_000, 60_000),
)
def test_a_jointly_fitted_set_keeps_the_aspect_and_each_long_edge_above_the_equal_share(
    shapes: list[tuple[int, int]], budget: int
) -> None:
    configured = bound(max_transfer_bytes=budget, min_edge_px=1, max_edge_px=1200)
    sources = []
    for index, (width, height) in enumerate(shapes):
        with noisy(width, height, index) as image:
            sources.append(as_png(image))

    def at(index: int, share: int) -> Any:
        narrowed = configured.model_copy(update={"max_transfer_bytes": share})
        return fit_encoded_image(sources[index], "image/png", narrowed)

    try:
        fitted = fit_total(
            [fit_encoded_image(data, "image/png", configured) for data in sources],
            size_of=lambda item: len(item.data),
            refit=at,
            budget=budget,
        )
    except ImageTransferError as error:
        assert error.code == IMAGE_TRANSFER_TOTAL_UNFITTABLE
        return
    assert sum(len(item.data) for item in fitted) <= budget
    equal = budget // len(shapes)
    for index, (width, height) in enumerate(shapes):
        item = fitted[index]
        # 1e-9: float rounding of a ratio that is exactly at the 1% bound.
        assert aspect_error((width, height), (item.width, item.height)) <= 0.01 + 1e-9
        try:
            baseline = at(index, equal)
        except ImageTransferError:
            continue
        assert max(item.width, item.height) >= max(baseline.width, baseline.height)
