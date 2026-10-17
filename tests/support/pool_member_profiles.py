"""Test helpers for the concept-pool member profiles (reranker, restorer; R3-SERVICE-RESOURCES B4).

Both committed example profiles carry ``resources`` + ``gpu_lease``; these helpers turn the raw
block into the CPU form or edit one budget, so a test states its intent in one call.
"""

from __future__ import annotations

from typing import Any


def to_cpu(block: dict[str, Any], *, ram_budget_bytes: int | None = None) -> None:
    """Rewrite ``block`` (a member block) in place to its CPU form: no GPU ids, budgets, reserve
    or lease, cap ``none``, share ``exclusive``."""

    resources = block["resources"]
    block["resources"] = {
        "device": "cpu",
        "gpu_ids": [],
        "workers_per_gpu": 1,
        "gpu_vram_budget_bytes": {},
        "gpu_reserve_bytes": 0,
        "ram_budget_bytes": (
            resources["ram_budget_bytes"] if ram_budget_bytes is None else ram_budget_bytes
        ),
        "cpu_threads": resources["cpu_threads"],
        "share": "exclusive",
        "cap": "none",
        "lifecycle": dict(resources["lifecycle"]),
    }
    block["gpu_lease"] = None


def set_vram_budget(block: dict[str, Any], budget_bytes: int, gpu: int = 0) -> None:
    block["resources"]["gpu_vram_budget_bytes"] = {gpu: budget_bytes}


def set_ram_budget(block: dict[str, Any], budget_bytes: int) -> None:
    block["resources"]["ram_budget_bytes"] = budget_bytes
