"""Deterministic verification of raw editor candidate bytes.

The verifier also decides how the checked image's preservation outside the approved
edit was proven, as a ``PreservationEvidenceClass`` (R3-P, user decision 153). The
``pixel_exact`` and ``semantic`` modes keep the legacy checks unchanged; the class is
``pixel_exact_certified`` only when zero outside pixels changed at a zero per-pixel
threshold. The ``bounded_drift`` mode adds the candidate format parity gate, the
deterministic bounded-drift metrics with their bound evidence and, for a composite
final, the seam check.
"""

from __future__ import annotations

import hashlib
import io
import warnings
from collections.abc import Callable, Iterable
from enum import StrEnum
from typing import Annotated, Self

from PIL import Image, ImageOps
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictBytes,
    StrictFloat,
    StrictInt,
    model_validator,
)

from image_correction.bounded_drift import (
    MAX_PROTECTED_REGIONS,
    BoundedDriftBudgetError,
    BoundedDriftEvidence,
    BoundedDriftInterruptedError,
    BoundedDriftReport,
    BoundedDriftSettings,
)
from image_correction.contracts import PreservationModeName, Sha256Digest
from image_correction.deterministic_composite import (
    CompositeRefusalError,
    candidate_color_interpretation,
    canonical_rgba8,
    resize_rgb,
)
from image_correction.image_headers import read_encoded_image_header
from image_correction.masking import MaskValidationError, ValidatedMask, validate_mask_png

MAX_TECHNICAL_CHECKS = 32
MAX_TECHNICAL_REASON = 2_048


class TechnicalModel(BaseModel):
    """Base for immutable deterministic-verification records."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class TechnicalCheckId(StrEnum):
    SOURCE_IDENTITY = "source_identity"
    CANDIDATE_SIZE = "candidate_size"
    CANDIDATE_DIGEST = "candidate_digest"
    CANDIDATE_HEADER = "candidate_header"
    CANDIDATE_MIME = "candidate_mime"
    CANDIDATE_CANVAS = "candidate_canvas"
    CANDIDATE_FULL_DECODE = "candidate_full_decode"
    SOURCE_REUSE = "source_reuse"
    OUTSIDE_SUPPORT_CHANGES = "outside_support_changes"
    PROTECTED_REGION_CHANGES = "protected_region_changes"
    # R3-P: evaluated in ``bounded_drift`` mode, not applicable in the legacy modes.
    CANDIDATE_FORMAT_PARITY = "candidate_format_parity"
    BOUNDED_DRIFT = "bounded_drift"
    COMPOSITE_SEAM = "composite_seam"


# Protocol-bound: the complete check set of reports written before R3-P. A stored legacy
# report stays readable (for example by the WP10 replay) but carries no preservation
# evidence class.
LEGACY_TECHNICAL_CHECK_IDS = frozenset(
    {
        TechnicalCheckId.SOURCE_IDENTITY,
        TechnicalCheckId.CANDIDATE_SIZE,
        TechnicalCheckId.CANDIDATE_DIGEST,
        TechnicalCheckId.CANDIDATE_HEADER,
        TechnicalCheckId.CANDIDATE_MIME,
        TechnicalCheckId.CANDIDATE_CANVAS,
        TechnicalCheckId.CANDIDATE_FULL_DECODE,
        TechnicalCheckId.SOURCE_REUSE,
        TechnicalCheckId.OUTSIDE_SUPPORT_CHANGES,
        TechnicalCheckId.PROTECTED_REGION_CHANGES,
    }
)
_BOUNDED_DRIFT_CHECK_IDS = (
    TechnicalCheckId.CANDIDATE_FORMAT_PARITY,
    TechnicalCheckId.BOUNDED_DRIFT,
    TechnicalCheckId.COMPOSITE_SEAM,
)


class TechnicalCheckStatus(StrEnum):
    PASSED = "passed"
    FAILED = "failed"
    UNVERIFIABLE = "unverifiable"
    NOT_APPLICABLE = "not_applicable"


class TechnicalOutcome(StrEnum):
    PASSED = "passed"
    NEEDS_REVIEW = "needs_review"
    NOT_COMPLETED = "not_completed"
    FAILED = "failed"


class PreservationEvidenceClass(StrEnum):
    """How preservation outside the approved edit was proven (decision 153).

    ``pixel_exact_certified``: zero changed outside pixels measured at a zero per-pixel
    threshold. ``bounded_drift_verified``: the bounded-drift metrics passed under the
    bound thresholds. ``semantic_only``: only the visual verifier judged preservation
    (assigned by the result gate). ``unverified``: nothing was proven.
    """

    PIXEL_EXACT_CERTIFIED = "pixel_exact_certified"
    BOUNDED_DRIFT_VERIFIED = "bounded_drift_verified"
    SEMANTIC_ONLY = "semantic_only"
    UNVERIFIED = "unverified"


# Safety-bound allowlist: the only classes that may reach automated acceptance.
AUTOMATED_PRESERVATION_CLASSES = frozenset(
    {
        PreservationEvidenceClass.PIXEL_EXACT_CERTIFIED,
        PreservationEvidenceClass.BOUNDED_DRIFT_VERIFIED,
    }
)


class TechnicalCheck(TechnicalModel):
    """One stable deterministic check and its bounded explanation."""

    check_id: TechnicalCheckId
    status: TechnicalCheckStatus
    reason: Annotated[str, Field(min_length=1, max_length=MAX_TECHNICAL_REASON)]


UnitRatio = Annotated[StrictFloat, Field(ge=0.0, le=1.0, allow_inf_nan=False)]


class PixelChangeMetrics(TechnicalModel):
    """Raw same-mode pixel diagnostics without alignment or candidate rewriting."""

    canvas_pixels: StrictInt = Field(gt=0)
    changed_pixels: StrictInt = Field(ge=0)
    changed_ratio: UnitRatio
    support_pixels: StrictInt | None = Field(default=None, ge=0)
    outside_support_changed_pixels: StrictInt | None = Field(default=None, ge=0)
    outside_support_change_ratio: UnitRatio | None = None
    changed_pixels_outside_support_ratio: UnitRatio | None = None
    protected_pixels: StrictInt | None = Field(default=None, ge=0)
    protected_changed_pixels: StrictInt | None = Field(default=None, ge=0)
    protected_change_ratio: UnitRatio | None = None
    # The per-channel threshold the counts above were measured with; None only in a
    # report written before R3-P, which therefore never certifies pixel-exact evidence.
    pixel_change_threshold: StrictInt | None = Field(default=None, ge=0, le=255)

    @model_validator(mode="after")
    def validate_counts(self) -> Self:
        if self.changed_pixels > self.canvas_pixels:
            raise ValueError("changed pixel count exceeds the canvas")
        if self.support_pixels is not None and self.support_pixels > self.canvas_pixels:
            raise ValueError("support pixel count exceeds the canvas")
        if (
            self.outside_support_changed_pixels is not None
            and self.outside_support_changed_pixels > self.changed_pixels
        ):
            raise ValueError("outside-support changes exceed all changed pixels")
        if self.protected_pixels is not None and self.protected_pixels > self.canvas_pixels:
            raise ValueError("protected pixel count exceeds the canvas")
        if (
            self.protected_changed_pixels is not None
            and self.protected_pixels is not None
            and self.protected_changed_pixels > self.protected_pixels
        ):
            raise ValueError("protected changes exceed protected pixels")
        return self


class TechnicalVerificationRequest(TechnicalModel):
    """Trusted inputs and calibrated thresholds for one raw candidate check.

    R3-P fields, all accepted only in ``bounded_drift`` mode:

    * ``bounded_drift`` and ``route_profile_sha256``: the route's threshold set and the
      digest of its verification profile, both required in that mode.
    * ``protected_region_masks_png``: one source-canvas mask per protected region in
      evidence order; it replaces the single legacy ``protected_mask_png``.
    * ``seam_raw_candidate_bytes``: the raw candidate, given exactly when the checked
      image is a composite final, so the seam across its support boundary is measured.
    * ``delivered_by_composite``: the checked image is a composite route's raw
      candidate; the composite final it feeds carries the preservation evidence.
    """

    source_bytes: StrictBytes = Field(repr=False, min_length=1)
    candidate_bytes: StrictBytes = Field(repr=False)
    expected_source_sha256: Sha256Digest
    claimed_candidate_sha256: Sha256Digest
    claimed_candidate_media_type: str = Field(min_length=1, max_length=64)
    expected_width: StrictInt = Field(gt=0)
    expected_height: StrictInt = Field(gt=0)
    max_candidate_bytes: StrictInt = Field(gt=0, le=512 * 1024 * 1024)
    max_image_pixels: StrictInt = Field(gt=0, le=268_435_456)
    support_mask_png: StrictBytes | None = Field(default=None, repr=False)
    protected_mask_png: StrictBytes | None = Field(default=None, repr=False)
    global_edit: StrictBool = False
    pixel_change_threshold: StrictInt = Field(default=0, ge=0, le=255)
    max_outside_support_change_ratio: UnitRatio = 0.0
    max_protected_change_ratio: UnitRatio = 0.0
    preservation_mode: PreservationModeName = "pixel_exact"
    bounded_drift: BoundedDriftSettings | None = None
    route_profile_sha256: Sha256Digest | None = None
    protected_region_masks_png: tuple[StrictBytes, ...] = Field(
        default=(), max_length=MAX_PROTECTED_REGIONS, repr=False
    )
    seam_raw_candidate_bytes: StrictBytes | None = Field(default=None, repr=False)
    delivered_by_composite: StrictBool = False

    @model_validator(mode="after")
    def validate_canvas_bound(self) -> Self:
        if self.expected_width * self.expected_height > self.max_image_pixels:
            raise ValueError("expected canvas exceeds the configured pixel bound")
        if self.preservation_mode != "bounded_drift":
            if (
                self.bounded_drift is not None
                or self.route_profile_sha256 is not None
                or self.protected_region_masks_png
                or self.seam_raw_candidate_bytes is not None
                or self.delivered_by_composite
            ):
                raise ValueError("bounded-drift inputs require bounded_drift preservation")
            return self
        if self.bounded_drift is None or self.route_profile_sha256 is None:
            raise ValueError("bounded_drift preservation requires thresholds and a route profile")
        if self.protected_mask_png is not None:
            raise ValueError("bounded_drift preservation takes one mask per protected region")
        if self.delivered_by_composite and (
            self.global_edit
            or self.seam_raw_candidate_bytes is not None
            or self.protected_region_masks_png
        ):
            raise ValueError("a composite route's raw candidate carries no preservation inputs")
        if self.seam_raw_candidate_bytes is not None and (
            self.global_edit or self.support_mask_png is None
        ):
            raise ValueError("a composite final requires its local support mask")
        return self


class TechnicalVerificationReport(TechnicalModel):
    """Complete deterministic result suitable for the application result gate."""

    outcome: TechnicalOutcome
    source_sha256: Sha256Digest
    candidate_sha256: Sha256Digest
    candidate_media_type: str | None = Field(default=None, max_length=64)
    candidate_width: StrictInt | None = Field(default=None, gt=0)
    candidate_height: StrictInt | None = Field(default=None, gt=0)
    candidate_mode: str | None = Field(default=None, max_length=32)
    checks: Annotated[
        tuple[TechnicalCheck, ...], Field(min_length=1, max_length=MAX_TECHNICAL_CHECKS)
    ]
    pixel_metrics: PixelChangeMetrics | None = None
    preservation_evidence_class: PreservationEvidenceClass = PreservationEvidenceClass.UNVERIFIED
    bounded_drift: BoundedDriftEvidence | None = None

    @model_validator(mode="after")
    def require_unique_complete_checks(self) -> Self:
        check_ids = [item.check_id for item in self.checks]
        if len(check_ids) != len(set(check_ids)):
            raise ValueError("technical check IDs must be unique")
        legacy = set(check_ids) == LEGACY_TECHNICAL_CHECK_IDS
        if not legacy and set(check_ids) != set(TechnicalCheckId):
            raise ValueError("technical report must contain every stable check ID")
        if self.outcome is TechnicalOutcome.PASSED and any(
            item.status in {TechnicalCheckStatus.FAILED, TechnicalCheckStatus.UNVERIFIABLE}
            for item in self.checks
        ):
            raise ValueError("a passed technical report cannot contain failed or unknown checks")
        evidence_class = self.preservation_evidence_class
        if legacy and (
            evidence_class is not PreservationEvidenceClass.UNVERIFIED
            or self.bounded_drift is not None
        ):
            raise ValueError("a legacy technical report carries no preservation evidence")
        if evidence_class is PreservationEvidenceClass.SEMANTIC_ONLY:
            raise ValueError("semantic_only is assigned by the result gate only")
        if (
            evidence_class is not PreservationEvidenceClass.UNVERIFIED
            and self.outcome is not TechnicalOutcome.PASSED
        ):
            raise ValueError("preservation evidence requires a passed technical outcome")
        if legacy:
            return self
        status = {item.check_id: item.status for item in self.checks}
        if (
            evidence_class is PreservationEvidenceClass.PIXEL_EXACT_CERTIFIED
            and not _certifies_pixel_exact(status, self.pixel_metrics)
        ):
            raise ValueError("pixel-exact evidence requires zero measured outside changes")
        if (
            evidence_class is PreservationEvidenceClass.BOUNDED_DRIFT_VERIFIED
            and not _verifies_bounded_drift(status, self.bounded_drift)
        ):
            raise ValueError("bounded-drift evidence requires a passed bound measurement")
        # A check status alone never grants acceptance: the result gate reads only the
        # class and the bound evidence, so a hand-built report without evidence stays
        # ``unverified`` whatever its check statuses say.
        evidence = self.bounded_drift
        if evidence is None:
            return self
        if status[TechnicalCheckId.BOUNDED_DRIFT] is TechnicalCheckStatus.NOT_APPLICABLE:
            raise ValueError("bounded-drift evidence requires the bounded-drift check")
        if (evidence.report.canvas_width, evidence.report.canvas_height) != (
            self.candidate_width,
            self.candidate_height,
        ):
            raise ValueError("bounded-drift evidence describes another canvas")
        if (
            status[TechnicalCheckId.COMPOSITE_SEAM] is TechnicalCheckStatus.PASSED
            and evidence.report.seam is None
        ):
            raise ValueError("a passed seam check requires seam metrics")
        return self


def _certifies_pixel_exact(
    status: dict[TechnicalCheckId, TechnicalCheckStatus],
    metrics: PixelChangeMetrics | None,
) -> bool:
    # Measured decoded pixels only: a local support, a zero per-channel threshold and
    # zero changed pixels outside it (PM triage 8; never a capability flag).
    return (
        status[TechnicalCheckId.OUTSIDE_SUPPORT_CHANGES] is TechnicalCheckStatus.PASSED
        and metrics is not None
        and metrics.pixel_change_threshold == 0
        and metrics.support_pixels is not None
        and metrics.outside_support_changed_pixels == 0
    )


def _verifies_bounded_drift(
    status: dict[TechnicalCheckId, TechnicalCheckStatus],
    evidence: BoundedDriftEvidence | None,
) -> bool:
    return (
        status[TechnicalCheckId.BOUNDED_DRIFT] is TechnicalCheckStatus.PASSED
        and evidence is not None
        and evidence.report.verdict == "passed"
    )


StopPredicate = Callable[[], bool]


def verify_raw_candidate(
    request: TechnicalVerificationRequest,
    *,
    should_stop: StopPredicate | None = None,
) -> TechnicalVerificationReport:
    """Validate raw candidate identity, decoding, canvas, and preservation diagnostics.

    ``should_stop`` bounds the bounded-drift measurement: when it returns anything but
    ``False`` (or raises), ``BoundedDriftInterruptedError`` propagates so the caller
    reports cancellation or the deadline instead of a verification result.
    """

    if not isinstance(request, TechnicalVerificationRequest):
        raise TypeError("request must be a TechnicalVerificationRequest")
    if should_stop is not None and not callable(should_stop):
        raise TypeError("should_stop must be callable")
    source_sha256 = hashlib.sha256(request.source_bytes).hexdigest()
    candidate_sha256 = hashlib.sha256(request.candidate_bytes).hexdigest()
    checks: dict[TechnicalCheckId, TechnicalCheck] = {}

    def record(check_id: TechnicalCheckId, status: TechnicalCheckStatus, reason: str) -> None:
        checks[check_id] = TechnicalCheck(check_id=check_id, status=status, reason=reason)

    bounded = request.preservation_mode == "bounded_drift"
    # Bounded drift is measured on the delivered image: a native raw candidate, a raw
    # global edit, or a composite final; never on a composite route's raw candidate.
    measured_here = bounded and not request.delivered_by_composite
    composite_final = request.seam_raw_candidate_bytes is not None
    if not bounded:
        for check_id in _BOUNDED_DRIFT_CHECK_IDS:
            record(
                check_id,
                TechnicalCheckStatus.NOT_APPLICABLE,
                "checked only in bounded_drift preservation mode",
            )
    elif request.delivered_by_composite:
        record(
            TechnicalCheckId.CANDIDATE_FORMAT_PARITY,
            TechnicalCheckStatus.NOT_APPLICABLE,
            "the deterministic composite applies the format gates to this raw candidate",
        )
        record(
            TechnicalCheckId.BOUNDED_DRIFT,
            TechnicalCheckStatus.NOT_APPLICABLE,
            "bounded drift is verified on the composite final this raw candidate feeds",
        )
    if not composite_final and TechnicalCheckId.COMPOSITE_SEAM not in checks:
        record(
            TechnicalCheckId.COMPOSITE_SEAM,
            TechnicalCheckStatus.NOT_APPLICABLE,
            "a seam exists only on a composite final",
        )

    if source_sha256 != request.expected_source_sha256:
        record(
            TechnicalCheckId.SOURCE_IDENTITY,
            TechnicalCheckStatus.FAILED,
            "source digest mismatch",
        )
        return _early_report(
            TechnicalOutcome.FAILED,
            source_sha256,
            candidate_sha256,
            checks,
            "not evaluated because source identity failed",
        )
    record(TechnicalCheckId.SOURCE_IDENTITY, TechnicalCheckStatus.PASSED, "source digest matched")

    if not request.candidate_bytes or len(request.candidate_bytes) > request.max_candidate_bytes:
        record(
            TechnicalCheckId.CANDIDATE_SIZE,
            TechnicalCheckStatus.FAILED,
            "candidate byte size is empty or exceeds the configured bound",
        )
        return _early_report(
            TechnicalOutcome.FAILED,
            source_sha256,
            candidate_sha256,
            checks,
            "not evaluated because candidate size failed",
        )
    record(
        TechnicalCheckId.CANDIDATE_SIZE,
        TechnicalCheckStatus.PASSED,
        "candidate byte size is within the configured bound",
    )

    if candidate_sha256 != request.claimed_candidate_sha256:
        record(
            TechnicalCheckId.CANDIDATE_DIGEST,
            TechnicalCheckStatus.FAILED,
            "candidate digest does not match editor metadata",
        )
        return _early_report(
            TechnicalOutcome.FAILED,
            source_sha256,
            candidate_sha256,
            checks,
            "not evaluated because candidate identity failed",
        )
    record(
        TechnicalCheckId.CANDIDATE_DIGEST,
        TechnicalCheckStatus.PASSED,
        "candidate digest matched editor metadata",
    )

    try:
        header = read_encoded_image_header(
            request.candidate_bytes,
            max_image_pixels=request.max_image_pixels,
        )
    except ValueError:
        record(
            TechnicalCheckId.CANDIDATE_HEADER,
            TechnicalCheckStatus.FAILED,
            "candidate header is corrupt, unsupported, or exceeds the pixel bound",
        )
        return _early_report(
            TechnicalOutcome.FAILED,
            source_sha256,
            candidate_sha256,
            checks,
            "not evaluated because candidate header validation failed",
        )
    record(
        TechnicalCheckId.CANDIDATE_HEADER,
        TechnicalCheckStatus.PASSED,
        "candidate header decoded within the pixel bound",
    )

    if header.media_type != request.claimed_candidate_media_type:
        record(
            TechnicalCheckId.CANDIDATE_MIME,
            TechnicalCheckStatus.FAILED,
            "candidate media type does not match its raw bytes",
        )
    else:
        record(
            TechnicalCheckId.CANDIDATE_MIME,
            TechnicalCheckStatus.PASSED,
            "candidate media type matches its raw bytes",
        )
    if (header.width, header.height) != (request.expected_width, request.expected_height):
        record(
            TechnicalCheckId.CANDIDATE_CANVAS,
            TechnicalCheckStatus.FAILED,
            "candidate canvas does not match the canonical source canvas",
        )
    else:
        record(
            TechnicalCheckId.CANDIDATE_CANVAS,
            TechnicalCheckStatus.PASSED,
            "candidate canvas matches the canonical source canvas",
        )
    metadata_failed = any(
        checks[item].status is TechnicalCheckStatus.FAILED
        for item in (TechnicalCheckId.CANDIDATE_MIME, TechnicalCheckId.CANDIDATE_CANVAS)
    )

    try:
        candidate_image = _decode_full_image(
            request.candidate_bytes,
            max_image_pixels=request.max_image_pixels,
        )
    except ValueError:
        record(
            TechnicalCheckId.CANDIDATE_FULL_DECODE,
            TechnicalCheckStatus.FAILED,
            "candidate pixels could not be fully decoded",
        )
        return _early_report(
            TechnicalOutcome.FAILED,
            source_sha256,
            candidate_sha256,
            checks,
            "not evaluated because full pixel decoding failed",
            media_type=header.media_type,
            width=header.width,
            height=header.height,
        )
    if candidate_image.size != (header.width, header.height):
        record(
            TechnicalCheckId.CANDIDATE_FULL_DECODE,
            TechnicalCheckStatus.FAILED,
            "fully decoded candidate canvas differs from its canonical header",
        )
        return _early_report(
            TechnicalOutcome.FAILED,
            source_sha256,
            candidate_sha256,
            checks,
            "not evaluated because full pixel decoding failed",
            media_type=header.media_type,
            width=header.width,
            height=header.height,
            mode=candidate_image.mode,
        )
    record(
        TechnicalCheckId.CANDIDATE_FULL_DECODE,
        TechnicalCheckStatus.PASSED,
        "candidate pixels decoded fully without resize, alignment, or recoloring",
    )
    if metadata_failed:
        return _early_report(
            TechnicalOutcome.FAILED,
            source_sha256,
            candidate_sha256,
            checks,
            "not evaluated because candidate metadata failed",
            media_type=header.media_type,
            width=header.width,
            height=header.height,
            mode=candidate_image.mode,
        )
    raw_mode = candidate_image.mode

    if measured_here:
        # PM triage 6: the composite path's format gates (single frame, 8-bit RGB or
        # RGBA, identity EXIF orientation, opaque alpha, reproducible colour metadata)
        # apply to every delivered image, so a metric never compares misread samples.
        try:
            source_canonical = canonical_rgba8(
                request.source_bytes, max_image_pixels=request.max_image_pixels, role="source"
            )
            candidate_canonical = canonical_rgba8(
                request.candidate_bytes,
                max_image_pixels=request.max_image_pixels,
                role="candidate",
            )
        except CompositeRefusalError as refusal:
            record(
                TechnicalCheckId.CANDIDATE_FORMAT_PARITY,
                TechnicalCheckStatus.FAILED,
                f"pixel interpretation is ambiguous: {refusal.code.value}",
            )
            return _early_report(
                TechnicalOutcome.FAILED,
                source_sha256,
                candidate_sha256,
                checks,
                "not evaluated because candidate format parity failed",
                media_type=header.media_type,
                width=header.width,
                height=header.height,
                mode=raw_mode,
            )
        if (
            candidate_color_interpretation(source_canonical.color, candidate_canonical.color)
            is None
        ):
            record(
                TechnicalCheckId.CANDIDATE_FORMAT_PARITY,
                TechnicalCheckStatus.FAILED,
                "candidate colour metadata does not match the source",
            )
            return _early_report(
                TechnicalOutcome.FAILED,
                source_sha256,
                candidate_sha256,
                checks,
                "not evaluated because candidate format parity failed",
                media_type=header.media_type,
                width=header.width,
                height=header.height,
                mode=raw_mode,
            )
        if source_canonical.size != candidate_canonical.size:
            # Only a fixed-canvas route reaches this: its canvas check passed, but drift
            # cannot be measured across canvases, so a person reviews it (as the legacy
            # modes do for a raw comparison across canvases).
            record(
                TechnicalCheckId.CANDIDATE_FORMAT_PARITY,
                TechnicalCheckStatus.UNVERIFIABLE,
                "bounded drift requires the candidate on the source canvas",
            )
            return _early_report(
                TechnicalOutcome.NEEDS_REVIEW,
                source_sha256,
                candidate_sha256,
                checks,
                "not evaluated because the candidate canvas differs from the source canvas",
                media_type=header.media_type,
                width=header.width,
                height=header.height,
                mode=raw_mode,
            )
        record(
            TechnicalCheckId.CANDIDATE_FORMAT_PARITY,
            TechnicalCheckStatus.PASSED,
            "candidate format, orientation, alpha and colour metadata match the source",
        )
        # Fully opaque by the gate above, so RGB keeps every sample of both images.
        source_image = source_canonical.rgba.convert("RGB")
        candidate_image = candidate_canonical.rgba.convert("RGB")
    else:
        try:
            source_image = _decode_full_image(
                request.source_bytes,
                max_image_pixels=request.max_image_pixels,
            )
        except ValueError:
            record(
                TechnicalCheckId.SOURCE_IDENTITY,
                TechnicalCheckStatus.FAILED,
                "bound source pixels could not be fully decoded",
            )
            return _early_report(
                TechnicalOutcome.FAILED,
                source_sha256,
                candidate_sha256,
                checks,
                "not evaluated because bound source decoding failed",
                media_type=header.media_type,
                width=header.width,
                height=header.height,
                mode=raw_mode,
            )

    comparable_modes = {"L", "LA", "RGB", "RGBA"}
    if (
        source_image.size != candidate_image.size
        or source_image.mode != candidate_image.mode
        or source_image.mode not in comparable_modes
    ):
        record(
            TechnicalCheckId.SOURCE_REUSE,
            TechnicalCheckStatus.UNVERIFIABLE,
            "raw source-reuse comparison requires identical canvas and pixel mode",
        )
        record(
            TechnicalCheckId.OUTSIDE_SUPPORT_CHANGES,
            TechnicalCheckStatus.UNVERIFIABLE,
            "raw leakage metrics require identical source and candidate pixel modes",
        )
        record(
            TechnicalCheckId.PROTECTED_REGION_CHANGES,
            TechnicalCheckStatus.UNVERIFIABLE,
            "raw protected metrics require identical source and candidate pixel modes",
        )
        return _early_report(
            TechnicalOutcome.NEEDS_REVIEW,
            source_sha256,
            candidate_sha256,
            checks,
            "not evaluated because the raw pixel comparison is unavailable",
            media_type=header.media_type,
            width=header.width,
            height=header.height,
            mode=raw_mode,
        )

    changed_flags = _changed_pixel_flags(
        source_image,
        candidate_image,
        threshold=request.pixel_change_threshold,
    )
    changed_pixels = sum(changed_flags)
    if candidate_sha256 == source_sha256 or changed_pixels == 0:
        record(
            TechnicalCheckId.SOURCE_REUSE,
            TechnicalCheckStatus.FAILED,
            "editor output is identical to the source at byte or raw-pixel level",
        )
        reuse_outcome = TechnicalOutcome.NOT_COMPLETED
    else:
        record(
            TechnicalCheckId.SOURCE_REUSE,
            TechnicalCheckStatus.PASSED,
            "candidate is distinct from the source at raw-pixel level",
        )
        reuse_outcome = TechnicalOutcome.PASSED

    metrics_values: dict[str, int | float | None] = {
        "canvas_pixels": request.expected_width * request.expected_height,
        "changed_pixels": changed_pixels,
        "changed_ratio": changed_pixels / len(changed_flags),
        "support_pixels": None,
        "outside_support_changed_pixels": None,
        "outside_support_change_ratio": None,
        "changed_pixels_outside_support_ratio": None,
        "protected_pixels": None,
        "protected_changed_pixels": None,
        "protected_change_ratio": None,
        "pixel_change_threshold": request.pixel_change_threshold,
    }
    outcome = reuse_outcome

    support: ValidatedMask | None = None
    if request.global_edit:
        record(
            TechnicalCheckId.OUTSIDE_SUPPORT_CHANGES,
            TechnicalCheckStatus.NOT_APPLICABLE,
            "outside-support leakage is not applicable to an approved global edit",
        )
    elif request.support_mask_png is None:
        record(
            TechnicalCheckId.OUTSIDE_SUPPORT_CHANGES,
            TechnicalCheckStatus.UNVERIFIABLE,
            "a local edit requires a source-canvas support mask for leakage diagnostics",
        )
        outcome = _worse_outcome(outcome, TechnicalOutcome.NEEDS_REVIEW)
    else:
        try:
            support = validate_mask_png(
                request.support_mask_png,
                width=request.expected_width,
                height=request.expected_height,
            )
            support_flags = _mask_flags(support.png)
        except MaskValidationError:
            support = None
            record(
                TechnicalCheckId.OUTSIDE_SUPPORT_CHANGES,
                TechnicalCheckStatus.FAILED,
                "support mask is invalid for the canonical source canvas",
            )
            outcome = TechnicalOutcome.FAILED
        else:
            outside_area = len(support_flags) - support.area_pixels
            if outside_area == 0:
                # PM triage 7: a support covering the whole canvas leaves nothing to
                # verify, so it never passes as preserved, whatever the mode.
                support = None
                record(
                    TechnicalCheckId.OUTSIDE_SUPPORT_CHANGES,
                    TechnicalCheckStatus.FAILED,
                    "support mask leaves no pixel outside the edit to verify",
                )
                outcome = TechnicalOutcome.FAILED
            elif measured_here and not composite_final:
                record(
                    TechnicalCheckId.OUTSIDE_SUPPORT_CHANGES,
                    TechnicalCheckStatus.NOT_APPLICABLE,
                    "outside-support drift is verified by the bounded-drift check",
                )
            else:
                outside_count = sum(
                    changed and not supported
                    for changed, supported in zip(changed_flags, support_flags, strict=True)
                )
                outside_ratio = outside_count / outside_area
                metrics_values.update(
                    support_pixels=support.area_pixels,
                    outside_support_changed_pixels=outside_count,
                    outside_support_change_ratio=outside_ratio,
                    changed_pixels_outside_support_ratio=(
                        outside_count / changed_pixels if changed_pixels else 0.0
                    ),
                )
                if outside_ratio > request.max_outside_support_change_ratio:
                    record(
                        TechnicalCheckId.OUTSIDE_SUPPORT_CHANGES,
                        TechnicalCheckStatus.FAILED,
                        "raw outside-support change ratio exceeds the configured threshold",
                    )
                    outcome = _worse_outcome(outcome, TechnicalOutcome.NOT_COMPLETED)
                else:
                    record(
                        TechnicalCheckId.OUTSIDE_SUPPORT_CHANGES,
                        TechnicalCheckStatus.PASSED,
                        "raw outside-support change ratio is within the configured threshold",
                    )

    evidence: BoundedDriftEvidence | None = None
    if measured_here:
        outcome, evidence = _bounded_drift_checks(
            request,
            source_image,
            candidate_image,
            support,
            outcome,
            record,
            should_stop,
        )
    elif bounded:
        record(
            TechnicalCheckId.PROTECTED_REGION_CHANGES,
            TechnicalCheckStatus.NOT_APPLICABLE,
            "protected regions are verified on the composite final",
        )
    elif request.protected_mask_png is None:
        record(
            TechnicalCheckId.PROTECTED_REGION_CHANGES,
            TechnicalCheckStatus.NOT_APPLICABLE,
            "no protected region was supplied for this edit",
        )
    else:
        try:
            protected = validate_mask_png(
                request.protected_mask_png,
                width=request.expected_width,
                height=request.expected_height,
            )
            protected_flags = _mask_flags(protected.png)
        except MaskValidationError:
            record(
                TechnicalCheckId.PROTECTED_REGION_CHANGES,
                TechnicalCheckStatus.FAILED,
                "protected mask is invalid for the canonical source canvas",
            )
            outcome = TechnicalOutcome.FAILED
        else:
            protected_changed = sum(
                changed and protected_pixel
                for changed, protected_pixel in zip(
                    changed_flags,
                    protected_flags,
                    strict=True,
                )
            )
            protected_ratio = protected_changed / protected.area_pixels
            metrics_values.update(
                protected_pixels=protected.area_pixels,
                protected_changed_pixels=protected_changed,
                protected_change_ratio=protected_ratio,
            )
            if protected_ratio > request.max_protected_change_ratio:
                record(
                    TechnicalCheckId.PROTECTED_REGION_CHANGES,
                    TechnicalCheckStatus.FAILED,
                    "raw protected-region change ratio exceeds the configured threshold",
                )
                outcome = _worse_outcome(outcome, TechnicalOutcome.NOT_COMPLETED)
            else:
                record(
                    TechnicalCheckId.PROTECTED_REGION_CHANGES,
                    TechnicalCheckStatus.PASSED,
                    "raw protected-region change ratio is within the configured threshold",
                )

    metrics = PixelChangeMetrics.model_validate(metrics_values)
    return _build_report(
        outcome,
        source_sha256,
        candidate_sha256,
        checks,
        media_type=header.media_type,
        width=header.width,
        height=header.height,
        mode=raw_mode,
        metrics=metrics,
        evidence=evidence,
        # A composite route's raw candidate is never delivered, so it carries no class
        # even when it happens to change nothing outside; its composite final does.
        classify=not request.delivered_by_composite,
    )


Recorder = Callable[[TechnicalCheckId, TechnicalCheckStatus, str], None]


def _bounded_drift_checks(
    request: TechnicalVerificationRequest,
    source_image: Image.Image,
    candidate_image: Image.Image,
    support: ValidatedMask | None,
    outcome: TechnicalOutcome,
    record: Recorder,
    should_stop: StopPredicate | None,
) -> tuple[TechnicalOutcome, BoundedDriftEvidence | None]:
    """Record the bounded-drift, protected and seam checks; return the new outcome."""

    has_protected = bool(request.protected_region_masks_png)
    composite_final = request.seam_raw_candidate_bytes is not None

    def unmeasured(status: TechnicalCheckStatus, reason: str) -> None:
        record(TechnicalCheckId.BOUNDED_DRIFT, status, reason)
        if has_protected:
            record(TechnicalCheckId.PROTECTED_REGION_CHANGES, status, reason)
        else:
            record(
                TechnicalCheckId.PROTECTED_REGION_CHANGES,
                TechnicalCheckStatus.NOT_APPLICABLE,
                "no protected region was supplied for this edit",
            )
        if composite_final:
            record(TechnicalCheckId.COMPOSITE_SEAM, status, reason)

    if outcome is TechnicalOutcome.FAILED:
        unmeasured(
            TechnicalCheckStatus.UNVERIFIABLE,
            "not evaluated because the support mask failed",
        )
        return outcome, None
    if not request.global_edit and support is None:
        unmeasured(
            TechnicalCheckStatus.UNVERIFIABLE,
            "a local edit requires a source-canvas support mask for bounded drift",
        )
        return _worse_outcome(outcome, TechnicalOutcome.NEEDS_REVIEW), None

    width, height = request.expected_width, request.expected_height
    protected: list[ValidatedMask] = []
    try:
        for mask_png in request.protected_region_masks_png:
            protected.append(validate_mask_png(mask_png, width=width, height=height))
    except MaskValidationError:
        # As in the legacy modes, an invalid protected mask fails the candidate; the
        # drift and seam measurements did not run.
        unmeasured(
            TechnicalCheckStatus.UNVERIFIABLE,
            "not evaluated because a protected mask is invalid",
        )
        record(
            TechnicalCheckId.PROTECTED_REGION_CHANGES,
            TechnicalCheckStatus.FAILED,
            "a protected mask is invalid for the canonical source canvas",
        )
        return TechnicalOutcome.FAILED, None

    seam_raw: Image.Image | None = None
    if request.seam_raw_candidate_bytes is not None:
        try:
            raw = canonical_rgba8(
                request.seam_raw_candidate_bytes,
                max_image_pixels=request.max_image_pixels,
                role="candidate",
            )
        except CompositeRefusalError:
            record(
                TechnicalCheckId.COMPOSITE_SEAM,
                TechnicalCheckStatus.UNVERIFIABLE,
                "the raw candidate behind the composite could not be decoded",
            )
            outcome = _worse_outcome(outcome, TechnicalOutcome.NEEDS_REVIEW)
        else:
            # A downscaled route's raw is restored exactly as the composite restored it.
            seam_raw = (
                raw.rgba.convert("RGB")
                if raw.size == (width, height)
                else resize_rgb(raw.rgba, (width, height))
            )

    settings = request.bounded_drift
    assert settings is not None and request.route_profile_sha256 is not None
    try:
        report = _measure(
            source_image,
            candidate_image,
            None if request.global_edit else support,
            protected,
            seam_raw,
            settings,
            _guarded_stop(should_stop),
            global_edit=request.global_edit,
        )
    except BoundedDriftInterruptedError:
        raise
    except BoundedDriftBudgetError:
        unmeasured(
            TechnicalCheckStatus.UNVERIFIABLE,
            "bounded-drift working memory would exceed the configured budget",
        )
        return _worse_outcome(outcome, TechnicalOutcome.NEEDS_REVIEW), None
    except Exception:
        # Fail closed with a complete report (PM triage 11), never a pass.
        unmeasured(
            TechnicalCheckStatus.UNVERIFIABLE,
            "bounded-drift measurement failed unexpectedly",
        )
        return _worse_outcome(outcome, TechnicalOutcome.NEEDS_REVIEW), None

    groups: dict[TechnicalCheckId, tuple[list[str], list[str]]] = {
        TechnicalCheckId.BOUNDED_DRIFT: ([], []),
        TechnicalCheckId.PROTECTED_REGION_CHANGES: ([], []),
        TechnicalCheckId.COMPOSITE_SEAM: ([], []),
    }
    for position, codes in enumerate((report.violations, report.unavailable)):
        for code in codes:
            groups[_check_for_code(code)][position].append(code)
    for check_id, (violations, unavailable) in groups.items():
        if check_id is TechnicalCheckId.PROTECTED_REGION_CHANGES and not has_protected:
            record(
                check_id,
                TechnicalCheckStatus.NOT_APPLICABLE,
                "no protected region was supplied for this edit",
            )
            continue
        if check_id is TechnicalCheckId.COMPOSITE_SEAM and seam_raw is None:
            continue
        if violations:
            record(
                check_id,
                TechnicalCheckStatus.FAILED,
                _codes_reason("bounded-drift limits exceeded", violations),
            )
            outcome = _worse_outcome(
                outcome,
                TechnicalOutcome.NEEDS_REVIEW
                if check_id is TechnicalCheckId.COMPOSITE_SEAM
                else TechnicalOutcome.NOT_COMPLETED,
            )
        elif unavailable:
            record(
                check_id,
                TechnicalCheckStatus.UNVERIFIABLE,
                _codes_reason("bounded-drift metrics unavailable", unavailable),
            )
            outcome = _worse_outcome(outcome, TechnicalOutcome.NEEDS_REVIEW)
        else:
            record(
                check_id,
                TechnicalCheckStatus.PASSED,
                "bounded-drift metrics are within the route's thresholds",
            )
    seam_raw_sha256 = (
        None
        if seam_raw is None or request.seam_raw_candidate_bytes is None
        else hashlib.sha256(request.seam_raw_candidate_bytes).hexdigest()
    )
    evidence = BoundedDriftEvidence(
        route_profile_sha256=request.route_profile_sha256,
        thresholds_sha256=settings.thresholds_sha256(),
        support_mask_sha256=None if request.global_edit or support is None else support.sha256,
        protected_mask_sha256s=tuple(item.sha256 for item in protected),
        # The seam binds the composite mask, which is the final's support mask.
        composite_mask_sha256=(
            None if seam_raw_sha256 is None or support is None else support.sha256
        ),
        raw_candidate_sha256=seam_raw_sha256,
        report=report,
    )
    return outcome, evidence


def _measure(
    source_image: Image.Image,
    candidate_image: Image.Image,
    support: ValidatedMask | None,
    protected: list[ValidatedMask],
    seam_raw: Image.Image | None,
    settings: BoundedDriftSettings,
    should_stop: StopPredicate,
    *,
    global_edit: bool,
) -> BoundedDriftReport:
    # Imported here so configuration loading and the legacy modes never need NumPy.
    import numpy as np
    import numpy.typing as npt

    from image_correction.bounded_drift_metrics import SeamInput, measure_bounded_drift

    def mask_array(mask: ValidatedMask) -> npt.NDArray[np.bool_]:
        with Image.open(io.BytesIO(mask.png)) as decoded:
            decoded.load()
            selected: npt.NDArray[np.bool_] = (
                np.asarray(decoded.convert("L"), dtype=np.uint8) == 255
            )
            return selected

    support_array = None if support is None else mask_array(support)
    seam = None
    if seam_raw is not None:
        if support_array is None:
            raise ValueError("a composite seam requires the composite mask")
        seam = SeamInput(raw_rgb=np.asarray(seam_raw, dtype=np.uint8), composite_mask=support_array)
    return measure_bounded_drift(
        np.asarray(source_image, dtype=np.uint8),
        np.asarray(candidate_image, dtype=np.uint8),
        support=support_array,
        global_edit=global_edit,
        protected=[mask_array(item) for item in protected],
        settings=settings,
        should_stop=should_stop,
        seam=seam,
    )


def _guarded_stop(should_stop: StopPredicate | None) -> StopPredicate:
    def stop() -> bool:
        if should_stop is None:
            return False
        try:
            return should_stop() is not False
        except Exception:
            # An unusable control stops the work rather than letting it run unbounded.
            return True

    return stop


def _check_for_code(code: str) -> TechnicalCheckId:
    # The metric module prefixes every protected and seam code; everything else is the
    # outside-support or global drift of the delivered image.
    if code.startswith("protected_"):
        return TechnicalCheckId.PROTECTED_REGION_CHANGES
    if code.startswith("seam_"):
        return TechnicalCheckId.COMPOSITE_SEAM
    return TechnicalCheckId.BOUNDED_DRIFT


def _codes_reason(prefix: str, codes: Iterable[str]) -> str:
    reason = f"{prefix}: {', '.join(codes)}"
    if len(reason) > MAX_TECHNICAL_REASON:
        return reason[: MAX_TECHNICAL_REASON - 3] + "..."
    return reason


def _decode_full_image(data: bytes, *, max_image_pixels: int) -> Image.Image:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as opened:
                if opened.width * opened.height > max_image_pixels:
                    raise ValueError("image pixel count exceeds its configured bound")
                opened.load()
                return ImageOps.exif_transpose(opened).copy()
    except (Image.DecompressionBombError, Image.DecompressionBombWarning, OSError) as error:
        raise ValueError("image could not be fully decoded") from error


def _changed_pixel_flags(
    source: Image.Image,
    candidate: Image.Image,
    *,
    threshold: int,
) -> bytes:
    bands = len(source.getbands())
    source_bytes = source.tobytes()
    candidate_bytes = candidate.tobytes()
    if len(source_bytes) != len(candidate_bytes) or len(source_bytes) % bands:
        raise ValueError("raw pixel buffers are incompatible")
    return bytes(
        1
        if any(
            abs(source_bytes[offset + band] - candidate_bytes[offset + band]) > threshold
            for band in range(bands)
        )
        else 0
        for offset in range(0, len(source_bytes), bands)
    )


def _mask_flags(png: bytes) -> bytes:
    with Image.open(io.BytesIO(png)) as image:
        image.load()
        return bytes(value == 255 for value in image.convert("L").tobytes())


def _worse_outcome(left: TechnicalOutcome, right: TechnicalOutcome) -> TechnicalOutcome:
    priority = {
        TechnicalOutcome.PASSED: 0,
        TechnicalOutcome.NEEDS_REVIEW: 1,
        TechnicalOutcome.NOT_COMPLETED: 2,
        TechnicalOutcome.FAILED: 3,
    }
    return left if priority[left] >= priority[right] else right


def _early_report(
    outcome: TechnicalOutcome,
    source_sha256: str,
    candidate_sha256: str,
    checks: dict[TechnicalCheckId, TechnicalCheck],
    unavailable_reason: str,
    *,
    media_type: str | None = None,
    width: int | None = None,
    height: int | None = None,
    mode: str | None = None,
) -> TechnicalVerificationReport:
    for check_id in TechnicalCheckId:
        if check_id not in checks:
            checks[check_id] = TechnicalCheck(
                check_id=check_id,
                status=TechnicalCheckStatus.UNVERIFIABLE,
                reason=unavailable_reason,
            )
    return _build_report(
        outcome,
        source_sha256,
        candidate_sha256,
        checks,
        media_type=media_type,
        width=width,
        height=height,
        mode=mode,
    )


def _build_report(
    outcome: TechnicalOutcome,
    source_sha256: str,
    candidate_sha256: str,
    checks: dict[TechnicalCheckId, TechnicalCheck],
    *,
    media_type: str | None = None,
    width: int | None = None,
    height: int | None = None,
    mode: str | None = None,
    metrics: PixelChangeMetrics | None = None,
    evidence: BoundedDriftEvidence | None = None,
    classify: bool = True,
) -> TechnicalVerificationReport:
    status = {check_id: item.status for check_id, item in checks.items()}
    evidence_class = PreservationEvidenceClass.UNVERIFIED
    if classify and outcome is TechnicalOutcome.PASSED:
        # The stronger measured claim wins: a composite final in bounded_drift mode
        # also measures zero outside changes and is reported as certified.
        if _certifies_pixel_exact(status, metrics):
            evidence_class = PreservationEvidenceClass.PIXEL_EXACT_CERTIFIED
        elif _verifies_bounded_drift(status, evidence):
            evidence_class = PreservationEvidenceClass.BOUNDED_DRIFT_VERIFIED
    return TechnicalVerificationReport(
        outcome=outcome,
        source_sha256=source_sha256,
        candidate_sha256=candidate_sha256,
        candidate_media_type=media_type,
        candidate_width=width,
        candidate_height=height,
        candidate_mode=mode,
        checks=tuple(checks[check_id] for check_id in TechnicalCheckId),
        pixel_metrics=metrics,
        preservation_evidence_class=evidence_class,
        bounded_drift=evidence,
    )
