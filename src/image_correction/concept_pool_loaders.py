"""Pool members of the knowledge service's concept stack (C2): the reranker and the restorer.

``ConceptModelPool`` (decisions 388 and 399) owns the lifecycle; this module supplies what it
loads. Each loader calls the exact backend factory the evaluation harness used, bounded by the
member profile's own load and close timeouts, and returns a ``BoundedBackend`` the pool can close
within its teardown bound. The pool, not the loader, takes the host GPU lease, so a loader never
acquires one and a failed load releases it.

Why these two are in-process members: no served ``rerank-v1`` or restorer process exists in the
repository (decision 411 keeps both in process; a served route would return through a new
decision), and decision 399 approved exactly this pool. The embedder is not a member: the
knowledge service reaches the external ``embed-serve`` through its own embedding runtime
(decision 364(3)). ``PoolModelLender`` is the ``ModelLender`` port of the stack over the pool.
Both members declare ``resources`` (``pool_member_resources``); their release proof is the
pool's allocator-zero check once the last model has closed (``ConceptModelPool``).
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from image_correction.concept_model_pool import ConceptModelPool, ConceptModelPoolSettings
from image_correction.diacritics_restoration import RestorerSettings, load_restorer_profile
from image_correction.reranker import RerankerProfile, load_reranker_profile

BackendFactory = Callable[..., Awaitable[Any]]
PrecisionInitializer = Callable[[bool], None]


class ConceptPoolConfigurationError(ValueError):
    """The pool, reranker and restorer profiles do not fit the concept stack."""


@dataclass(frozen=True)
class PoolProfiles:
    """The validated profiles one concept pool is built from."""

    pool: ConceptModelPoolSettings
    reranker: RerankerProfile
    restorer: RestorerSettings


class BoundedBackend:
    """A loaded backend, closed within its member profile's close timeout."""

    def __init__(self, backend: Any, close_timeout_seconds: float) -> None:
        self.backend = backend
        self._close_timeout = close_timeout_seconds

    async def aclose(self) -> None:
        await asyncio.wait_for(self.backend.aclose(), timeout=self._close_timeout)


def lease_terms(sharing: Any) -> tuple[str, str, float | None] | None:
    """What a GPU lease is taken with: mode, directory and wait (``None`` without a lease).

    The pool takes the lease for its members with its own ``gpu_sharing``; a member's
    ``gpu_lease`` drives only the standalone evaluation harness. The two must agree, so no
    deployment value is tuned to no effect (``host_service_set`` is the pool's alone).
    """

    if sharing is None:
        return None
    return (sharing.mode, sharing.lease_directory, sharing.lease_timeout_seconds)


def lease_mismatch_message(member: str, pool_terms: Any, member_sharing: Any) -> str:
    """The refusal for a member whose lease terms differ from the pool's, naming both."""

    return (
        f"the model pool and its {member} use different GPU leases: pool {pool_terms} against "
        f"member {lease_terms(member_sharing)} (mode, lease_directory, lease_timeout_seconds); "
        "the pool's gpu_sharing takes the lease, so the member's gpu_lease must equal it"
    )


def load_pool_profiles(
    code_root: Path,
    pool: ConceptModelPoolSettings,
    *,
    documents_per_call: int,
    max_prompt_characters: int,
) -> PoolProfiles:
    """The member profiles of ``pool``, checked against the stack's needs.

    Refuses what would fail per request: a pool larger than one reranker call carries, a prompt
    longer than the reranker's query bound, a member on another device than the pool, a member
    under another GPU lease than the pool, or two members with different TF32 policies (one
    process owns one precision baseline).
    """

    reranker = load_reranker_profile(code_root, Path(pool.members.reranker.profile))
    restorer = load_restorer_profile(code_root, Path(pool.members.restorer.profile))
    service = reranker.service
    if documents_per_call > service.max_documents_per_request:
        raise ConceptPoolConfigurationError(
            "the pools the stack scores exceed the reranker max_documents_per_request"
        )
    if max_prompt_characters > service.max_query_characters:
        raise ConceptPoolConfigurationError(
            "max_prompt_characters exceeds the reranker max_query_characters"
        )
    for name, devices in (("reranker", service.device_ids), ("restorer", restorer.device_ids)):
        if devices != (pool.device_id,):
            raise ConceptPoolConfigurationError(
                f"the {name} runs on another device than the model pool"
            )

    expected = lease_terms(pool.gpu_sharing)
    for name, sharing in (("reranker", service.gpu_sharing), ("restorer", restorer.gpu_sharing)):
        if lease_terms(sharing) != expected:
            raise ConceptPoolConfigurationError(lease_mismatch_message(name, expected, sharing))
    if service.identity.allow_tf32 != restorer.identity.allow_tf32:
        raise ConceptPoolConfigurationError("the pool members disagree on the TF32 policy")
    return PoolProfiles(pool=pool, reranker=reranker, restorer=restorer)


def cuda_allocated_bytes(index: int) -> int | None:
    """Tensor bytes the CUDA allocator holds on device ``index``; ``None`` when unknown.

    The ``AllocatorProbe`` of a pool with real members (imported only when serving). A process
    without torch, or without a CUDA device ``index``, answers ``None``, which proves nothing.
    """

    import importlib

    try:
        torch = importlib.import_module("torch")
        cuda = torch.cuda
        if not cuda.is_available() or index >= cuda.device_count():
            return None
        allocated = cuda.memory_allocated(index)
    except Exception:
        return None
    return allocated if type(allocated) is int else None


def default_factories(root: Path, code_root: Path) -> tuple[BackendFactory, BackendFactory]:
    """The Transformers factories the evaluation harness used (imported only when serving)."""

    from image_correction.diacritics_restorer_backend import TransformersRestorerBackendFactory
    from image_correction.qwen_reranker_backend import TransformersQwenRerankerBackendFactory

    return (
        TransformersRestorerBackendFactory(root, manifest_root=code_root),
        TransformersQwenRerankerBackendFactory(root, manifest_root=code_root),
    )


def pool_loaders(
    profiles: PoolProfiles,
    *,
    restorer_factory: BackendFactory,
    reranker_factory: BackendFactory,
    initialize_precision: PrecisionInitializer,
) -> dict[str, Callable[[], Awaitable[Any]]]:
    """The ``ConceptModelPool`` loaders of the restorer and the reranker.

    ``initialize_precision`` sets the process's one TF32 baseline before the first model import
    (the pool members agree on the policy, checked by ``load_pool_profiles``).
    """

    restorer = profiles.restorer
    service = profiles.reranker.service
    device_id = profiles.pool.device_id

    async def load_restorer() -> BoundedBackend:
        initialize_precision(restorer.identity.allow_tf32)
        loaded = await asyncio.wait_for(
            restorer_factory(restorer, device_id=device_id), timeout=restorer.load_timeout_seconds
        )
        return BoundedBackend(loaded, restorer.close_timeout_seconds)

    async def load_reranker() -> BoundedBackend:
        initialize_precision(service.identity.allow_tf32)
        loaded = await asyncio.wait_for(
            reranker_factory(service, device_id=device_id), timeout=service.load_timeout_seconds
        )
        return BoundedBackend(loaded, service.close_timeout_seconds)

    return {"restorer": load_restorer, "reranker": load_reranker}


class PoolModelLender:
    """``ModelLender`` over a ``ConceptModelPool``: lends the unwrapped backend of one member."""

    def __init__(self, pool: ConceptModelPool) -> None:
        self._pool = pool

    @property
    def model_pool(self) -> ConceptModelPool:
        return self._pool

    @asynccontextmanager
    async def restorer(self) -> AsyncIterator[Any]:
        async with self._pool.use("restorer") as bounded:
            yield bounded.backend

    @asynccontextmanager
    async def reranker(self) -> AsyncIterator[Any]:
        async with self._pool.use("reranker") as bounded:
            yield bounded.backend

    async def prefetch(self, *, restorer: bool, reranker: bool) -> None:
        """Start the pool-owned loads of the members a prompt will use (no-op when on demand)."""

        names = [
            name for name, wanted in (("restorer", restorer), ("reranker", reranker)) if wanted
        ]
        await self._pool.warm(names)

    async def aclose(self) -> None:
        await self._pool.aclose()


__all__ = [
    "BackendFactory",
    "BoundedBackend",
    "ConceptPoolConfigurationError",
    "PoolModelLender",
    "PoolProfiles",
    "PrecisionInitializer",
    "cuda_allocated_bytes",
    "default_factories",
    "load_pool_profiles",
    "pool_loaders",
]
