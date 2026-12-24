"""Concept-retrieval model pool: restorer, reranker and embedder under one lifecycle.

User decision 388(1): on the H200 the concept-retrieval models may stay resident (a warm
pool) under one host-lease profile with explicit RAM, VRAM and CPU budgets and an idle
timeout; the 8 GB profile keeps load-on-demand. Each member is charged its own profile's cap
(the loader refuses less), so the members that fit the budgets together stay resident. A load
that would not fit unloads idle members, least recently used first, and is refused by name
only when members in use (or a failed unload) still block it. Admission is two-phase: the
budget is reserved under a short lock, the load itself runs outside it, so a resident member
is served while another loads; a request blocked only by a load in flight waits for it for at
most ``load_wait_seconds``, then is refused by name. The pool is a thin owner over the
project's ``resources.AsyncResourceManager`` (CLAUDE.md section 8 lifecycle):

* ``unload_when_idle``: each member loads on first use under its own host GPU lease and
  unloads, releasing the lease, as soon as its last user returns it;
* ``warm_pool``: one host lease covers the pool's GPU while any member is loaded; a drained
  member stays resident only while every member fits the budgets and no declared peer
  waits for the GPU, and unloads after ``idle_grace_seconds`` (the manager's idle stop).

A warm pool owns its loads (R3-CONCEPT-BUDGET). A cold member loads in one pool-owned task per
member (single flight), not in the task of the request that found it cold, so a request that
runs out of its deadline leaves and the load still finishes; the next request is served warm.
The load is bounded by the member profile's ``load_timeout_seconds`` and the host lease wait,
never by a request. A failed load stops the member, frees its budget and lease, and reaches
every waiter as one pool error; nothing retries in the background. ``aclose`` cancels and awaits
the owned loads before it stops the members. The on-demand pool loads for one request (decision
383: no heavy model is loaded for a caller that has gone): a caller that leaves does not wait, and
the pool winds its load down. A load that already runs in a thread is joined and its backend
closed; the member keeps its host GPU lease until then.

The profile (top-level key ``concept_model_pool``) is validated before anything loads. A
warm pool whose VRAM budget exceeds the declared total of its host GPU (``configs/hosts``)
is refused, so the 8 GB host can never hold the H200 pool; nothing in source names a model
or a host. Callers supply one async loader per member they use; a member without a loader
cannot be acquired. Each loaded backend must offer ``aclose()``.
"""

from __future__ import annotations

import asyncio
import math
import time
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable, Collection, Iterable, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass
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
from .gpu_lease import CONCEPT_POOL_LEASE_LABEL, GpuLeaseManager, cuda_index_of
from .resource_settings import ResourceSettings
from .resources import (
    AsyncResourceLease,
    AsyncResourceManager,
    ResourceFootprint,
    ResourceLifecycleError,
    ResourceState,
    SharedGpu,
    WarmBudgets,
)

# Protocol-bound: the profile's single top-level key and the member names. The host-lease label
# the pool writes into the lease markers lives in ``gpu_lease`` (peers resolve it from a host file).
PROFILE_KEY: Final = "concept_model_pool"
MEMBERS: Final = ("restorer", "reranker", "embedder")
# Wire-bound: the pool profile is a small YAML file.
_MAX_PROFILE_BYTES: Final = 65_536
# Safety-bound: ``events`` is an in-process diagnostic log kept for the life of the process, so
# it keeps the newest entries only (a persistent load failure retried by every request must not
# grow memory without limit). Not a deployment choice: no decision depends on an old entry.
_EVENT_LOG_LIMIT: Final = 256

Loader = Callable[[], Awaitable[Any]]
# CUDA index -> tensor bytes the allocator holds on it (``None``: unknown, proves nothing).
AllocatorProbe = Callable[[int], int | None]


class ConceptModelPoolError(ValueError):
    """An invalid pool profile or a refused pool operation (fixed, input-free message)."""


@dataclass(frozen=True)
class _Wait:
    """A load blocked only by loads in flight; ``message`` is the refusal if none settles."""

    message: str


def _blocker_label(state: ResourceState, loading: bool) -> str:
    if loading:
        return "loading"
    return "in use" if state is ResourceState.RUNNING else str(state)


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

    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)

    device_id: StrictStr
    members: PoolMembers
    gpu_sharing: GpuSharingSettings | None
    resource_residency: Literal["unload_when_idle", "warm_pool"]
    idle_grace_seconds: StrictFloat = Field(ge=0)
    allow_warm_pool: StrictBool
    warm_pool: WarmPoolSettings | None
    # Upper bound on unloading one member; a stop that takes longer fails (keeps its lease).
    teardown_seconds: StrictFloat = Field(gt=0)
    # Upper bound on how long a warm-pool request waits for another member's in-flight load
    # before it is refused by name; set to the longest member load timeout.
    load_wait_seconds: StrictFloat = Field(gt=0)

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
        if not math.isfinite(self.load_wait_seconds):
            raise ValueError("load_wait_seconds must be finite")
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
            # Every member must fit alone; which members may be resident together is the
            # run-time rule (``resident_shortfall``, enforced by ``ConceptModelPool.use``), because
            # the members' own caps need not add up to the approved budget (decision 388).
            for name in MEMBERS:
                shortfall = self.resident_shortfall((name,))
                if shortfall is not None:
                    raise ValueError(
                        f"member {name} does not fit the warm pool budgets ({shortfall})"
                    )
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

    def resident_shortfall(self, names: Iterable[str]) -> str | None:
        """The first warm budget the members ``names`` exceed when loaded together, or None."""

        footprints = self.footprints()
        return exceeded_budget(self.budgets(), [_footprint(footprints[name]) for name in names])


def _footprint(item: WarmFootprintSettings) -> ResourceFootprint:
    return ResourceFootprint(
        ram_bytes=item.ram_bytes, vram_bytes=item.vram_bytes, cpu_threads=item.cpu_threads
    )


def exceeded_budget(budgets: WarmBudgets, resident: Collection[ResourceFootprint]) -> str | None:
    """Name the first budget a resident set exceeds, or None when ``budgets.admits`` it.

    Same arithmetic as ``WarmBudgets.admits`` (a property test keeps them equal), so a
    refusal can say which budget is short.
    """

    if len(resident) > budgets.max_resident:
        return "max_resident_workers"
    if sum(item.ram_bytes for item in resident) > budgets.ram_budget_bytes:
        return "ram_budget_bytes"
    if sum(item.cpu_threads for item in resident) > budgets.cpu_threads_budget:
        return "cpu_threads_budget"
    gpu = [item.vram_bytes for item in resident if item.vram_bytes is not None]
    if budgets.vram_budget_bytes is None:
        return "vram_budget_bytes" if gpu else None
    return "vram_budget_bytes" if sum(gpu) > budgets.vram_budget_bytes else None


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

    from .host_service_set import (
        HostServiceSetError,
        load_host_service_set,
        validate_pool_host_members,
    )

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
    # A host that lists the reranker and the restorer admits their byte claims beside its
    # other members (decision 411); one that lists neither declares no claim for the pool.
    try:
        validate_pool_host_members(
            code_root,
            sharing.host_service_set,
            lease_directory=sharing.lease_directory,
            reranker_profile=settings.members.reranker.profile,
            restorer_profile=settings.members.restorer.profile,
        )
    except HostServiceSetError as error:
        raise ConceptModelPoolError(f"the pool's host set is refused: {error}") from None


@dataclass(frozen=True, slots=True)
class _MemberCaps:
    """What a member's own profile caps it at; None where the profile states no figure."""

    ram_bytes: int
    vram_bytes: int | None
    cpu_threads: int | None


def _member_caps(name: str, profile: Path, code_root: Path) -> _MemberCaps:
    if name == "restorer":
        from .diacritics_restoration import load_restorer_profile

        return _resource_caps(load_restorer_profile(code_root, profile).resources)
    if name == "reranker":
        from .reranker import load_reranker_profile

        return _resource_caps(load_reranker_profile(code_root, profile).service.resources)
    data = profile.read_bytes()
    if not 0 < len(data) <= _MAX_PROFILE_BYTES:
        raise ConceptModelPoolError("the profile is empty or too large")
    raw = yaml.load(data.decode("utf-8"), Loader=UniqueKeySafeLoader)
    return _resource_caps(ResourceSettings.model_validate(raw["embedding"]["engine"]["resources"]))


def _resource_caps(resources: ResourceSettings) -> _MemberCaps:
    # The per-GPU reserve is a ledger admission margin, not model residency: not charged here.
    vram = (
        sum(resources.gpu_vram_budget_bytes.values()) * resources.workers_per_gpu
        if resources.device == "cuda"
        else None
    )
    return _MemberCaps(resources.ram_budget_bytes, vram, resources.cpu_threads)


def _check_members(code_root: Path, settings: ConceptModelPoolSettings) -> None:
    """A member's declared footprint may not be below what its own profile lets it use.

    The footprints are the budget arithmetic's input; a smaller figure than the member's
    own cap would let the pool admit more than the member may occupy. Charging more is a
    pool choice and stays allowed while the member fits the budgets alone.
    """

    for name in MEMBERS:
        member = getattr(settings.members, name)
        profile = _under_configs(code_root, member.profile, f"member {name}")
        try:
            caps = _member_caps(name, profile, code_root)
        except (ValueError, OSError, KeyError, TypeError, yaml.YAMLError) as error:
            raise ConceptModelPoolError(f"member {name} profile is unusable: {error}") from None
        footprint = member.footprint
        for field, declared, cap in (
            ("ram_bytes", footprint.ram_bytes, caps.ram_bytes),
            ("vram_bytes", footprint.vram_bytes, caps.vram_bytes),
            ("cpu_threads", footprint.cpu_threads, caps.cpu_threads),
        ):
            if declared is not None and cap is not None and declared < cap:
                raise ConceptModelPoolError(
                    f"member {name} {field} {declared} is below the {cap} its member profile allows"
                )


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
    _check_members(code_root, settings)
    _check_host(code_root, settings)
    return settings, resolved


@dataclass(frozen=True, slots=True)
class PoolEvent:
    """One eviction decision: ``member`` was idle and unloaded (or failed to) for ``for_member``
    because the warm budget ``reason`` was short."""

    kind: Literal["evicted", "eviction_failed", "load_failed"]
    member: str
    for_member: str
    reason: str


class _OwnedLoad:
    """One pool-owned load: ``loaded`` resolves once the member runs; ``lease`` is the load's own
    lease until a waiting caller takes it over (``waiters`` counts the callers still waiting,
    ``drained`` wakes the load when one has claimed it or none is left)."""

    task: asyncio.Task[None]

    def __init__(self, loaded: asyncio.Future[None], drained: asyncio.Event) -> None:
        self.loaded = loaded
        self.drained = drained
        self.waiters = 0
        self.lease: AsyncResourceLease | None = None


@dataclass(frozen=True, slots=True)
class ConceptPoolLifecycle:
    loaded: bool
    loading: bool
    stranded: bool
    fault_code: str | None
    released: bool
    load_timings: tuple[tuple[int, float], ...]


class ConceptModelPool:
    """Own the members' lifecycle; ``use(name)`` lends a loaded backend.

    ``shared_leases`` replaces the host-lease view of a warm GPU pool (labelled test
    doubles); ``lease_manager`` replaces the per-load lease manager of an on-demand GPU pool.
    A GPU pool needs ``project_paths`` and re-checks the host GPU total against its footprints
    and budget (the loader does too); ``code_root`` names where ``configs/hosts`` lives when it
    is not the project root. A warm pool admits a load only while the loaded members fit the
    warm budgets together (decision 388 sets the budget, the members' own caps decide how many
    fit): idle members are unloaded, least recently used first, until the load fits, and a load
    that members in use (or a failed unload) still block is refused by name. Each unload is
    recorded in ``events``.
    """

    def __init__(
        self,
        settings: ConceptModelPoolSettings,
        project_paths: Any,
        loaders: Mapping[str, Loader],
        *,
        shared_leases: Any | None = None,
        lease_manager: Any | None = None,
        code_root: Path | None = None,
        allocator_probe: AllocatorProbe | None = None,
    ) -> None:
        unknown = set(loaders) - set(MEMBERS)
        if unknown:
            raise ConceptModelPoolError("a loader names an unknown pool member")
        # One root serves the host file, the member profiles and the peer labels. A pool with
        # no root (a CPU pool built without paths) has no profile files to check.
        root: Path | None = code_root or (None if project_paths is None else project_paths.root)
        if settings.gpu_index is not None:
            if project_paths is None:
                raise ConceptModelPoolError("a GPU pool needs the project paths")
            assert root is not None
            _check_host(root, settings)
        if root is not None:
            _check_members(root, settings)
        self._settings = settings
        self._allocator_probe = allocator_probe
        self._loaders = dict(loaders)
        self._backends: dict[str, Any] = {}
        self._held: dict[str, Any] = {}
        self._registered = False
        # Serializes the admission decision (budget check, eviction, reservation); a load runs
        # outside it so a resident member is never queued behind another member's load.
        self._admission = asyncio.Lock()
        # Members whose load was admitted and has not settled, counted per request: charged to
        # the budget and never evicted until the load ends (success, failure or cancellation).
        self._reserved: dict[str, int] = {}
        self._reservation_released = asyncio.Event()
        # The pool-owned load of each cold member of a warm pool (single flight), and whether the
        # pool still accepts work.
        self._loads: dict[str, _OwnedLoad] = {}
        # The unsettled loads of an on-demand pool, also those whose caller has left.
        self._on_demand: dict[asyncio.Task[AsyncResourceLease], str] = {}
        self._load_timings: dict[str, tuple[int, float]] = {}
        self._borrowers = 0
        self._closed = False
        # Least-recently-used order of the members (a counter, not a clock) and the eviction log.
        self._clock = 0
        self._used: dict[str, int] = {}
        self._events: deque[PoolEvent] = deque(maxlen=_EVENT_LOG_LIMIT)
        index = settings.gpu_index
        self._lease_manager: Any | None = None
        self._declaration: GpuLeaseManager | None = None
        shared: SharedGpu | None = None
        if index is not None:
            from .gpu_lease import ExecutionGpuLeases, gpu_lease_manager_from_settings
            from .host_service_set import peer_lease_protocols

            def manager_from_settings() -> Any:
                return lease_manager or gpu_lease_manager_from_settings(
                    project_paths, settings.gpu_sharing, label=CONCEPT_POOL_LEASE_LABEL
                )

            if settings.warm:
                assert settings.warm_pool is not None
                assert settings.warm_pool.contention_poll_seconds is not None
                assert root is not None
                if shared_leases is None:
                    manager = manager_from_settings()
                    if isinstance(manager, GpuLeaseManager):
                        self._declaration = manager
                    shared_leases = ExecutionGpuLeases(
                        manager,
                        (index,),
                        peer_lease_protocols(
                            root,
                            settings.gpu_sharing,
                            own_label=CONCEPT_POOL_LEASE_LABEL,
                            gpu_ids=(index,),
                        ),
                    )
                shared = SharedGpu(shared_leases, settings.warm_pool.contention_poll_seconds)
            else:
                self._lease_manager = manager_from_settings()
                if isinstance(self._lease_manager, GpuLeaseManager):
                    self._declaration = self._lease_manager
        self._manager = AsyncResourceManager(
            allow_warm_pool=settings.warm,
            idle_grace_seconds=settings.idle_grace_seconds,
            budgets=settings.budgets() if settings.warm else None,
            shared_gpu=shared,
        )

    @property
    def settings(self) -> ConceptModelPoolSettings:
        return self._settings

    def start(self) -> None:
        """Activate the pool's host declaration without loading any model."""
        self._require_open()
        if self._declaration is not None:
            self._declaration.publish_protocol()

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
            index = self._settings.gpu_index
            if self._lease_manager is not None and index is not None:
                # Held from the moment it is taken: a load that fails (or is cancelled or times
                # out) may have put bytes on the GPU, so the manager's cleanup stop proves the
                # allocator before this lease goes back to a peer.
                self._held[name] = await self._lease_manager.acquire_async((index,))
            started = time.monotonic()
            self._backends[name] = await self._loaders[name]()
            total, _ = self._load_timings.get(name, (0, 0.0))
            self._load_timings[name] = total + 1, time.monotonic() - started

        return start

    def _stopper(self, name: str) -> Callable[[], Awaitable[None]]:
        async def stop() -> None:
            # Forget the backend and free the GPU only after its close succeeded: a failed close
            # leaves the member and its lease in place, so the retry (next use or ``aclose``)
            # closes the same backend before any peer can take the GPU.
            backend = self._backends.get(name)
            if backend is not None:
                try:
                    await asyncio.wait_for(
                        backend.aclose(), timeout=self._settings.teardown_seconds
                    )
                except Exception as error:
                    raise ConceptModelPoolError(
                        f"pool member {name!r} did not close and keeps its GPU lease"
                    ) from error
                del self._backends[name]
            self._prove_allocator_zero(name)
            lease = self._held.get(name)
            if lease is not None:
                lease.release()
                del self._held[name]

        return stop

    def _prove_allocator_zero(self, name: str) -> None:
        """The members' ``allocator_zero_on_drain`` release proof (``pool_member_resources``).

        Two members share this process, so zero is provable only once the last model is closed
        and no other member's load is in flight (a warm load holds a reservation from admission
        on; an on-demand load is serialized behind the host lease this stop still holds). The
        stopping member's own reservation does not count: when its load failed, the reservation
        lasts until the load task ends and the bytes it left are what the proof is about. A probe
        that answers anything but an integer zero keeps the member's lease: a peer must not take
        a GPU whose release is unproven. The check runs on every stop, including the cleanup
        after a failed, timed-out or cancelled load, so a retry repeats it. An on-demand member
        that never took its lease (the wait timed out) has nothing to release and is not probed.
        """

        index = self._settings.gpu_index
        probe = self._allocator_probe
        if index is None or probe is None or self._backends:
            return
        if any(member != name for member in self._reserved):
            return
        if self._lease_manager is not None and name not in self._held:
            return
        allocated = probe(index)
        if type(allocated) is not int or allocated != 0:
            raise ConceptModelPoolError(
                f"pool member {name!r} closed but the GPU allocator did not return to zero; "
                "it keeps its GPU lease"
            )

    @asynccontextmanager
    async def use(self, name: str) -> AsyncIterator[Any]:
        """Lend member ``name``, loading it on demand; returned to the pool on exit."""

        if name not in MEMBERS or name not in self._loaders:
            raise ConceptModelPoolError(f"pool member {name!r} has no loader")
        self.start()
        await self._register()
        lease = await self._lease(name)
        self._touch(name)
        backend = self._backends.get(name)
        self._borrowers += 1
        try:
            if backend is None:
                # ``aclose`` stopped the member between the end of its load and this turn.
                raise ConceptModelPoolError(f"pool member {name!r} was closed before it was used")
            yield backend
            # ``aclose`` stops a member even under a lease; the use is then not a result to
            # trust. Checked before the release, which itself unloads an on-demand member.
            if self._backends.get(name) is not backend:
                raise ConceptModelPoolError(f"pool member {name!r} was closed while it was in use")
        finally:
            try:
                await lease.release()
                self._touch(name)
            except ResourceLifecycleError as error:
                if not self._closed:
                    raise
                # ``aclose`` took this lease back and is still stopping the member.
                raise ConceptModelPoolError(
                    f"pool member {name!r} was closed while it was in use"
                ) from error
            finally:
                self._borrowers -= 1

    async def _lease(self, name: str) -> AsyncResourceLease:
        """Lease ``name``; a load is admitted under the lock but runs outside it.

        A resident member is leased at once. In a warm pool a cold one is loaded by the pool's
        own task (``_owned_load``) while other requests proceed, and this caller only waits for
        it: its deadline or cancellation ends the wait, never the load. The on-demand pool loads
        for this caller alone (``_load_on_demand``).
        """

        if not self._settings.warm:
            await self._refuse_stranded_peer(name)
            return await self._load_on_demand(name)
        lease = await self._manager.acquire_running(name)
        if lease is not None:
            return lease
        load = await self._owned_load(name)
        load.waiters += 1
        try:
            # ``wait`` does not cancel the load when this caller is cancelled or times out.
            await asyncio.wait({load.task, load.loaded}, return_when=asyncio.FIRST_COMPLETED)
            if not load.loaded.done():
                raise self._load_error(name, load.task)
            # The load hands its own lease to the first caller; the others lease the resident
            # member (the unclaimed lease keeps it from unloading until then).
            lease = load.lease
            load.lease = None
            if lease is None:
                lease = await self._manager.acquire_running(name)
        finally:
            load.waiters -= 1
            if not load.waiters:
                load.drained.set()
        # A member that was unloaded in the meantime is not loaded again here: the caller fails
        # closed instead of taking the GPU back from the peer that asked for it (decision 383).
        # Residual, deliberate: under GPU contention this window is a transient failure (the
        # request answers with its closed code and the next request starts one new load); a
        # reload here would take the GPU back from that peer, and no retry is bounded by a
        # profile value.
        if lease is None:
            raise ConceptModelPoolError(f"pool member {name!r} was unloaded before it was used")
        return lease

    async def _load_on_demand(self, name: str) -> AsyncResourceLease:
        """Lease ``name`` through a pool-owned task that ends with its caller.

        A caller that leaves during the load (cancelled or out of time) does not wait for it, and
        the load is cancelled. The task stays until the manager has settled the member: an
        uninterruptible load is joined, its backend closed, and the host lease returned (or kept
        by a failed release proof). So nothing stays loaded without a lease. ``aclose`` waits for
        these tasks.

        One caller does wait: when its cancellation lands in the tick its load finished, it holds
        the only lease and releases it here, which unloads the member. A failed unload is then
        raised instead of the cancellation, and the member keeps its host lease.
        """

        self._require_open()
        task = asyncio.create_task(self._manager.acquire(name), name=f"concept-pool-demand-{name}")
        self._on_demand[task] = name
        task.add_done_callback(self._demand_done)
        try:
            await asyncio.wait({task})
        except asyncio.CancelledError:
            if not task.cancel() and not task.cancelled() and task.exception() is None:
                # The load finished in the tick its caller left: nobody else returns this lease.
                await task.result().release()
            raise
        if task.cancelled():
            raise self._load_error(name, task)
        return task.result()

    def _demand_done(self, task: asyncio.Task[AsyncResourceLease]) -> None:
        """Forget a settled on-demand load. A waiting caller raises its error; the error of a load
        whose caller has left is recorded here, never logged as an unretrieved exception."""

        name = self._on_demand.pop(task)
        if task.cancelled():
            return
        error = task.exception()
        if error is not None and task.cancelling():
            self._events.append(PoolEvent("load_failed", name, name, type(error).__name__))

    async def _refuse_stranded_peer(self, name: str) -> None:
        """Refuse ``name`` at once, by name, while another member's stop failed.

        A member whose stop failed (its close raised or its release proof was unproven) keeps its
        host GPU lease by design, so on demand ``name`` could only wait out the lease timeout
        and fail anonymously. The stranded member is reaped, and its proof repeated, by its own
        next use or by ``aclose``; ``name`` is not allowed to take the GPU before that (fail
        closed). A warm pool names such a blocker through its admission instead.
        """

        for other, (state, _) in (await self._manager.snapshot()).items():
            if other != name and state is ResourceState.STOP_FAILED:
                raise ConceptModelPoolError(
                    f"pool member {other!r} did not close and keeps its GPU lease; "
                    f"member {name!r} is refused until {other!r} is used again "
                    "or the pool is closed"
                )

    def _require_open(self) -> None:
        if self._closed:
            raise ConceptModelPoolError("the concept model pool is closed")

    @staticmethod
    def _load_error(name: str, task: asyncio.Task[Any]) -> ConceptModelPoolError:
        if task.cancelled():
            return ConceptModelPoolError(f"pool member {name!r} load was cancelled")
        error = task.exception()
        failure = ConceptModelPoolError(f"pool member {name!r} failed to load")
        failure.__cause__ = error
        return failure

    async def _owned_load(self, name: str) -> _OwnedLoad:
        """The pool's load of ``name``, started once (single flight) after admission."""

        running = self._loads.get(name)
        if running is not None and not running.task.done():
            return running
        await self._admit(name)
        # Another caller may have started the load while this one waited to be admitted.
        running = self._loads.get(name)
        if self._closed or (running is not None and not running.task.done()):
            self._unreserve(name)
            self._require_open()
            assert running is not None
            return running
        load = _OwnedLoad(asyncio.get_running_loop().create_future(), asyncio.Event())
        load.task = asyncio.create_task(self._load(name, load), name=f"concept-pool-load-{name}")
        self._loads[name] = load
        load.task.add_done_callback(lambda done: self._load_done(name, load, done))
        return load

    async def _load(self, name: str, load: _OwnedLoad) -> None:
        """Load ``name``, keep it leased until the callers waiting for it hold their own lease,
        then hand it to the manager's idle policy (resident, or unloaded at once when the budget
        or a waiting peer does not let it stay)."""

        load.lease = await self._manager.acquire(name)
        try:
            load.loaded.set_result(None)
            while load.waiters and load.lease is not None:
                load.drained.clear()
                await load.drained.wait()
        finally:
            unclaimed, load.lease = load.lease, None
            if unclaimed is not None:
                await unclaimed.release()

    def _load_done(self, name: str, load: _OwnedLoad, task: asyncio.Task[None]) -> None:
        """Always runs, even for a task cancelled before it started: free the reservation and
        retrieve the error, so no waiter-less failure is ever logged as never retrieved."""

        if self._loads.get(name) is load:
            del self._loads[name]
        self._unreserve(name)
        if not task.cancelled():
            error = task.exception()
            if error is not None:
                self._events.append(PoolEvent("load_failed", name, name, type(error).__name__))

    async def warm(self, names: Iterable[str]) -> None:
        """Start the owned load of each cold member of ``names`` without waiting for it.

        A no-op for an on-demand pool (no model is loaded ahead of its caller there) and for a
        member that is resident or already loading. Admission failures are left to the ``use``
        that follows, which raises them to its own caller.
        """

        self._require_open()
        if not self._settings.warm:
            return
        self.start()
        await self._register()
        for name in names:
            if name not in MEMBERS or name not in self._loaders:
                raise ConceptModelPoolError(f"pool member {name!r} has no loader")
            snapshot = await self._manager.snapshot()
            if name in snapshot and snapshot[name][0] is ResourceState.RUNNING:
                continue
            try:
                await self._owned_load(name)
            except ConceptModelPoolError:
                if self._closed:
                    raise

    async def _admit(self, name: str) -> None:
        """Reserve ``name``'s budget, waiting (outside the lock) while loads in flight block it."""

        loop = asyncio.get_running_loop()
        deadline: float | None = None
        while True:
            async with self._admission:
                blocked = await self._make_room(name)
                if blocked is None:
                    self._reserved[name] = self._reserved.get(name, 0) + 1
                    return
                released = self._reservation_released
            if deadline is None:
                deadline = loop.time() + self._settings.load_wait_seconds
            try:
                async with asyncio.timeout_at(deadline):
                    await released.wait()
            except TimeoutError:
                raise ConceptModelPoolError(blocked.message) from None

    def _unreserve(self, name: str) -> None:
        remaining = self._reserved[name] - 1
        if remaining:
            self._reserved[name] = remaining
        else:
            del self._reserved[name]
        released, self._reservation_released = self._reservation_released, asyncio.Event()
        released.set()

    def _touch(self, name: str) -> None:
        self._clock += 1
        self._used[name] = self._clock

    @property
    def events(self) -> tuple[PoolEvent, ...]:
        """The latest eviction and load-failure decisions, oldest first (for reports); at most
        ``_EVENT_LOG_LIMIT`` are kept, the oldest are dropped."""

        return tuple(self._events)

    async def _make_room(self, name: str) -> _Wait | None:
        """Unload idle members, least recently used first, until loading ``name`` fits.

        Returns None once it fits. Members in use are never touched. A load that cannot fit even
        after every idle member goes, or an eviction whose stop fails (the member then keeps its
        lease, see ``_stopper``), is refused by name. A load that would fit only if the loads in
        flight (``STARTING`` or reserved members) turned out idle returns a ``_Wait`` and evicts
        nothing; the caller waits for a load to settle and asks again.
        """

        while True:
            states = await self._manager.snapshot()
            held = {
                other: (state, leases)
                for other, (state, leases) in states.items()
                if other != name and (state is not ResourceState.STOPPED or other in self._reserved)
            }
            loading = {
                member
                for member, (state, _) in held.items()
                if state is ResourceState.STARTING or member in self._reserved
            }
            resident = [member for member in MEMBERS if member in held or member == name]
            shortfall = self._settings.resident_shortfall(resident)
            if shortfall is None:
                return None
            idle = sorted(
                (
                    member
                    for member, (state, leases) in held.items()
                    if state is ResourceState.RUNNING and not leases and member not in loading
                ),
                key=lambda member: self._used.get(member, 0),
            )
            stopping = [
                member
                for member, (state, _) in held.items()
                if state is ResourceState.STOPPING and member not in loading
            ]
            # Evict only when it can succeed: unloading every idle (and stopping) member must
            # make the load fit, otherwise nothing is unloaded for a load that is refused anyway.
            freeable = {*idle, *stopping}
            keep = [member for member in resident if member not in freeable]
            if self._settings.resident_shortfall(keep) is not None:
                blockers = ", ".join(
                    f"{member} ({_blocker_label(state, member in loading)})"
                    for member, (state, _) in sorted(held.items())
                    if member not in freeable
                )
                message = (
                    f"loading pool member {name!r} would exceed the warm pool {shortfall}; "
                    f"still loaded and not evictable: {blockers}"
                )
                after_loads = [member for member in keep if member not in loading]
                if loading and self._settings.resident_shortfall(after_loads) is None:
                    return _Wait(message)
                raise ConceptModelPoolError(message)
            stopped_fit = [member for member in resident if member not in stopping]
            if stopping and (not idle or self._settings.resident_shortfall(stopped_fit) is None):
                # An unload in flight frees the room (or fails): wait for it before evicting a
                # running member that may not need to go.
                await self._manager.stop_idle(stopping[0])
                continue
            victim = idle[0]
            try:
                stopped = await self._manager.stop_idle(victim)
            except Exception as error:
                self._events.append(PoolEvent("eviction_failed", victim, name, shortfall))
                raise ConceptModelPoolError(
                    f"loading pool member {name!r} would exceed the warm pool {shortfall} and "
                    f"idle member {victim!r} did not close; it keeps its GPU lease"
                ) from error
            if stopped:
                self._events.append(PoolEvent("evicted", victim, name, shortfall))

    async def snapshot(self) -> dict[str, str]:
        """Each registered member's lifecycle state (``running``, ``stopped``, ...)."""

        await self._register()
        return {name: str(state) for name, (state, _) in (await self._manager.snapshot()).items()}

    def lifecycle(self) -> ConceptPoolLifecycle:
        """Read actual local ownership and measured loads on the pool's event loop."""
        states, shared_lease = self._manager.lifecycle_state()
        loading = (
            ResourceState.STARTING in states
            or bool(self._reserved)
            or any(not load.task.done() for load in self._loads.values())
        )
        owned_lease = shared_lease or bool(self._held)
        stopped = all(state is ResourceState.STOPPED for state in states)
        failed = ResourceState.STOP_FAILED in states or (stopped and owned_lease and not loading)
        stranded = failed and owned_lease
        fault = "gpu_lease_stranded" if stranded else "backend_cleanup_failed" if failed else None
        return ConceptPoolLifecycle(
            loaded=bool(self._backends),
            loading=loading,
            stranded=stranded,
            fault_code=fault,
            released=(
                self._closed
                and stopped
                and not (owned_lease or loading or self._backends or self._borrowers)
            ),
            load_timings=tuple(self._load_timings.values()),
        )

    async def aclose(self) -> None:
        """Cancel the loads in flight, then unload every member (also resident ones) and release
        every lease. The pool stays closed.

        A load that does not end within ``teardown_seconds`` (a loader that ignores
        cancellation or still runs in its thread) is not waited for and its member keeps its host
        GPU lease, so it is never released to a peer. Every other member is still stopped and its
        lease dropped, then the error names the stuck member(s). A second ``aclose`` after the
        loader ended finishes the rest and is a no-op once everything is stopped. A member that
        fails to close keeps its lease and reopens the pool, so the close can be retried (the
        manager's own contract).
        """

        self._closed = True
        owned: list[tuple[str, asyncio.Task[Any]]] = [
            (name, load.task) for name, load in self._loads.items() if not load.task.done()
        ]
        owned += [(name, task) for task, name in self._on_demand.items() if not task.done()]
        for _, task in owned:
            # A load that is already winding down is only waited for: another cancel could
            # interrupt the cleanup stop of its member.
            if not task.cancelling():
                task.cancel()
        if owned:
            _, stuck = await asyncio.wait(
                [task for _, task in owned], timeout=self._settings.teardown_seconds
            )
            if stuck:
                names = ", ".join(repr(name) for name, task in owned if task in stuck)
                message = (
                    f"the load of pool member(s) {names} did not end within teardown_seconds; "
                    "the member keeps its GPU lease"
                )
                try:
                    await self._manager.close_settled()
                except Exception as error:
                    raise ConceptModelPoolError(
                        f"{message}; another member also failed to close"
                    ) from error
                raise ConceptModelPoolError(message)
        try:
            await self._manager.aclose()
        except BaseException:
            # A member that did not close keeps its lease and the pool stays usable, so the
            # close can be retried (the manager's own contract).
            self._closed = False
            raise
        if self._declaration is not None:
            self._declaration.retract_protocol()

    async def __aenter__(self) -> ConceptModelPool:
        self.start()
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.aclose()


__all__ = [
    "CONCEPT_POOL_LEASE_LABEL",
    "MEMBERS",
    "PROFILE_KEY",
    "AllocatorProbe",
    "ConceptModelPool",
    "ConceptModelPoolError",
    "ConceptModelPoolSettings",
    "PoolEvent",
    "exceeded_budget",
    "load_concept_model_pool",
]
