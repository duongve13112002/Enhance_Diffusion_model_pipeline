"""Fusion and the recognise-then-decide abstention rule (R3-CONCEPT-RETRIEVAL).

``rrf_fuse`` is the ``rrf_v1`` fusion (Cormack, Clarke and Buettcher, SIGIR 2009:
``sum_c w_c / (k + rank_c)``). It only orders candidates for the reranker; no fused score
ever admits a concept.

Fail-closed allowlist invariant of ``decide_concepts``: a concept is accepted only when a
word window (not vetoed) shows all of the following:

1. every candidate of the window carries a reranker probability;
2. the window's top candidate has probability >= ``min_rerank_probability``;
3. its raw dense cosine is present and >= ``min_dense_cosine``;
4. it leads the runner-up of the same window strictly and by >= ``min_rerank_margin``. The
   runner-up is the second reranked candidate, including candidates below the cosine floor;
   with a single reranked candidate it is 0.0;
5. no longer word window that contains it claims another concept (containing-window veto:
   "áo dài tứ thân" never yields ``ao_dai`` from its "áo dài" sub-window). A window claims
   its reranker top when that reaches ``min_rerank_probability``, together with every
   candidate within ``min_rerank_margin`` of it, whatever the cosine gate says; a longer
   span that the reranker reads as another concept is evidence against the shorter one.
6. the window is not flagged (an ambiguous unaccented-cue window, ``concept_mentions`` rule 6,
   or a window of an unverifiable script, rule 3), or its ``negation_check`` is ``passed``.
   A flagged window only adds candidates until its check passes: it never claims, so it
   vetoes nothing. ``window_evidence`` binds the check to both flags of the mention window,
   so a flagged window cannot be marked ``not_required``, whatever its kind.

The whole-prompt window is a fallback. It is read only when no word window produced a hit and
none claims any concept (an accepted flagged window is a hit, an unaccepted one is not), and
then under rules 1-4 and 6. A reranker failure, more accepted concepts than
``max_concepts_per_prompt``, or no accepted window gives ``no_concept`` with one reason.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Final, Literal, get_args

from image_correction.concept_mentions import MentionWindow

# Protocol-bound reason codes of the decision stage, in the priority order used when
# nothing is accepted.
RERANKER_UNAVAILABLE: Final = "reranker_unavailable"
CONCEPT_LIMIT_EXCEEDED: Final = "concept_limit_exceeded"
NEGATION_CHECK_NOT_PASSED: Final = "negation_check_not_passed"
COMPETING_CONCEPT_MARGIN_TOO_LOW: Final = "competing_concept_margin_too_low"
CONTAINED_MENTION_VETOED: Final = "contained_mention_vetoed"
DENSE_COSINE_BELOW_FLOOR: Final = "dense_cosine_below_floor"
RERANK_PROBABILITY_BELOW_FLOOR: Final = "rerank_probability_below_floor"
SCORE_MISSING: Final = "score_missing"
NO_CANDIDATES: Final = "no_candidates"
NO_MENTIONS: Final = "no_mentions"
_REASON_PRIORITY: Final = (
    NEGATION_CHECK_NOT_PASSED,
    COMPETING_CONCEPT_MARGIN_TOO_LOW,
    CONTAINED_MENTION_VETOED,
    DENSE_COSINE_BELOW_FLOOR,
    RERANK_PROBABILITY_BELOW_FLOOR,
    SCORE_MISSING,
    NO_CANDIDATES,
)
_SHA256: Final = re.compile(r"[0-9a-f]{64}")
# Protocol-bound negation-check states of one window (rule 6): ``not_required`` for a plain
# window; an ambiguous window is ``not_run`` until a check reports ``passed`` or ``failed``.
NegationCheck = Literal["not_required", "not_run", "passed", "failed"]
NEGATION_CHECKS: Final = get_args(NegationCheck)


def rrf_fuse(
    rankings: Mapping[str, Sequence[str]], *, k: int, channel_weights: Mapping[str, float]
) -> tuple[tuple[str, float], ...]:
    """Records by weighted reciprocal-rank score, highest first; ties by record id.

    ``rankings`` maps a channel name to its record ids, best first (rank 1). A channel may be
    empty. Channels are summed in name order, so the result does not depend on mapping order.
    """

    if isinstance(k, bool) or not isinstance(k, int) or k < 1:
        raise ValueError("rrf k must be a positive integer")
    if set(rankings) != set(channel_weights):
        raise ValueError("rrf channel weights must name exactly the ranked channels")
    for channel, weight in channel_weights.items():
        if not isinstance(weight, int | float) or not math.isfinite(weight) or weight <= 0.0:
            raise ValueError(f"rrf weight of channel {channel} must be finite and positive")
    scores: dict[str, float] = {}
    for channel in sorted(rankings):
        ranking = list(rankings[channel])
        if len(set(ranking)) != len(ranking):
            raise ValueError(f"rrf channel {channel} ranks a record twice")
        weight = float(channel_weights[channel])
        for rank, record_id in enumerate(ranking, start=1):
            scores[record_id] = scores.get(record_id, 0.0) + weight / (k + rank)
    return tuple(sorted(scores.items(), key=lambda item: (-item[1], item[0])))


@dataclass(frozen=True)
class AbstentionPolicy:
    """Profile thresholds; bounds below are the mathematical domains, not clamps."""

    min_dense_cosine: float
    min_rerank_probability: float
    min_rerank_margin: float
    max_concepts_per_prompt: int

    def __post_init__(self) -> None:
        _finite_in("min_dense_cosine", self.min_dense_cosine, -1.0, 1.0)
        _finite_in("min_rerank_probability", self.min_rerank_probability, 0.0, 1.0)
        _finite_in("min_rerank_margin", self.min_rerank_margin, 0.0, 1.0)
        limit = self.max_concepts_per_prompt
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            raise ValueError("max_concepts_per_prompt must be a positive integer")


def _finite_in(name: str, value: object, low: float, high: float) -> None:
    if (
        isinstance(value, bool)
        or not isinstance(value, int | float)
        or not math.isfinite(value)
        or not low <= value <= high
    ):
        raise ValueError(f"{name} must be finite, from {low} to {high}")


@dataclass(frozen=True)
class ScoredCandidate:
    concept_id: str
    raw_cosine: float | None
    rerank_probability: float | None

    def __post_init__(self) -> None:
        if not isinstance(self.concept_id, str) or not self.concept_id:
            raise ValueError("candidate concept id must be a non-empty string")
        if self.raw_cosine is not None:
            _finite_in("raw_cosine", self.raw_cosine, -1.0, 1.0)
        if self.rerank_probability is not None:
            _finite_in("rerank_probability", self.rerank_probability, 0.0, 1.0)


@dataclass(frozen=True)
class WindowEvidence:
    """The reranked candidates of one mention window (``kind`` from ``concept_mentions``)."""

    start: int
    end: int
    kind: Literal["words", "characters", "whole"]
    candidates: tuple[ScoredCandidate, ...]
    negation_check: NegationCheck

    def __post_init__(self) -> None:
        if not 0 <= self.start < self.end:
            raise ValueError("window span must be non-empty and non-negative")
        if self.kind not in ("words", "characters", "whole"):
            raise ValueError("window kind is unknown")
        if self.negation_check not in NEGATION_CHECKS:
            raise ValueError("window negation check is unknown")
        ids = [candidate.concept_id for candidate in self.candidates]
        if len(set(ids)) != len(ids):
            raise ValueError("a window lists one concept once")

    @property
    def ambiguous(self) -> bool:
        return self.negation_check != "not_required"


def window_evidence(
    window: MentionWindow,
    candidates: Sequence[ScoredCandidate],
    *,
    negation_check: Literal["not_run", "passed", "failed"] | None,
) -> WindowEvidence:
    """Evidence of one mention window; the check state follows both window flags.

    A plain window takes no check (None). A window flagged ``negation_ambiguous`` (rule 6) or
    ``negation_unverifiable`` (rule 3), of any kind, must name its check state: no check
    exists for an unverifiable script today, so it stays ``not_run`` and never accepts.
    """

    if not isinstance(window, MentionWindow):
        raise TypeError("window must be a MentionWindow")
    if window.negation_ambiguous or window.negation_unverifiable:
        if negation_check not in ("not_run", "passed", "failed"):
            raise ValueError("a flagged window needs a negation check state")
        state: NegationCheck = negation_check
    elif negation_check is not None:
        raise ValueError("a plain window takes no negation check")
    else:
        state = "not_required"
    return WindowEvidence(window.start, window.end, window.kind, tuple(candidates), state)


@dataclass(frozen=True)
class AcceptedConcept:
    concept_id: str
    rerank_probability: float
    raw_cosine: float
    margin: float
    start: int
    end: int
    window_count: int


@dataclass(frozen=True)
class VetoedMention:
    concept_id: str
    start: int
    end: int
    reason: str


@dataclass(frozen=True)
class ConceptDecision:
    accepted: tuple[AcceptedConcept, ...]
    no_concept_reason: str | None
    vetoed: tuple[VetoedMention, ...]


@dataclass(frozen=True)
class _Status:
    accepted: ScoredCandidate | None
    margin: float
    claimed: frozenset[str]
    reason: str | None


def _status(window: WindowEvidence, policy: AbstentionPolicy) -> _Status:
    candidates = window.candidates
    if not candidates:
        return _Status(None, 0.0, frozenset(), NO_CANDIDATES)
    if any(candidate.rerank_probability is None for candidate in candidates):
        return _Status(None, 0.0, frozenset(), SCORE_MISSING)
    ranked = sorted(
        candidates, key=lambda item: (-(item.rerank_probability or 0.0), item.concept_id)
    )
    top = ranked[0]
    probability = top.rerank_probability or 0.0
    runner_up = (ranked[1].rerank_probability or 0.0) if len(ranked) > 1 else 0.0
    margin = probability - runner_up
    if probability < policy.min_rerank_probability:
        return _Status(None, margin, frozenset(), RERANK_PROBABILITY_BELOW_FLOOR)
    claimed = frozenset(
        item.concept_id
        for item in ranked
        if probability - (item.rerank_probability or 0.0) < policy.min_rerank_margin
        or item.rerank_probability == probability
    )
    if top.raw_cosine is None:
        return _Status(None, margin, claimed, SCORE_MISSING)
    if top.raw_cosine < policy.min_dense_cosine:
        return _Status(None, margin, claimed, DENSE_COSINE_BELOW_FLOOR)
    if margin <= 0.0 or margin < policy.min_rerank_margin:
        return _Status(None, margin, claimed, COMPETING_CONCEPT_MARGIN_TOO_LOW)
    return _Status(top, margin, claimed, None)


def _contains(outer: WindowEvidence, inner: WindowEvidence) -> bool:
    return (
        outer.start <= inner.start
        and inner.end <= outer.end
        and (outer.start, outer.end) != (inner.start, inner.end)
    )


def _evidence_key(
    window: WindowEvidence, candidate: ScoredCandidate, margin: float
) -> tuple[float, float, float, int, int]:
    # Best evidence of a repeated concept: probability, cosine, margin, then earliest span.
    return (
        -(candidate.rerank_probability or 0.0),
        -(candidate.raw_cosine or 0.0),
        -margin,
        window.start,
        window.end,
    )


def decide_concepts(
    windows: Sequence[WindowEvidence], policy: AbstentionPolicy, *, reranker_available: bool
) -> ConceptDecision:
    """Apply the module invariant to every window of one prompt."""

    if not isinstance(policy, AbstentionPolicy):
        raise TypeError("policy must be an AbstentionPolicy")
    if not reranker_available:
        return ConceptDecision((), RERANKER_UNAVAILABLE, ())
    if not windows:
        return ConceptDecision((), NO_MENTIONS, ())
    words = [window for window in windows if window.kind != "whole"]
    statuses = {id(window): _status(window, policy) for window in windows}
    reasons: set[str] = set()
    vetoed: list[VetoedMention] = []
    hits: list[tuple[WindowEvidence, ScoredCandidate, float]] = []
    for window in words:
        status = statuses[id(window)]
        if status.accepted is None:
            reasons.add(status.reason or NO_CANDIDATES)
            continue
        if window.ambiguous and window.negation_check != "passed":
            reasons.add(NEGATION_CHECK_NOT_PASSED)
            continue
        concept = status.accepted.concept_id
        vetoing = any(
            _contains(outer, window)
            and not outer.ambiguous
            and statuses[id(outer)].claimed - {concept}
            for outer in words
        )
        if vetoing:
            vetoed.append(
                VetoedMention(concept, window.start, window.end, CONTAINED_MENTION_VETOED)
            )
            reasons.add(CONTAINED_MENTION_VETOED)
            continue
        hits.append((window, status.accepted, status.margin))
    if not hits and not any(
        statuses[id(window)].claimed for window in words if not window.ambiguous
    ):
        for window in windows:
            if window.kind != "whole":
                continue
            status = statuses[id(window)]
            if status.accepted is None:
                reasons.add(status.reason or NO_CANDIDATES)
            elif window.ambiguous and window.negation_check != "passed":
                reasons.add(NEGATION_CHECK_NOT_PASSED)
            else:
                hits.append((window, status.accepted, status.margin))
    best: dict[str, tuple[WindowEvidence, ScoredCandidate, float]] = {}
    counts: dict[str, int] = {}
    for window, candidate, margin in hits:
        concept = candidate.concept_id
        counts[concept] = counts.get(concept, 0) + 1
        current = best.get(concept)
        if current is None or _evidence_key(window, candidate, margin) < _evidence_key(*current):
            best[concept] = (window, candidate, margin)
    accepted = tuple(
        sorted(
            (
                AcceptedConcept(
                    concept_id=concept,
                    rerank_probability=candidate.rerank_probability or 0.0,
                    raw_cosine=candidate.raw_cosine or 0.0,
                    margin=margin,
                    start=window.start,
                    end=window.end,
                    window_count=counts[concept],
                )
                for concept, (window, candidate, margin) in best.items()
            ),
            key=lambda item: (item.start, item.end, item.concept_id),
        )
    )
    vetoes = tuple(sorted(set(vetoed), key=lambda item: (item.start, item.end, item.concept_id)))
    if len(accepted) > policy.max_concepts_per_prompt:
        return ConceptDecision((), CONCEPT_LIMIT_EXCEEDED, vetoes)
    if accepted:
        return ConceptDecision(accepted, None, vetoes)
    reason = next((code for code in _REASON_PRIORITY if code in reasons), NO_CANDIDATES)
    return ConceptDecision((), reason, vetoes)


@dataclass(frozen=True)
class ScoreIdentity:
    """Everything that changes a dense vector; the vector cache and thresholds bind to it."""

    family: str
    model: str
    revision: str
    dimensions: int
    input_kind: str
    instruction_sha256: str
    text_form: str
    # Numerics: the same text gives different vector bytes under another precision,
    # TF32 setting, truncation length or device kind.
    dtype: str
    allow_tf32: bool
    max_length_tokens: int
    device_kind: str

    def __post_init__(self) -> None:
        for name in ("family", "model", "revision", "input_kind", "text_form", "dtype"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value:
                raise ValueError(f"score identity {name} must be a non-empty string")
        if self.device_kind not in ("cpu", "cuda"):
            raise ValueError("score identity device_kind must be 'cpu' or 'cuda'")
        if not isinstance(self.allow_tf32, bool):
            raise ValueError("score identity allow_tf32 must be a bool")
        for name in ("dimensions", "max_length_tokens"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"score identity {name} must be a positive integer")
        if not isinstance(self.instruction_sha256, str) or not _SHA256.fullmatch(
            self.instruction_sha256
        ):
            raise ValueError("score identity instruction_sha256 must be a SHA-256 hex digest")


def score_identity_digest(identity: ScoreIdentity) -> str:
    """SHA-256 of the canonical JSON of every identity field."""

    if not isinstance(identity, ScoreIdentity):
        raise TypeError("identity must be a ScoreIdentity")
    canonical = json.dumps(asdict(identity), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def vector_cache_path(root: Path, identity: ScoreIdentity, text: str) -> Path:
    """``<root>/<score identity digest>/<sha256 of the UTF-8 text>.bin``."""

    if not isinstance(text, str):
        raise TypeError("text must be a string")
    text_digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    return root / score_identity_digest(identity) / f"{text_digest}.bin"


__all__ = [
    "COMPETING_CONCEPT_MARGIN_TOO_LOW",
    "CONCEPT_LIMIT_EXCEEDED",
    "CONTAINED_MENTION_VETOED",
    "DENSE_COSINE_BELOW_FLOOR",
    "NEGATION_CHECKS",
    "NEGATION_CHECK_NOT_PASSED",
    "NO_CANDIDATES",
    "NO_MENTIONS",
    "RERANKER_UNAVAILABLE",
    "RERANK_PROBABILITY_BELOW_FLOOR",
    "SCORE_MISSING",
    "AbstentionPolicy",
    "AcceptedConcept",
    "ConceptDecision",
    "NegationCheck",
    "ScoreIdentity",
    "ScoredCandidate",
    "VetoedMention",
    "WindowEvidence",
    "decide_concepts",
    "rrf_fuse",
    "score_identity_digest",
    "vector_cache_path",
    "window_evidence",
]
