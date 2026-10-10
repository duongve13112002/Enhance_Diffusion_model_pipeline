"""Verifier switch report for decision 198 (Qwen self-check versus Claude Haiku).

A pure statistics helper. It reads measurement records, reports the false-pass rate with a
one-sided Clopper-Pearson upper bound and the unverifiable rate, and states the decision-198
verdict. It never reads or changes configuration: moving the verifier to Claude Haiku is a
committed edit of ``verification.*`` and never a runtime fallback.

The record type only defines the input shape. The records themselves come from the
R3-AUTO-MODE false-pass fields (automatic pass decision, user label, unverifiable flag);
this module keeps no ledger of its own.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

# Protocol-bound vocabulary: the user's label values (R-075, R-179) and the two outcomes of
# decision 198. Neither is a deployment choice.
HumanLabel = Literal["usable", "unusable", "cannot_judge"]
SwitchVerdict = Literal["retain_qwen", "switch_to_haiku"]
_HUMAN_LABELS: frozenset[str] = frozenset({"usable", "unusable", "cannot_judge"})


@dataclass(frozen=True, slots=True)
class SwitchCriterion:
    """The user-confirmed acceptance criterion (finite, strict)."""

    confidence: float
    max_upper_bound: float

    def __post_init__(self) -> None:
        for value in (self.confidence, self.max_upper_bound):
            if type(value) is not float or not math.isfinite(value) or not 0.0 < value < 1.0:
                raise ValueError("switch criterion values must be finite floats in (0, 1)")


# Protocol-bound: decision 198 (user-confirmed 2026-10-09): one-sided 95% upper bound <= 5%.
DECISION_198 = SwitchCriterion(confidence=0.95, max_upper_bound=0.05)


@dataclass(frozen=True, slots=True)
class VerifierMeasurementRecord:
    """One R3-E2E prompt (input shape for the R3-AUTO-MODE false-pass fields).

    ``cannot_judge`` is the user's explicit "no verdict" label (R-179): the record is
    excluded from every false-pass count and from every denominator.
    """

    passed: bool
    human_label: HumanLabel | None
    unverifiable: bool

    def __post_init__(self) -> None:
        if type(self.passed) is not bool or type(self.unverifiable) is not bool:
            raise ValueError("measurement flags must be booleans")
        if self.human_label is not None and self.human_label not in _HUMAN_LABELS:
            raise ValueError("human label must be usable, unusable, cannot_judge or absent")
        if self.passed and self.unverifiable:
            # An unverifiable result never passes; a record claiming both is corrupt.
            raise ValueError("an unverifiable candidate cannot be an automatic pass")
        if self.passed and self.human_label is None:
            raise ValueError("an automatic pass needs a human label to be scored")


@dataclass(frozen=True, slots=True)
class SwitchReport:
    """Counts and both false-pass rates; only the per-automatic-pass bound drives the verdict.

    ``auto_passed`` is the per-pass denominator: automatic passes with a usable or unusable
    label. ``prompts_scored`` is the per-prompt denominator: every record not labelled
    ``cannot_judge`` (one record is one prompt).
    """

    total_records: int
    auto_passed: int
    false_passes: int
    point_estimate: float | None
    upper_bound: float
    confidence: float
    max_upper_bound: float
    unverifiable_count: int
    unverifiable_rate: float | None
    cannot_judge_count: int
    prompts_scored: int
    per_prompt_point_estimate: float | None
    per_prompt_upper_bound: float
    verdict: SwitchVerdict
    reason: str


def _binomial_cdf(successes: int, trials: int, probability: float) -> float:
    """P(X <= successes) for X ~ Binomial(trials, probability), 0 < probability < 1."""

    log_p = math.log(probability)
    log_q = math.log1p(-probability)
    total = 0.0
    for index in range(successes + 1):
        log_term = (
            math.lgamma(trials + 1)
            - math.lgamma(index + 1)
            - math.lgamma(trials - index + 1)
            + index * log_p
            + (trials - index) * log_q
        )
        total += math.exp(log_term)
    return min(total, 1.0)


def clopper_pearson_upper(successes: int, trials: int, confidence: float) -> float:
    """One-sided Clopper-Pearson upper bound of a binomial proportion.

    The largest p with P(X <= successes | trials, p) >= 1 - confidence, found by bisection on
    the exact binomial CDF (no external statistics dependency). Zero trials carry no
    information, so the bound is 1.0.
    """

    if type(successes) is not int or type(trials) is not int:
        raise ValueError("successes and trials must be integers")
    if trials < 0 or not 0 <= successes <= max(trials, 0):
        raise ValueError("successes must lie in [0, trials]")
    if not math.isfinite(confidence) or not 0.0 < confidence < 1.0:
        raise ValueError("confidence must be in (0, 1)")
    if trials == 0 or successes == trials:
        return 1.0
    alpha = 1.0 - confidence
    low, high = 0.0, 1.0
    for _ in range(200):
        middle = (low + high) / 2.0
        if _binomial_cdf(successes, trials, middle) > alpha:
            low = middle
        else:
            high = middle
    return high


def switch_report(
    records: Sequence[VerifierMeasurementRecord],
    *,
    criterion: SwitchCriterion,
) -> SwitchReport:
    """Return counts, rates and the decision-198 verdict; never changes configuration.

    The verdict uses the false-pass rate per automatic pass (a result that was not passed
    cannot be a false pass), the conservative reading (PM decision pending user review). The
    report also carries the rate per prompt with its bound; it never changes the verdict.
    ``cannot_judge`` records are excluded from both counts. ``retain_qwen`` needs at least
    one scored pass and an upper bound at or below the criterion; zero scored passes is no
    evidence, so the verdict is the switch.
    """

    if not isinstance(criterion, SwitchCriterion):
        raise TypeError("criterion must be a SwitchCriterion")
    if any(not isinstance(item, VerifierMeasurementRecord) for item in records):
        raise TypeError("records must be VerifierMeasurementRecord values")
    total = len(records)
    judged = [item for item in records if item.human_label != "cannot_judge"]
    passes = [item for item in judged if item.passed]
    false_passes = sum(1 for item in passes if item.human_label == "unusable")
    unverifiable = sum(1 for item in records if item.unverifiable)
    scored = len(passes)
    prompts = len(judged)
    upper = clopper_pearson_upper(false_passes, scored, criterion.confidence)
    prompt_upper = clopper_pearson_upper(false_passes, prompts, criterion.confidence)
    retain = scored > 0 and upper <= criterion.max_upper_bound
    limit = (
        f"limit {criterion.max_upper_bound} at confidence {criterion.confidence} "
        f"(upper bound {upper:.4f})"
    )
    if retain:
        reason = f"upper bound is within the {limit}"
    elif scored == 0:
        reason = "no scored automatic passes: no evidence for the Qwen self-check"
    else:
        reason = f"upper bound exceeds the {limit}"
    return SwitchReport(
        total_records=total,
        auto_passed=scored,
        false_passes=false_passes,
        point_estimate=None if scored == 0 else false_passes / scored,
        upper_bound=upper,
        confidence=criterion.confidence,
        max_upper_bound=criterion.max_upper_bound,
        unverifiable_count=unverifiable,
        unverifiable_rate=None if total == 0 else unverifiable / total,
        cannot_judge_count=total - prompts,
        prompts_scored=prompts,
        per_prompt_point_estimate=None if prompts == 0 else false_passes / prompts,
        per_prompt_upper_bound=prompt_upper,
        verdict="retain_qwen" if retain else "switch_to_haiku",
        reason=reason,
    )
