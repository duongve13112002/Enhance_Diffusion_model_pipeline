"""Host GPU profile and pure static admission for the resources block (decisions 364, 366).

The host profile names every GPU of one machine with its board total in bytes. Static
admission checks a set of per-service claims against it before any process starts:

* every claimed GPU is declared by the host;
* each claim alone fits: its need ``workers_per_gpu * (budget + reserve)`` <= total;
* ``exclusive`` is the only claimant of its GPU;
* ``time_shared`` and ``budgeted`` members may share a GPU, which is then used either by one
  ``time_shared`` holder alone or by the whole ``budgeted`` group (PM answer Q4; the runtime
  ledger of batch B2 enforces the alternation). Each of these phases must fit together with
  what the members outside it keep resident while idle (review S4 F4):
  ``need(phase members) + idle(every other member) <= total``.

Per-worker meaning (fix round 1, review F2): ``gpu_vram_budget_bytes`` and
``gpu_reserve_bytes`` are the allocator budget and the reserve of ONE worker process on that
GPU. Each worker process has its own CUDA context and allocator fraction, so a member's need
is ``workers_per_gpu * (budget + reserve)``, and needs of co-resident members add up (PM
answer Q3: per-member reserves are summed, never ``max``). That is conservative when a
service hosts several workers in one process: it may refuse a set that would fit, never
admit one that cannot. The budget is allocator-level and the reserve is separate (decision
366(3)): starting one more worker needs ``budget + reserve`` free (:func:`admit_free`).

Idle residency (review S4 F4; the CUDA-context premise is reasoned, a GPU round measures
it): a member that unloads with ``release_proof: process_exit`` keeps nothing; one that
unloads to ``allocator_zero`` (or ``allocator_zero_on_drain``, the in-process concept-pool
members) keeps its processes and so their CUDA contexts, charged as
``workers_per_gpu * reserve``; a ``warm`` member keeps its model until its idle timeout,
charged as its full need. Static admission thereby agrees with :func:`admit_free`, which
sees those bytes as used.

The runtime counterpart is the ``gpu-lease/3`` ledger (``gpu_ledger``): it admits budgeted
holders against :func:`budgeted_capacity` of each GPU. Nothing here touches a GPU, a file or
a lock.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator

from .resource_settings import ResourceSettings, ResourceShare

HOST_RESOURCES_SCHEMA = "host-resources/1"
# Protocol-bound: the lease file grammar names GPUs 0..99 (``gpu_ledger.MAX_GPU_INDEX``). The
# host document's size is bounded by its loader (``host_service_set``), not by field caps.
_MAX_HOST_GPU_ID = 99

# Service kinds a host profile can list (protocol vocabulary, audit section 4).
HostServiceKind = Literal[
    "sam3", "editor", "vlm", "embedding", "dino", "reranker", "restorer", "ocr"
]
# What a member keeps on its GPUs while another phase uses them (module docstring).
IdleResidency = Literal["none", "context", "model"]


class _HostModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)


class HostGpu(_HostModel):
    id: StrictInt = Field(ge=0)
    vram_total_bytes: StrictInt = Field(ge=1)

    @model_validator(mode="after")
    def validate_gpu(self) -> HostGpu:
        if self.id > _MAX_HOST_GPU_ID:
            raise ValueError("host GPU ids are 0..99 (the lease file grammar)")
        return self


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
    """One machine (``configs/hosts/*.yaml``): its GPUs with their board totals, the
    host-local lease directory and the member services.

    The lease timeout stays in each service's ``gpu_lease`` block (each service bounds its
    own wait against its own deadline); it is not a host value (B2, PM answer Q1).
    """

    schema_version: Literal["host-resources/1"]
    lease_directory: str = Field(min_length=1)
    gpus: tuple[HostGpu, ...] = Field(min_length=1)
    members: tuple[HostMember, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_host(self) -> HostResourceProfile:
        # A leading "./" is the same project-relative directory (the service blocks use it).
        lease = PurePosixPath(self.lease_directory.replace("\\", "/").removeprefix("./"))
        if (
            lease.is_absolute()
            or ":" in self.lease_directory
            or len(lease.parts) < 2
            or lease.parts[0] != ".tmp"
            or any(part in {"", ".", ".."} for part in lease.parts)
        ):
            raise ValueError("lease_directory must be a project-local .tmp subdirectory")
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
    idle_residency: IdleResidency

    def __post_init__(self) -> None:
        if not self.member:
            raise AdmissionError("a GPU claim needs a member label")
        # A plain dataclass is not type-checked at run time; an unknown share would match no
        # admission rule and be admitted unchecked.
        if self.share not in get_args(ResourceShare):
            raise AdmissionError(f"{self.member}: unknown share {self.share!r}")
        if self.idle_residency not in get_args(IdleResidency):
            raise AdmissionError(f"{self.member}: unknown idle residency")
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

    def idle_bytes(self, gpu: int) -> int:
        """Bytes this member keeps on ``gpu`` while another phase uses it."""
        if self.idle_residency == "model":
            return self.need_bytes(gpu)
        if self.idle_residency == "context":
            return self.workers_per_gpu * self.reserve_bytes
        return 0


def claim_from_resources(member: str, resources: ResourceSettings) -> GpuBudgetClaim | None:
    """The GPU claim of one validated resource block; ``None`` for a CPU service."""
    if resources.device == "cpu":
        return None
    lifecycle = resources.lifecycle
    idle: IdleResidency
    if lifecycle.unload in ("warm", "resident"):
        idle = "model"
    elif lifecycle.release_proof in ("allocator_zero", "allocator_zero_on_drain"):
        idle = "context"
    else:
        idle = "none"
    return GpuBudgetClaim(
        member=member,
        share=resources.share,
        budgets=dict(resources.gpu_vram_budget_bytes),
        reserve_bytes=resources.gpu_reserve_bytes,
        workers_per_gpu=resources.workers_per_gpu,
        idle_residency=idle,
    )


@dataclass(frozen=True, slots=True)
class GpuAdmission:
    """What one admitted GPU carries (for reports and service-info).

    ``time_shared_peak_bytes`` is the largest ``time_shared`` phase and
    ``budgeted_sum_bytes`` the ``budgeted`` phase, each including the bytes the members
    outside that phase keep resident while idle.
    """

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
        # Each phase runs beside what every member outside it keeps resident while idle.
        idle = sum(claim.idle_bytes(gpu) for claim in on_gpu)
        peak = 0
        for claim in on_gpu:
            if claim.share == "time_shared":
                phase = claim.need_bytes(gpu) + idle - claim.idle_bytes(gpu)
                if phase > total:
                    raise AdmissionError(
                        f"GPU {gpu}: {claim.member} holding it plus the idle members' resident "
                        "bytes exceed its total"
                    )
                peak = max(peak, phase)
        group = [claim for claim in on_gpu if claim.share == "budgeted"]
        budgeted = 0
        if group:
            budgeted = idle + sum(claim.need_bytes(gpu) - claim.idle_bytes(gpu) for claim in group)
            if budgeted > total:
                raise AdmissionError(
                    f"GPU {gpu}: co-resident budgeted members exceed its total with the idle "
                    "members' resident bytes"
                )
        report[gpu] = GpuAdmission(
            gpu=gpu,
            vram_total_bytes=total,
            exclusive_member=exclusive[0] if exclusive else None,
            time_shared_peak_bytes=peak,
            budgeted_sum_bytes=budgeted,
        )
    return report


def budgeted_capacity(total_bytes: int, gpu: int, claims: Sequence[GpuBudgetClaim]) -> int:
    """Bytes of ``gpu`` the budgeted group may hold at run time (the ledger's capacity).

    The board total minus what every member outside the budgeted group keeps resident while
    idle; the budgeted phase of :func:`admit_static` then fits by construction for the
    declared members, and the ledger also bounds undeclared replicas by it.
    """
    if type(total_bytes) is not int or total_bytes < 1:
        raise AdmissionError("budgeted capacity needs a positive integer total")
    idle = sum(
        claim.idle_bytes(gpu)
        for claim in claims
        if gpu in claim.budgets and claim.share != "budgeted"
    )
    if idle >= total_bytes:
        raise AdmissionError(f"GPU {gpu}: idle members leave no capacity for the budgeted group")
    return total_bytes - idle


def admit_free(budget_bytes: int, reserve_bytes: int, free_bytes: int) -> bool:
    """Whether a GPU with ``free_bytes`` free can start one more worker process now (refusal
    10); ``budget_bytes`` is that worker's own budget, checked again for each worker."""
    for value in (budget_bytes, reserve_bytes, free_bytes):
        if type(value) is not int or value < 0:
            raise AdmissionError("admission needs non-negative integer byte counts")
    if budget_bytes < 1:
        raise AdmissionError("admission needs a positive budget")
    return free_bytes >= budget_bytes + reserve_bytes


def allocator_fraction(
    budget_bytes: int,
    reserve_bytes: int,
    vram_total_bytes: int,
    *,
    device_total_bytes: int | None,
) -> float:
    """One worker process's ``set_per_process_memory_fraction`` for its own budget (366(3)).

    PyTorch multiplies the fraction by the device's own total memory (torch 2.14.0
    ``torch/cuda/memory.py``: "Allowed memory equals total_memory * fraction"), so the base
    is ``device_total_bytes`` (``torch.cuda.get_device_properties(i).total_memory``) where
    the caller knows it, and the host profile's ``vram_total_bytes`` otherwise. The budget
    plus reserve must fit the base used.
    """
    base = vram_total_bytes if device_total_bytes is None else device_total_bytes
    for value in (budget_bytes, reserve_bytes, vram_total_bytes, base):
        if type(value) is not int or value < 0:
            raise AdmissionError("allocator fraction needs non-negative integer byte counts")
    if budget_bytes < 1 or budget_bytes + reserve_bytes > base:
        raise AdmissionError("budget must be positive and fit with its reserve")
    return budget_bytes / base


def check_warm_binding(resources: ResourceSettings, warm_pool: object | None) -> None:
    """``unload: warm`` needs the service's approved warm pool block, and vice versa (Q5)."""
    warm = resources.lifecycle.unload == "warm"
    if warm and warm_pool is None:
        raise ValueError("lifecycle unload=warm needs the service's approved warm_pool block")
    if not warm and warm_pool is not None:
        raise ValueError("a warm_pool block needs lifecycle unload=warm")
