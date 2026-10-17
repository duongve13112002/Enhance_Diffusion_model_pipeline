"""Measured cold start of one service process (decisions 371, 373; scaling note sections 2, 6).

A service records, on its own ``time.monotonic()``, how long its first request of a cold period
took: from admission to the first 2xx answer, with the model loading in between. The number is
published as ``cold_start_seconds_last`` in the capacity block and in the keyed
``signals.cold_start`` block of ``GET /v1/service-info``. It is a measurement or it is ``null``;
nothing here estimates.

Fail-closed rules (each has a test in ``tests/unit/test_service_cold_start.py``):

* A cold period opens only for a request admitted while the service is ``serving``, holds nothing
  (``loaded`` and ``loading`` both false) and can count its own loads (:class:`LoadReading`). Only
  that request, the opener, can record: a joiner that arrives during the period never does.
* The opener records only when it ends with a 2xx **and** the service's load count rose between
  admission and the answer, so a route that answered without loading a model records nothing.
  Failed, refused, cancelled and timed-out openers close the period and record nothing.
* The recorder is bound to the ``profile_sha256`` and ``replica_id`` of its process. Without a
  profile identity it is disabled and always reads ``null``. A new process starts at ``null``.
* Durations only: the clock is monotonic and its values never leave the process; a value that is
  not a finite non-negative number is refused.

``min_replicas`` (the scaling gate) counts running service processes, not resident weights. This
module says nothing about keeping a model loaded.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from image_correction.config import RuntimeSettings

COLD_START_BASIS = "first_admitted_request"

# Wire-bound: the shape of an opaque scope label and of a profile digest.
_SCOPE = re.compile(r"[a-z][a-z0-9_]{0,63}")
_SHA256 = re.compile(r"[0-9a-f]{64}")


def _finite_seconds(value: object) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
        and value >= 0
    )


def profile_identity_sha256(settings: RuntimeSettings) -> str:
    """The digest a service binds its cold-start reading to: the whole validated profile.

    The harness computes the same digest from the same profile file, so a reading from another
    profile, or from a profile that changed after the process started, is refused.
    """
    # Imported here so the load-count types stay usable from modules ``config`` itself reaches.
    from image_correction.config import runtime_settings_identity_payload

    payload = json.dumps(
        runtime_settings_identity_payload(settings),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    )
    return hashlib.sha256(payload.encode("ascii")).hexdigest()


@dataclass(frozen=True, slots=True)
class LoadReading:
    """What a service can say about its own model loads, read at admission and at the answer.

    ``loads_total`` counts completed loads in this process (monotonic). ``seconds_last`` is the
    duration of the latest one on the service's own clock, or ``None`` when it did not time it.
    ``scope`` names what that duration covers (``worker_spawn_to_ready``, ``model_load``, ...).
    """

    loads_total: int
    seconds_last: float | None
    scope: str

    def __post_init__(self) -> None:
        # A plain dataclass is not type-checked at run time.
        if type(self.loads_total) is not int or self.loads_total < 0:
            raise ValueError("loads_total must be a non-negative integer")
        if self.seconds_last is not None and not _finite_seconds(self.seconds_last):
            raise ValueError("seconds_last must be a finite non-negative number or None")
        if not isinstance(self.scope, str) or _SCOPE.fullmatch(self.scope) is None:
            raise ValueError("scope must be a short lowercase label")


def combine_loads(parts: Iterable[tuple[int, float | None]], *, scope: str) -> LoadReading | None:
    """One reading from several load sources (workers); ``None`` when there is no source.

    The total is the sum of the loads; the duration is the slowest latest load, so a pool of
    workers never reports a figure faster than its slowest member, and its scope says so.
    """
    items = list(parts)
    if not items:
        return None
    seconds = [value for _, value in items if value is not None]
    return LoadReading(
        loads_total=sum(count for count, _ in items),
        seconds_last=max(seconds) if seconds else None,
        scope=scope if len(items) == 1 else f"{scope}_slowest",
    )


@dataclass(frozen=True, slots=True, eq=False)
class ColdTicket:
    """Proof that this request opened the current cold period."""

    started: float
    loads_at_open: int


@dataclass(frozen=True, slots=True)
class ColdStartReading:
    """The published reading: all ``None`` until one cold start has completed."""

    profile_sha256: str | None
    replica_id: str
    cold_starts_total: int
    seconds_last: float | None
    load_seconds_last: float | None
    load_scope: str | None

    def wire(self) -> dict[str, Any]:
        return {
            "basis": COLD_START_BASIS,
            "profile_sha256": self.profile_sha256,
            "replica_id": self.replica_id,
            "cold_starts_total": self.cold_starts_total,
            "seconds_last": self.seconds_last,
            "load_seconds_last": self.load_seconds_last,
            "load_scope": self.load_scope,
        }


class ColdStartRecorder:
    """The cold-start measurement of one service process."""

    def __init__(
        self,
        *,
        profile_sha256: str | None,
        replica_id: str,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if profile_sha256 is not None and (
            not isinstance(profile_sha256, str) or _SHA256.fullmatch(profile_sha256) is None
        ):
            raise ValueError("profile_sha256 must be a lowercase sha256 hex digest or None")
        self._profile = profile_sha256
        self._replica_id = replica_id
        self._clock = clock
        self._lock = threading.Lock()
        self._open: ColdTicket | None = None
        self._total = 0
        self._seconds: float | None = None
        self._load_seconds: float | None = None
        self._load_scope: str | None = None

    @property
    def enabled(self) -> bool:
        return self._profile is not None

    def open(
        self, *, serving: bool, loaded: bool, loading: bool, load: LoadReading | None
    ) -> ColdTicket | None:
        """A ticket when this admission starts a cold period, else ``None`` (joined or warm)."""
        if (
            self._profile is None
            or serving is not True
            or loaded is not False
            or loading is not False
            or load is None
        ):
            return None
        with self._lock:
            if self._open is not None:
                return None
            ticket = ColdTicket(started=self._clock(), loads_at_open=load.loads_total)
            self._open = ticket
            return ticket

    def close(self, ticket: ColdTicket, *, status: int | None, load: LoadReading | None) -> bool:
        """End the period; record only a 2xx opener whose service loaded in between."""
        with self._lock:
            if self._open is not ticket:
                return False
            self._open = None
            if (
                type(status) is not int
                or not 200 <= status < 300
                or load is None
                or load.loads_total <= ticket.loads_at_open
            ):
                return False
            elapsed = self._clock() - ticket.started
            if not _finite_seconds(elapsed):
                return False
            self._total += 1
            self._seconds = float(elapsed)
            self._load_seconds = None if load.seconds_last is None else float(load.seconds_last)
            self._load_scope = load.scope
            return True

    def reading(self) -> ColdStartReading:
        with self._lock:
            return ColdStartReading(
                profile_sha256=self._profile,
                replica_id=self._replica_id,
                cold_starts_total=self._total,
                seconds_last=self._seconds,
                load_seconds_last=self._load_seconds,
                load_scope=self._load_scope,
            )


__all__ = [
    "COLD_START_BASIS",
    "ColdStartReading",
    "ColdStartRecorder",
    "ColdTicket",
    "LoadReading",
    "combine_loads",
    "profile_identity_sha256",
]
