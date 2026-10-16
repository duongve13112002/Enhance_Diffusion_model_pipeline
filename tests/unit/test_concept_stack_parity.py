"""The concept-retrieval stack moved from the scripts to ``src`` unchanged (R3-CONCEPT-WIRING C1).

The golden file was generated from the evaluation scripts before the move. Both layers, the
scripts that now delegate and the ``src`` functions they delegate to, must reproduce it. The
backends are labelled test doubles (a CRC of the pair), never live inference.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from image_correction import (
    concept_pool_stack,
    concept_window_scoring,
    concept_window_stage,
)
from image_correction.concept_pool_stack import (
    ADDED_ORIGINS,
    RerankerCountError,
    RerankerTimeoutError,
    RestorerTimeoutError,
    assemble_pool,
    eligible_order,
    final_scores,
    order_pool,
    origin_checks,
    restore_prompt,
    score_pairs,
    score_pool,
    validate_added_check,
)
from image_correction.concept_window_scoring import WindowScorer
from image_correction.concept_window_stage import (
    WindowBest,
    WindowSettings,
    fused_group_top,
    stage_rankings,
)
from scripts.retrieval_eval import rerank_pool, restore_prompts, window_scoring, window_stage
from tests.support import concept_stack_parity as parity

GOLDEN = json.loads(
    (Path(__file__).resolve().parents[2] / parity.GOLDEN_RELATIVE).read_text(encoding="utf-8")
)


def _checks_for(
    text: str, status: str | None, restored: str | None, windows: Any, policy: Any, assignment: Any
) -> dict[str, str]:
    return origin_checks(text, status, restored, windows, policy, assignment)


def _assemble_for(pool_row: Any, sizes: Any, pool_size: int) -> tuple[list[str], dict[str, str]]:
    groups = {
        origin: [item["concept_id"] for item in pool_row[field]]
        for origin, field in zip(
            ADDED_ORIGINS, ("flagged_top", "whole_top", "restored_top"), strict=True
        )
    }
    plain = [item["concept_id"] for item in pool_row["top"]]
    return assemble_pool(plain, groups, pool_size=pool_size, sizes=sizes)


def _rerank_src(backend: Any, works: Any) -> list[dict[str, Any]]:
    rows = []
    for work in works:
        pool = work["pool"]
        if not pool:
            rows.append(
                {
                    "query_id": work["query_id"],
                    "pool_order": [],
                    "reranked_order": [],
                    "reranked_original_order": [],
                    "scores": {},
                    "scores_original": {},
                    "scores_restored": None,
                    "restored_scored": False,
                    "max_score": None,
                    "max_pair_tokens": None,
                    "truncated_pairs": 0,
                }
            )
            continue
        scored = asyncio.run(
            score_pool(backend, work["text"], work["restored_text"], work["documents"], timeout=5.0)
        )
        original, restored, final = final_scores(pool, scored.result, scored.restored_result)
        reranked = order_pool(pool, final)
        results = [r for r in (scored.result, scored.restored_result) if r is not None]
        tokens = [count for r in results for count in r.token_counts]
        rows.append(
            {
                "query_id": work["query_id"],
                "pool_order": list(pool),
                "reranked_order": reranked,
                "reranked_original_order": order_pool(pool, original),
                "scores": {concept: final[concept] for concept in reranked},
                "scores_original": original,
                "scores_restored": restored,
                "restored_scored": restored is not None,
                "max_score": max(final.values(), default=None),
                "max_pair_tokens": max(tokens, default=None),
                "truncated_pairs": sum(sum(r.truncated) for r in results),
            }
        )
    result: list[dict[str, Any]] = json.loads(json.dumps(rows))
    return result


def src_api() -> parity.Api:
    return parity.Api(
        window_settings=concept_window_stage.WindowSettings,
        plan_windows=concept_window_stage.plan_windows,
        lexical_texts=concept_window_stage.lexical_texts,
        flagged_lexical_texts=concept_window_stage.flagged_lexical_texts,
        window_texts=concept_window_stage.window_texts,
        best_empty=concept_window_stage.WindowBest.empty,
        best_of=concept_window_stage.WindowBest.of,
        stage_rankings=concept_window_stage.stage_rankings,
        whole_prompt_ranking=concept_window_stage.whole_prompt_ranking,
        accept=concept_window_stage.accept,
        checks=_checks_for,
        assemble=_assemble_for,
        order=concept_pool_stack.order_pool,
        eligible=concept_pool_stack.eligible_order,
        scores=concept_pool_stack.final_scores,
        admitted=concept_pool_stack.admitted,
        rerank=_rerank_src,
    )


def _scripts_checks(
    text: str, status: str | None, restored: str | None, windows: Any, policy: Any, assignment: Any
) -> dict[str, str]:
    row = None if status is None else {"status": status, "restored_text": restored}
    return rerank_pool.negation_checks(text, row, windows, policy, assignment)


def _scripts_assemble(
    pool_row: Any, sizes: Any, pool_size: int
) -> tuple[list[str], dict[str, str]]:
    profile = SimpleNamespace(
        pool_size=pool_size,
        flagged_pool_size=sizes["flagged_only"],
        whole_prompt_pool_size=sizes["whole_only"],
        restored_pool_size=sizes["restored_only"],
    )
    return rerank_pool._assemble(pool_row, profile)  # type: ignore[arg-type]


def _scripts_rows(backend: Any, works: Any) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    items = []
    for w in works:
        pool_row = {
            key: w[key]
            for key in (
                "query_id",
                "side",
                "slice",
                "source_slice",
                "uncovered_script",
                "language",
                "style",
                "mode",
                "gold",
                "optional",
                "forbid",
            )
        }
        items.append(
            rerank_pool._Work(
                pool_row,
                w["text"],
                w["restored_text"],
                list(w["pool"]),
                dict(w["origins"]),
                list(w["documents"]),
                w["checks"],
                w["restored_text"],
            )
        )
    profile = SimpleNamespace(query_chunk_size=2, cool_down_seconds=0.0, stop_p95_seconds=60.0)

    async def sleep(_: float) -> None:
        return None

    entailment = rerank_pool._EntailmentPass(
        "Judge the pair", 3, "max_of_original_and_restored", backend.special_tokens()
    )
    return asyncio.run(
        rerank_pool._rerank(
            backend,
            items,
            profile,  # type: ignore[arg-type]
            5.0,
            [1, 3],
            sleep,
            entailment=entailment,
        )
    )


def _scripts_rerank(backend: Any, works: Any) -> list[dict[str, Any]]:
    rows, _ = _scripts_rows(backend, works)
    return [{key: row[key] for key in parity.SUBSET_KEYS} for row in rows]


def scripts_api() -> parity.Api:
    return parity.Api(
        window_settings=window_stage.WindowSettings,
        plan_windows=window_stage.plan_windows,
        lexical_texts=window_stage.lexical_texts,
        flagged_lexical_texts=window_stage.flagged_lexical_texts,
        window_texts=window_stage.window_texts,
        best_empty=window_stage.WindowBest.empty,
        best_of=window_stage.WindowBest.of,
        stage_rankings=window_stage.stage_rankings,
        whole_prompt_ranking=window_stage.whole_prompt_ranking,
        accept=window_stage.accept,
        checks=_scripts_checks,
        assemble=_scripts_assemble,
        order=rerank_pool._order,
        eligible=rerank_pool._eligible,
        scores=rerank_pool._scores,
        admitted=rerank_pool._admitted,
        rerank=_scripts_rerank,
    )


def test_src_layer_reproduces_the_golden_saved_before_the_move() -> None:
    assert parity.compact(parity.compute(src_api())) == GOLDEN["shared"]


def test_scripts_layer_reproduces_the_same_golden() -> None:
    assert parity.compact(parity.compute(scripts_api())) == GOLDEN["shared"]


def test_scripts_rows_with_the_entailment_pass_match_the_golden_rows() -> None:
    rows, stopped = _scripts_rows(parity.Reranker(), parity.works())
    assert parity.without_latency(rows) == GOLDEN["scripts_rows"]
    assert stopped == GOLDEN["scripts_stopped"]


def test_scripts_hold_no_copy_of_the_moved_code() -> None:
    assert window_stage.WindowBest is concept_window_stage.WindowBest
    assert window_stage.stage_rankings is concept_window_stage.stage_rankings
    assert window_stage.fused_group_top is concept_window_stage.fused_group_top
    assert window_scoring.WindowScorer is concept_window_scoring.WindowScorer
    assert window_scoring.ProductionCheck is concept_window_scoring.ProductionCheck
    moved = vars(rerank_pool)
    assert moved["ADDED_ORIGINS"] is concept_pool_stack.ADDED_ORIGINS
    assert rerank_pool._order is concept_pool_stack.order_pool
    assert rerank_pool._eligible is concept_pool_stack.eligible_order
    assert rerank_pool._scores is concept_pool_stack.final_scores
    assert rerank_pool._admitted is concept_pool_stack.admitted
    assert moved["RESTORED_PROMPT_SCORING"] is concept_pool_stack.RESTORED_PROMPT_SCORING
    assert vars(restore_prompts)["restore_prompt"] is concept_pool_stack.restore_prompt
    for module, names in (
        (rerank_pool, ("negation_checks", "_assemble", "_row", "_rerank")),
        (restore_prompts, ("_restore",)),
    ):
        for name in names:
            assert getattr(module, name).__module__ == module.__name__
    for source in ("rerank_pool.py", "restore_prompts.py", "evaluate_concept_retrieval.py"):
        text = (Path(rerank_pool.__file__).parent / source).read_text(encoding="utf-8")
        for definition in ("def plan_windows", "def stage_rankings", "class WindowBest"):
            assert definition not in text
        assert "asyncio.wait_for(call" not in text


def test_fused_group_top_keeps_the_saved_pool_row_items() -> None:
    best = WindowBest.of(
        {"a": 0.9, "b": 0.95, "c": 0.8, "d": 0.1}, [{"b": 1.0, "c": 0.5}, {"a": 0.5}]
    )
    weights = {"dense": 1.0, "lexical": 1.0}
    top = fused_group_top(best, per_channel_limit=20, rrf_k=60, channel_weights=weights, keep=3)
    order = stage_rankings(best, per_channel_limit=20, rrf_k=60, channel_weights=weights)["fused"]
    assert [item["concept_id"] for item in top] == order[:3]
    assert top[0] == {"concept_id": "b", "best_window_cosine": 0.95, "best_window_lexical": 1.0}
    empty = fused_group_top(
        WindowBest.empty(), per_channel_limit=20, rrf_k=60, channel_weights=weights, keep=3
    )
    assert empty == []


def test_scorer_window_best_and_whole_cosines_match_the_unmoved_expressions() -> None:
    scorer = object.__new__(WindowScorer)
    scorer.record_ids = ("a", "b")
    scorer._matrix = concept_window_scoring.unit_rows([(1.0, 0.0), (0.0, 1.0)])
    scorer._lexical = {"x": {"a": 1.0}, "y": {"b": 0.5}}
    cosines = scorer.cosines([(1.0, 1.0), (1.0, 0.0)])
    best = scorer.window_best(cosines, ["x", "y"])
    expected = WindowBest.of(
        dict(zip(scorer.record_ids, cosines.max(axis=0).tolist(), strict=True)),
        [{"a": 1.0}, {"b": 0.5}],
    )
    assert (best.cosine, best.lexical) == (expected.cosine, expected.lexical)
    whole = scorer.whole_cosines((0.0, 2.0))
    column = scorer.cosines([(0.0, 2.0)])[0].tolist()
    assert whole == dict(zip(scorer.record_ids, column, strict=True))
    assert np.isclose(whole["b"], 1.0)


class _Slow:
    async def score(self, query: str, documents: Any, **_: Any) -> Any:
        await asyncio.sleep(1.0)

    async def restore(self, texts: Any) -> Any:
        await asyncio.sleep(1.0)


class _Short:
    async def score(self, query: str, documents: Any, **_: Any) -> Any:
        return SimpleNamespace(scores=(0.1,), token_counts=(1,), truncated=(False,))


def test_a_slow_or_miscounted_model_call_raises_its_own_error() -> None:
    with pytest.raises(RerankerTimeoutError):
        asyncio.run(score_pairs(_Slow(), "q", ["d"], timeout=0.01))
    with pytest.raises(RerankerCountError):
        asyncio.run(score_pairs(_Short(), "q", ["d", "e"], timeout=1.0))
    with pytest.raises(RerankerTimeoutError):
        asyncio.run(score_pool(_Slow(), "q", None, ["d"], timeout=0.01))
    with pytest.raises(RestorerTimeoutError):
        asyncio.run(restore_prompt(_Slow(), "q", timeout=0.01))


def test_a_restored_outcome_without_its_text_and_a_wrong_check_assignment_are_refused() -> None:
    windows = WindowSettings(3, 3, 64, True, "phrase_v1", "keep_flagged")
    assignment = dict.fromkeys(ADDED_ORIGINS, "none")
    with pytest.raises(ValueError, match="needs its text"):
        origin_checks("phở bò", "restored", None, windows, "exclude", assignment)
    assert origin_checks("phở bò", None, None, windows, "exclude", assignment) == dict.fromkeys(
        ADDED_ORIGINS, "not_run"
    )
    with pytest.raises(ValueError, match="must be one of"):
        validate_added_check("whole_only", "other")
    with pytest.raises(ValueError, match="may not take structural_check_v1"):
        validate_added_check("flagged_only", "structural_check_v1")
    assert validate_added_check("whole_only", "structural_check_v1") == "structural_check_v1"


def test_an_unadmitted_added_candidate_keeps_its_slot_and_is_never_gold() -> None:
    origins = {"a": "plain", "b": "flagged_only", "c": "whole_only"}
    checks = {"flagged_only": "failed", "whole_only": "passed"}
    assert eligible_order(["b", "c", "a"], origins, [], checks) == [
        concept_pool_stack.INELIGIBLE,
        "c",
        "a",
    ]
    assert eligible_order(["b", "c", "a"], origins, ["b"], checks)[0] == "b"
