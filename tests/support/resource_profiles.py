"""Profile fragments for the shared ``resources`` block (R-254, R-255); test-only builders."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any


def resource_block(
    gpu_ids: Sequence[int] = (),
    *,
    vram: int = 6 << 30,
    ram: int = 8 << 30,
    cpu_threads: int = 2,
    reserve: int = 0,
    workers_per_gpu: int = 1,
    share: str = "time_shared",
    cap: str = "allocator_fraction",
    unload: str = "on_drain",
    idle_timeout_seconds: float | None = None,
    release_proof: str = "allocator_zero",
) -> dict[str, Any]:
    """One ``resources`` mapping; an empty ``gpu_ids`` builds the CPU form."""
    if not gpu_ids:
        return {
            "device": "cpu",
            "gpu_ids": [],
            "workers_per_gpu": workers_per_gpu,
            "gpu_vram_budget_bytes": {},
            "gpu_reserve_bytes": 0,
            "ram_budget_bytes": ram,
            "cpu_threads": cpu_threads,
            "share": "exclusive",
            "cap": "none",
            "lifecycle": {
                "unload": unload,
                "idle_timeout_seconds": idle_timeout_seconds,
                "release_proof": "process_exit",
            },
        }
    return {
        "device": "cuda",
        "gpu_ids": list(gpu_ids),
        "workers_per_gpu": workers_per_gpu,
        "gpu_vram_budget_bytes": dict.fromkeys(gpu_ids, vram),
        "gpu_reserve_bytes": reserve,
        "ram_budget_bytes": ram,
        "cpu_threads": cpu_threads,
        "share": share,
        "cap": cap,
        "lifecycle": {
            "unload": unload,
            "idle_timeout_seconds": idle_timeout_seconds,
            "release_proof": release_proof,
        },
    }


def embedding_resource_block(
    gpu_ids: Sequence[int] = (),
    *,
    vram: int = 6 << 30,
    ram: int = 8 << 30,
    reserve: int = 0,
    cpu_threads: int = 2,
    idle_timeout_seconds: float = 0.0,
    share: str = "exclusive",
) -> dict[str, Any]:
    """The ``resources`` mapping of the managed embedding service (a positive timeout is warm)."""
    warm = idle_timeout_seconds > 0.0
    return resource_block(
        gpu_ids,
        vram=vram,
        ram=ram,
        reserve=reserve,
        cpu_threads=cpu_threads,
        share=share,
        cap="none",
        unload="warm" if warm else "on_drain",
        idle_timeout_seconds=idle_timeout_seconds if warm else None,
    )


def lease_block(
    *,
    directory: str = ".tmp/leases",
    timeout_seconds: float | None = 1.0,
    host_service_set: str | None = None,
) -> dict[str, Any]:
    return {
        "lease_directory": directory,
        "lease_timeout_seconds": timeout_seconds,
        "host_service_set": host_service_set,
    }


def gpu_resource_overrides(
    gpu_ids: Sequence[int] = (), *, lease: dict[str, Any] | None = None, **resource: Any
) -> dict[str, Any]:
    """``resources`` plus ``gpu_lease`` keys for a service profile (CPU: lease is null)."""
    block = resource_block(gpu_ids, **resource)
    if block["device"] == "cpu":
        return {"resources": block, "gpu_lease": None}
    return {"resources": block, "gpu_lease": lease if lease is not None else lease_block()}
