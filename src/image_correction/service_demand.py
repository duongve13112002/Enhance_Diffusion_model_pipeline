"""Demand that waits for a service (S6, decisions 371, 418): the ``service_demand_waiting`` gauge.

A client of another service (the correction process calling SAM 3, the VLM, the embedding
service, DINO or the image generator) counts the logical calls that were admitted but have no
endpoint to send to yet: the dispatch run's last step was ``probe`` or ``wait``. That is the
number an orchestrator needs to scale a service up from zero; it never loads a model or starts
a process itself. The gauge is read-only evidence: a run leaves it on ``send``, ``stop``,
``abandon_probe``, ``close`` or a step that raises, and one whose caller vanished is dropped at its
call deadline, so the count is computed from live registrations and cannot go negative.

The set of services is closed (a typo is refused at pool construction, not exported), and a
process publishes only the services it has a client pool for.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Literal, get_args

# The label value of the gauge is the ``service`` label the target service publishes itself
# (``service_ready{service=...}``, ``service-info``): the gauge counts demand on that target, and a
# scraper joins the two series on one string. Pinned to the fronts' own names by
# ``test_each_demand_label_is_the_label_its_target_service_publishes``. The Images Generations
# client calls an image service, whose front is ``local-editor``.
DemandService = Literal[
    "sam3-segmentation",
    "qwen-vlm-gateway",
    "managed-embedding",
    "dino",
    "local-editor",
    "correction",
]
# Protocol-bound: these are the ``service`` label values of the exported gauge.
DEMAND_SERVICES: tuple[str, ...] = get_args(DemandService)

METRIC_NAME = "service_demand_waiting"


class DemandGauge:
    """Live registrations of waiting calls, keyed by the dispatch run that owns each."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._declared: set[str] = set()
        self._waiting: dict[object, tuple[str, float, Callable[[], float]]] = {}

    def declare(self, service: str) -> None:
        """Make ``service`` part of this process's exported set; unknown names are refused."""
        if service not in DEMAND_SERVICES:
            raise ValueError(f"unknown demand service {service!r}")
        with self._lock:
            self._declared.add(service)

    def begin(
        self, run: object, service: str, *, deadline: float, clock: Callable[[], float]
    ) -> None:
        """Register ``run`` as waiting until ``deadline`` on ``clock`` (the pool's own clock)."""
        if service not in DEMAND_SERVICES:
            raise ValueError(f"unknown demand service {service!r}")
        with self._lock:
            self._declared.add(service)
            self._waiting[run] = (service, deadline, clock)
            self._prune()

    def end(self, run: object) -> None:
        """Remove ``run``; removing one that is not registered is a no-op."""
        with self._lock:
            self._waiting.pop(run, None)

    def _prune(self) -> None:
        for key, (_service, deadline, clock) in list(self._waiting.items()):
            if clock() >= deadline:
                del self._waiting[key]

    def snapshot(self) -> dict[str, int]:
        """The waiting count of every declared service (0 when none), in a stable order."""
        with self._lock:
            self._prune()
            counts = {service: 0 for service in DEMAND_SERVICES if service in self._declared}
            for service, _deadline, _clock in self._waiting.values():
                counts[service] += 1
            return counts


# One gauge per process: the pools of a process share it and its signal front exports it.
PROCESS_DEMAND = DemandGauge()
