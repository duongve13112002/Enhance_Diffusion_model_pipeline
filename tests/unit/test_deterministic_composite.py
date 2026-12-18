"""Adversarial CPU tests for the transparent deterministic composite primitive.

Evidence class: unit. Every image is a tiny synthetic raster built in the test; the
tests prove decoded-pixel exactness and each refusal, never editor quality.
"""

from __future__ import annotations

import hashlib
import io
import struct
import zlib
from collections.abc import Callable
from dataclasses import replace

import pytest
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image, ImageChops

from image_correction.audit_plan import EditOperationKind
from image_correction.deterministic_composite import (
    COMPOSITE_PRECALL_REFUSALS,
    NATIVE_ONLY_PRESERVATION,
    CandidateColorMetadata,
    CompositeCode,
    CompositeInputs,
    CompositeInterruptedError,
    CompositeOutcome,
    CompositeProvenance,
    CompositeRefusalError,
    PreservationStrategy,
    PreservationStrategyName,
    band_weights,
    canonical_rgba8,
    composite_source_facts,
    decode_support_mask,
    deterministic_composite,
    feather_budget_refusal,
    route_output_color_refusal,
    sent_geometry,
    verify_composite_outcome,
)

WIDTH, HEIGHT = 24, 16
PIXEL_BOUND = 4096


def _encode(image: Image.Image, fmt: str = "PNG", **options: object) -> bytes:
    with io.BytesIO() as buffer:
        image.save(buffer, format=fmt, **options)
        return buffer.getvalue()


def _noise(seed: int, mode: str = "RGB", size: tuple[int, int] = (WIDTH, HEIGHT)) -> Image.Image:
    image = Image.new(mode, size)
    bands = len(mode)
    state = seed
    pixels = []
    for _ in range(size[0] * size[1]):
        values = []
        for _ in range(bands):
            state = (state * 1103515245 + 12345) & 0x7FFFFFFF
            values.append(state >> 23)
        if mode == "RGBA":
            values[3] = 255
        pixels.append(tuple(values))
    image.putdata(pixels)
    return image


def _mask(box: tuple[int, int, int, int] | None, size: tuple[int, int] = (WIDTH, HEIGHT)) -> bytes:
    image = Image.new("L", size, 0)
    if box is not None:
        image.paste(255, box)
    return _encode(image)


def _strategy(
    feather: int = 0,
    *,
    max_bytes: int = 1 << 20,
    color: CandidateColorMetadata = CandidateColorMetadata.UNDECLARED,
    feather_budget: int = 1 << 30,
) -> PreservationStrategy:
    return PreservationStrategy(
        mask_dilation_px=0,
        max_resolution=None,
        name=PreservationStrategyName.DETERMINISTIC_COMPOSITE,
        inner_feather_px=feather,
        png_compress_level=6,
        max_final_bytes=max_bytes,
        max_image_pixels=PIXEL_BOUND,
        max_feather_pixel_passes=feather_budget,
        candidate_color_metadata=color,
        restore_resample="bicubic",
        source_resample="bicubic",
        mask_dilation_scope="all",
    )


def _inputs(source: bytes, candidate: bytes, mask: bytes | None) -> CompositeInputs:
    return CompositeInputs(
        source_bytes=source,
        raw_candidate_bytes=candidate,
        support_mask_png=mask,
        expected_source_sha256=hashlib.sha256(source).hexdigest(),
        expected_raw_candidate_sha256=hashlib.sha256(candidate).hexdigest(),
        expected_support_mask_sha256=None if mask is None else hashlib.sha256(mask).hexdigest(),
    )


def _rgba(data: bytes) -> Image.Image:
    with Image.open(io.BytesIO(data)) as opened:
        return opened.convert("RGBA")


SOURCE = _encode(_noise(1))
CANDIDATE = _encode(_noise(2))
BOX = (5, 4, 17, 12)
MASK = _mask(BOX)


def _refusal(inputs: CompositeInputs, strategy: PreservationStrategy | None = None) -> str:
    with pytest.raises(CompositeRefusalError) as caught:
        deterministic_composite(inputs, strategy or _strategy())
    return caught.value.code.value


def test_hard_edge_takes_candidate_inside_and_source_outside_exactly() -> None:
    outcome = deterministic_composite(_inputs(SOURCE, CANDIDATE, MASK), _strategy())
    final = _rgba(outcome.final_png)
    source = _rgba(SOURCE)
    candidate = _rgba(CANDIDATE)
    for y in range(HEIGHT):
        for x in range(WIDTH):
            inside = BOX[0] <= x < BOX[2] and BOX[1] <= y < BOX[3]
            expected = candidate if inside else source
            assert final.getpixel((x, y)) == expected.getpixel((x, y))
    provenance = outcome.provenance
    assert provenance.outcome == "composited"
    assert provenance.support_pixels == 12 * 8
    assert provenance.outside_pixels == WIDTH * HEIGHT - 96
    assert provenance.feather_band_pixels == 0
    assert provenance.raw_outside_changed_pixels > 0
    assert provenance.outside_mismatch_pixels == 0
    assert provenance.editor_outside_preservation_claimed is False
    assert provenance.final_sha256 == hashlib.sha256(outcome.final_png).hexdigest()
    assert provenance.raw_candidate_sha256 == hashlib.sha256(CANDIDATE).hexdigest()
    assert provenance.source_decoded_mode == provenance.final_decoded_mode == "RGB"
    assert provenance.decoder.startswith("Pillow ")
    with Image.open(io.BytesIO(outcome.final_png)) as opened:
        assert opened.format == "PNG" and opened.mode == "RGB"
    measured = verify_composite_outcome(
        _inputs(SOURCE, CANDIDATE, MASK), outcome, max_image_pixels=PIXEL_BOUND
    )
    assert measured.outside_mismatch_pixels == 0


def test_composite_is_byte_deterministic() -> None:
    first = deterministic_composite(_inputs(SOURCE, CANDIDATE, MASK), _strategy(3))
    second = deterministic_composite(_inputs(SOURCE, CANDIDATE, MASK), _strategy(3))
    assert first.final_png == second.final_png
    assert first.provenance == second.provenance


@pytest.mark.parametrize("feather", [1, 2, 4])
def test_inner_feather_band_stays_inside_the_mask(feather: int) -> None:
    outcome = deterministic_composite(_inputs(SOURCE, CANDIDATE, MASK), _strategy(feather))
    provenance = outcome.provenance
    width, height = BOX[2] - BOX[0], BOX[3] - BOX[1]
    core = max(0, width - 2 * feather) * max(0, height - 2 * feather)
    assert provenance.feather_band_pixels == width * height - core
    assert provenance.inner_feather_px == feather
    final = _rgba(outcome.final_png)
    source = _rgba(SOURCE)
    candidate = _rgba(CANDIDATE)
    # Outside the mask every pixel is the source; the innermost core is the candidate.
    assert final.getpixel((BOX[0] - 1, BOX[1])) == source.getpixel((BOX[0] - 1, BOX[1]))
    centre = (BOX[0] + width // 2, BOX[1] + height // 2)
    if core:
        assert final.getpixel(centre) == candidate.getpixel(centre)
    else:
        # A band wider than half the mask leaves no pure-candidate core.
        assert provenance.feather_band_pixels == provenance.support_pixels


def test_band_weights_ramp_and_do_not_treat_the_canvas_border_as_a_seam() -> None:
    image = Image.new("L", (12, 6), 0)
    image.paste(255, (0, 0, 8, 6))
    weights = band_weights(image, 3)
    row = [weights.getpixel((x, 3)) for x in range(12)]
    # Weight round(255 * min(d + 1, f + 1) / (f + 1)) for distance d to the outside.
    assert row == [255, 255, 255, 255, 255, 191, 128, 64, 0, 0, 0, 0]
    # The mask touches the top, bottom and left canvas edges: those are not seams.
    assert [weights.getpixel((0, y)) for y in range(6)] == [255] * 6
    assert band_weights(image, 0).getpixel((7, 3)) == 255
    with pytest.raises(ValueError, match="feather"):
        band_weights(image, -1)
    # No source ceiling: a width past the former 64-pixel limit is a valid band (all-opaque here).
    assert band_weights(image, 65).getpixel((7, 3)) in range(256)


def _weight_at_distance(distance: int, feather: int) -> int:
    divisor = feather + 1
    whole, remainder = divmod(255 * min(distance, divisor), divisor)
    return whole + int(2 * remainder >= divisor)


@pytest.mark.parametrize("feather", [255, 256, 300])
def test_wide_feather_core_and_outside_exact_pinned_raster(feather: int) -> None:
    size = (607, 607)
    mask = Image.new("L", size)
    mask.paste(255, (1, 1, 606, 606))
    source = Image.new("RGB", size, (0, 255, 0))
    candidate = Image.new("RGB", size, (255, 0, 255))
    images = _inputs(_encode(source), _encode(candidate), _encode(mask))
    strategy = replace(_strategy(feather), max_image_pixels=size[0] * size[1])
    outcome = deterministic_composite(images, strategy)
    final = _rgba(outcome.final_png)
    center = (303, 303)
    assert final.getpixel(center) == (255, 0, 255, 255), "The geometric core is all candidate"
    outside = ImageChops.invert(mask)
    assert Image.composite(final, source.convert("RGBA"), outside).tobytes() == (
        source.convert("RGBA").tobytes()
    ), "Every outside pixel is the source"
    measured = verify_composite_outcome(images, outcome, max_image_pixels=size[0] * size[1])
    assert measured.core_mismatch_pixels == measured.outside_mismatch_pixels == 0


def test_wide_feather_full_mask_has_no_outer_frame() -> None:
    assert band_weights(Image.new("L", (5, 3), 255), 300).tobytes() == bytes([255] * 15)


def test_feather_width_larger_than_array_integers_uses_the_requested_ramp() -> None:
    mask = Image.new("L", (5, 3), 255)
    mask.putpixel((0, 0), 0)
    assert band_weights(mask, 1 << 80).tobytes() == bytes(15)


def test_narrow_feather_quantizer_domain_is_exact() -> None:
    # With the only zero at x=0, x is the exact in-frame chessboard distance.
    mask = Image.new("L", (257, 1), 255)
    mask.putpixel((0, 0), 0)
    for feather in range(256):
        assert band_weights(mask, feather).tobytes() == bytes(
            _weight_at_distance(x, feather) for x in range(257)
        ), feather


@given(
    size=st.tuples(st.integers(1, 7), st.integers(1, 7)),
    feather=st.integers(0, 320),
    data=st.data(),
)
def test_feather_matches_brute_force_chebyshev(
    size: tuple[int, int], feather: int, data: st.DataObject
) -> None:
    width, height = size
    samples = data.draw(st.lists(st.booleans(), min_size=width * height, max_size=width * height))
    mask = Image.frombytes("L", size, bytes(255 * flag for flag in samples))
    outside = [(i % width, i // width) for i, inside in enumerate(samples) if not inside]
    expected = bytes(
        _weight_at_distance(
            min((max(abs(x - u), abs(y - v)) for u, v in outside), default=feather + 1),
            feather,
        )
        for y in range(height)
        for x in range(width)
    )
    assert band_weights(mask, feather).tobytes() == expected


def test_jpeg_source_and_rgba_source_are_compared_on_canonical_rgba8() -> None:
    jpeg_source = _encode(_noise(3), "JPEG", quality=90)
    outcome = deterministic_composite(_inputs(jpeg_source, CANDIDATE, MASK), _strategy())
    final = _rgba(outcome.final_png)
    source = _rgba(jpeg_source)
    assert final.getpixel((0, 0)) == source.getpixel((0, 0))
    assert outcome.provenance.final_decoded_mode == "RGB"

    rgba_source = _encode(_noise(4, "RGBA"))
    outcome = deterministic_composite(_inputs(rgba_source, CANDIDATE, MASK), _strategy())
    assert outcome.provenance.source_decoded_mode == "RGBA"
    assert outcome.provenance.final_decoded_mode == "RGBA"
    assert outcome.provenance.candidate_decoded_mode == "RGB"


def test_empty_mask_is_a_verified_no_op() -> None:
    outcome = deterministic_composite(_inputs(SOURCE, CANDIDATE, _mask(None)), _strategy())
    assert outcome.provenance.outcome == "no_op"
    assert outcome.provenance.support_pixels == 0
    assert _rgba(outcome.final_png).tobytes() == _rgba(SOURCE).tobytes()


@pytest.mark.parametrize(
    ("field", "code"),
    [
        ("expected_source_sha256", "composite_hash_missing"),
        ("expected_raw_candidate_sha256", "composite_hash_missing"),
        ("expected_support_mask_sha256", "composite_hash_missing"),
    ],
)
def test_missing_hashes_refuse(field: str, code: str) -> None:
    assert _refusal(replace(_inputs(SOURCE, CANDIDATE, MASK), **{field: None})) == code
    assert _refusal(replace(_inputs(SOURCE, CANDIDATE, MASK), **{field: "not-a-digest"})) == code


@pytest.mark.parametrize(
    "field",
    ["expected_source_sha256", "expected_raw_candidate_sha256", "expected_support_mask_sha256"],
)
def test_mismatched_hashes_refuse(field: str) -> None:
    inputs = replace(_inputs(SOURCE, CANDIDATE, MASK), **{field: "f" * 64})
    assert _refusal(inputs) == CompositeCode.HASH_MISMATCH.value


def test_missing_mask_refuses_before_and_after_the_call() -> None:
    inputs = replace(_inputs(SOURCE, CANDIDATE, MASK), support_mask_png=None)
    assert _refusal(inputs) == CompositeCode.SUPPORT_MASK_MISSING.value
    with pytest.raises(CompositeRefusalError, match="missing"):
        composite_source_facts(SOURCE, None, max_image_pixels=PIXEL_BOUND)


def test_full_mask_refuses_as_a_precall_rejection() -> None:
    code = _refusal(_inputs(SOURCE, CANDIDATE, _mask((0, 0, WIDTH, HEIGHT))))
    assert code == CompositeCode.SUPPORT_MASK_FULL.value
    assert code in COMPOSITE_PRECALL_REFUSALS


def test_the_feather_pass_budget_bounds_each_request_and_refuses() -> None:
    # Work = feather * pixels; the backstop refuses after the call too, never a narrower band.
    work = 2 * WIDTH * HEIGHT
    inputs = _inputs(SOURCE, CANDIDATE, MASK)
    code = _refusal(inputs, _strategy(2, feather_budget=work - 1))
    assert code == CompositeCode.FEATHER_BUDGET_EXCEEDED.value
    assert code in COMPOSITE_PRECALL_REFUSALS
    outcome = deterministic_composite(inputs, _strategy(2, feather_budget=work))
    assert outcome.provenance.inner_feather_px == 2
    # No seam pass costs nothing, so a zero budget admits a hard edge.
    assert deterministic_composite(inputs, _strategy(0, feather_budget=0)).provenance
    # The dilation counts twice (editor mask and the composite's check).
    pixels = WIDTH * HEIGHT
    dilated = replace(_strategy(0, feather_budget=2 * pixels - 1), mask_dilation_px=1)
    assert feather_budget_refusal(dilated, pixels) is CompositeCode.FEATHER_BUDGET_EXCEEDED
    assert (
        feather_budget_refusal(replace(dilated, max_feather_pixel_passes=2 * pixels), pixels)
        is None
    )


@pytest.mark.parametrize(
    "mask",
    [
        _encode(Image.new("L", (WIDTH, HEIGHT), 128)),
        _mask(BOX, (WIDTH + 1, HEIGHT)),
        _encode(Image.new("RGB", (WIDTH, HEIGHT), (255, 255, 255))),
        _encode(Image.new("L", (WIDTH, HEIGHT), 255), "JPEG"),
        b"not-an-image",
    ],
)
def test_non_binary_wrong_canvas_or_lossy_masks_refuse(mask: bytes) -> None:
    assert _refusal(_inputs(SOURCE, CANDIDATE, mask)) == CompositeCode.SUPPORT_MASK_INVALID.value


@pytest.mark.parametrize(
    "resized",
    [
        _encode(_noise(2, size=(WIDTH - 2, HEIGHT))),
        _encode(_noise(2, size=(WIDTH * 2, HEIGHT * 2))),
    ],
)
def test_cropped_or_resized_candidates_refuse(resized: bytes) -> None:
    code = _refusal(_inputs(SOURCE, resized, MASK))
    assert code == CompositeCode.CANDIDATE_CANVAS_MISMATCH.value


def _translucent() -> bytes:
    image = _noise(5, "RGBA")
    image.putpixel((0, 0), (1, 2, 3, 128))
    return _encode(image)


def _oriented(orientation: int) -> bytes:
    exif = Image.Exif()
    exif[0x0112] = orientation
    return _encode(_noise(6), "JPEG", exif=exif.tobytes())


def _palette_transparency() -> bytes:
    image = _noise(7).convert("P")
    return _encode(image, transparency=0)


def _animated() -> bytes:
    frames = [_noise(8), _noise(9)]
    with io.BytesIO() as buffer:
        frames[0].save(buffer, format="PNG", save_all=True, append_images=frames[1:])
        return buffer.getvalue()


def _transparency_key() -> bytes:
    return _encode(_noise(12), transparency=(1, 2, 3))


def _chunk(kind: bytes, body: bytes) -> bytes:
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))


# IHDR occupies bytes 8..33 of every PNG: signature (8) plus a 25-byte chunk.
_AFTER_IHDR = 33
GAMA = (b"gAMA", struct.pack(">I", 45455))
CHRM = (b"cHRM", struct.pack(">8I", 31270, 32900, 64000, 33000, 30000, 60000, 15000, 6000))
SRGB = (b"sRGB", b"\x00")


def _with_chunks(png: bytes, *chunks: tuple[bytes, bytes]) -> bytes:
    """Insert ancillary chunks right after IHDR, where colour chunks belong."""

    extra = b"".join(_chunk(kind, body) for kind, body in chunks)
    return png[:_AFTER_IHDR] + extra + png[_AFTER_IHDR:]


def _png16(color_type: int) -> bytes:
    """A valid 16-bit PNG, which Pillow would silently read as 8-bit RGB or RGBA."""

    channels = {2: 3, 6: 4}[color_type]
    row = b"\x00" + bytes((index * 7) % 256 for index in range(channels * 2 * WIDTH))
    header = struct.pack(">IIBBBBB", WIDTH, HEIGHT, 16, color_type, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", header)
        + _chunk(b"IDAT", zlib.compress(row * HEIGHT))
        + _chunk(b"IEND", b"")
    )


def _single_frame_apng() -> bytes:
    """A valid APNG whose only frame is the default image; Pillow reports one frame."""

    control = _chunk(b"acTL", struct.pack(">II", 1, 0))
    frame = _chunk(b"fcTL", struct.pack(">IIIIIHHBB", 0, WIDTH, HEIGHT, 0, 0, 1, 1, 0, 0))
    png = _encode(_noise(16))
    return png[:_AFTER_IHDR] + control + frame + png[_AFTER_IHDR:]


def test_single_frame_apng_hides_its_structure_from_n_frames() -> None:
    # Documents why canonical_rgba8 reads the chunk stream (QA P3-8).
    with Image.open(io.BytesIO(_single_frame_apng())) as opened:
        assert getattr(opened, "n_frames", 1) == 1


def test_sixteen_bit_pngs_are_silently_truncated_by_pillow() -> None:
    # Documents the defect the bit-depth check closes (QA P2-1).
    for color_type, mode in ((2, "RGB"), (6, "RGBA")):
        with Image.open(io.BytesIO(_png16(color_type))) as opened:
            assert opened.mode == mode


@pytest.mark.parametrize(
    ("builder", "suffix"),
    [
        (_translucent, "alpha_ambiguous"),
        (_transparency_key, "alpha_ambiguous"),
        (lambda: _oriented(6), "exif_ambiguous"),
        (_palette_transparency, "pixel_format_unsupported"),
        (lambda: _encode(_noise(10).convert("L")), "pixel_format_unsupported"),
        (lambda: _encode(_noise(11), "GIF"), "pixel_format_unsupported"),
        (lambda: _png16(2), "pixel_format_unsupported"),
        (lambda: _png16(6), "pixel_format_unsupported"),
        (
            lambda: _with_chunks(_encode(_noise(13)), (b"cICP", b"\x01\x0d\x00\x01")),
            "color_ambiguous",
        ),
        (lambda: _with_chunks(_encode(_noise(14)), GAMA, GAMA), "color_ambiguous"),
        (
            lambda: _with_chunks(_encode(_noise(15), icc_profile=b"profile-a"), SRGB),
            "color_ambiguous",
        ),
        (_animated, "multiframe"),
        (_single_frame_apng, "multiframe"),
        (lambda: b"\x89PNG broken", "undecodable"),
    ],
)
def test_ambiguous_sources_and_candidates_refuse(builder: Callable[[], bytes], suffix: str) -> None:
    data = builder()
    assert _refusal(_inputs(data, CANDIDATE, MASK)) == f"composite_source_{suffix}"
    assert _refusal(_inputs(SOURCE, data, MASK)) == f"composite_candidate_{suffix}"


@pytest.mark.parametrize(
    ("chunks", "icc", "names"),
    [
        ((GAMA, CHRM), None, ("gAMA", "cHRM")),
        ((SRGB,), None, ("sRGB",)),
        ((GAMA,), b"profile-a", ("iCCP", "gAMA")),
    ],
)
def test_source_color_metadata_is_carried_into_the_final(
    chunks: tuple[tuple[bytes, bytes], ...], icc: bytes | None, names: tuple[str, ...]
) -> None:
    options = {} if icc is None else {"icc_profile": icc}
    source = _with_chunks(_encode(_noise(1), **options), *chunks)
    candidate = _with_chunks(_encode(_noise(2), **options), *chunks)
    inputs = _inputs(source, candidate, MASK)
    outcome = deterministic_composite(inputs, _strategy())
    assert outcome.provenance.color_chunks == names
    source_color = canonical_rgba8(source, max_image_pixels=PIXEL_BOUND, role="source").color
    final_color = canonical_rgba8(
        outcome.final_png, max_image_pixels=PIXEL_BOUND, role="final"
    ).color
    assert final_color == source_color
    assert outcome.provenance.color_signature_sha256 == source_color.sha256
    assert verify_composite_outcome(inputs, outcome, max_image_pixels=PIXEL_BOUND)


def test_plain_images_record_an_empty_color_signature() -> None:
    outcome = deterministic_composite(_inputs(SOURCE, CANDIDATE, MASK), _strategy())
    assert outcome.provenance.color_chunks == ()
    assert outcome.provenance.color_signature_sha256 == hashlib.sha256(b"").hexdigest()


@pytest.mark.parametrize(
    ("source", "candidate"),
    [
        (_with_chunks(SOURCE, GAMA), CANDIDATE),
        (SOURCE, _with_chunks(CANDIDATE, SRGB)),
        (_with_chunks(SOURCE, GAMA), _with_chunks(CANDIDATE, (b"gAMA", struct.pack(">I", 50000)))),
        (
            _encode(_noise(1), icc_profile=b"profile-a"),
            _encode(_noise(2), icc_profile=b"profile-b"),
        ),
        (_encode(_noise(1), icc_profile=b"profile-a"), CANDIDATE),
    ],
)
def test_candidate_in_another_color_space_is_refused(source: bytes, candidate: bytes) -> None:
    assert _refusal(_inputs(source, candidate, MASK)) == (
        CompositeCode.CANDIDATE_COLOR_MISMATCH.value
    )


@pytest.mark.parametrize(
    "source",
    [
        _with_chunks(SOURCE, GAMA),
        _with_chunks(SOURCE, GAMA, CHRM),
        # An sRGB chunk plus gAMA is not sRGB-only (decision 25 covers only the chunk).
        _with_chunks(SOURCE, GAMA, SRGB),
        _encode(_noise(1), icc_profile=b"profile-a"),
    ],
)
def test_untagged_route_output_cannot_match_a_tagged_source(source: bytes) -> None:
    color = canonical_rgba8(source, max_image_pixels=PIXEL_BOUND, role="source").color
    untagged = _strategy(color=CandidateColorMetadata.UNTAGGED)
    code = route_output_color_refusal(untagged, color)
    assert code is CompositeCode.ROUTE_OUTPUT_COLOR_MISMATCH
    assert code.value in COMPOSITE_PRECALL_REFUSALS
    # Nothing is known in advance for an undeclared route.
    assert route_output_color_refusal(_strategy(), color) is None
    # The post-call comparison stays in force for an untagged candidate.
    assert _refusal(_inputs(source, CANDIDATE, MASK), untagged) == (
        CompositeCode.CANDIDATE_COLOR_MISMATCH.value
    )


def test_untagged_candidate_is_read_as_srgb_for_an_srgb_chunk_only_source() -> None:
    """R2 WP12-A2 decision 25 (PM decision pending user review)."""

    source = _with_chunks(SOURCE, SRGB)
    color = canonical_rgba8(source, max_image_pixels=PIXEL_BOUND, role="source").color
    untagged = _strategy(color=CandidateColorMetadata.UNTAGGED)
    assert route_output_color_refusal(untagged, color) is None
    inputs = _inputs(source, CANDIDATE, MASK)
    outcome = deterministic_composite(inputs, untagged)
    provenance = outcome.provenance
    assert provenance.candidate_color_interpretation == "untagged_as_srgb"
    assert provenance.color_chunks == ("sRGB",)
    # The final carries the source's sRGB chunk; outside the mask it equals the source.
    final_color = canonical_rgba8(
        outcome.final_png, max_image_pixels=PIXEL_BOUND, role="final"
    ).color
    assert final_color == color
    assert provenance.outside_mismatch_pixels == 0
    assert verify_composite_outcome(inputs, outcome, max_image_pixels=PIXEL_BOUND)
    # A record that hides the interpretation fails re-verification.
    hidden = CompositeOutcome(
        final_png=outcome.final_png,
        provenance=provenance.model_copy(update={"candidate_color_interpretation": "identical"}),
    )
    with pytest.raises(CompositeRefusalError) as caught:
        verify_composite_outcome(inputs, hidden, max_image_pixels=PIXEL_BOUND)
    assert caught.value.code is CompositeCode.VERIFICATION_FAILED
    # Identical metadata keeps recording ``identical``.
    same = deterministic_composite(_inputs(source, _with_chunks(CANDIDATE, SRGB), MASK), untagged)
    assert same.provenance.candidate_color_interpretation == "identical"


def test_untagged_as_srgb_provenance_requires_an_srgb_only_source() -> None:
    outcome = deterministic_composite(_inputs(SOURCE, CANDIDATE, MASK), _strategy())
    payload = outcome.provenance.model_dump(mode="json")
    legacy = {
        key: value for key, value in payload.items() if key != "candidate_color_interpretation"
    }
    assert CompositeProvenance.model_validate(legacy).candidate_color_interpretation == "identical"
    with pytest.raises(ValueError, match="only for an sRGB source"):
        CompositeProvenance.model_validate(
            {**payload, "candidate_color_interpretation": "untagged_as_srgb"}
        )


def test_untagged_route_output_matches_an_untagged_source() -> None:
    color = canonical_rgba8(SOURCE, max_image_pixels=PIXEL_BOUND, role="source").color
    assert (
        route_output_color_refusal(_strategy(color=CandidateColorMetadata.UNTAGGED), color) is None
    )
    assert route_output_color_refusal(NATIVE_ONLY_PRESERVATION, color) is None


def test_reverification_rejects_a_final_that_drops_the_color_metadata() -> None:
    source = _with_chunks(_encode(_noise(1)), GAMA)
    candidate = _with_chunks(_encode(_noise(2)), GAMA)
    inputs = _inputs(source, candidate, MASK)
    outcome = deterministic_composite(inputs, _strategy())
    stripped = _encode(_rgba(outcome.final_png).convert("RGB"))
    forged = CompositeOutcome(
        final_png=stripped,
        provenance=outcome.provenance.model_copy(
            update={
                "final_sha256": hashlib.sha256(stripped).hexdigest(),
                "final_byte_count": len(stripped),
            }
        ),
    )
    with pytest.raises(CompositeRefusalError) as caught:
        verify_composite_outcome(inputs, forged, max_image_pixels=PIXEL_BOUND)
    assert caught.value.code is CompositeCode.VERIFICATION_FAILED


def test_feather_loop_stops_on_cancellation_or_deadline() -> None:
    mask = decode_support_mask(MASK, width=WIDTH, height=HEIGHT)
    calls: list[int] = []

    def stop_on_third() -> bool:
        calls.append(1)
        return len(calls) >= 3

    with pytest.raises(CompositeInterruptedError):
        band_weights(mask.image, 8, should_stop=stop_on_third)
    assert len(calls) == 3
    # A predicate that returns anything but False (here an error value) stops the work.
    with pytest.raises(CompositeInterruptedError):
        band_weights(mask.image, 2, should_stop=lambda: None)  # type: ignore[arg-type,return-value]
    with pytest.raises(CompositeInterruptedError):
        deterministic_composite(
            _inputs(SOURCE, CANDIDATE, MASK), _strategy(4), should_stop=lambda: True
        )
    # The hard edge has no loop, but the step checks still stop it.
    with pytest.raises(CompositeInterruptedError):
        deterministic_composite(
            _inputs(SOURCE, CANDIDATE, MASK), _strategy(), should_stop=lambda: True
        )
    outcome = deterministic_composite(
        _inputs(SOURCE, CANDIDATE, MASK), _strategy(4), should_stop=lambda: False
    )
    assert outcome.provenance.inner_feather_px == 4


def test_identity_exif_orientation_is_accepted() -> None:
    outcome = deterministic_composite(_inputs(_oriented(1), CANDIDATE, MASK), _strategy())
    assert outcome.provenance.source_decoded_mode == "RGB"


def test_pixel_bound_and_final_byte_bound_refuse() -> None:
    small_bound = replace(_strategy(), max_image_pixels=WIDTH * HEIGHT - 1)
    assert _refusal(_inputs(SOURCE, CANDIDATE, MASK), small_bound) == (
        CompositeCode.SOURCE_PIXEL_BOUND_EXCEEDED.value
    )
    assert _refusal(_inputs(SOURCE, CANDIDATE, MASK), _strategy(max_bytes=16)) == (
        CompositeCode.FINAL_TOO_LARGE.value
    )
    with pytest.raises(CompositeRefusalError) as caught:
        canonical_rgba8(SOURCE, max_image_pixels=1, role="final")
    assert caught.value.code is CompositeCode.FINAL_UNDECODABLE


def test_mask_decoder_rejects_oversized_or_non_bytes_payloads() -> None:
    with pytest.raises(CompositeRefusalError):
        decode_support_mask(bytearray(MASK), width=WIDTH, height=HEIGHT)  # type: ignore[arg-type]
    with pytest.raises(CompositeRefusalError):
        decode_support_mask(b"", width=WIDTH, height=HEIGHT)
    mask = decode_support_mask(MASK, width=WIDTH, height=HEIGHT)
    assert mask.support_pixels == 96 and mask.sha256 == hashlib.sha256(MASK).hexdigest()


def test_reverification_detects_a_tampered_or_forged_final() -> None:
    inputs = _inputs(SOURCE, CANDIDATE, MASK)
    outcome = deterministic_composite(inputs, _strategy())
    with pytest.raises(CompositeRefusalError) as caught:
        verify_composite_outcome(
            inputs,
            CompositeOutcome(final_png=outcome.final_png + b"\x00", provenance=outcome.provenance),
            max_image_pixels=PIXEL_BOUND,
        )
    assert caught.value.code is CompositeCode.HASH_MISMATCH
    # A forged final whose provenance hashes were rewritten still fails pixel checks.
    forged_image = _rgba(outcome.final_png).convert("RGB")
    red, green, blue = forged_image.getpixel((0, 0))
    forged_image.putpixel((0, 0), (255 - red, green, blue))
    forged = _encode(forged_image)
    forged_provenance = outcome.provenance.model_copy(
        update={
            "final_sha256": hashlib.sha256(forged).hexdigest(),
            "final_byte_count": len(forged),
        }
    )
    with pytest.raises(CompositeRefusalError) as caught:
        verify_composite_outcome(
            inputs,
            CompositeOutcome(final_png=forged, provenance=forged_provenance),
            max_image_pixels=PIXEL_BOUND,
        )
    assert caught.value.code is CompositeCode.VERIFICATION_FAILED
    with pytest.raises(CompositeRefusalError) as caught:
        verify_composite_outcome(
            replace(inputs, support_mask_png=None), outcome, max_image_pixels=PIXEL_BOUND
        )
    assert caught.value.code is CompositeCode.SUPPORT_MASK_MISSING


def test_strategy_validation_is_explicit() -> None:
    assert not NATIVE_ONLY_PRESERVATION.is_composite
    with pytest.raises(ValueError, match="native_only"):
        PreservationStrategy(
            mask_dilation_px=0,
            max_resolution=None,
            name=PreservationStrategyName.NATIVE_ONLY,
            inner_feather_px=0,
            png_compress_level=None,
            max_final_bytes=None,
            max_image_pixels=None,
            max_feather_pixel_passes=None,
            candidate_color_metadata=None,
            restore_resample=None,
            source_resample=None,
            mask_dilation_scope="all",
        )
    with pytest.raises(ValueError, match="native_only"):
        replace(NATIVE_ONLY_PRESERVATION, candidate_color_metadata=CandidateColorMetadata.UNTAGGED)
    with pytest.raises(ValueError, match="candidate colour declaration"):
        replace(_strategy(), candidate_color_metadata=None)
    with pytest.raises(ValueError, match="candidate colour declaration"):
        replace(_strategy(), candidate_color_metadata="untagged")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="every integer"):
        replace(_strategy(), png_compress_level=None)
    with pytest.raises(ValueError, match="every integer"):
        replace(_strategy(), inner_feather_px=True)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="feather"):
        replace(_strategy(), inner_feather_px=-1)
    # The former 64-pixel source ceiling is gone; the cost bound is the pass budget.
    wide = replace(_strategy(feather_budget=1 << 62), inner_feather_px=65)
    assert wide.inner_feather_px == 65
    with pytest.raises(ValueError, match="compression"):
        replace(_strategy(), png_compress_level=10)
    with pytest.raises(ValueError, match="positive"):
        replace(_strategy(), max_final_bytes=0)
    with pytest.raises(ValueError, match="every integer"):
        replace(_strategy(), max_feather_pixel_passes=None)
    with pytest.raises(ValueError, match="feather pass budget"):
        replace(_strategy(), max_feather_pixel_passes=-1)
    with pytest.raises(ValueError, match="native_only"):
        replace(NATIVE_ONLY_PRESERVATION, max_feather_pixel_passes=0)
    with pytest.raises(TypeError, match="name"):
        replace(_strategy(), name="deterministic_composite")  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="explicit strategy"):
        deterministic_composite(_inputs(SOURCE, CANDIDATE, MASK), NATIVE_ONLY_PRESERVATION)


def test_provenance_rejects_inconsistent_counts_and_editor_claims() -> None:
    provenance = deterministic_composite(_inputs(SOURCE, CANDIDATE, MASK), _strategy()).provenance
    values = provenance.model_dump()
    for updates, message in (
        ({"support_pixels": 1}, "cover the canvas"),
        ({"feather_band_pixels": 10_000}, "band exceeds"),
        ({"inside_changed_pixels": 10_000}, "inside changes"),
        ({"raw_outside_changed_pixels": 10_000}, "raw outside"),
        ({"outcome": "no_op"}, "empty support"),
        ({"final_decoded_mode": "RGBA"}, "source pixel mode"),
    ):
        with pytest.raises(ValueError, match=message):
            CompositeProvenance(**{**values, **updates})
    for field, value in (
        ("outside_mismatch_pixels", 1),
        ("editor_outside_preservation_claimed", True),
    ):
        with pytest.raises(ValueError):
            CompositeProvenance(**{**values, field: value})


def test_preservation_strategy_validates_mask_dilation_scope() -> None:
    from dataclasses import replace

    from image_correction.deterministic_composite import (
        NATIVE_ONLY_PRESERVATION,
        PreservationStrategyName,
    )

    assert NATIVE_ONLY_PRESERVATION.mask_dilation_scope == "all"
    assert _strategy().mask_dilation_scope == "all"

    remove_only = replace(_strategy(), mask_dilation_px=16, mask_dilation_scope="remove_only")
    assert remove_only.mask_dilation_scope == "remove_only"
    assert remove_only.mask_dilation_px == 16
    assert remove_only.name is PreservationStrategyName.DETERMINISTIC_COMPOSITE

    for bad_scope in ("invalid", "ALL", "", None):
        with pytest.raises(ValueError, match="composite mask dilation scope"):
            replace(_strategy(), mask_dilation_scope=bad_scope)  # type: ignore[arg-type]

    with pytest.raises(ValueError, match="native_only preservation"):
        replace(NATIVE_ONLY_PRESERVATION, mask_dilation_scope="remove_only")


def test_effective_mask_dilation_px_and_strategy_scoping() -> None:
    from dataclasses import replace
    from types import SimpleNamespace

    from image_correction.audit_plan import (
        AuditPlan,
        EditOperation,
        EditOperationKind,
        RegionKind,
        RegionProposal,
        RegionSelection,
    )
    from image_correction.deterministic_composite import (
        PreservationStrategyName,
        effective_mask_dilation_px,
        effective_preservation_strategy,
    )

    def make_plan(
        operations: tuple[EditOperationKind, ...],
        *,
        kind: RegionKind = RegionKind.EXISTING,
        selection: RegionSelection | None = RegionSelection.ROI,
    ) -> AuditPlan:
        regions = (
            RegionProposal.model_construct(
                id="r1",
                kind=kind,
                selection=selection,
            ),
        )
        edits = tuple(
            EditOperation.model_construct(id=f"ed-{idx}", operation=op)
            for idx, op in enumerate(operations)
        )
        return AuditPlan.model_construct(regions=regions, edits=edits)

    base = replace(
        _strategy(feather=4),
        mask_dilation_px=16,
        mask_dilation_scope="remove_only",
    )
    all_scope = replace(base, mask_dilation_scope="all")

    pure_remove = make_plan((EditOperationKind.REMOVE,))
    assert effective_mask_dilation_px(base, pure_remove) == 16
    assert effective_preservation_strategy(base, pure_remove) is base

    quiet_evidence = SimpleNamespace(
        plural_candidates={"r1": SimpleNamespace(approve_envelope=False)},
        relation_envelopes=(),
        support_envelopes=(),
        object_fit=(),
    )
    assert effective_mask_dilation_px(base, pure_remove, quiet_evidence) == 16

    downgrade_cases = [
        ("missing_plan", None, None, False),
        ("empty_edits", make_plan(()), None, False),
        ("add", make_plan((EditOperationKind.ADD,)), None, False),
        ("replace", make_plan((EditOperationKind.REPLACE,)), None, False),
        ("attribute", make_plan((EditOperationKind.ATTRIBUTE,)), None, False),
        ("mixed", make_plan((EditOperationKind.REMOVE, EditOperationKind.ATTRIBUTE)), None, False),
        (
            "placement",
            make_plan((EditOperationKind.REMOVE,), kind=RegionKind.PLACEMENT, selection=None),
            None,
            False,
        ),
        (
            "global",
            make_plan((EditOperationKind.REMOVE,), kind=RegionKind.GLOBAL, selection=None),
            None,
            False,
        ),
        (
            "editor_placed",
            make_plan((EditOperationKind.REMOVE,), kind=RegionKind.EDITOR_PLACED, selection=None),
            None,
            False,
        ),
        (
            "count",
            make_plan((EditOperationKind.REMOVE,), selection=RegionSelection.COUNT),
            None,
            False,
        ),
        (
            "approved_envelope",
            pure_remove,
            SimpleNamespace(plural_candidates={"r1": SimpleNamespace(approve_envelope=True)}),
            False,
        ),
        (
            "relation_envelopes",
            pure_remove,
            SimpleNamespace(relation_envelopes=(object(),)),
            False,
        ),
        (
            "support_envelopes",
            pure_remove,
            SimpleNamespace(support_envelopes=(object(),)),
            False,
        ),
        (
            "object_fit_record",
            pure_remove,
            SimpleNamespace(object_fit=(object(),)),
            False,
        ),
        ("object_fit_active", pure_remove, None, True),
    ]
    for label, plan_case, evidence_case, object_fit_active in downgrade_cases:
        assert (
            effective_mask_dilation_px(
                base, plan_case, evidence_case, object_fit_active=object_fit_active
            )
            == 0
        ), label
        downgraded = effective_preservation_strategy(
            base, plan_case, evidence_case, object_fit_active=object_fit_active
        )
        assert downgraded.mask_dilation_px == 0, label
        assert downgraded.inner_feather_px == 4, label
        assert downgraded.mask_dilation_scope == "remove_only", label
        assert downgraded.name is PreservationStrategyName.DETERMINISTIC_COMPOSITE, label
        # "all" leaves every case at full dilation unchanged.
        assert (
            effective_mask_dilation_px(
                all_scope, plan_case, evidence_case, object_fit_active=object_fit_active
            )
            == 16
        ), label


def _scope_plan(
    operations: tuple[object, ...],
    *,
    kind: object | None = None,
    selection: object | None = None,
) -> object:
    from image_correction.audit_plan import (
        AuditPlan,
        EditOperation,
        RegionKind,
        RegionProposal,
        RegionSelection,
    )

    region = RegionProposal.model_construct(
        id="r1",
        kind=RegionKind.EXISTING if kind is None else kind,
        selection=RegionSelection.ROI if selection is None else selection,
    )
    edits = tuple(
        EditOperation.model_construct(id=f"ed-{index}", operation=operation)
        for index, operation in enumerate(operations)
    )
    return AuditPlan.model_construct(regions=(region,), edits=edits)


def test_mask_dilation_operation_literal_matches_the_planner_operation_kinds() -> None:
    from typing import get_args

    from image_correction.audit_plan import EditOperationKind
    from image_correction.deterministic_composite import MaskDilationOperation

    assert set(get_args(MaskDilationOperation)) == {kind.value for kind in EditOperationKind}


def test_operation_list_scope_validates_and_keeps_feather_inside_the_grown_band() -> None:
    from image_correction.audit_plan import EditOperationKind

    scope = (EditOperationKind.REMOVE, EditOperationKind.REPLACE, EditOperationKind.ATTRIBUTE)
    listed = replace(_strategy(12), mask_dilation_px=16, mask_dilation_scope=scope)
    assert listed.mask_dilation_scope == scope
    # The band may equal the ramp; a wider ramp than band keeps the old edge colour.
    replace(listed, mask_dilation_px=12)
    for bad_px in (1, 11):
        with pytest.raises(ValueError, match="mask_dilation_px >= inner_feather_px"):
            replace(listed, mask_dilation_px=bad_px)
        with pytest.raises(ValueError, match="mask_dilation_px >= inner_feather_px"):
            replace(listed, mask_dilation_px=bad_px, mask_dilation_scope="remove_only")
    # ``all`` and a zero dilation never opt in to growing the support, so they are exempt.
    replace(listed, mask_dilation_px=4, mask_dilation_scope="all")
    replace(listed, mask_dilation_px=0)
    for bad_scope in (
        (),
        (EditOperationKind.REMOVE, EditOperationKind.REMOVE),
        ("remove",),
        (EditOperationKind.REMOVE, "replace"),
    ):
        with pytest.raises(ValueError, match="composite mask dilation scope"):
            replace(_strategy(), mask_dilation_scope=bad_scope)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="native_only preservation"):
        replace(NATIVE_ONLY_PRESERVATION, mask_dilation_scope=scope)


def test_operation_list_scope_selects_which_edit_kinds_get_dilation() -> None:
    from types import SimpleNamespace

    from image_correction.audit_plan import EditOperationKind as Op
    from image_correction.audit_plan import RegionKind, RegionSelection
    from image_correction.deterministic_composite import (
        effective_mask_dilation_px,
        effective_preservation_strategy,
    )

    selective = replace(
        _strategy(12),
        mask_dilation_px=16,
        mask_dilation_scope=(Op.REMOVE, Op.REPLACE, Op.ATTRIBUTE),
    )
    for label, plan in (
        ("remove", _scope_plan((Op.REMOVE,))),
        ("replace", _scope_plan((Op.REPLACE,))),
        ("attribute", _scope_plan((Op.ATTRIBUTE,))),
        ("mixed listed", _scope_plan((Op.REMOVE, Op.ATTRIBUTE, Op.REPLACE))),
    ):
        assert effective_mask_dilation_px(selective, plan) == 16, label
        assert effective_preservation_strategy(selective, plan) is selective, label
    # An operation outside the list (ADD here) keeps the whole plan at zero growth.
    for label, plan in (
        ("add", _scope_plan((Op.ADD,))),
        ("add beside a listed kind", _scope_plan((Op.REMOVE, Op.ADD))),
        ("global", _scope_plan((Op.GLOBAL,))),
        ("no edits", _scope_plan(())),
    ):
        assert effective_mask_dilation_px(selective, plan) == 0, label
        assert effective_preservation_strategy(selective, plan).mask_dilation_px == 0, label
    # The region, count, envelope and object_fit exclusions still apply to a listed kind.
    for label, plan, evidence, object_fit_active in (
        (
            "placement",
            _scope_plan((Op.REPLACE,), kind=RegionKind.PLACEMENT, selection=RegionSelection.ONE),
            None,
            False,
        ),
        ("count", _scope_plan((Op.REMOVE,), selection=RegionSelection.COUNT), None, False),
        ("object_fit", _scope_plan((Op.REPLACE,)), None, True),
        (
            "support envelope",
            _scope_plan((Op.ATTRIBUTE,)),
            SimpleNamespace(support_envelopes=(object(),)),
            False,
        ),
    ):
        assert (
            effective_mask_dilation_px(
                selective, plan, evidence, object_fit_active=object_fit_active
            )
            == 0
        ), label
    # ``remove_only`` is the one-element list ``(REMOVE,)``.
    remove_only = replace(selective, mask_dilation_scope="remove_only")
    remove_list = replace(selective, mask_dilation_scope=(Op.REMOVE,))
    for operations in ((Op.REMOVE,), (Op.REPLACE,), (Op.REMOVE, Op.ATTRIBUTE), (Op.ADD,)):
        plan = _scope_plan(operations)
        assert effective_mask_dilation_px(remove_only, plan) == effective_mask_dilation_px(
            remove_list, plan
        )
    # ``all`` still dilates everything, ADD included.
    assert (
        effective_mask_dilation_px(
            replace(selective, mask_dilation_scope="all"), _scope_plan((Op.ADD,))
        )
        == 16
    )


@given(
    scope=st.sets(st.sampled_from(sorted(EditOperationKind)), min_size=1),
    operations=st.lists(st.sampled_from(sorted(EditOperationKind)), min_size=1, max_size=4),
)
def test_operation_list_scope_dilates_exactly_when_every_edit_is_listed(
    scope: set[object], operations: list[object]
) -> None:
    from image_correction.deterministic_composite import effective_mask_dilation_px

    strategy = replace(
        _strategy(12),
        mask_dilation_px=16,
        mask_dilation_scope=tuple(sorted(scope)),  # type: ignore[type-var]
    )
    expected = 16 if all(operation in scope for operation in operations) else 0
    plan = _scope_plan(tuple(operations))  # type: ignore[arg-type]
    assert effective_mask_dilation_px(strategy, plan) == expected


def test_dilated_support_leaves_no_source_edge_in_the_old_object_and_keeps_outside_exact() -> None:
    from image_correction.audit_plan import EditOperationKind as Op
    from image_correction.deterministic_composite import dilate_mask

    width, height = 80, 60
    source = _encode(_noise(1, size=(width, height)))
    candidate = _encode(_noise(2, size=(width, height)))
    reviewed_box = (30, 20, 50, 40)
    reviewed = Image.new("L", (width, height), 0)
    reviewed.paste(255, reviewed_box)
    reviewed_png = _encode(reviewed)
    dilated = dilate_mask(reviewed, 16)
    dilated_png = _encode(dilated)
    base = replace(
        _strategy(12),
        max_image_pixels=width * height,
        mask_dilation_px=16,
        mask_dilation_scope=(Op.REPLACE, Op.ATTRIBUTE),
    )

    def run(  # type: ignore[no-untyped-def]
        strategy: PreservationStrategy, mask_png: bytes, reviewed_png: bytes | None
    ):
        inputs = CompositeInputs(
            source_bytes=source,
            raw_candidate_bytes=candidate,
            support_mask_png=mask_png,
            expected_source_sha256=hashlib.sha256(source).hexdigest(),
            expected_raw_candidate_sha256=hashlib.sha256(candidate).hexdigest(),
            expected_support_mask_sha256=hashlib.sha256(mask_png).hexdigest(),
            reviewed_support_mask_png=reviewed_png,
        )
        return deterministic_composite(inputs, strategy)

    source_image, candidate_image = _rgba(source), _rgba(candidate)
    undilated = run(replace(base, mask_dilation_px=0), reviewed_png, None)
    final_undilated = _rgba(undilated.final_png)
    # Without growth the ramp keeps most of the old object at the reviewed edge (the defect).
    edge = (reviewed_box[0], 30)
    assert final_undilated.getpixel(edge) != candidate_image.getpixel(edge)

    grown = run(base, dilated_png, reviewed_png)
    final_grown = _rgba(grown.final_png)
    # With the band >= the ramp, every pixel of the old object is the candidate's.
    for x in range(reviewed_box[0], reviewed_box[2]):
        for y in range(reviewed_box[1], reviewed_box[3]):
            assert final_grown.getpixel((x, y)) == candidate_image.getpixel((x, y)), (x, y)
    # Outside the grown support the source is bit-exact, and the report says so.
    assert grown.provenance.outside_mismatch_pixels == 0
    assert grown.provenance.core_mismatch_pixels == 0
    assert grown.provenance.dilation_band_pixels > 0
    grown_box = (14, 4, 66, 56)
    for x in range(width):
        for y in range(height):
            if not (grown_box[0] <= x < grown_box[2] and grown_box[1] <= y < grown_box[3]):
                assert final_grown.getpixel((x, y)) == source_image.getpixel((x, y)), (x, y)


def test_plan_sent_edit_clips_dilated_mask_against_protected_masks() -> None:
    """R-261 C1: dilated composite masks never enter protected pixels."""
    from image_correction.composite_transport import plan_sent_edit
    from image_correction.contracts import ImageSize
    from image_correction.editor_contracts import (
        CancellationSupport,
        CanvasMode,
        CanvasRequest,
        ConcurrencyMode,
        EditBinding,
        EditorCapabilities,
        EditRequest,
        IdempotencySupport,
        ImageDescriptor,
        ImageMediaType,
        ImagePayload,
        ImageRole,
        MaskExecutionEvidence,
        MaskTransport,
        PreservationBinding,
        PreservationMode,
        ReferenceSupport,
        RegionBinding,
        RegionSupportKind,
        RequirementBinding,
        RequirementDisposition,
    )
    from image_correction.technical_verifier import (
        TechnicalCheckId,
        TechnicalCheckStatus,
        TechnicalOutcome,
        TechnicalVerificationRequest,
        verify_raw_candidate,
    )

    reviewed_mask = _mask((6, 4, 12, 10))
    protected_left = _mask((4, 4, 6, 10))
    protected_right = _mask((12, 6, 15, 10))
    user_mask = _mask((5, 3, 14, 12))
    source_bytes = _encode(Image.new("RGB", (WIDTH, HEIGHT), (10, 20, 30)))
    source_sha = hashlib.sha256(source_bytes).hexdigest()
    caps = EditorCapabilities(
        capability_id="test-composite-cap",
        backend_id="sdxl_inpainting",
        provider_id="local",
        model_id="sdxl-inpaint-test",
        model_revision="model-rev-1",
        runtime_revision="runtime-rev-1",
        mask_transport=MaskTransport.NATIVE_MASK,
        reference_support=ReferenceSupport.NONE,
        max_reference_images=0,
        canvas_modes=frozenset({CanvasMode.SOURCE_SIZE}),
        concurrency_mode=ConcurrencyMode.CAPACITY_ONE,
        max_concurrent_requests=1,
        cancellation=CancellationSupport.BEST_EFFORT,
        idempotency=IdempotencySupport.NONE,
        raw_candidate_output=True,
        reference_manifest_required=False,
        mask_execution_evidence=MaskExecutionEvidence(
            binding={
                "evidence_id": "ev-1",
                "report_sha256": "e" * 64,
                "backend_id": "sdxl_inpainting",
                "model_revision": "model-rev-1",
                "runtime_revision": "runtime-rev-1",
            },
            convention="white pixels identify editable source pixels",
            empty_full_partial_tested=True,
            source_canvas_tested=True,
        ),
    )
    mask_sha = hashlib.sha256(reviewed_mask).hexdigest()
    request = EditRequest(
        request_id="req-dilate-protected",
        plan_id="plan-1",
        plan_sha256="a" * 64,
        prompt_revision="V06",
        source=ImagePayload(
            descriptor=ImageDescriptor(
                image_id="source-1",
                role=ImageRole.SOURCE,
                sha256=source_sha,
                media_type=ImageMediaType.PNG,
                size=ImageSize(width=WIDTH, height=HEIGHT),
                byte_count=len(source_bytes),
            ),
            data=source_bytes,
        ),
        capabilities=caps,
        regions=(
            RegionBinding(
                region_id="r1",
                support_kind=RegionSupportKind.VISIBLE,
                requirement_ids=("q1",),
                edit_ids=("ed1",),
                source_sha256=source_sha,
                description="Editable target region.",
            ),
        ),
        edits=(
            EditBinding(
                edit_id="ed1",
                change_instruction="Edit target only.",
                region_ids=("r1",),
                requirement_ids=("q1",),
                preservation_ids=("p1",),
            ),
        ),
        requirements=(
            RequirementBinding(
                requirement_id="q1",
                text="Edit target",
                disposition=RequirementDisposition.REPAIR,
                mandatory=True,
            ),
        ),
        preservation=(
            PreservationBinding(preservation_id="p1", text="Keep rest.", mandatory=True),
        ),
        selected_mask_transport=MaskTransport.NATIVE_MASK,
        native_mask={
            "image": ImagePayload(
                descriptor=ImageDescriptor(
                    image_id="mask-1",
                    role=ImageRole.NATIVE_MASK,
                    sha256=mask_sha,
                    media_type=ImageMediaType.PNG,
                    size=ImageSize(width=WIDTH, height=HEIGHT),
                    byte_count=len(reviewed_mask),
                ),
                data=reviewed_mask,
            ),
            "region_ids": ("r1",),
            "edit_ids": ("ed1",),
        },
        canvas=CanvasRequest(mode=CanvasMode.SOURCE_SIZE),
        preservation_mode=PreservationMode.SEMANTIC,
    )

    zero_dilate = plan_sent_edit(
        request,
        reviewed_mask,
        _strategy(),
        size_multiple=1,
        protected_masks=(protected_left, protected_right),
    )
    assert zero_dilate.dilation_clip_png is None

    dilated_strategy = replace(_strategy(), mask_dilation_px=2)
    for extra_user_mask in (None, user_mask):
        sent = plan_sent_edit(
            request,
            reviewed_mask,
            dilated_strategy,
            size_multiple=1,
            user_mask_png=extra_user_mask,
            protected_masks=(protected_left, protected_right),
        )
        assert sent.dilation_clip_png is not None
        dilated_img = decode_support_mask(sent.support_mask_png, width=WIDTH, height=HEIGHT).image
        prot_img = ImageChops.lighter(
            decode_support_mask(protected_left, width=WIDTH, height=HEIGHT).image,
            decode_support_mask(protected_right, width=WIDTH, height=HEIGHT).image,
        )
        assert ImageChops.darker(dilated_img, prot_img).getextrema() == (0, 0)
        # Adjacent unprotected pixels still dilate (unless clipped by user_mask).
        assert dilated_img.getpixel((6, 3)) == 255
        if extra_user_mask is not None:
            assert dilated_img.getpixel((14, 4)) == 0
        else:
            assert dilated_img.getpixel((13, 4)) == 255

        # Composite an adversarial candidate modifying every pixel across the canvas.
        all_changed = _encode(Image.new("RGB", (WIDTH, HEIGHT), (240, 120, 60)))
        inputs = replace(
            _inputs(source_bytes, all_changed, sent.support_mask_png),
            reviewed_support_mask_png=sent.reviewed_support_mask_png,
            dilation_clip_png=sent.dilation_clip_png,
        )
        outcome = deterministic_composite(inputs, dilated_strategy)
        assert verify_composite_outcome(inputs, outcome, max_image_pixels=PIXEL_BOUND)
        prot_png = _encode(prot_img)
        report = verify_raw_candidate(
            TechnicalVerificationRequest(
                source_bytes=source_bytes,
                candidate_bytes=outcome.final_png,
                expected_source_sha256=source_sha,
                claimed_candidate_sha256=outcome.provenance.final_sha256,
                claimed_candidate_media_type="image/png",
                expected_width=WIDTH,
                expected_height=HEIGHT,
                max_candidate_bytes=1 << 20,
                max_image_pixels=PIXEL_BOUND,
                support_mask_png=sent.support_mask_png,
                protected_mask_png=prot_png,
                global_edit=False,
                outside_support_mode="gate",
                pixel_change_threshold=0,
                max_outside_support_change_ratio=0.0,
                max_protected_change_ratio=0.0,
            )
        )
        assert report.outcome is TechnicalOutcome.PASSED
        assert report.pixel_metrics is not None
        assert report.pixel_metrics.protected_changed_pixels == 0
        by_id = {check.check_id: check.status for check in report.checks}
        assert by_id[TechnicalCheckId.PROTECTED_REGION_CHANGES] is TechnicalCheckStatus.PASSED


def test_sent_geometry_handles_max_pixels_max_resolution_and_size_multiple() -> None:
    from image_correction.correction_pipeline import SourceGeometryBounds

    bounds = SourceGeometryBounds(
        min_side=64, max_side=1536, max_pixels=1_572_864, size_multiple=16
    )
    # Exact legacy no-op behavior when both max_resolution and max_pixels are None.
    for size in ((1774, 887), (1672, 941), (1199, 1312), (1000, 800)):
        assert sent_geometry(*size, None, 16) == size
        assert sent_geometry(*size, None, 16, max_pixels=None) == size

    expected_cases = {
        (1774, 887): {1280: (1280, 640), 1536: (1536, 768), None: (1760, 880)},
        (1672, 941): {1280: (1280, 720), 1536: (1536, 864), None: (1664, 928)},
        (1199, 1312): {1280: (1168, 1280), 1536: (1184, 1312), None: (1184, 1312)},
        (1000, 800): {1280: (992, 800), 1536: (992, 800), None: (992, 800)},
    }
    for (width, height), by_max_res in expected_cases.items():
        for max_res, expected in by_max_res.items():
            sent = sent_geometry(
                width, height, max_res, bounds.size_multiple, max_pixels=bounds.max_pixels
            )
            assert sent == expected
            sent_w, sent_h = sent
            assert sent_w <= width and sent_h <= height
            assert sent_w % bounds.size_multiple == 0 and sent_h % bounds.size_multiple == 0
            assert sent_w * sent_h <= bounds.max_pixels
            assert min(sent_w, sent_h) >= bounds.size_multiple
            if max_res is not None:
                assert max(sent_w, sent_h) <= max_res
                assert bounds.admits(sent_w, sent_h)
            elif max(sent_w, sent_h) <= bounds.max_side:
                assert bounds.admits(sent_w, sent_h)

    # Already-multiple canvases that still exceed max_pixels shrink proportionally.
    assert sent_geometry(1200, 1312, 1536, 16, max_pixels=1_572_864) == (1184, 1296)
    assert sent_geometry(2048, 2048, None, 16, max_pixels=1_572_864) == (1248, 1248)
    # Already-admitted aligned dimensions stay untouched.
    assert sent_geometry(1280, 720, 1536, 16, max_pixels=1_572_864) == (1280, 720)
    # Non-default size_multiple override.
    assert sent_geometry(1000, 800, 1536, 32, max_pixels=1_572_864) == (992, 800)

    # Too-small refusal and invalid argument validation.
    with pytest.raises(CompositeRefusalError) as small_exc:
        sent_geometry(15, 100, 1536, 16, max_pixels=1_572_864)
    assert small_exc.value.code is CompositeCode.RESOLUTION_UNSUPPORTED

    with pytest.raises(CompositeRefusalError) as tiny_budget_exc:
        sent_geometry(32, 32, None, 16, max_pixels=200)
    assert tiny_budget_exc.value.code is CompositeCode.RESOLUTION_UNSUPPORTED

    for invalid in (
        (100, 100, 1536, 0, None),
        (100, 100, 0, 16, None),
        (100, 100, None, 16, 0),
        (100, 100, None, 16, True),
    ):
        with pytest.raises(ValueError):
            sent_geometry(invalid[0], invalid[1], invalid[2], invalid[3], max_pixels=invalid[4])


def test_plan_sent_edit_and_composite_roundtrip_under_max_pixels_with_c1_protection() -> None:
    from image_correction.composite_transport import is_planned_sent_source, plan_sent_edit
    from image_correction.contracts import ImageSize
    from image_correction.correction_pipeline import SourceGeometryBounds
    from image_correction.editor_contracts import (
        CancellationSupport,
        CanvasMode,
        CanvasRequest,
        ConcurrencyMode,
        EditBinding,
        EditorCapabilities,
        EditRequest,
        IdempotencySupport,
        ImageDescriptor,
        ImageMediaType,
        ImagePayload,
        ImageRole,
        MaskExecutionEvidence,
        MaskTransport,
        PreservationBinding,
        PreservationMode,
        ReferenceSupport,
        RegionBinding,
        RegionSupportKind,
        RequirementBinding,
        RequirementDisposition,
    )
    from image_correction.technical_verifier import (
        TechnicalCheckId,
        TechnicalCheckStatus,
        TechnicalOutcome,
        TechnicalVerificationRequest,
        verify_raw_candidate,
    )

    bounds = SourceGeometryBounds(
        min_side=64, max_side=1536, max_pixels=1_572_864, size_multiple=16
    )
    caps = EditorCapabilities(
        capability_id="test-composite-cap",
        backend_id="sdxl_inpainting",
        provider_id="local",
        model_id="sdxl-inpaint-test",
        model_revision="model-rev-1",
        runtime_revision="runtime-rev-1",
        mask_transport=MaskTransport.NATIVE_MASK,
        reference_support=ReferenceSupport.NONE,
        max_reference_images=0,
        canvas_modes=frozenset({CanvasMode.SOURCE_SIZE}),
        concurrency_mode=ConcurrencyMode.CAPACITY_ONE,
        max_concurrent_requests=1,
        cancellation=CancellationSupport.BEST_EFFORT,
        idempotency=IdempotencySupport.NONE,
        raw_candidate_output=True,
        reference_manifest_required=False,
        mask_execution_evidence=MaskExecutionEvidence(
            binding={
                "evidence_id": "ev-1",
                "report_sha256": "e" * 64,
                "backend_id": "sdxl_inpainting",
                "model_revision": "model-rev-1",
                "runtime_revision": "runtime-rev-1",
            },
            convention="white pixels identify editable source pixels",
            empty_full_partial_tested=True,
            source_canvas_tested=True,
        ),
    )
    base_strategy = replace(
        _strategy(),
        max_final_bytes=10 << 20,
        max_image_pixels=4_000_000,
        max_resolution=None,
        mask_dilation_px=2,
    )

    cases = (
        (1774, 887, None, (1536, 768)),
        (1672, 941, None, (1536, 864)),
        (1199, 1312, None, (1184, 1312)),
        (1000, 800, None, (992, 800)),
        (1199, 1312, 1280, (1168, 1280)),
    )
    for width, height, max_res, expected_sent in cases:
        strategy = replace(base_strategy, max_resolution=max_res)
        src_img = Image.new("RGB", (width, height), (12, 24, 36))
        src_img.paste((90, 140, 180), (0, 0, width // 2, height // 2))
        source_bytes = _encode(src_img)
        source_sha = hashlib.sha256(source_bytes).hexdigest()
        edit_box = (400, 300, 600, 500)
        prot_box = (360, 300, 400, 500)
        reviewed_mask = _mask(edit_box, size=(width, height))
        protected_mask = _mask(prot_box, size=(width, height))
        mask_sha = hashlib.sha256(reviewed_mask).hexdigest()
        request = EditRequest(
            request_id=f"req-{width}x{height}",
            plan_id="plan-1",
            plan_sha256="a" * 64,
            prompt_revision="V06",
            source=ImagePayload(
                descriptor=ImageDescriptor(
                    image_id="source-1",
                    role=ImageRole.SOURCE,
                    sha256=source_sha,
                    media_type=ImageMediaType.PNG,
                    size=ImageSize(width=width, height=height),
                    byte_count=len(source_bytes),
                ),
                data=source_bytes,
            ),
            capabilities=caps,
            regions=(
                RegionBinding(
                    region_id="r1",
                    support_kind=RegionSupportKind.VISIBLE,
                    requirement_ids=("q1",),
                    edit_ids=("ed1",),
                    source_sha256=source_sha,
                    description="Editable target region.",
                ),
            ),
            edits=(
                EditBinding(
                    edit_id="ed1",
                    change_instruction="Edit target only.",
                    region_ids=("r1",),
                    requirement_ids=("q1",),
                    preservation_ids=("p1",),
                ),
            ),
            requirements=(
                RequirementBinding(
                    requirement_id="q1",
                    text="Edit target",
                    disposition=RequirementDisposition.REPAIR,
                    mandatory=True,
                ),
            ),
            preservation=(
                PreservationBinding(preservation_id="p1", text="Keep rest.", mandatory=True),
            ),
            selected_mask_transport=MaskTransport.NATIVE_MASK,
            native_mask={
                "image": ImagePayload(
                    descriptor=ImageDescriptor(
                        image_id="mask-1",
                        role=ImageRole.NATIVE_MASK,
                        sha256=mask_sha,
                        media_type=ImageMediaType.PNG,
                        size=ImageSize(width=width, height=height),
                        byte_count=len(reviewed_mask),
                    ),
                    data=reviewed_mask,
                ),
                "region_ids": ("r1",),
                "edit_ids": ("ed1",),
            },
            canvas=CanvasRequest(mode=CanvasMode.SOURCE_SIZE),
            preservation_mode=PreservationMode.SEMANTIC,
        )
        sent = plan_sent_edit(
            request,
            reviewed_mask,
            strategy,
            size_multiple=bounds.size_multiple,
            max_resolution=bounds.max_side,
            max_pixels=bounds.max_pixels,
            protected_masks=(protected_mask,),
        )
        assert sent.resize is not None
        assert (sent.resize.sent_width, sent.resize.sent_height) == expected_sent
        assert sent.resize.max_pixels == bounds.max_pixels
        assert bounds.admits(*expected_sent)
        assert is_planned_sent_source(
            sent.request.source.data,
            source_bytes,
            strategy,
            size_multiple=bounds.size_multiple,
            max_resolution=bounds.max_side,
            max_pixels=bounds.max_pixels,
        )
        if max_res is None:
            assert not is_planned_sent_source(
                sent.request.source.data,
                source_bytes,
                strategy,
                size_multiple=bounds.size_multiple,
            )

        cand_bytes = _encode(Image.new("RGB", expected_sent, (240, 120, 60)))
        inputs = replace(
            _inputs(source_bytes, cand_bytes, sent.support_mask_png),
            reviewed_support_mask_png=sent.reviewed_support_mask_png,
            dilation_clip_png=sent.dilation_clip_png,
            resize=sent.resize,
        )
        outcome = deterministic_composite(inputs, strategy)
        measurements = verify_composite_outcome(inputs, outcome, max_image_pixels=width * height)
        assert measurements.outside_mismatch_pixels == 0
        assert (outcome.provenance.width, outcome.provenance.height) == (width, height)
        assert outcome.provenance.max_pixels == bounds.max_pixels
        dumped = outcome.provenance.model_dump(mode="json")
        assert dumped["max_pixels"] == bounds.max_pixels
        assert CompositeProvenance.model_validate(dumped) == outcome.provenance

        report = verify_raw_candidate(
            TechnicalVerificationRequest(
                source_bytes=source_bytes,
                candidate_bytes=outcome.final_png,
                expected_source_sha256=source_sha,
                claimed_candidate_sha256=outcome.provenance.final_sha256,
                claimed_candidate_media_type="image/png",
                expected_width=width,
                expected_height=height,
                max_candidate_bytes=10 << 20,
                max_image_pixels=width * height,
                support_mask_png=sent.support_mask_png,
                protected_mask_png=protected_mask,
                global_edit=False,
                outside_support_mode="gate",
                pixel_change_threshold=0,
                max_outside_support_change_ratio=0.0,
                max_protected_change_ratio=0.0,
            )
        )
        assert report.outcome is TechnicalOutcome.PASSED
        assert report.pixel_metrics is not None
        assert report.pixel_metrics.outside_support_changed_pixels == 0
        assert report.pixel_metrics.protected_changed_pixels == 0
        by_id = {check.check_id: check.status for check in report.checks}
        assert by_id[TechnicalCheckId.PROTECTED_REGION_CHANGES] is TechnicalCheckStatus.PASSED

    # Legacy provenance dump without resize keeps max_pixels omitted.
    legacy = deterministic_composite(_inputs(SOURCE, CANDIDATE, MASK), _strategy()).provenance
    assert "max_pixels" not in legacy.model_dump(mode="json")
