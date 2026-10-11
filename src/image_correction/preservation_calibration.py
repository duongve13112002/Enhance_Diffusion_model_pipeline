"""Calibration manifest and gate precondition for the exterior-preservation metric (R-060).

A manifest records user-labelled real editor outputs scored by one pinned metric. The
``gate`` mode of a route may load only when the manifest is hash-bound to the configuration,
names the same route, metric, implementation version and parameters, and shows that the
one-sided Clopper-Pearson upper bound of the miss rate on bad rows stays within the
configured maximum (decision 198a style). Nothing here labels data: every row carries a
label supplied by the user, and synthetic rows are refused as calibration evidence.
"""

from __future__ import annotations

import hashlib
import json
import math
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Final, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictFloat,
    StrictInt,
    StrictStr,
    ValidationError,
    model_validator,
)

from image_correction.contracts import Sha256Digest
from image_correction.json_depth import (
    MAX_STORED_JSON_DEPTH,
    JsonDepthError,
    JsonEncodingError,
    validate_json_bounded,
)
from image_correction.preservation_metric import (
    PRESERVATION_METRIC_IMPLEMENTATION_VERSION,
    GateDecision,
    PreservationMetricParameters,
    parameters_digest,
)

MANIFEST_SCHEMA_VERSION: Final = "1"
# Protocol-bound: a manifest is a small JSON record; larger files are refused unread.
MAX_MANIFEST_BYTES: Final = 8 * 1024 * 1024
# Protocol-bound parser limit: a pre-registration is a short text note.
MAX_PRE_REGISTRATION_BYTES: Final = 1024 * 1024
MAX_MANIFEST_ROWS: Final = 100_000
# Protocol-bound bisection depth for the exact binomial tail inversion (far below float eps).
_BISECTION_STEPS: Final = 200
# Protocol-bound: platform libm tolerance when re-deriving the declared bound.
_BOUND_RELATIVE_TOLERANCE: Final = 1e-9

Identifier = Annotated[
    StrictStr, Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9._:-]+$")
]
UnitFloat = Annotated[StrictFloat, Field(ge=0.0, le=1.0, allow_inf_nan=False)]


class CalibrationError(Exception):
    """The manifest cannot authorise a gate; the message names the failed precondition."""


class RowLabel(StrEnum):
    BAD = "bad"
    GOOD = "good"


class RowSplit(StrEnum):
    FIT = "fit"
    EVALUATION = "evaluation"


class CalibrationRow(BaseModel):
    """One user-labelled real editor output scored by the pinned metric."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    row_id: Identifier
    source_sha256: Sha256Digest
    candidate_sha256: Sha256Digest
    support_mask_sha256: Sha256Digest | None = None
    editor_identity: Identifier
    label: RowLabel
    label_origin: Literal["user_label"]
    evidence_origin: Literal["real_editor_output"]
    # Only a row the metric measured is evidence; unmeasurable rows are excluded upstream.
    metric_state: Literal["diagnostic_uncalibrated"]
    split: RowSplit
    metric_decision: GateDecision


class CalibrationSummary(BaseModel):
    """Counts recomputed from the rows; the declared copy must equal the recomputed one."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    evaluation_bad_rows: StrictInt = Field(ge=0)
    evaluation_misses: StrictInt = Field(ge=0)
    evaluation_good_rows: StrictInt = Field(ge=0)
    evaluation_good_not_passed: StrictInt = Field(ge=0)
    confidence: UnitFloat
    miss_rate_upper_bound: UnitFloat


class PreservationCalibrationManifest(BaseModel):
    """Hash-bound calibration evidence for one route and one metric parameter set."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal["1"]
    route_id: Identifier
    metric_id: StrictStr
    metric_implementation_version: StrictStr
    parameters_sha256: Sha256Digest
    pre_registration_sha256: Sha256Digest
    label_protocol_id: Identifier
    rows: Annotated[tuple[CalibrationRow, ...], Field(min_length=1, max_length=MAX_MANIFEST_ROWS)]
    summary: CalibrationSummary

    @model_validator(mode="after")
    def validate_rows_and_summary(self) -> Self:
        row_ids = [row.row_id for row in self.rows]
        if len(row_ids) != len(set(row_ids)):
            raise ValueError("calibration row ids must be unique")
        candidates = [row.candidate_sha256 for row in self.rows]
        if len(candidates) != len(set(candidates)):
            raise ValueError("a candidate digest may appear in only one calibration row")
        fit_sources = {row.source_sha256 for row in self.rows if row.split is RowSplit.FIT}
        shared = fit_sources & {
            row.source_sha256 for row in self.rows if row.split is RowSplit.EVALUATION
        }
        if shared:
            raise ValueError("fit and evaluation splits must not share a source digest")
        recomputed = summarise_rows(self.rows, confidence=self.summary.confidence)
        declared = self.summary
        # Counts are exact; the bound uses a tolerance because libm may differ by an ulp.
        if recomputed.model_copy(update={"miss_rate_upper_bound": 0.0}) != declared.model_copy(
            update={"miss_rate_upper_bound": 0.0}
        ) or not math.isclose(
            recomputed.miss_rate_upper_bound,
            declared.miss_rate_upper_bound,
            rel_tol=_BOUND_RELATIVE_TOLERANCE,
            abs_tol=_BOUND_RELATIVE_TOLERANCE,
        ):
            raise ValueError("declared summary differs from the summary recomputed from the rows")
        return self


def binomial_cdf(successes: int, trials: int, probability: float) -> float:
    """P(X <= successes) for X ~ Binomial(trials, probability), summed in log space."""

    if trials < 0 or successes < 0:
        raise ValueError("counts cannot be negative")
    if successes >= trials:
        return 1.0
    if probability <= 0.0:
        return 1.0
    if probability >= 1.0:
        return 0.0
    log_p, log_q = math.log(probability), math.log1p(-probability)
    terms = [
        math.lgamma(trials + 1)
        - math.lgamma(index + 1)
        - math.lgamma(trials - index + 1)
        + index * log_p
        + (trials - index) * log_q
        for index in range(successes + 1)
    ]
    peak = max(terms)
    return min(1.0, math.exp(peak) * sum(math.exp(term - peak) for term in terms))


def clopper_pearson_upper(misses: int, trials: int, confidence: float) -> float:
    """Exact one-sided upper confidence bound of a binomial proportion.

    Returns 1.0 when there are no trials, so an empty evaluation can never satisfy a bound.
    """

    if not 0.0 < confidence < 1.0:
        raise ValueError("confidence must lie strictly between 0 and 1")
    if misses < 0 or misses > trials:
        raise ValueError("misses must lie between 0 and trials")
    if trials == 0 or misses == trials:
        return 1.0
    alpha = 1.0 - confidence
    low, high = 0.0, 1.0
    for _ in range(_BISECTION_STEPS):
        middle = (low + high) / 2.0
        if binomial_cdf(misses, trials, middle) > alpha:
            low = middle
        else:
            high = middle
    return high


def summarise_rows(rows: tuple[CalibrationRow, ...], *, confidence: float) -> CalibrationSummary:
    """Evaluation-split counts and the bound. A miss is a bad row the metric would pass."""

    evaluation = [row for row in rows if row.split is RowSplit.EVALUATION]
    bad = [row for row in evaluation if row.label is RowLabel.BAD]
    good = [row for row in evaluation if row.label is RowLabel.GOOD]
    misses = sum(row.metric_decision is GateDecision.PASS for row in bad)
    return CalibrationSummary(
        evaluation_bad_rows=len(bad),
        evaluation_misses=misses,
        evaluation_good_rows=len(good),
        evaluation_good_not_passed=sum(
            row.metric_decision is not GateDecision.PASS for row in good
        ),
        confidence=confidence,
        miss_rate_upper_bound=clopper_pearson_upper(misses, len(bad), confidence),
    )


def build_manifest(
    *,
    route_id: str,
    parameters: PreservationMetricParameters,
    pre_registration_sha256: str,
    label_protocol_id: str,
    rows: tuple[CalibrationRow, ...],
    confidence: float,
) -> PreservationCalibrationManifest:
    """Assemble a manifest whose summary is computed, never typed in."""

    return PreservationCalibrationManifest(
        schema_version="1",
        route_id=route_id,
        metric_id=parameters.metric_id,
        metric_implementation_version=PRESERVATION_METRIC_IMPLEMENTATION_VERSION,
        parameters_sha256=parameters_digest(parameters),
        pre_registration_sha256=pre_registration_sha256,
        label_protocol_id=label_protocol_id,
        rows=rows,
        summary=summarise_rows(rows, confidence=confidence),
    )


def canonical_manifest_bytes(manifest: PreservationCalibrationManifest) -> bytes:
    """Canonical JSON bytes; the configured ``manifest_sha256`` is the digest of this form."""

    return json.dumps(
        manifest.model_dump(mode="json"), sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


def load_manifest(path: Path, *, expected_sha256: str) -> PreservationCalibrationManifest:
    """Read a manifest file, require its canonical digest to equal ``expected_sha256``."""

    try:
        if path.stat().st_size > MAX_MANIFEST_BYTES:
            raise CalibrationError("calibration manifest exceeds the size bound")
        raw = path.read_bytes()
        manifest = validate_json_bounded(
            PreservationCalibrationManifest, raw, max_depth=MAX_STORED_JSON_DEPTH
        )
    except OSError as error:
        raise CalibrationError("calibration manifest could not be read") from error
    except JsonDepthError as error:
        raise CalibrationError("calibration manifest exceeds the JSON depth bound") from error
    except JsonEncodingError as error:
        raise CalibrationError("calibration manifest is invalid: not UTF-8 JSON") from error
    except ValidationError as error:
        raise CalibrationError(
            f"calibration manifest is invalid: {error.error_count()} error(s)"
        ) from error
    digest = hashlib.sha256(canonical_manifest_bytes(manifest)).hexdigest()
    if digest != expected_sha256:
        raise CalibrationError("calibration manifest digest differs from the configured digest")
    return manifest


def verify_pre_registration(path: Path, *, expected_sha256: str) -> None:
    """Require the pre-registration file to hash to the digest a manifest binds.

    A digest that is only recorded proves nothing; this reads the configured file and fails
    closed on a missing, unreadable, oversized or different file.
    """

    try:
        if path.stat().st_size > MAX_PRE_REGISTRATION_BYTES:
            raise CalibrationError("pre-registration file exceeds the size bound")
        raw = path.read_bytes()
    except OSError as error:
        raise CalibrationError("pre-registration file could not be read") from error
    if hashlib.sha256(raw).hexdigest() != expected_sha256:
        raise CalibrationError("pre-registration file digest differs from the manifest binding")


def validate_gate_precondition(
    manifest: PreservationCalibrationManifest,
    *,
    route_id: str,
    parameters: PreservationMetricParameters,
    max_miss_rate_upper_bound: float,
    confidence: float,
) -> None:
    """Raise :class:`CalibrationError` unless ``manifest`` may authorise ``gate`` for the route."""

    if manifest.route_id != route_id:
        raise CalibrationError("calibration manifest is bound to a different route")
    if manifest.metric_id != parameters.metric_id:
        raise CalibrationError("calibration manifest names a different metric")
    if manifest.metric_implementation_version != PRESERVATION_METRIC_IMPLEMENTATION_VERSION:
        raise CalibrationError("calibration manifest is stale: metric implementation changed")
    if manifest.parameters_sha256 != parameters_digest(parameters):
        raise CalibrationError("calibration manifest was recorded for different metric parameters")
    if manifest.summary.confidence != confidence:
        raise CalibrationError("calibration manifest confidence differs from the configured one")
    summary = manifest.summary
    if summary.evaluation_bad_rows == 0:
        raise CalibrationError("calibration manifest has no bad evaluation rows")
    if summary.miss_rate_upper_bound > max_miss_rate_upper_bound:
        raise CalibrationError(
            "calibration miss-rate upper bound exceeds the configured maximum "
            f"({summary.miss_rate_upper_bound:.4f} > {max_miss_rate_upper_bound:.4f})"
        )
