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

The profile (top-level key ``concept_model_pool``) is validated before anything loads. A
warm pool whose VRAM budget exceeds the declared total of its host GPU (``configs/hosts``)
is refused, so the 8 GB host can never hold the H200 pool; nothing in source names a model
or a host. Callers supply one async loader per member they use; a member without a loader
cannot be acquired. Each loaded backend must offer ``aclose()``.
"""

from __future__ import annotations

import asyncio
import math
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
from .gpu_lease import cuda_index_of
from .resource_settings import ResourceSettings
from .resources import (
    AsyncResourceLease,
    AsyncResourceManager,
    ResourceFootprint,
    ResourceState,
    SharedGpu,
    WarmBudgets,
)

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


@dataclass(frozen=True, slots=True)
class _MemberCaps:
    """What a member's own profile caps it at; None where the profile states no figure."""

    ram_bytes: int
    vram_bytes: int | None
    cpu_threads: int | None


def _member_caps(name: str, profile: Path, code_root: Path) -> _MemberCaps:
    if name == "restorer":
        from .diacritics_restoration import load_restorer_profile

        restorer = load_restorer_profile(code_root, profile)
        return _MemberCaps(restorer.max_ram_bytes, restorer.max_vram_bytes_per_worker or None, None)
    if name == "reranker":
        from .reranker import load_reranker_profile

        service = load_reranker_profile(code_root, profile).service
        return _MemberCaps(service.max_ram_bytes, service.max_vram_bytes_per_worker or None, None)
    data = profile.read_bytes()
    if not 0 < len(data) <= _MAX_PROFILE_BYTES:
        raise ConceptModelPoolError("the profile is empty or too large")
    raw = yaml.load(data.decode("utf-8"), Loader=UniqueKeySafeLoader)
    resources = ResourceSettings.model_validate(raw["embedding"]["engine"]["resources"])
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

    kind: Literal["evicted", "eviction_failed"]
    member: str
    for_member: str
    reason: str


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
        # Least-recently-used order of the members (a counter, not a clock) and the eviction log.
        self._clock = 0
        self._used: dict[str, int] = {}
        self._events: list[PoolEvent] = []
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
                assert root is not None
                if shared_leases is None:
                    manager = manager_from_settings()
                    manager.publish_protocol()
                    shared_leases = ExecutionGpuLeases(
                        manager,
                        (index,),
                        peer_lease_labels(
                            root,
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
        lease = await self._lease(name)
        self._touch(name)
        try:
            yield self._backends[name]
        finally:
            await lease.release()
            self._touch(name)

    async def _lease(self, name: str) -> AsyncResourceLease:
        """Lease ``name``; a load is admitted under the lock but runs outside it.

        A resident member is leased at once. A cold one reserves its budget (evicting idle
        members as needed) and then loads while other requests proceed; the reservation ends
        when the load settles, however it ends.
        """

        if not self._settings.warm:
            return await self._manager.acquire(name)
        lease = await self._manager.acquire_running(name)
        if lease is not None:
            return lease
        await self._admit(name)
        try:
            return await self._manager.acquire(name)
        finally:
            self._unreserve(name)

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
        """Every eviction decision so far, oldest first (for reports)."""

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
    "PoolEvent",
    "exceeded_budget",
    "load_concept_model_pool",
]
