"""R3-CONCEPT-WIRING C2: the pool loaders, their cross-checks and the model lender.

Backend factories and the pool itself are labelled doubles; the profiles are the committed
examples.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import pytest

from image_correction import concept_pool_loaders
from image_correction.concept_model_pool import load_concept_model_pool
from image_correction.concept_pool_loaders import (
    BoundedBackend,
    ConceptPoolConfigurationError,
    PoolModelLender,
    PoolProfiles,
    load_pool_profiles,
    pool_loaders,
)

ROOT = Path(__file__).resolve().parents[2]
POOL = Path("configs/services/concept-models.dev-8gb.example.yaml")


@pytest.fixture(scope="module")
def committed() -> PoolProfiles:
    pool, _ = load_concept_model_pool(ROOT, POOL)
    return load_pool_profiles(ROOT, pool, documents_per_call=75, max_prompt_characters=2000)


def test_the_committed_profiles_fit_the_a0_stack(committed: PoolProfiles) -> None:
    assert committed.reranker.service.max_documents_per_request >= 75
    assert committed.reranker.service.max_query_characters >= 2000
    assert committed.restorer.device_ids == committed.reranker.service.device_ids == ("cuda:0",)


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"documents_per_call": 81}, "max_documents_per_request"),
        ({"max_prompt_characters": 2001}, "max_query_characters"),
    ],
)
def test_a_stack_that_exceeds_the_reranker_bounds_is_refused_at_composition(
    changes: dict[str, int], message: str
) -> None:
    pool, _ = load_concept_model_pool(ROOT, POOL)
    arguments = {"documents_per_call": 75, "max_prompt_characters": 2000, **changes}
    with pytest.raises(ConceptPoolConfigurationError, match=message):
        load_pool_profiles(ROOT, pool, **arguments)


def test_a_member_on_another_device_than_the_pool_is_refused() -> None:
    pool, _ = load_concept_model_pool(ROOT, POOL)
    other = pool.model_copy(update={"device_id": "cuda:1"})
    with pytest.raises(ConceptPoolConfigurationError, match="another device"):
        load_pool_profiles(ROOT, other, documents_per_call=75, max_prompt_characters=2000)


def test_members_under_other_gpu_lease_terms_than_the_pool_are_refused() -> None:
    pool, _ = load_concept_model_pool(ROOT, POOL)
    assert pool.gpu_sharing is not None
    sharing = pool.gpu_sharing.model_copy(update={"lease_directory": "./.tmp/other-leases"})
    other = pool.model_copy(update={"gpu_sharing": sharing})
    with pytest.raises(ConceptPoolConfigurationError, match="different GPU leases"):
        load_pool_profiles(ROOT, other, documents_per_call=75, max_prompt_characters=2000)


@pytest.mark.parametrize("timeout", [59.0, 61.0])
def test_a_member_lease_timeout_other_than_the_pools_is_refused_naming_both(
    timeout: float,
) -> None:
    # The pool takes the lease for its members with its own ``gpu_sharing`` wait, so a member
    # value that differs would be tuned to no effect: both values are named, never ignored.
    pool, _ = load_concept_model_pool(ROOT, POOL)
    assert pool.gpu_sharing is not None and pool.gpu_sharing.lease_timeout_seconds == 60.0
    sharing = pool.gpu_sharing.model_copy(update={"lease_timeout_seconds": timeout})
    other = pool.model_copy(update={"gpu_sharing": sharing})
    with pytest.raises(ConceptPoolConfigurationError, match=rf"{timeout}.*60\.0|60\.0.*{timeout}"):
        load_pool_profiles(ROOT, other, documents_per_call=75, max_prompt_characters=2000)


def test_members_that_disagree_on_tf32_are_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    pool, _ = load_concept_model_pool(ROOT, POOL)
    real = concept_pool_loaders.load_restorer_profile(ROOT, Path(pool.members.restorer.profile))
    flipped = real.model_copy(
        update={"identity": real.identity.model_copy(update={"allow_tf32": True})}
    )
    monkeypatch.setattr(concept_pool_loaders, "load_restorer_profile", lambda *_: flipped)
    with pytest.raises(ConceptPoolConfigurationError, match="TF32"):
        load_pool_profiles(ROOT, pool, documents_per_call=75, max_prompt_characters=2000)


class Backend:
    def __init__(self, name: str, hang_on_close: bool = False) -> None:
        self.name = name
        self.closed = 0
        self.hang_on_close = hang_on_close

    async def aclose(self) -> None:
        self.closed += 1
        if self.hang_on_close:
            await asyncio.sleep(30)


class Factory:
    def __init__(self, name: str, *, delay: float = 0.0, hang_on_close: bool = False) -> None:
        self.name = name
        self.delay = delay
        self.hang_on_close = hang_on_close
        self.calls: list[tuple[Any, str]] = []
        self.built: list[Backend] = []

    async def __call__(self, settings: Any, *, device_id: str) -> Backend:
        self.calls.append((settings, device_id))
        if self.delay:
            await asyncio.sleep(self.delay)
        backend = Backend(self.name, self.hang_on_close)
        self.built.append(backend)
        return backend


def with_timeouts(profiles: PoolProfiles, load: float, close: float) -> PoolProfiles:
    service = profiles.reranker.service.model_copy(
        update={"load_timeout_seconds": load, "close_timeout_seconds": close}
    )
    return PoolProfiles(
        pool=profiles.pool,
        reranker=profiles.reranker.model_copy(update={"service": service}),
        restorer=profiles.restorer.model_copy(
            update={"load_timeout_seconds": load, "close_timeout_seconds": close}
        ),
    )


def test_each_loader_initialises_precision_then_calls_its_factory_on_the_pool_device(
    committed: PoolProfiles,
) -> None:
    restorer, reranker = Factory("restorer"), Factory("reranker")
    precision: list[bool] = []
    loaders = pool_loaders(
        committed,
        restorer_factory=restorer,
        reranker_factory=reranker,
        initialize_precision=precision.append,
    )

    async def body() -> tuple[Any, Any]:
        return await loaders["restorer"](), await loaders["reranker"]()

    first, second = asyncio.run(body())
    assert set(loaders) == {"restorer", "reranker"}
    assert precision == [False, False]
    assert restorer.calls == [(committed.restorer, "cuda:0")]
    assert reranker.calls == [(committed.reranker.service, "cuda:0")]
    assert isinstance(first, BoundedBackend) and first.backend.name == "restorer"
    assert second.backend.name == "reranker"


def test_a_load_that_outlasts_its_profile_timeout_fails_and_a_close_is_bounded(
    committed: PoolProfiles,
) -> None:
    profiles = with_timeouts(committed, load=0.05, close=0.05)
    slow = Factory("reranker", delay=5.0)
    hanging = Factory("restorer", hang_on_close=True)
    loaders = pool_loaders(
        profiles,
        restorer_factory=hanging,
        reranker_factory=slow,
        initialize_precision=lambda _: None,
    )

    async def body() -> None:
        with pytest.raises(TimeoutError):
            await loaders["reranker"]()
        loaded = await loaders["restorer"]()
        with pytest.raises(TimeoutError):
            await loaded.aclose()
        assert loaded.backend.closed == 1

    asyncio.run(body())


def test_a_factory_failure_propagates_without_a_backend(committed: PoolProfiles) -> None:
    class Failing:
        async def __call__(self, settings: Any, *, device_id: str) -> Backend:
            raise RuntimeError("weights missing")

    loaders = pool_loaders(
        committed,
        restorer_factory=Failing(),
        reranker_factory=Factory("reranker"),
        initialize_precision=lambda _: None,
    )
    with pytest.raises(RuntimeError, match="weights missing"):
        asyncio.run(loaders["restorer"]())


class PoolDouble:
    """Labelled double of ``ConceptModelPool``: lends a ``BoundedBackend`` per member."""

    def __init__(self) -> None:
        self.events: list[str] = []
        self.backends = {
            "restorer": BoundedBackend(Backend("restorer"), 1.0),
            "reranker": BoundedBackend(Backend("reranker"), 1.0),
        }

    async def warm(self, names: list[str]) -> None:
        self.events.append(f"warm:{','.join(names)}")

    @asynccontextmanager
    async def use(self, name: str) -> AsyncIterator[BoundedBackend]:
        self.events.append(f"{name}:enter")
        try:
            yield self.backends[name]
        finally:
            self.events.append(f"{name}:exit")

    async def aclose(self) -> None:
        self.events.append("closed")


def test_the_lender_prefetches_only_the_members_it_is_asked_for() -> None:
    pool = PoolDouble()
    lender = PoolModelLender(pool)  # type: ignore[arg-type]

    async def body() -> None:
        await lender.prefetch(restorer=True, reranker=True)
        await lender.prefetch(restorer=False, reranker=True)
        await lender.prefetch(restorer=True, reranker=False)
        await lender.prefetch(restorer=False, reranker=False)

    asyncio.run(body())
    assert pool.events == [
        "warm:restorer,reranker",
        "warm:reranker",
        "warm:restorer",
        "warm:",
    ]


def test_the_lender_unwraps_the_backend_and_releases_it_on_every_exit() -> None:
    pool = PoolDouble()
    lender = PoolModelLender(pool)  # type: ignore[arg-type]

    async def body() -> None:
        async with lender.restorer() as restorer:
            assert restorer.name == "restorer"
        with pytest.raises(RuntimeError, match="boom"):
            async with lender.reranker() as reranker:
                assert reranker.name == "reranker"
                raise RuntimeError("boom")
        await lender.aclose()

    asyncio.run(body())
    assert pool.events == [
        "restorer:enter",
        "restorer:exit",
        "reranker:enter",
        "reranker:exit",
        "closed",
    ]
