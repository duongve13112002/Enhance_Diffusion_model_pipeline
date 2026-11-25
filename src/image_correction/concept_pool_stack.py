"""Pool assembly and reranker scoring of concept retrieval.

Moved from ``scripts/retrieval_eval/rerank_pool.py`` and ``restore_prompts.py`` by C1 of
R3-CONCEPT-WIRING: the evaluation harness and the product both call these functions, so there
is one implementation.

The pool of a prompt is the plain pool (the first ``pool_size`` concepts of the fused stage)
followed by up to two added groups, each appended after the pool built so far in this order
and taking only the concepts the pool lacks (``ADDED_ORIGINS``): the whole-prompt dense top
(lever (b)) and the restored prompt's windows (lever (c)). The route is negation-blind
(decisions 576, 577, ``concept-retrieval-v2``): no candidate carries a negation verdict, and
authority over a concept is decided by the client after the merged call.

The reranker scores (prompt, concept text) pairs; with a restored prompt it scores both
prompts and keeps the higher score per candidate (``final_scores``, decision 387). A timed
out or miscounted reranker call is an error: no row ever falls back to another order.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal, get_args

_LOGGER = logging.getLogger(__name__)
# Protocol-bound: the grammar of a fixed error code a package exception may carry.
_LOGGED_CODE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")


def log_stage_failure(stage: str, failure: str, error: BaseException) -> None:
    """One WARNING for a stage failure the closed retrieval codes collapse (decision 738).

    Only the stage, the closed failure code, the exception class and, for a package-owned
    exception, its fixed ``code`` are logged; never message, prompt or payload text.
    """

    code = getattr(error, "code", None)
    if not (
        type(error).__module__.startswith("image_correction.")
        and isinstance(code, str)
        and _LOGGED_CODE.fullmatch(code)
    ):
        code = None
    _LOGGER.warning(
        "concept_stage_failed stage=%s failure=%s exception=%s code=%s",
        stage,
        failure,
        type(error).__name__,
        code,
    )


# Protocol-bound: the origin of a pool candidate; added groups in append order.
PLAIN = "plain"
ADDED_ORIGINS = ("whole_only", "restored_only")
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
    "PLAIN",
    "RESTORED_PROMPT_SCORING",
    "ConceptStackError",
    "PoolScores",
    "RerankerCountError",
    "RerankerTimeoutError",
    "RestoredPromptScoring",
    "RestorerTimeoutError",
    "assemble_pool",
    "final_scores",
    "log_stage_failure",
    "order_pool",
    "restore_prompt",
    "score_pairs",
    "score_pool",
]
