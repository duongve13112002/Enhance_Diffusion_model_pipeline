"""Window-stage acceptance profiles and their floor fit (R3-CONCEPT-RETRIEVAL step 20).

An acceptance profile (YAML, schema ``window_acceptance_v1``, every key required) holds one
raw-cosine floor per window stage, bound to the query score identity it was fitted with,
plus the fit record. ``evaluate-windows`` refuses a profile of another identity.

``fit_floor`` is N059 section 8, steps 5 and 7, applied per stage to the fit-side gated rows
of one ``evaluate-windows`` run:

- a negative (no gold) scores ``max_order_cosine``: the highest best-window cosine among the
  concepts the stage ranks (it is falsely accepted at floor ``t`` exactly when this is at
  least ``t``; an empty ranking never is); a positive scores ``gold_cosine``, the best
  cosine of a gold the stage ranks (a gold it does not rank is a miss at every floor);
- ``N95`` is the nearest-rank 95th percentile of the negatives, ``P10`` the 10th of the
  positives, ``gap = P10 - N95``;
- margin rule: when ``gap >= gap_minimum``, ``t = N95 + placement * gap``;
- otherwise weak separation: the lowest candidate (every observed score, plus the value just
  above the highest negative) whose one-sided Clopper-Pearson upper bound on the negatives'
  false-accept rate is at most ``far_upper_bound``; ``not_useful`` when the positives'
  recall at ``t`` is below ``min_recall``;
- stability: a cluster bootstrap (positive clusters and single negatives resampled with
  replacement, seeded) refits ``t``; ``stable`` when its standard deviation is at most
  ``max_bootstrap_sd``.
"""

from __future__ import annotations

import bisect
import functools
import math
import random
import statistics
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, StrictFloat, StrictStr, ValidationError, field_validator

from .metrics import clopper_pearson_upper, nearest_rank

# Protocol-bound identifiers of the profile schema and of the fit procedure.
ACCEPTANCE_SCHEMA = "window_acceptance_v1"
FIT_PROCEDURE = "n059_step5_step7_v1"
# Protocol-bound percentiles of N059 step 5 (the procedure id names them).
NEGATIVE_QUANTILE = 0.95
POSITIVE_QUANTILE = 0.10


class AcceptanceError(ValueError):
    """An acceptance profile or a floor fit was refused."""


class StageFloors(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    dense: StrictFloat
    lexical: StrictFloat
    fused: StrictFloat

    @field_validator("dense", "lexical", "fused")
    @classmethod
    def cosine(cls, value: float) -> float:
        if not math.isfinite(value) or not -1.0 <= value <= 1.0:
            raise ValueError("a floor is a raw cosine from -1 to 1")
        return value


class AcceptanceProfile(BaseModel):
    """Validated window acceptance profile; every key is required (decision 315)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_id: Literal["window_acceptance_v1"]
    query_identity: dict[StrictStr, Any]
    floors: StageFloors
    fit: dict[StrictStr, Any]

    @field_validator("query_identity")
    @classmethod
    def named_identity(cls, value: dict[str, Any]) -> dict[str, Any]:
        if not value:
            raise ValueError("query_identity must name the score identity")
        return value


def load_acceptance_profile(path: Path) -> AcceptanceProfile:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        return AcceptanceProfile.model_validate(data)
    except (OSError, UnicodeDecodeError, yaml.YAMLError, ValidationError) as error:
        raise AcceptanceError(f"{path} is not a valid acceptance profile: {error}") from None


def profile_text(profile: AcceptanceProfile) -> str:
    return str(yaml.safe_dump(profile.model_dump(mode="json"), allow_unicode=True, sort_keys=True))


@dataclass(frozen=True)
class FitSettings:
    """The N059 constants; every value comes from an explicit CLI argument."""

    gap_minimum: float
    placement: float
    far_upper_bound: float
    confidence: float
    min_recall: float
    bootstrap_samples: int
    bootstrap_seed: int
    max_bootstrap_sd: float

    def __post_init__(self) -> None:
        for name in ("gap_minimum", "max_bootstrap_sd"):
            value = getattr(self, name)
            if not math.isfinite(value) or value < 0.0:
                raise AcceptanceError(f"{name} must be a finite number >= 0")
        for name in ("placement", "far_upper_bound", "min_recall"):
            value = getattr(self, name)
            if not math.isfinite(value) or not 0.0 <= value <= 1.0:
                raise AcceptanceError(f"{name} must be a number from 0 to 1")
        if not 0.0 < self.confidence < 1.0:
            raise AcceptanceError("confidence must be strictly between 0 and 1")
        if isinstance(self.bootstrap_samples, bool) or self.bootstrap_samples < 1:
            raise AcceptanceError("bootstrap_samples must be a positive integer")


@dataclass(frozen=True)
class Scored:
    """One fit-side query of one stage: its score and its bootstrap unit."""

    negative: bool
    score: float
    unit: str


def _operating_point(
    negatives: Sequence[float], positives: Sequence[float], settings: FitSettings
) -> tuple[float, str, float, float]:
    """(floor, rule, N95, P10) of one sample; raises when no floor bounds the negatives."""

    n95 = nearest_rank(negatives, NEGATIVE_QUANTILE)
    p10 = nearest_rank(positives, POSITIVE_QUANTILE)
    if n95 is None or p10 is None:
        raise AcceptanceError("a floor fit needs negatives and positives")
    gap = p10 - n95
    if math.isfinite(gap) and gap >= settings.gap_minimum:
        return n95 + settings.placement * gap, "margin", n95, p10
    finite = [value for value in negatives if math.isfinite(value)]
    candidates = {value for value in (*finite, *positives) if math.isfinite(value)}
    if finite:
        candidates.add(math.nextafter(max(finite), math.inf))
    allowed = _allowed_false_accepts(len(negatives), settings.confidence, settings.far_upper_bound)
    if allowed is not None:
        # Negatives at or above the floor are false accepts, so at most ``allowed`` of them
        # remain exactly when the floor is above the (allowed + 1)-th highest negative.
        ordered = sorted(negatives)
        pivot = ordered[len(ordered) - allowed - 1] if allowed < len(ordered) else -math.inf
        ranked = sorted(candidates)
        index = bisect.bisect_right(ranked, pivot)
        if index < len(ranked):
            return ranked[index], "weak_separation", n95, p10
    raise AcceptanceError("too few negatives: no floor bounds the false-accept rate")


@functools.lru_cache(maxsize=256)
def _allowed_false_accepts(negatives: int, confidence: float, bound: float) -> int | None:
    """The most false accepts whose Clopper-Pearson upper bound is within ``bound``, or
    None when even zero is not (the bound grows with the count, so one scan suffices)."""

    allowed = None
    for count in range(negatives + 1):
        if clopper_pearson_upper(count, negatives, confidence) > bound:
            break
        allowed = count
    return allowed


def fit_floor(items: Sequence[Scored], settings: FitSettings) -> dict[str, Any]:
    """The fitted floor of one stage with its statistics (module docstring)."""

    negatives = [item.score for item in items if item.negative]
    positives = [item.score for item in items if not item.negative]
    # -inf is a query the stage cannot accept at any floor; +inf and NaN are no cosine.
    if any(math.isnan(value) or value == math.inf for value in (*negatives, *positives)):
        raise AcceptanceError("a fit score is NaN or +inf")
    floor, rule, n95, p10 = _operating_point(negatives, positives, settings)
    false_accepts = sum(1 for value in negatives if value >= floor)
    recall = sum(1 for value in positives if value >= floor) / len(positives)
    units: dict[bool, dict[str, list[float]]] = {True: {}, False: {}}
    for item in items:
        units[item.negative].setdefault(item.unit, []).append(item.score)
    generator = random.Random(settings.bootstrap_seed)
    negative_units = [units[True][key] for key in sorted(units[True])]
    positive_units = [units[False][key] for key in sorted(units[False])]
    refits: list[float] = []
    refused = 0
    for _ in range(settings.bootstrap_samples):
        sample_negatives = [
            value
            for unit in generator.choices(negative_units, k=len(negative_units))
            for value in unit
        ]
        sample_positives = [
            value
            for unit in generator.choices(positive_units, k=len(positive_units))
            for value in unit
        ]
        try:
            refits.append(_operating_point(sample_negatives, sample_positives, settings)[0])
        except AcceptanceError:
            refused += 1
    deviation = statistics.pstdev(refits) if len(refits) > 1 else None
    return {
        "floor": floor,
        "rule": rule,
        # None: the quantile is a query no floor accepts (no JSON or YAML infinity).
        "n95": n95 if math.isfinite(n95) else None,
        "p10": p10 if math.isfinite(p10) else None,
        "gap": p10 - n95 if math.isfinite(n95) and math.isfinite(p10) else None,
        "negatives": len(negatives),
        "positives": len(positives),
        "false_accepts_at_floor": false_accepts,
        "far_upper_at_floor": clopper_pearson_upper(
            false_accepts, len(negatives), settings.confidence
        ),
        "recall_at_floor": recall,
        "not_useful": rule == "weak_separation" and recall < settings.min_recall,
        "bootstrap": {
            "samples": settings.bootstrap_samples,
            "refused": refused,
            "median": statistics.median(refits) if refits else None,
            "p5": nearest_rank(refits, 0.05),
            "p95": nearest_rank(refits, 0.95),
            "sd": deviation,
            "stable": deviation is not None and deviation <= settings.max_bootstrap_sd,
        },
    }


def fit_items(rows: Sequence[Mapping[str, Any]], stage: str) -> list[Scored]:
    """The fit-side gated rows of one stage as ``Scored`` items."""

    items: list[Scored] = []
    for row in rows:
        if row["stage"] != stage or row["side"] != "fit" or row["uncovered_script"]:
            continue
        if row["gold"]:
            score = row["gold_cosine"]
            unit = f"cluster:{row['cluster']}"
        else:
            score = row["max_order_cosine"]
            unit = f"query:{row['query_id']}"
        # None: nothing the stage ranks can be accepted for this query at any floor.
        score = -math.inf if score is None else score
        if not isinstance(score, int | float) or isinstance(score, bool):
            raise AcceptanceError(f"{row['query_id']}: the run row has no fit score")
        items.append(Scored(not row["gold"], float(score), unit))
    return items


def fit_record(settings: FitSettings) -> dict[str, Any]:
    return {"procedure": FIT_PROCEDURE, **asdict(settings)}


__all__ = [
    "ACCEPTANCE_SCHEMA",
    "FIT_PROCEDURE",
    "AcceptanceError",
    "AcceptanceProfile",
    "FitSettings",
    "Scored",
    "StageFloors",
    "fit_floor",
    "fit_items",
    "fit_record",
    "load_acceptance_profile",
    "profile_text",
]
