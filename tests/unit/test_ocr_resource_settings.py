"""Reusable resource block: topology shape and refusals that need no host profile."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from image_correction.resource_settings import (
    ResourceCapabilities,
    ResourceSettings,
    check_capabilities,
)

CPU: dict[str, Any] = {
    "device": "cpu",
    "gpu_ids": [],
    "workers_per_gpu": 2,
    "gpu_vram_budget_bytes": {},
    "gpu_reserve_bytes": 0,
    "ram_budget_bytes": 1024,
    "cpu_threads": 4,
    "share": "exclusive",
    "cap": "none",
    "lifecycle": {
        "unload": "on_drain",
        "idle_timeout_seconds": None,
        "release_proof": "process_exit",
    },
}
CUDA: dict[str, Any] = {
    **CPU,
    "device": "cuda",
    "gpu_ids": [0, 2],
    "gpu_vram_budget_bytes": {0: 100, 2: 200},
    "gpu_reserve_bytes": 5,
    "share": "time_shared",
    "cap": "allocator_fraction",
}


def build(base: dict[str, Any], **changes: Any) -> ResourceSettings:
    return ResourceSettings.model_validate({**base, **changes})


def test_worker_count_follows_topology() -> None:
    assert build(CPU).worker_count == 2
    assert build(CUDA).worker_count == 4
    assert (
        build(CUDA, workers_per_gpu=3, gpu_ids=[1], gpu_vram_budget_bytes={1: 9}).worker_count == 3
    )


@pytest.mark.parametrize("key", sorted(CPU))
def test_every_key_is_required(key: str) -> None:
    raw = {k: v for k, v in CPU.items() if k != key}
    with pytest.raises(ValidationError):
        ResourceSettings.model_validate(raw)


@pytest.mark.parametrize(
    "changes",
    [
        {"gpu_ids": [0]},
        {"gpu_vram_budget_bytes": {0: 1}},
        {"cap": "allocator_fraction"},
        {"share": "time_shared"},
        {"gpu_reserve_bytes": 1},
        {"ram_budget_bytes": 0},
        {"cpu_threads": 0},
        {"workers_per_gpu": 0},
        {"share": "budgeted"},
    ],
)
def test_cpu_block_refusals(changes: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        build(CPU, **changes)


@pytest.mark.parametrize(
    "changes",
    [
        {"gpu_ids": []},
        {"gpu_ids": [2, 0]},
        {"gpu_ids": [0, 0], "gpu_vram_budget_bytes": {0: 1}},
        {"gpu_ids": [-1], "gpu_vram_budget_bytes": {-1: 1}},
        {"gpu_vram_budget_bytes": {0: 100}},
        {"gpu_vram_budget_bytes": {0: 100, 2: 0}},
        {"gpu_vram_budget_bytes": {0: 100, 3: 5}},
        {"gpu_vram_budget_bytes": {0: "100", 2: 200}},
        {"gpu_reserve_bytes": -1},
        # B2 enables budgeted at the block level; an unknown share is still refused.
        {"share": "dedicated"},
    ],
)
def test_cuda_block_refusals(changes: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        build(CUDA, **changes)


def test_budget_keys_survive_a_json_round_trip() -> None:
    settings = build(CUDA)
    again = ResourceSettings.model_validate_json(settings.model_dump_json())
    assert again.gpu_vram_budget_bytes == {0: 100, 2: 200}


def test_lifecycle_requires_a_finite_idle_timeout_exactly_when_warm() -> None:
    warm = {"unload": "warm", "idle_timeout_seconds": 30.0, "release_proof": "process_exit"}
    assert build(CPU, lifecycle=warm).lifecycle.idle_timeout_seconds == 30.0
    for bad in (
        {**warm, "idle_timeout_seconds": None},
        {**warm, "idle_timeout_seconds": 0.0},
        {**warm, "idle_timeout_seconds": float("inf")},
        {**warm, "unload": "on_drain"},
    ):
        with pytest.raises(ValidationError):
            build(CPU, lifecycle=bad)


def test_capabilities_refuse_what_a_service_cannot_honour() -> None:
    capabilities = ResourceCapabilities(
        caps=frozenset({"none"}),
        shares=frozenset({"exclusive"}),
        unloads=frozenset({"on_drain"}),
        release_proofs=frozenset({"process_exit"}),
    )
    check_capabilities(build(CPU), capabilities)
    with pytest.raises(ValueError, match="cap"):
        check_capabilities(build(CUDA), capabilities)
    narrower = ResourceCapabilities(
        frozenset({"none", "allocator_fraction"}),
        frozenset(),
        frozenset({"on_drain"}),
        frozenset({"process_exit"}),
    )
    with pytest.raises(ValueError, match="share"):
        check_capabilities(build(CPU), narrower)
    with pytest.raises(ValueError, match="release_proof"):
        check_capabilities(
            build(CPU, lifecycle={**CPU["lifecycle"], "release_proof": "allocator_zero"}),
            ResourceCapabilities(
                frozenset({"none"}),
                frozenset({"exclusive"}),
                frozenset({"on_drain"}),
                frozenset({"process_exit"}),
            ),
        )
