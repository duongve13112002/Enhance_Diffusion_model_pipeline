"""CPU tests for the bounded-drift metrics (R3-P phase B1).

The pre-mortem attack IDs (``tasks/R3_BOUNDED_DRIFT_PREMORTEM.md``) each test covers are
named in its docstring; ``test_bounded_drift_premortem.py`` holds the full table.
"""

from __future__ import annotations

import hashlib
import io
import math
import tracemalloc
from collections import deque
from pathlib import Path

import numpy as np
import numpy.typing as npt
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from PIL import Image
from pydantic import ValidationError

from image_correction import bounded_drift_metrics as metrics
from image_correction.bounded_drift import (
    BoundedDriftBudgetError,
    BoundedDriftInterruptedError,
    BoundedDriftReport,
    BoundedDriftSettings,
)
from image_correction.bounded_drift_metrics import (
    SeamInput,
    ciede2000,
    estimate_working_bytes,
    largest_component,
    measure_bounded_drift,
)
from tests.bounded_drift_fixtures import (
    bounded_drift_payload,
    bounded_drift_settings,
    box_mask,
    scene,
)

# Sharma, Wu and Dalal (2005) supplementary test data, verbatim:
# L1 a1 b1 L2 a2 b2 dE00.
SHARMA_PAIRS = (
    (50.0, 2.6772, -79.7751, 50.0, 0.0, -82.7485, 2.0425),
    (50.0, 3.1571, -77.2803, 50.0, 0.0, -82.7485, 2.8615),
    (50.0, 2.8361, -74.0200, 50.0, 0.0, -82.7485, 3.4412),
    (50.0, -1.3802, -84.2814, 50.0, 0.0, -82.7485, 1.0000),
    (50.0, -1.1848, -84.8006, 50.0, 0.0, -82.7485, 1.0000),
    (50.0, -0.9009, -85.5211, 50.0, 0.0, -82.7485, 1.0000),
    (50.0, 0.0, 0.0, 50.0, -1.0, 2.0, 2.3669),
    (50.0, -1.0, 2.0, 50.0, 0.0, 0.0, 2.3669),
    (50.0, 2.49, -0.001, 50.0, -2.49, 0.0009, 7.1792),
    (50.0, 2.49, -0.001, 50.0, -2.49, 0.0010, 7.1792),
    (50.0, 2.49, -0.001, 50.0, -2.49, 0.0011, 7.2195),
    (50.0, 2.49, -0.001, 50.0, -2.49, 0.0012, 7.2195),
    (50.0, -0.001, 2.49, 50.0, 0.0009, -2.49, 4.8045),
    (50.0, -0.001, 2.49, 50.0, 0.0010, -2.49, 4.8045),
    (50.0, -0.001, 2.49, 50.0, 0.0011, -2.49, 4.7461),
    (50.0, 2.5, 0.0, 50.0, 0.0, -2.5, 4.3065),
    (50.0, 2.5, 0.0, 73.0, 25.0, -18.0, 27.1492),
    (50.0, 2.5, 0.0, 61.0, -5.0, 29.0, 22.8977),
    (50.0, 2.5, 0.0, 56.0, -27.0, -3.0, 31.9030),
    (50.0, 2.5, 0.0, 58.0, 24.0, 15.0, 19.4535),
    (50.0, 2.5, 0.0, 50.0, 3.1736, 0.5854, 1.0000),
    (50.0, 2.5, 0.0, 50.0, 3.2972, 0.0, 1.0000),
    (50.0, 2.5, 0.0, 50.0, 1.8634, 0.5757, 1.0000),
    (50.0, 2.5, 0.0, 50.0, 3.2592, 0.3350, 1.0000),
    (60.2574, -34.0099, 36.2677, 60.4626, -34.1751, 39.4387, 1.2644),
    (63.0109, -31.0961, -5.8663, 62.8187, -29.7946, -4.0864, 1.2630),
    (61.2901, 3.7196, -5.3901, 61.4292, 2.2480, -4.9620, 1.8731),
    (35.0831, -44.1164, 3.7933, 35.0232, -40.0716, 1.5901, 1.8645),
    (22.7233, 20.0904, -46.6940, 23.0331, 14.9730, -42.5619, 2.0373),
    (36.4612, 47.8580, 18.3852, 36.2715, 50.5065, 21.2231, 1.4146),
    (90.8027, -2.0831, 1.4410, 91.1528, -1.6435, 0.0447, 1.4441),
    (90.9257, -0.5406, -0.9208, 88.6381, -0.8985, -0.7239, 1.5381),
    (6.7747, -0.2908, -2.4247, 5.8714, -0.0985, -2.2286, 0.6377),
    (2.0776, 0.0795, -1.1350, 0.9033, -0.0636, -0.5514, 0.9082),
)


def _never() -> bool:
    return False


def _arrays(*values: float) -> list[npt.NDArray[np.float64]]:
    return [np.asarray([value], dtype=np.float64) for value in values]


def measure(
    source: npt.NDArray[np.uint8],
    candidate: npt.NDArray[np.uint8],
    *,
    support: npt.NDArray[np.bool_] | None,
    protected: tuple[npt.NDArray[np.bool_], ...] = (),
    configured: BoundedDriftSettings | None = None,
    seam: SeamInput | None = None,
) -> BoundedDriftReport:
    return measure_bounded_drift(
        source,
        candidate,
        support=support,
        global_edit=support is None,
        protected=protected,
        settings=configured or bounded_drift_settings(),
        should_stop=_never,
        seam=seam,
    )


def test_bounded_drift_import_origin_is_the_selected_source_tree(
    pytestconfig: pytest.Config,
) -> None:
    expected = Path(pytestconfig.getini("pythonpath")[0]) / "image_correction"
    assert Path(metrics.__file__).resolve().parent == expected.resolve()


def test_ciede2000_matches_sharma_reference_pairs() -> None:
    """ATK-NPD-01/03: the formula reproduces all 34 published pairs to 4 decimals."""

    data = np.asarray(SHARMA_PAIRS, dtype=np.float64)
    result = ciede2000(*(data[:, index] for index in range(6)))
    assert np.all(np.round(result, 4) == data[:, 6]), np.round(result, 4) - data[:, 6]


def test_ciede2000_hue_wrap_keeps_neighbouring_hues_close() -> None:
    """ATK-NPD-03: hues 1 and 359 degrees differ by 2 degrees, not 358."""

    chroma = 20.0
    first = math.radians(1.0)
    second = math.radians(359.0)
    near = ciede2000(
        *_arrays(
            50.0,
            chroma * math.cos(first),
            chroma * math.sin(first),
            50.0,
            chroma * math.cos(second),
            chroma * math.sin(second),
        )
    )
    assert near[0] < 1.0
    across = ciede2000(*_arrays(50.0, chroma, 0.0, 50.0, -chroma, 0.0))
    assert across[0] > 20.0


finite_lab = st.tuples(st.floats(0.0, 100.0), st.floats(-100.0, 100.0), st.floats(-100.0, 100.0))


@given(finite_lab, finite_lab)
def test_ciede2000_is_symmetric_finite_and_zero_only_on_identity(
    first: tuple[float, float, float], second: tuple[float, float, float]
) -> None:
    forward = ciede2000(*_arrays(*first, *second))[0]
    backward = ciede2000(*_arrays(*second, *first))[0]
    assert math.isfinite(forward)
    assert forward >= 0.0
    assert forward == pytest.approx(backward, abs=1e-9)
    if first == second:
        assert forward == 0.0


def test_srgb_lab_white_point_and_black() -> None:
    lightness, a_value, b_value = metrics._srgb_to_lab(
        np.asarray([[255, 255, 255], [0, 0, 0]], dtype=np.uint8)
    )
    assert lightness[0] == pytest.approx(100.0, abs=1e-9)
    assert abs(a_value[0]) < 1e-9 and abs(b_value[0]) < 1e-9
    assert lightness[1] == 0.0 and a_value[1] == 0.0 and b_value[1] == 0.0


@settings(max_examples=40)
@given(st.integers(1, 9), st.integers(1, 9), st.integers(0, 2**32 - 1))
def test_luma_matches_pillow_exactly(width: int, height: int, seed: int) -> None:
    rgb = np.random.default_rng(seed).integers(0, 256, size=(height, width, 3), dtype=np.uint8)
    expected = np.asarray(Image.fromarray(rgb, "RGB").convert("L"))
    assert np.array_equal(metrics._luma(rgb), expected)


def test_channel_difference_never_wraps_for_any_byte_pair() -> None:
    """ATK-NPD-02: every 256 x 256 pair equals the Python integer difference."""

    values = np.arange(256, dtype=np.uint8)
    first, second = np.meshgrid(values, values, indexing="ij")
    source = np.stack([first, second, first], axis=-1)
    candidate = np.stack([second, first, second], axis=-1)
    expected = np.abs(first.astype(np.int64) - second.astype(np.int64))
    assert np.array_equal(metrics._max_channel_difference(source, candidate), expected)


def _flood_fill_components(mask: npt.NDArray[np.bool_]) -> list[int]:
    height, width = mask.shape
    seen = np.zeros_like(mask)
    sizes = []
    for row in range(height):
        for col in range(width):
            if not mask[row, col] or seen[row, col]:
                continue
            queue = deque([(row, col)])
            seen[row, col] = True
            size = 0
            while queue:
                y, x = queue.popleft()
                size += 1
                for dy in (-1, 0, 1):
                    for dx in (-1, 0, 1):
                        ny, nx = y + dy, x + dx
                        if (
                            0 <= ny < height
                            and 0 <= nx < width
                            and mask[ny, nx]
                            and not seen[ny, nx]
                        ):
                            seen[ny, nx] = True
                            queue.append((ny, nx))
            sizes.append(size)
    return sizes


@settings(max_examples=60)
@given(st.integers(1, 24), st.integers(1, 24), st.floats(0.05, 0.9), st.integers(0, 2**32 - 1))
def test_largest_component_matches_eight_connected_flood_fill(
    width: int, height: int, density: float, seed: int
) -> None:
    mask = np.random.default_rng(seed).random((height, width)) < density
    sizes = _flood_fill_components(mask)
    size, box = largest_component(mask, _never)
    assert size == (max(sizes) if sizes else 0)
    if size:
        assert box is not None
        x0, y0, x1, y1 = box
        assert 0 <= x0 < x1 <= width and 0 <= y0 < y1 <= height
    else:
        assert box is None


def test_diagonal_contact_merges_components() -> None:
    mask = np.eye(6, dtype=np.bool_)
    assert largest_component(mask, _never) == (6, (0, 0, 6, 6))


@settings(max_examples=40)
@given(st.integers(1, 16), st.integers(1, 16), st.integers(0, 3), st.integers(0, 2**32 - 1))
def test_morphology_matches_brute_force(width: int, height: int, radius: int, seed: int) -> None:
    mask = np.random.default_rng(seed).random((height, width)) < 0.5
    dilated = np.zeros_like(mask)
    eroded = np.zeros_like(mask)
    for y in range(height):
        for x in range(width):
            inside = [
                bool(mask[ny, nx])
                for ny in range(y - radius, y + radius + 1)
                for nx in range(x - radius, x + radius + 1)
                if 0 <= ny < height and 0 <= nx < width
            ]
            # Outside the frame counts as unset for dilation and as set for erosion.
            dilated[y, x] = any(inside)
            eroded[y, x] = all(inside)
    assert np.array_equal(metrics._dilate(mask, radius), dilated)
    assert np.array_equal(metrics._erode(mask, radius, border=True), eroded)


def test_identical_images_pass_with_zero_drift() -> None:
    image = scene()
    support = box_mask(192, 128, (80, 40, 120, 80))
    report = measure(image, image, support=support)
    assert report.verdict == "passed", report.violations
    assert report.alignment is not None
    assert (report.alignment.shift_x, report.alignment.shift_y) == (0, 0)
    assert report.outside is not None
    assert report.outside.changed_pixels == 0
    assert report.outside.delta_e_mean == 0.0
    assert report.structure is not None and report.structure.edge_dice == 1.0


def test_changes_inside_support_are_never_compared() -> None:
    source = scene()
    candidate = source.copy()
    support = box_mask(192, 128, (80, 40, 120, 80))
    candidate[support] = 255 - candidate[support]
    report = measure(source, candidate, support=support)
    assert report.verdict == "passed", report.violations
    assert report.outside is not None and report.outside.changed_pixels == 0


def test_one_pixel_shift_is_aligned_and_three_pixel_shift_fails() -> None:
    """ATK-MBS-07: alignment compensates a tolerated shift; beyond tolerance fails."""

    source = scene(seed=3)
    support = box_mask(192, 128, (90, 50, 110, 70))
    shifted = np.roll(source, 1, axis=1)
    report = measure(source, shifted, support=support)
    assert report.alignment is not None
    assert (report.alignment.shift_x, report.alignment.shift_y) == (1, 0)
    assert report.verdict == "passed", report.violations
    assert report.structure is not None and report.structure.edge_dice == 1.0
    # A shift found at the search radius fails even when the content is identical.
    at_radius = measure(source, np.roll(source, 2, axis=0), support=support)
    assert at_radius.alignment is not None and at_radius.alignment.shift_y == 2
    assert "alignment_shift_at_tolerance" in at_radius.violations
    # Beyond the radius, gradient SAD has no basin towards the true shift, so the chosen
    # shift is the best one inside the radius; the misaligned metrics then fail.
    far = measure(source, np.roll(source, 3, axis=0), support=support)
    assert far.verdict == "failed"
    assert {"edge_dice", "outside_leak_ratio"} <= set(far.violations)


def test_small_object_deletion_outside_support_fails() -> None:
    """ATK-MBS-01: a 10 x 10 high-contrast object erased far from the edit fails."""

    source = scene()
    source[10:20, 10:20] = (250, 250, 20)
    candidate = source.copy()
    candidate[10:20, 10:20] = source[22:32, 10:20]
    report = measure(source, candidate, support=box_mask(192, 128, (120, 60, 160, 100)))
    assert report.verdict == "failed"
    assert "outside_component_pixels" in report.violations
    assert report.outside is not None and report.outside.largest_component_box is not None
    box = report.outside.largest_component_box
    assert (box.x0, box.y0, box.x1, box.y1) == (10, 10, 20, 20)


def test_local_colour_flip_fails_local_and_tile_limits() -> None:
    """ATK-MBS-03: a 10 x 10 colour flip is not diluted by the tile or global means."""

    source = scene()
    source[30:40, 30:40] = (40, 80, 200)
    candidate = source.copy()
    candidate[30:40, 30:40] = (140, 90, 40)
    report = measure(source, candidate, support=box_mask(192, 128, (120, 60, 160, 100)))
    assert report.verdict == "failed"
    assert "outside_local_delta_e" in report.violations
    assert "tile_delta_e_p95" in report.violations


def test_boundary_halo_fails_the_band_limit() -> None:
    """ATK-MBS-05: a 3 px colour halo just outside support fails the band limit."""

    source = scene()
    support = box_mask(192, 128, (80, 40, 120, 80))
    halo = metrics._dilate(support, 3) & ~support
    candidate = source.copy()
    candidate[halo] = np.clip(candidate[halo].astype(np.int16) + 40, 0, 255).astype(np.uint8)
    report = measure(source, candidate, support=support)
    assert "band_leak_ratio" in report.violations
    assert report.band_leak_ratio is not None and report.band_leak_ratio > 0.5


def test_sliver_tile_merges_into_its_neighbour() -> None:
    """ATK-MBS-08: an 8-pixel outside sliver is merged, not judged alone or diluted."""

    counts = [8, 1024, 1024, 1024]
    group_of = metrics._merge_tiles(counts, 2, 2, 256, _never)
    assert group_of[0] == group_of[1] or group_of[0] == group_of[2]
    assert len({group for group in group_of if group >= 0}) == 3
    # An all-small grid merges into one group whose size reaches the minimum.
    merged = metrics._merge_tiles([100, 100, 100, 100], 2, 2, 256, _never)
    assert len(set(merged)) == 1


def test_tile_sliver_corruption_is_merged_and_caught_by_the_component_floor() -> None:
    """ATK-MBS-08: an 8-pixel sliver merges into its neighbour tile and its corruption
    still fails the absolute component floor instead of being diluted away."""

    source = scene(128, 64)
    support = box_mask(128, 64, (0, 0, 32, 32))
    support[30:32, 28:32] = False
    candidate = source.copy()
    candidate[30:32, 28:32] = 255 - candidate[30:32, 28:32]
    configured = bounded_drift_settings(
        common={"component_opening_px": 0}, local={"max_component_pixels": 4}
    )
    report = measure(source, candidate, support=support, configured=configured)
    assert report.tiles is not None
    # 4 x 2 tiles; tile (0, 0) holds only the sliver and joins tile (1, 0).
    assert report.tiles.groups == 7
    assert "outside_component_pixels" in report.violations
    assert "tile_leak_ratio" not in report.violations


def test_isolated_sliver_tile_is_judged_alone_fail_closed() -> None:
    """ATK-MBS-08: a sliver with no populated neighbour is evaluated on its own pixels."""

    source = scene(128, 64)
    support = np.ones((64, 128), dtype=np.bool_)
    support[0:2, 0:4] = False
    support[:, 64:] = False
    candidate = source.copy()
    candidate[0:2, 0:4] = 255 - candidate[0:2, 0:4]
    report = measure(source, candidate, support=support)
    assert report.verdict == "failed"
    assert {"tile_delta_e_p95", "tile_leak_ratio"} <= set(report.violations)


def test_global_edit_colour_change_passes_structure_and_deletion_fails() -> None:
    """Decision 153b and ATK-CFG-05: colour is exempt globally, lost objects are not."""

    source = scene(seed=11)
    source[66:100, 24:66] = (20, 20, 30)
    warmer = np.clip(source.astype(np.int16) * np.asarray([1.15, 1.0, 0.85]), 0, 255).astype(
        np.uint8
    )
    report = measure(source, warmer, support=None)
    assert report.scope == "global"
    assert report.verdict == "passed", report.violations
    assert report.outside is not None and report.outside.delta_e_mean > 1.5
    assert report.tiles is None and report.band_leak_ratio is None
    removed = warmer.copy()
    removed[60:106, 18:72] = removed[58:59, 18:72]
    failed = measure(source, removed, support=None)
    assert failed.verdict == "failed"
    assert "structural_component_pixels" in failed.violations


def test_protected_region_keeps_strict_limits_in_global_mode() -> None:
    source = scene()
    protected = box_mask(192, 128, (10, 10, 40, 40))
    candidate = source.copy()
    candidate[protected] = np.clip(candidate[protected].astype(np.int16) + 12, 0, 255).astype(
        np.uint8
    )
    report = measure(source, candidate, support=None, protected=(protected,))
    assert "protected_delta_e_mean" in report.violations
    assert report.protected[0].metrics.pixels == 900


def test_flat_images_have_full_edge_agreement() -> None:
    """ATK-CDF-02: two empty edge sets give Dice 1.0 without division by zero."""

    flat = np.full((128, 192, 3), 128, dtype=np.uint8)
    report = measure(flat, flat, support=box_mask(192, 128, (80, 40, 120, 80)))
    assert report.structure is not None
    assert report.structure.source_edge_cells == report.structure.candidate_edge_cells == 0
    assert report.structure.edge_dice == 1.0
    assert report.verdict == "passed"


def test_an_unavailable_metric_makes_an_unchanged_image_unverifiable() -> None:
    """A metric that cannot be computed never counts as passed (fail-closed verdict)."""

    tiny = scene(width=8, height=8, seed=3)
    report = measure(tiny, tiny.copy(), support=box_mask(8, 8, (0, 0, 2, 2)))
    assert report.violations == ()
    assert "structure_unavailable" in report.unavailable
    assert report.verdict == "unverifiable"


# Named residuals (PM triage 5). Each test pins the documented detection limit under the
# test-only threshold set, so a change that silently widens a blind spot fails here.
_LIMIT_SUPPORT = box_mask(192, 128, (130, 40, 180, 100))


def _limit_report(
    source: npt.NDArray[np.uint8],
    candidate: npt.NDArray[np.uint8],
    *,
    support: npt.NDArray[np.bool_] = _LIMIT_SUPPORT,
    configured: BoundedDriftSettings | None = None,
) -> BoundedDriftReport:
    return measure(source, candidate, support=support, configured=configured)


def test_residual_texture_swap_below_the_pixel_tolerance_passes() -> None:
    """ATK-MBS-02 (residual R-MBS-02): a texture swap whose per-pixel amplitude stays
    within ``per_pixel_tolerance`` and whose colour difference stays under the limits
    passes; a swap above the tolerance fails the leak limits."""

    rng = np.random.default_rng(11)
    base = np.full((128, 192, 3), 128, dtype=np.uint8)

    def swap(amplitude: int) -> BoundedDriftReport:
        source, candidate = base.copy(), base.copy()
        noise = rng.integers(-amplitude, amplitude + 1, size=(2, 64, 64, 1))
        source[20:84, 20:84] = 128 + noise[0]
        candidate[20:84, 20:84] = 128 + noise[1]
        return _limit_report(source, candidate)

    hidden = swap(3)
    assert hidden.verdict == "passed"
    assert hidden.outside is not None and hidden.outside.changed_pixels == 0
    caught = swap(20)
    assert caught.verdict == "failed"
    assert {"outside_leak_ratio", "tile_leak_ratio"} <= set(caught.violations)


def test_residual_single_glyph_edit_detection_floor() -> None:
    """ATK-MBS-04 (residual R-MBS-04): a high-contrast stroke edit of 6 or more pixels
    fails the local colour window; one of about 4 pixels stays below every limit."""

    sign = np.full((128, 192, 3), 128, dtype=np.uint8)
    sign[30:70, 20:110] = 230
    sign[40:60, 30:34] = 20
    sign[40:44, 30:44] = 20

    def stroke(height: int, width: int) -> BoundedDriftReport:
        candidate = sign.copy()
        candidate[50 : 50 + height, 30 : 30 + width] = 230
        return _limit_report(sign, candidate)

    hidden = stroke(2, 2)
    assert hidden.verdict == "passed"
    assert hidden.outside is not None and hidden.outside.changed_pixels == 4
    caught = stroke(2, 3)
    assert caught.violations == ("outside_local_delta_e",)
    # The pre-mortem's 18-pixel "STOP" to "STEP" stroke is well above the floor.
    assert "outside_local_delta_e" in stroke(3, 6).violations


def test_residual_thin_line_erasure_below_the_downsample_scale() -> None:
    """ATK-MBS-06 (residual R-MBS-06): a 1 px line erased on a canvas downsampled by 8
    leaves no edge cell and passes; at full resolution the same erasure fails."""

    width, height = 1024, 192
    support = box_mask(width, height, (900, 40, 1000, 140))
    base = np.full((height, width, 3), 128, dtype=np.uint8)
    source = base.copy()
    source[100, 40:800] = 48
    hidden = _limit_report(source, base, support=support)
    assert hidden.structure is not None and hidden.structure.downsample_factor == 8
    assert hidden.structure.source_edge_cells == 0
    assert hidden.verdict == "passed"
    full = bounded_drift_settings(common={"downsample_long_side": 1024})
    caught = _limit_report(source, base, support=support, configured=full)
    assert caught.structure is not None and caught.structure.downsample_factor == 1
    assert {"edge_dice", "structural_component_pixels"} <= set(caught.violations)
    # On the small textured scene (factor 2) a 1 px erasure already fails structure.
    textured = scene(seed=9)
    lined = textured.copy()
    lined[60, 5:120] = 15
    assert "edge_dice" in _limit_report(lined, textured).violations


@settings(max_examples=20, deadline=None)
@given(st.integers(33, 97), st.integers(33, 97), st.integers(0, 2**32 - 1))
def test_odd_canvases_measure_deterministically(width: int, height: int, seed: int) -> None:
    """ATK-NPD-04: odd sizes share one block geometry and repeat bit-for-bit."""

    rng = np.random.default_rng(seed)
    source = scene(width, height, seed=seed % 1000)
    candidate = np.clip(source.astype(np.int16) + rng.integers(-3, 4, source.shape), 0, 255)
    candidate = candidate.astype(np.uint8)
    support = box_mask(width, height, (width // 3, height // 3, width // 2, height // 2))
    first = measure(source, candidate, support=support)
    second = measure(source.copy(), candidate.copy(), support=support.copy())
    assert first == second
    if first.structure is not None:
        assert first.alignment is not None
        factor = first.structure.downsample_factor
        assert first.structure.grid_width == (width - abs(first.alignment.shift_x)) // factor


# Test-only golden digest, generated on Windows 11 (NumPy 2.5.3, Python 3.12.10). The
# Ubuntu CI run of the same test is the cross-platform determinism check (acceptance
# criterion 1); a mismatch there is a finding against residual R-NUM-1, not a flake.
# Regenerated in R3-P attempt 2: report schema bounded-drift-v2 adds the seam tone fields
# and the fixture adds the tone settings (so the thresholds digest changed too).
GOLDEN_REPORT_SHA256 = "ff37c21926a65e1b20f0a0b79296a409d0a35267b76a18f1fdd7e3bb03428106"


def test_report_digest_is_pinned_across_platforms() -> None:
    """ATK-NPD-01: one noisy, shifted, recoloured pair with a protected region and a seam
    reproduces the same report bytes on every platform."""

    source = scene(seed=21)
    rng = np.random.default_rng(21)
    noisy = np.clip(source.astype(np.int16) + rng.integers(-6, 7, source.shape), 0, 255)
    candidate = noisy.astype(np.uint8)
    candidate[90:100, 10:20] = (200, 60, 40)
    candidate = np.roll(candidate, 1, axis=1)
    support = box_mask(192, 128, (80, 40, 120, 80))
    seam_raw = candidate.copy()
    seam_raw[support] = 255 - seam_raw[support]
    report = measure(
        source,
        candidate,
        support=support,
        protected=(box_mask(192, 128, (140, 90, 170, 120)),),
        seam=SeamInput(seam_raw, support),
    )
    assert report.verdict == "failed"
    assert hashlib.sha256(report.model_dump_json().encode()).hexdigest() == GOLDEN_REPORT_SHA256


def test_non_finite_colour_difference_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    """ATK-GEL-03: a NaN metric can only fail, never pass a comparison."""

    source = scene()
    candidate = source.copy()
    candidate[0:4, 0:4] = 255 - candidate[0:4, 0:4]

    def broken(*arrays: npt.NDArray[np.float64]) -> npt.NDArray[np.float64]:
        return np.full(arrays[0].shape, np.nan)

    monkeypatch.setattr(metrics, "ciede2000", broken)
    report = measure(source, candidate, support=box_mask(192, 128, (80, 40, 120, 80)))
    assert "non_finite_metric" in report.violations
    assert report.verdict == "failed"


def test_stop_predicate_interrupts_component_labelling() -> None:
    """ATK-CDF-01: the union-find loop polls the stop callback."""

    mask = np.zeros((64, 64), dtype=np.bool_)
    mask[::2, :] = True
    mask[:, ::8] = True
    calls = {"count": 0}

    def stop_after_first() -> bool:
        calls["count"] += 1
        return calls["count"] > 1

    with pytest.raises(BoundedDriftInterruptedError):
        largest_component(mask, stop_after_first)


@pytest.mark.parametrize("value", [True, None, 1, "no"])
def test_any_non_false_stop_value_interrupts(value: object) -> None:
    image = scene()
    with pytest.raises(BoundedDriftInterruptedError):
        measure_bounded_drift(
            image,
            image,
            support=box_mask(192, 128, (80, 40, 120, 80)),
            global_edit=False,
            protected=(),
            settings=bounded_drift_settings(),
            should_stop=lambda: value,  # type: ignore[arg-type,return-value]
        )


def test_working_memory_budget_refuses_before_allocation() -> None:
    """ATK-NPD-05: a canvas over the budget is refused before any metric runs."""

    configured = bounded_drift_settings(common={"max_working_bytes": 16 * 1024 * 1024})
    image = np.zeros((2048, 2048, 3), dtype=np.uint8)
    with pytest.raises(BoundedDriftBudgetError):
        measure(image, image, support=box_mask(2048, 2048, (0, 0, 8, 8)), configured=configured)


@pytest.mark.parametrize("pattern", ["noise", "checkerboard"])
def test_working_memory_stays_within_the_estimate(pattern: str) -> None:
    """ATK-NPD-05: the measured peak of adversarial inputs is below the estimate."""

    height, width = 512, 768
    rng = np.random.default_rng(5)
    source = rng.integers(0, 256, size=(height, width, 3), dtype=np.uint8)
    if pattern == "noise":
        candidate = rng.integers(0, 256, size=(height, width, 3), dtype=np.uint8)
    else:
        candidate = source.copy()
        checker = (np.indices((height, width)).sum(axis=0) % 2).astype(np.bool_)
        candidate[checker] = 255 - candidate[checker]
    support = box_mask(width, height, (200, 150, 260, 200))
    protected = box_mask(width, height, (10, 10, 60, 60))
    raw = rng.integers(0, 256, size=(height, width, 3), dtype=np.uint8)
    seam = SeamInput(raw_rgb=raw, composite_mask=support)
    configured = bounded_drift_settings(common={"component_opening_px": 0})
    tracemalloc.start()
    try:
        measure(
            source,
            candidate,
            support=support,
            protected=(protected,),
            seam=seam,
            configured=configured,
        )
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    inputs = sum(item.nbytes for item in (source, candidate, support, protected, raw))
    estimate = estimate_working_bytes(width, height, protected_regions=1, seam=True)
    assert peak + inputs <= estimate, (peak, inputs, estimate)


def test_seam_is_zero_for_a_clean_cut_and_flags_a_ghost_outline() -> None:
    """Triage 3: continuity across the composite boundary, compared with the raw."""

    background = scene(seed=5)
    source = background.copy()
    # The old object extends 2 px beyond the reviewed support on every side.
    source[28:92, 58:132] = (20, 20, 20)
    support = box_mask(192, 128, (60, 30, 130, 90))
    # Clean: the editor changed only the support, so the composite equals the raw.
    clean_raw = source.copy()
    clean_raw[support] = (90, 90, 90)
    clean = source.copy()
    clean[support] = clean_raw[support]
    clean_report = measure(source, clean, support=support, seam=SeamInput(clean_raw, support))
    assert clean_report.seam is not None and clean_report.seam.excess_mean == 0.0
    assert clean_report.verdict == "passed", clean_report.violations
    # Ghost: the whole-frame editor removed the object, but the hard cut keeps its 2 px
    # rim outside the support, which draws an outline the raw does not have (N035).
    ghost_raw = background.copy()
    ghost = source.copy()
    ghost[support] = ghost_raw[support]
    ghosted = measure(source, ghost, support=support, seam=SeamInput(ghost_raw, support))
    assert ghosted.seam is not None and ghosted.seam.excess_mean > 2.0
    assert {"seam_excess_mean", "seam_excess_p95"} <= set(ghosted.violations)
    assert ghosted.outside is not None and ghosted.outside.changed_pixels == 0


def test_settings_digest_changes_with_every_threshold() -> None:
    """ATK-GEL-05: any threshold change changes the bound digest."""

    base = bounded_drift_payload()
    digest = BoundedDriftSettings.model_validate(base).thresholds_sha256()
    seen = {digest}
    for section, values in base.items():
        for field, value in values.items():
            changed = bounded_drift_payload(
                **{section: {field: value + 1 if isinstance(value, int) else value / 2}}
            )
            try:
                other = BoundedDriftSettings.model_validate(changed).thresholds_sha256()
            except ValidationError:
                changed = bounded_drift_payload(
                    **{section: {field: value - 1 if isinstance(value, int) else value * 0.9}}
                )
                other = BoundedDriftSettings.model_validate(changed).thresholds_sha256()
            assert other not in seen, (section, field)
            seen.add(other)


@pytest.mark.parametrize(
    ("section", "field", "value"),
    [
        ("local", "max_leak_ratio", 1.0),
        ("local", "min_edge_dice", 0.0),
        ("local", "max_component_fraction", 1.0),
        ("local", "max_delta_e_p95", 100.0),
        ("global_edit", "min_edge_ssim", 0.0),
        ("global_edit", "max_structural_component_fraction", 0.9),
        ("protected", "max_leak_ratio", 1.0),
        ("common", "shift_tolerance_px", 0),
        ("common", "shift_tolerance_px", 9),
        ("common", "edge_threshold", 0.0),
        ("common", "per_pixel_tolerance", 255),
        ("common", "min_tile_outside_pixels", 32 * 32 + 1),
        ("seam", "max_seam_excess_mean", math.nan),
        ("seam", "max_tone_step_delta_e", 30.0),
        ("seam", "max_tone_step_delta_e", 0.0),
        ("seam", "tone_guard_px", 17),
        ("seam", "tone_cell_px", 8),
        ("seam", "min_tone_cell_pixels", 32 * 32 + 1),
    ],
)
def test_vacuous_or_out_of_range_thresholds_are_refused(
    section: str, field: str, value: float
) -> None:
    """ATK-CFG-03: safety ranges refuse thresholds that can never fail."""

    with pytest.raises(ValidationError):
        bounded_drift_settings(**{section: {field: value}})


def test_every_threshold_is_required() -> None:
    """ATK-GEL-02 and ATK-CFG-04: a missing threshold never means pass."""

    for section, values in bounded_drift_payload().items():
        for field in values:
            payload = bounded_drift_payload()
            del payload[section][field]
            with pytest.raises(ValidationError):
                BoundedDriftSettings.model_validate(payload)
        payload = bounded_drift_payload()
        del payload[section]
        with pytest.raises(ValidationError):
            BoundedDriftSettings.model_validate(payload)


def test_report_verdict_must_follow_its_codes() -> None:
    image = scene()
    report = measure(image, image, support=box_mask(192, 128, (80, 40, 120, 80)))
    data = report.model_dump()
    with pytest.raises(ValidationError):
        BoundedDriftReport.model_validate({**data, "violations": ("edge_dice",)})
    with pytest.raises(ValidationError):
        BoundedDriftReport.model_validate({**data, "verdict": "failed"})
    with pytest.raises(ValidationError):
        BoundedDriftReport.model_validate(
            {**data, "unavailable": ("structure_unavailable",), "verdict": "passed"}
        )


def test_inputs_must_share_one_canvas_and_masks_must_be_boolean() -> None:
    image = scene()
    with pytest.raises(ValueError, match="share one canvas"):
        measure(image, image[:, :-1], support=box_mask(192, 128, (0, 0, 4, 4)))
    with pytest.raises(ValueError, match="boolean"):
        wrong_dtype = box_mask(192, 128, (0, 0, 4, 4)).astype(np.uint8)
        measure(image, image, support=wrong_dtype)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="exactly for a local edit"):
        measure_bounded_drift(
            image,
            image,
            support=box_mask(192, 128, (0, 0, 4, 4)),
            global_edit=True,
            protected=(),
            settings=bounded_drift_settings(),
            should_stop=_never,
        )


def test_png_round_trip_of_the_scene_is_lossless() -> None:
    image = scene()
    with io.BytesIO() as buffer:
        Image.fromarray(image, "RGB").save(buffer, format="PNG")
        decoded = np.asarray(Image.open(io.BytesIO(buffer.getvalue())).convert("RGB"))
    assert np.array_equal(decoded, image)
