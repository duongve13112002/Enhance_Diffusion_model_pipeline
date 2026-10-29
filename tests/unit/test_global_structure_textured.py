"""R-028 pixel metrics on a textured scene with the committed placeholder values (documenting).

B1 fix 1, review finding F2: the 11 committed numbers were never measured on real edits. This file
records, on one synthetic textured scene, what they do today. It documents the current separation
and asserts NO target: the verdicts below are observations that a calibration on the round 504
edits is expected to change (then update this table). Until then the metric is a gross-change
guard, and a lost object is caught by the VLM inventory that the pass also needs.
"""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import yaml
from PIL import Image

from image_correction.global_structure_metrics import (
    GlobalStructureParameters,
    GlobalStructureReport,
    measure_global_structure,
)

ROOT = Path(__file__).resolve().parents[2]
SIZE = 256
DISCS = (
    (64, 64, 20, (200, 60, 60)),
    (64, 192, 20, (60, 200, 70)),
    (192, 64, 20, (70, 70, 210)),
    (192, 192, 20, (220, 200, 60)),
)


def committed() -> GlobalStructureParameters:
    raw = yaml.safe_load((ROOT / "configs" / "dev.yaml").read_text(encoding="utf-8"))
    return GlobalStructureParameters(**raw["correction"]["global_structure"])


def background(seed: int = 7) -> np.ndarray:
    """A smooth random colour field: texture without any object."""

    rng = np.random.RandomState(seed)
    planes = []
    for _ in range(3):
        low = rng.randint(70, 180, size=(9, 9)).astype(np.uint8)
        planes.append(
            np.asarray(Image.fromarray(low).resize((SIZE, SIZE), Image.Resampling.BICUBIC))
        )
    return np.stack(planes, axis=-1).astype(np.uint8)


def disc_mask(cy: int, cx: int, radius: int) -> np.ndarray:
    y, x = np.mgrid[0:SIZE, 0:SIZE]
    return (y - cy) ** 2 + (x - cx) ** 2 <= radius**2


def scene(discs: tuple[tuple[int, int, int, tuple[int, int, int]], ...] = DISCS) -> np.ndarray:
    image = background().copy()
    for cy, cx, radius, colour in discs:
        image[disc_mask(cy, cx, radius)] = colour
    return image


def encode(rgb: np.ndarray) -> bytes:
    buffer = io.BytesIO()
    Image.fromarray(rgb, "RGB").save(buffer, "PNG")
    return buffer.getvalue()


def hue_shift(rgb: np.ndarray, degrees: int) -> np.ndarray:
    hsv = np.asarray(Image.fromarray(rgb, "RGB").convert("HSV")).astype(np.int32)
    hsv[..., 0] = (hsv[..., 0] + degrees * 256 // 360) % 256
    return np.asarray(Image.fromarray(hsv.astype(np.uint8), "HSV").convert("RGB"))


def gain(rgb: np.ndarray, factor: float) -> np.ndarray:
    return np.clip(rgb.astype(np.float64) * factor, 0, 255).astype(np.uint8)


def measure(candidate: np.ndarray) -> GlobalStructureReport:
    return measure_global_structure(encode(scene()), encode(candidate), committed())


def lost(index: int, radius: int | None = None) -> np.ndarray:
    """The scene with one disc replaced by the background behind it (an object that vanished)."""

    cy, cx, own, _ = DISCS[index]
    image = scene()
    mask = disc_mask(cy, cx, own if radius is None else radius)
    image[mask] = background()[mask]
    return image


def added(radius: int) -> np.ndarray:
    image = scene()
    image[disc_mask(128, 128, radius)] = (30, 30, 30)
    return image


def summary(report: GlobalStructureReport) -> dict[str, Any]:
    assert report.measurement is not None
    parameters = committed()
    measurement = report.measurement
    return {
        "recall": round(measurement.edge_recall, 3),
        "precision": round(measurement.edge_precision, 3),
        "component": round(measurement.largest_changed_component_fraction, 3),
        "agreement_ok": measurement.edge_agreement_meets(parameters),
        "component_ok": measurement.component_within_bound(parameters),
    }


def edits() -> dict[str, np.ndarray]:
    base = scene()
    return {
        "identical": base,
        "lost disc": lost(0),
        "added disc": added(21),
        "hue +30": hue_shift(base, 30),
        "hue +90": hue_shift(base, 90),
        "hue +180": hue_shift(base, 180),
        "gain 0.7": gain(base, 0.7),
        "gain 0.5": gain(base, 0.5),
        "gain 1.6": gain(base, 1.6),
    }


# Observed 2026-10-29 (Pillow 12.3.0, numpy 2.5.3) with the committed dev.yaml values: whether the
# edge-agreement and the component test pass. An object edit and a pure recolour fail the edge test
# alike, a darkening passes it, and the component bound (0.1) never fires on this scene. This is
# the current behaviour of uncalibrated numbers, NOT a target.
OBSERVED_PASSES = {
    "identical": (True, True),
    "lost disc": (False, True),
    "added disc": (False, True),
    "hue +30": (False, True),
    "hue +90": (False, True),
    "hue +180": (False, True),
    "gain 0.7": (True, True),
    "gain 0.5": (True, True),
    "gain 1.6": (False, True),
}


@pytest.mark.parametrize("name", sorted(OBSERVED_PASSES))
def test_documenting_what_the_committed_values_do_on_a_textured_scene(name: str) -> None:
    report = measure(edits()[name])
    values = summary(report)
    assert (values["agreement_ok"], values["component_ok"]) == OBSERVED_PASSES[name], values


def test_documenting_that_the_committed_values_do_not_separate_recolour_from_object_loss() -> None:
    results = {name: summary(measure(image)) for name, image in edits().items()}
    # Object edits and colour-only edits land on the same side of the edge test, so the pixel part
    # alone cannot say "recolour fine, object lost": calibrate on real edits before the structure
    # mode is selected (F2, B1 fix 1).
    assert not results["lost disc"]["agreement_ok"]
    assert not results["hue +90"]["agreement_ok"]
    assert results["lost disc"]["recall"] < 0.85 and results["hue +90"]["precision"] < 0.6
