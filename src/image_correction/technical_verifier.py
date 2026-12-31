"""Deterministic verification of raw editor candidate bytes."""

from __future__ import annotations

import hashlib
import io
import warnings
from enum import StrEnum
from typing import Annotated, Literal, Self

from PIL import Image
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

from image_correction.contracts import Sha256Digest
from image_correction.image_headers import displayed_image, read_encoded_image_header
from image_correction.masking import MaskValidationError, validate_mask_png
from image_correction.preservation_metric import (
    PreservationMetricBinding,
    PreservationMetricReport,
    PreservationMetricState,
    PreservationReasonCode,
    build_preservation_report,
    non_measured_report,
)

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
    """Trusted inputs and calibrated thresholds for one raw candidate check."""

    source_bytes: StrictBytes = Field(repr=False, min_length=1)
    candidate_bytes: StrictBytes = Field(repr=False)
    expected_source_sha256: Sha256Digest
    claimed_candidate_sha256: Sha256Digest
    claimed_candidate_media_type: str = Field(min_length=1, max_length=64)
    expected_width: StrictInt = Field(gt=0)
    expected_height: StrictInt = Field(gt=0)
    max_candidate_bytes: StrictInt = Field(gt=0)
    max_image_pixels: StrictInt = Field(gt=0)
    support_mask_png: StrictBytes | None = Field(default=None, repr=False)
    protected_mask_png: StrictBytes | None = Field(default=None, repr=False)
    global_edit: StrictBool = False
    # No default: every caller states the mode. Without ``preservation_metric`` a ``gate``
    # run is the legacy zero-tolerance pixel-ratio check (the composite-final invariant);
    # with it, ``gate`` is the calibrated metric and needs the bound manifest digest.
    outside_support_mode: Literal["off", "report", "gate"]
    pixel_change_threshold: StrictInt = Field(ge=0, le=255)
    max_outside_support_change_ratio: UnitRatio = 0.0
    max_protected_change_ratio: UnitRatio = 0.0
    preservation_metric: PreservationMetricBinding | None = None
    # Decision 289a: the editor chose where to add; no support mask exists, so leakage
    # outside the added object is unverifiable whatever the route's diagnostic mode.
    editor_placed: StrictBool = False

    @model_validator(mode="after")
    def validate_canvas_bound(self) -> Self:
        if self.expected_width * self.expected_height > self.max_image_pixels:
            raise ValueError("expected canvas exceeds the configured pixel bound")
        if self.editor_placed and (self.global_edit or self.support_mask_png is not None):
            raise ValueError("an editor-placed edit has neither a support mask nor a global scope")
        return self

    @model_validator(mode="after")
    def validate_metric_binding(self) -> Self:
        binding = self.preservation_metric
        if binding is None:
            return self
        manifest = binding.calibration_manifest_sha256
        if self.outside_support_mode == "off":
            raise ValueError("outside_support_mode 'off' computes nothing; drop the metric")
        if self.outside_support_mode == "report" and manifest is not None:
            raise ValueError("report mode is uncalibrated and cannot bind a calibration manifest")
        if self.outside_support_mode == "gate" and manifest is None:
            raise ValueError("gate mode with a metric requires the bound calibration manifest")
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
    # Omitted while absent so reports and digests of routes without the metric are unchanged.
    preservation_report: PreservationMetricReport | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # Omitted while false so reports of every box or global edit are unchanged.
    editor_placed: StrictBool = Field(default=False, exclude_if=lambda value: not value)

    @model_validator(mode="after")
    def require_unique_complete_checks(self) -> Self:
        check_ids = [item.check_id for item in self.checks]
        if len(check_ids) != len(set(check_ids)):
            raise ValueError("technical check IDs must be unique")
        if set(check_ids) != set(TechnicalCheckId):
            raise ValueError("technical report must contain every stable check ID")
        if self.outcome is TechnicalOutcome.PASSED and any(
            item.status in {TechnicalCheckStatus.FAILED, TechnicalCheckStatus.UNVERIFIABLE}
            for item in self.checks
        ):
            raise ValueError("a passed technical report cannot contain failed or unknown checks")
        if self.editor_placed and not any(
            item.check_id is TechnicalCheckId.OUTSIDE_SUPPORT_CHANGES
            and item.status is TechnicalCheckStatus.UNVERIFIABLE
            for item in self.checks
        ):
            raise ValueError("an editor-placed report keeps outside-support changes unverifiable")
        return self


def is_editor_placed_shape(report: TechnicalVerificationReport) -> bool:
    """Whether the only unresolved check is the editor-placed leakage gap (decision 289a).

    Fail-closed allowlist: every other check passed or was not applicable, so the
    candidate is otherwise as sound as a technical pass.
    """

    return (
        type(report) is TechnicalVerificationReport
        and report.editor_placed
        and report.outcome is TechnicalOutcome.NEEDS_REVIEW
        and all(
            item.status in {TechnicalCheckStatus.PASSED, TechnicalCheckStatus.NOT_APPLICABLE}
            or (
                item.check_id is TechnicalCheckId.OUTSIDE_SUPPORT_CHANGES
                and item.status is TechnicalCheckStatus.UNVERIFIABLE
            )
            for item in report.checks
        )
    )


def is_source_reuse_shape(report: TechnicalVerificationReport) -> bool:
    """Recognize the safe diagnostic view of a decoded deliverable with no edit left."""
    return (
        report.outcome is TechnicalOutcome.NOT_COMPLETED
        and report.pixel_metrics is not None
        and report.pixel_metrics.changed_pixels == 0
        and all(
            check.status in {TechnicalCheckStatus.PASSED, TechnicalCheckStatus.NOT_APPLICABLE}
            or check.check_id is TechnicalCheckId.SOURCE_REUSE
            for check in report.checks
        )
    )


def verify_raw_candidate(request: TechnicalVerificationRequest) -> TechnicalVerificationReport:
    """Validate raw candidate identity, decoding, canvas, and unaltered pixel diagnostics."""

    if not isinstance(request, TechnicalVerificationRequest):
        raise TypeError("request must be a TechnicalVerificationRequest")
    report = _verify_raw_candidate(request)
    if not request.editor_placed:
        return report
    return TechnicalVerificationReport.model_validate({**dict(report), "editor_placed": True})


def _verify_raw_candidate(request: TechnicalVerificationRequest) -> TechnicalVerificationReport:
    source_sha256 = hashlib.sha256(request.source_bytes).hexdigest()
    candidate_sha256 = hashlib.sha256(request.candidate_bytes).hexdigest()
    checks: dict[TechnicalCheckId, TechnicalCheck] = {}

    def record(check_id: TechnicalCheckId, status: TechnicalCheckStatus, reason: str) -> None:
        checks[check_id] = TechnicalCheck(check_id=check_id, status=status, reason=reason)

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
            mode=candidate_image.mode,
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
        mismatch_report = None
        if request.preservation_metric is not None:
            mismatch_report = non_measured_report(
                binding=request.preservation_metric,
                mode=request.outside_support_mode,
                state=PreservationMetricState.UNVERIFIABLE,
                reason=(
                    PreservationReasonCode.CANVAS_MISMATCH
                    if source_image.size != candidate_image.size
                    else PreservationReasonCode.PIXEL_MODE_MISMATCH
                ),
                source_sha256=source_sha256,
                candidate_sha256=candidate_sha256,
            )
        return _build_report(
            TechnicalOutcome.NEEDS_REVIEW,
            source_sha256,
            candidate_sha256,
            checks,
            media_type=header.media_type,
            width=header.width,
            height=header.height,
            mode=candidate_image.mode,
            preservation_report=mismatch_report,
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
    }
    outcome = reuse_outcome

    binding = request.preservation_metric
    mode = request.outside_support_mode
    preservation_report: PreservationMetricReport | None = None
    support_mask_sha256 = (
        hashlib.sha256(request.support_mask_png).hexdigest()
        if request.support_mask_png is not None
        else None
    )

    def run_metric(support_flags: bytes | None) -> PreservationMetricReport:
        assert binding is not None
        return build_preservation_report(
            binding=binding,
            mode=mode,
            source=source_image,
            candidate=candidate_image,
            support_flags=support_flags,
            support_mask_sha256=support_mask_sha256,
            global_edit=request.global_edit,
            source_sha256=source_sha256,
            candidate_sha256=candidate_sha256,
        )

    if request.editor_placed:
        record(
            TechnicalCheckId.OUTSIDE_SUPPORT_CHANGES,
            TechnicalCheckStatus.UNVERIFIABLE,
            "an editor-placed edit has no support mask; changes outside the added object "
            "are unverifiable",
        )
        outcome = _worse_outcome(outcome, TechnicalOutcome.NEEDS_REVIEW)
        if binding is not None:
            preservation_report = run_metric(None)
    elif mode == "off" and not request.global_edit:
        record(
            TechnicalCheckId.OUTSIDE_SUPPORT_CHANGES,
            TechnicalCheckStatus.NOT_APPLICABLE,
            "outside-support diagnostics are disabled by the selected route",
        )
    elif request.global_edit:
        record(
            TechnicalCheckId.OUTSIDE_SUPPORT_CHANGES,
            TechnicalCheckStatus.NOT_APPLICABLE,
            "outside-support leakage is not applicable to an approved global edit",
        )
        if binding is not None:
            preservation_report = run_metric(None)
    elif request.support_mask_png is None:
        record(
            TechnicalCheckId.OUTSIDE_SUPPORT_CHANGES,
            TechnicalCheckStatus.UNVERIFIABLE,
            "a local edit requires a source-canvas support mask for leakage diagnostics",
        )
        outcome = _worse_outcome(outcome, TechnicalOutcome.NEEDS_REVIEW)
        if binding is not None:
            preservation_report = run_metric(None)
    else:
        try:
            support = validate_mask_png(
                request.support_mask_png,
                width=request.expected_width,
                height=request.expected_height,
            )
            support_flags = _mask_flags(support.png)
        except MaskValidationError:
            record(
                TechnicalCheckId.OUTSIDE_SUPPORT_CHANGES,
                TechnicalCheckStatus.FAILED,
                "support mask is invalid for the canonical source canvas",
            )
            outcome = TechnicalOutcome.FAILED
            if binding is not None:
                preservation_report = non_measured_report(
                    binding=binding,
                    mode=mode,
                    state=PreservationMetricState.UNVERIFIABLE,
                    reason=PreservationReasonCode.SUPPORT_MASK_INVALID,
                    source_sha256=source_sha256,
                    candidate_sha256=candidate_sha256,
                    support_mask_sha256=support_mask_sha256,
                )
        else:
            outside_count = sum(
                changed and not supported
                for changed, supported in zip(changed_flags, support_flags, strict=True)
            )
            outside_area = len(support_flags) - support.area_pixels
            outside_ratio = outside_count / outside_area if outside_area else 0.0
            metrics_values.update(
                support_pixels=support.area_pixels,
                outside_support_changed_pixels=outside_count,
                outside_support_change_ratio=outside_ratio,
                changed_pixels_outside_support_ratio=(
                    outside_count / changed_pixels if changed_pixels else 0.0
                ),
            )
            if mode == "report":
                record(
                    TechnicalCheckId.OUTSIDE_SUPPORT_CHANGES,
                    TechnicalCheckStatus.NOT_APPLICABLE,
                    "outside-support ratio recorded as an uncalibrated diagnostic only",
                )
                if binding is not None:
                    preservation_report = run_metric(support_flags)
            elif binding is not None:
                preservation_report = run_metric(support_flags)
                status, reason, worst = _gate_check(preservation_report)
                record(TechnicalCheckId.OUTSIDE_SUPPORT_CHANGES, status, reason)
                if worst is not None:
                    outcome = _worse_outcome(outcome, worst)
            elif outside_ratio > request.max_outside_support_change_ratio:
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

    if request.protected_mask_png is None:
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
        mode=candidate_image.mode,
        metrics=metrics,
        preservation_report=preservation_report,
    )


def _gate_check(
    report: PreservationMetricReport,
) -> tuple[TechnicalCheckStatus, str, TechnicalOutcome | None]:
    """Map a gate-mode metric report to a check status; only the calibrated zone passes."""

    state = report.state
    if state is PreservationMetricState.WITHIN_CALIBRATED_BOUNDS:
        return (
            TechnicalCheckStatus.PASSED,
            "exterior preservation metric is within the calibrated bounds",
            None,
        )
    if state is PreservationMetricState.NEEDS_REVIEW_CALIBRATED:
        return (
            TechnicalCheckStatus.UNVERIFIABLE,
            "exterior preservation metric is in the calibrated review zone",
            TechnicalOutcome.NEEDS_REVIEW,
        )
    if state is PreservationMetricState.EXCEEDS_CALIBRATED_BOUNDS:
        return (
            TechnicalCheckStatus.FAILED,
            "exterior preservation metric exceeds the calibrated bounds",
            TechnicalOutcome.NOT_COMPLETED,
        )
    reason = report.reason_code.value if report.reason_code is not None else "unknown"
    # Fail-closed allowlist: only a declared global edit is exempt; any other state that
    # holds no measurement, an empty or covered exterior included, needs review.
    if (
        state is PreservationMetricState.NOT_APPLICABLE
        and report.reason_code is PreservationReasonCode.GLOBAL_EDIT
    ):
        return (
            TechnicalCheckStatus.NOT_APPLICABLE,
            f"exterior preservation metric is not applicable: {reason}",
            None,
        )
    return (
        TechnicalCheckStatus.UNVERIFIABLE,
        f"exterior preservation metric could not be measured: {reason}",
        TechnicalOutcome.NEEDS_REVIEW,
    )


def _decode_full_image(data: bytes, *, max_image_pixels: int) -> Image.Image:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as opened:
                if opened.width * opened.height > max_image_pixels:
                    raise ValueError("image pixel count exceeds its configured bound")
                return displayed_image(data, opened)
    except (Image.DecompressionBombError, Image.DecompressionBombWarning, OSError) as error:
        raise ValueError("image could not be fully decoded") from error


def _changed_pixel_flags(
    source: Image.Image,
    candidate: Image.Image,
    *,
    threshold: int,
) -> bytes:
    import numpy as np

    bands = len(source.getbands())
    source_bytes = source.tobytes()
    candidate_bytes = candidate.tobytes()
    if len(source_bytes) != len(candidate_bytes) or len(source_bytes) % bands:
        raise ValueError("raw pixel buffers are incompatible")
    # Signed subtraction preserves the full difference between unsigned 8-bit channels.
    left = np.frombuffer(source_bytes, dtype=np.uint8).reshape(-1, bands)
    right = np.frombuffer(candidate_bytes, dtype=np.uint8).reshape(-1, bands)
    delta = np.subtract(left, right, dtype=np.int16)
    np.abs(delta, out=delta)
    return (delta > threshold).any(axis=1).tobytes()


def _mask_flags(png: bytes) -> bytes:
    with Image.open(io.BytesIO(png)) as image:
        image.load()
        return bytes(value == 255 for value in image.convert("L").tobytes())


def outside_user_mask_changes(
    source: bytes,
    candidate: bytes,
    mask: bytes,
    *,
    max_image_pixels: int,
    threshold: int,
) -> tuple[int, int]:
    """Return changed and total preserved pixels in the oriented RGBA grid."""
    import numpy as np

    with (
        _decode_full_image(source, max_image_pixels=max_image_pixels) as original,
        _decode_full_image(candidate, max_image_pixels=max_image_pixels) as edited,
        _decode_full_image(mask, max_image_pixels=max_image_pixels) as support,
    ):
        if original.size != edited.size or original.size != support.size or support.mode != "L":
            raise ValueError("outside-mask comparison geometry is incompatible")
        with original.convert("RGBA") as left, edited.convert("RGBA") as right:
            changed = _changed_pixel_flags(left, right, threshold=threshold)
        preserved = np.frombuffer(support.tobytes(), dtype=np.uint8) == 0
        outside = np.count_nonzero(preserved)
        if not outside:
            raise ValueError("outside-mask comparison has no preserved pixels")
        count = np.count_nonzero(np.frombuffer(changed, dtype=np.bool_) & preserved)
        return int(count), int(outside)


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
    preservation_report: PreservationMetricReport | None = None,
) -> TechnicalVerificationReport:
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
        preservation_report=preservation_report,
    )
