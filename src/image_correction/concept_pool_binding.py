"""The record that binds an auto-bundle ``concept_id`` to a pool result (R3-ROUTE-A W1, dec. 130).

A request-v3 keyword names a concept and the ``pool_sha256`` of the versioned result that
offered it. The knowledge service never trusts that pair on its own: every ok pool it answers is
recorded here, under the principal that asked, with the job, the digest of the normalized keyword
text, the catalogue and index revision it was scored on, and the asset ids of each pooled concept.
The freeze then asks this record, not the client, which assets the concept may emit.

The record is in-process, bounded in entries and in age (both profile values), and never durable:
after a restart or an expiry a v3 freeze is refused with ``concept_binding_unknown`` and the caller
reports an explicit failure; the replay of an already frozen bundle never reads it (the operation
file answers first). One listener process runs per service (``LISTENER_SERVER_WORKERS``), so one
registry is the whole record.
"""

from __future__ import annotations

import math
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Mapping
from dataclasses import dataclass


class PoolBindingError(ValueError):
    """A pool binding or the registry settings are invalid."""


@dataclass(frozen=True, slots=True)
class PoolBinding:
    """One ok pool result as the service recorded it."""

    job_id: str
    query_sha256: str
    snapshot_id: str
    catalogue_sha256: str
    # Concept id -> the freeze allowlist: all eligible ids in v1, ordered representatives in v2.
    concepts: Mapping[str, tuple[str, ...]]
    # The complete catalogue membership bound by the v2 response, retained on the server.
    catalogue_asset_ids: Mapping[str, tuple[str, ...]] | None = None


class PoolBindingRegistry:
    """A bounded, time-limited map of (principal, ``pool_sha256``) to the recorded result."""

    def __init__(
        self,
        *,
        max_entries: int,
        ttl_seconds: float,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        if isinstance(max_entries, bool) or not isinstance(max_entries, int) or max_entries < 1:
            raise PoolBindingError("max_entries must be a positive integer")
        if (
            isinstance(ttl_seconds, bool)
            or not isinstance(ttl_seconds, int | float)
            or not math.isfinite(ttl_seconds)
            or ttl_seconds <= 0
        ):
            raise PoolBindingError("ttl_seconds must be a finite positive number")
        self._max_entries = max_entries
        self._ttl = float(ttl_seconds)
        self._monotonic = monotonic
        self._lock = threading.Lock()
        self._entries: OrderedDict[tuple[str, str], tuple[float, PoolBinding]] = OrderedDict()

    def record(self, principal_id: str, pool_sha256: str, binding: PoolBinding) -> None:
        if not principal_id or not pool_sha256:
            raise PoolBindingError("a binding needs its principal and its pool digest")
        key = (principal_id, pool_sha256)
        now = self._monotonic()
        with self._lock:
            self._purge(now)
            self._entries.pop(key, None)
            self._entries[key] = (now, binding)
            while len(self._entries) > self._max_entries:
                self._entries.popitem(last=False)

    def lookup(self, principal_id: str, pool_sha256: str) -> PoolBinding | None:
        """The binding recorded for this principal and digest, or ``None`` (unknown or expired)."""

        with self._lock:
            self._purge(self._monotonic())
            found = self._entries.get((principal_id, pool_sha256))
        return None if found is None else found[1]

    def __len__(self) -> int:
        with self._lock:
            self._purge(self._monotonic())
            return len(self._entries)

    def _purge(self, now: float) -> None:
        # Entries are in insertion order, so the oldest are first and the scan stops at the first
        # live one.
        while self._entries:
            key, (issued, _) = next(iter(self._entries.items()))
            if now - issued < self._ttl:
                return
            del self._entries[key]


__all__ = ["PoolBinding", "PoolBindingError", "PoolBindingRegistry"]
