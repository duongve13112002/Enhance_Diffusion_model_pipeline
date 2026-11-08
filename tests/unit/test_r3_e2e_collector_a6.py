"""COLLECTOR a6: review batches are packed by image count and summed original bytes.

The live Haiku review was refused because ten PNG originals (about 26 MB) exceeded the Claude
profile's `max_total_image_bytes`. Fixtures are synthetic byte sizes and the labelled
`ClaudeDouble` boundary; no provider or network.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_r3_e2e_collector import ClaudeDouble, claude_resolved, prompts, reviewed_assets

from scripts.r3_e2e import review_references as r
from scripts.r3_e2e.tool_config import ToolError
from tests.support.reference_model import model_session


def sizes(*values: int) -> list[tuple[str, int]]:
    return [(f"h{n}", value) for n, value in enumerate(values)]


def test_packing_by_count_limit() -> None:
    assert r.pack_batches(sizes(1, 1, 1, 1, 1), 2, 100) == [["h0", "h1"], ["h2", "h3"], ["h4"]]


def test_packing_by_byte_limit_keeps_order() -> None:
    batches = r.pack_batches(sizes(6, 5, 4, 7, 3), 10, 10)
    assert batches == [["h0"], ["h1", "h2"], ["h3", "h4"]]


def test_exact_byte_fit_and_oversized_single_image() -> None:
    assert r.pack_batches(sizes(5, 5), 10, 10) == [["h0", "h1"]]
    with pytest.raises(ToolError, match="review_image_exceeds_byte_budget"):
        r.pack_batches(sizes(3, 11, 3), 10, 10)
    assert r.pack_batches([], 10, 10) == []


@given(
    st.lists(st.integers(min_value=1, max_value=50), max_size=40),
    st.integers(min_value=1, max_value=8),
    st.integers(min_value=50, max_value=120),
)
def test_packing_invariants(values: list[int], count: int, limit: int) -> None:
    batches = r.pack_batches(sizes(*values), count, limit)
    assert [h for batch in batches for h in batch] == [f"h{n}" for n in range(len(values))]
    by_name = dict(sizes(*values))
    for batch in batches:
        assert 1 <= len(batch) <= count and sum(by_name[h] for h in batch) <= limit


def test_requests_follow_the_byte_limit(tmp_path: Path) -> None:
    cfg, assets = reviewed_assets(tmp_path, 2)
    cfg = cfg.model_copy(update={"review": cfg.review.model_copy(update={"batch_size": 10})})
    total = sum(m.size_bytes for m in assets.values())

    def planned(limit: int, **kw: int) -> list[int]:
        requests = r.requests_for_review(
            tmp_path, cfg, assets, {}, prompts(), max_total_image_bytes=limit, **kw
        )
        return [len(q.images) for q in requests]

    assert planned(total) == [2]
    assert planned(total, max_images=1) == [1, 1]
    assert planned(total - 1) == [1, 1]
    with pytest.raises(ToolError, match="review_image_exceeds_byte_budget"):
        planned(min(m.size_bytes for m in assets.values()) - 1)


def test_repair_allowance_counts_against_the_budget(tmp_path: Path) -> None:
    cfg, _ = reviewed_assets(tmp_path, 1)
    r.check_budget(cfg, 1, 5)
    with pytest.raises(ToolError, match="review_call_budget_exceeded"):
        r.check_budget(cfg, 1, 5, repair_allowance=1)
    with pytest.raises(ToolError, match="review_call_budget_exceeded"):
        r.check_budget(cfg, 1, 1, repair_allowance=1)


@pytest.mark.asyncio
async def test_planned_calls_over_budget_refused_before_any_client(tmp_path: Path) -> None:
    cfg, assets = reviewed_assets(tmp_path, 2)
    cfg = cfg.model_copy(
        update={"review": cfg.review.model_copy(update={"batch_size": 10, "max_claude_calls": 1})}
    )
    resolved = claude_resolved(cfg)
    # One call fits both images by count, but not by bytes: two calls are planned, one allowed.
    resolved.settings.claude.max_total_image_bytes = max(m.size_bytes for m in assets.values())
    with pytest.raises(ToolError, match="review_call_budget_exceeded"):
        await r.review(
            tmp_path,
            cfg,
            prompts(),
            resolved,
            lambda _: pytest.fail("no client before the budget check"),
            lambda _: 5,
            rights_model=model_session(),
        )
    resolved.settings.claude.max_total_image_bytes = 10**9
    client = ClaudeDouble()
    await r.review(
        tmp_path,
        cfg,
        prompts(),
        resolved,
        lambda _: client,
        lambda _: 5,
        rights_model=model_session(),
    )
    assert client.calls == 1 and len(client.prepared[0].images) == 2


@pytest.mark.asyncio
async def test_oversized_image_refused_before_any_client(tmp_path: Path) -> None:
    cfg, _ = reviewed_assets(tmp_path, 1)
    resolved = claude_resolved(cfg)
    resolved.settings.claude.max_total_image_bytes = 1
    with pytest.raises(ToolError, match="review_image_exceeds_byte_budget"):
        await r.review(
            tmp_path,
            cfg,
            prompts(),
            resolved,
            lambda _: pytest.fail("no client"),
            lambda _: 5,
            rights_model=model_session(),
        )


def test_image_limits_use_the_claude_profile(tmp_path: Path) -> None:
    cfg, _ = reviewed_assets(tmp_path, 1)
    resolved = claude_resolved(cfg)
    resolved.settings.claude.max_images = 3
    resolved.settings.claude.max_total_image_bytes = 22_000_000
    cfg = cfg.model_copy(update={"review": cfg.review.model_copy(update={"batch_size": 10})})
    assert r.image_limits(resolved, cfg) == (3, 22_000_000)
    cfg = cfg.model_copy(update={"review": cfg.review.model_copy(update={"batch_size": 2})})
    assert r.image_limits(resolved, cfg) == (2, 22_000_000)
