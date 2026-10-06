"""CPU tests for the verifier's bounded-drift mode and evidence class (R3-P, decision 153).

The images are tiny deterministic synthetic scenes and the threshold set is the labelled
test-only fixture; no editor, model or provider is involved.
"""

from __future__ import annotations

import hashlib
import io
from typing import Any

import numpy as np
import numpy.typing as npt
import pytest
from PIL import Image
from pydantic import ValidationError

from image_correction import bounded_drift_metrics
from image_correction.bounded_drift import MIN_WORKING_BYTES, BoundedDriftInterruptedError
from image_correction.masking import encode_binary_mask
from image_correction.technical_verifier import (
    LEGACY_TECHNICAL_CHECK_IDS,
    PreservationEvidenceClass,
    TechnicalCheck,
    TechnicalCheckId,
    TechnicalCheckStatus,
    TechnicalOutcome,
    TechnicalVerificationReport,
    TechnicalVerificationRequest,
    verify_raw_candidate,
)
from tests.bounded_drift_fixtures import bounded_drift_settings, box_mask, scene

WIDTH, HEIGHT = 192, 128
SUPPORT_BOX = (80, 40, 120, 80)
# Test-only route profile digest; production digests come from the route configuration.
ROUTE_DIGEST = "ab" * 32
Status = TechnicalCheckStatus
Check = TechnicalCheckId


def encode(array: npt.NDArray[np.uint8], **save: Any) -> bytes:
    with io.BytesIO() as output:
        Image.fromarray(array, "RGB").save(output, format="PNG", **save)
        return output.getvalue()


def mask_png(*boxes: tuple[int, int, int, int], width: int = WIDTH, height: int = HEIGHT) -> bytes:
    selected = box_mask(width, height, *boxes).astype(np.uint8) * 255
    return encode_binary_mask(Image.fromarray(selected, "L"))


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


SOURCE = scene()
SOURCE_PNG = encode(SOURCE)
SUPPORT = mask_png(SUPPORT_BOX)
SUPPORT_ARRAY = box_mask(WIDTH, HEIGHT, SUPPORT_BOX)


def inside_edit(source: npt.NDArray[np.uint8] = SOURCE) -> npt.NDArray[np.uint8]:
    candidate = source.copy()
    candidate[SUPPORT_ARRAY] = 255 - candidate[SUPPORT_ARRAY]
    return candidate


def bd_request(
    candidate: bytes,
    *,
    source: bytes = SOURCE_PNG,
    support: bytes | None = SUPPORT,
    global_edit: bool = False,
    protected: tuple[bytes, ...] = (),
    seam_raw: bytes | None = None,
    delivered_by_composite: bool = False,
    settings_overrides: dict[str, dict[str, Any]] | None = None,
    max_outside_ratio: float = 0.0,
    size: tuple[int, int] = (WIDTH, HEIGHT),
) -> TechnicalVerificationRequest:
    return TechnicalVerificationRequest(
        source_bytes=source,
        candidate_bytes=candidate,
        expected_source_sha256=sha(source),
        claimed_candidate_sha256=sha(candidate),
        claimed_candidate_media_type="image/png",
        expected_width=size[0],
        expected_height=size[1],
        max_candidate_bytes=10_000_000,
        max_image_pixels=1_000_000,
        support_mask_png=support,
        global_edit=global_edit,
        max_outside_support_change_ratio=max_outside_ratio,
        preservation_mode="bounded_drift",
        bounded_drift=bounded_drift_settings(**(settings_overrides or {})),
        route_profile_sha256=ROUTE_DIGEST,
        protected_region_masks_png=protected,
        seam_raw_candidate_bytes=seam_raw,
        delivered_by_composite=delivered_by_composite,
    )


def statuses(report: TechnicalVerificationReport) -> dict[TechnicalCheckId, TechnicalCheckStatus]:
    return {item.check_id: item.status for item in report.checks}


def reason(report: TechnicalVerificationReport, check_id: TechnicalCheckId) -> str:
    return next(item.reason for item in report.checks if item.check_id is check_id)


def test_native_local_edit_inside_support_is_bounded_drift_verified() -> None:
    report = verify_raw_candidate(bd_request(encode(inside_edit())))
    assert report.outcome is TechnicalOutcome.PASSED, report.checks
    assert report.preservation_evidence_class is PreservationEvidenceClass.BOUNDED_DRIFT_VERIFIED
    status = statuses(report)
    assert status[Check.CANDIDATE_FORMAT_PARITY] is Status.PASSED
    assert status[Check.BOUNDED_DRIFT] is Status.PASSED
    # The legacy exact outside check is replaced by the drift measurement here.
    assert status[Check.OUTSIDE_SUPPORT_CHANGES] is Status.NOT_APPLICABLE
    assert status[Check.PROTECTED_REGION_CHANGES] is Status.NOT_APPLICABLE
    assert status[Check.COMPOSITE_SEAM] is Status.NOT_APPLICABLE
    evidence = report.bounded_drift
    assert evidence is not None
    assert evidence.route_profile_sha256 == ROUTE_DIGEST
    assert evidence.thresholds_sha256 == bounded_drift_settings().thresholds_sha256()
    assert evidence.support_mask_sha256 == sha(SUPPORT)
    assert evidence.raw_candidate_sha256 is None and evidence.composite_mask_sha256 is None
    assert evidence.report.scope == "local" and evidence.report.verdict == "passed"


def test_native_outside_object_deletion_is_not_completed_with_failed_evidence() -> None:
    source = SOURCE.copy()
    source[10:20, 10:20] = (250, 250, 20)
    candidate = inside_edit(source)
    candidate[10:20, 10:20] = source[22:32, 10:20]
    report = verify_raw_candidate(bd_request(encode(candidate), source=encode(source)))
    assert report.outcome is TechnicalOutcome.NOT_COMPLETED
    assert statuses(report)[Check.BOUNDED_DRIFT] is Status.FAILED
    assert "outside_component_pixels" in reason(report, Check.BOUNDED_DRIFT)
    assert report.preservation_evidence_class is PreservationEvidenceClass.UNVERIFIED
    assert report.bounded_drift is not None and report.bounded_drift.report.verdict == "failed"


def test_global_edit_measures_whole_frame_structure() -> None:
    source = scene(seed=11)
    source[66:100, 24:66] = (20, 20, 30)
    warmer = np.clip(source.astype(np.int16) * np.asarray([1.15, 1.0, 0.85]), 0, 255).astype(
        np.uint8
    )
    source_png = encode(source)
    passed = verify_raw_candidate(
        bd_request(encode(warmer), source=source_png, support=None, global_edit=True)
    )
    assert passed.outcome is TechnicalOutcome.PASSED, passed.checks
    assert passed.preservation_evidence_class is PreservationEvidenceClass.BOUNDED_DRIFT_VERIFIED
    assert passed.bounded_drift is not None
    assert passed.bounded_drift.report.scope == "global"
    assert passed.bounded_drift.support_mask_sha256 is None
    removed = warmer.copy()
    removed[60:106, 18:72] = removed[58:59, 18:72]
    failed = verify_raw_candidate(
        bd_request(encode(removed), source=source_png, support=None, global_edit=True)
    )
    assert failed.outcome is TechnicalOutcome.NOT_COMPLETED
    assert "structural_component_pixels" in reason(failed, Check.BOUNDED_DRIFT)


def test_protected_region_codes_fail_only_the_protected_check() -> None:
    protected_box = (10, 10, 20, 20)
    candidate = inside_edit()
    area = box_mask(WIDTH, HEIGHT, protected_box)
    candidate[area] = np.clip(candidate[area].astype(np.int16) + 12, 0, 255).astype(np.uint8)
    protected = mask_png(protected_box)
    # Relaxed outside limits isolate the strict protected limits (test-only values).
    relaxed = {
        "local": {
            "max_component_pixels": 10_000,
            "max_component_fraction": 0.5,
            "max_delta_e_mean": 10.0,
            "max_delta_e_p95": 25.0,
            "max_tile_delta_e_p95": 25.0,
            "max_tile_leak_ratio": 0.9,
            "max_local_delta_e": 40.0,
        }
    }
    report = verify_raw_candidate(
        bd_request(encode(candidate), protected=(protected,), settings_overrides=relaxed)
    )
    status = statuses(report)
    assert status[Check.PROTECTED_REGION_CHANGES] is Status.FAILED
    assert "protected_" in reason(report, Check.PROTECTED_REGION_CHANGES)
    assert "protected_" not in reason(report, Check.BOUNDED_DRIFT)
    assert report.outcome is TechnicalOutcome.NOT_COMPLETED
    assert report.bounded_drift is not None
    assert report.bounded_drift.protected_mask_sha256s == (sha(protected),)
    assert report.bounded_drift.report.protected[0].index == 0


def test_invalid_protected_mask_fails_without_measuring() -> None:
    wrong_canvas = mask_png((0, 0, 4, 4), width=8, height=8)
    report = verify_raw_candidate(bd_request(encode(inside_edit()), protected=(wrong_canvas,)))
    assert report.outcome is TechnicalOutcome.FAILED
    status = statuses(report)
    assert status[Check.PROTECTED_REGION_CHANGES] is Status.FAILED
    assert status[Check.BOUNDED_DRIFT] is Status.UNVERIFIABLE
    assert report.bounded_drift is None


def test_missing_local_support_needs_review() -> None:
    report = verify_raw_candidate(bd_request(encode(inside_edit()), support=None))
    assert report.outcome is TechnicalOutcome.NEEDS_REVIEW
    assert statuses(report)[Check.BOUNDED_DRIFT] is Status.UNVERIFIABLE
    assert report.preservation_evidence_class is PreservationEvidenceClass.UNVERIFIED


def test_composite_raw_candidate_defers_preservation_to_the_final() -> None:
    drifted = inside_edit()
    drifted[0:30, 0:60] = 255 - drifted[0:30, 0:60]
    report = verify_raw_candidate(
        bd_request(encode(drifted), delivered_by_composite=True, max_outside_ratio=1.0)
    )
    status = statuses(report)
    for check_id in (
        Check.CANDIDATE_FORMAT_PARITY,
        Check.BOUNDED_DRIFT,
        Check.COMPOSITE_SEAM,
        Check.PROTECTED_REGION_CHANGES,
    ):
        assert status[check_id] is Status.NOT_APPLICABLE, check_id
    assert "composite final" in reason(report, Check.PROTECTED_REGION_CHANGES)
    # The raw candidate itself is never preservation evidence.
    assert report.outcome is TechnicalOutcome.PASSED
    assert report.preservation_evidence_class is PreservationEvidenceClass.UNVERIFIED
    assert report.bounded_drift is None


def _seam_scene() -> tuple[npt.NDArray[np.uint8], npt.NDArray[np.uint8], bytes]:
    background = scene(seed=5)
    source = background.copy()
    source[28:92, 58:132] = (20, 20, 20)
    return background, source, mask_png((60, 30, 130, 90))


def test_composite_final_with_a_clean_seam_is_certified() -> None:
    _, source, support = _seam_scene()
    area = box_mask(WIDTH, HEIGHT, (60, 30, 130, 90))
    raw = source.copy()
    raw[area] = (90, 90, 90)
    final = source.copy()
    final[area] = raw[area]
    raw_png = encode(raw)
    report = verify_raw_candidate(
        bd_request(encode(final), source=encode(source), support=support, seam_raw=raw_png)
    )
    assert report.outcome is TechnicalOutcome.PASSED, report.checks
    status = statuses(report)
    assert status[Check.OUTSIDE_SUPPORT_CHANGES] is Status.PASSED
    assert status[Check.BOUNDED_DRIFT] is Status.PASSED
    assert status[Check.COMPOSITE_SEAM] is Status.PASSED
    # The stronger measured claim wins on a composite final.
    assert report.preservation_evidence_class is PreservationEvidenceClass.PIXEL_EXACT_CERTIFIED
    evidence = report.bounded_drift
    assert evidence is not None
    assert evidence.raw_candidate_sha256 == sha(raw_png)
    assert evidence.composite_mask_sha256 == sha(support)
    assert evidence.report.seam is not None and evidence.report.seam.excess_mean == 0.0


def test_composite_final_ghost_seam_needs_review() -> None:
    background, source, support = _seam_scene()
    area = box_mask(WIDTH, HEIGHT, (60, 30, 130, 90))
    ghost = source.copy()
    ghost[area] = background[area]
    report = verify_raw_candidate(
        bd_request(
            encode(ghost), source=encode(source), support=support, seam_raw=encode(background)
        )
    )
    assert statuses(report)[Check.COMPOSITE_SEAM] is Status.FAILED
    assert "seam_excess_mean" in reason(report, Check.COMPOSITE_SEAM)
    assert report.outcome is TechnicalOutcome.NEEDS_REVIEW
    assert report.preservation_evidence_class is PreservationEvidenceClass.UNVERIFIED


def test_undecodable_seam_raw_is_unverifiable_and_unbound() -> None:
    _, source, support = _seam_scene()
    report = verify_raw_candidate(
        bd_request(
            encode(inside_edit(source)), source=encode(source), support=support, seam_raw=b"junk"
        )
    )
    assert statuses(report)[Check.COMPOSITE_SEAM] is Status.UNVERIFIABLE
    assert report.outcome is TechnicalOutcome.NEEDS_REVIEW
    assert report.bounded_drift is not None
    assert report.bounded_drift.raw_candidate_sha256 is None


def test_downscaled_seam_raw_is_restored_to_the_source_canvas() -> None:
    _, source, support = _seam_scene()
    area = box_mask(WIDTH, HEIGHT, (60, 30, 130, 90))
    raw = source.copy()
    raw[area] = (90, 90, 90)
    small = np.asarray(Image.fromarray(raw, "RGB").resize((96, 64), Image.Resampling.BICUBIC))
    final = source.copy()
    final[area] = (90, 90, 90)
    small_png = encode(small)
    report = verify_raw_candidate(
        bd_request(encode(final), source=encode(source), support=support, seam_raw=small_png)
    )
    assert report.bounded_drift is not None
    assert report.bounded_drift.report.seam is not None
    assert report.bounded_drift.raw_candidate_sha256 == sha(small_png)


def test_working_memory_budget_needs_review_without_evidence() -> None:
    report = verify_raw_candidate(
        bd_request(
            encode(inside_edit()),
            settings_overrides={"common": {"max_working_bytes": MIN_WORKING_BYTES}},
        )
    )
    assert report.outcome is TechnicalOutcome.NEEDS_REVIEW
    assert statuses(report)[Check.BOUNDED_DRIFT] is Status.UNVERIFIABLE
    assert "budget" in reason(report, Check.BOUNDED_DRIFT)
    assert report.bounded_drift is None


def test_unexpected_measurement_error_fails_closed_with_a_complete_report(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("synthetic metric failure")

    monkeypatch.setattr(bounded_drift_metrics, "measure_bounded_drift", broken)
    report = verify_raw_candidate(bd_request(encode(inside_edit())))
    assert report.outcome is TechnicalOutcome.NEEDS_REVIEW
    assert statuses(report)[Check.BOUNDED_DRIFT] is Status.UNVERIFIABLE
    assert {item.check_id for item in report.checks} == set(TechnicalCheckId)


def _raising() -> bool:
    raise RuntimeError("control failure")


@pytest.mark.parametrize("stop", [lambda: True, lambda: 1, _raising])
def test_stop_request_interrupts_the_measurement(stop: Any) -> None:
    with pytest.raises(BoundedDriftInterruptedError):
        verify_raw_candidate(bd_request(encode(inside_edit())), should_stop=stop)


def test_non_callable_stop_control_is_refused() -> None:
    with pytest.raises(TypeError, match="should_stop"):
        not_callable: Any = True
        verify_raw_candidate(bd_request(encode(inside_edit())), should_stop=not_callable)


def _square(save: dict[str, Any] | None = None, *, mode: str = "RGB", fill: Any = None) -> bytes:
    image = Image.new(mode, (32, 32), fill if fill is not None else (10, 20, 30))
    with io.BytesIO() as output:
        image.save(output, format="PNG", **(save or {}))
        return output.getvalue()


def _exif(orientation: int) -> bytes:
    exif = Image.Exif()
    exif[0x0112] = orientation
    return exif.tobytes()


@pytest.mark.parametrize(
    ("candidate", "expected"),
    [
        (_square({"exif": _exif(6)}), "composite_candidate_exif_ambiguous"),
        (_square({"exif": _exif(3)}), "composite_candidate_exif_ambiguous"),
        (_square(mode="RGBA", fill=(10, 20, 30, 250)), "composite_candidate_alpha_ambiguous"),
        (_square(mode="I;16", fill=1000), "composite_candidate_pixel_format_unsupported"),
        (_square({"icc_profile": b"synthetic-test-profile"}), "colour metadata"),
    ],
    ids=["exif-6", "exif-3", "alpha-250", "16-bit", "icc-mismatch"],
)
def test_format_parity_refuses_an_ambiguous_candidate(candidate: bytes, expected: str) -> None:
    source = _square(fill=(200, 100, 50))
    report = verify_raw_candidate(
        bd_request(
            candidate,
            source=source,
            support=mask_png((0, 0, 8, 8), width=32, height=32),
            size=(32, 32),
        )
    )
    assert report.outcome is TechnicalOutcome.FAILED
    assert statuses(report)[Check.CANDIDATE_FORMAT_PARITY] is Status.FAILED
    assert expected in reason(report, Check.CANDIDATE_FORMAT_PARITY)
    assert report.bounded_drift is None


def test_ambiguous_source_is_refused_by_the_parity_gate() -> None:
    source = _square({"exif": _exif(6)}, fill=(200, 100, 50))
    report = verify_raw_candidate(
        bd_request(
            _square(),
            source=source,
            support=mask_png((0, 0, 8, 8), width=32, height=32),
            size=(32, 32),
        )
    )
    assert statuses(report)[Check.CANDIDATE_FORMAT_PARITY] is Status.FAILED
    assert "composite_source_exif_ambiguous" in reason(report, Check.CANDIDATE_FORMAT_PARITY)


def test_fixed_canvas_candidate_needs_review_for_bounded_drift() -> None:
    candidate = encode(np.asarray(Image.fromarray(SOURCE, "RGB").resize((96, 64))))
    report = verify_raw_candidate(
        bd_request(candidate, support=None, global_edit=True, size=(96, 64))
    )
    assert report.outcome is TechnicalOutcome.NEEDS_REVIEW
    assert statuses(report)[Check.CANDIDATE_FORMAT_PARITY] is Status.UNVERIFIABLE


def _legacy_request(
    candidate: bytes,
    *,
    mode: str,
    support: bytes | None,
    global_edit: bool = False,
    threshold: int = 0,
) -> TechnicalVerificationRequest:
    return TechnicalVerificationRequest(
        source_bytes=SOURCE_PNG,
        candidate_bytes=candidate,
        expected_source_sha256=sha(SOURCE_PNG),
        claimed_candidate_sha256=sha(candidate),
        claimed_candidate_media_type="image/png",
        expected_width=WIDTH,
        expected_height=HEIGHT,
        max_candidate_bytes=10_000_000,
        max_image_pixels=1_000_000,
        support_mask_png=support,
        global_edit=global_edit,
        pixel_change_threshold=threshold,
        preservation_mode=mode,  # type: ignore[arg-type]
    )


@pytest.mark.parametrize("mode", ["pixel_exact", "semantic", "bounded_drift"])
def test_full_canvas_support_is_refused_in_every_mode(mode: str) -> None:
    """PM triage 7: a support covering the whole canvas leaves nothing to verify."""

    full = mask_png((0, 0, WIDTH, HEIGHT))
    candidate = encode(inside_edit())
    request = (
        bd_request(candidate, support=full)
        if mode == "bounded_drift"
        else _legacy_request(candidate, mode=mode, support=full)
    )
    report = verify_raw_candidate(request)
    assert report.outcome is TechnicalOutcome.FAILED
    assert statuses(report)[Check.OUTSIDE_SUPPORT_CHANGES] is Status.FAILED
    assert report.preservation_evidence_class is PreservationEvidenceClass.UNVERIFIED


@pytest.mark.parametrize("mode", ["pixel_exact", "semantic"])
def test_legacy_modes_certify_only_measured_zero_outside_changes(mode: str) -> None:
    candidate = encode(inside_edit())
    certified = verify_raw_candidate(_legacy_request(candidate, mode=mode, support=SUPPORT))
    assert certified.outcome is TechnicalOutcome.PASSED
    assert certified.preservation_evidence_class is (
        PreservationEvidenceClass.PIXEL_EXACT_CERTIFIED
    )
    for check_id in (Check.CANDIDATE_FORMAT_PARITY, Check.BOUNDED_DRIFT, Check.COMPOSITE_SEAM):
        assert statuses(certified)[check_id] is Status.NOT_APPLICABLE
    assert certified.bounded_drift is None
    # A per-pixel tolerance hides small changes, so it never certifies pixel-exact.
    tolerant = verify_raw_candidate(
        _legacy_request(candidate, mode=mode, support=SUPPORT, threshold=1)
    )
    assert tolerant.outcome is TechnicalOutcome.PASSED
    assert tolerant.preservation_evidence_class is PreservationEvidenceClass.UNVERIFIED
    # A global edit has no outside area, so nothing is certified.
    global_edit = verify_raw_candidate(
        _legacy_request(candidate, mode=mode, support=None, global_edit=True)
    )
    assert global_edit.outcome is TechnicalOutcome.PASSED
    assert global_edit.preservation_evidence_class is PreservationEvidenceClass.UNVERIFIED


def test_tolerated_outside_change_never_certifies() -> None:
    """ATK-GEL-06: a configured outside tolerance can pass the legacy check, but the class
    comes from the measured count, so one changed outside pixel is never certified."""

    candidate = inside_edit()
    candidate[0, 0] = 255 - candidate[0, 0]
    encoded = encode(candidate)
    request = _legacy_request(encoded, mode="pixel_exact", support=SUPPORT).model_copy(
        update={"max_outside_support_change_ratio": 0.5}
    )
    report = verify_raw_candidate(request)
    assert report.outcome is TechnicalOutcome.PASSED
    assert report.pixel_metrics is not None
    assert report.pixel_metrics.outside_support_changed_pixels == 1
    assert report.preservation_evidence_class is PreservationEvidenceClass.UNVERIFIED


def test_residual_identical_icc_profiles_are_measured_as_srgb() -> None:
    """ATK-MSB-06 (residual R-ICC-1): parity refuses any colour metadata mismatch, but
    two images carrying the same non-sRGB profile pass parity and their samples are
    measured as sRGB. Calibration covers sRGB and untagged sources only."""

    profile = {"icc_profile": b"synthetic-test-profile"}
    source = encode(SOURCE, **profile)
    report = verify_raw_candidate(bd_request(encode(inside_edit(), **profile), source=source))
    assert statuses(report)[Check.CANDIDATE_FORMAT_PARITY] is Status.PASSED
    assert report.preservation_evidence_class is PreservationEvidenceClass.BOUNDED_DRIFT_VERIFIED


def _base_request_fields(mode: str = "bounded_drift") -> dict[str, Any]:
    candidate = encode(inside_edit())
    return {
        "source_bytes": SOURCE_PNG,
        "candidate_bytes": candidate,
        "expected_source_sha256": sha(SOURCE_PNG),
        "claimed_candidate_sha256": sha(candidate),
        "claimed_candidate_media_type": "image/png",
        "expected_width": WIDTH,
        "expected_height": HEIGHT,
        "max_candidate_bytes": 10_000_000,
        "max_image_pixels": 1_000_000,
        "support_mask_png": SUPPORT,
        "preservation_mode": mode,
    }


@pytest.mark.parametrize(
    "extra",
    [
        {"bounded_drift": "settings"},
        {"route_profile_sha256": ROUTE_DIGEST},
        {"protected_region_masks_png": (SUPPORT,)},
        {"seam_raw_candidate_bytes": b"raw"},
        {"delivered_by_composite": True},
    ],
)
@pytest.mark.parametrize("mode", ["pixel_exact", "semantic"])
def test_legacy_modes_refuse_every_bounded_drift_input(mode: str, extra: dict[str, Any]) -> None:
    fields = _base_request_fields(mode)
    fields.update(
        {
            key: bounded_drift_settings() if value == "settings" else value
            for key, value in extra.items()
        }
    )
    with pytest.raises(ValidationError, match="require bounded_drift preservation"):
        TechnicalVerificationRequest(**fields)


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        ({"route_profile_sha256": ROUTE_DIGEST}, "requires thresholds and a route profile"),
        ({"bounded_drift": "settings"}, "requires thresholds and a route profile"),
        ({"protected_mask_png": SUPPORT}, "one mask per protected region"),
        ({"delivered_by_composite": True, "global_edit": True}, "carries no preservation"),
        ({"delivered_by_composite": True, "seam_raw_candidate_bytes": b"x"}, "carries no"),
        ({"delivered_by_composite": True, "protected_region_masks_png": (SUPPORT,)}, "carries no"),
        ({"seam_raw_candidate_bytes": b"x", "global_edit": True}, "local support mask"),
        ({"seam_raw_candidate_bytes": b"x", "support_mask_png": None}, "local support mask"),
    ],
)
def test_bounded_drift_request_rejects_inconsistent_inputs(
    extra: dict[str, Any], message: str
) -> None:
    fields = _base_request_fields()
    complete = "bounded_drift" not in extra and "route_profile_sha256" not in extra
    if complete:
        fields.update(bounded_drift=bounded_drift_settings(), route_profile_sha256=ROUTE_DIGEST)
    fields.update(
        {
            key: bounded_drift_settings() if value == "settings" else value
            for key, value in extra.items()
        }
    )
    with pytest.raises(ValidationError, match=message):
        TechnicalVerificationRequest(**fields)


def _dump(report: TechnicalVerificationReport) -> dict[str, Any]:
    return report.model_dump(mode="python")


def _with_status(
    payload: dict[str, Any], check_id: TechnicalCheckId, status: TechnicalCheckStatus
) -> dict[str, Any]:
    payload = dict(payload)
    payload["checks"] = tuple(
        dict(item, status=status) if item["check_id"] is check_id else item
        for item in payload["checks"]
    )
    return payload


def test_report_validator_binds_every_class_to_its_measurement() -> None:
    verified = verify_raw_candidate(bd_request(encode(inside_edit())))
    payload = _dump(verified)
    TechnicalVerificationReport.model_validate(payload)
    # semantic_only is the gate's class only.
    with pytest.raises(ValidationError, match="result gate only"):
        TechnicalVerificationReport.model_validate(
            dict(payload, preservation_evidence_class=PreservationEvidenceClass.SEMANTIC_ONLY)
        )
    # A class needs a passed outcome.
    review = _with_status(payload, Check.COMPOSITE_SEAM, Status.UNVERIFIABLE)
    with pytest.raises(ValidationError, match="requires a passed technical outcome"):
        TechnicalVerificationReport.model_validate(
            dict(review, outcome=TechnicalOutcome.NEEDS_REVIEW)
        )
    # bounded_drift_verified needs the passed check and the passed evidence.
    with pytest.raises(ValidationError, match="requires a passed bound measurement"):
        TechnicalVerificationReport.model_validate(dict(payload, bounded_drift=None))
    # pixel_exact_certified needs zero measured outside changes at a zero threshold.
    with pytest.raises(ValidationError, match="zero measured outside changes"):
        TechnicalVerificationReport.model_validate(
            dict(
                payload, preservation_evidence_class=PreservationEvidenceClass.PIXEL_EXACT_CERTIFIED
            )
        )
    # Evidence requires the bounded-drift check to have run on that canvas.
    unverified = dict(payload, preservation_evidence_class=PreservationEvidenceClass.UNVERIFIED)
    with pytest.raises(ValidationError, match="requires the bounded-drift check"):
        TechnicalVerificationReport.model_validate(
            _with_status(unverified, Check.BOUNDED_DRIFT, Status.NOT_APPLICABLE)
        )
    with pytest.raises(ValidationError, match="describes another canvas"):
        TechnicalVerificationReport.model_validate(dict(unverified, candidate_width=WIDTH + 1))
    with pytest.raises(ValidationError, match="requires seam metrics"):
        TechnicalVerificationReport.model_validate(
            _with_status(unverified, Check.COMPOSITE_SEAM, Status.PASSED)
        )
    with pytest.raises(ValidationError, match="cannot contain failed or unknown"):
        TechnicalVerificationReport.model_validate(
            _with_status(unverified, Check.SOURCE_REUSE, Status.FAILED)
        )


def test_check_statuses_alone_never_grant_a_class() -> None:
    # A hand-built all-passed report without evidence stays unverified by default.
    report = TechnicalVerificationReport(
        outcome=TechnicalOutcome.PASSED,
        source_sha256="0" * 64,
        candidate_sha256="1" * 64,
        checks=tuple(
            TechnicalCheck(check_id=check_id, status=Status.PASSED, reason="synthetic")
            for check_id in TechnicalCheckId
        ),
    )
    assert report.preservation_evidence_class is PreservationEvidenceClass.UNVERIFIED


def test_stored_legacy_reports_stay_readable_without_a_class() -> None:
    legacy_checks = tuple(
        TechnicalCheck(check_id=check_id, status=Status.PASSED, reason="stored")
        for check_id in TechnicalCheckId
        if check_id in LEGACY_TECHNICAL_CHECK_IDS
    )
    stored = {
        "outcome": "passed",
        "source_sha256": "0" * 64,
        "candidate_sha256": "1" * 64,
        "checks": legacy_checks,
    }
    report = TechnicalVerificationReport.model_validate(stored)
    assert report.preservation_evidence_class is PreservationEvidenceClass.UNVERIFIED
    with pytest.raises(ValidationError, match="carries no preservation evidence"):
        TechnicalVerificationReport.model_validate(
            dict(stored, preservation_evidence_class="pixel_exact_certified")
        )
    with pytest.raises(ValidationError, match="every stable check ID"):
        TechnicalVerificationReport.model_validate(dict(stored, checks=legacy_checks[:-1]))
