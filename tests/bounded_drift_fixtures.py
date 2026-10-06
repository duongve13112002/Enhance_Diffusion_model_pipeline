"""Test-only bounded-drift threshold sets and synthetic images (labelled fixtures).

The values are test-only literals chosen for tiny synthetic canvases; profile values
come from the calibration note, never from here.
"""

from __future__ import annotations

import copy
from typing import Any

import numpy as np
import numpy.typing as npt

from image_correction.bounded_drift import BoundedDriftSettings

_PAYLOAD: dict[str, dict[str, Any]] = {
    "common": {
        "per_pixel_tolerance": 8,
        "downsample_long_side": 128,
        "shift_tolerance_px": 2,
        "tile_size_px": 32,
        "min_tile_outside_pixels": 256,
        "boundary_band_px": 4,
        "local_window_px": 7,
        "edge_threshold": 6.0,
        "component_opening_px": 1,
        "max_working_bytes": 512 * 1024 * 1024,
    },
    "local": {
        "max_leak_ratio": 0.02,
        "max_band_leak_ratio": 0.2,
        "max_component_pixels": 40,
        "max_component_fraction": 0.01,
        "min_edge_ssim": 0.8,
        "min_edge_dice": 0.8,
        "max_structural_component_pixels": 200,
        "max_structural_component_fraction": 0.05,
        "max_delta_e_mean": 1.5,
        "max_delta_e_p95": 4.0,
        "max_tile_delta_e_p95": 6.0,
        "max_tile_leak_ratio": 0.1,
        "max_local_delta_e": 8.0,
    },
    "global_edit": {
        "min_edge_ssim": 0.6,
        "min_edge_dice": 0.6,
        "max_structural_component_pixels": 200,
        "max_structural_component_fraction": 0.05,
    },
    "protected": {
        "max_leak_ratio": 0.01,
        "max_component_pixels": 16,
        "max_delta_e_mean": 1.0,
        "max_delta_e_p95": 3.0,
        "max_local_delta_e": 5.0,
    },
    "seam": {
        "seam_band_px": 2,
        "tone_guard_px": 2,
        "tone_cell_px": 32,
        "min_tone_cell_pixels": 16,
        "max_seam_excess_mean": 2.0,
        "max_seam_excess_p95": 8.0,
        "max_tone_step_delta_e": 4.0,
    },
}


def bounded_drift_payload(**overrides: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """A complete threshold mapping; ``overrides`` replace fields per section."""

    payload = copy.deepcopy(_PAYLOAD)
    for section, values in overrides.items():
        payload[section].update(values)
    return payload


def bounded_drift_settings(**overrides: dict[str, Any]) -> BoundedDriftSettings:
    return BoundedDriftSettings.model_validate(bounded_drift_payload(**overrides))


def scene(width: int = 192, height: int = 128, *, seed: int = 7) -> npt.NDArray[np.uint8]:
    """A deterministic textured scene: smooth gradient, shapes and faint texture."""

    rng = np.random.default_rng(seed)
    rows, cols = np.mgrid[0:height, 0:width]
    image = np.stack(
        [
            40 + cols * 150 // max(1, width),
            60 + rows * 120 // max(1, height),
            90 + (cols + rows) * 60 // max(1, width + height),
        ],
        axis=-1,
    ).astype(np.int16)
    for index in range(6):
        top = int(rng.integers(0, max(1, height - 20)))
        left = int(rng.integers(0, max(1, width - 20)))
        size = int(rng.integers(8, 20))
        image[top : top + size, left : left + size] = rng.integers(0, 256, size=3) + index
    image += rng.integers(-2, 3, size=image.shape)
    return np.clip(image, 0, 255).astype(np.uint8)


def box_mask(width: int, height: int, *boxes: tuple[int, int, int, int]) -> npt.NDArray[np.bool_]:
    """Boolean mask with half-open (x0, y0, x1, y1) boxes set."""

    mask = np.zeros((height, width), dtype=np.bool_)
    for x0, y0, x1, y1 in boxes:
        mask[y0:y1, x0:x1] = True
    return mask
