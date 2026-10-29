"""R-028 pixel structure metrics: pre-mortem Class 1 (items 1.1-1.9), 9.3 and 9.4, plus properties.

Decision 512 / 130. The images are tiny synthetic scenes (flat background, rectangles of other
luma); no model, network or GPU is involved. Thresholds are test-only values: the committed
profiles carry the real ones.
"""

from __future__ import annotations

import ast
import hashlib
import io
import warnings
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from PIL import Image
from pydantic import ValidationError

from image_correction.global_structure_metrics import (
    GLOBAL_STRUCTURE_IMPLEMENTATION_VERSION,
    GlobalStructureMeasurement,
    GlobalStructureParameters,
    GlobalStructureReason,
    GlobalStructureReport,
    GlobalStructureState,
    _largest_component,
    exact_ratio,
    measure_global_structure,
    parameters_digest,
)
from image_correction.structural_verification import (
    GlobalStructurePixelInput,
    StructuralVerdict,
    evaluate_global_structure,
)
from image_correction.verification_contracts import StructuralComparison

ROOT = Path(__file__).resolve().parents[2]
MODULE = ROOT / "src" / "image_correction" / "global_structure_metrics.py"

PARAMETERS: dict[str, Any] = {
    "edge_agreement_min": 0.85,
    "largest_changed_component_max_fraction": 0.01,
    "min_changed_area_fraction": 0.002,
    "min_edge_pixel_fraction": 0.01,
    "edge_min_gradient": 40,
    "edge_density_fraction": 0.3,
    "edge_match_tolerance_px": 1,
    "changed_dilation_px": 2,
    "min_dimension_px": 16,
    "analysis_max_side_px": 256,
    "max_image_pixels": 4_000_000,
}
RECTS = (
    (10, 10, 40, 40, 200),
    (70, 20, 110, 60, 60),
    (20, 80, 60, 120, 230),
    (80, 80, 120, 120, 30),
)


def params(**updates: Any) -> GlobalStructureParameters:
    return GlobalStructureParameters(**(PARAMETERS | updates))


def scene(
    rects: tuple[tuple[int, int, int, int, int], ...] = RECTS, size: tuple[int, int] = (128, 128)
) -> np.ndarray:
    plane = np.full(size, 110, dtype=np.uint8)
    for top, left, bottom, right, value in rects:
        plane[top:bottom, left:right] = value
    return plane


def encode(image: Image.Image, **save: Any) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, "PNG", **save)
    return buffer.getvalue()


def png(plane: np.ndarray, tint: tuple[int, int, int] = (0, 0, 0)) -> bytes:
    channels = [plane.astype(np.int32) + shift for shift in tint]
    rgb = np.stack(channels, axis=-1).clip(0, 255).astype(np.uint8)
    return encode(Image.fromarray(rgb, "RGB"))


def judge(source: bytes, candidate: bytes, parameters: GlobalStructureParameters | None = None):
    """The structural decision for a pair, with the VLM inventory out of the way."""
    used = parameters or params()
    report = measure_global_structure(source, candidate, used)
    decision = evaluate_global_structure(
        _inventory(),
        GlobalStructurePixelInput(parameters=used, report=report, decides=True),
        source_sha256=hashlib.sha256(source).hexdigest(),
        candidate_sha256=hashlib.sha256(candidate).hexdigest(),
    )
    return report, decision


def _inventory(candidate_count: int = 1) -> StructuralComparison:
    return StructuralComparison.model_validate(
        {
            "schema_version": "global-structure-v1",
            "source_inventory_complete": True,
            "candidate_inventory_complete": True,
            "objects": [
                {
                    "object_id": "person-1",
                    "description": "Protected person",
                    "source_count": 1,
                    "candidate_count": candidate_count,
                }
            ],
            "protected_identity": "passed",
            "layout": "passed",
            "inventory_evidence": "One person in each image; both inventories are exhaustive.",
            "identity_evidence": "The same person's identity is preserved.",
            "layout_evidence": "The person's position and scene relationships are unchanged.",
        }
    )


# 1.1 uniform and zero-texture canvases


def test_a_flat_source_is_unverified_never_unchanged() -> None:
    flat = png(np.full((128, 128), 100, dtype=np.uint8))
    report, decision = judge(flat, flat)
    assert report.state is GlobalStructureState.MEASURED
    assert report.measurement is not None and report.measurement.source_edge_pixels == 0
    assert report.measurement.edge_agreement == 0.0  # no NaN from 0/0
    assert decision.verdict is StructuralVerdict.UNVERIFIED
    assert decision.reason_code == "global_structure_insufficient_texture"


def test_a_blanked_candidate_is_changed_not_a_pass() -> None:
    flat = png(np.full((128, 128), 100, dtype=np.uint8))
    _, decision = judge(png(scene()), flat)
    assert decision.verdict is StructuralVerdict.CHANGED
    assert decision.reason_code == "global_structure_candidate_texture_lost"


def test_a_uniform_source_with_a_textured_candidate_is_unverified() -> None:
    flat = png(np.full((128, 128), 100, dtype=np.uint8))
    _, decision = judge(flat, png(scene()))
    assert decision.verdict is StructuralVerdict.UNVERIFIED


# 1.2 tiny and oddly dimensioned images


def test_an_image_below_the_minimum_dimension_is_unverifiable() -> None:
    tiny = png(scene(((1, 1, 5, 5, 200),), size=(8, 8)))
    report, decision = judge(tiny, tiny)
    assert report.state is GlobalStructureState.UNVERIFIABLE
    assert report.reason is GlobalStructureReason.IMAGE_TOO_SMALL
    assert decision.verdict is StructuralVerdict.UNVERIFIED
    assert decision.reason_code == "global_structure_image_too_small"


def test_the_minimum_dimension_is_a_profile_value() -> None:
    small = png(scene(((2, 2, 9, 9, 200),), size=(16, 16)))
    assert measure_global_structure(small, small, params(min_dimension_px=16)).measurement
    refused = measure_global_structure(small, small, params(min_dimension_px=17))
    assert refused.reason is GlobalStructureReason.IMAGE_TOO_SMALL


def test_a_plane_too_thin_for_the_kernel_after_scaling_is_unverifiable() -> None:
    thin = png(np.tile(np.arange(100, dtype=np.uint8) * 2, (4, 1)))
    report = measure_global_structure(
        thin, thin, params(min_dimension_px=3, analysis_max_side_px=50)
    )
    assert report.reason is GlobalStructureReason.IMAGE_TOO_SMALL


# 1.3 alpha normalisation


def test_alpha_is_composited_on_one_matte_for_both_images() -> None:
    rgba = np.zeros((128, 128, 4), dtype=np.uint8)
    rgba[40:90, 40:90] = (220, 220, 220, 255)
    transparent = encode(Image.fromarray(rgba, "RGBA"))
    opaque = np.zeros((128, 128, 3), dtype=np.uint8)
    opaque[40:90, 40:90] = (220, 220, 220)
    # The candidate fills the old transparent area with black, the source composites on grey.
    candidate = encode(Image.fromarray(opaque, "RGB"))
    report, decision = judge(transparent, candidate)
    assert report.measurement is not None
    assert report.measurement.largest_component_pixels == 0
    assert decision.verdict is StructuralVerdict.UNCHANGED


def test_a_fully_opaque_alpha_changes_nothing() -> None:
    plane = scene()
    rgb = np.stack([plane] * 3, axis=-1)
    with_alpha = np.dstack([rgb, np.full(plane.shape, 255, dtype=np.uint8)])
    a = measure_global_structure(
        encode(Image.fromarray(rgb, "RGB")), encode(Image.fromarray(rgb, "RGB")), params()
    )
    b = measure_global_structure(
        encode(Image.fromarray(with_alpha, "RGBA")),
        encode(Image.fromarray(with_alpha, "RGBA")),
        params(),
    )
    assert a.measurement == b.measurement


# 1.4 canvas mismatch: never resized


def test_a_canvas_mismatch_is_unverifiable_and_never_resized() -> None:
    report, decision = judge(png(scene()), png(scene(size=(128, 120))))
    assert report.state is GlobalStructureState.UNVERIFIABLE
    assert report.reason is GlobalStructureReason.CANVAS_MISMATCH
    assert decision.verdict is StructuralVerdict.UNVERIFIED
    assert decision.reason_code == "global_structure_canvas_mismatch"


# 1.5 EXIF orientation


def test_exif_orientation_is_applied_to_both_images() -> None:
    upright = np.full((96, 128), 110, dtype=np.uint8)
    upright[10:40, 10:60] = 200
    upright[50:90, 70:120] = 40
    stored = Image.fromarray(upright, "L").transpose(Image.Transpose.ROTATE_90)
    exif = Image.Exif()
    exif[0x0112] = 6  # display rotated 270 degrees clockwise to undo the stored rotation
    sideways = encode(stored.convert("RGB"), exif=exif)
    from PIL import ImageOps

    with Image.open(io.BytesIO(sideways)) as probe:
        restored = ImageOps.exif_transpose(probe)
        assert restored.size == (128, 96)
        assert np.array_equal(np.asarray(restored.convert("L")), upright)
    report, decision = judge(sideways, png(upright))
    assert report.measurement is not None
    assert report.measurement.edge_agreement == 1.0
    assert decision.verdict is StructuralVerdict.UNCHANGED
    # Without the transpose the pair would differ in canvas, so the check is not vacuous.
    assert Image.open(io.BytesIO(sideways)).size == (96, 128)


# 1.6 colour and relight exemption


@pytest.mark.parametrize(
    ("gain", "offset", "tint"),
    [(1.0, 0, (0, 0, 0)), (0.8, 15, (0, 0, 0)), (1.0, 0, (30, -20, 10)), (1.15, -10, (8, 0, -8))],
)
def test_a_colour_or_relight_change_keeps_the_structure(
    gain: float, offset: int, tint: tuple[int, int, int]
) -> None:
    source = scene(RECTS)
    relit = np.clip(source.astype(np.float32) * gain + offset, 0, 255).astype(np.uint8)
    report, decision = judge(png(source), png(relit, tint))
    assert report.measurement is not None
    assert report.measurement.largest_component_pixels == 0
    assert decision.verdict is StructuralVerdict.UNCHANGED, decision.reason_code


# 1.7 pixel metrics alone are not enough: the VLM inventory must agree too


def test_a_pass_needs_the_inventory_and_both_pixel_metrics() -> None:
    source = png(scene())
    report = measure_global_structure(source, source, params())
    pixels = GlobalStructurePixelInput(parameters=params(), report=report, decides=True)
    kwargs = {
        "source_sha256": hashlib.sha256(source).hexdigest(),
        "candidate_sha256": hashlib.sha256(source).hexdigest(),
    }
    clean = evaluate_global_structure(_inventory(1), pixels, **kwargs)
    assert clean.verdict is StructuralVerdict.UNCHANGED and clean.pixel == report
    # The pixel metrics pass but the inventory says an object is gone.
    lost = evaluate_global_structure(_inventory(0), pixels, **kwargs)
    assert lost.verdict is StructuralVerdict.CHANGED
    assert lost.reason_code == "global_structure_object_lost"
    # The inventory passes but the pixels fail: the weaker verdict wins.
    other = png(scene(RECTS[:3]))
    bad = measure_global_structure(source, other, params())
    failing = evaluate_global_structure(
        _inventory(1),
        GlobalStructurePixelInput(parameters=params(), report=bad, decides=True),
        source_sha256=hashlib.sha256(source).hexdigest(),
        candidate_sha256=hashlib.sha256(other).hexdigest(),
    )
    assert failing.verdict is StructuralVerdict.CHANGED
    # An unusable inventory with passing pixels is still not a pass.
    assert evaluate_global_structure(None, pixels, **kwargs).verdict is StructuralVerdict.UNVERIFIED


def test_a_small_object_hidden_by_a_busy_background_is_left_to_the_inventory() -> None:
    """Pre-mortem 1.7: dense background edges can hide a small loss from both pixel metrics."""

    plane = scene(())
    plane[::2, ::2] = 150  # dense speckle: background edges dominate the edge map
    thick = np.where(plane > 0, plane, 0).astype(np.uint8)
    with_object = thick.copy()
    with_object[60:68, 60:68] = 250
    parameters = params(
        edge_density_fraction=0.9, largest_changed_component_max_fraction=0.5, edge_min_gradient=1
    )
    report = measure_global_structure(png(with_object), png(thick), parameters)
    assert report.measurement is not None
    # Pixels alone may pass, so the conjunction with the inventory is what blocks the loss.
    kwargs = {
        "source_sha256": report.source_sha256,
        "candidate_sha256": report.candidate_sha256,
    }
    decision = evaluate_global_structure(
        _inventory(0),
        GlobalStructurePixelInput(parameters=parameters, report=report, decides=True),
        **kwargs,
    )
    assert decision.verdict is StructuralVerdict.CHANGED


# 1.8 exact thresholds, finite floats


def measurement(**updates: Any) -> GlobalStructureMeasurement:
    values: dict[str, Any] = {
        "analysis_width": 100,
        "analysis_height": 100,
        "downscale_factor": 1,
        "source_edge_pixels": 100,
        "candidate_edge_pixels": 100,
        "source_edge_matched": 100,
        "candidate_edge_matched": 100,
        "changed_pixels": 0,
        "largest_component_pixels": 0,
        "largest_component_box": None,
    }
    values.update(updates)
    return GlobalStructureMeasurement(**values)


@pytest.mark.parametrize(
    ("matched", "expected"), [(80, True), (79, False), (81, True), (0, False), (100, True)]
)
def test_the_edge_threshold_is_exact_on_the_decimal_a_profile_writes(
    matched: int, expected: bool
) -> None:
    # 80/100 against 0.8 passes although 0.8 has no exact binary form.
    bound = params(edge_agreement_min=0.8)
    for field in ("source_edge_matched", "candidate_edge_matched"):
        assert measurement(**{field: matched}).edge_agreement_meets(bound) is expected


@pytest.mark.parametrize(("area", "expected"), [(5_000, True), (5_001, False), (0, True)])
def test_the_component_bound_is_exact(area: int, expected: bool) -> None:
    box = None if area == 0 else (0, 0, 1, 1)
    sample = measurement(
        changed_pixels=area, largest_component_pixels=area, largest_component_box=box
    )
    bound = params(largest_changed_component_max_fraction=0.5, min_changed_area_fraction=0.001)
    assert sample.component_within_bound(bound) is expected


def test_a_floor_above_the_maximum_is_refused_not_a_silent_off_switch() -> None:
    # F4 (B1 fix 1): min 0.01 over max 0.001 used to let any region below 1 % of the canvas pass
    # the component test, which switches the maximum off without saying so.
    with pytest.raises(ValidationError, match="min_changed_area_fraction"):
        params(largest_changed_component_max_fraction=0.001, min_changed_area_fraction=0.01)
    with pytest.raises(ValidationError):
        params(largest_changed_component_max_fraction=0.1, min_changed_area_fraction=0.1000001)


def test_a_floor_equal_to_the_maximum_is_accepted_and_the_maximum_decides() -> None:
    sample = measurement(
        changed_pixels=50, largest_component_pixels=50, largest_component_box=(0, 0, 1, 1)
    )
    equal = params(largest_changed_component_max_fraction=0.001, min_changed_area_fraction=0.001)
    assert sample.component_within_bound(equal) is False
    below = params(largest_changed_component_max_fraction=0.01, min_changed_area_fraction=0.001)
    assert sample.component_within_bound(below) is True


def test_exact_ratio_reads_the_written_decimal() -> None:
    assert exact_ratio(0.8) * 100 == 80
    assert exact_ratio(1e-05) * 100_000 == 1


@pytest.mark.parametrize(
    "field",
    [
        "edge_agreement_min",
        "largest_changed_component_max_fraction",
        "min_changed_area_fraction",
        "min_edge_pixel_fraction",
        "edge_density_fraction",
    ],
)
@pytest.mark.parametrize("bad", [float("nan"), float("inf"), -0.1, 0.0, 1.5, "0.5", None, True])
def test_non_finite_and_out_of_range_thresholds_are_refused(field: str, bad: Any) -> None:
    with pytest.raises(ValidationError):
        params(**{field: bad})


@pytest.mark.parametrize(
    "field",
    [
        "edge_min_gradient",
        "edge_match_tolerance_px",
        "changed_dilation_px",
        "min_dimension_px",
        "analysis_max_side_px",
        "max_image_pixels",
    ],
)
@pytest.mark.parametrize("bad", [-1, 0.5, "3", None, True])
def test_integer_parameters_refuse_bad_values(field: str, bad: Any) -> None:
    if field in {"edge_match_tolerance_px", "changed_dilation_px"} and bad == 0:
        return
    with pytest.raises(ValidationError):
        params(**{field: bad})


def test_inconsistent_counts_are_refused() -> None:
    with pytest.raises(ValidationError):
        measurement(source_edge_matched=101)
    with pytest.raises(ValidationError):
        measurement(
            largest_component_pixels=5, changed_pixels=4, largest_component_box=(0, 0, 1, 1)
        )
    with pytest.raises(ValidationError):
        measurement(largest_component_pixels=0, largest_component_box=(0, 0, 1, 1))


def test_a_report_without_a_measurement_must_carry_a_reason() -> None:
    digest = "0" * 64
    common: dict[str, Any] = {
        "implementation_version": GLOBAL_STRUCTURE_IMPLEMENTATION_VERSION,
        "source_sha256": digest,
        "candidate_sha256": digest,
        "parameters_sha256": digest,
    }
    with pytest.raises(ValidationError):
        GlobalStructureReport(
            state=GlobalStructureState.MEASURED, reason=None, measurement=None, **common
        )
    with pytest.raises(ValidationError):
        GlobalStructureReport(
            state=GlobalStructureState.UNVERIFIABLE, reason=None, measurement=None, **common
        )


# data faults become explicit non-pass states


def test_undecodable_and_oversized_inputs_are_unverifiable() -> None:
    good = png(scene())
    garbage = measure_global_structure(b"not an image", good, params())
    assert garbage.reason is GlobalStructureReason.IMAGE_UNDECODABLE
    assert garbage.measurement is None
    large = measure_global_structure(good, good, params(max_image_pixels=128 * 128 - 1))
    assert large.reason is GlobalStructureReason.IMAGE_TOO_LARGE


def test_programming_errors_still_raise() -> None:
    with pytest.raises(TypeError):
        measure_global_structure("text", b"", params())  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        measure_global_structure(b"", b"", {})  # type: ignore[arg-type]


def test_a_large_image_is_analysed_on_a_scaled_plane() -> None:
    big = png(scene(((100, 100, 400, 400, 200), (700, 200, 900, 600, 60)), size=(1024, 1024)))
    report = measure_global_structure(big, big, params(analysis_max_side_px=256))
    assert report.measurement is not None
    assert report.measurement.downscale_factor == 4
    assert (report.measurement.analysis_width, report.measurement.analysis_height) == (256, 256)
    assert report.measurement.edge_agreement == 1.0


# 1.9 determinism across runs and platforms


def textured_fixture() -> tuple[bytes, bytes]:
    y, x = np.mgrid[0:96, 0:96]
    source = ((x * 73856093) ^ (y * 19349663)) % 251
    source = (source // 3 + 20).astype(np.uint8)
    candidate = source.copy()
    candidate[30:60, 40:80] = 130
    return png(source), png(candidate)


def test_the_measurement_of_a_fixed_fixture_is_pinned() -> None:
    """Integer arithmetic only: the same counts on every platform and numpy build."""

    source, candidate = textured_fixture()
    report = measure_global_structure(source, candidate, params(min_dimension_px=16))
    assert report.measurement is not None
    digest = hashlib.sha256(report.measurement.model_dump_json().encode()).hexdigest()
    # Pinned from the test's own procedure (this call) on 2026-10-29: Pillow 12.3.0, numpy 2.5.3.
    assert digest == PINNED_FIXTURE_DIGEST


PINNED_FIXTURE_DIGEST = "be702ac2b4e2719d1a9734bdeef52f0cebabee3a56bdb4d1141ac55ee65ac8f2"


def test_the_measurement_repeats_exactly() -> None:
    source, candidate = textured_fixture()
    runs = {
        measure_global_structure(source, candidate, params()).model_dump_json() for _ in range(3)
    }
    assert len(runs) == 1


# 9.3 no shared module state


def test_concurrent_evaluations_do_not_interfere() -> None:
    pairs = []
    for index in range(8):
        shifted = RECTS[: 2 + index % 3]
        pairs.append((png(scene()), png(scene(shifted))))
    expected = [measure_global_structure(a, b, params()).model_dump_json() for a, b in pairs]
    with ThreadPoolExecutor(max_workers=4) as pool:

        def run(pair: tuple[bytes, bytes]) -> str:
            return measure_global_structure(*pair, params()).model_dump_json()

        got = list(pool.map(run, pairs * 3))
    assert got == expected * 3


def test_concurrent_decodes_leave_the_process_warning_filters_untouched(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """F3 (B1 fix 1): ``warnings.catch_warnings`` in the decode leaked a filter under threads."""

    # A ceiling that makes every image a refusal case, so the bomb branch runs in each thread.
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 100)
    good = png(scene())
    before = list(warnings.filters)

    def run(_: int) -> GlobalStructureReason | None:
        return measure_global_structure(good, good, params()).reason

    with ThreadPoolExecutor(max_workers=8) as pool:
        reasons = set(pool.map(run, range(200)))
    assert reasons == {GlobalStructureReason.IMAGE_TOO_LARGE}
    assert warnings.filters == before


def test_the_decode_never_rewrites_the_process_warning_filters() -> None:
    """Structural guard for the same defect: no filter edit and no Pillow ceiling edit."""

    tree = ast.parse(MODULE.read_text(encoding="utf-8"))
    names = {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)}
    names |= {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
    assert not names & {"catch_warnings", "simplefilter", "filterwarnings", "resetwarnings"}
    for node in ast.walk(tree):
        if isinstance(node, (ast.Assign, ast.AugAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            assert not any(
                isinstance(item, ast.Attribute) and item.attr == "MAX_IMAGE_PIXELS"
                for item in targets
            )


def test_a_header_between_pillows_warning_and_error_ceilings_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Pillow only warns between the ceiling and twice the ceiling; here that is a refusal."""

    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 100)
    tiny = png(np.arange(144, dtype=np.uint8).reshape(12, 12))  # 144 pixels: warn band
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", Image.DecompressionBombWarning)
        report = measure_global_structure(tiny, tiny, params(min_dimension_px=3))
    assert report.reason is GlobalStructureReason.IMAGE_TOO_LARGE
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", None)
    unbounded = measure_global_structure(tiny, tiny, params(min_dimension_px=3))
    assert unbounded.reason is not GlobalStructureReason.IMAGE_TOO_LARGE


def test_the_module_keeps_no_mutable_module_state() -> None:
    tree = ast.parse(MODULE.read_text(encoding="utf-8"))
    for node in tree.body:
        assert not isinstance(node, ast.Global)
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            value = node.value
            assert not isinstance(value, (ast.List, ast.Dict, ast.Set, ast.ListComp, ast.DictComp))
    for node in ast.walk(tree):
        assert not isinstance(node, ast.Global)


# 9.4 deterministic component labelling


def test_equal_components_tie_break_by_scan_order() -> None:
    mask = np.zeros((20, 20), dtype=bool)
    mask[12:16, 2:6] = True
    mask[2:6, 12:16] = True
    area, box = _largest_component(mask)
    assert area == 16
    assert box == (2, 12, 6, 16)  # the first component met when scanning rows
    for _ in range(3):
        assert _largest_component(mask) == (area, box)
    assert _largest_component(mask.T.copy()) == (16, (2, 12, 6, 16))


def test_components_join_diagonally_and_only_when_touching() -> None:
    mask = np.zeros((10, 10), dtype=bool)
    mask[1, 1] = mask[2, 2] = mask[3, 3] = True
    assert _largest_component(mask)[0] == 3
    mask[3, 3] = False
    mask[4, 4] = True
    assert _largest_component(mask)[0] == 2
    assert _largest_component(np.zeros((5, 5), dtype=bool)) == (0, None)


def test_components_join_along_both_diagonals() -> None:
    # Mutant M5 (the right-hand touch test `<=` turned into `<`) kept the down-right diagonal
    # above and lost this down-left one, so a changed region drawn that way split in two.
    mask = np.zeros((10, 10), dtype=bool)
    mask[1, 5] = mask[2, 4] = mask[3, 3] = True
    assert _largest_component(mask) == (3, (1, 3, 4, 6))
    mask[3, 3] = False
    mask[4, 2] = True
    assert _largest_component(mask)[0] == 2
    # A one-pixel gap between runs in adjacent rows is not a touch on either side.
    gap = np.zeros((6, 8), dtype=bool)
    gap[1, 1] = gap[2, 3] = True
    assert _largest_component(gap)[0] == 1


@given(
    st.lists(
        st.tuples(st.integers(0, 15), st.integers(0, 15), st.integers(1, 6), st.integers(1, 6)),
        max_size=6,
    )
)
@settings(max_examples=60, deadline=None)
def test_the_labelling_matches_a_flood_fill(blocks: list[tuple[int, int, int, int]]) -> None:
    mask = np.zeros((16, 16), dtype=bool)
    for top, left, tall, wide in blocks:
        mask[top : top + tall, left : left + wide] = True
    best = 0
    seen = np.zeros_like(mask)
    for y, x in zip(*np.nonzero(mask), strict=True):
        if seen[y, x]:
            continue
        stack, size = [(y, x)], 0
        seen[y, x] = True
        while stack:
            cy, cx = stack.pop()
            size += 1
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    ny, nx = cy + dy, cx + dx
                    if 0 <= ny < 16 and 0 <= nx < 16 and mask[ny, nx] and not seen[ny, nx]:
                        seen[ny, nx] = True
                        stack.append((ny, nx))
        best = max(best, size)
    assert _largest_component(mask)[0] == best


# Properties (decision 130): scenes of well-separated rectangles on a flat background

CELL = 40


@st.composite
def scenes(draw: st.DrawFn) -> tuple[tuple[int, int, int, int, int], ...]:
    cells = draw(st.lists(st.integers(0, 8), min_size=3, max_size=8, unique=True))
    rects = []
    for cell in cells:
        top = (cell // 3) * CELL + draw(st.integers(4, 6))
        left = (cell % 3) * CELL + draw(st.integers(4, 6))
        side = draw(st.integers(14, 26))
        value = draw(st.integers(50, 180).filter(lambda v: abs(v - 110) >= 30))
        rects.append((top, left, top + side, left + side, value))
    return tuple(rects)


@given(scenes(), st.data())
@settings(max_examples=40, deadline=None)
def test_property_a_lost_or_added_component_never_passes(
    rects: tuple[tuple[int, int, int, int, int], ...], data: st.DataObject
) -> None:
    index = data.draw(st.integers(0, len(rects) - 1))
    without = rects[:index] + rects[index + 1 :]
    full, reduced = png(scene(rects, (120, 120))), png(scene(without, (120, 120)))
    for source, candidate in ((full, reduced), (reduced, full)):
        _, decision = judge(source, candidate)
        assert decision.verdict is StructuralVerdict.CHANGED, decision.reason_code


@given(
    scenes(),
    st.floats(0.7, 1.2),
    st.integers(-20, 15),
    st.tuples(st.integers(-10, 10), st.integers(-10, 10), st.integers(-10, 10)),
)
@settings(max_examples=40, deadline=None)
def test_property_a_colour_or_relight_change_passes(
    rects: tuple[tuple[int, int, int, int, int], ...],
    gain: float,
    offset: int,
    tint: tuple[int, int, int],
) -> None:
    source = scene(rects, (120, 120))
    relit = np.clip(source.astype(np.float32) * gain + offset, 0, 255).astype(np.uint8)
    _, decision = judge(png(source), png(relit, tint))
    assert decision.verdict is StructuralVerdict.UNCHANGED, decision.reason_code


@given(scenes(), scenes())
@settings(max_examples=30, deadline=None)
def test_property_the_result_is_deterministic_and_symmetric_in_kind(
    left: tuple[tuple[int, int, int, int, int], ...],
    right: tuple[tuple[int, int, int, int, int], ...],
) -> None:
    first, second = png(scene(left, (120, 120))), png(scene(right, (120, 120)))
    one = measure_global_structure(first, second, params())
    two = measure_global_structure(first, second, params())
    assert one == two and one.model_dump_json() == two.model_dump_json()
    swapped = measure_global_structure(second, first, params()).measurement
    assert one.measurement is not None and swapped is not None
    assert one.measurement.source_edge_pixels == swapped.candidate_edge_pixels
    assert one.measurement.source_edge_matched == swapped.candidate_edge_matched
    assert one.measurement.largest_component_pixels == swapped.largest_component_pixels


def test_the_parameter_digest_binds_every_field() -> None:
    base = parameters_digest(params())
    for field, other in (
        ("edge_agreement_min", 0.9),
        ("edge_min_gradient", 41),
        ("analysis_max_side_px", 255),
        ("max_image_pixels", 4_000_001),
    ):
        assert parameters_digest(params(**{field: other})) != base
