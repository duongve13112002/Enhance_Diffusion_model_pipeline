"""CPU tests for raw, non-corrective candidate diagnostics."""

from __future__ import annotations

import hashlib
import io
import math
from typing import Literal

import pytest
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image, ImageDraw
from pydantic import ValidationError

from image_correction.masking import encode_binary_mask
from image_correction.technical_verifier import (
    PixelChangeMetrics,
    TechnicalCheckId,
    TechnicalCheckStatus,
    TechnicalOutcome,
    TechnicalVerificationRequest,
    outside_user_mask_changes,
    verify_raw_candidate,
)


def png(color: tuple[int, int, int], *, size: tuple[int, int] = (4, 3)) -> bytes:
    image = Image.new("RGB", size, color)
    with io.BytesIO() as output:
        image.save(output, format="PNG")
        return output.getvalue()


def changed_png() -> bytes:
    image = Image.new("RGB", (4, 3), (0, 0, 0))
    image.putpixel((1, 1), (255, 0, 0))
    with io.BytesIO() as output:
        image.save(output, format="PNG")
        return output.getvalue()


def mask(*boxes: tuple[int, int, int, int]) -> bytes:
    image = Image.new("L", (4, 3), 0)
    draw = ImageDraw.Draw(image)
    for x0, y0, x1, y1 in boxes:
        draw.rectangle((x0, y0, x1 - 1, y1 - 1), fill=255)
    return encode_binary_mask(image)


@given(
    left=st.binary(min_size=48, max_size=48),
    right=st.binary(min_size=48, max_size=48),
    support=st.binary(min_size=11, max_size=11),
    threshold=st.one_of(st.integers(min_value=0, max_value=255), st.sampled_from((0, 255))),
)
def test_outside_mask_numpy_matches_byte_loop(left, right, support, threshold) -> None:
    def raster(mode: str, data: bytes) -> bytes:
        with io.BytesIO() as stream, Image.frombytes(mode, (4, 3), data) as image:
            image.save(stream, format="PNG")
            return stream.getvalue()

    # The original loop treats any nonzero mask byte as editable. Anchor one preserved sample.
    mask_bytes = support + b"\x00"
    changed = bytes(
        any(abs(left[offset + band] - right[offset + band]) > threshold for band in range(4))
        for offset in range(0, len(left), 4)
    )
    expected = sum(
        delta for delta, editable in zip(changed, mask_bytes, strict=True) if not editable
    )
    assert outside_user_mask_changes(
        raster("RGBA", left),
        raster("RGBA", right),
        raster("L", mask_bytes),
        max_image_pixels=12,
        threshold=threshold,
    ) == (expected, mask_bytes.count(0))


def test_outside_mask_with_no_preserved_pixels_is_refused() -> None:
    with pytest.raises(ValueError, match="no preserved pixels"):
        outside_user_mask_changes(
            png((80, 80, 80)),
            changed_png(),
            mask((0, 0, 4, 3)),
            max_image_pixels=12,
            threshold=0,
        )


def request(
    candidate: bytes | None = None,
    *,
    support: bytes | None = None,
    protected: bytes | None = None,
    global_edit: bool = False,
    claimed_media_type: str = "image/png",
    size: tuple[int, int] = (4, 3),
    max_candidate_bytes: int = 1_000_000,
    outside_support_mode: Literal["off", "report", "gate"] = "gate",
) -> TechnicalVerificationRequest:
    source = png((0, 0, 0))
    value = changed_png() if candidate is None else candidate
    return TechnicalVerificationRequest(
        source_bytes=source,
        candidate_bytes=value,
        expected_source_sha256=hashlib.sha256(source).hexdigest(),
        claimed_candidate_sha256=hashlib.sha256(value).hexdigest(),
        claimed_candidate_media_type=claimed_media_type,
        expected_width=size[0],
        expected_height=size[1],
        max_candidate_bytes=max_candidate_bytes,
        max_image_pixels=1_000,
        support_mask_png=support,
        protected_mask_png=protected,
        global_edit=global_edit,
        outside_support_mode=outside_support_mode,
        pixel_change_threshold=0,
    )


def checks(report: object) -> dict[TechnicalCheckId, TechnicalCheckStatus]:
    return {item.check_id: item.status for item in report.checks}  # type: ignore[attr-defined]


def test_pixel_change_threshold_has_no_source_default_and_takes_an_override() -> None:
    """R3-CONFIG-CLEANUP A4: the caller states the tolerance; a missing one is refused."""

    assert TechnicalVerificationRequest.model_fields["pixel_change_threshold"].is_required()
    payload = request().model_dump()
    del payload["pixel_change_threshold"]
    with pytest.raises(ValidationError, match="pixel_change_threshold"):
        TechnicalVerificationRequest.model_validate(payload)
    for invalid in (-1, 256, 1.5, True, "0"):
        with pytest.raises(ValidationError):
            TechnicalVerificationRequest.model_validate(
                {**payload, "pixel_change_threshold": invalid}
            )
    wide = {**payload, "pixel_change_threshold": 255}
    assert TechnicalVerificationRequest.model_validate(wide).pixel_change_threshold == 255


def test_local_candidate_passes_only_when_raw_change_stays_inside_support() -> None:
    report = verify_raw_candidate(request(support=mask((1, 1, 2, 2))))

    assert report.outcome is TechnicalOutcome.PASSED
    assert report.pixel_metrics is not None
    assert report.pixel_metrics.changed_pixels == 1
    assert report.pixel_metrics.outside_support_changed_pixels == 0
    assert checks(report)[TechnicalCheckId.OUTSIDE_SUPPORT_CHANGES] is TechnicalCheckStatus.PASSED


def test_corrupt_oversized_wrong_mime_and_wrong_canvas_fail_closed() -> None:
    absent = verify_raw_candidate(request(b""))
    assert absent.outcome is TechnicalOutcome.FAILED

    corrupt = b"not-an-image"
    assert verify_raw_candidate(request(corrupt)).outcome is TechnicalOutcome.FAILED

    oversized = verify_raw_candidate(request(max_candidate_bytes=1))
    assert oversized.outcome is TechnicalOutcome.FAILED
    assert checks(oversized)[TechnicalCheckId.CANDIDATE_SIZE] is TechnicalCheckStatus.FAILED

    wrong_mime = verify_raw_candidate(request(claimed_media_type="image/jpeg"))
    assert wrong_mime.outcome is TechnicalOutcome.FAILED

    wrong_canvas = verify_raw_candidate(request(size=(5, 3)))
    assert wrong_canvas.outcome is TechnicalOutcome.FAILED
    assert checks(wrong_canvas)[TechnicalCheckId.CANDIDATE_CANVAS] is TechnicalCheckStatus.FAILED
    assert (
        checks(wrong_canvas)[TechnicalCheckId.CANDIDATE_FULL_DECODE] is TechnicalCheckStatus.PASSED
    )


def test_digest_mismatch_and_source_reuse_are_distinct_failures() -> None:
    invalid_digest = request().model_copy(update={"claimed_candidate_sha256": "f" * 64})
    assert verify_raw_candidate(invalid_digest).outcome is TechnicalOutcome.FAILED

    source = png((0, 0, 0))
    reused = verify_raw_candidate(request(source, support=mask((0, 0, 4, 3))))
    assert reused.outcome is TechnicalOutcome.NOT_COMPLETED
    assert checks(reused)[TechnicalCheckId.SOURCE_REUSE] is TechnicalCheckStatus.FAILED


def test_outside_support_and_protected_changes_reject_candidate() -> None:
    outside = verify_raw_candidate(request(support=mask((0, 0, 1, 1))))
    assert outside.outcome is TechnicalOutcome.NOT_COMPLETED
    assert outside.pixel_metrics is not None
    assert outside.pixel_metrics.outside_support_changed_pixels == 1

    protected = verify_raw_candidate(
        request(
            support=mask((1, 1, 2, 2)),
            protected=mask((1, 1, 2, 2)),
        )
    )
    assert protected.outcome is TechnicalOutcome.NOT_COMPLETED
    assert protected.pixel_metrics is not None
    assert protected.pixel_metrics.protected_changed_pixels == 1


def test_global_edit_marks_outside_support_diagnostic_not_applicable() -> None:
    report = verify_raw_candidate(request(global_edit=True))

    assert report.outcome is TechnicalOutcome.PASSED
    assert (
        checks(report)[TechnicalCheckId.OUTSIDE_SUPPORT_CHANGES]
        is TechnicalCheckStatus.NOT_APPLICABLE
    )
    assert report.pixel_metrics is not None
    assert report.pixel_metrics.outside_support_change_ratio is None


def test_missing_local_geometry_and_wrong_mask_canvas_require_review_or_fail() -> None:
    missing = verify_raw_candidate(request())
    assert missing.outcome is TechnicalOutcome.NEEDS_REVIEW

    wrong_mask = Image.new("L", (2, 2), 255)
    invalid = verify_raw_candidate(request(support=encode_binary_mask(wrong_mask)))
    assert invalid.outcome is TechnicalOutcome.FAILED


def test_metrics_reject_nan_out_of_bounds_and_inconsistent_counts() -> None:
    valid = {
        "canvas_pixels": 4,
        "changed_pixels": 1,
        "changed_ratio": 0.25,
    }
    with pytest.raises(ValidationError):
        PixelChangeMetrics.model_validate(dict(valid, changed_ratio=math.nan))
    with pytest.raises(ValidationError):
        PixelChangeMetrics.model_validate(dict(valid, changed_ratio=1.1))
    with pytest.raises(ValidationError, match="exceeds"):
        PixelChangeMetrics.model_validate(dict(valid, changed_pixels=5))
