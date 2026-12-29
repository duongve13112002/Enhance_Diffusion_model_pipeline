"""Output size of a generation job that names none follows its first sent reference.

R3-GEN-SIZE-REF (decisions 467, 470). When a request names neither ``size`` nor
``aspect_ratio`` and the validated ``generation_pipeline.output_size.policy`` is
``first_reference``, the job takes the ASPECT of the first reference the generator actually
receives (never its literal size) at the profile's ``pixel_budget``. The budget is a hard
ceiling: it is also bounded by the generator's own ``request.max_pixels`` and, while its batch
is measured, by the measured ``request.size``. The pair is rounded to the generator's grid
inside its side bounds, picking the largest pixel count whose relative aspect error is within
``max_aspect_error`` (the least error when the grid cannot reach it, flagged). A backend side
bound that the budget-sized pair would break keeps the aspect and shrinks the pair
(``side_limited``, recording the unconstrained pair). When the two side bounds together make
the aspect unattainable (an aspect beyond ``max_side / min_side``, e.g. 100:1 on 64..1536), the
closest grid pair is still used and the record says so: ``side_limited`` true,
``within_tolerance`` false and ``closest_pair`` true with the measured ``aspect_error``; it is
never a refusal. ``output_size_unfittable`` is raised only when no grid pair fits at all. A
hosted generator takes no ``WxH``: the nearest allowed aspect ratio is chosen and recorded as
approximated.

Everything here is a pure function of the profile block, the generator's bounds and the
oriented size of one reference, so a resumed job re-derives the same record and digest.
Edits are not touched: an edit keeps its source size.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from image_correction.config import GenerationOutputSizeSettings
from image_correction.generation_registry import (
    GeminiGeneratorSettings,
    GeneratorSettings,
    HostedGeneratorSettings,
)

# Protocol-bound wire tokens of the job record and its closed refusal and reason vocabulary.
OUTPUT_SIZE_SCHEMA: Final = "generation-output-size-v1"
OUTPUT_SIZE_UNFITTABLE: Final = "output_size_unfittable"
OUTPUT_SIZE_REFERENCE_UNREADABLE: Final = "output_size_reference_unreadable"
REASON_EXPLICIT: Final = "explicit_request"
REASON_FIXED: Final = "policy_fixed"
REASON_NO_REFERENCE: Final = "no_reference_sent"
REASON_FIRST_REFERENCE: Final = "first_reference"
REASONS: Final = frozenset(
    {REASON_EXPLICIT, REASON_FIXED, REASON_NO_REFERENCE, REASON_FIRST_REFERENCE}
)
SOURCE_USER: Final = "user_reference"
SOURCE_AUTO: Final = "auto_reference"
_SOURCE_KINDS: Final = frozenset({SOURCE_USER, SOURCE_AUTO})
_DOCUMENT_KEYS: Final = frozenset(
    {
        "schema",
        "policy",
        "pixel_budget",
        "max_aspect_error",
        "aspect_clamp",
        "explicit",
        "applied",
        "reason",
        "source",
        "reference_aspect",
        "clamp",
        "fit",
        "approximated",
        "size",
        "aspect_ratio",
        "sha256",
    }
)


class OutputSizeError(ValueError):
    """A size that cannot be fitted or a record that does not bind; carries a closed code."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True, slots=True)
class OutputGeometry:
    """The geometry sent to the generator: a local ``WxH`` size or a hosted aspect ratio."""

    aspect_ratio: str | None
    size: str | None


@dataclass(frozen=True, slots=True)
class SizeBounds:
    """What the generator imposes: grid, side bounds and the effective pixel ceiling."""

    grid: int
    min_side: int
    max_side: int
    pixel_cap: int


@dataclass(frozen=True, slots=True)
class SizeFit:
    """``within_tolerance`` false: the closest reachable pair, with its measured error."""

    width: int
    height: int
    aspect_error: float
    within_tolerance: bool
    side_limited: bool
    unconstrained: tuple[int, int]


@dataclass(frozen=True, slots=True)
class ReferenceDims:
    """One reference as the size rule reads it: its place in its list and its oriented size."""

    kind: str
    ordinal: int
    reference_id: str | None
    sha256: str
    width: int
    height: int
    verified_roster_index: int | None


@dataclass(frozen=True, slots=True)
class OutputSizePlan:
    """``geometry`` is None when the admitted geometry stays; ``document`` is the job record."""

    geometry: OutputGeometry | None
    document: dict[str, Any]


def reduce_aspect(width: int, height: int) -> tuple[int, int]:
    divisor = math.gcd(width, height)
    return width // divisor, height // divisor


def clamp_aspect(
    aspect: tuple[int, int],
    low: tuple[int, int],
    high: tuple[int, int],
) -> tuple[tuple[int, int], bool]:
    """Move ``aspect`` to the nearer clamp bound when it lies outside ``[low, high]``."""

    if aspect[0] * low[1] < low[0] * aspect[1]:
        return low, True
    if aspect[0] * high[1] > high[0] * aspect[1]:
        return high, True
    return aspect, False


def _aspect_error(width: int, height: int, aspect: tuple[int, int]) -> float:
    return abs(width * aspect[1] - height * aspect[0]) / (height * aspect[0])


def _best(
    aspect: tuple[int, int], cap: int, grid: int, low: int, high: int, tolerance: float
) -> tuple[int, int, float] | None:
    """The size choice inside ``[low, high]``: the largest pixel count within ``tolerance``,
    else the least aspect error (more pixels on a tie)."""

    # Sort keys: a larger tuple wins among pairs within tolerance, a smaller one in the fallback.
    within: tuple[tuple[int, float, int], int, int, float] | None = None
    nearest: tuple[tuple[float, int, int], int, int, float] | None = None
    for width in range(low, high + 1, grid):
        height_max = min(high, cap // width // grid * grid)
        if height_max < low:
            break
        ideal = width * aspect[1] / aspect[0]
        # The tallest grid height that can still be within tolerance; the walk below only
        # corrects float rounding at the bound and stops under the lower bound.
        height = min(height_max, int(ideal / (1.0 - tolerance)) // grid * grid)
        floor = ideal / (1.0 + tolerance) - grid
        while (
            height >= low and height >= floor and _aspect_error(width, height, aspect) > tolerance
        ):
            height -= grid
        if height >= low and _aspect_error(width, height, aspect) <= tolerance:
            error = _aspect_error(width, height, aspect)
            key = (width * height, -error, -width)
            if within is None or key > within[0]:
                within = (key, width, height, error)
        base = int(ideal) // grid * grid
        for candidate in (base, base + grid):
            clipped = max(low, min(height_max, candidate))
            error = _aspect_error(width, clipped, aspect)
            order = (error, -(width * clipped), width)
            if nearest is None or order < nearest[0]:
                nearest = (order, width, clipped, error)
    chosen = within if within is not None else nearest
    return None if chosen is None else (chosen[1], chosen[2], chosen[3])


def fit_output_size(
    aspect: tuple[int, int], bounds: SizeBounds, max_aspect_error: float
) -> SizeFit:
    """Fit ``aspect`` into ``bounds``; raise ``output_size_unfittable`` when no grid pair fits."""

    grid, low, high, cap = bounds.grid, bounds.min_side, bounds.max_side, bounds.pixel_cap
    if (
        min(aspect) < 1
        or grid < 1
        or low < grid
        or low % grid
        or high % grid
        or low > high
        or not 0.0 < max_aspect_error < 1.0
    ):
        raise OutputSizeError(OUTPUT_SIZE_UNFITTABLE)
    fitted = _best(aspect, cap, grid, low, high, max_aspect_error)
    if fitted is None:
        raise OutputSizeError(OUTPUT_SIZE_UNFITTABLE)
    width, height, error = fitted
    # The size the budget alone would give, to say whether a backend side bound changed it.
    free = _best(aspect, cap, grid, grid, cap // grid * grid, max_aspect_error)
    assert free is not None
    side_limited = not (low <= free[0] <= high and low <= free[1] <= high)
    return SizeFit(
        width=width,
        height=height,
        aspect_error=error,
        within_tolerance=error <= max_aspect_error,
        side_limited=side_limited,
        unconstrained=(free[0], free[1]),
    )


def nearest_aspect_ratio(aspect: tuple[int, int], allowed: Sequence[str]) -> str:
    """The allowed ``W:H`` closest to ``aspect`` in log ratio (the first of equals)."""

    target = math.log(aspect[0] / aspect[1])
    best: tuple[float, int] | None = None
    for index, value in enumerate(allowed):
        width, height = (int(term) for term in value.split(":"))
        distance = abs(math.log(width / height) - target)
        if best is None or distance < best[0]:
            best = (distance, index)
    if best is None:
        raise OutputSizeError(OUTPUT_SIZE_UNFITTABLE)
    return allowed[best[1]]


def select_first_reference(
    user: Sequence[ReferenceDims], sent: Sequence[ReferenceDims]
) -> ReferenceDims | None:
    """The reference that decides the size: the first user reference in the user's order,
    else the first auto reference of the final send plan; None for a text-only job."""

    if user:
        return user[0]
    return sent[0] if sent else None


def generator_bounds(generator: GeneratorSettings, pixel_budget: int) -> SizeBounds:
    """The grid, side bounds and effective pixel ceiling of a local generator."""

    client = generator.client
    if client is None:
        raise OutputSizeError(OUTPUT_SIZE_UNFITTABLE)
    request = client.request
    cap = min(pixel_budget, request.max_pixels)
    batch = generator.batch
    if batch is not None and batch.status == "measured":
        measured_width, measured_height = (int(value) for value in request.size.split("x"))
        cap = min(cap, measured_width * measured_height)
    return SizeBounds(request.geometry_divisor(), request.min_side, request.max_side, cap)


def _digest(body: Mapping[str, Any]) -> str:
    text = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(text.encode("ascii")).hexdigest()


def _pair(value: tuple[int, int]) -> str:
    return f"{value[0]}:{value[1]}"


def plan_output_size(
    *,
    settings: GenerationOutputSizeSettings,
    generator: GeneratorSettings | HostedGeneratorSettings,
    explicit: bool,
    first: ReferenceDims | None,
) -> OutputSizePlan:
    """Decide the job's output geometry and build its record (``geometry`` None: unchanged)."""

    clamp = settings.aspect_clamp
    body: dict[str, Any] = {
        "schema": OUTPUT_SIZE_SCHEMA,
        "policy": settings.policy,
        "pixel_budget": settings.pixel_budget,
        "max_aspect_error": settings.max_aspect_error,
        "aspect_clamp": {"enabled": clamp.enabled, "min": clamp.min, "max": clamp.max},
        "explicit": explicit,
        "applied": False,
        "reason": REASON_FIRST_REFERENCE,
        "source": None,
        "reference_aspect": None,
        "clamp": None,
        "fit": None,
        "approximated": None,
        "size": None,
        "aspect_ratio": None,
    }
    if explicit:
        body["reason"] = REASON_EXPLICIT
    elif settings.policy == "fixed":
        body["reason"] = REASON_FIXED
    elif first is None:
        body["reason"] = REASON_NO_REFERENCE
    if body["reason"] != REASON_FIRST_REFERENCE:
        return OutputSizePlan(None, {**body, "sha256": _digest(body)})
    assert first is not None
    body["source"] = {
        "kind": first.kind,
        "ordinal": first.ordinal,
        "reference_asset_id": first.reference_id,
        "original_sha256": first.sha256,
        "width": first.width,
        "height": first.height,
        "verified_roster_index": first.verified_roster_index,
    }
    aspect = reduce_aspect(first.width, first.height)
    body["reference_aspect"] = _pair(aspect)
    if clamp.enabled:
        low, high = clamp.bounds()
        clamped, applied = clamp_aspect(aspect, low, high)
        body["clamp"] = {
            "applied": applied,
            "original_aspect": _pair(aspect),
            "clamped_aspect": _pair(clamped),
        }
        aspect = clamped
    body["applied"] = True
    if isinstance(generator, HostedGeneratorSettings):
        chosen = nearest_aspect_ratio(
            aspect,
            generator.allowed_aspect_ratios
            if isinstance(generator, GeminiGeneratorSettings)
            else tuple(generator.output_geometry.aspect_sizes),
        )
        if chosen != _pair(aspect):
            body["approximated"] = {"requested": _pair(aspect), "chosen": chosen}
        body["aspect_ratio"] = chosen
        geometry = OutputGeometry(aspect_ratio=chosen, size=None)
    else:
        bounds = generator_bounds(generator, settings.pixel_budget)
        fit = fit_output_size(aspect, bounds, settings.max_aspect_error)
        body["fit"] = {
            "grid": bounds.grid,
            "min_side": bounds.min_side,
            "max_side": bounds.max_side,
            "pixel_cap": bounds.pixel_cap,
            "width": fit.width,
            "height": fit.height,
            "aspect_error": fit.aspect_error,
            "within_tolerance": fit.within_tolerance,
            "side_limited": fit.side_limited,
            "closest_pair": not fit.within_tolerance,
            "unconstrained_size": f"{fit.unconstrained[0]}x{fit.unconstrained[1]}",
        }
        body["size"] = f"{fit.width}x{fit.height}"
        geometry = OutputGeometry(aspect_ratio=None, size=body["size"])
    return OutputSizePlan(geometry, {**body, "sha256": _digest(body)})


def output_size_problem(document: object) -> str | None:
    """Why a recorded ``output_size`` does not bind (None when it does)."""

    if not isinstance(document, Mapping) or set(document) != _DOCUMENT_KEYS:
        return "keys"
    body = {key: value for key, value in document.items() if key != "sha256"}
    if document["schema"] != OUTPUT_SIZE_SCHEMA or document["reason"] not in REASONS:
        return "schema_or_reason"
    if document["sha256"] != _digest(body):
        return "digest"
    applied = document["applied"]
    if applied is not (document["reason"] == REASON_FIRST_REFERENCE):
        return "applied"
    source = document["source"]
    if applied and (not isinstance(source, Mapping) or source.get("kind") not in _SOURCE_KINDS):
        return "source"
    if applied and (document["size"] is None) == (document["aspect_ratio"] is None):
        return "geometry"
    if not applied and (source is not None or document["size"] is not None):
        return "geometry"
    return None


def _fit_problem(document: Mapping[str, Any], aspect: tuple[int, int], tolerance: float) -> str:
    """Recompute the fit from the bounds the record states; '' when it reproduces."""

    fit, size = document["fit"], document["size"]
    if not isinstance(fit, Mapping):
        return "fit_missing"
    bounds = SizeBounds(fit["grid"], fit["min_side"], fit["max_side"], fit["pixel_cap"])
    try:
        again = fit_output_size(aspect, bounds, tolerance)
    except OutputSizeError:
        return "fit_unfittable"
    expected = {
        "grid": bounds.grid,
        "min_side": bounds.min_side,
        "max_side": bounds.max_side,
        "pixel_cap": bounds.pixel_cap,
        "width": again.width,
        "height": again.height,
        "aspect_error": again.aspect_error,
        "within_tolerance": again.within_tolerance,
        "side_limited": again.side_limited,
        "closest_pair": not again.within_tolerance,
        "unconstrained_size": f"{again.unconstrained[0]}x{again.unconstrained[1]}",
    }
    if dict(fit) != expected or size != f"{again.width}x{again.height}":
        return "fit_differs"
    return ""


def output_size_profile_problem(
    document: Mapping[str, Any], settings: GenerationOutputSizeSettings
) -> str | None:
    """Why a structurally valid record is not what the bound profile block yields.

    The four settings must equal the profile's, and an applied record must reproduce from its
    own source size: the reduced (and, when enabled, clamped) aspect, the fit inside the
    bounds it states (never above ``pixel_budget``) and, for a hosted generator, the recorded
    request and choice. Generator bounds and allowed ratios are not in the profile block, so
    they are taken from the record."""

    clamp = settings.aspect_clamp
    stated = {
        "policy": settings.policy,
        "pixel_budget": settings.pixel_budget,
        "max_aspect_error": settings.max_aspect_error,
        "aspect_clamp": {"enabled": clamp.enabled, "min": clamp.min, "max": clamp.max},
    }
    for key, value in stated.items():
        if document[key] != value or type(document[key]) is not type(value):
            return f"profile_mismatch_{key}"
    if not document["applied"]:
        return None
    try:
        source = document["source"]
        aspect = reduce_aspect(source["width"], source["height"])
        if document["reference_aspect"] != _pair(aspect):
            return "reference_aspect_differs"
        expected_clamp = None
        if clamp.enabled:
            clamped, applied = clamp_aspect(aspect, *clamp.bounds())
            expected_clamp = {
                "applied": applied,
                "original_aspect": _pair(aspect),
                "clamped_aspect": _pair(clamped),
            }
            aspect = clamped
        if document["clamp"] != expected_clamp:
            return "clamp_differs"
        if document["aspect_ratio"] is not None:
            same = document["aspect_ratio"] == _pair(aspect) and document["approximated"] is None
            moved = document["approximated"] == {
                "requested": _pair(aspect),
                "chosen": document["aspect_ratio"],
            }
            return None if document["fit"] is None and (same or moved) else "hosted_differs"
        if document["fit"] is not None and document["fit"]["pixel_cap"] > settings.pixel_budget:
            return "fit_above_budget"
        return _fit_problem(document, aspect, settings.max_aspect_error) or None
    except (KeyError, TypeError, ValueError, ZeroDivisionError):
        return "record_malformed"


def geometry_matches(document: Mapping[str, Any], geometry: OutputGeometry | None) -> bool:
    """Whether the geometry about to be sent is the one the record names."""

    if not document["applied"]:
        return geometry is None
    return (
        geometry is not None
        and geometry.size == document["size"]
        and geometry.aspect_ratio == document["aspect_ratio"]
    )


__all__ = [
    "OUTPUT_SIZE_REFERENCE_UNREADABLE",
    "OUTPUT_SIZE_SCHEMA",
    "OUTPUT_SIZE_UNFITTABLE",
    "OutputGeometry",
    "OutputSizeError",
    "OutputSizePlan",
    "ReferenceDims",
    "SizeBounds",
    "SizeFit",
    "clamp_aspect",
    "fit_output_size",
    "generator_bounds",
    "geometry_matches",
    "nearest_aspect_ratio",
    "output_size_problem",
    "output_size_profile_problem",
    "plan_output_size",
    "reduce_aspect",
    "select_first_reference",
]
