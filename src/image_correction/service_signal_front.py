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
  restart (``failed``, ``closed``, a stranded resource) carries none; neither does a
  ``starting`` source whose ``fault_code`` is in ``STARTING_FAULT_REASONS`` (an attached
  backend that serves another model or release: the operator must change it). That code
  replaces ``service_starting`` as the ``/ready`` reason and shows as ``service_ready_fault``
  on ``/metrics``.
* With ``signals.ready_public`` the ``/ready`` body is exactly ``{"ready": bool}``; the
  capacity block stays behind the service key in ``/v1/service-info``.

* Drain (S2, :mod:`image_correction.service_drain`): once a drain is requested the source state
  reads ``draining`` (then ``closed`` or ``failed``), every counted request is refused with 503
  ``service_draining`` (:class:`DrainGate`), and the keyed ``POST /v1/drain`` starts it.

``starting`` is a state of the block, but uvicorn runs the lifespan startup before it binds the
socket (``uvicorn/server.py`` ``startup``), so no HTTP-observable ``starting`` exists yet.

Cold start (S6, :mod:`image_correction.service_cold_start`): :class:`ColdStartGate` times the first
request of a cold period; the capacity block reports ``null`` and ``0`` until one such request has
ended 2xx with a counted load, and never an estimate.
"""

from __future__ import annotations

import asyncio
import json
import secrets
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from fastapi import FastAPI
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from image_correction.config import RuntimeSettings, SignalsSettings
from image_correction.json_depth import MAX_REQUEST_JSON_DEPTH, loads_bounded
from image_correction.service_cold_start import (
    ColdStartRecorder,
    ColdTicket,
    LoadReading,
    profile_identity_sha256,
)
from image_correction.service_demand import METRIC_NAME as DEMAND_METRIC_NAME
from image_correction.service_demand import DemandGauge
from image_correction.service_drain import (
    DRAIN_CANCELLED_CODE,
    DRAIN_PATH,
    DRAINING_CODE,
    DrainController,
    DrainError,
    DrainHooks,
)
from image_correction.service_signals import (
    BACKEND_MISMATCH_CODE,
    SERVICE_SIGNALS_PROTOCOL,
    SERVICE_STARTING_CODE,
    SIGNAL_PATHS,
    CapacitySnapshot,
    CapacityUnit,
    Replication,
    ServiceState,
)

# Protocol-bound: the fault codes of a ``starting`` source that replace ``service_starting`` as
# the ``/ready`` reason (not advised: the operator must change the backend or the profile).
STARTING_FAULT_REASONS = frozenset({BACKEND_MISMATCH_CODE})
# Protocol-bound: the not-ready reasons of a 503 ``/ready`` body.
READY_REASONS = frozenset(
    {
        SERVICE_STARTING_CODE,
        DRAINING_CODE,
        "service_closed",
        "service_failed",
        "cleanup_failed",
        *STARTING_FAULT_REASONS,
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
        # A request the drain cancelled at its deadline: another replica can take it.
        DRAIN_CANCELLED_CODE,
        "service_busy",
        "service_shutting_down",
        "store_capacity_exhausted",
        "gpu_lease_conflict",
        "upstream_unavailable",
        "managed_embedding_overloaded",
        "embedding_overloaded",
        "embedding_unavailable",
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
    # The service's own load count and timing; ``None`` when it cannot count its loads, which
    # keeps its cold start unmeasured (S6).
    load: LoadReading | None = None
    # The service declares release proof ``none``: it fronts a resident model it never unloads
    # (the attached VLM backend), so its counters can never prove a release (S5 fix round 1).
    release_proof_none: bool = False
    # Service-specific block keys (OCR image limits); ignored by the shared parser.
    extra: Mapping[str, Any] = field(default_factory=dict)


class SignalSource(Protocol):
    def counters(self) -> SignalCounters: ...


@dataclass(frozen=True, slots=True)
class SignalContext:
    """What a composition hands an app factory: the profile policy, the replication and drain.

    ``drain`` is the listener's :class:`DrainController`, built from
    ``scaling.drain_deadline_seconds``. It is ``None`` only for an in-memory profile without the
    key (test factories); such a composition cannot serve, because its default runner refuses
    a listener without a drain (:func:`~image_correction.service_drain.draining_runner`).
    """

    policy: SignalPolicy
    replication: Replication
    drain: DrainController | None = None
    # The digest the cold-start reading is bound to; ``None`` (test factories) disables it.
    profile_sha256: str | None = None

    @classmethod
    def from_runtime(cls, settings: RuntimeSettings) -> SignalContext:
        """From validated ``RuntimeSettings`` (``signals``, ``replication()``, ``scaling``)."""
        deadline = settings.scaling.drain_deadline_seconds
        return cls(
            SignalPolicy.from_settings(settings.signals),
            settings.replication(),
            None if deadline is None else DrainController(deadline_seconds=deadline),
            # Only a validated profile has an identity; a composition double reads null forever.
            profile_identity_sha256(settings) if isinstance(settings, RuntimeSettings) else None,
        )

    def front(
        self, service: str, source: SignalSource, *, demand: DemandGauge | None = None
    ) -> SignalFront:
        return SignalFront(
            service=service,
            source=source,
            policy=self.policy,
            replication=self.replication,
            drain=self.drain,
            profile_sha256=self.profile_sha256,
            demand=demand,
        )


class ActiveRequests:
    """The one count of requests a boundary admitted: the boundary writes, the source reads.

    ``closing`` is set by a boundary that has begun to shut down and refuses new work.
    """

    def __init__(self) -> None:
        self.count = 0
        self.closing = False


def is_signal_request(scope: Scope) -> bool:
    """A ``GET``/``HEAD`` on an exact signal path, or the exact ``POST /v1/drain``.

    Never counted against a cap and never case-folded: a saturated service still answers its
    signals and can still be drained (pre-mortem class 20).
    """
    method, path = scope.get("method"), scope.get("path")
    return (method in {"GET", "HEAD"} and path in SIGNAL_PATHS) or (
        method == "POST" and path == DRAIN_PATH
    )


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
        drain: DrainController | None = None,
        profile_sha256: str | None = None,
        cold_start_clock: Callable[[], float] = time.monotonic,
        demand: DemandGauge | None = None,
    ) -> None:
        self.service = service
        # The calls this process has waiting for another service (S6); ``None`` exports none.
        self.demand = demand
        self.source = source
        self.policy = policy
        self.replication = replication
        self.replica_id = secrets.token_hex(8) if replica_id is None else replica_id
        self.drain = drain
        self.cold_start = ColdStartRecorder(
            profile_sha256=profile_sha256, replica_id=self.replica_id, clock=cold_start_clock
        )

    def counters(self) -> SignalCounters:
        """The source reading with the drain's state laid over it."""
        counters = self.source.counters()
        return counters if self.drain is None else self.drain.overlay(counters)

    def capacity(self) -> tuple[CapacitySnapshot, SignalCounters]:
        counters = self.counters()
        requests_free = max(0, counters.requests_limit - counters.requests_active)
        queue_free = max(0, counters.queue_limit - counters.queue_depth)
        cold = self.cold_start.reading()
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
            cold_start_seconds_last=cold.seconds_last,
            cold_starts_total=cold.cold_starts_total,
        )
        return snapshot, counters

    @staticmethod
    def _wire(snapshot: CapacitySnapshot, counters: SignalCounters) -> dict[str, Any]:
        return {**counters.extra, **snapshot.model_dump()}

    def health_failure(self) -> str | None:
        """Why liveness fails (a restart helps), or ``None``; a broken source fails it too."""
        try:
            counters = self.counters()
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
            if counters.state == "starting" and counters.fault_code in STARTING_FAULT_REASONS:
                reason = counters.fault_code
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
        block: dict[str, Any] = {
            "protocol": SERVICE_SIGNALS_PROTOCOL,
            "replicable": self.replication.replicable,
            "local_stores": list(self.replication.local_stores),
            "capacity": capacity,
            "cold_start": self.cold_start.reading().wire(),
        }
        if self.demand is not None:
            block["demand_waiting"] = self.demand.snapshot()
        return block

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
        if counters.state == "starting" and counters.fault_code in STARTING_FAULT_REASONS:
            # A fixed code from ``STARTING_FAULT_REASONS``, never a service-chosen string.
            lines.append("# TYPE service_ready_fault gauge")
            lines.append(
                f'service_ready_fault{{service="{self.service}",reason="{counters.fault_code}"}} 1'
            )
        if self.demand is not None:
            # The label names the service the calls wait for (a closed set), not this process.
            waiting = self.demand.snapshot()
            if waiting:
                lines.append(f"# TYPE {DEMAND_METRIC_NAME} gauge")
                lines.extend(
                    f'{DEMAND_METRIC_NAME}{{service="{target}"}} {count}'
                    for target, count in waiting.items()
                )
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

    drain = front.drain
    if drain is not None:

        @app.post(DRAIN_PATH)
        async def begin_drain(request: Request) -> JSONResponse:
            # Always keyed (never in a public set); idempotent; the process ends after the
            # drain like after SIGTERM (PM decision on S2 Q1).
            check(request)
            drain.request("http")
            drain.ensure_running()
            return JSONResponse(
                {"state": drain.state, "deadline_seconds": drain.deadline_seconds},
                status_code=202,
            )


class DrainGate:
    """Refuse new work once a drain is requested; track and, at the deadline, cancel the rest.

    Installed inside :class:`RetryAfterMiddleware` (so a refusal carries ``Retry-After``) and
    outside the service's own boundary (so a refused request is never counted). Signal requests
    and ``POST /v1/drain`` always pass; while ``draining`` (never ``closing``) the reads and the
    requests the service names in ``DrainHooks.admitted_while_draining`` pass too. Every other
    request admitted here is an in-flight task
    the drain waits for; one it cancels at the deadline is answered 503 ``drain_cancelled``
    when no response has started.
    """

    def __init__(self, app: ASGIApp, *, drain: DrainController, hooks: DrainHooks) -> None:
        self._app = app
        self._drain = drain
        self._hooks = hooks

    def _admitted_while_draining(self, scope: Scope) -> Literal["read", "stop"] | None:
        # Reads (Q2) and the service's work-stopping requests only until the close begins: a
        # closed store cannot answer them. A read is never waited for; a stop request is.
        if self._drain.state != "draining":
            return None
        if self._hooks.reads_admitted and scope.get("method") in {"GET", "HEAD"}:
            return "read"
        effect = self._hooks.admitted_while_draining
        try:
            stops = (effect is not None and effect(scope) is True) or (
                self._drain.participant_stops_work(scope)
            )
            return "stop" if stops else None
        except Exception:
            # An allowlist that fails admits nothing.
            return None

    async def _refuse(self, send: Send, code: str) -> None:
        error: object = (
            code
            if self._hooks.error_shape == "string"
            else {"code": code, "message": "The service is draining."}
        )
        body = json.dumps({"error": error}, separators=(",", ":")).encode("ascii")
        await send(
            {
                "type": "http.response.start",
                "status": 503,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode("ascii")),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or is_signal_request(scope):
            await self._app(scope, receive, send)
            return
        drain = self._drain
        read = False
        if drain.refusing:
            admitted = self._admitted_while_draining(scope)
            read = admitted == "read"
            authorized = self._hooks.authorized
            if admitted is None and (authorized is None or authorized(scope)):
                await self._refuse(send, DRAINING_CODE)
                return
        task = asyncio.current_task()
        started = False

        async def tracked(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        if task is not None:
            drain.admit(task, read=read)
        try:
            await self._app(scope, receive, tracked)
        except asyncio.CancelledError:
            if task is None or started or not drain.cancelled_by_drain(task):
                raise
            task.uncancel()
            await self._refuse(send, DRAIN_CANCELLED_CODE)
        finally:
            if task is not None:
                drain.release(task)


class ColdStartGate:
    """Time the first request of a cold period for the recorder (S6, ASGI).

    Installed inside :class:`DrainGate`, so a request the drain refused never opens a period, and
    outside the service's own boundary, so its 429 answer closes the period without a record.
    Signal and drain requests pass untouched. It never changes a request, a response or an
    error: a reading that fails opens nothing and a close that fails records nothing.
    """

    def __init__(self, app: ASGIApp, *, front: SignalFront) -> None:
        self._app = app
        self._front = front

    def _open(self) -> ColdTicket | None:
        try:
            counters = self._front.counters()
            return self._front.cold_start.open(
                serving=counters.state == "serving",
                loaded=counters.loaded,
                loading=counters.loading,
                load=counters.load,
            )
        except Exception:
            return None

    def _close(self, ticket: ColdTicket, status: int | None) -> None:
        try:
            load = self._front.counters().load
        except Exception:
            load = None
        self._front.cold_start.close(ticket, status=status, load=load)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] != "http"
            or is_signal_request(scope)
            or not self._front.cold_start.enabled
        ):
            await self._app(scope, receive, send)
            return
        ticket = self._open()
        if ticket is None:
            await self._app(scope, receive, send)
            return
        status: int | None = None
        finished = False

        async def observe(message: Message) -> None:
            nonlocal status, finished
            if message["type"] == "http.response.start":
                status = message["status"]
            elif message["type"] == "http.response.body" and not message.get("more_body", False):
                finished = True
            await send(message)

        try:
            await self._app(scope, receive, observe)
        finally:
            self._close(ticket, status if finished else None)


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
        # Correction answers ``{"error": "<code>"}``; the same allowlist decides. A ``/ready``
        # 503 is advised by its handler (``ADVISED_READY_REASONS``), never from its body here.
        code = error.get("code") if isinstance(error, dict) else error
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
    drain: DrainHooks | None,
    authorize: Authorize | None = None,
) -> None:
    """Install the routes, the drain gate and the outermost ``Retry-After`` middleware.

    ``drain`` is required from every service whose context carries a drain (every served
    profile); a context without one (test factories) installs no drain and ignores it.
    """
    controller = front.drain
    if controller is not None:
        if drain is None:
            raise DrainError("a served signal front needs the service's drain hooks")
        controller.bind(drain, front.source)
    install_signal_routes(app, front, authorize=authorize)
    # Innermost of the three, so a drain refusal never opens a period.
    app.add_middleware(ColdStartGate, front=front)
    if controller is not None and drain is not None:
        # Added before the Retry-After middleware, so it sits inside it.
        app.add_middleware(DrainGate, drain=controller, hooks=drain)
    app.add_middleware(RetryAfterMiddleware, seconds=front.policy.retry_after_seconds)


async def close_service(front: SignalFront | None, close: Callable[[], Awaitable[None]]) -> None:
    """The lifespan close: once through the drain when there is one, else the plain close."""
    if front is not None and front.drain is not None:
        await front.drain.close_once()
    else:
        await close()


__all__ = [
    "ADVISED_READY_REASONS",
    "PERMANENT_429_CODES",
    "READY_REASONS",
    "RETRY_AFTER_PEEK_BYTES",
    "TRANSIENT_503_CODES",
    "ActiveRequests",
    "ColdStartGate",
    "DrainGate",
    "RetryAfterMiddleware",
    "SignalContext",
    "SignalCounters",
    "SignalFront",
    "SignalPolicy",
    "SignalSource",
    "close_service",
    "install_signal_routes",
    "is_signal_request",
    "merged_active",
    "with_signal_front",
]
