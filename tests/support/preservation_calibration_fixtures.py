"""Shared synthetic calibration-manifest builders for the preservation tests (test-only)."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from image_correction.preservation_calibration import (
    CalibrationRow,
    PreservationCalibrationManifest,
    RowLabel,
    RowSplit,
    build_manifest,
    canonical_manifest_bytes,
    validate_gate_precondition,
)
from image_correction.preservation_metric import GateDecision, PreservationMetricParameters

CONFIDENCE = 0.95
MAX_BOUND = 0.05
ROUTE = "route-a"


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


# The bytes whose digest every test manifest binds as its pre-registration.
PRE_REGISTRATION_BYTES = b"pre-registration"


def parameters(**overrides: Any) -> PreservationMetricParameters:
    values: dict[str, Any] = {
        "metric_id": "aligned_tiled_residual_v1",
        "tile_px": 16,
        "exterior_margin_px": 0,
        "max_registration_shift_px": 8.0,
        "registration_min_overlap_fraction": 0.5,
        "registration_trim_fraction": 0.15,
        "local_shift_radius_px": 1,
        "colour_fit_trim_fraction": 0.1,
        "colour_fit_max_samples": 100_000,
        "max_colour_gain_deviation": 0.3,
        "max_colour_offset": 40.0,
        "min_exterior_tiles": 2,
        "min_tile_exterior_fraction": 0.5,
        "min_measured_exterior_fraction": 0.5,
        "tile_delta_e_threshold": 2.3,
        "tile_structure_threshold": 2.0,
        "pass_max_flagged_tile_ratio": 0.0,
        "reject_above_flagged_tile_ratio": 0.1,
    }
    values.update(overrides)
    return PreservationMetricParameters(**values)


def row(
    index: int,
    *,
    label: RowLabel = RowLabel.BAD,
    split: RowSplit = RowSplit.EVALUATION,
    decision: GateDecision = GateDecision.REJECT,
    source: str | None = None,
    **extra: Any,
) -> CalibrationRow:
    values: dict[str, Any] = {
        "row_id": f"row-{index}",
        "source_sha256": source or digest(f"source-{index}"),
        "candidate_sha256": digest(f"candidate-{index}"),
        "support_mask_sha256": digest(f"mask-{index}"),
        "editor_identity": "editor-a",
        "label": label,
        "label_origin": "user_label",
        "evidence_origin": "real_editor_output",
        "metric_state": "diagnostic_uncalibrated",
        "split": split,
        "metric_decision": decision,
    }
    values.update(extra)
    return CalibrationRow(**values)


def bad_rows(count: int, *, misses: int = 0) -> tuple[CalibrationRow, ...]:
    return tuple(
        row(index, decision=GateDecision.PASS if index < misses else GateDecision.REJECT)
        for index in range(count)
    )


def manifest(
    rows: tuple[CalibrationRow, ...] | None = None,
    *,
    route: str = ROUTE,
    params: PreservationMetricParameters | None = None,
    confidence: float = CONFIDENCE,
) -> PreservationCalibrationManifest:
    return build_manifest(
        route_id=route,
        parameters=params or parameters(),
        pre_registration_sha256=digest("pre-registration"),
        label_protocol_id="protocol-1",
        rows=bad_rows(59) if rows is None else rows,
        confidence=confidence,
    )


def check(
    value: PreservationCalibrationManifest,
    *,
    route: str = ROUTE,
    params: PreservationMetricParameters | None = None,
    bound: float = MAX_BOUND,
    confidence: float = CONFIDENCE,
) -> None:
    validate_gate_precondition(
        value,
        route_id=route,
        parameters=params or parameters(),
        max_miss_rate_upper_bound=bound,
        confidence=confidence,
    )


def write(path: Path, value: PreservationCalibrationManifest) -> str:
    data = canonical_manifest_bytes(value)
    path.write_bytes(data)
    return hashlib.sha256(data).hexdigest()
