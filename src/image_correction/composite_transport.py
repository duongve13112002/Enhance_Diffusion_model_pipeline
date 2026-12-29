"""Build the edit request a composite route actually sends (R2 WP12-A2 decisions 30, 35).

A ``deterministic_composite`` route may dilate the reviewed support mask
(``mask_dilation_px``) and bound the longest side sent to the editor
(``max_resolution``). This module derives the sent request from the reviewed request:

* the editor mask or region guide is the dilated mask (nearest-neighbour resized);
* a source larger than ``max_resolution`` is downscaled with bicubic, aspect ratio kept
  and both sides rounded down to the route's size multiple, and re-encoded as a lossless
  PNG that carries the source colour metadata; references follow the same rule;
* region bindings are rebound to the sent source digest.

The composite then restores the candidate to the exact source canvas (bicubic) and takes
its pixels only inside the dilated mask, so outside pixels stay the source's own.
Without either setting the reviewed request is sent unchanged.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from PIL import Image, ImageChops

from image_correction.auto_reference_access import (
    AutomaticReferenceImage,
    transformed_reference,
)
from image_correction.contracts import ImageSize
from image_correction.deterministic_composite import (
    CompositeCode,
    CompositeRefusalError,
    CompositeResize,
    PreservationStrategy,
    StopPredicate,
    canonical_rgba8,
    decode_support_mask,
    dilate_mask,
    downscaled_png,
    encode_mask_png,
    resize_mask,
    sent_geometry,
)
from image_correction.editor_contracts import (
    CanvasMode,
    CanvasRequest,
    EditorReferenceBinding,
    EditRequest,
    ImageDescriptor,
    ImageMediaType,
    ImagePayload,
    ImageRole,
)

# Suffix of a downscaled image's ID; the reviewed image keeps its own ID.
_SENT_IMAGE_SUFFIX = ".sent"


@dataclass(frozen=True, slots=True)
class SentEdit:
    """What the editor receives and what the composite must use afterwards.

    ``support_mask_png`` is the source-canvas mask the composite and the final check
    use (the dilated mask when ``mask_dilation_px`` is set). ``sent_support_mask_png`` is
    the same mask on the sent canvas, used to verify the raw candidate in sent space.
    """

    request: EditRequest
    support_mask_png: bytes
    reviewed_support_mask_png: bytes | None
    sent_support_mask_png: bytes
    resize: CompositeResize | None
    # Allowed mask (user mask and/or inverted protected masks) a dilated support was clipped back
    # to; None when not clipped.
    dilation_clip_png: bytes | None = None

    @property
    def transformed(self) -> bool:
        return self.reviewed_support_mask_png is not None or self.resize is not None


def _sent_image_id(image_id: str) -> str:
    limit = 128 - len(_SENT_IMAGE_SUFFIX)
    if len(image_id) <= limit:
        return image_id + _SENT_IMAGE_SUFFIX
    digest = hashlib.sha256(image_id.encode("utf-8")).hexdigest()[:16]
    return image_id[: limit - 17] + "-" + digest + _SENT_IMAGE_SUFFIX


def _payload(image_id: str, role: ImageRole, data: bytes, size: tuple[int, int]) -> ImagePayload:
    return ImagePayload(
        descriptor=ImageDescriptor(
            image_id=image_id,
            role=role,
            sha256=hashlib.sha256(data).hexdigest(),
            media_type=ImageMediaType.PNG,
            size=ImageSize(width=size[0], height=size[1]),
            byte_count=len(data),
        ),
        data=data,
    )


def _sent_reference(
    reference: EditorReferenceBinding,
    strategy: PreservationStrategy,
    size_multiple: int,
) -> EditorReferenceBinding:
    assert strategy.max_resolution is not None
    assert strategy.max_image_pixels is not None
    assert strategy.png_compress_level is not None
    size = reference.image.descriptor.size
    target = sent_geometry(size.width, size.height, strategy.max_resolution, size_multiple)
    if target == (size.width, size.height):
        return reference
    replacement: ImagePayload | AutomaticReferenceImage
    sent_image_id = _sent_image_id(reference.image.descriptor.image_id)
    try:
        if isinstance(reference.image, AutomaticReferenceImage):
            # The access layer must bind the configured filter in its private transform.
            replacement = transformed_reference(
                reference.image,
                image_id=sent_image_id,
                algorithm="composite_source",
                composite_source_resample=strategy.source_resample,
                width=target[0],
                height=target[1],
                max_decode_pixels=strategy.max_image_pixels,
                png_compress_level=strategy.png_compress_level,
            )
        else:
            decoded = canonical_rgba8(
                reference.image.data, max_image_pixels=strategy.max_image_pixels, role="source"
            )
            assert strategy.source_resample is not None
            data = downscaled_png(
                decoded,
                target,
                strategy.png_compress_level,
                source_resample=strategy.source_resample,
            )
            descriptor = ImageDescriptor(
                image_id=sent_image_id,
                role=ImageRole.REFERENCE,
                sha256=hashlib.sha256(data).hexdigest(),
                media_type=ImageMediaType.PNG,
                size=ImageSize(width=target[0], height=target[1]),
                byte_count=len(data),
            )
            replacement = ImagePayload(descriptor=descriptor, data=data)
    except CompositeRefusalError as error:
        # A reference that cannot be decoded unambiguously cannot be resampled exactly.
        raise CompositeRefusalError(CompositeCode.RESOLUTION_UNSUPPORTED) from error
    return reference.model_copy(update={"image": replacement})


def _effective_max_resolution(
    strategy_max_resolution: int | None,
    bound_max_resolution: int | None,
) -> int | None:
    if bound_max_resolution is not None and (
        type(bound_max_resolution) is not int or bound_max_resolution < 1
    ):
        raise ValueError("route max resolution is invalid")
    if strategy_max_resolution is None:
        return bound_max_resolution
    if bound_max_resolution is None:
        return strategy_max_resolution
    return min(strategy_max_resolution, bound_max_resolution)


def _validated_max_pixels(max_pixels: int | None) -> int | None:
    if max_pixels is not None and (type(max_pixels) is not int or max_pixels < 1):
        raise ValueError("route max pixels is invalid")
    return max_pixels


def is_planned_sent_source(
    sent_data: bytes,
    reviewed_source: bytes,
    strategy: PreservationStrategy,
    *,
    size_multiple: int,
    max_resolution: int | None = None,
    max_pixels: int | None = None,
) -> bool:
    """Return whether ``sent_data`` is the reviewed source or its planned downscale.

    A downscaling composite route sends :func:`plan_sent_edit`'s configured downscale of
    the reviewed source. Any other image, including another resize of the same
    source, is not the planned one and must be refused before transport.
    """

    effective_max_resolution = _effective_max_resolution(strategy.max_resolution, max_resolution)
    _validated_max_pixels(max_pixels)
    if sent_data == reviewed_source:
        return True
    if not strategy.is_composite or (effective_max_resolution is None and max_pixels is None):
        return False
    assert strategy.max_image_pixels is not None
    assert strategy.png_compress_level is not None
    try:
        decoded = canonical_rgba8(
            reviewed_source, max_image_pixels=strategy.max_image_pixels, role="source"
        )
        target = sent_geometry(
            *decoded.rgba.size,
            effective_max_resolution,
            size_multiple,
            max_pixels=max_pixels,
        )
    except CompositeRefusalError:
        return False
    if target == decoded.rgba.size:
        return False
    assert strategy.source_resample is not None
    return (
        downscaled_png(
            decoded, target, strategy.png_compress_level, source_resample=strategy.source_resample
        )
        == sent_data
    )


def plan_sent_edit(
    request: EditRequest,
    reviewed_mask_png: bytes,
    strategy: PreservationStrategy,
    *,
    size_multiple: int,
    max_resolution: int | None = None,
    max_pixels: int | None = None,
    should_stop: StopPredicate | None = None,
    user_mask_png: bytes | None = None,
    protected_masks: tuple[bytes, ...] = (),
) -> SentEdit:
    """Return the request to send for this composite route, or refuse precisely.

    ``user_mask_png`` is the person's edit mask (decision 384). ``protected_masks`` are binary
    masks (255 = protected) that dilated support may never enter (R-261). Dilation may grow the
    support past it, so the dilated support is clipped back (``AND``) to it: the composite
    never changes a pixel outside what the person marked (PM decision, fix 1 Q2).

    Raises :class:`CompositeRefusalError` with ``composite_resolution_unsupported`` when a
    side would round to zero or an oversized reference cannot be decoded exactly,
    ``composite_resolution_mask_lost`` when the downscaled mask keeps no support pixel,
    and ``composite_support_mask_full`` when the dilated mask covers the whole canvas.
    """

    if not strategy.is_composite:
        raise TypeError("a sent edit plan requires the deterministic_composite strategy")
    assert strategy.max_image_pixels is not None
    assert strategy.png_compress_level is not None
    effective_max_resolution = _effective_max_resolution(strategy.max_resolution, max_resolution)
    _validated_max_pixels(max_pixels)
    size = request.source.descriptor.size
    width, height = size.width, size.height
    sent_size = sent_geometry(
        width,
        height,
        effective_max_resolution,
        size_multiple,
        max_pixels=max_pixels,
    )
    oversized_reference = strategy.max_resolution is not None and any(
        max(item.image.descriptor.size.width, item.image.descriptor.size.height)
        > strategy.max_resolution
        for item in request.references
    )
    if strategy.mask_dilation_px == 0 and sent_size == (width, height) and not oversized_reference:
        return SentEdit(
            request=request,
            support_mask_png=reviewed_mask_png,
            reviewed_support_mask_png=None,
            sent_support_mask_png=reviewed_mask_png,
            resize=None,
        )
    reviewed = decode_support_mask(reviewed_mask_png, width=width, height=height)
    reviewed_png: bytes | None = None
    support_png = reviewed_mask_png
    support_image: Image.Image = reviewed.image
    clip_png: bytes | None = None
    if strategy.mask_dilation_px:
        support_image = dilate_mask(
            reviewed.image, strategy.mask_dilation_px, should_stop=should_stop
        )
        clip_image: Image.Image | None = None
        if user_mask_png is not None:
            user = decode_support_mask(user_mask_png, width=width, height=height)
            clip_image = user.image
            clip_png = user_mask_png
        if protected_masks:
            protected_image = decode_support_mask(
                protected_masks[0], width=width, height=height
            ).image
            for mask_png in protected_masks[1:]:
                decoded_mask = decode_support_mask(mask_png, width=width, height=height).image
                protected_image = ImageChops.lighter(protected_image, decoded_mask)
            unprotected_image = ImageChops.invert(protected_image)
            clip_image = (
                unprotected_image
                if clip_image is None
                else ImageChops.darker(clip_image, unprotected_image)
            )
            clip_png = encode_mask_png(clip_image, strategy.png_compress_level)
        if clip_image is not None:
            support_image = ImageChops.darker(support_image, clip_image)
        if support_image.getextrema() == (255, 255):
            raise CompositeRefusalError(CompositeCode.SUPPORT_MASK_FULL)
        reviewed_png = reviewed_mask_png
        support_png = encode_mask_png(support_image, strategy.png_compress_level)
    update: dict[str, object] = {}
    resize: CompositeResize | None = None
    sent_mask_png = support_png
    if sent_size != (width, height):
        assert effective_max_resolution is not None or max_pixels is not None
        assert strategy.source_resample is not None
        source = canonical_rgba8(
            request.source.data, max_image_pixels=strategy.max_image_pixels, role="source"
        )
        sent_mask = resize_mask(support_image, sent_size)
        if sent_mask.getextrema()[1] == 0:
            raise CompositeRefusalError(CompositeCode.RESOLUTION_MASK_LOST)
        sent_mask_png = encode_mask_png(sent_mask, strategy.png_compress_level)
        sent_source = _payload(
            _sent_image_id(request.source.descriptor.image_id),
            ImageRole.SOURCE,
            downscaled_png(
                source,
                sent_size,
                strategy.png_compress_level,
                source_resample=strategy.source_resample,
            ),
            sent_size,
        )
        resize = CompositeResize(
            sent_width=sent_size[0],
            sent_height=sent_size[1],
            size_multiple=size_multiple,
            max_resolution=effective_max_resolution,
            sent_source_sha256=sent_source.descriptor.sha256,
            source_resample=strategy.source_resample,
            max_pixels=max_pixels,
        )
        update["source"] = sent_source
        update["regions"] = tuple(
            region.model_copy(update={"source_sha256": sent_source.descriptor.sha256})
            for region in request.regions
        )
        if request.canvas.mode is CanvasMode.EXPLICIT_SIZE:
            update["canvas"] = CanvasRequest(
                mode=CanvasMode.EXPLICIT_SIZE,
                size=ImageSize(width=sent_size[0], height=sent_size[1]),
            )
    if oversized_reference:
        update["references"] = tuple(
            _sent_reference(item, strategy, size_multiple) for item in request.references
        )
    mask_size = sent_size
    for field, role in (
        ("native_mask", ImageRole.NATIVE_MASK),
        ("region_guide", ImageRole.REGION_GUIDE),
        ("soft_mask", ImageRole.SOFT_MASK),
    ):
        binding = getattr(request, field)
        if binding is None or sent_mask_png == reviewed_mask_png:
            continue
        image = _payload(
            f"support-{hashlib.sha256(sent_mask_png).hexdigest()[:24]}",
            role,
            sent_mask_png,
            mask_size,
        )
        update[field] = binding.model_copy(update={"image": image})
    payload = {**{name: getattr(request, name) for name in type(request).model_fields}, **update}
    # Full validation re-runs every binding and capability rule on the sent request.
    sent_request = EditRequest.model_validate(payload)
    return SentEdit(
        request=sent_request,
        support_mask_png=support_png,
        reviewed_support_mask_png=reviewed_png,
        sent_support_mask_png=sent_mask_png,
        resize=resize,
        dilation_clip_png=clip_png if strategy.mask_dilation_px else None,
    )


__all__ = ["SentEdit", "plan_sent_edit"]
