"""Shared ``service-signals/1`` wire types (decision 371; scaling note section 2).

The shapes follow the OCR ``ocr-v1`` front: public ``GET /health`` is liveness only and
carries no capacity; keyed ``GET /ready`` carries ``{"ready": bool, **capacity}``; the
capacity block is also part of ``/v1/service-info``. HTTP status is the contract.

A client never trusts a reading it cannot check: :func:`parse_ready_reading` returns
``None`` (unknown) when the body is malformed, internally inconsistent, or disagrees with the
status code. Keys a service adds beyond the shared block (OCR's image limits) are ignored.

``replicable`` is declared in code: a service whose state lives in a local store names that
store, and :func:`check_replicas` refuses ``max_replicas > 1`` for it (classes 1 and 3 of the
pre-mortem). Nothing here serves HTTP; adoption is batch S1.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal, get_args

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    ValidationError,
    model_validator,
)

SERVICE_SIGNALS_PROTOCOL = "service-signals/1"
SERVICE_STARTING_CODE = "service_starting"
# Protocol-bound: the code of an attached VLM backend that serves another model or release than
# the profile declares (S5 fix round 1). It is the ``/ready`` reason and the gateway's chat error
# code (503 before any work, 502 on an answer), both without ``Retry-After``: a configuration
# fault no wait clears, which the client side (S3 dispatch) excludes the endpoint for.
BACKEND_MISMATCH_CODE = "backend_identity_mismatch"

# Liveness is the only public signal (class 11); everything carrying capacity is keyed.
PUBLIC_SIGNAL_PATHS = frozenset({"/health"})
KEYED_SIGNAL_PATHS = frozenset({"/ready", "/v1/service-info", "/metrics"})
# Never counted against the request cap (class 20).
SIGNAL_PATHS = PUBLIC_SIGNAL_PATHS | KEYED_SIGNAL_PATHS

ServiceState = Literal["starting", "serving", "draining", "closed", "failed"]
CapacityUnit = Literal["requests", "images"]
StoreInterface = Literal["JobStore", "IdempotencyStore", "KnowledgeStore", "BudgetLedger"]

# Wire bound on an opaque per-process identifier (protocol-bound, not a deployment choice).
_REPLICA_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")


class _Wire(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class CapacitySnapshot(BaseModel):
    """The shared capacity block; derived fields must agree with their sources."""

    # Service-specific keys (OCR image limits, editor residency) are allowed and ignored.
    model_config = ConfigDict(extra="ignore", frozen=True, allow_inf_nan=False)

    state: ServiceState
    accepting: StrictBool
    saturated: StrictBool
    requests_limit: StrictInt = Field(ge=1)
    requests_active: StrictInt = Field(ge=0)
    requests_free: StrictInt = Field(ge=0)
    queue_limit: StrictInt = Field(ge=0)
    queue_depth: StrictInt = Field(ge=0)
    queue_free: StrictInt = Field(ge=0)
    slots_total: StrictInt = Field(ge=0)
    slots_busy: StrictInt = Field(ge=0)
    loaded: StrictBool
    loading: StrictBool
    unit: CapacityUnit
    replica_id: StrictStr
    retry_after_seconds: StrictInt = Field(ge=0)
    cold_start_seconds_last: StrictFloat | None
    cold_starts_total: StrictInt = Field(ge=0)

    @model_validator(mode="after")
    def validate_consistency(self) -> CapacitySnapshot:
        if self.requests_free != max(0, self.requests_limit - self.requests_active):
            raise ValueError("requests_free disagrees with requests_limit - requests_active")
        if self.queue_free != max(0, self.queue_limit - self.queue_depth):
            raise ValueError("queue_free disagrees with queue_limit - queue_depth")
        # A service without a queue (queue_limit 0) is saturated only by its request slots.
        queue_full = self.queue_limit > 0 and self.queue_free == 0
        if self.saturated != (self.requests_free == 0 or queue_full):
            raise ValueError("saturated disagrees with the free counts")
        if self.accepting != (self.state == "serving"):
            raise ValueError("accepting must equal state == serving")
        if self.slots_busy > self.slots_total:
            raise ValueError("slots_busy exceeds slots_total")
        if _REPLICA_ID.fullmatch(self.replica_id) is None:
            raise ValueError("replica_id is not an opaque identifier")
        last = self.cold_start_seconds_last
        if last is not None and not (math.isfinite(last) and last >= 0.0):
            raise ValueError("cold_start_seconds_last must be a non-negative finite number")
        if (last is None) != (self.cold_starts_total == 0):
            raise ValueError("cold_start_seconds_last is set exactly after a cold start")
        return self


class HealthBody(_Wire):
    """Public liveness body; by construction it cannot carry capacity (class 11).

    The scaling note's two bodies: 200 ``{"status": "ok", "service", "protocol_version"}``
    and 503 ``{"status": "unavailable", "reason"}`` (``service`` and ``protocol_version``
    optional there). A key that does not apply is read as absent when null and left out
    when sent (:meth:`wire`).
    """

    status: Literal["ok", "unavailable"]
    service: StrictStr | None = Field(default=None, min_length=1)
    protocol_version: Literal["service-signals/1"] | None = None
    reason: StrictStr | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def validate_reason(self) -> HealthBody:
        if self.status == "ok" and (self.service is None or self.protocol_version is None):
            raise ValueError("an ok body names its service and protocol_version")
        if (self.status == "ok") != (self.reason is None):
            raise ValueError("a reason is given exactly when the service is unavailable")
        return self

    def wire(self) -> dict[str, Any]:
        """The body as sent: keys that do not apply are left out."""
        return self.model_dump(exclude_none=True)

    @property
    def http_status(self) -> int:
        return 200 if self.status == "ok" else 503


@dataclass(frozen=True, slots=True)
class ReadyReading:
    """One checked ``/ready`` answer."""

    ready: bool
    capacity: CapacitySnapshot


def ready_body(ready: bool, capacity: CapacitySnapshot) -> tuple[int, dict[str, Any]]:
    """Status and body of ``GET /ready``; refuses ``ready`` outside ``serving``."""
    if ready and capacity.state != "serving":
        raise ValueError("only a serving replica can report ready")
    return (200 if ready else 503), {"ready": ready, **capacity.model_dump()}


def parse_ready_reading(status_code: int, body: object) -> ReadyReading | None:
    """A checked ``/ready`` reading, or ``None`` when it cannot be trusted (unknown)."""
    if status_code not in (200, 503) or not isinstance(body, Mapping):
        return None
    ready = body.get("ready")
    if type(ready) is not bool or ready != (status_code == 200):
        return None
    try:
        capacity = CapacitySnapshot.model_validate(dict(body))
    except ValidationError:
        return None
    if ready and capacity.state != "serving":
        return None
    return ReadyReading(ready=ready, capacity=capacity)


@dataclass(frozen=True, slots=True)
class Replication:
    """Whether a service may run as several processes, and the local stores that forbid it."""

    replicable: bool
    local_stores: tuple[StoreInterface, ...]

    def __post_init__(self) -> None:
        # A plain dataclass is not type-checked at run time (same class as review F4).
        if type(self.replicable) is not bool or any(
            store not in get_args(StoreInterface) for store in self.local_stores
        ):
            raise ValueError("replication needs a boolean and known store interfaces")
        if self.replicable == bool(self.local_stores):
            raise ValueError("a service is replicable exactly when it keeps no local store")
        if len(set(self.local_stores)) != len(self.local_stores):
            raise ValueError("a local store is named twice")


def check_replicas(replication: Replication, max_replicas: object) -> None:
    """Refuse a replica count the service's state cannot support (``scaling.max_replicas``)."""
    if type(max_replicas) is not int or max_replicas < 1:
        raise ValueError("scaling.max_replicas must be a positive integer")
    if max_replicas > 1 and not replication.replicable:
        stores = ", ".join(replication.local_stores)
        raise ValueError(
            f"scaling.max_replicas > 1 needs a shared store; this service keeps local {stores}"
        )
