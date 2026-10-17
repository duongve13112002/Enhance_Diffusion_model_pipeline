"""The shared HTTP front of ``service-signals/1`` (decisions 371, 373; scaling note section 2).

One module serves every project listener: the keyed ``GET /ready`` and ``GET /metrics``, the
``signals`` block of ``GET /v1/service-info`` and the ``Retry-After`` advice on refusals. A
service supplies only a :class:`SignalSource` that reads its own counters; the wire shape is
built through :class:`~image_correction.service_signals.CapacitySnapshot`, so the derived
fields can never disagree with the counts.

Fail-closed invariants:

* ``/ready`` is 200 only for a ``serving`` source that is not stranded and whose counters
  validate; every other result, including an exception while reading them, is 503 with a
  fixed ``reason`` (``READY_REASONS``). ``saturated`` alone never makes it 503.
* ``/health`` is failed only through :meth:`SignalFront.health_failure` (``failed``,
  ``closed``, a stranded reader); load, saturation and an unloaded model never fail it.
* Signal requests are the ``GET``/``HEAD`` requests on the exact paths of ``SIGNAL_PATHS``
  (:func:`is_signal_request`) and are never counted against a request cap.
* ``Retry-After`` is added only to a 429, to a 503 whose error code is in
  ``TRANSIENT_503_CODES`` (:class:`RetryAfterMiddleware`) and to a ``/ready`` 503 whose state
  is transient (``ADVISED_READY_REASONS``, set by the ready handler itself, so the public
  body-less answer carries it too); its value is the profile integer. A state that needs a
  restart (``failed``, ``closed``, a stranded resource) carries none.
* With ``signals.ready_public`` the ``/ready`` body is exactly ``{"ready": bool}``; the
  capacity block stays behind the service key in ``/v1/service-info``.

``starting`` and ``draining`` are states of the block, but uvicorn runs the lifespan startup
before it binds the socket (``uvicorn/server.py`` ``startup``), so no HTTP-observable
``starting`` exists in this batch; drain is batch S2. The cold-start fields are reported as
unmeasured (``null`` and ``0``) until batch S6.
"""

from __future__ import annotations

import secrets
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol

from fastapi import FastAPI
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from image_correction.config import RuntimeSettings, SignalsSettings
from image_correction.json_depth import MAX_REQUEST_JSON_DEPTH, loads_bounded
from image_correction.service_signals import (
    SERVICE_SIGNALS_PROTOCOL,
    SERVICE_STARTING_CODE,
    SIGNAL_PATHS,
    CapacitySnapshot,
    CapacityUnit,
    Replication,
    ServiceState,
)

# Protocol-bound: the not-ready reasons of a 503 ``/ready`` body.
READY_REASONS = frozenset(
    {
        SERVICE_STARTING_CODE,
        "service_draining",
        "service_closed",
        "service_failed",
        "cleanup_failed",
    }
)
_STATE_REASON: Mapping[str, str] = {
    "starting": SERVICE_STARTING_CODE,
    "draining": "service_draining",
    "closed": "service_closed",
    "failed": "service_failed",
}
# Protocol-bound: the not-ready reasons that clear without a restart; the others
# (``service_closed``, ``service_failed``, ``cleanup_failed``) need one and carry no advice.
ADVISED_READY_REASONS = frozenset({SERVICE_STARTING_CODE, "service_draining"})
# Protocol-bound: a 503 error code that advises waiting. A permanent refusal (disabled route,
# unsupported runtime) or a fault that needs a restart (stranded lease) never carries advice.
TRANSIENT_503_CODES = frozenset(
    {
        *ADVISED_READY_REASONS,
        "service_busy",
        "service_shutting_down",
        "store_capacity_exhausted",
        "gpu_lease_conflict",
        "upstream_unavailable",
        "managed_embedding_overloaded",
    }
)
# Protocol-bound: a 429 code that no wait changes (the editor answers an over-limit output with
# 429); every other 429 is an admission refusal and advises waiting.
PERMANENT_429_CODES = frozenset({"resource_limited"})
# Parser-bound: the largest 503 body inspected for its error code; a larger one is passed through.
RETRY_AFTER_PEEK_BYTES = 4_096
_METRICS_CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"


@dataclass(frozen=True, slots=True)
class SignalPolicy:
    """The three ``signals`` profile values, as the front needs them."""

    retry_after_seconds: int
    metrics_enabled: bool
    ready_public: bool

    @classmethod
    def from_settings(cls, settings: SignalsSettings) -> SignalPolicy:
        return cls(
            retry_after_seconds=settings.retry_after_seconds,
            metrics_enabled=settings.metrics_enabled,
            ready_public=settings.ready_public,
        )

    def __post_init__(self) -> None:
        # A plain dataclass is not type-checked at run time.
        if (
            type(self.retry_after_seconds) is not int
            or self.retry_after_seconds < 0
            or type(self.metrics_enabled) is not bool
            or type(self.ready_public) is not bool
        ):
            raise ValueError("signal policy needs a non-negative integer and two booleans")

    @property
    def public_paths(self) -> frozenset[str]:
        """The paths the inbound key middleware lets through without a credential."""
        return frozenset({"/health", "/ready"}) if self.ready_public else frozenset({"/health"})


@dataclass(frozen=True, slots=True)
class SignalCounters:
    """What one service reads from its own state; every derived field is computed here."""

    state: ServiceState
    requests_limit: int
    requests_active: int
    queue_limit: int
    queue_depth: int
    slots_total: int
    slots_busy: int
    loaded: bool
    unit: CapacityUnit
    loading: bool = False
    stranded: bool = False
    fault_code: str | None = None
    # Service-specific block keys (OCR image limits); ignored by the shared parser.
    extra: Mapping[str, Any] = field(default_factory=dict)


class SignalSource(Protocol):
    def counters(self) -> SignalCounters: ...


@dataclass(frozen=True, slots=True)
class SignalContext:
    """What a composition hands an app factory: the profile policy and the replication."""

    policy: SignalPolicy
    replication: Replication

    @classmethod
    def from_runtime(cls, settings: RuntimeSettings) -> SignalContext:
        """From validated ``RuntimeSettings`` (its ``signals`` block and ``replication()``)."""
        return cls(SignalPolicy.from_settings(settings.signals), settings.replication())

    def front(self, service: str, source: SignalSource) -> SignalFront:
        return SignalFront(
            service=service, source=source, policy=self.policy, replication=self.replication
        )


class ActiveRequests:
    """The one count of requests a boundary admitted: the boundary writes, the source reads.

    ``closing`` is set by a boundary that has begun to shut down and refuses new work.
    """

    def __init__(self) -> None:
        self.count = 0
        self.closing = False


def is_signal_request(scope: Scope) -> bool:
    """A ``GET``/``HEAD`` on an exact signal path: never counted, never case-folded."""
    return scope.get("method") in {"GET", "HEAD"} and scope.get("path") in SIGNAL_PATHS


def merged_active(service_active: int, boundary: ActiveRequests | None) -> int:
    """The larger of the service's own count and the boundary's (class 13).

    The boundary admits a request when its body starts to arrive, the service only once the
    body is parsed; the larger count is what the next request will be refused against.
    """
    return max(service_active, 0 if boundary is None else boundary.count)


class SignalFront:
    """The signals of one service process."""

    def __init__(
        self,
        *,
        service: str,
        source: SignalSource,
        policy: SignalPolicy,
        replication: Replication,
        replica_id: str | None = None,
    ) -> None:
        self.service = service
        self.source = source
        self.policy = policy
        self.replication = replication
        self.replica_id = secrets.token_hex(8) if replica_id is None else replica_id

    def capacity(self) -> tuple[CapacitySnapshot, SignalCounters]:
        counters = self.source.counters()
        requests_free = max(0, counters.requests_limit - counters.requests_active)
        queue_free = max(0, counters.queue_limit - counters.queue_depth)
        snapshot = CapacitySnapshot(
            state=counters.state,
            accepting=counters.state == "serving",
            saturated=requests_free == 0 or (counters.queue_limit > 0 and queue_free == 0),
            requests_limit=counters.requests_limit,
            requests_active=counters.requests_active,
            requests_free=requests_free,
            queue_limit=counters.queue_limit,
            queue_depth=counters.queue_depth,
            queue_free=queue_free,
            slots_total=counters.slots_total,
            slots_busy=counters.slots_busy,
            loaded=counters.loaded,
            loading=counters.loading,
            unit=counters.unit,
            replica_id=self.replica_id,
            retry_after_seconds=self.policy.retry_after_seconds,
            cold_start_seconds_last=None,
            cold_starts_total=0,
        )
        return snapshot, counters

    @staticmethod
    def _wire(snapshot: CapacitySnapshot, counters: SignalCounters) -> dict[str, Any]:
        return {**counters.extra, **snapshot.model_dump()}

    def health_failure(self) -> str | None:
        """Why liveness fails (a restart helps), or ``None``; a broken source fails it too."""
        try:
            counters = self.source.counters()
        except Exception:
            return "service_failed"
        if counters.state in {"failed", "closed"}:
            return counters.fault_code or counters.state
        return "cleanup_failed" if counters.stranded else None

    def ready_response(self) -> tuple[int, dict[str, Any]]:
        """Status and body of ``GET /ready``."""
        status, body, _reason = self.ready_reading()
        return status, body

    def ready_reading(self) -> tuple[int, dict[str, Any], str | None]:
        """Status, body and the not-ready reason (kept even when a public body omits it)."""
        try:
            snapshot, counters = self.capacity()
        except Exception:
            return (*self._ready_wire(False, "service_failed", None), "service_failed")
        reason: str | None = None
        if counters.state != "serving":
            reason = _STATE_REASON[counters.state]
        elif counters.stranded:
            reason = "cleanup_failed"
        return (*self._ready_wire(reason is None, reason, (snapshot, counters)), reason)

    def _ready_wire(
        self,
        ready: bool,
        reason: str | None,
        reading: tuple[CapacitySnapshot, SignalCounters] | None,
    ) -> tuple[int, dict[str, Any]]:
        status = 200 if ready else 503
        if self.policy.ready_public:
            return status, {"ready": ready}
        body: dict[str, Any] = {"ready": ready}
        if reason is not None:
            body["reason"] = reason
        if reading is not None:
            body.update(self._wire(*reading))
        return status, body

    def info_block(self) -> dict[str, Any]:
        """The ``signals`` block of ``/v1/service-info`` (keyed)."""
        try:
            capacity: dict[str, Any] | None = self._wire(*self.capacity())
        except Exception:
            capacity = None
        return {
            "protocol": SERVICE_SIGNALS_PROTOCOL,
            "replicable": self.replication.replicable,
            "local_stores": list(self.replication.local_stores),
            "capacity": capacity,
        }

    def metrics_text(self) -> str | None:
        """Prometheus gauges from the same counters, or ``None`` when they cannot be read."""
        try:
            snapshot, counters = self.capacity()
        except Exception:
            return None
        ready = counters.state == "serving" and not counters.stranded
        gauges: list[tuple[str, float]] = [
            ("service_ready", float(ready)),
            ("service_saturated", float(snapshot.saturated)),
            ("service_requests_active", float(snapshot.requests_active)),
            ("service_requests_limit", float(snapshot.requests_limit)),
            ("service_queue_depth", float(snapshot.queue_depth)),
            ("service_slots_busy", float(snapshot.slots_busy)),
            ("service_slots_total", float(snapshot.slots_total)),
        ]
        if snapshot.cold_start_seconds_last is not None:
            gauges.append(("service_cold_start_seconds", snapshot.cold_start_seconds_last))
        lines: list[str] = []
        for name, value in gauges:
            lines.append(f"# TYPE {name} gauge")
            lines.append(f'{name}{{service="{self.service}"}} {value:g}')
        return "\n".join(lines) + "\n"


Authorize = Callable[[Request], None]


def install_signal_routes(
    app: FastAPI, front: SignalFront, *, authorize: Authorize | None = None
) -> None:
    """Add the keyed ``/ready`` (public with ``ready_public``) and ``/metrics`` routes.

    ``authorize`` is the service's in-handler key check (SAM 3 and the editor compare the key
    themselves); a service behind ``wrap_inbound_app`` passes ``None`` and gets its key from
    the middleware, whose public set must come from :attr:`SignalPolicy.public_paths`.
    """

    def check(request: Request) -> None:
        if authorize is not None:
            authorize(request)

    @app.get("/ready")
    async def ready(request: Request) -> JSONResponse:
        if not front.policy.ready_public:
            check(request)
        status, body, reason = front.ready_reading()
        # The handler knows the state, so a public body-less 503 is advised as well.
        advice = (
            {"Retry-After": str(front.policy.retry_after_seconds)}
            if reason in ADVISED_READY_REASONS
            else None
        )
        return JSONResponse(body, status_code=status, headers=advice)

    if front.policy.metrics_enabled:

        @app.get("/metrics")
        async def metrics(request: Request) -> PlainTextResponse:
            check(request)
            text = front.metrics_text()
            if text is None:
                return PlainTextResponse("", status_code=503)
            return PlainTextResponse(text, media_type=_METRICS_CONTENT_TYPE)


class RetryAfterMiddleware:
    """Add ``Retry-After`` to a 429 and to a 503 with a transient error code (ASGI).

    A 429 with a code in ``PERMANENT_429_CODES`` (an output over its limit) is left alone:
    waiting cannot help it.

    Installed outermost on the app, so refusals sent by the boundary middlewares and by the
    handlers are covered alike. The value is the profile integer; no input is echoed.
    """

    def __init__(self, app: ASGIApp, *, seconds: int) -> None:
        if type(seconds) is not int or seconds < 0:
            raise ValueError("Retry-After seconds must be a non-negative integer")
        self._app = app
        self._header = (b"retry-after", str(seconds).encode("ascii"))

    def _with_advice(self, message: Message) -> Message:
        headers = list(message.get("headers", []))
        if any(name.lower() == b"retry-after" for name, _ in headers):
            return message
        return {**message, "headers": [*headers, self._header]}

    @staticmethod
    def _document(body: bytes) -> dict[str, Any] | None:
        try:
            document = loads_bounded(body, max_depth=MAX_REQUEST_JSON_DEPTH)
        except (ValueError, UnicodeError):
            return None
        return document if isinstance(document, dict) else None

    @classmethod
    def _advised(cls, status: int, body: bytes | None) -> bool:
        """Whether waiting helps. ``body`` is ``None`` when it was not peeked (too large)."""
        document = None if body is None else cls._document(body)
        error = None if document is None else document.get("error")
        if status == 429:
            # A 429 advises waiting unless its code names a refusal no wait can change.
            return not (isinstance(error, dict) and error.get("code") in PERMANENT_429_CODES)
        code = error.get("code") if isinstance(error, dict) else None
        return isinstance(code, str) and code in TRANSIENT_503_CODES

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        held: Message | None = None

        async def advise(message: Message) -> None:
            nonlocal held
            if held is not None:
                start, held = held, None
                peeked = (
                    message.get("body", b"")
                    if message["type"] == "http.response.body"
                    and not message.get("more_body", False)
                    and len(message.get("body", b"")) <= RETRY_AFTER_PEEK_BYTES
                    else None
                )
                if self._advised(start["status"], peeked):
                    start = self._with_advice(start)
                await send(start)
                await send(message)
                return
            if message["type"] == "http.response.start" and message["status"] in (429, 503):
                held = message
                return
            await send(message)

        await self._app(scope, receive, advise)
        if held is not None:
            # The app ended without a body message: advise a 429 by its status alone.
            await send(self._with_advice(held) if held["status"] == 429 else held)


def with_signal_front(
    app: FastAPI,
    front: SignalFront,
    *,
    authorize: Authorize | None = None,
) -> None:
    """Install the routes and the outermost ``Retry-After`` middleware on a FastAPI app."""
    install_signal_routes(app, front, authorize=authorize)
    app.add_middleware(RetryAfterMiddleware, seconds=front.policy.retry_after_seconds)


__all__ = [
    "ADVISED_READY_REASONS",
    "PERMANENT_429_CODES",
    "READY_REASONS",
    "RETRY_AFTER_PEEK_BYTES",
    "TRANSIENT_503_CODES",
    "ActiveRequests",
    "RetryAfterMiddleware",
    "SignalContext",
    "SignalCounters",
    "SignalFront",
    "SignalPolicy",
    "SignalSource",
    "install_signal_routes",
    "is_signal_request",
    "merged_active",
    "with_signal_front",
]
