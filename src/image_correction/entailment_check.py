"""Entailment abstention (d) for concept retrieval (R3-CONCEPT-RETRIEVAL; decisions 130, 386).

A second reranker pass asks whether the prompt asks for a candidate concept to appear in
the image (the profile's ``entailment_instruction``). Fail-closed invariant: (d) only
vetoes. It scores the admitted candidates among the first ``top_k`` slots of the
accept-eligible order, never reorders them and never admits a candidate the negation
checks (a1)/(a2) refused. A candidate is accepted only on a finite, untruncated score
strictly above the fitted floor; a template marker or special token in the text, a
truncated pair, a non-finite score, a candidate beyond ``top_k`` or a missing score is
``not_run`` and never accepted.

The reranker splices the prompt raw into the model card's template, and the installed
tokenizer reads a special token typed in user text as that token (transformers 5.17.0
``split_special_tokens`` defaults to False), so a prompt holding one could close the user
turn and answer for the model (pre-mortem D1, RC6). Such a prompt is refused for (d).

``restored_only`` candidates are judged on the original prompt only (pre-mortem R5): a wrong
restoration ("bun bo" read as "bùn bò") would otherwise vouch for the candidate it created.
"""

from __future__ import annotations

import math
import unicodedata
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final, Literal, get_args

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictFloat,
    StrictInt,
    StrictStr,
    field_validator,
)

# Protocol-bound: how (d) reads a restored prompt (``rerank_eval.entailment_prompt_scoring``).
EntailmentPromptScoring = Literal["max_of_original_and_restored", "original_only"]
ENTAILMENT_PROMPT_SCORING: Final[tuple[str, ...]] = get_args(EntailmentPromptScoring)
# Safety-bound (pre-mortem R5): origins (d) judges on the original prompt only.
ORIGINAL_ONLY_ORIGINS: Final = frozenset({"restored_only"})
# Artifact-bound: the field tags of the reranker card's pair template (README lines 110-113
# at the pinned revision), matched case-folded after NFKC.
TEMPLATE_FIELDS: Final = ("<instruct>", "<query>", "<document>")
# Protocol-bound: the (d) state of one candidate and the reasons of ``not_run``.
EntailmentStatus = Literal["scored", "not_run"]
SCORED: Final = "scored"
NOT_RUN: Final = "not_run"
REASON_MARKER: Final = "template_marker"
REASON_TRUNCATED: Final = "truncated"
REASON_NON_FINITE: Final = "non_finite"


def _folded(text: str) -> str:
    # Format characters (zero-width joiners, BOM) are dropped first: "<Query>" with a zero
    # width space inside still reads as the field tag to the model.
    kept = "".join(c for c in text if unicodedata.category(c) != "Cf")
    return unicodedata.normalize("NFKC", kept).casefold()


def template_marker(text: str, special_tokens: Collection[str]) -> bool:
    """Whether ``text`` holds a special token of the loaded tokenizer (exactly, as the
    tokenizer matches it, or folded) or a field tag of the pair template."""

    if not isinstance(text, str):
        raise TypeError("text must be a string")
    tokens = [token for token in special_tokens if isinstance(token, str) and token]
    if any(token in text for token in tokens):
        return True
    folded = _folded(text)
    return any(field in folded for field in TEMPLATE_FIELDS) or any(
        _folded(token) in folded for token in tokens
    )


def entailment_slots(
    order: Sequence[str], admitted: Callable[[str], bool], top_k: int
) -> list[str]:
    """The candidates (d) scores: the admitted ones among the first ``top_k`` slots of
    ``order``, in that order. An ineligible candidate still takes its slot, so the
    accepted set is always inside the accept-eligible top ``top_k``."""

    if isinstance(top_k, bool) or not isinstance(top_k, int) or top_k < 1:
        raise ValueError("top_k must be a positive integer")
    return [concept for concept in order[:top_k] if admitted(concept)]


@dataclass(frozen=True, slots=True)
class PairScore:
    """One reranker answer for one (prompt, concept) pair."""

    score: float
    truncated: bool


@dataclass(frozen=True, slots=True)
class CandidateEntailment:
    """The (d) result of one candidate; ``score`` is set only when ``status`` is scored."""

    status: EntailmentStatus
    reason: str | None
    score: float | None
    score_original: float | None
    score_restored: float | None

    def as_json(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "reason": self.reason,
            "score": self.score,
            "score_original": self.score_original,
            "score_restored": self.score_restored,
        }


def not_run(reason: str) -> CandidateEntailment:
    return CandidateEntailment(NOT_RUN, reason, None, None, None)


def _valid(value: float) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
        and 0.0 <= value <= 1.0
    )


def combine(
    origin: str,
    original: PairScore,
    restored: PairScore | None,
    scoring: str,
) -> CandidateEntailment:
    """The (d) result of one candidate from its original-prompt pair and, where the profile
    and the origin allow it, its restored-prompt pair (the higher score counts). Every pair
    that counts must be untruncated and finite, or the candidate is ``not_run``."""

    if scoring not in ENTAILMENT_PROMPT_SCORING:
        raise ValueError(f"unknown entailment prompt scoring {scoring!r}")
    pairs = [original]
    if (
        restored is not None
        and scoring == "max_of_original_and_restored"
        and origin not in ORIGINAL_ONLY_ORIGINS
    ):
        pairs.append(restored)
    if any(pair.truncated for pair in pairs):
        return not_run(REASON_TRUNCATED)
    if not all(_valid(pair.score) for pair in pairs):
        return not_run(REASON_NON_FINITE)
    used_restored = pairs[1].score if len(pairs) > 1 else None
    return CandidateEntailment(
        SCORED, None, max(pair.score for pair in pairs), original.score, used_restored
    )


def accepted(
    slots: Sequence[str], entailments: Mapping[str, CandidateEntailment], floor: float
) -> list[str]:
    """The slot candidates (d) accepts at ``floor``, in slot order: scored, finite and
    strictly above the floor. A candidate without a result is never accepted."""

    if isinstance(floor, bool) or not isinstance(floor, (int, float)) or not math.isfinite(floor):
        raise ValueError("floor must be a finite number")
    kept: list[str] = []
    for concept in slots:
        result = entailments.get(concept)
        if (
            result is not None
            and result.status == SCORED
            and result.score is not None
            and _valid(result.score)
            and result.score > floor
        ):
            kept.append(concept)
    return kept


class FloorFitSettings(BaseModel):
    """``rerank_eval.entailment_floor_fit``: every key required (decision 315)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    # Accepted non-gold candidates the floor may leave on the fit side.
    allowed_false_concepts: StrictInt = Field(ge=0)
    # Protocol-bound upper limit: a score is a probability, so a margin of 1 accepts nothing.
    floor_margin: StrictFloat = Field(ge=0, lt=1)
    min_positive_units: StrictInt = Field(ge=1)
    min_negative_units: StrictInt = Field(ge=1)
    # The query slices reported as messy input (clean = every other slice).
    messy_slices: tuple[StrictStr, ...] = Field(min_length=1)

    @field_validator("floor_margin")
    @classmethod
    def finite_margin(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("floor_margin must be finite")
        return value

    @field_validator("messy_slices")
    @classmethod
    def unique_slices(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(set(value)) != len(value) or any(not item.strip() for item in value):
            raise ValueError("messy_slices must be unique non-empty slice names")
        return value


def fit_floor(
    positives: Sequence[float], negatives: Sequence[float], settings: FloorFitSettings
) -> dict[str, Any]:
    """Fit the (d) floor on fit-side scores: the lowest floor leaving at most
    ``allowed_false_concepts`` negatives strictly above it, plus ``floor_margin``.

    Refused (``status: refused``, no floor) with too few units of either kind, or when the
    floor reaches 1.0, where no score can pass ("weak_separation")."""

    for value in (*positives, *negatives):
        if not _valid(value):
            raise ValueError("fit scores must be finite and within [0, 1]")
    ranked = sorted(negatives, reverse=True)
    allowed = settings.allowed_false_concepts
    base = ranked[allowed] if len(ranked) > allowed else 0.0
    floor = base + settings.floor_margin
    result: dict[str, Any] = {
        "positives": len(positives),
        "negatives": len(negatives),
        "base": base,
        "candidate_floor": floor,
        "max_negative": ranked[0] if ranked else None,
        "positives_above": sum(1 for value in positives if value > floor),
        "negatives_above": sum(1 for value in negatives if value > floor),
    }
    if len(positives) < settings.min_positive_units or len(negatives) < settings.min_negative_units:
        return {**result, "status": "refused", "reason": "too_few_units", "floor": None}
    if not floor < 1.0:
        return {**result, "status": "refused", "reason": "weak_separation", "floor": None}
    return {**result, "status": "fitted", "reason": None, "floor": floor}


__all__ = [
    "ENTAILMENT_PROMPT_SCORING",
    "NOT_RUN",
    "ORIGINAL_ONLY_ORIGINS",
    "SCORED",
    "TEMPLATE_FIELDS",
    "CandidateEntailment",
    "EntailmentPromptScoring",
    "FloorFitSettings",
    "PairScore",
    "accepted",
    "combine",
    "entailment_slots",
    "fit_floor",
    "not_run",
    "template_marker",
]
