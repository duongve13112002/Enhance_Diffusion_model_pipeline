"""CPU checks for exact-source orientation and consented reference derivatives."""

from __future__ import annotations

import hashlib
import io
from pathlib import Path
from typing import Any

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image, ImageOps
from pydantic import ValidationError

from image_correction.config import (
    GEMINI_INLINE_REQUEST_BYTE_LIMIT,
    EditorSettings,
    GeminiEditorSettings,
    LocalEditorSettings,
    OpenAIImagesEditorSettings,
)
from image_correction.editor_reference_transfer import (
    ConsentedReference,
    EditorReferenceTransferSettings,
    fit_editor_references,
)
from image_correction.editor_source_media import orient_edit_source, validate_edit_support
from image_correction.image_headers import ImagePixelBoundError
from image_correction.openai_image_settings import OpenAIImageSettings

BASE_TRANSFER = {
    "max_edge_px": 48,
    "min_edge_px": 1,
    "max_pixels": 1536,
    "max_transfer_bytes": 8_192,
    "max_total_transfer_bytes": 16_384,
    "max_original_bytes": 65_536,
    "max_decode_pixels": 9_216,
    "max_total_decode_pixels": 18_432,
    "max_aspect_error": 0.04,
}


def _png(image: Image.Image, orientation: int = 1) -> bytes:
    exif = Image.Exif()
    exif[274] = orientation
    with io.BytesIO() as target:
        image.save(target, format="PNG", exif=exif)
        return target.getvalue()


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _fit(
    images: list[bytes], *, overrides: dict[str, Any] | None = None, **destination: Any
) -> Any:
    settings = EditorReferenceTransferSettings.model_validate(BASE_TRANSFER | (overrides or {}))
    caps = {
        "destination_image_bytes": 8_192,
        "destination_set_bytes": 16_384,
        "destination_pixels": 9_216,
    }
    return fit_editor_references(
        [ConsentedReference(data, _sha(data)) for data in images], settings, **(caps | destination)
    )


@given(
    orientation=st.integers(min_value=1, max_value=8),
    width=st.integers(min_value=3, max_value=12),
    height=st.integers(min_value=3, max_value=12),
)
def test_orientation_is_the_exact_displayed_frame(
    orientation: int, width: int, height: int
) -> None:
    with Image.new("RGBA", (width, height), (20, 30, 40, 50)) as image:
        image.putpixel((0, 0), (200, 190, 180, 170))
        data = _png(image, orientation)
    exact = orient_edit_source(data, "preserve_bytes", max_image_pixels=144)
    upright = orient_edit_source(data, "upright", max_image_pixels=144)
    assert exact.data == data
    assert exact.record.sent_size == (width, height)
    assert upright.record.original_sha256 == _sha(data)
    assert upright.record.sent_sha256 == _sha(upright.data)
    assert upright.record.exif_orientation == orientation
    with (
        Image.open(io.BytesIO(data)) as original,
        ImageOps.exif_transpose(original) as expected,
        Image.open(io.BytesIO(upright.data)) as actual,
    ):
        assert actual.size == upright.record.displayed_size == expected.size
        assert actual.tobytes() == expected.tobytes()
        assert actual.getexif().get(274, 1) == 1


@pytest.mark.parametrize("policy", ["preserve_bytes", "upright"])
def test_invalid_orientation_and_wrong_mask_geometry_are_refused(policy: Any) -> None:
    with Image.new("RGB", (4, 8)) as image:
        with pytest.raises(ValueError, match="orientation"):
            orient_edit_source(_png(image, 9), policy, max_image_pixels=64)
        good = orient_edit_source(_png(image, 6), policy, max_image_pixels=64)
    with Image.new("L", (4, 8)) as mask, pytest.raises(ValueError, match="geometry"):
        validate_edit_support(_png(mask), good.record, max_image_pixels=64)
    with Image.new("L", (8, 4)) as mask:
        if policy == "preserve_bytes":
            with pytest.raises(ValueError, match="encoded edit source geometry"):
                validate_edit_support(_png(mask), good.record, max_image_pixels=64)
        validate_edit_support(
            _png(mask), good.record, max_image_pixels=64, encoded_source_required=False
        )
        with pytest.raises(ValueError, match="orientation"):
            validate_edit_support(
                _png(mask, 3), good.record, max_image_pixels=64, encoded_source_required=False
            )


@pytest.mark.parametrize("key", BASE_TRANSFER)
def test_every_reference_transfer_key_is_required_and_strict(key: str) -> None:
    without_key = {name: value for name, value in BASE_TRANSFER.items() if name != key}
    with pytest.raises(ValidationError):
        EditorReferenceTransferSettings.model_validate(without_key)
    with pytest.raises(ValidationError):
        EditorReferenceTransferSettings.model_validate(BASE_TRANSFER | {key: "invalid"})


def _editor_profile(schema: Any) -> dict[str, Any]:
    root = Path(__file__).resolve().parents[2]
    with (root / "configs" / "dev.yaml").open(encoding="utf-8") as profile:
        editor = yaml.safe_load(profile)["editor"]
    with (root / "configs" / "overlays" / "openai-image.example.yaml").open(
        encoding="utf-8"
    ) as profile:
        hosted = yaml.safe_load(profile)["openai_image"]
    samples = {
        LocalEditorSettings: editor["local"],
        GeminiEditorSettings: editor["gemini"],
        OpenAIImagesEditorSettings: next(iter(editor["openai_images_routes"].values())),
        OpenAIImageSettings: hosted,
    }
    return samples[schema]


@pytest.mark.parametrize(
    "schema",
    [LocalEditorSettings, GeminiEditorSettings, OpenAIImagesEditorSettings, OpenAIImageSettings],
)
def test_editor_profiles_reject_missing_and_invalid_orientation(schema: Any) -> None:
    original = _editor_profile(schema)
    assert schema.model_validate(original).edit_source_orientation in ("preserve_bytes", "upright")
    omitted = {key: value for key, value in original.items() if key != "edit_source_orientation"}
    with pytest.raises(ValidationError, match=r"explicitly|edit_source_orientation"):
        schema.model_validate(omitted)
    with pytest.raises(ValidationError, match="edit_source_orientation"):
        schema.model_validate(original | {"edit_source_orientation": "rotate_everything"})


@pytest.mark.parametrize(
    "schema", [GeminiEditorSettings, OpenAIImagesEditorSettings, OpenAIImageSettings]
)
def test_editor_profiles_require_the_matching_reference_transfer_block(schema: Any) -> None:
    original = _editor_profile(schema)
    omitted = {key: value for key, value in original.items() if key != "reference_transfer"}
    with pytest.raises(ValidationError, match=r"explicitly|reference_transfer"):
        schema.model_validate(omitted)
    invalid = BASE_TRANSFER if schema is OpenAIImagesEditorSettings else None
    with pytest.raises(ValidationError, match="reference_transfer"):
        schema.model_validate(original | {"reference_transfer": invalid})


def test_gemini_profile_requires_a_positive_input_pixel_limit() -> None:
    original = _editor_profile(GeminiEditorSettings)
    omitted = {key: value for key, value in original.items() if key != "max_input_pixels"}
    with pytest.raises(ValidationError, match=r"explicitly|max_input_pixels"):
        GeminiEditorSettings.model_validate(omitted)
    with pytest.raises(ValidationError, match="max_input_pixels"):
        GeminiEditorSettings.model_validate(original | {"max_input_pixels": 0})


def test_gemini_profile_refuses_reference_budget_beyond_inline_capacity() -> None:
    original = _editor_profile(GeminiEditorSettings)
    settings = GeminiEditorSettings.model_validate(original)
    too_large = GEMINI_INLINE_REQUEST_BYTE_LIMIT // 4 * 3 + 1
    with pytest.raises(ValidationError, match="reference_transfer exceeds"):
        GeminiEditorSettings.model_validate(
            original
            | {
                "reference_transfer": settings.reference_transfer.model_dump()
                | {"max_total_transfer_bytes": too_large}
            }
        )


def test_managed_images_binding_refuses_different_orientation_than_listener() -> None:
    root = Path(__file__).resolve().parents[2]
    with (root / "configs" / "dev.yaml").open(encoding="utf-8") as profile:
        editor = yaml.safe_load(profile)["editor"]
    selected = EditorSettings.model_validate(editor)
    route_id, binding = next(
        (route_id, binding)
        for route_id, binding in selected.openai_images_routes.items()
        if selected.managed_listener_for(binding) is not None
    )
    editor["openai_images_routes"][route_id]["edit_source_orientation"] = (
        "upright" if binding.edit_source_orientation == "preserve_bytes" else "preserve_bytes"
    )
    with pytest.raises(ValidationError, match="orientation differs"):
        EditorSettings.model_validate(editor)


def test_hosted_fit_keeps_the_exact_pixel_bounded_pair() -> None:
    original = _png(Image.new("RGB", (3235, 1809)))
    (fitted,) = _fit(
        [original],
        overrides={
            "max_edge_px": 2048,
            "max_pixels": 1048576,
            "max_decode_pixels": 16777216,
            "max_total_decode_pixels": 16777216,
        },
        destination_pixels=1048576,
    )
    assert (fitted.width, fitted.height) == (1369, 765)


def test_hosted_fit_uses_the_destination_grid_without_growing_the_reference() -> None:
    original = _png(Image.new("RGB", (96, 48)))
    (fitted,) = _fit([original], destination_pixels=111, destination_size_multiple=4)
    assert (fitted.width, fitted.height) == (8, 4)
    with pytest.raises(ValueError):
        _fit([original], destination_pixels=111, destination_size_multiple=8)


def test_hosted_fit_keeps_order_and_rederives_from_original_bytes() -> None:
    red = _png(Image.new("RGB", (96, 48), "red"))
    blue = _png(Image.new("RGB", (24, 48), "blue"))
    first, second = _fit([red, blue], overrides={"max_edge_px": 24})
    assert (first.width, first.height) == (24, 12)
    assert (second.width, second.height) == (12, 24)
    assert [item.record.original_sha256 for item in (first, second)] == [_sha(red), _sha(blue)]
    assert [item.record.transfer_sha256 for item in (first, second)] == [
        _sha(first.data),
        _sha(second.data),
    ]
    with pytest.raises(ValueError, match="consent digest"):
        fit_editor_references(
            [ConsentedReference(first.data, _sha(red))],
            EditorReferenceTransferSettings.model_validate(BASE_TRANSFER),
            destination_image_bytes=8_192,
            destination_set_bytes=16_384,
            destination_pixels=9_216,
        )


def test_hosted_fit_enforces_original_decoded_and_destination_limits() -> None:
    source = _png(Image.new("RGB", (96, 48)))
    with pytest.raises(ValueError, match="original reference bytes"):
        _fit([source], overrides={"max_original_bytes": len(source) - 1})
    with pytest.raises(ValueError, match="configured bound"):
        _fit([source], overrides={"max_decode_pixels": 4096})
    with pytest.raises(ValueError, match="pixels exceed"):
        _fit([source, source, source], overrides={"max_total_decode_pixels": 10_000})
    (fitted,) = _fit([source], destination_pixels=72, destination_edge=20)
    assert fitted.width * fitted.height <= 72
    assert fitted.width == 2 * fitted.height
    with pytest.raises(ValueError):
        _fit([source], destination_set_bytes=1)


def test_configured_area_minimum_size_and_ratio_limit_the_fit() -> None:
    source = _png(Image.new("RGB", (96, 48)))
    (fitted,) = _fit([source], overrides={"max_pixels": 72})
    assert (fitted.width, fitted.height) == (12, 6)
    with pytest.raises(ValueError):
        _fit([source], overrides={"max_pixels": 72, "min_edge_px": 13})
    source = _png(Image.new("RGB", (9, 4)))
    with pytest.raises(ValueError, match="aspect"):
        _fit([source], overrides={"max_edge_px": 4, "max_aspect_error": 0.02})
    (fitted,) = _fit([source], overrides={"max_edge_px": 4, "max_aspect_error": 0.15})
    assert (fitted.width, fitted.height) == (4, 2)


def test_configured_image_and_set_bytes_change_the_sent_roster() -> None:
    # Exercise a real PNG encoding size with deterministic high-variation pixels.
    pixels = bytes((index * index >> 3) % 256 for index in range(96 * 48 * 3))
    source = _png(Image.frombytes("RGB", (96, 48), pixels))
    (before,) = _fit([source])
    (after,) = _fit([source], overrides={"max_transfer_bytes": 160})
    group = _fit(
        [source, source],
        overrides={"max_transfer_bytes": 160, "max_total_transfer_bytes": 160},
    )
    assert len(after.data) <= 160 < len(before.data)
    assert len(group) == 2 and sum(len(item.data) for item in group) <= 160


def test_webp_canvas_budget_is_checked_before_pillow_opens(monkeypatch: pytest.MonkeyPatch) -> None:
    body = b"\0" * 4 + (4095).to_bytes(3, "little") * 2
    chunks = b"WEBPVP8X" + len(body).to_bytes(4, "little") + body
    image = b"RIFF" + len(chunks).to_bytes(4, "little") + chunks

    def no_open(*args: Any, **kwargs: Any) -> Any:
        pytest.fail("Pillow opened a WebP canvas above the decode bound")

    monkeypatch.setattr(Image, "open", no_open)
    with pytest.raises(ImagePixelBoundError):
        _fit([image])
