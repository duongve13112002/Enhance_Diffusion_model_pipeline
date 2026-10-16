"""Concept-retrieval model pool: restorer, reranker and embedder under one lifecycle.

User decision 388(1): on the H200 the three concept-retrieval models may stay resident
(a warm pool) under one host-lease profile with explicit RAM, VRAM and CPU budgets and an
idle timeout; the 8 GB profile keeps load-on-demand. The pool is a thin owner over the
project's ``resources.AsyncResourceManager`` (CLAUDE.md section 8 lifecycle):

* ``unload_when_idle``: each member loads on first use under its own host GPU lease and
  unloads, releasing the lease, as soon as its last user returns it;
* ``warm_pool``: one host lease covers the pool's GPU while any member is loaded; a drained
  member stays resident only while every member fits the budgets and no declared peer
  waits for the GPU, and unloads after ``idle_grace_seconds`` (the manager's idle stop).

The profile (top-level key ``concept_model_pool``) is validated before anything loads. A
warm pool whose VRAM budget exceeds the declared total of its host GPU (``configs/hosts``)
is refused, so the 8 GB host can never hold the H200 pool; nothing in source names a model
or a host. Callers supply one async loader per member they use; a member without a loader
cannot be acquired. Each loaded backend must offer ``aclose()``.
"""

from __future__ import annotations

import asyncio
import math
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Final, Literal

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictStr,
    ValidationError,
    model_validator,
)

from .config import (
    GpuSharingSettings,
    UniqueKeySafeLoader,
    WarmFootprintSettings,
    WarmPoolSettings,
    _validate_warm_residency,
    _validate_worker_warm_pool,
)
from .gpu_lease import cuda_index_of
from .resources import AsyncResourceManager, ResourceFootprint, SharedGpu, WarmBudgets

# Protocol-bound: the profile's single top-level key, the member names and the host-lease
# label the pool writes into the lease markers (gpu_ledger label grammar).
PROFILE_KEY: Final = "concept_model_pool"
MEMBERS: Final = ("restorer", "reranker", "embedder")
CONCEPT_POOL_LEASE_LABEL: Final = "concept-models"
# Wire-bound: the pool profile is a small YAML file.
_MAX_PROFILE_BYTES: Final = 65_536

Loader = Callable[[], Awaitable[Any]]


class ConceptModelPoolError(ValueError):
    """An invalid pool profile or a refused pool operation (fixed, input-free message)."""


class PoolMember(BaseModel):
    """One member: its own service profile and what it occupies when loaded."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    profile: StrictStr = Field(min_length=1)
    footprint: WarmFootprintSettings


class PoolMembers(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    restorer: PoolMember
    reranker: PoolMember
    embedder: PoolMember


class ConceptModelPoolSettings(BaseModel):
    """Validated ``concept_model_pool`` block; every key is required (decision 315)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    device_id: StrictStr
    members: PoolMembers
    gpu_sharing: GpuSharingSettings | None
    resource_residency: Literal["unload_when_idle", "warm_pool"]
    idle_grace_seconds: StrictFloat = Field(ge=0)
    allow_warm_pool: StrictBool
    warm_pool: WarmPoolSettings | None
    # Upper bound on unloading one member; a stop that takes longer fails (keeps its lease).
    teardown_seconds: StrictFloat = Field(gt=0)

    @property
    def warm(self) -> bool:
        return self.resource_residency == "warm_pool"

    @property
    def gpu_index(self) -> int | None:
        return cuda_index_of(self.device_id)

    def footprints(self) -> dict[str, WarmFootprintSettings]:
        return {name: getattr(self.members, name).footprint for name in MEMBERS}

    @model_validator(mode="after")
    def validate_pool(self) -> ConceptModelPoolSettings:
        if not math.isfinite(self.teardown_seconds):
            raise ValueError("teardown_seconds must be finite")
        index = self.gpu_index
        if self.device_id != "cpu" and (index is None or not self.device_id.startswith("cuda:")):
            raise ValueError("device_id must be cpu or cuda:<index>")
        footprints = self.footprints()
        if index is None:
            if self.gpu_sharing is not None:
                raise ValueError("a CPU pool takes no gpu_sharing block")
            if any(item.vram_bytes is not None for item in footprints.values()):
                raise ValueError("a CPU pool member cannot declare vram_bytes")
        else:
            sharing = self.gpu_sharing
            if sharing is None or sharing.mode != "host_lease" or sharing.host_service_set is None:
                # Capability: the pool implements the host-lease protocol only, and the GPU
                # total it is checked against comes from the declared host file.
                raise ValueError("a GPU pool needs a host_lease gpu_sharing with host_service_set")
            if any(item.vram_bytes is None for item in footprints.values()):
                raise ValueError("a GPU pool member must declare vram_bytes")
        warm = _validate_warm_residency(
            label="concept_model_pool",
            residency=self.resource_residency,
            idle_grace_seconds=self.idle_grace_seconds,
            allow_warm_pool=self.allow_warm_pool,
            warm_pool=self.warm_pool,
        )
        if warm:
            assert self.warm_pool is not None
            _validate_worker_warm_pool(
                self.warm_pool,
                uses_gpu=index is not None,
                workers=len(MEMBERS),
                worker_cpu_threads=max(item.cpu_threads for item in footprints.values()),
                teardown_seconds=self.teardown_seconds,
                sharing=self.gpu_sharing,
            )
            if not self.budgets().admits([_footprint(item) for item in footprints.values()]):
                raise ValueError("the pool members do not fit the warm pool budgets")
        return self

    def budgets(self) -> WarmBudgets:
        pool = self.warm_pool
        if pool is None:
            raise ConceptModelPoolError("an unload_when_idle pool has no warm budgets")
        return WarmBudgets(
            max_resident=pool.max_resident_workers,
            ram_budget_bytes=pool.ram_budget_bytes,
            vram_budget_bytes=pool.vram_budget_bytes,
            cpu_threads_budget=pool.cpu_threads_budget,
        )


def _footprint(item: WarmFootprintSettings) -> ResourceFootprint:
    return ResourceFootprint(
        ram_bytes=item.ram_bytes, vram_bytes=item.vram_bytes, cpu_threads=item.cpu_threads
    )


def _under_configs(code_root: Path, configured: str, label: str) -> Path:
    base = (code_root / "configs").resolve()
    candidate = Path(configured)
    resolved = (candidate if candidate.is_absolute() else code_root / candidate).resolve()
    if not resolved.is_relative_to(base) or not resolved.is_file():
        raise ConceptModelPoolError(f"{label} must be a file under the code root's configs/")
    return resolved


def _check_host(code_root: Path, settings: ConceptModelPoolSettings) -> None:
    """The GPU must be declared by the host file, every member must fit its total, and a
    warm pool's VRAM budget must fit it too (the 8 GB host refuses the H200 pool)."""

    from .host_service_set import HostServiceSetError, load_host_service_set

    index = settings.gpu_index
    if index is None:
        return
    sharing = settings.gpu_sharing
    assert sharing is not None and sharing.host_service_set is not None
    try:
        host = load_host_service_set(code_root, sharing.host_service_set)
    except HostServiceSetError as error:
        raise ConceptModelPoolError(f"the pool's host file is unusable: {error}") from None
    totals = {gpu.id: gpu.vram_total_bytes for gpu in host.gpus}
    if index not in totals:
        raise ConceptModelPoolError("the pool's GPU is not declared by its host file")
    total = totals[index]
    for name, item in settings.footprints().items():
        if item.vram_bytes is not None and item.vram_bytes > total:
            raise ConceptModelPoolError(f"member {name} needs more VRAM than the host GPU total")
    pool = settings.warm_pool
    if settings.warm and pool is not None and (pool.vram_budget_bytes or 0) > total:
        raise ConceptModelPoolError("the warm pool VRAM budget exceeds the host GPU total")


def load_concept_model_pool(code_root: Path, path: Path) -> tuple[ConceptModelPoolSettings, Path]:
    """Load and validate one pool profile under ``code_root/configs``."""

    resolved = _under_configs(code_root, str(path), "the concept model pool profile")
    data = resolved.read_bytes()
    if not 0 < len(data) <= _MAX_PROFILE_BYTES:
        raise ConceptModelPoolError("the concept model pool profile is empty or too large")
    try:
        raw = yaml.load(data.decode("utf-8"), Loader=UniqueKeySafeLoader)
        if not isinstance(raw, dict) or set(raw) != {PROFILE_KEY}:
            raise ConceptModelPoolError(f"the profile holds exactly one {PROFILE_KEY!r} block")
        settings = ConceptModelPoolSettings.model_validate(raw[PROFILE_KEY])
    except (UnicodeError, yaml.YAMLError, ValidationError) as error:
        raise ConceptModelPoolError(f"{path} is not a valid concept model pool: {error}") from None
    for name in MEMBERS:
        _under_configs(code_root, getattr(settings.members, name).profile, f"member {name}")
    _check_host(code_root, settings)
    return settings, resolved


class ConceptModelPool:
    """Own the members' lifecycle; ``use(name)`` lends a loaded backend.

    ``shared_leases`` replaces the host-lease view of a warm GPU pool (labelled test
    doubles); ``lease_manager`` replaces the per-load lease manager of an on-demand GPU pool.
    """

    def __init__(
        self,
        settings: ConceptModelPoolSettings,
        project_paths: Any,
        loaders: Mapping[str, Loader],
        *,
        shared_leases: Any | None = None,
        lease_manager: Any | None = None,
    ) -> None:
        unknown = set(loaders) - set(MEMBERS)
        if unknown:
            raise ConceptModelPoolError("a loader names an unknown pool member")
        self._settings = settings
        self._loaders = dict(loaders)
        self._backends: dict[str, Any] = {}
        self._held: dict[str, Any] = {}
        self._registered = False
        index = settings.gpu_index
        self._lease_manager: Any | None = None
        shared: SharedGpu | None = None
        if index is not None:
            from .gpu_lease import ExecutionGpuLeases, gpu_lease_manager_from_settings
            from .host_service_set import peer_lease_labels

            def manager_from_settings() -> Any:
                return lease_manager or gpu_lease_manager_from_settings(
                    project_paths, settings.gpu_sharing, label=CONCEPT_POOL_LEASE_LABEL
                )

            if settings.warm:
                assert settings.warm_pool is not None
                assert settings.warm_pool.contention_poll_seconds is not None
                if shared_leases is None:
                    manager = manager_from_settings()
                    manager.publish_protocol()
                    shared_leases = ExecutionGpuLeases(
                        manager,
                        (index,),
                        peer_lease_labels(
                            project_paths.root,
                            settings.gpu_sharing,
                            own_label=CONCEPT_POOL_LEASE_LABEL,
                        ),
                    )
                    on_close: Callable[[], None] | None = manager.retract_protocol
                else:
                    on_close = None
                shared = SharedGpu(
                    shared_leases, settings.warm_pool.contention_poll_seconds, on_close=on_close
                )
            else:
                self._lease_manager = manager_from_settings()
        self._manager = AsyncResourceManager(
            allow_warm_pool=settings.warm,
            idle_grace_seconds=settings.idle_grace_seconds,
            budgets=settings.budgets() if settings.warm else None,
            shared_gpu=shared,
        )

    @property
    def settings(self) -> ConceptModelPoolSettings:
        return self._settings

    async def _register(self) -> None:
        if self._registered:
            return
        self._registered = True
        footprints = self._settings.footprints()
        for name in MEMBERS:
            if name not in self._loaders:
                continue
            await self._manager.register(
                name,
                start=self._starter(name),
                stop=self._stopper(name),
                footprint=_footprint(footprints[name]) if self._settings.warm else None,
            )

    def _starter(self, name: str) -> Callable[[], Awaitable[None]]:
        async def start() -> None:
            lease = None
            index = self._settings.gpu_index
            if self._lease_manager is not None and index is not None:
                lease = await self._lease_manager.acquire_async((index,))
            try:
                self._backends[name] = await self._loaders[name]()
            except BaseException:
                if lease is not None:
                    lease.release()
                raise
            if lease is not None:
                self._held[name] = lease

        return start

    def _stopper(self, name: str) -> Callable[[], Awaitable[None]]:
        async def stop() -> None:
            backend = self._backends.pop(name, None)
            if backend is not None:
                # A close that fails or overruns keeps the member's lease (fail closed).
                await asyncio.wait_for(backend.aclose(), timeout=self._settings.teardown_seconds)
            lease = self._held.pop(name, None)
            if lease is not None:
                lease.release()

        return stop

    @asynccontextmanager
    async def use(self, name: str) -> AsyncIterator[Any]:
        """Lend member ``name``, loading it on demand; returned to the pool on exit."""

        if name not in MEMBERS or name not in self._loaders:
            raise ConceptModelPoolError(f"pool member {name!r} has no loader")
        await self._register()
        lease = await self._manager.acquire(name)
        try:
            yield self._backends[name]
        finally:
            await lease.release()

    async def snapshot(self) -> dict[str, str]:
        """Each registered member's lifecycle state (``running``, ``stopped``, ...)."""

        await self._register()
        return {name: str(state) for name, (state, _) in (await self._manager.snapshot()).items()}

    async def aclose(self) -> None:
        """Unload every member, also resident ones, and release every lease."""

        await self._manager.aclose()

    async def __aenter__(self) -> ConceptModelPool:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.aclose()


__all__ = [
    "CONCEPT_POOL_LEASE_LABEL",
    "MEMBERS",
    "PROFILE_KEY",
    "ConceptModelPool",
    "ConceptModelPoolError",
    "ConceptModelPoolSettings",
    "load_concept_model_pool",
]
