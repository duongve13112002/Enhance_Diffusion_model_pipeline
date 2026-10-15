"""What the managed embedding service honours on the shared ``resources`` block (R-254).

Pure helpers shared by the profile shapes and the runtime settings; no ``config`` import.
The service starts one worker per device slot (its lease is one OS lock per GPU and its
scheduler keys workers by slot), caps placement through the library ``max_memory`` map
with a sizing check (no allocator cap yet), unloads as soon as its queue drains and proves
the release with an allocator-zero check after the model is closed. ``warm`` residency is
refused: it needs an explicit, user-approved warm-pool block with RAM, VRAM and CPU budgets
(CLAUDE.md section 8), which the embedding profile does not have.
"""

from __future__ import annotations

import re

from .resource_settings import ResourceCapabilities, ResourceSettings, check_capabilities

# A CPU block has no GPU memory to prove: it takes the one value that claims no allocator proof.
EMBEDDING_CUDA_CAPABILITIES = ResourceCapabilities(
    caps=frozenset({"none"}),
    shares=frozenset({"exclusive", "time_shared"}),
    unloads=frozenset({"on_drain"}),
    release_proofs=frozenset({"allocator_zero"}),
)
EMBEDDING_CPU_CAPABILITIES = ResourceCapabilities(
    caps=frozenset({"none"}),
    shares=frozenset({"exclusive"}),
    unloads=frozenset({"on_drain"}),
    release_proofs=frozenset({"process_exit"}),
)

_CUDA_DEVICE = re.compile(r"^(?:CUDA|cuda:)(0|[1-9][0-9]*)$")


def embedding_device_ids(resources: ResourceSettings) -> tuple[str, ...]:
    """Worker device slots in the backend's vocabulary: ``("cpu",)`` or ``CUDA<n>`` per GPU."""
    return tuple(f"CUDA{gpu}" for gpu in resources.gpu_ids) or ("cpu",)


def embedding_vram_budget_bytes(resources: ResourceSettings, device_id: str) -> int:
    """The VRAM budget of the worker on ``device_id`` (0 for the CPU slot)."""
    if device_id == "cpu":
        return 0
    matched = _CUDA_DEVICE.fullmatch(device_id)
    if matched is None or int(matched.group(1)) not in resources.gpu_vram_budget_bytes:
        raise ValueError("embedding device has no configured VRAM budget")
    return resources.gpu_vram_budget_bytes[int(matched.group(1))]


def allocator_is_zero(cuda: object, index: int) -> bool:
    """The ``allocator_zero`` release proof: no tensor bytes remain on the worker's device.

    Fails closed: a runtime without ``memory_allocated`` or with a non-integer answer proves
    nothing.
    """
    probe = getattr(cuda, "memory_allocated", None)
    if not callable(probe):
        return False
    allocated = probe(index)
    return type(allocated) is int and allocated == 0


def validate_embedding_workers(resources: ResourceSettings) -> None:
    """The runtime shape: one worker per device slot (the scheduler keys workers by slot)."""
    if resources.workers_per_gpu != 1:
        raise ValueError("embedding runs exactly one worker per device slot (workers_per_gpu 1)")


def validate_embedding_resources(resources: ResourceSettings) -> None:
    """Profile admission: the runtime shape plus the capability table of this service."""
    validate_embedding_workers(resources)
    check_capabilities(
        resources,
        EMBEDDING_CPU_CAPABILITIES if resources.device == "cpu" else EMBEDDING_CUDA_CAPABILITIES,
    )
