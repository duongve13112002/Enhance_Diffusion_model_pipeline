"""Reusable per-service resource block (decisions 364, 366; audit section 4).

This module holds the pure shape and the refusals that need no host profile: device
topology, per-GPU byte budgets, CPU/RAM budgets, sharing, cap kind and lifecycle. It
imports nothing from ``config`` so the shared settings module can embed it. Checks that
need the host profile or the GPU ledger (a GPU id listed by the host, ``budget + reserve``
against the board total, co-resident budget sums, free memory at admission) live in
``host_service_set``, ``resource_admission`` and ``gpu_ledger``. ``share: budgeted`` is
valid here; its preconditions (enforced cap, host profile) are checked with the lease block
(``config.gpu_sharing_view``). A service narrows the shape further with its own capability
table (``ResourceCapabilities``).
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictFloat,
    StrictInt,
    field_validator,
    model_validator,
)

ResourceDevice = Literal["cpu", "cuda"]
ResourceShare = Literal["exclusive", "time_shared", "budgeted"]
ResourceCap = Literal["allocator_fraction", "library_budget", "watcher", "none"]
# ``resident``: this service never loads or unloads the model; an operator-owned backend
# process (an attached vLLM or SGLang server) holds it for as long as it runs.
ResourceUnload = Literal["on_drain", "warm", "resident"]
# ``allocator_zero_on_drain``: models of several members live in one process, so no member can
# prove zero for itself; the in-process owner proves ``memory_allocated == 0`` on the device
# after the last model has closed (``ConceptModelPool``). A CPU block has no device to probe.
# ``none``: the service owns no process or allocation, so it can prove no release (only with
# ``resident``).
ResourceReleaseProof = Literal["allocator_zero", "allocator_zero_on_drain", "process_exit", "none"]


class _ResourceModel(BaseModel):
    # Same strictness as ``config.FrozenConfigModel``, restated because this module cannot
    # import ``config`` (config embeds it).
    model_config = ConfigDict(
        extra="forbid", frozen=True, str_strip_whitespace=True, allow_inf_nan=False
    )


class ResourceLifecycle(_ResourceModel):
    unload: ResourceUnload
    idle_timeout_seconds: StrictFloat | None
    release_proof: ResourceReleaseProof

    @model_validator(mode="after")
    def validate_lifecycle(self) -> ResourceLifecycle:
        warm = self.unload == "warm"
        if warm != (self.idle_timeout_seconds is not None):
            raise ValueError("idle_timeout_seconds is required exactly when unload is warm")
        if (self.unload == "resident") != (self.release_proof == "none"):
            raise ValueError("release_proof none is valid exactly when unload is resident")
        if self.idle_timeout_seconds is not None and not (
            math.isfinite(self.idle_timeout_seconds) and self.idle_timeout_seconds > 0.0
        ):
            raise ValueError("idle_timeout_seconds must be a positive finite number")
        return self


class ResourceSettings(_ResourceModel):
    """All keys required; nothing is defaulted from source (R-255).

    ``gpu_vram_budget_bytes`` and ``gpu_reserve_bytes`` apply to each worker process on
    that GPU: ``workers_per_gpu`` workers occupy ``workers_per_gpu * (budget + reserve)``.
    """

    device: ResourceDevice
    gpu_ids: tuple[StrictInt, ...]
    workers_per_gpu: StrictInt = Field(ge=1)
    gpu_vram_budget_bytes: Mapping[int, int]
    gpu_reserve_bytes: StrictInt = Field(ge=0)
    ram_budget_bytes: StrictInt
    cpu_threads: StrictInt
    share: ResourceShare
    cap: ResourceCap
    lifecycle: ResourceLifecycle

    @field_validator("gpu_vram_budget_bytes", mode="before")
    @classmethod
    def integer_budget_keys(cls, value: Any) -> Any:
        # JSON dumps stringify integer mapping keys; accept the decimal form on reload.
        if not isinstance(value, Mapping):
            raise ValueError("gpu_vram_budget_bytes must be a mapping of GPU id to bytes")
        converted: dict[int, int] = {}
        for key, budget in value.items():
            if isinstance(key, str) and key.isascii() and key.isdecimal():
                key = int(key)
            if type(key) is not int or type(budget) is not int:
                raise ValueError("gpu_vram_budget_bytes needs integer GPU ids and byte values")
            if key in converted:
                raise ValueError("gpu_vram_budget_bytes repeats a GPU id")
            converted[key] = budget
        return converted

    @model_validator(mode="after")
    def validate_resources(self) -> ResourceSettings:
        if self.ram_budget_bytes < 1 or self.cpu_threads < 1:
            raise ValueError("ram_budget_bytes and cpu_threads must be positive")
        if self.device == "cpu":
            if (
                self.gpu_ids
                or self.gpu_vram_budget_bytes
                or self.cap != "none"
                or self.share != "exclusive"
                or self.gpu_reserve_bytes != 0
            ):
                raise ValueError(
                    "a cpu resource block declares no GPU ids, budgets or reserve, "
                    "cap none and share exclusive"
                )
        else:
            if not self.gpu_ids:
                raise ValueError("a cuda resource block needs at least one GPU id")
            if any(gpu < 0 for gpu in self.gpu_ids) or list(self.gpu_ids) != sorted(
                set(self.gpu_ids)
            ):
                raise ValueError("gpu_ids must be unique ascending non-negative PCI-bus integers")
            if set(self.gpu_vram_budget_bytes) != set(self.gpu_ids):
                raise ValueError("gpu_vram_budget_bytes keys must equal gpu_ids")
            if any(budget <= 0 for budget in self.gpu_vram_budget_bytes.values()):
                raise ValueError("every GPU VRAM budget must be positive")
        return self

    @property
    def worker_count(self) -> int:
        """Total workers: one per GPU slot, or ``workers_per_gpu`` CPU workers."""
        return max(len(self.gpu_ids), 1) * self.workers_per_gpu


@dataclass(frozen=True, slots=True)
class ResourceCapabilities:
    """What one service can honour; a profile may only pick inside it (refusals 5-7)."""

    caps: frozenset[str]
    shares: frozenset[str]
    unloads: frozenset[str]
    release_proofs: frozenset[str]


def check_capabilities(resources: ResourceSettings, capabilities: ResourceCapabilities) -> None:
    """Refuse a resource choice the service cannot honour; never fall back silently."""
    if resources.cap not in capabilities.caps:
        raise ValueError(f"this service does not support cap={resources.cap}")
    if resources.share not in capabilities.shares:
        raise ValueError(f"this service does not support share={resources.share}")
    if resources.lifecycle.unload not in capabilities.unloads:
        raise ValueError(f"this service does not support unload={resources.lifecycle.unload}")
    if resources.lifecycle.release_proof not in capabilities.release_proofs:
        raise ValueError(
            f"this service does not support release_proof={resources.lifecycle.release_proof}"
        )
