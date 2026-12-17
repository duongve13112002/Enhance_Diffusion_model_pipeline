"""Unit tests for per-route mask encoding, extension allowlists and derived capabilities."""

from __future__ import annotations

import io
import struct
import zlib
from typing import Any

import pytest
from PIL import Image
from pydantic import ValidationError
from test_openai_images_editor import (
    FakeTransport,
    adapter,
    config,
    edit_request,
    evidence,
    image_payload,
    mask_png,
    route_instruction,
)

from image_correction.editor_contracts import (
    ConcurrencyMode,
    EditorResultStatus,
    ImageRole,
    MaskTransport,
    ReferenceSupport,
)
from image_correction.masking import MaskValidationError
from image_correction.openai_images_editor import (
    encode_route_mask,
    openai_images_capabilities_from_config,
)


def _png(image: Image.Image) -> bytes:
    with io.BytesIO() as output:
        image.save(output, format="PNG")
        return output.getvalue()


def test_openai_alpha_conversion_is_exact_rgba_with_transparent_editable_pixels() -> None:
    project = mask_png((5, 4), box=(1, 1, 4, 3))
    encoded = encode_route_mask(project, encoding="openai_alpha", width=5, height=4)
    with Image.open(io.BytesIO(encoded)) as decoded:
        assert decoded.format == "PNG" and decoded.mode == "RGBA" and decoded.size == (5, 4)
        alpha = decoded.getchannel("A")
        assert alpha.getpixel((0, 0)) == 255
        assert alpha.getpixel((1, 1)) == 0
        assert alpha.getpixel((3, 2)) == 0
        assert alpha.getpixel((4, 3)) == 255
        assert set(alpha.tobytes()) == {0, 255}
        assert decoded.convert("RGB").getextrema() == ((0, 0), (0, 0), (0, 0))
    with Image.open(io.BytesIO(project)) as source_mask:
        expected = bytes(0 if value == 255 else 255 for value in source_mask.tobytes())
    with Image.open(io.BytesIO(encoded)) as decoded:
        assert decoded.getchannel("A").tobytes() == expected


def test_binary_encoding_passes_the_validated_project_mask_through_unchanged() -> None:
    project = mask_png((5, 4), box=(0, 0, 2, 2))
    assert encode_route_mask(project, encoding="binary", width=5, height=4) is project


def test_binary_encoding_sends_a_one_bit_project_mask_as_8_bit_l() -> None:
    """WP12-A2 hardening P3-a: the served endpoint accepts only 8-bit mode L."""

    from image_correction.image_headers import read_png_structure
    from image_correction.images_edit_endpoint import ImagesEditInputError, decode_route_mask

    one_bit = Image.new("1", (5, 4), 0)
    for xy in ((1, 1), (2, 1), (3, 2)):
        one_bit.putpixel(xy, 1)
    project = _png(one_bit)
    assert read_png_structure(project).bit_depth == 1
    # Before the fix the client forwarded this and the served endpoint refused it.
    with pytest.raises(ImagesEditInputError):
        decode_route_mask(project, encoding="binary", width=5, height=4)
    wire = encode_route_mask(project, encoding="binary", width=5, height=4)
    assert read_png_structure(wire).bit_depth == 8
    with Image.open(io.BytesIO(wire)) as decoded:
        assert decoded.mode == "L"
        assert decoded.tobytes() == one_bit.convert("L").tobytes()
    served = decode_route_mask(wire, encoding="binary", width=5, height=4)
    with Image.open(io.BytesIO(served)) as decoded:
        assert decoded.tobytes() == one_bit.convert("L").tobytes()


def test_project_masks_must_be_single_frame_for_every_encoding() -> None:
    first = Image.new("L", (5, 4), 0)
    first.putpixel((1, 1), 255)
    other = Image.new("L", (5, 4), 255)
    with io.BytesIO() as output:
        first.save(output, format="PNG", save_all=True, append_images=[other])
        two_frames = output.getvalue()
    single = _png(first)

    # acTL plus one fcTL before IDAT: the default image is the only APNG frame, and
    # Pillow 12.3.0 reports it as n_frames == 1, so only the chunk scan refuses it.
    def chunk(kind: bytes, body: bytes) -> bytes:
        crc = zlib.crc32(kind + body).to_bytes(4, "big")
        return len(body).to_bytes(4, "big") + kind + body + crc

    control = chunk(b"acTL", struct.pack(">II", 1, 0))
    frame = chunk(b"fcTL", struct.pack(">IIIIIHHBB", 0, 5, 4, 0, 0, 1, 1, 0, 0))
    single_apng = single[:33] + control + frame + single[33:]
    with Image.open(io.BytesIO(single_apng)) as opened:
        assert getattr(opened, "n_frames", 1) == 1
    for encoding in ("binary", "openai_alpha"):
        for rejected in (two_frames, single_apng):
            with pytest.raises(MaskValidationError, match="single-frame"):
                encode_route_mask(
                    rejected,
                    encoding=encoding,  # type: ignore[arg-type]
                    width=5,
                    height=4,
                )


@pytest.mark.parametrize(
    ("mask", "error", "message"),
    [
        (_png(Image.new("RGB", (5, 4), "white")), MaskValidationError, "single-channel"),
        (_png(Image.new("RGBA", (5, 4), (255, 255, 255, 255))), MaskValidationError, "single"),
        (_png(Image.new("L", (5, 4), 128)), MaskValidationError, "binary 0/255"),
        (_png(Image.new("L", (5, 4), 0)), MaskValidationError, "at least one"),
        (_png(Image.new("L", (6, 4), 255)), MaskValidationError, "source canvas"),
        (b"not-a-png", MaskValidationError, "decoded"),
    ],
)
@pytest.mark.parametrize("encoding", ["openai_alpha", "binary"])
def test_invalid_project_masks_are_rejected_for_every_encoding(
    mask: bytes, error: type[Exception], message: str, encoding: str
) -> None:
    with pytest.raises(error, match=message):
        encode_route_mask(mask, encoding=encoding, width=5, height=4)  # type: ignore[arg-type]


def test_none_encoding_never_produces_a_mask() -> None:
    with pytest.raises(ValueError, match="does not transport"):
        encode_route_mask(mask_png(), encoding="none", width=4, height=3)
    with pytest.raises(ValueError, match="unsupported"):
        unknown: Any = "grayscale"
        encode_route_mask(mask_png(), encoding=unknown, width=4, height=3)


def test_encoding_must_agree_with_evidence_and_mask_transport() -> None:
    with pytest.raises(ValidationError, match="mask encoding disagrees with capability"):
        config(mask_encoding="openai_alpha")
    with pytest.raises(ValidationError, match="disagrees with the exercised mask transport"):
        evidence(mask_encoding="none")
    with pytest.raises(ValidationError, match="disagrees with the exercised mask transport"):
        evidence(
            mask_transport=MaskTransport.NONE,
            mask_encoding="binary",
            mask_empty_full_partial_tested=False,
            mask_source_canvas_tested=False,
        )
    alpha = config(capability_evidence=evidence(mask_encoding="openai_alpha"))
    assert alpha.mask_encoding == "openai_alpha"


@pytest.mark.asyncio
async def test_none_route_refuses_a_native_mask_requirement_before_transport() -> None:
    instruction_only = evidence(
        mask_transport=MaskTransport.NONE,
        mask_empty_full_partial_tested=False,
        mask_source_canvas_tested=False,
    )
    settings = config(capability_evidence=instruction_only)
    capabilities = openai_images_capabilities_from_config(settings)
    request = edit_request().model_copy(update={"capabilities": capabilities})
    transport = FakeTransport()
    result = await adapter(transport, settings=settings).edit(request, route_instruction(request))
    assert result.status is EditorResultStatus.UNSUPPORTED
    assert result.reason_codes == ("openai_images_native_mask_unsupported",)
    assert transport.calls == []


@pytest.mark.asyncio
async def test_alpha_route_sends_converted_mask_and_budgets_its_bytes() -> None:
    settings = config(capability_evidence=evidence(mask_encoding="openai_alpha"))
    capabilities = openai_images_capabilities_from_config(settings)
    request = edit_request().model_copy(update={"capabilities": capabilities})
    transport = FakeTransport()
    result = await adapter(transport, settings=settings).edit(request, route_instruction(request))
    assert result.status is EditorResultStatus.COMPLETED
    mask = transport.calls[0]["mask"]
    assert isinstance(mask, tuple) and mask[0] == "000-native-mask.png"
    assert request.native_mask is not None
    assert mask[1] == encode_route_mask(
        request.native_mask.image.data, encoding="openai_alpha", width=4, height=3
    )
    assert mask[1] != request.native_mask.image.data

    # The total budget counts the converted mask actually sent, not the project mask.
    sent_total = len(request.source.data) + len(request.references[0].image.data) + len(mask[1])
    per_image = max(
        len(request.source.data),
        len(request.references[0].image.data),
        len(request.native_mask.image.data),
        len(mask[1]),
    )
    exact = config(
        capability_evidence=evidence(mask_encoding="openai_alpha"),
        max_input_image_bytes=per_image,
        max_total_input_bytes=sent_total,
    )
    accepted = await adapter(FakeTransport(), settings=exact).edit(
        request, route_instruction(request)
    )
    assert accepted.status is EditorResultStatus.COMPLETED
    tight = config(
        capability_evidence=evidence(mask_encoding="openai_alpha"),
        max_input_image_bytes=per_image,
        max_total_input_bytes=sent_total - 1,
    )
    rejected = await adapter(FakeTransport(), settings=tight).edit(
        request, route_instruction(request)
    )
    assert rejected.status is EditorResultStatus.FAILED
    assert rejected.reason_codes == ("openai_images_input_too_large",)


@pytest.mark.asyncio
async def test_rgb_native_mask_is_rejected_as_invalid_input() -> None:
    request = edit_request()
    assert request.native_mask is not None
    rgb_mask = image_payload("rgb-mask", ImageRole.NATIVE_MASK, color="white")
    invalid = request.model_copy(
        update={"native_mask": request.native_mask.model_copy(update={"image": rgb_mask})}
    )
    transport = FakeTransport()
    result = await adapter(transport).edit(invalid, route_instruction(invalid))
    assert result.status is EditorResultStatus.FAILED
    assert result.reason_codes == ("openai_images_input_invalid",)
    assert transport.calls == []


@pytest.mark.asyncio
async def test_allowlisted_and_proven_seed_is_sent_as_an_extension_field() -> None:
    settings = config(
        capability_evidence=evidence(extension_fields_tested=frozenset({"seed"})),
        extension_fields=frozenset({"seed"}),
    )
    request = edit_request(seed=42)
    transport = FakeTransport()
    result = await adapter(transport, settings=settings).edit(request, route_instruction(request))
    assert result.status is EditorResultStatus.COMPLETED
    assert dict(transport.calls[0]["extension_fields"]) == {"seed": 42}
    unseeded = edit_request()
    await adapter(transport, settings=settings).edit(unseeded, route_instruction(unseeded))
    assert dict(transport.calls[1]["extension_fields"]) == {}


@pytest.mark.asyncio
async def test_seed_outside_the_allowlist_is_a_precise_pre_transport_rejection() -> None:
    proven_but_not_enabled = config(
        capability_evidence=evidence(extension_fields_tested=frozenset({"seed"})),
        extension_fields=frozenset(),
    )
    request = edit_request(seed=42)
    transport = FakeTransport()
    result = await adapter(transport, settings=proven_but_not_enabled).edit(
        request, route_instruction(request)
    )
    assert result.status is EditorResultStatus.UNSUPPORTED
    assert result.reason_codes == ("openai_images_seed_not_allowed",)
    assert transport.calls == []


@pytest.mark.asyncio
async def test_allowlisted_and_proven_strength_is_sent_as_an_extension_field() -> None:
    """R2 WP12-A2: ``strength`` is sent only when allowlisted and proven."""

    proven = evidence(extension_fields_tested=frozenset({"strength"}))
    settings = config(capability_evidence=proven, extension_fields=frozenset({"strength"}))
    request = edit_request(strength=0.35)
    transport = FakeTransport()
    result = await adapter(transport, settings=settings).edit(request, route_instruction(request))
    assert result.status is EditorResultStatus.COMPLETED
    assert dict(transport.calls[0]["extension_fields"]) == {"strength": 0.35}

    not_enabled = config(capability_evidence=proven, extension_fields=frozenset())
    refused = await adapter(transport, settings=not_enabled).edit(
        request, route_instruction(request)
    )
    assert refused.status is EditorResultStatus.UNSUPPORTED
    assert refused.reason_codes == ("openai_images_strength_not_allowed",)
    assert len(transport.calls) == 1


@pytest.mark.asyncio
async def test_a_client_never_forwards_a_received_transport_prompt() -> None:
    request = edit_request(transport_prompt="caller supplied text")
    transport = FakeTransport()
    result = await adapter(transport).edit(request, route_instruction(request))
    # The instruction family is an invalid-input failure, as for any instruction mismatch.
    assert result.status is EditorResultStatus.FAILED
    assert result.reason_codes == ("openai_images_instruction_invalid",)
    assert transport.calls == []


def test_prompt_projection_is_bound_to_the_model_variant() -> None:
    # SDXL inpainting takes no references, so its route is reference-free.
    sdxl = evidence(
        model_variant="sdxl-inpaint-0.1",
        reference_support=ReferenceSupport.NONE,
        max_reference_images=0,
        observed_reference_images=0,
    )
    assert sdxl.reference_prompt_projection is None
    assert config(
        capability_evidence=sdxl, max_reference_images=0, prompt_projection="sdxl_clip_v1"
    ).prompt_projection
    with pytest.raises(ValidationError, match="prompt projection does not fit"):
        config(
            capability_evidence=sdxl,
            max_reference_images=0,
            prompt_projection="edit_instruction_v06",
        )
    with pytest.raises(ValidationError, match="prompt projection does not fit"):
        config(prompt_projection="sdxl_clip_v1")
    # An SDXL route that claims a reference has no evidence of its projection. R3-A1:
    # only a position-indexed projection may carry references, so the evidence of an
    # SDXL reference edit no longer parses.
    with pytest.raises(ValidationError, match="has no indexed reference prompt projection"):
        config(
            capability_evidence=evidence(model_variant="sdxl-inpaint-0.1"),
            prompt_projection="sdxl_clip_v1",
        )
    # Decision 54: a FLUX.2 Klein reference route uses the compact projection, and only it.
    flux_reference = config()
    assert flux_reference.prompt_projection == "flux_reference_compact_v2"
    assert flux_reference.capability_evidence.reference_prompt_projection == (
        "flux_reference_compact_v2"
    )
    with pytest.raises(ValidationError, match="prompt projection does not fit"):
        config(prompt_projection="edit_instruction_v06")
    flux_without_references = evidence(
        reference_support=ReferenceSupport.NONE,
        max_reference_images=0,
        observed_reference_images=0,
    )
    with pytest.raises(ValidationError, match="valid only on a route that sends references"):
        config(
            capability_evidence=flux_without_references,
            max_reference_images=0,
            prompt_projection="flux_reference_compact_v2",
        )
    # The evidence must record the projection its reference edit exercised.
    # A family-less projection cannot be a reference projection at all (generic family rule).
    with pytest.raises(ValidationError, match="has no indexed reference prompt projection"):
        evidence(reference_prompt_projection="edit_instruction_v06")
    # A registered projection that differs from the route's own is refused as not exercised.
    with pytest.raises(ValidationError, match="reference prompt projection does not fit"):
        evidence(
            prompt_projection="flux_reference_compact_v2",
            reference_prompt_projection="edit_instruction_v06",
        )
    with pytest.raises(ValidationError, match="reference prompt projection does not fit"):
        evidence(
            reference_support=ReferenceSupport.NONE,
            max_reference_images=0,
            observed_reference_images=0,
            reference_prompt_projection="flux_reference_compact_v2",
        )


def test_allowlist_rejects_unknown_or_unproven_fields() -> None:
    with pytest.raises(ValidationError, match="lacks capability evidence"):
        config(extension_fields=frozenset({"seed"}))
    # R2 WP12-A2: ``strength`` is a versioned extension field, still evidence-gated.
    with pytest.raises(ValidationError, match="lacks capability evidence"):
        config(extension_fields=frozenset({"strength"}))
    with pytest.raises(ValidationError):
        config(extension_fields=frozenset({"guidance"}))
    with pytest.raises(ValidationError):
        evidence(extension_fields_tested=frozenset({"guidance"}))


def test_capabilities_are_derived_only_from_evidence() -> None:
    derived = openai_images_capabilities_from_config(config())
    assert derived.capability_id == "openai-images-native-mask-v1"
    assert derived.mask_transport is MaskTransport.NATIVE_MASK
    assert derived.reference_support is ReferenceSupport.SINGLE
    assert derived.concurrency_mode is ConcurrencyMode.REQUEST_OVERLAP
    assert derived.max_concurrent_requests == 2
    assert derived.mask_execution_evidence is not None
    assert derived.mask_execution_evidence.convention == (
        "white pixels identify editable source pixels"
    )
    assert derived.concurrency_evidence is not None
    assert derived.concurrency_evidence.binding.report_sha256 == "e" * 64
    alpha = openai_images_capabilities_from_config(
        config(capability_evidence=evidence(mask_encoding="openai_alpha"))
    )
    assert alpha.mask_execution_evidence is not None
    assert "alpha 0" in alpha.mask_execution_evidence.convention
    none_route = openai_images_capabilities_from_config(
        config(
            capability_evidence=evidence(
                mask_transport=MaskTransport.NONE,
                mask_empty_full_partial_tested=False,
                mask_source_canvas_tested=False,
            )
        )
    )
    assert none_route.mask_execution_evidence is None
    with pytest.raises(TypeError):
        openai_images_capabilities_from_config(object())  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_source_off_the_size_multiple_is_refused_before_transport() -> None:
    # The 4x3 fixture source has an odd height: a multiple of 2 refuses it, 1 admits it.
    settings = config(capability_evidence=evidence(source_size_multiple=2))
    assert settings.source_size_multiple == 2
    request = edit_request()
    transport = FakeTransport()
    result = await adapter(transport, settings=settings).edit(request, route_instruction(request))
    assert result.status is EditorResultStatus.UNSUPPORTED
    assert result.reason_codes == ("openai_images_source_geometry_unsupported",)
    assert transport.calls == []
    with pytest.raises(ValidationError, match="belongs to another endpoint"):
        config(capability_evidence=evidence(source_size_multiple=2), source_size_multiple=1)
    with pytest.raises(ValidationError, match="admit one source size multiple"):
        config(capability_evidence=evidence(source_size_multiple=16))


def test_model_variant_and_production_flag_are_bound_to_evidence() -> None:
    with pytest.raises(ValidationError, match="belongs to another endpoint"):
        config(model_variant="flux2-klein-9b")
    with pytest.raises(ValidationError, match="belongs to another endpoint"):
        config(data_boundary="third_party")
    with pytest.raises(ValidationError, match="production qualification disagrees"):
        config(production_qualification="live_endpoint")
    live = evidence(qualification_kind="live_endpoint", production_qualified=True)
    assert config(capability_evidence=live).production_qualification == "live_endpoint"
    with pytest.raises(ValidationError, match="production qualification disagrees"):
        config(capability_evidence=live, production_qualification="none")
    with pytest.raises(ValidationError, match="catalogued model variant"):
        evidence(model_variant="operator-declared")
