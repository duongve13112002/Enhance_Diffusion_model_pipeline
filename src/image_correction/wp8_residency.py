"""WP8 heavy-model residency accounting (decision 636; R-261).

``resources.max_resident_heavy_models`` bounds how many heavy models the harness's owned
service trees can hold at once. The harness never loads a model itself: each owned service
loads on demand and takes its host GPU lease exclusively, all-or-nothing, while a model is
resident (docs/gpu-execution.md). Accounting therefore reads the frozen, hash-checked runtime
profile of every owned spec and counts *residency units*:

* the managed-local editor listener of ``editor-serve`` (one unit per selected GPU);
* the managed-local SAM 3 section of ``sam3-serve`` (one unit per selected GPU);
* the managed or attached Qwen replicas of the VLM that ``correction-serve`` (or
  ``vlm-serve``) owns (one unit per replica device group).

External endpoints are not owned and contribute nothing; ``share: budgeted`` members
co-reside under the host ledger and are not heavy units. A CPU-device unit holds no lease, so
it co-resides with everything. Within one session and one lease domain (the same resolved lease
directory) units whose GPU sets intersect can never be resident together, so the session's
domain bound is the exact maximum number of units with pairwise disjoint GPU sets (maximum set
packing). Domains whose directories resolve differently are summed, and so are sessions (PM D6:
packing never spans two sessions). Anything that cannot be classified refuses.

Fail-closed invariant: a heavy session starts only if every unit of every live, unverified and
candidate owned session is classified and the sum over those sessions of each session's own
exact bound is at most the configured cap; check-and-reserve is atomic under one process lock.
The scope is one harness process; crash residue across processes is the host GPU lease's and
the GPU preflight's job.
"""

from __future__ import annotations

import os
import threading
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from image_correction.config import ResolvedRuntimeSettings
from image_correction.wp8_contracts import OwnedServiceSettings, RouteSettings, ServeCommand

# Protocol-bound: the stop reason of a refused residency admission (recorded in receipts).
RESIDENCY_CAP_EXCEEDED = "residency_cap_exceeded"

ResidencyPhase = Literal["plan", "support-preview", "execute", "candidate-review"]
# Protocol-bound: the phases that start owned services (fork and register start none).
HEAVY_PHASES: tuple[ResidencyPhase, ...] = (
    "plan",
    "support-preview",
    "execute",
    "candidate-review",
)


class ResidencyError(ValueError):
    """A residency unit cannot be classified, or a reservation exceeds the cap."""


@dataclass(frozen=True, slots=True)
class ResidencyUnit:
    """One heavy model an owned spec can hold: its lease domain (None: no lease) and GPUs."""

    owner: str
    domain: str | None
    gpus: frozenset[int]


SpecKey = tuple[str, str | None]


def spec_key(command: ServeCommand, service_id: str | None) -> SpecKey:
    return (command.value, service_id)


def _domain(resolved: ResolvedRuntimeSettings, section: Any, label: str) -> str | None:
    """Canonical lease-domain key: the root-contained resolved directory, case-normalised."""

    sharing = section.gpu_sharing
    if sharing is None:
        raise ResidencyError(f"{label} is a CUDA heavy model without a GPU lease")
    if sharing.mode == "budgeted":
        return None
    directory = resolved.project_paths.resolve(
        str(sharing.lease_directory), approved_directories={".tmp"}
    )
    return os.path.normcase(str(directory))


def _section_units(
    resolved: ResolvedRuntimeSettings,
    section: Any,
    label: str,
    groups: Sequence[Sequence[int]] | None,
) -> tuple[ResidencyUnit, ...]:
    """Units of one managed section; ``groups`` overrides the per-GPU split (vision)."""

    resources = section.resources
    if resources is None:
        raise ResidencyError(f"{label} is managed but declares no resources")
    if resources.device == "cpu":
        return tuple(
            ResidencyUnit(f"{label}#cpu{index}", None, frozenset())
            for index in range(resources.worker_count)
        )
    if resources.device != "cuda":
        raise ResidencyError(f"{label} has an unclassified device")
    if resources.workers_per_gpu != 1:
        # Two workers of one holder on one GPU would co-reside despite the lease.
        raise ResidencyError(f"{label} runs more than one heavy worker per GPU")
    if resources.share == "budgeted":
        return ()
    domain = _domain(resolved, section, label)
    selected = (
        [tuple(group) for group in groups]
        if groups is not None
        else [(index,) for index in resources.gpu_ids]
    )
    if not selected or any(not group for group in selected):
        raise ResidencyError(f"{label} is a CUDA heavy model with no selected GPU")
    return tuple(
        ResidencyUnit(f"{label}#{'-'.join(map(str, group))}", domain, frozenset(group))
        for group in selected
    )


def _vision_units(resolved: ResolvedRuntimeSettings, label: str) -> tuple[ResidencyUnit, ...]:
    vision = resolved.settings.vision
    if vision is None or vision.deployment_mode == "external":
        return ()
    groups = vision.replica_device_groups() if vision.placement == "cuda" else None
    return _section_units(resolved, vision, label, groups)


def _editor_units(
    resolved: ResolvedRuntimeSettings, service_id: str | None, label: str
) -> tuple[ResidencyUnit, ...]:
    from image_correction.wp8_evaluation import WP8EvaluationError, owned_listener

    if service_id is None:
        raise ResidencyError("editor-serve names no service ID")
    try:
        listener = owned_listener(resolved, service_id)
    except WP8EvaluationError as error:
        raise ResidencyError(f"{label} has no owned listener binding") from error
    if listener.deployment_mode != "managed_local":
        return ()
    return _section_units(resolved, listener, label, None)


def units_for(
    resolved: ResolvedRuntimeSettings, command: ServeCommand, service_id: str | None
) -> tuple[ResidencyUnit, ...]:
    """The heavy residency units one owned service spec can hold (allowlist by command)."""

    label = command.value if service_id is None else f"{command.value}:{service_id}"
    if command is ServeCommand.EDITOR:
        return _editor_units(resolved, service_id, label)
    if command is ServeCommand.SAM3:
        segmentation = resolved.settings.segmentation
        if segmentation is None or segmentation.deployment_mode != "managed_local":
            return ()
        return _section_units(resolved, segmentation, label, None)
    if command in (ServeCommand.CORRECTION, ServeCommand.VLM):
        return _vision_units(resolved, label)
    raise ResidencyError(f"{command.value} is not a classified owned service")


def route_residency_units(
    resolved: ResolvedRuntimeSettings, route: RouteSettings
) -> Mapping[SpecKey, tuple[ResidencyUnit, ...]]:
    """Units of every owned service of a route, keyed by (command, service ID)."""

    found: dict[SpecKey, tuple[ResidencyUnit, ...]] = {}
    for item in route.owned_services:
        key = spec_key(item.command, item.service_id)
        if key in found:
            # One reservation per spec key: a repeated owner would share a token.
            raise ResidencyError(f"{item.command.value} is owned twice by {route.route_id}")
        found[key] = units_for(resolved, item.command, item.service_id)
    return found


def phase_owned_services(
    route: RouteSettings, phase: ResidencyPhase, *, preview_owns_sam: bool = True
) -> tuple[OwnedServiceSettings, ...]:
    """The owned services one heavy phase starts, in configured order (freeze and runtime).

    ``plan`` runs without the editor; ``execute`` with it; ``candidate-review`` only
    correction-serve; ``support-preview`` only the managed SAM listener, when it owns one.
    """

    services = route.owned_services
    if phase == "plan":
        return tuple(item for item in services if item.command is not ServeCommand.EDITOR)
    if phase == "execute":
        return tuple(services)
    if phase == "candidate-review":
        return tuple(item for item in services if item.command is ServeCommand.CORRECTION)
    if phase == "support-preview":
        if not preview_owns_sam:
            return ()
        return tuple(item for item in services if item.command is ServeCommand.SAM3)
    raise ResidencyError(f"{phase} starts no owned service")


def _packing(sets: Sequence[frozenset[int]]) -> int:
    """Exact maximum number of pairwise disjoint sets (maximum set packing).

    Identical sets never co-reside, so duplicates collapse first. The memoised search keys on
    the remaining index and the used GPUs that later sets can still meet, so its work is bounded
    by both 2**units and units * 2**distinct GPUs; it never depends on the configured cap.
    """

    unique = sorted(set(sets), key=lambda item: (len(item), sorted(item)))
    count = len(unique)
    later: list[frozenset[int]] = [frozenset()] * (count + 1)
    for index in range(count - 1, -1, -1):
        later[index] = later[index + 1] | unique[index]
    memo: dict[tuple[int, frozenset[int]], int] = {}

    def best(index: int, used: frozenset[int]) -> int:
        # Recursion depth is at most the number of distinct sets.
        if index == count:
            return 0
        key = (index, used & later[index])
        cached = memo.get(key)
        if cached is not None:
            return cached
        candidate = unique[index]
        value = best(index + 1, used)
        if not candidate & used:
            value = max(value, 1 + best(index + 1, used | candidate))
        memo[key] = value
        return value

    return best(0, frozenset())


def co_residency_bound(units: Sequence[ResidencyUnit]) -> int:
    """Upper bound of simultaneously resident heavy models among ``units`` (exact per domain)."""

    lease_free = 0
    domains: dict[str, list[frozenset[int]]] = {}
    for unit in units:
        if unit.domain is None:
            lease_free += 1
        else:
            domains.setdefault(unit.domain, []).append(unit.gpus)
    return lease_free + sum(_packing(sets) for sets in domains.values())


def co_residency_total(sessions: Sequence[Sequence[ResidencyUnit]]) -> int:
    """Upper bound across owned sessions (PM D6): each session's own exact bound, summed.

    Packing is sound only inside one session, whose units start and stop together under the
    lease. Across sessions the bounds add: an unverified residue is a tree whose release,
    lease custody included, is unproven, and a nested session on a GPU its own process's outer
    session leases would wait on that lease instead of being serialised by it.
    """

    return sum(co_residency_bound(units) for units in sessions)


class ResidencyRegistry:
    """Process-wide reserved units by session; check-and-reserve is atomic under one lock."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        # token -> (session, units): one token per spec, one session per reserve() call.
        self._held: dict[int, tuple[int, tuple[ResidencyUnit, ...]]] = {}
        self._next = 0
        self._next_session = 0

    def _sessions(self) -> list[list[ResidencyUnit]]:
        sessions: dict[int, list[ResidencyUnit]] = {}
        for session, units in self._held.values():
            sessions.setdefault(session, []).extend(units)
        return list(sessions.values())

    def held_units(self) -> tuple[ResidencyUnit, ...]:
        with self._lock:
            return tuple(unit for _, units in self._held.values() for unit in units)

    def reservation_count(self) -> int:
        with self._lock:
            return len(self._held)

    def total(self) -> int:
        """The D6 bound of every held session (live and unverified)."""

        with self._lock:
            return co_residency_total(self._sessions())

    def reserve(self, groups: Sequence[tuple[ResidencyUnit, ...]], cap: int) -> tuple[int, ...]:
        """Reserve one session (one token per group), all or none; refuse above ``cap``."""

        with self._lock:
            candidate = [unit for units in groups for unit in units]
            bound = co_residency_total([*self._sessions(), candidate])
            if bound > cap:
                raise ResidencyError(f"{bound} heavy models could be resident; the cap is {cap}")
            session = self._next_session
            self._next_session += 1
            tokens: list[int] = []
            for units in groups:
                token = self._next
                self._next += 1
                self._held[token] = (session, units)
                tokens.append(token)
            return tuple(tokens)

    def release(self, token: int) -> None:
        with self._lock:
            self._held.pop(token, None)


REGISTRY = ResidencyRegistry()


class ResidencyReservation:
    """Per-spec reservations of one owned session (decision 636, PM D2).

    A spec is ``pending`` until it launches; ``launched`` specs belong to the session and are
    released only by :meth:`release_verified` after the session proves their stop. Leaving
    :func:`reserve_residency` releases every pending spec; launched, unproven specs stay.
    """

    def __init__(self, registry: ResidencyRegistry, tokens: Mapping[SpecKey, int]) -> None:
        self._registry = registry
        self._pending = dict(tokens)
        self._launched: dict[SpecKey, int] = {}
        self._lock = threading.Lock()

    def keys(self) -> tuple[SpecKey, ...]:
        with self._lock:
            return tuple(self._pending) + tuple(self._launched)

    def require(self, key: SpecKey) -> None:
        with self._lock:
            if key not in self._pending:
                raise ResidencyError(f"{key[0]} launches without its residency reservation")

    def mark_launched(self, key: SpecKey) -> None:
        with self._lock:
            token = self._pending.pop(key, None)
            if token is None:
                raise ResidencyError(f"{key[0]} launches without its residency reservation")
            self._launched[key] = token

    def release_verified(self, key: SpecKey) -> None:
        with self._lock:
            token = self._launched.pop(key, None)
        if token is not None:
            self._registry.release(token)

    def release_pending(self) -> None:
        with self._lock:
            pending = list(self._pending.values())
            self._pending.clear()
        for token in pending:
            self._registry.release(token)

    def __enter__(self) -> ResidencyReservation:
        return self

    def __exit__(self, *_: object) -> None:
        self.release_pending()


def reserve_residency(
    units: Mapping[SpecKey, tuple[ResidencyUnit, ...]],
    cap: int,
    *,
    registry: ResidencyRegistry | None = None,
) -> ResidencyReservation:
    """Reserve every spec's units atomically or raise; use the result as a context manager.

    Leaving the ``with`` block releases every spec that never launched (PM D2).
    """

    owner = REGISTRY if registry is None else registry
    keys = list(units)
    tokens = owner.reserve([units[key] for key in keys], cap)
    return ResidencyReservation(owner, dict(zip(keys, tokens, strict=True)))


def require_route_residency(
    resolved: ResolvedRuntimeSettings, route: RouteSettings, cap: int
) -> dict[str, int]:
    """Freeze check: every heavy phase of ``route`` fits ``cap``; returns each phase bound."""

    units = route_residency_units(resolved, route)
    segmentation = resolved.settings.segmentation
    owns_sam = segmentation is not None and segmentation.deployment_mode == "managed_local"
    bounds: dict[str, int] = {}
    for phase in HEAVY_PHASES:
        services = phase_owned_services(route, phase, preview_owns_sam=owns_sam)
        bound = co_residency_bound(
            [unit for item in services for unit in units[spec_key(item.command, item.service_id)]]
        )
        if bound > cap:
            raise ResidencyError(
                f"{route.route_id} {phase}: {bound} heavy models could be resident; "
                f"max_resident_heavy_models is {cap}"
            )
        bounds[phase] = bound
    return bounds


def owned_gpu_ids(
    profiles: Sequence[tuple[RouteSettings, ResolvedRuntimeSettings]],
) -> tuple[int, ...]:
    """Every GPU a heavy unit of the routes' owned services selects (GPU preflight binding).

    An external or attached-elsewhere VLM contributes no unit, hence no GPU and no error.
    """

    found: set[int] = set()
    for route, resolved in profiles:
        for units in route_residency_units(resolved, route).values():
            for unit in units:
                found |= unit.gpus
    return tuple(sorted(found))


def preflight_gpu_ids(
    project_root: str | os.PathLike[str], owners: Sequence[tuple[RouteSettings, str]]
) -> tuple[int, ...] | None:
    """The run-phase preflight ``gpu_ids`` from each route's runtime profiles.

    ``None`` when a profile does not load or cannot be classified; the preflight's own
    ``runtime_profile:<p>`` and ``binding`` rows then name the failure.
    """

    from pathlib import Path

    from image_correction.config import ConfigurationError, load_runtime_settings
    from image_correction.paths import ProjectPathError

    loaded: list[tuple[RouteSettings, ResolvedRuntimeSettings]] = []
    try:
        for route, relative in owners:
            loaded.append((route, load_runtime_settings(relative, Path(project_root))))
        return owned_gpu_ids(loaded)
    except (ConfigurationError, ResidencyError, ProjectPathError, ValueError, OSError):
        return None


__all__ = [
    "HEAVY_PHASES",
    "REGISTRY",
    "RESIDENCY_CAP_EXCEEDED",
    "ResidencyError",
    "ResidencyPhase",
    "ResidencyRegistry",
    "ResidencyReservation",
    "ResidencyUnit",
    "SpecKey",
    "co_residency_bound",
    "co_residency_total",
    "owned_gpu_ids",
    "phase_owned_services",
    "preflight_gpu_ids",
    "require_route_residency",
    "reserve_residency",
    "route_residency_units",
    "spec_key",
    "units_for",
]
