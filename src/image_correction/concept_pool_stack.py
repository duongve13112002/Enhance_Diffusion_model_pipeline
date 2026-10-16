"""Pool assembly, negation-check assignment and reranker scoring of concept retrieval.

Moved from ``scripts/retrieval_eval/rerank_pool.py`` and ``restore_prompts.py`` by C1 of
R3-CONCEPT-WIRING, with no change of behaviour: the evaluation harness and the product both
call these functions, so there is one implementation.

The pool of a prompt is the plain pool (the first ``pool_size`` concepts of the fused stage)
followed by up to three added groups, each appended after the pool built so far in this order
and taking only the concepts the pool lacks (``ADDED_ORIGINS``): rule-6 flagged windows,
the whole-prompt dense top (lever (b)) and the restored prompt's windows (lever (c)). An
added candidate needs a negation check of its own origin before it may be accepted
(``origin_checks``, decision 386); only a ``passed`` check makes it admitted, on ``failed``
or ``not_run`` it keeps its rank slot and is never credited (``eligible_order``).

The reranker scores (prompt, concept text) pairs; with a restored prompt it scores both
prompts and keeps the higher score per candidate (``final_scores``, decision 387). A timed
out or miscounted reranker call is an error: no row ever falls back to another order.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal, get_args

from image_correction.concept_window_stage import WindowSettings, plan_windows
from image_correction.negation_checks import restored_check, structural_check

# Protocol-bound: the origin of a pool candidate; added groups in append order.
PLAIN = "plain"
ADDED_ORIGINS = ("flagged_only", "whole_only", "restored_only")
PASSED = "passed"
# Protocol-bound: the names of the negation checks a profile may assign to an added origin;
# "none" runs no check, so the origin's candidates are never credited.
CHECK_NAMES = ("structural_check_v1", "restored_check_v1", "none")
# Safety-bound: ``structural_check_v1`` reads the original prompt only, so it cannot attest
# an origin whose candidates sit inside a negation scope of that prompt.
STRUCTURAL_ORIGINS = frozenset({"whole_only"})
# Protocol-bound placeholder for an ineligible candidate in the accept-eligible order: it
# keeps its slot and matches no gold (concept ids never contain a NUL).
INELIGIBLE = "\x00ineligible"
RestoredPromptScoring = Literal["max_of_original_and_restored", "original_only"]
RESTORED_PROMPT_SCORING: tuple[str, ...] = get_args(RestoredPromptScoring)


class ConceptStackError(RuntimeError):
    """A model call of the stack failed; the subclasses name the call."""


class RerankerTimeoutError(ConceptStackError):
    """The reranker did not answer within its request timeout."""


class RerankerCountError(ConceptStackError):
    """The reranker returned another number of scores than documents."""


class RestorerTimeoutError(ConceptStackError):
    """The restorer did not answer within its request timeout."""


def validate_added_check(origin: str, value: str) -> str:
    """The check ``value`` a profile assigns to ``origin``, or a ``ValueError`` (decision 315)."""

    if value not in CHECK_NAMES:
        raise ValueError(f"{origin} must be one of {', '.join(CHECK_NAMES)}")
    if value == "structural_check_v1" and origin not in STRUCTURAL_ORIGINS:
        raise ValueError(
            f"{origin} may not take structural_check_v1: its candidates sit "
            "inside a negation scope of the original prompt"
        )
    return value


def origin_checks(
    text: str,
    restoration_status: str | None,
    restored_text: str | None,
    windows: WindowSettings,
    policy: Any,
    assignment: Mapping[str, str],
) -> dict[str, str]:
    """The check of each added origin for one prompt, as ``assignment`` names it.

    ``restoration_status`` is the restoration outcome of the prompt (None: it was not
    restored or selected) and ``restored_text`` the restored text of a ``restored`` outcome.
    """

    original = plan_windows(text, windows, policy)
    restored = None
    if restoration_status == "restored":
        if restored_text is None:
            raise ValueError("a restored outcome needs its text")
        restored = plan_windows(restored_text, windows, policy)
    runners: dict[str, Callable[[], str]] = {
        "structural_check_v1": lambda: structural_check(original),
        "restored_check_v1": lambda: restored_check(original, restoration_status, restored),
        "none": lambda: "not_run",
    }
    return {origin: runners[assignment[origin]]() for origin in ADDED_ORIGINS}


def admitted(concept: str, origins: Mapping[str, str], checks: Mapping[str, str]) -> bool:
    """Plain, or an added candidate whose own origin's check passed (never another's)."""

    origin = origins[concept]
    return origin == PLAIN or checks.get(origin) == PASSED


def assemble_pool(
    plain: Sequence[str],
    groups: Mapping[str, Sequence[str]],
    *,
    pool_size: int,
    sizes: Mapping[str, int],
) -> tuple[list[str], dict[str, str]]:
    """The plain pool, then each added group's first concepts the pool lacks (only adds).

    ``groups`` maps an added origin to its ranked concepts and ``sizes`` to how many of them
    are taken (0 adds none); a group with size 0 is not read.
    """

    pool = list(plain[:pool_size])
    origins = dict.fromkeys(pool, PLAIN)
    for origin in ADDED_ORIGINS:
        size = sizes[origin]
        if not size:
            continue
        for concept in groups[origin][:size]:
            if concept not in origins:
                origins[concept] = origin
                pool.append(concept)
    return pool, origins


def order_pool(pool: Sequence[str], scores: Mapping[str, float]) -> list[str]:
    """The pool by score, highest first; the pool rank breaks ties."""

    position = {concept: index for index, concept in enumerate(pool)}
    return sorted(pool, key=lambda concept: (-scores[concept], position[concept]))


def eligible_order(
    order: Sequence[str],
    origins: Mapping[str, str],
    optional: Sequence[str],
    checks: Mapping[str, str],
) -> list[str]:
    """The order acceptance may use: an added candidate without a passed check keeps its
    slot but is never gold.

    Optional concepts stay (the metrics drop them anyway)."""

    return [
        concept if admitted(concept, origins, checks) or concept in optional else INELIGIBLE
        for concept in order
    ]


def final_scores(
    pool: Sequence[str], result: Any | None, restored_result: Any | None
) -> tuple[dict[str, float], dict[str, float] | None, dict[str, float]]:
    """The original, restored and final (higher of the two) score of each candidate."""

    original = dict(zip(pool, result.scores if result is not None else (), strict=True))
    restored = (
        None if restored_result is None else dict(zip(pool, restored_result.scores, strict=True))
    )
    final = (
        original
        if restored is None
        else {concept: max(original[concept], restored[concept]) for concept in pool}
    )
    return original, restored, final


async def score_pairs(
    backend: Any,
    text: str,
    documents: Sequence[str],
    *,
    timeout: float,
    instruction: str | None = None,
) -> tuple[Any, float]:
    """One reranker call within ``timeout``: the result and its seconds."""

    started = time.perf_counter()
    call = (
        backend.score(text, documents)
        if instruction is None
        else backend.score(text, documents, instruction=instruction)
    )
    try:
        result = await asyncio.wait_for(call, timeout=timeout)
    except TimeoutError:
        raise RerankerTimeoutError("the reranker request timed out") from None
    if len(result.scores) != len(documents):
        raise RerankerCountError("the reranker returned another number of scores")
    return result, time.perf_counter() - started


@dataclass(frozen=True)
class PoolScores:
    """The first pass over one pool: the original prompt's result, the restored prompt's
    result (None without a restored prompt) and the seconds of each call."""

    result: Any
    restored_result: Any | None
    first_seconds: float
    second_seconds: float | None


async def score_pool(
    backend: Any,
    text: str,
    restored_text: str | None,
    documents: Sequence[str],
    *,
    timeout: float,
) -> PoolScores:
    """Score the pool documents against the prompt and, when given, the restored prompt."""

    result, first = await score_pairs(backend, text, documents, timeout=timeout)
    restored_result, second = None, None
    if restored_text is not None:
        restored_result, second = await score_pairs(
            backend, restored_text, documents, timeout=timeout
        )
    return PoolScores(result, restored_result, first, second)


async def restore_prompt(backend: Any, text: str, *, timeout: float) -> Any:
    """One restorer call within ``timeout``: the restoration outcome of ``text``."""

    try:
        (outcome,) = await asyncio.wait_for(backend.restore([text]), timeout=timeout)
    except TimeoutError:
        raise RestorerTimeoutError("the restorer request timed out") from None
    return outcome


__all__ = [
    "ADDED_ORIGINS",
    "CHECK_NAMES",
    "INELIGIBLE",
    "PASSED",
    "PLAIN",
    "RESTORED_PROMPT_SCORING",
    "STRUCTURAL_ORIGINS",
    "ConceptStackError",
    "PoolScores",
    "RerankerCountError",
    "RerankerTimeoutError",
    "RestoredPromptScoring",
    "RestorerTimeoutError",
    "admitted",
    "assemble_pool",
    "eligible_order",
    "final_scores",
    "order_pool",
    "origin_checks",
    "restore_prompt",
    "score_pairs",
    "score_pool",
    "validate_added_check",
]
