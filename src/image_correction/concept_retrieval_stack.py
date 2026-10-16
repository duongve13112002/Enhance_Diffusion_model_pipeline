"""One prompt through the concept-retrieval stack (C2): windows to a ranked concept list.

This is the product entry of the fit-measured path (decisions 387 and 403); it calls the one
implementation moved by C1 (``concept_window_stage``, ``concept_window_scoring``,
``concept_pool_stack``) and adds only the glue the evaluation harness did not need: ports for the
embedder and the pool members, the choice of which candidates may be sent, and each candidate's
mention spans.

Per prompt: ``normalize_query``, the mention plan, the diacritics restorer (only for a prompt it
may restore), one embedder batch for every window text, the plain, flagged, whole-prompt and
restored rankings, the pool, the negation check of each added origin, one reranker call per prompt
(two with a restored prompt, the higher score is kept) and the order. A candidate is then:

* **sent** when its origin is plain, or its own origin's check ``passed`` or ``failed`` (a failed
  one travels so the rule net records the agreement with the VLM), within ``sent_concepts``;
* **withheld** when its check ``not_run``: it cannot be credited, so only the trace names it.

A model failure raises ``StackFailureError`` with a closed code. A missing or non-finite reranker
score is never replaced by a dense or fused order. Mention spans exist only for the origins that
have a window of the original prompt (plain, flagged); a candidate found only through the whole
prompt or the restored prompt has none and stays unbound downstream.
"""

from __future__ import annotations

import asyncio
import math
from collections.abc import Mapping, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from typing import Any, Protocol

import numpy as np

from image_correction.concept_catalog import ActiveCatalogue
from image_correction.concept_mentions import MentionPlan, UncoveredScriptNegation, normalize_query
from image_correction.concept_pool_stack import (
    ADDED_ORIGINS,
    PLAIN,
    RestoredPromptScoring,
    assemble_pool,
    final_scores,
    order_pool,
    origin_checks,
    restore_prompt,
    score_pool,
)
from image_correction.concept_window_stage import (
    FUSED,
    LexicalInput,
    WindowBest,
    WindowSettings,
    flagged_lexical_texts,
    fused_group_top,
    lexical_texts,
    plan_windows,
    stage_rankings,
    whole_prompt_ranking,
)
from image_correction.diacritics_restoration import restoration_eligible

# Protocol-bound: the check of a candidate whose origin needs none, and a check that did not run.
NOT_REQUIRED = "not_required"
NOT_RUN = "not_run"
FAILED = "failed"
RESTORED = "restored"
WHOLE_KIND = "whole"


class StackFailureError(RuntimeError):
    """A stage of the stack failed; ``code`` is a closed retrieval failure code."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class QueryEmbedder(Protocol):
    """The embedder's query role: one vector per text, in order."""

    async def embed_queries(self, texts: Sequence[str]) -> Sequence[Sequence[float]]: ...


class ModelLender(Protocol):
    """Lend a loaded pool member for one use; it unloads when its last user returns it."""

    def restorer(self) -> AbstractAsyncContextManager[Any]: ...

    def reranker(self) -> AbstractAsyncContextManager[Any]: ...

    # Optional, found with ``getattr``: ``async def prefetch(*, restorer: bool, reranker: bool)``
    # starts the loads of the members a prompt will use (a lender that owns its loads).


@dataclass(frozen=True)
class StackSettings:
    """Every value comes from the knowledge profile's ``concept_retrieval`` block."""

    windows: WindowSettings
    uncovered_script_negation: UncoveredScriptNegation
    lexical_input: LexicalInput
    per_channel_limit: int
    rrf_k: int
    channel_weights: Mapping[str, float]
    fused_pool_size: int
    pool_sizes: Mapping[str, int]
    restored_prompt_scoring: RestoredPromptScoring
    added_candidate_checks: Mapping[str, str]
    sent_concepts: int
    reranker_timeout_seconds: float
    restorer_timeout_seconds: float

    @property
    def needs_restorer(self) -> bool:
        """Whether any restored-prompt lever reads the restorer's outcome."""

        return (
            self.pool_sizes["restored_only"] > 0
            or self.restored_prompt_scoring == "max_of_original_and_restored"
            or "restored_check_v1" in self.added_candidate_checks.values()
        )


@dataclass(frozen=True)
class StackCandidate:
    concept_id: str
    origin: str
    check: str
    rank: int
    probability: float
    raw_cosine: float
    spans: tuple[tuple[int, int], ...]


@dataclass(frozen=True)
class StackResult:
    """The sendable candidates in rank order, the withheld (concept, origin) pairs and the
    mention-plan refusal (no candidate then)."""

    candidates: tuple[StackCandidate, ...]
    withheld: tuple[tuple[str, str], ...]
    refusal: str | None


@dataclass
class _Scored:
    best: WindowBest
    flagged: WindowBest
    restored: WindowBest | None
    whole: dict[str, float]
    plain_cosines: np.ndarray | None
    flagged_cosines: np.ndarray | None


class ConceptRetrievalStack:
    """The stack over one active catalogue; it holds no per-prompt state."""

    def __init__(
        self,
        active: ActiveCatalogue,
        settings: StackSettings,
        embedder: QueryEmbedder,
        models: ModelLender,
    ) -> None:
        self._active = active
        self._settings = settings
        self._embedder = embedder
        self._models = models

    async def run(self, prompt: str) -> StackResult:
        settings = self._settings
        text = normalize_query(prompt).text
        plan = plan_windows(text, settings.windows, settings.uncovered_script_negation)
        if plan.refusal is not None:
            return StackResult((), (), plan.refusal)
        await self._prefetch(text)
        status, restored_text = await self._restore(text)
        restored_plan = (
            None
            if restored_text is None
            else plan_windows(restored_text, settings.windows, settings.uncovered_script_negation)
        )
        try:
            scored = await self._score(text, plan, restored_plan)
            return await self._select(text, plan, scored, status, restored_text)
        finally:
            self._active.scorer.forget_lexical()

    async def _prefetch(self, text: str) -> None:
        """Ask a lender that owns its loads to start every member this prompt will use now, so
        a cold start loads them side by side instead of one request after the other.

        Optional port (``prefetch``): a lender without it, or an on-demand one, does nothing.
        Best effort: a failure here is reported by the ``restorer()`` / ``reranker()`` use that
        follows, to its own caller.
        """

        prefetch = getattr(self._models, "prefetch", None)
        if prefetch is None:
            return
        try:
            await prefetch(
                restorer=self._settings.needs_restorer and restoration_eligible(text),
                reranker=True,
            )
        except asyncio.CancelledError:
            raise
        except Exception:
            return

    async def _restore(self, text: str) -> tuple[str | None, str | None]:
        """The restoration status and restored text (None, None: not eligible or not needed)."""

        if not self._settings.needs_restorer or not restoration_eligible(text):
            return None, None
        try:
            async with self._models.restorer() as backend:
                outcome = await restore_prompt(
                    backend, text, timeout=self._settings.restorer_timeout_seconds
                )
        except asyncio.CancelledError:
            raise
        except Exception:
            raise StackFailureError("restorer_failed") from None
        restored = outcome.text if outcome.status == RESTORED else None
        return outcome.status, restored

    async def _score(
        self, text: str, plan: MentionPlan, restored_plan: MentionPlan | None
    ) -> _Scored:
        settings = self._settings
        scorer = self._active.scorer
        plain = [window.text for window in plan.windows]
        flagged = [window.text for window in plan.ambiguous_windows]
        restored = [] if restored_plan is None else [w.text for w in restored_plan.windows]
        texts = list(dict.fromkeys([*plain, *flagged, *restored, text]))
        try:
            embedded = await self._embedder.embed_queries(texts)
        except asyncio.CancelledError:
            raise
        except Exception:
            raise StackFailureError("embedder_failed") from None
        if len(embedded) != len(texts):
            raise StackFailureError("embedder_failed")
        vectors = dict(zip(texts, embedded, strict=True))

        def best_of(
            window_texts: Sequence[str], lexical_inputs: Sequence[str]
        ) -> tuple[WindowBest, np.ndarray | None]:
            if not window_texts:
                return WindowBest.empty(), None
            cosines = scorer.cosines([vectors[item] for item in window_texts])
            return scorer.window_best(cosines, lexical_inputs), cosines

        best, plain_cosines = best_of(plain, lexical_texts(plan, settings.lexical_input))
        flagged_best, flagged_cosines = best_of(
            flagged, flagged_lexical_texts(plan, settings.lexical_input)
        )
        restored_best = (
            None
            if restored_plan is None
            else best_of(restored, lexical_texts(restored_plan, settings.lexical_input))[0]
        )
        return _Scored(
            best=best,
            flagged=flagged_best,
            restored=restored_best,
            whole=scorer.whole_cosines(vectors[text]),
            plain_cosines=plain_cosines,
            flagged_cosines=flagged_cosines,
        )

    async def _select(
        self,
        text: str,
        plan: MentionPlan,
        scored: _Scored,
        status: str | None,
        restored_text: str | None,
    ) -> StackResult:
        settings = self._settings
        sizes = {origin: settings.pool_sizes[origin] for origin in ADDED_ORIGINS}

        def group(extra: WindowBest | None, keep: int) -> list[str]:
            if extra is None or not keep:
                return []
            top = fused_group_top(
                extra,
                per_channel_limit=settings.per_channel_limit,
                rrf_k=settings.rrf_k,
                channel_weights=settings.channel_weights,
                keep=keep,
            )
            return [item["concept_id"] for item in top]

        plain_order = stage_rankings(
            scored.best,
            per_channel_limit=settings.per_channel_limit,
            rrf_k=settings.rrf_k,
            channel_weights=settings.channel_weights,
        )[FUSED]
        groups = {
            "flagged_only": group(scored.flagged, sizes["flagged_only"]),
            "whole_only": whole_prompt_ranking(scored.whole)[: sizes["whole_only"]],
            "restored_only": group(scored.restored, sizes["restored_only"]),
        }
        pool, origins = assemble_pool(
            plain_order, groups, pool_size=settings.fused_pool_size, sizes=sizes
        )
        if not pool:
            return StackResult((), (), None)
        checks = origin_checks(
            text,
            status,
            restored_text,
            settings.windows,
            settings.uncovered_script_negation,
            settings.added_candidate_checks,
        )
        documents = [self._active.by_id[concept].text for concept in pool]
        scoring_text = (
            restored_text
            if status == RESTORED
            and settings.restored_prompt_scoring == "max_of_original_and_restored"
            else None
        )
        try:
            async with self._models.reranker() as backend:
                pool_scores = await score_pool(
                    backend,
                    text,
                    scoring_text,
                    documents,
                    timeout=settings.reranker_timeout_seconds,
                )
        except asyncio.CancelledError:
            raise
        except Exception:
            raise StackFailureError("reranker_failed") from None
        _, _, final = final_scores(pool, pool_scores.result, pool_scores.restored_result)
        if any(not math.isfinite(value) for value in final.values()):
            raise StackFailureError("reranker_failed")
        order = order_pool(pool, final)
        raw = {
            PLAIN: scored.best.cosine,
            "flagged_only": scored.flagged.cosine,
            "whole_only": scored.whole,
            "restored_only": {} if scored.restored is None else scored.restored.cosine,
        }
        lookup = _span_lookup(plan)
        sent: list[StackCandidate] = []
        withheld: list[tuple[str, str]] = []
        for position, concept in enumerate(order, start=1):
            origin = origins[concept]
            check = NOT_REQUIRED if origin == PLAIN else checks[origin]
            if check == NOT_RUN:
                withheld.append((concept, origin))
                continue
            sent.append(
                StackCandidate(
                    concept_id=concept,
                    origin=origin,
                    check=check,
                    rank=position,
                    probability=final[concept],
                    raw_cosine=raw[origin][concept],
                    spans=self._spans(concept, origin, plan, scored, lookup),
                )
            )
            if len(sent) == settings.sent_concepts:
                break
        return StackResult(tuple(sent), tuple(withheld), None)

    def _spans(
        self,
        concept: str,
        origin: str,
        plan: MentionPlan,
        scored: _Scored,
        lookup: Mapping[str, tuple[int, int]],
    ) -> tuple[tuple[int, int], ...]:
        """The windows of the original prompt that carried ``concept``: the window of its best
        cosine and the text of its best lexical score. The whole-prompt window names no
        requirement, so it is never a span."""

        if origin == PLAIN:
            windows, cosines = plan.windows, scored.plain_cosines
            inputs = lexical_texts(plan, self._settings.lexical_input)
        elif origin == "flagged_only":
            windows, cosines = plan.ambiguous_windows, scored.flagged_cosines
            inputs = flagged_lexical_texts(plan, self._settings.lexical_input)
        else:
            return ()
        found: list[tuple[int, int]] = []
        rows = [index for index, window in enumerate(windows) if window.kind != WHOLE_KIND]
        if cosines is not None and rows:
            column = cosines[rows, self._active.column[concept]]
            window = windows[rows[int(np.argmax(column))]]
            found.append((window.start, window.end))
        scorer = self._active.scorer
        lexical = {item: scorer.lexical(item).get(concept, 0.0) for item in inputs}
        best_text = max(lexical, key=lambda item: lexical[item], default=None)
        if (
            best_text is not None
            and lexical[best_text] > 0.0
            and best_text in lookup
            and lookup[best_text] not in found
        ):
            found.append(lookup[best_text])
        return tuple(found)


def _span_lookup(plan: MentionPlan) -> dict[str, tuple[int, int]]:
    """The span of each lexical input text that names part of the prompt (not the whole)."""

    lookup: dict[str, tuple[int, int]] = {}
    for window in (*plan.windows, *plan.ambiguous_windows):
        if window.kind != WHOLE_KIND:
            lookup.setdefault(window.text, (window.start, window.end))
    query = plan.query.text
    for start, end in plan.segments:
        lookup.setdefault(query[start:end], (start, end))
    for span in plan.ambiguous:
        segment = query[span.start : span.end]
        lead = len(segment) - len(segment.lstrip())
        trimmed = segment.strip()
        if trimmed:
            lookup.setdefault(trimmed, (span.start + lead, span.start + lead + len(trimmed)))
    return lookup


__all__ = [
    "FAILED",
    "NOT_REQUIRED",
    "NOT_RUN",
    "ConceptRetrievalStack",
    "ModelLender",
    "QueryEmbedder",
    "StackCandidate",
    "StackFailureError",
    "StackResult",
    "StackSettings",
]
