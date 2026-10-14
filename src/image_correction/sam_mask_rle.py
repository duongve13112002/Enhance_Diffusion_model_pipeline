"""Run-length masks of the SAM 3 count dump (R-256; R3-SAM-COUNT-SWEEP, decision 330).

A binary mask is stored as alternating run lengths over its row-major (C order) pixels,
starting with a run of zeros (which may be empty). Overlap between two masks is computed on
the runs, so the offline recount never decodes a mask to pixels.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class RunLengthMask:
    """One binary mask: ``counts`` alternate 0-runs and 1-runs over ``height * width`` pixels."""

    height: int
    width: int
    counts: tuple[int, ...]

    def __post_init__(self) -> None:
        if (
            type(self.height) is not int
            or type(self.width) is not int
            or self.height < 1
            or self.width < 1
        ):
            raise ValueError("a run-length mask needs a positive integer size")
        if not self.counts or any(type(item) is not int for item in self.counts):
            raise ValueError("run lengths must be integers")
        # Only the first (zero) run may be empty; every later run covers at least one pixel.
        if self.counts[0] < 0 or any(item < 1 for item in self.counts[1:]):
            raise ValueError("run lengths must be positive after the first")
        if sum(self.counts) != self.height * self.width:
            raise ValueError("run lengths must cover exactly height * width pixels")

    @property
    def area(self) -> int:
        """The number of set pixels."""

        return sum(self.counts[1::2])

    def to_record(self) -> dict[str, Any]:
        return {"size": [self.height, self.width], "counts": list(self.counts)}

    @classmethod
    def from_record(cls, record: object) -> RunLengthMask:
        if not isinstance(record, dict) or set(record) != {"size", "counts"}:
            raise ValueError("a run-length record holds size and counts")
        size, counts = record["size"], record["counts"]
        if not isinstance(size, list) or len(size) != 2 or not isinstance(counts, list):
            raise ValueError("a run-length record holds a [height, width] size and a count list")
        return cls(height=size[0], width=size[1], counts=tuple(counts))

    def intervals(self) -> list[tuple[int, int]]:
        """The half-open pixel intervals of the set runs, ascending."""

        result: list[tuple[int, int]] = []
        position = 0
        for index, length in enumerate(self.counts):
            if index % 2 == 1:
                result.append((position, position + length))
            position += length
        return result


def encode_runs(values: Iterable[object], height: int, width: int) -> RunLengthMask:
    """Encode a flat row-major sequence of truthy/falsy pixels (reference implementation)."""

    counts: list[int] = []
    current = False
    run = 0
    total = 0
    for value in values:
        pixel = bool(value)
        total += 1
        if pixel == current:
            run += 1
        else:
            counts.append(run)
            current = pixel
            run = 1
    counts.append(run)
    if total != height * width:
        raise ValueError("the pixel sequence does not match the mask size")
    return RunLengthMask(height=height, width=width, counts=tuple(counts))


def encode_array(array: Any) -> RunLengthMask:
    """Encode a 2-D array (numpy or torch CPU tensor) of 0/1 or bool pixels."""

    import numpy as np

    pixels = np.asarray(array)
    if pixels.ndim != 2:
        raise ValueError("a mask array is two-dimensional")
    height, width = pixels.shape
    flat = pixels.astype(bool).reshape(-1)
    if flat.size == 0:
        raise ValueError("a mask array is not empty")
    changes = np.flatnonzero(flat[1:] != flat[:-1]) + 1
    bounds = np.concatenate(([0], changes, [flat.size]))
    counts = [int(length) for length in np.diff(bounds)]
    if flat[0]:
        counts.insert(0, 0)
    return RunLengthMask(height=int(height), width=int(width), counts=tuple(counts))


def decode_runs(mask: RunLengthMask) -> list[int]:
    """The flat row-major 0/1 pixels of ``mask``."""

    pixels: list[int] = []
    for index, length in enumerate(mask.counts):
        pixels.extend([index % 2] * length)
    return pixels


def intersection_area(first: RunLengthMask, second: RunLengthMask) -> int:
    """The number of pixels set in both masks, computed on the runs."""

    if (first.height, first.width) != (second.height, second.width):
        raise ValueError("masks of different sizes cannot overlap")
    left, right = first.intervals(), second.intervals()
    total = 0
    i = j = 0
    while i < len(left) and j < len(right):
        start = max(left[i][0], right[j][0])
        stop = min(left[i][1], right[j][1])
        if stop > start:
            total += stop - start
        if left[i][1] <= right[j][1]:
            i += 1
        else:
            j += 1
    return total


def iou(first: RunLengthMask, second: RunLengthMask) -> float:
    """Intersection over union; ``0.0`` when both masks are empty."""

    inter = intersection_area(first, second)
    union = first.area + second.area - inter
    return inter / union if union > 0 else 0.0


def containment(first: RunLengthMask, second: RunLengthMask) -> float:
    """Intersection over the smaller mask's area; ``0.0`` when either mask is empty."""

    smaller = min(first.area, second.area)
    return intersection_area(first, second) / smaller if smaller > 0 else 0.0


def overlap(metric: str, first: RunLengthMask, second: RunLengthMask) -> float:
    """``iou`` or ``containment`` by name; any other name is refused."""

    if metric == "iou":
        return iou(first, second)
    if metric == "containment":
        return containment(first, second)
    raise ValueError(f"unknown overlap metric {metric!r}")
