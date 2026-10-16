"""Deadline-boundary tests for the knowledge production close path (R-261)."""

from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace
from typing import Any, cast

import pytest

from image_correction import knowledge_production
from image_correction.knowledge_api import KnowledgeApiError
from image_correction.knowledge_production import ConcreteKnowledgeProductionService

_CLOSE_TIMEOUT = 5.0
_START = 100.0


class _ClosingEmbedding:
    def __init__(self) -> None:
        self.closed = False

    @property
    def supports_bounded_cancellation(self) -> bool:
        return True

    async def embed(self, input_texts: tuple[str, ...], *, input_kind: str) -> Any:
        raise AssertionError("close must not embed")

    async def close(self) -> None:
        await asyncio.sleep(0)
        self.closed = True


def _service(embedding: _ClosingEmbedding) -> ConcreteKnowledgeProductionService:
    service = object.__new__(ConcreteKnowledgeProductionService)
    service._lock = asyncio.Lock()
    service._build_task = None
    service._state = cast(Any, SimpleNamespace(build_id=None))
    service._retrieval_tasks = set()
    service._close_timeout_seconds = _CLOSE_TIMEOUT
    service._embeddings = cast(Any, embedding)
    return service


@pytest.mark.asyncio
async def test_close_drain_ending_exactly_at_deadline_is_a_cancellation_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    loop = asyncio.get_running_loop()
    now = [_START]
    monkeypatch.setattr(loop, "time", lambda: now[0])
    embedding = _ClosingEmbedding()
    service = _service(embedding)
    retrieval = asyncio.create_task(asyncio.sleep(3600))
    service._retrieval_tasks.add(retrieval)

    async def drain_to_deadline(task: asyncio.Task[list[object]]) -> list[object]:
        result = await task
        now[0] = _START + _CLOSE_TIMEOUT
        return result

    monkeypatch.setattr(knowledge_production, "wait_non_abandonable_task", drain_to_deadline)
    with pytest.raises(KnowledgeApiError) as error:
        await service._run_close()
    assert error.value.code == "production_cancellation_contract_broken"
    # The provider keeps a full close budget; a zero budget would cancel it before it ran.
    assert embedding.closed is True


@pytest.mark.asyncio
async def test_close_drain_inside_deadline_is_clean(monkeypatch: pytest.MonkeyPatch) -> None:
    loop = asyncio.get_running_loop()
    now = [_START]
    monkeypatch.setattr(loop, "time", lambda: now[0])
    embedding = _ClosingEmbedding()
    service = _service(embedding)
    retrieval = asyncio.create_task(asyncio.sleep(3600))
    service._retrieval_tasks.add(retrieval)

    async def drain_early(task: asyncio.Task[list[object]]) -> list[object]:
        result = await task
        now[0] = _START + _CLOSE_TIMEOUT / 2
        return result

    monkeypatch.setattr(knowledge_production, "wait_non_abandonable_task", drain_early)
    await service._run_close()
    assert embedding.closed is True


@pytest.mark.asyncio
async def test_monotonic_deadline_ignores_the_loop_clock_origin(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    loop = asyncio.get_running_loop()
    real_time = loop.time
    monkeypatch.setattr(loop, "time", lambda: real_time() + 1_000_000.0)
    deadline = time.monotonic() + 30.0
    async with knowledge_production._timeout_at_monotonic(deadline):
        await asyncio.sleep(0)


@pytest.mark.asyncio
async def test_monotonic_deadline_at_or_past_now_times_out() -> None:
    with pytest.raises(TimeoutError):
        async with knowledge_production._timeout_at_monotonic(time.monotonic() - 1.0):
            await asyncio.sleep(10)
