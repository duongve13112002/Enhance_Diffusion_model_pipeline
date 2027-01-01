"""Decision 1217 transfer of an ordered, already-authorized hosted editor roster."""

from __future__ import annotations

import hashlib
import io
import warnings
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Self

from PIL import Image
from pydantic import Field, StrictInt, model_validator

from .image_headers import read_encoded_image_header
from .image_transfer import ImageTransferSettings, TransferredImage, fit_encoded_image, fit_total


class EditorReferenceTransferSettings(ImageTransferSettings):
    """Explicit admission and derivative limits for a hosted edit."""

    max_original_bytes: StrictInt = Field(ge=1)
    max_decode_pixels: StrictInt = Field(ge=1)
    max_total_decode_pixels: StrictInt = Field(ge=1)
    max_pixels: StrictInt = Field(ge=1)
    max_total_transfer_bytes: StrictInt = Field(ge=1)

    @model_validator(mode="after")
    def coherent_editor_bounds(self) -> Self:
        if self.max_pixels > self.max_decode_pixels:
            raise ValueError("reference transfer pixels exceed the original decode bound")
        if self.max_decode_pixels > self.max_total_decode_pixels:
            raise ValueError("the reference decode set bound is below the per-image bound")
        if self.max_transfer_bytes > self.max_total_transfer_bytes:
            raise ValueError("the reference transfer set bound is below the per-image bound")
        return self

    def check_destination(self, *, image_bytes: int, set_bytes: int, pixels: int) -> None:
        if (
            self.max_transfer_bytes > image_bytes
            or self.max_total_transfer_bytes > set_bytes
            or self.max_pixels > pixels
        ):
            raise ValueError("reference_transfer exceeds the destination image bounds")


@dataclass(frozen=True, slots=True)
class ConsentedReference:
    """Caller-bound exact original bytes and their ordered consent digest."""

    data: bytes = field(repr=False)
    sha256: str


def fit_editor_references(
    originals: Sequence[ConsentedReference],
    settings: EditorReferenceTransferSettings,
    *,
    destination_image_bytes: int,
    destination_set_bytes: int,
    destination_pixels: int,
    destination_edge: int | None = None,
    destination_size_multiple: int = 1,
    destination_aspect_error: float | None = None,
) -> tuple[TransferredImage, ...]:
    """Fit every reference, or refuse the entire roster. The caller owns authorization."""
    from .reference_downscale import ReferenceDownscaleError, planned_reference_size

    if sum(len(item.data) for item in originals) > settings.max_original_bytes:
        raise ValueError("original reference bytes exceed the configured set bound")
    sizes = []
    decoded_pixels = 0
    edge = (
        settings.max_edge_px
        if destination_edge is None
        else min(settings.max_edge_px, destination_edge)
    )
    pixels = min(settings.max_pixels, destination_pixels)
    aspect_error = (
        settings.max_aspect_error
        if destination_aspect_error is None
        else min(settings.max_aspect_error, destination_aspect_error)
    )
    for item in originals:
        if hashlib.sha256(item.data).hexdigest() != item.sha256:
            raise ValueError("reference bytes differ from the consent digest")
        header = read_encoded_image_header(item.data, max_image_pixels=settings.max_decode_pixels)
        decoded_pixels += header.width * header.height
        if decoded_pixels > settings.max_total_decode_pixels:
            raise ValueError("original reference pixels exceed the configured set bound")
        target = planned_reference_size(
            header.width,
            header.height,
            pixels,
            destination_size_multiple,
            aspect_error,
            long_side=edge,
        )
        sizes.append((header, target))

    def fit(index: int, byte_limit: int) -> TransferredImage:
        item = originals[index]
        header, target = sizes[index]
        edge_cap = max(target)

        def size_at_edge(limit: int) -> tuple[int, int] | None:
            if limit >= edge_cap:
                return target
            if destination_size_multiple > 1 and limit % destination_size_multiple:
                return None
            try:
                return planned_reference_size(
                    header.width,
                    header.height,
                    pixels,
                    destination_size_multiple,
                    aspect_error,
                    long_side=limit,
                )
            except ReferenceDownscaleError:
                return None

        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            # The general fitter can return opaque bytes. Hosted editors require a decoded still.
            try:
                with Image.open(io.BytesIO(item.data)) as opened:
                    opened.verify()
                with Image.open(io.BytesIO(item.data)) as opened:
                    opened.load()
            except (
                OSError,
                SyntaxError,
                Image.DecompressionBombWarning,
                Image.DecompressionBombError,
            ):
                raise ValueError("original reference cannot be decoded") from None
            image = fit_encoded_image(
                item.data,
                header.media_type,
                settings.model_copy(update={"max_transfer_bytes": byte_limit}),
                edge_cap=edge_cap,
                size_at_edge=size_at_edge,
            )
        out = read_encoded_image_header(image.data, max_image_pixels=pixels)
        ratio_error = abs(out.width * header.height / (out.height * header.width) - 1)
        if (
            max(out.width, out.height) > edge
            or out.width > header.width
            or out.height > header.height
            or ratio_error > aspect_error
            or len(image.data) > byte_limit
        ):
            raise ValueError("reference derivative exceeds a transfer bound")
        return image

    per_image = min(settings.max_transfer_bytes, destination_image_bytes)
    fitted = fit_total(
        [fit(index, per_image) for index in range(len(originals))],
        size_of=lambda item: len(item.data),
        refit=fit,
        budget=min(settings.max_total_transfer_bytes, destination_set_bytes),
    )
    return tuple(fitted)
