"""What a concept-pool member honours on the shared ``resources`` block (R-254; decision 411).

The reranker and the diacritics restorer are loaded in process by the knowledge host's
``ConceptModelPool``, which owns residency. Helpers shared by both member profiles and their
backends; no ``config`` import. A member:

* runs one worker on one device (the pool is built for one ``device_id``, and a Transformers
  model is loaded once per device);
* is sized by the library ``max_memory`` map and a free-memory check, with no allocator cap
  (neither backend sets ``set_per_process_memory_fraction``), so ``cap`` is ``none``;
* time-shares the GPU through the pool's host lease (``exclusive`` is the ``dedicated`` mode the
  pool refuses; ``budgeted`` needs an enforced cap and a ledger hold, which the pool lacks);
* unloads when its users return it (``on_drain``); keeping a model resident is the pool's own
  approved ``warm_pool`` block (decisions 388, 399), never a per-member lifecycle;
* proves its release at pool level: two members share one process, so a member cannot show
  ``memory_allocated == 0`` for itself while its peer is loaded.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Callable, Coroutine, Mapping
from types import MappingProxyType
from typing import Any, Final

from .resource_settings import ResourceCapabilities, ResourceSettings, check_capabilities
from .resources import wait_non_abandonable_task

POOL_MEMBER_CUDA_CAPABILITIES: Final = ResourceCapabilities(
    caps=frozenset({"none"}),
    shares=frozenset({"time_shared"}),
    unloads=frozenset({"on_drain"}),
    release_proofs=frozenset({"allocator_zero_on_drain"}),
)
# A CPU block has no GPU memory: the pool's drain check has no device to probe, so the same
# proof kind holds vacuously.
POOL_MEMBER_CPU_CAPABILITIES: Final = ResourceCapabilities(
    caps=frozenset({"none"}),
    shares=frozenset({"exclusive"}),
    unloads=frozenset({"on_drain"}),
    release_proofs=frozenset({"allocator_zero_on_drain"}),
)

_CUDA_DEVICE = re.compile(r"^cuda:(0|[1-9][0-9]*)$")

# Keys that moved onto ``resources`` / ``gpu_lease`` (both members) and keys removed with their
# reason, so a stale profile fails by name instead of by "extra inputs".
MEMBER_REMOVED_RESOURCE_KEYS: Final[Mapping[str, str]] = MappingProxyType(
    {
        "device_ids": "resources.device and resources.gpu_ids",
        "max_ram_bytes": "resources.ram_budget_bytes",
        "max_vram_bytes_per_worker": "resources.gpu_vram_budget_bytes per GPU id",
        "gpu_sharing": "resources.share and the gpu_lease block",
    }
)


async def load_member_in_thread[B](
    load: Callable[[], B], *, close: Callable[[B], Coroutine[Any, Any, None]]
) -> B:
    """Run a member's blocking ``load`` in a thread and never abandon what it builds.

    A thread cannot be interrupted, so a load whose caller is cancelled or out of time is joined,
    and the backend it built is closed, before the cancellation is raised. The pool returns the
    host GPU lease only after that: no peer is admitted beside a load that still runs, and no
    model stays on the GPU without an owner. A failed close is raised instead of the
    cancellation; the pool's allocator proof then decides about the lease.
    """

    task = asyncio.create_task(asyncio.to_thread(load))
    try:
        return await wait_non_abandonable_task(task)
    except asyncio.CancelledError:
        if not task.cancelled() and task.exception() is None:
            # Fails closed. This close has no time limit of its own: while it hangs, the load has
            # not ended and the model may still be on the GPU, so the pool keeps the host lease,
            # the next caller runs into its own limit, and the pool's ``aclose`` names the member
            # after ``teardown_seconds``.
            # A failed close is not repeated either: the pool never received this backend, so a
            # retry only repeats the allocator proof, and the lease is held until that reads zero.
            await wait_non_abandonable_task(asyncio.create_task(close(task.result())))
        raise


def pool_member_device_ids(resources: ResourceSettings) -> tuple[str, ...]:
    """The member's device in the pool's vocabulary: ``("cpu",)`` or ``cuda:<id>``."""
    return tuple(f"cuda:{gpu}" for gpu in resources.gpu_ids) or ("cpu",)


def pool_member_vram_budget_bytes(resources: ResourceSettings, device_id: str) -> int:
    """The VRAM budget of the member on ``device_id`` (0 on the CPU)."""
    if device_id == "cpu":
        return 0
    matched = _CUDA_DEVICE.fullmatch(device_id)
    if matched is None or int(matched.group(1)) not in resources.gpu_vram_budget_bytes:
        raise ValueError("pool member device has no configured VRAM budget")
    return resources.gpu_vram_budget_bytes[int(matched.group(1))]


def validate_pool_member_host_set(host_service_set: str | None) -> None:
    """A member's ``gpu_lease.host_service_set`` stays ``null``: one member profile serves every
    pool profile, so the host file is the pool's ``gpu_sharing.host_service_set`` and a member
    value would be read by nothing."""
    if host_service_set is not None:
        raise ValueError(
            "a pool member's gpu_lease.host_service_set must be null: the host file is named "
            "by the concept model pool's gpu_sharing.host_service_set"
        )


def validate_pool_member_resources(resources: ResourceSettings) -> None:
    """Profile admission: the runtime shape plus the capability table of a pool member."""
    if resources.workers_per_gpu != 1:
        raise ValueError("a pool member runs exactly one worker (workers_per_gpu 1)")
    if len(resources.gpu_ids) > 1:
        raise ValueError("a pool member runs on one device (one GPU id)")
    capabilities = (
        POOL_MEMBER_CPU_CAPABILITIES if resources.device == "cpu" else POOL_MEMBER_CUDA_CAPABILITIES
    )
    check_capabilities(resources, capabilities)
