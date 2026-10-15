"""Host GPU profile and pure static admission for the resources block (decisions 364, 366).

The host profile names every GPU of one machine with its board total in bytes. Static
admission checks a set of per-service claims against it before any process starts:

* every claimed GPU is declared by the host;
* each claim alone fits: ``workers_per_gpu * (budget + reserve)`` on that GPU <= total;
* ``exclusive`` is the only claimant of its GPU;
* ``time_shared`` and ``budgeted`` members may share a GPU, which is then used either by one
  ``time_shared`` holder alone or by the whole ``budgeted`` group, so the static check is
  ``max(largest time_shared need, sum of budgeted needs) <= total``. The runtime ledger
  (batch B2) enforces the alternation.

``gpu_vram_budget_bytes`` is the allocator budget of ONE worker process on that GPU (fix
round 1, review F2): each worker process sets its own allocator fraction ``budget / total``
and has its own CUDA context, so a member needs ``workers_per_gpu * (budget + reserve)`` and
members add up (``sum``, PM answer Q3). That is conservative when a service hosts several
workers in one process: it may refuse a set that would fit, never admit one that cannot.

The budget is allocator-level and the reserve is separate (decision 366(3)): each worker
process's allocator fraction is ``budget / total``, and starting one more worker needs
``budget + reserve`` free.
Nothing here touches a GPU, a file or a lock; it is used by later batches only.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, StrictFloat, StrictInt, model_validator

from .resource_settings import ResourceSettings, ResourceShare

HOST_RESOURCES_SCHEMA = "host-resources/1"

# Service kinds a host profile can list (protocol vocabulary, audit section 4).
HostServiceKind = Literal["sam3", "editor", "vlm", "embedding", "dino", "reranker", "ocr"]


class _HostModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)


class HostGpu(_HostModel):
    id: StrictInt = Field(ge=0)
    vram_total_bytes: StrictInt = Field(ge=1)


class HostMember(_HostModel):
    profile: str = Field(min_length=1)
    kind: HostServiceKind
    service_id: str | None = Field(min_length=1)

    @model_validator(mode="after")
    def validate_member(self) -> HostMember:
        path = PurePosixPath(self.profile.replace("\\", "/"))
        if (
            path.is_absolute()
            or ":" in self.profile
            or not path.parts
            or path.parts[0] != "configs"
            or any(part in {"", ".", ".."} for part in path.parts)
            or path.suffix != ".yaml"
        ):
            raise ValueError("host member must name a configs/*.yaml profile")
        if (self.kind == "editor") != (self.service_id is not None):
            raise ValueError("exactly editor members name their editor route")
        return self


class HostResourceProfile(_HostModel):
    """One machine: its GPUs, the host-local lease directory and the member services."""

    schema_version: Literal["host-resources/1"]
    lease_directory: str = Field(min_length=1)
    lease_timeout_seconds: StrictFloat
    gpus: tuple[HostGpu, ...]
    members: tuple[HostMember, ...]

    @model_validator(mode="after")
    def validate_host(self) -> HostResourceProfile:
        lease = PurePosixPath(self.lease_directory.replace("\\", "/"))
        if (
            lease.is_absolute()
            or ":" in self.lease_directory
            or len(lease.parts) < 2
            or lease.parts[0] != ".tmp"
            or any(part in {"", ".", ".."} for part in lease.parts)
        ):
            raise ValueError("lease_directory must be a project-local .tmp subdirectory")
        if not (math.isfinite(self.lease_timeout_seconds) and self.lease_timeout_seconds > 0.0):
            raise ValueError("lease_timeout_seconds must be a positive finite number")
        ids = [gpu.id for gpu in self.gpus]
        if ids != sorted(set(ids)):
            raise ValueError("host gpus must have unique ascending ids")
        keys = [
            (PurePosixPath(member.profile.replace("\\", "/")), member.service_id)
            for member in self.members
        ]
        if len(set(keys)) != len(keys):
            raise ValueError("host profile names one member twice")
        return self

    def vram_totals(self) -> dict[int, int]:
        return {gpu.id: gpu.vram_total_bytes for gpu in self.gpus}


class AdmissionError(ValueError):
    """A claim set that cannot be admitted; the message names the GPU and members."""


@dataclass(frozen=True, slots=True)
class GpuBudgetClaim:
    """One service's GPU demand, decoupled from the settings model for pure checks."""

    member: str
    share: ResourceShare
    budgets: Mapping[int, int]
    reserve_bytes: int
    workers_per_gpu: int

    def __post_init__(self) -> None:
        if not self.member:
            raise AdmissionError("a GPU claim needs a member label")
        # A plain dataclass is not type-checked at run time; an unknown share would match no
        # admission rule and be admitted unchecked.
        if self.share not in get_args(ResourceShare):
            raise AdmissionError(f"{self.member}: unknown share {self.share!r}")
        if type(self.reserve_bytes) is not int or self.reserve_bytes < 0:
            raise AdmissionError(f"{self.member}: reserve must be a non-negative integer")
        if type(self.workers_per_gpu) is not int or self.workers_per_gpu < 1:
            raise AdmissionError(f"{self.member}: workers_per_gpu must be a positive integer")
        for gpu, budget in self.budgets.items():
            if type(gpu) is not int or gpu < 0 or type(budget) is not int or budget < 1:
                raise AdmissionError(f"{self.member}: budgets need GPU ids and positive bytes")

    def need_bytes(self, gpu: int) -> int:
        """Bytes this member can occupy on ``gpu``: budget plus reserve, per worker process."""
        return self.workers_per_gpu * (self.budgets[gpu] + self.reserve_bytes)


def claim_from_resources(member: str, resources: ResourceSettings) -> GpuBudgetClaim | None:
    """The GPU claim of one validated resource block; ``None`` for a CPU service."""
    if resources.device == "cpu":
        return None
    return GpuBudgetClaim(
        member=member,
        share=resources.share,
        budgets=dict(resources.gpu_vram_budget_bytes),
        reserve_bytes=resources.gpu_reserve_bytes,
        workers_per_gpu=resources.workers_per_gpu,
    )


@dataclass(frozen=True, slots=True)
class GpuAdmission:
    """What one admitted GPU carries (for reports and service-info)."""

    gpu: int
    vram_total_bytes: int
    exclusive_member: str | None
    time_shared_peak_bytes: int
    budgeted_sum_bytes: int


def admit_static(
    vram_totals: Mapping[int, int], claims: Sequence[GpuBudgetClaim]
) -> dict[int, GpuAdmission]:
    """Admit a claim set against the host's GPU totals or raise ``AdmissionError``."""
    members = [claim.member for claim in claims]
    if len(set(members)) != len(members):
        raise AdmissionError("a member claims GPUs twice")
    report: dict[int, GpuAdmission] = {}
    claimed = sorted({gpu for claim in claims for gpu in claim.budgets})
    for gpu in claimed:
        if gpu not in vram_totals:
            raise AdmissionError(f"GPU {gpu} is not declared by the host profile")
        total = vram_totals[gpu]
        on_gpu = [claim for claim in claims if gpu in claim.budgets]
        for claim in on_gpu:
            if claim.need_bytes(gpu) > total:
                raise AdmissionError(
                    f"{claim.member}: its workers' budget plus reserve exceeds the total of "
                    f"GPU {gpu}"
                )
        exclusive = [claim.member for claim in on_gpu if claim.share == "exclusive"]
        if exclusive and len(on_gpu) > 1:
            raise AdmissionError(f"GPU {gpu}: exclusive member {exclusive[0]} is not alone")
        peak = max(
            (claim.need_bytes(gpu) for claim in on_gpu if claim.share == "time_shared"),
            default=0,
        )
        budgeted = sum(claim.need_bytes(gpu) for claim in on_gpu if claim.share == "budgeted")
        if budgeted > total:
            raise AdmissionError(f"GPU {gpu}: co-resident budgeted members exceed its total")
        report[gpu] = GpuAdmission(
            gpu=gpu,
            vram_total_bytes=total,
            exclusive_member=exclusive[0] if exclusive else None,
            time_shared_peak_bytes=peak,
            budgeted_sum_bytes=budgeted,
        )
    return report


def admit_free(budget_bytes: int, reserve_bytes: int, free_bytes: int) -> bool:
    """Whether a GPU with ``free_bytes`` free can start one more worker process now (refusal
    10); ``budget_bytes`` is that worker's own budget, checked again for each worker."""
    for value in (budget_bytes, reserve_bytes, free_bytes):
        if type(value) is not int or value < 0:
            raise AdmissionError("admission needs non-negative integer byte counts")
    if budget_bytes < 1:
        raise AdmissionError("admission needs a positive budget")
    return free_bytes >= budget_bytes + reserve_bytes


def allocator_fraction(budget_bytes: int, reserve_bytes: int, vram_total_bytes: int) -> float:
    """One worker process's ``set_per_process_memory_fraction`` for its own budget (366(3))."""
    for value in (budget_bytes, reserve_bytes, vram_total_bytes):
        if type(value) is not int or value < 0:
            raise AdmissionError("allocator fraction needs non-negative integer byte counts")
    if budget_bytes < 1 or budget_bytes + reserve_bytes > vram_total_bytes:
        raise AdmissionError("budget must be positive and fit with its reserve")
    return budget_bytes / vram_total_bytes


def check_warm_binding(resources: ResourceSettings, warm_pool: object | None) -> None:
    """``unload: warm`` needs the service's approved warm pool block, and vice versa (Q5)."""
    warm = resources.lifecycle.unload == "warm"
    if warm and warm_pool is None:
        raise ValueError("lifecycle unload=warm needs the service's approved warm_pool block")
    if not warm and warm_pool is not None:
        raise ValueError("a warm_pool block needs lifecycle unload=warm")
