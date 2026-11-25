"""R3-CONCEPT-WIRING C2: the per-prompt concept retrieval stack over labelled doubles.

The embedder, reranker and restorer are test doubles (keyword vectors, keyword scores, a counted
restorer); nothing here is live inference. The scorer, catalogue and snapshot are real.
"""

from __future__ import annotations

import asyncio
import math
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from image_correction.concept_catalog import ActiveCatalogue, stage_catalogue_snapshot
from image_correction.concept_mentions import normalize_query
from image_correction.concept_retrieval_stack import (
    ConceptRetrievalStack,
    StackFailureError,
    StackSettings,
)
from image_correction.concept_window_scoring import WindowScorer
from image_correction.concept_window_stage import WindowSettings
from image_correction.qwen_reranker_backend import RerankBackendResult
from tests.unit.test_concept_catalog import catalogue_of, simple_records
from tests.unit.test_reference_retrieval import retrieval_settings

CONCEPTS = (
    ("pho", "Pho", (1.0, 0.0, 0.0, 0.0)),
    ("rice", "Rice", (0.0, 1.0, 0.0, 0.0)),
    ("onion", "Onion", (0.0, 0.0, 1.0, 0.0)),
    ("conical", "斗笠", (0.0, 0.0, 0.0, 1.0)),
)
# Complete-input fixture replies: these doubles do not classify words or scripts.
SCRIPTED_MENTIONS = {
    "a bowl of pho and rice": ("pho", "rice"),
    "a bowl of pho and rice and onion": ("pho", "rice", "onion"),
    "a bowl of pho but no onion": ("pho", "onion"),
    "fresh onion and rice": ("onion", "rice"),
    "chỉ phở bò không hành pho": ("pho",),
    "給嬰兒加上斗笠": ("斗笠",),
    "a bowl of pho": ("pho",),
    "...": (),
}
SCRIPTED_EMBEDDINGS = {label: vector for _id, label, vector in CONCEPTS}
SCRIPTED_EMBEDDINGS.update(
    {
        "pho": (1.0, 0.05, 0.05, 0.05),
        "rice": (0.05, 1.0, 0.05, 0.05),
        "onion": (0.05, 0.05, 1.0, 0.05),
        "a bowl of pho and rice": (1.0, 1.0, 0.05, 0.05),
        "a bowl of pho but no onion": (1.0, 0.05, 1.0, 0.05),
        "fresh onion and rice": (0.05, 1.0, 1.0, 0.05),
        "chỉ phở bò không hành pho": (1.0, 0.05, 0.05, 0.05),
        "給嬰兒加上斗笠": (0.05, 0.05, 0.05, 1.0),
        "a bowl of pho": (1.0, 0.05, 0.05, 0.05),
    }
)
FOLDED = {
    "lexical_form": "exact_folded_unicode_v2",
    "lexical_column_weights": {"exact": 2.0, "folded": 1.0},
    "text_projection": "semantic_text_v3",
    "dimensions": 4,
}


def embed(text: str) -> tuple[float, ...]:
    # A neutral prerecorded vector for arbitrary-input structural property tests.
    return SCRIPTED_EMBEDDINGS.get(text, (0.05, 0.05, 0.05, 0.05))


class KeywordEmbedder:
    def __init__(self) -> None:
        self.calls: list[list[str]] = []
        self.fail: BaseException | None = None
        self.short = False

    async def embed_queries(self, texts: Sequence[str]) -> list[tuple[float, ...]]:
        self.calls.append(list(texts))
        if self.fail is not None:
            raise self.fail
        vectors = [embed(text) for text in texts]
        return vectors[:-1] if self.short else vectors


class KeywordReranker:
    def __init__(self) -> None:
        self.calls: list[tuple[str, int]] = []
        self.nan = False
        self.fail = False

    async def score(
        self, query: str, documents: Sequence[str], *, instruction: str | None = None
    ) -> RerankBackendResult:
        self.calls.append((query, len(documents)))
        if self.fail:
            raise RuntimeError("model down")
        values = tuple(0.9 - 0.01 * index for index, _doc in enumerate(documents))
        if self.nan:
            values = (math.nan, *values[1:])
        return RerankBackendResult(
            values, tuple(len(d) for d in documents), tuple(False for _ in documents)
        )


class CountedRestorer:
    def __init__(self, status: str = "unchanged") -> None:
        self.calls: list[str] = []
        self.status = status
        self.fail = False

    async def restore(self, texts: Sequence[str]) -> list[Any]:
        self.calls.extend(texts)
        if self.fail:
            raise RuntimeError("restorer down")
        return [SimpleNamespace(status=self.status, text=None) for _ in texts]


class Lender:
    def __init__(self, reranker: KeywordReranker, restorer: CountedRestorer) -> None:
        self.reranker_backend = reranker
        self.restorer_backend = restorer
        self.events: list[str] = []

    @asynccontextmanager
    async def reranker(self) -> AsyncIterator[Any]:
        self.events.append("reranker:enter")
        try:
            yield self.reranker_backend
        finally:
            self.events.append("reranker:exit")

    @asynccontextmanager
    async def restorer(self) -> AsyncIterator[Any]:
        self.events.append("restorer:enter")
        try:
            yield self.restorer_backend
        finally:
            self.events.append("restorer:exit")


def stack_settings(**changes: Any) -> StackSettings:
    base = StackSettings(
        windows=WindowSettings(
            max_windows=256,
        ),
        per_channel_limit=50,
        rrf_k=60,
        channel_weights={"dense": 1.0, "lexical": 0.5},
        fused_pool_size=4,
        pool_sizes={"whole_only": 2, "restored_only": 0},
        restored_prompt_scoring="original_only",
        sent_concepts=5,
        reranker_timeout_seconds=5.0,
        restorer_timeout_seconds=5.0,
    )
    return replace(base, **changes)


class World:
    def __init__(self, project_tmp: Path, **changes: Any) -> None:
        records = []
        for concept_id, label, _ in CONCEPTS:
            records += simple_records(
                concept_id, label, description=None, asset_id=f"asset-{concept_id}"
            )
        catalogue = catalogue_of(records)
        by_id = {concept_id: vector for concept_id, _, vector in CONCEPTS}
        vectors = [by_id[item.concept_id] for item in catalogue.concepts]
        settings_ = retrieval_settings(project_tmp, **FOLDED)
        snapshot, retrieval = stage_catalogue_snapshot(
            catalogue, vectors, settings_, snapshot_path=project_tmp / "stack.sqlite"
        )
        self.active = ActiveCatalogue(catalogue, snapshot, WindowScorer(snapshot, retrieval))
        self.embedder = KeywordEmbedder()
        self.reranker = KeywordReranker()
        self.restorer = CountedRestorer()
        self.lender = Lender(self.reranker, self.restorer)
        self.stack = ConceptRetrievalStack(
            self.active, stack_settings(**changes), self.embedder, self.lender
        )

    def run(self, prompt: str, *, model_quotes: Sequence[str] | None = None) -> Any:
        quotes = SCRIPTED_MENTIONS.get(prompt) if model_quotes is None else model_quotes
        return asyncio.run(self.stack.run(prompt, model_quotes=quotes))


@pytest.fixture
def world(project_tmp: Path) -> Any:
    built = World(project_tmp)
    yield built
    built.active.close()


def make(project_tmp: Path, **changes: Any) -> World:
    return World(project_tmp, **changes)


def test_plain_candidates_are_ranked_and_carry_spans(world: World) -> None:
    prompt = "a bowl of pho and rice"
    result = world.run(prompt)
    assert result.refusal is None
    by_id = {item.concept_id: item for item in result.candidates}
    assert {"pho", "rice"} <= set(by_id)
    normalized = normalize_query(prompt).text
    for name in ("pho", "rice"):
        item = by_id[name]
        assert item.origin == "plain"
        assert item.spans
        assert all(0 <= start < end <= len(normalized) for start, end in item.spans)
        assert any(name in normalized[start:end] for start, end in item.spans)
        assert -1.0 <= item.raw_cosine <= 1.0 and math.isfinite(item.probability)
    ranks = [item.rank for item in result.candidates]
    assert ranks == sorted(set(ranks))
    assert [item.concept_id for item in result.candidates][:2] == ["pho", "rice"]
    assert world.embedder.calls and world.reranker.calls
    assert world.lender.events == ["reranker:enter", "reranker:exit"]


def test_the_sent_cap_limits_the_candidates_in_rank_order(project_tmp: Path) -> None:
    built = make(project_tmp, sent_concepts=1)
    try:
        result = built.run("a bowl of pho and rice")
        assert [item.concept_id for item in result.candidates] == ["pho"]
    finally:
        built.active.close()


def test_a_refused_mention_plan_is_returned_without_any_model_call(world: World) -> None:
    result = world.run("...")  # no letter or digit: no window to retrieve from
    assert (result.candidates, result.refusal) == ((), "no_mentions")
    assert not world.embedder.calls and not world.reranker.calls and not world.lender.events


def test_a_negated_concept_is_retrieved_like_any_other_with_its_span(project_tmp: Path) -> None:
    """The stack is negation-blind: it states no polarity and cuts no window for a negation."""

    built = make(project_tmp, fused_pool_size=4)
    try:
        prompt = "a bowl of pho but no onion"
        result = built.run(prompt)
        by_id = {item.concept_id: item for item in result.candidates}
        assert {"pho", "onion"} <= set(by_id)
        normalized = normalize_query(prompt).text
        assert by_id["onion"].origin == "plain"
        assert any("onion" in normalized[start:end] for start, end in by_id["onion"].spans)
    finally:
        built.active.close()


def test_a_whole_prompt_candidate_carries_no_span(project_tmp: Path) -> None:
    built = make(
        project_tmp,
        fused_pool_size=1,
        pool_sizes={"whole_only": 2, "restored_only": 0},
    )
    try:
        result = built.run("a bowl of pho and rice")
        added = [item for item in result.candidates if item.origin == "whole_only"]
        assert added
        assert all(item.spans == () for item in added)
    finally:
        built.active.close()


def test_the_restorer_runs_only_when_a_lever_reads_it_and_the_prompt_is_eligible(
    project_tmp: Path,
) -> None:
    built = make(project_tmp, pool_sizes={"whole_only": 0, "restored_only": 2})
    try:
        built.run("a bowl of pho but no onion")
        assert built.restorer.calls == [normalize_query("a bowl of pho but no onion").text]
        built.restorer.calls.clear()
        built.run("chỉ phở bò không hành pho")
        assert built.restorer.calls == ["chỉ phở bò không hành pho"]
    finally:
        built.active.close()


class PrefetchingLender(Lender):
    """Labelled double of a lender that owns its loads (``PoolModelLender`` on a warm pool)."""

    def __init__(self, reranker: KeywordReranker, restorer: CountedRestorer) -> None:
        super().__init__(reranker, restorer)
        self.prefetched: list[dict[str, bool]] = []
        self.fail = False

    async def prefetch(self, *, restorer: bool, reranker: bool) -> None:
        self.events.append("prefetch")
        self.prefetched.append({"restorer": restorer, "reranker": reranker})
        if self.fail:
            raise RuntimeError("pool is closing")


def prefetching(project_tmp: Path, **changes: Any) -> tuple[World, PrefetchingLender]:
    built = make(project_tmp, **changes)
    lender = PrefetchingLender(built.reranker, built.restorer)
    built.stack = ConceptRetrievalStack(
        built.active, stack_settings(**changes), built.embedder, lender
    )
    return built, lender


def test_a_lender_that_owns_its_loads_is_asked_for_the_members_a_prompt_will_use(
    project_tmp: Path,
) -> None:
    built, lender = prefetching(project_tmp, pool_sizes={"whole_only": 0, "restored_only": 2})
    try:
        built.run("a bowl of pho but no onion")  # eligible: the restorer is asked for too
        built.run("chỉ phở bò không hành pho")  # accented: reranker only
        assert lender.prefetched == [
            {"restorer": True, "reranker": True},
            {"restorer": True, "reranker": True},
        ]
        assert lender.events[0] == "prefetch"  # before any model is lent
    finally:
        built.active.close()


def test_a_prompt_without_a_restorer_lever_never_prefetches_the_restorer(
    project_tmp: Path,
) -> None:
    built, lender = prefetching(project_tmp)
    try:
        built.run("a bowl of pho and rice")
        assert lender.prefetched == [{"restorer": False, "reranker": True}]
    finally:
        built.active.close()


def test_a_refused_prompt_prefetches_nothing(project_tmp: Path) -> None:
    built, lender = prefetching(project_tmp)
    try:
        assert built.run("...").refusal == "no_mentions"
        assert lender.prefetched == [] and lender.events == []
    finally:
        built.active.close()


def test_a_failing_prefetch_does_not_fail_the_retrieval(project_tmp: Path) -> None:
    built, lender = prefetching(project_tmp)
    lender.fail = True
    try:
        result = built.run("a bowl of pho and rice")
        assert result.refusal is None and result.candidates
    finally:
        built.active.close()


def test_a_cancelled_prefetch_is_a_cancellation(project_tmp: Path) -> None:
    built, lender = prefetching(project_tmp)

    async def cancelled(*, restorer: bool, reranker: bool) -> None:
        raise asyncio.CancelledError

    lender.prefetch = cancelled  # type: ignore[method-assign]
    try:
        with pytest.raises(asyncio.CancelledError):
            built.run("a bowl of pho and rice")
    finally:
        built.active.close()


def test_without_a_restorer_lever_the_restorer_is_never_lent(world: World) -> None:
    world.run("a bowl of pho and rice")
    assert not world.restorer.calls
    assert "restorer:enter" not in world.lender.events


@pytest.mark.parametrize(
    ("setup", "code"),
    [
        ("embedder_error", "embedder_failed"),
        ("embedder_short", "embedder_failed"),
        ("reranker_error", "reranker_failed"),
        ("reranker_nan", "reranker_failed"),
    ],
)
def test_a_failed_model_stage_raises_a_closed_code_and_clears_the_lexical_cache(
    world: World, setup: str, code: str
) -> None:
    if setup == "embedder_error":
        world.embedder.fail = RuntimeError("down")
    elif setup == "embedder_short":
        world.embedder.short = True
    elif setup == "reranker_error":
        world.reranker.fail = True
    else:
        world.reranker.nan = True
    with pytest.raises(StackFailureError) as caught:
        world.run("a bowl of pho and rice")
    assert caught.value.code == code
    assert not world.active.scorer._lexical
    assert world.lender.events.count("reranker:enter") == world.lender.events.count("reranker:exit")


def test_a_failed_model_stage_is_logged_once_with_its_class_and_no_text(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    import logging

    world.embedder.fail = RuntimeError("private-down-text")
    with (
        caplog.at_level(logging.WARNING, logger="image_correction.concept_pool_stack"),
        pytest.raises(StackFailureError),
    ):
        world.run("a bowl of pho and rice")
    lines = [
        r.getMessage() for r in caplog.records if r.name == "image_correction.concept_pool_stack"
    ]
    expected = "concept_stage_failed stage=embedder failure=embedder_failed"
    assert lines == [f"{expected} exception=RuntimeError code=None"]
    assert "private-down-text" not in caplog.text


def test_a_failed_restorer_raises_its_closed_code(project_tmp: Path) -> None:
    built = make(project_tmp, pool_sizes={"whole_only": 0, "restored_only": 2})
    try:
        built.restorer.fail = True
        with pytest.raises(StackFailureError) as caught:
            built.run("a bowl of pho but no onion")
        assert caught.value.code == "restorer_failed"
        assert built.lender.events == ["restorer:enter", "restorer:exit"]
    finally:
        built.active.close()


def _stage_log_lines(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [
        r.getMessage() for r in caplog.records if r.name == "image_correction.concept_pool_stack"
    ]


def test_a_failed_restorer_is_logged_once_with_its_class_and_no_text(
    project_tmp: Path, caplog: pytest.LogCaptureFixture
) -> None:
    import logging

    built = make(project_tmp, pool_sizes={"whole_only": 0, "restored_only": 2})
    try:
        built.restorer.fail = True
        with (
            caplog.at_level(logging.WARNING, logger="image_correction.concept_pool_stack"),
            pytest.raises(StackFailureError),
        ):
            built.run("a bowl of pho but no onion")
    finally:
        built.active.close()
    expected = "concept_stage_failed stage=restorer failure=restorer_failed"
    assert _stage_log_lines(caplog) == [f"{expected} exception=RuntimeError code=None"]
    assert "restorer down" not in caplog.text


def test_a_failed_reranker_is_logged_once_with_its_class_and_no_text(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    import logging

    world.reranker.fail = True
    with (
        caplog.at_level(logging.WARNING, logger="image_correction.concept_pool_stack"),
        pytest.raises(StackFailureError),
    ):
        world.run("a bowl of pho and rice")
    expected = "concept_stage_failed stage=reranker failure=reranker_failed"
    assert _stage_log_lines(caplog) == [f"{expected} exception=RuntimeError code=None"]
    assert "model down" not in caplog.text


def test_cancellation_is_never_turned_into_a_closed_code(world: World) -> None:
    world.embedder.fail = asyncio.CancelledError()
    with pytest.raises(asyncio.CancelledError):
        world.run("a bowl of pho and rice")
    assert not world.active.scorer._lexical


def test_the_whole_prompt_vector_is_embedded_once_with_the_windows(world: World) -> None:
    world.run("a bowl of pho and rice")
    (texts,) = world.embedder.calls
    assert len(texts) == len(set(texts))
    assert "a bowl of pho and rice" in texts


def test_a_cjk_prompt_without_spaces_retrieves_and_spans_stay_inside_the_text(world: World) -> None:
    prompt = "給嬰兒加上斗笠"
    result = world.run(prompt)
    assert result.refusal is None
    hit = next(item for item in result.candidates if item.concept_id == "conical")
    normalized = normalize_query(prompt).text
    assert hit.spans and all(end <= len(normalized) for _, end in hit.spans)
    assert any("斗" in normalized[start:end] for start, end in hit.spans)


@pytest.mark.parametrize(
    "spoofed",
    [
        "a bowl of \N{CYRILLIC SMALL LETTER ER}ho",
        "a bowl of ph\N{CYRILLIC SMALL LETTER O}",
        "a bowl of ph\N{GREEK SMALL LETTER OMICRON}",
        "a bowl of \N{GREEK SMALL LETTER RHO}h\N{GREEK SMALL LETTER OMICRON}",
        "a bowl of \N{CYRILLIC SMALL LETTER ER}\N{CYRILLIC SMALL LETTER SHHA}"
        "\N{CYRILLIC SMALL LETTER O}",
        "a bowl of \N{FULLWIDTH LATIN SMALL LETTER P}\N{FULLWIDTH LATIN SMALL LETTER H}"
        "\N{FULLWIDTH LATIN SMALL LETTER O}",
    ],
)
def test_mixed_script_model_quotes_keep_their_exact_evidence(world: World, spoofed: str) -> None:
    result = world.run(spoofed, model_quotes=(spoofed,))
    assert result.refusal is None
    assert all(
        spoofed[start:end] == spoofed for item in result.candidates for start, end in item.spans
    )


def test_overlapping_prompts_share_no_state(world: World) -> None:
    async def both() -> tuple[Any, Any]:
        return await asyncio.gather(
            world.stack.run("a bowl of pho and rice", model_quotes=("pho", "rice")),
            world.stack.run("fresh onion and rice", model_quotes=("onion", "rice")),
        )

    first, second = asyncio.run(both())
    assert first.candidates[0].concept_id == "pho"
    assert second.candidates[0].concept_id in {"onion", "rice"}
    assert not world.active.scorer._lexical


WORDS = st.sampled_from(
    ["pho", "rice", "onion", "bowl", "fresh", "with", "and", "斗笠", "bun", "tea"]
)


@settings(
    max_examples=40, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(prompt_words=st.lists(WORDS, min_size=1, max_size=8), cap=st.integers(1, 4))
def test_property_every_result_obeys_the_stack_invariants(
    project_tmp: Path, prompt_words: list[str], cap: int
) -> None:
    built = make(project_tmp, sent_concepts=cap)
    try:
        prompt = " ".join(prompt_words)
        result = built.run(prompt, model_quotes=(prompt,))
        normalized = normalize_query(prompt).text
        ids = [item.concept_id for item in result.candidates]
        assert len(ids) == len(set(ids)) <= cap
        assert [item.rank for item in result.candidates] == sorted(
            {i.rank for i in result.candidates}
        )
        for item in result.candidates:
            assert item.origin in {"plain", "whole_only", "restored_only"}
            if item.origin in {"whole_only", "restored_only"}:
                assert item.spans == ()
            assert all(0 <= start < end <= len(normalized) for start, end in item.spans)
    finally:
        built.active.close()
