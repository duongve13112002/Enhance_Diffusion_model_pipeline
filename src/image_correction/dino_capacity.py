"""Fail-closed capacity admission after discovery; never silently drop selected GPUs."""

from __future__ import annotations

from typing import Any

from .dino_artifacts import DinoError
from .dino_settings import DinoSettings


class DinoCapacityError(DinoError):
    def __init__(self, capacity: dict[str, Any], message: str) -> None:
        super().__init__("capacity_unsupported")
        self.capacity = capacity
        self.message = message


def effective_dino_capacity(
    settings: DinoSettings, effective_devices: tuple[str, ...], *, evidence_class: str
) -> dict[str, Any]:
    capacity = {
        "configured_device_ids": list(settings.device_ids),
        "configured_worker_count": settings.worker_count,
        "effective_device_ids": list(effective_devices),
        "effective_worker_count": len(effective_devices),
        "max_batch_size": settings.max_batch_size,
        "max_parallel_images": len(effective_devices) * settings.max_batch_size,
        "execution_mode": "parallel_workers" if len(effective_devices) >= 2 else "micro_batching",
        "evidence_class": evidence_class,
        "status": "available",
    }
    if settings.max_batch_size == 1 and len(effective_devices) < 2:
        capacity["status"] = "refused"
        raise DinoCapacityError(capacity, "max_batch_size=1 requires effective worker_count >= 2")
    if effective_devices != settings.device_ids:
        capacity["status"] = "refused"
        raise DinoCapacityError(
            capacity,
            "worker_count/effective topology mismatch; configured devices cannot be ignored",
        )
    return capacity
