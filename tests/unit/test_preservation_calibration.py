"""Calibration manifest and gate precondition tests (R-060, R3-PRES-REPORT)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.preservation_calibration import (
    MAX_MANIFEST_BYTES,
    MAX_PRE_REGISTRATION_BYTES,
    CalibrationError,
    CalibrationRow,
    PreservationCalibrationManifest,
    RowLabel,
    RowSplit,
    binomial_cdf,
    build_manifest,
    canonical_manifest_bytes,
    clopper_pearson_upper,
    load_manifest,
    summarise_rows,
    validate_gate_precondition,
    verify_pre_registration,
)
from image_correction.preservation_metric import (
    PRESERVATION_METRIC_IMPLEMENTATION_VERSION,
    GateDecision,
    PreservationMetricParameters,
    parameters_digest,
)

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


def test_clopper_pearson_known_values() -> None:
    assert clopper_pearson_upper(0, 30, 0.95) == pytest.approx(1 - 0.05 ** (1 / 30), abs=1e-9)
    assert clopper_pearson_upper(0, 59, 0.95) == pytest.approx(1 - 0.05 ** (1 / 59), abs=1e-9)
    assert 0.0949 < clopper_pearson_upper(0, 30, 0.95) < 0.0951
    assert clopper_pearson_upper(0, 59, 0.95) < 0.05 < clopper_pearson_upper(0, 58, 0.95)


def test_clopper_pearson_never_certifies_empty_or_all_miss_evidence() -> None:
    assert clopper_pearson_upper(0, 0, 0.95) == 1.0
    assert clopper_pearson_upper(5, 5, 0.95) == 1.0


@pytest.mark.parametrize(
    ("misses", "trials", "confidence"),
    [(-1, 5, 0.95), (6, 5, 0.95), (0, 5, 0.0), (0, 5, 1.0), (0, 5, float("nan"))],
    ids=str,
)
def test_clopper_pearson_refuses_invalid_arguments(
    misses: int, trials: int, confidence: float
) -> None:
    with pytest.raises(ValueError):
        clopper_pearson_upper(misses, trials, confidence)


def test_binomial_cdf_matches_a_direct_sum() -> None:
    expected = sum(0.3**k * 0.7 ** (10 - k) * _choose(10, k) for k in range(4))
    assert binomial_cdf(3, 10, 0.3) == pytest.approx(expected, rel=1e-12)
    assert binomial_cdf(10, 10, 0.3) == 1.0
    with pytest.raises(ValueError):
        binomial_cdf(-1, 10, 0.3)


def _choose(n: int, k: int) -> int:
    result = 1
    for index in range(k):
        result = result * (n - index) // (index + 1)
    return result


def test_precondition_accepts_a_matching_manifest() -> None:
    check(manifest())


def test_precondition_refuses_thirty_zero_miss_rows_at_the_profile_bound() -> None:
    # 30 clean rows only reach 9.5%: the bound is never relaxed to pass (R-060).
    with pytest.raises(CalibrationError, match="upper bound exceeds"):
        check(manifest(bad_rows(30)))


def test_precondition_refuses_a_miss_on_a_bad_evaluation_row() -> None:
    with pytest.raises(CalibrationError, match="upper bound exceeds"):
        check(manifest(bad_rows(59, misses=1)))


def test_precondition_refuses_a_manifest_without_bad_evaluation_rows() -> None:
    rows = (
        row(0, label=RowLabel.GOOD, decision=GateDecision.PASS),
        row(1, label=RowLabel.BAD, split=RowSplit.FIT),
    )
    with pytest.raises(CalibrationError, match="no bad evaluation rows"):
        check(manifest(rows))


def test_fit_rows_never_count_toward_the_bound() -> None:
    rows = tuple(row(index, split=RowSplit.FIT) for index in range(200))
    with pytest.raises(CalibrationError, match="no bad evaluation rows"):
        check(manifest(rows))


def test_precondition_refuses_another_route() -> None:
    with pytest.raises(CalibrationError, match="different route"):
        check(manifest(), route="route-b")


def test_precondition_refuses_other_parameters() -> None:
    with pytest.raises(CalibrationError, match="different metric parameters"):
        check(manifest(), params=parameters(tile_delta_e_threshold=2.4))


def test_precondition_refuses_every_parameter_change() -> None:
    changes: dict[str, Any] = {
        "tile_px": 32,
        "exterior_margin_px": 1,
        "max_registration_shift_px": 7.0,
        "registration_min_overlap_fraction": 0.6,
        "registration_trim_fraction": 0.2,
        "local_shift_radius_px": 2,
        "colour_fit_trim_fraction": 0.2,
        "colour_fit_max_samples": 90_000,
        "max_colour_gain_deviation": 0.2,
        "max_colour_offset": 30.0,
        "min_exterior_tiles": 3,
        "tile_structure_threshold": 3.0,
        "pass_max_flagged_tile_ratio": 0.01,
        "reject_above_flagged_tile_ratio": 0.2,
    }
    recorded = manifest()
    for field, value in changes.items():
        with pytest.raises(CalibrationError, match="different metric parameters"):
            check(recorded, params=parameters(**{field: value}))


def test_precondition_refuses_a_stale_implementation_version() -> None:
    stale = manifest().model_copy(update={"metric_implementation_version": "0"})
    assert PRESERVATION_METRIC_IMPLEMENTATION_VERSION != "0"
    with pytest.raises(CalibrationError, match="stale"):
        check(stale)


def test_precondition_refuses_a_different_metric_id() -> None:
    other = manifest().model_copy(update={"metric_id": "dists_v1"})
    with pytest.raises(CalibrationError, match="different metric"):
        check(other)


def test_precondition_refuses_a_different_confidence() -> None:
    with pytest.raises(CalibrationError, match="confidence"):
        check(manifest(confidence=0.9), confidence=0.95)
    with pytest.raises(CalibrationError, match="confidence"):
        check(manifest(), confidence=0.9)


def test_precondition_bound_is_inclusive_and_overridable() -> None:
    recorded = manifest(bad_rows(30))
    bound = recorded.summary.miss_rate_upper_bound
    check(recorded, bound=bound)
    check(recorded, bound=0.1)
    with pytest.raises(CalibrationError):
        check(recorded, bound=bound - 1e-6)


@pytest.mark.parametrize("origin", ["synthetic_perturbation", "model_label", "inferred"])
def test_synthetic_or_unlabelled_evidence_is_refused(origin: str) -> None:
    # CL-04: calibration rows are real editor outputs labelled by the user only.
    with pytest.raises(ValidationError):
        row(0, evidence_origin=origin)
    with pytest.raises(ValidationError):
        row(0, label_origin=origin)


def test_rows_refuse_unknown_fields_labels_and_digests() -> None:
    with pytest.raises(ValidationError):
        row(0, extra_field=1)
    with pytest.raises(ValidationError):
        row(0, label="maybe")
    with pytest.raises(ValidationError):
        row(0, source_sha256="abc")
    with pytest.raises(ValidationError):
        row(0, row_id="has space")


def test_fit_and_evaluation_must_not_share_a_source() -> None:
    # CL-01
    shared = digest("one-source")
    rows = (
        row(0, split=RowSplit.FIT, source=shared),
        row(1, split=RowSplit.EVALUATION, source=shared),
    )
    with pytest.raises(ValueError, match="share a source digest"):
        manifest(rows)


def test_rows_must_be_unique() -> None:
    with pytest.raises(ValueError, match="unique"):
        manifest((row(0), row(0, candidate_sha256=digest("other"))))
    with pytest.raises(ValueError, match="candidate digest"):
        manifest((row(0), row(1, candidate_sha256=digest("candidate-0"))))


def test_a_typed_in_summary_is_refused() -> None:
    honest = manifest(bad_rows(59, misses=3))
    forged = json.loads(canonical_manifest_bytes(honest))
    forged["summary"]["evaluation_misses"] = 0
    forged["summary"]["miss_rate_upper_bound"] = 0.01
    with pytest.raises(ValidationError, match="recomputed"):
        PreservationCalibrationManifest.model_validate(forged)


def test_summary_counts_good_rows_that_are_not_passed() -> None:
    rows = (
        row(0, label=RowLabel.GOOD, decision=GateDecision.PASS),
        row(1, label=RowLabel.GOOD, decision=GateDecision.REVIEW),
        row(2, label=RowLabel.BAD, decision=GateDecision.PASS),
        row(3, label=RowLabel.BAD, decision=GateDecision.REVIEW),
        row(4, label=RowLabel.BAD, split=RowSplit.FIT, decision=GateDecision.PASS),
    )
    summary = summarise_rows(rows, confidence=CONFIDENCE)
    assert (summary.evaluation_bad_rows, summary.evaluation_misses) == (2, 1)
    assert (summary.evaluation_good_rows, summary.evaluation_good_not_passed) == (2, 1)


def test_load_manifest_round_trips_and_binds_the_digest(tmp_path: Path) -> None:
    recorded = manifest()
    path = tmp_path / "manifest.json"
    expected = write(path, recorded)
    assert load_manifest(path, expected_sha256=expected) == recorded
    with pytest.raises(CalibrationError, match="digest differs"):
        load_manifest(path, expected_sha256="0" * 64)


def test_load_manifest_digest_is_over_canonical_content_not_file_bytes(tmp_path: Path) -> None:
    recorded = manifest()
    path = tmp_path / "manifest.json"
    expected = write(path, recorded)
    path.write_text(json.dumps(recorded.model_dump(mode="json"), indent=2), encoding="utf-8")
    assert load_manifest(path, expected_sha256=expected) == recorded


def test_load_manifest_refuses_a_tampered_row(tmp_path: Path) -> None:
    recorded = manifest(bad_rows(59, misses=2))
    path = tmp_path / "manifest.json"
    expected = write(path, recorded)
    data = json.loads(path.read_text(encoding="utf-8"))
    data["rows"][0]["metric_decision"] = "reject"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(CalibrationError, match="invalid"):
        load_manifest(path, expected_sha256=expected)


@pytest.mark.parametrize(
    "content", [b"", b"not json", b"[]", b'{"schema_version":"2"}', b"\xff\xfe"], ids=str
)
def test_load_manifest_refuses_malformed_files(tmp_path: Path, content: bytes) -> None:
    path = tmp_path / "manifest.json"
    path.write_bytes(content)
    with pytest.raises(CalibrationError, match="invalid"):
        load_manifest(path, expected_sha256="0" * 64)


def test_load_manifest_refuses_missing_and_oversized_files(tmp_path: Path) -> None:
    with pytest.raises(CalibrationError, match="could not be read"):
        load_manifest(tmp_path / "missing.json", expected_sha256="0" * 64)
    path = tmp_path / "big.json"
    with path.open("wb") as handle:
        handle.truncate(MAX_MANIFEST_BYTES + 1)
    with pytest.raises(CalibrationError, match="size bound"):
        load_manifest(path, expected_sha256="0" * 64)


def test_parameters_digest_is_stable_and_canonical() -> None:
    first = parameters_digest(parameters())
    assert first == parameters_digest(parameters())
    assert len(first) == 64 and first != parameters_digest(parameters(tile_px=17))


@settings(max_examples=40, deadline=None)
@given(
    trials=st.integers(1, 120),
    misses=st.integers(0, 120),
    bound=st.floats(0.01, 0.5, allow_nan=False),
)
def test_property_precondition_holds_exactly_when_the_bound_is_met(
    trials: int, misses: int, bound: float
) -> None:
    misses = min(misses, trials)
    recorded = manifest(bad_rows(trials, misses=misses))
    expected_bound = clopper_pearson_upper(misses, trials, CONFIDENCE)
    if expected_bound <= bound:
        check(recorded, bound=bound)
    else:
        with pytest.raises(CalibrationError):
            check(recorded, bound=bound)


@settings(max_examples=40, deadline=None)
@given(trials=st.integers(1, 200), misses=st.integers(0, 200))
def test_property_bound_is_monotone_in_misses_and_trials(trials: int, misses: int) -> None:
    misses = min(misses, trials)
    bound = clopper_pearson_upper(misses, trials, CONFIDENCE)
    assert misses / trials <= bound <= 1.0
    if misses < trials:
        assert clopper_pearson_upper(misses + 1, trials, CONFIDENCE) >= bound
    assert clopper_pearson_upper(misses, trials + 1, CONFIDENCE) <= bound + 1e-12


def test_pre_registration_check_accepts_the_bound_file(tmp_path: Path) -> None:
    target = tmp_path / "pre.md"
    target.write_bytes(PRE_REGISTRATION_BYTES)
    verify_pre_registration(target, expected_sha256=manifest().pre_registration_sha256)


def test_pre_registration_check_refuses_a_changed_file(tmp_path: Path) -> None:
    target = tmp_path / "pre.md"
    target.write_bytes(PRE_REGISTRATION_BYTES + b" edited after labelling")
    with pytest.raises(CalibrationError, match="digest differs"):
        verify_pre_registration(target, expected_sha256=manifest().pre_registration_sha256)


def test_pre_registration_check_refuses_a_missing_file(tmp_path: Path) -> None:
    with pytest.raises(CalibrationError, match="could not be read"):
        verify_pre_registration(tmp_path / "absent.md", expected_sha256=digest("x"))


def test_pre_registration_check_refuses_an_oversized_file(tmp_path: Path) -> None:
    target = tmp_path / "pre.md"
    target.write_bytes(b"x" * (MAX_PRE_REGISTRATION_BYTES + 1))
    with pytest.raises(CalibrationError, match="size bound"):
        verify_pre_registration(target, expected_sha256=digest("x"))


def test_pre_registration_check_refuses_a_directory(tmp_path: Path) -> None:
    with pytest.raises(CalibrationError, match="could not be read"):
        verify_pre_registration(tmp_path, expected_sha256=digest("x"))
