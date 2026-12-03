"""Client-side endpoint pool and attempt state machine (decisions 371, 413; scaling note 5).

:class:`EndpointPool` holds what one client knows about its endpoints (checked ``/ready``
readings, cooldowns, requests in flight, verified identity). :class:`DispatchRun` is one logical
call: :meth:`DispatchRun.step` says what to do next (probe an endpoint, send, wait, stop) and the
client does the I/O itself, synchronously or asynchronously, so the pool starts no thread or task
and has nothing to stop. The decisions are the pure functions of ``service_dispatch``; this
module only keeps their inputs.

Fail-closed rules (class numbers are the pre-mortem's):

* a request is sent only to the endpoint a step named, and a second attempt exists only when
  ``next_attempt`` allows it (class 2: a paid call is never re-sent after an ambiguous attempt;
  class 9: a job submission goes back to the same endpoint only);
* a pinned run (a job that an endpoint accepted) never leaves that endpoint;
* with one endpoint, or ``readings: none``, there is no polling and no cross-endpoint choice;
* with several endpoints an endpoint is used only after its identity agreed with the first
  identified endpoint (class 16), and a reading that cannot be checked is unknown (class 13);
* every wait ends at the caller's deadline and never exceeds one poll interval (no busy loop,
  no sleep past a slot that has freed up).
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import urlsplit

from .json_depth import MAX_REQUEST_JSON_DEPTH, loads_bounded
from .service_demand import PROCESS_DEMAND, DemandGauge, DemandService
from .service_dispatch import (
    AttemptOutcome,
    DispatchPolicy,
    EndpointState,
    RetryClass,
    choose_endpoint,
    cooldown_end,
    next_attempt,
    parse_retry_after,
)
from .service_signals import ReadyReading, parse_ready_reading

ReadingsMode = Literal["service_signals", "none"]
StepKind = Literal["send", "wait", "probe", "stop"]
ProbeKind = Literal["ready", "info"]
StopReason = Literal["unknown_outcome", "exhausted", "deadline_exceeded", "no_endpoint"]

# Protocol-bound routes of ``service-signals/1`` (the origin serves ``/ready``; the keyed
# service-info sits under ``/v1`` on every service that dispatches).
READY_PATH = "/ready"
SERVICE_INFO_PATH = "/v1/service-info"

IdentityOf = Callable[[Mapping[str, Any]], str | None]

# Safety-bound: a probe body (``/ready`` or service-info) is read only to this size; a larger
# or malformed one is an unknown reading, never a trusted one.
PROBE_BODY_MAX_BYTES = 65_536


def probe_body(raw: bytes) -> object | None:
    """The JSON document of a probe answer, or ``None`` when it cannot be read within bounds."""
    if len(raw) > PROBE_BODY_MAX_BYTES:
        return None
    try:
        document: object = loads_bounded(raw.decode("utf-8"), max_depth=MAX_REQUEST_JSON_DEPTH)
    except (ValueError, RecursionError):
        return None
    return document


def connect_failed(error: BaseException) -> bool:
    """Whether the transport failed while connecting, before any request byte was written.

    ``error`` is an httpx error or a wrapper that carries one as ``__cause__`` (the OpenAI
    SDK's ``APIConnectionError`` and ``APITimeoutError``, the SAM 3 transport error). Two
    transport families can appear: ``httpx`` (0.28.1, the SAM 3 and DINO clients) and
    ``httpx2`` (2.12.0, what openai 3.13.0 imports and raises; the two packages share no
    classes). httpcore (1.0.9) and httpcore2 (2.12.0) raise ``ConnectError`` and
    ``ConnectTimeout`` only while they open the connection (TCP connect, unix socket, TLS
    handshake, ``_async/connection.py`` ``_connect``), before the HTTP connection object that
    writes the request exists; a body write that times out is ``WriteTimeout``, a lost reply
    ``ReadTimeout``/``ReadError``. A connect error or timeout therefore never means the request
    was sent, so every client classifies it ``not_sent`` through here.
    """
    import httpx
    import httpx2

    cause = error if isinstance(error, (httpx.HTTPError, httpx2.HTTPError)) else error.__cause__
    return isinstance(
        cause,
        (httpx.ConnectError, httpx.ConnectTimeout, httpx2.ConnectError, httpx2.ConnectTimeout),
    )


class DispatchError(RuntimeError):
    """A pool or run was built or used against its contract."""


def origin_of(url: str) -> str:
    """``scheme://host:port`` of a validated endpoint URL."""
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}"


def ready_url(url: str) -> str:
    return origin_of(url) + READY_PATH


def service_info_url(url: str) -> str:
    return origin_of(url) + SERVICE_INFO_PATH


@dataclass(frozen=True, slots=True)
class DispatchStep:
    """What the client does next.

    * ``send``: attempt ``url`` now; the slot is reserved and :meth:`DispatchRun.finish` must be
      called exactly once for it.
    * ``probe``: GET ``probe`` of ``url`` within ``timeout`` seconds and return this step to
      :meth:`DispatchRun.probe_done` or :meth:`DispatchRun.probe_failed`.
    * ``wait``: sleep until ``until`` (monotonic, at most the deadline) and call ``step`` again.
    * ``stop``: end the call with ``reason``.
    """

    kind: StepKind
    url: str | None = None
    probe: ProbeKind | None = None
    until: float | None = None
    timeout: float | None = None
    reason: StopReason | None = None


@dataclass(slots=True)
class _Slot:
    url: str
    reading: ReadyReading | None = None
    read_at: float | None = None
    cooldown_until: float = 0.0
    in_flight: int = 0
    sent_since_reading: int = 0
    identity: str | None = None
    verified: bool = False
    excluded: bool = False
    need_info: bool = False
    # A body-less ``/ready`` (public) answer: its ready flag, kept until service-info supplies
    # the capacity.
    ready_flag: bool | None = None
    # Separate clocks, so an unreadable answer is retried once per poll interval, not per step.
    last_ready_at: float | None = None
    last_info_at: float | None = None
    probe_started_at: float | None = None
    probe_step: DispatchStep | None = None

    @property
    def probing(self) -> bool:
        return self.probe_step is not None

    def state(self) -> EndpointState:
        return EndpointState(
            name=self.url,
            reading=self.reading,
            read_at=self.read_at,
            cooldown_until=self.cooldown_until,
            in_flight=self.in_flight,
            sent_since_reading=self.sent_since_reading,
        )


def _positive(value: object, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise DispatchError(f"{name} must be a number")
    number = float(value)
    if not (number > 0.0 and number < float("inf")):
        raise DispatchError(f"{name} must be positive and finite")
    return number


class EndpointPool:
    """The endpoints of one client section and what is known about each."""

    def __init__(
        self,
        urls: Sequence[str],
        *,
        retry_class: RetryClass,
        idempotent: bool,
        policy: DispatchPolicy,
        readings: ReadingsMode,
        capacity_poll_seconds: float,
        capacity_ttl_seconds: float,
        cooldown_seconds: float,
        max_endpoint_attempts: int,
        identity_of: IdentityOf | None = None,
        clock: Callable[[], float] = time.monotonic,
        service: DemandService | None = None,
        demand: DemandGauge | None = None,
    ) -> None:
        if not urls or len(set(urls)) != len(urls):
            raise DispatchError("an endpoint pool needs unique endpoint URLs")
        if readings not in ("service_signals", "none"):
            raise DispatchError("readings must be service_signals or none")
        if len(urls) > 1 and readings != "service_signals":
            raise DispatchError("several endpoints need service-signals readings")
        if len(urls) > 1 and identity_of is None:
            raise DispatchError("several endpoints need an identity check")
        poll = _positive(capacity_poll_seconds, "capacity_poll_seconds")
        ttl = _positive(capacity_ttl_seconds, "capacity_ttl_seconds")
        if poll > ttl:
            raise DispatchError("capacity_poll_seconds cannot exceed capacity_ttl_seconds")
        if type(max_endpoint_attempts) is not int or max_endpoint_attempts < 1:
            raise DispatchError("max_endpoint_attempts must be a positive integer")
        # Validate the combination once, with the same function that decides each attempt.
        next_attempt(retry_class, ("completed",), idempotent=idempotent, max_endpoint_attempts=1)
        self.retry_class = retry_class
        self.idempotent = idempotent
        self.policy = policy
        self.readings = readings
        self.poll = poll
        self.ttl = ttl
        self.cooldown = _positive(cooldown_seconds, "cooldown_seconds")
        self.max_attempts = max_endpoint_attempts
        self._identity_of = identity_of
        self._clock = clock
        self._lock = threading.Lock()
        self._slots = {url: _Slot(url) for url in urls}
        self._order = tuple(urls)
        self._baseline: str | None = None
        # The waiting-demand gauge (S6): only a pool built for a named service reports to it.
        self._service = service
        self._demand = (PROCESS_DEMAND if demand is None else demand) if service else None
        if service is not None:
            assert self._demand is not None
            self._demand.declare(service)

    @property
    def urls(self) -> tuple[str, ...]:
        return self._order

    def now(self) -> float:
        return self._clock()

    def run(self, deadline: float, *, pin: str | None = None) -> DispatchRun:
        """Start one logical call that must end by ``deadline`` (this pool's clock)."""
        if pin is not None and pin not in self._slots:
            raise DispatchError("a pinned endpoint must be one of the pool's endpoints")
        return DispatchRun(self, deadline, pin)

    @property
    def polling(self) -> bool:
        return self.readings == "service_signals" and len(self._order) > 1


class DispatchRun:
    """One call's attempts; see :class:`DispatchStep` for the protocol."""

    def __init__(self, pool: EndpointPool, deadline: float, pin: str | None) -> None:
        self._pool = pool
        self._deadline = float(deadline)
        self._pin = pin
        self._outcomes: list[AttemptOutcome] = []
        self._ambiguous_urls: set[str] = set()
        # Endpoints this call must not use again (an attached backend that serves another
        # model); the pool's own ``excluded`` flag is the identity check across calls.
        self._excluded_urls: set[str] = set()
        self._last_url: str | None = None
        self._open_sends = 0
        self._probe: DispatchStep | None = None

    @property
    def excluded_for_call(self) -> tuple[str, ...]:
        """The endpoints this call stopped using after :meth:`finish` named them excluded."""
        return tuple(url for url in self._pool._order if url in self._excluded_urls)

    @property
    def outcomes(self) -> tuple[AttemptOutcome, ...]:
        return tuple(self._outcomes)

    @property
    def had_ambiguous(self) -> bool:
        return "ambiguous" in self._outcomes

    @property
    def attempts(self) -> int:
        return len(self._outcomes)

    def step(self) -> DispatchStep:
        pool = self._pool
        with pool._lock:
            if self._open_sends or self._probe is not None:
                raise DispatchError("finish the open attempt or probe before the next step")
            try:
                result = self._next_step(pool._clock())
            except BaseException:
                self._end_demand()
                raise
            self._note_demand(result)
            return result

    def _next_step(self, now: float) -> DispatchStep:
        pool = self._pool
        stop = self._stop_reason(now)
        if stop is not None:
            return DispatchStep("stop", reason=stop)
        allowed = self._allowed()
        if not allowed:
            reason: StopReason = "unknown_outcome" if self.had_ambiguous else "no_endpoint"
            return DispatchStep("stop", reason=reason)
        if not pool.polling:
            return self._direct(now, allowed)
        if self._pin is not None:
            return self._pinned(now, allowed)
        return self._multi(now, allowed)

    def _note_demand(self, result: DispatchStep) -> None:
        """A call with nothing to send to yet (``probe`` or ``wait``) is waiting demand."""
        pool = self._pool
        if pool._demand is None or pool._service is None:
            return
        if result.kind in ("probe", "wait"):
            pool._demand.begin(self, pool._service, deadline=self._deadline, clock=pool._clock)
        else:
            pool._demand.end(self)

    def _end_demand(self) -> None:
        if self._pool._demand is not None:
            self._pool._demand.end(self)

    def close(self) -> None:
        """End the call without another step (a cancelled pause); it stops counting as waiting."""
        with self._pool._lock:
            if self._probe is not None:
                self._discard_probe(self._probe)
            self._end_demand()

    def _stop_reason(self, now: float) -> StopReason | None:
        pool = self._pool
        if self._outcomes:
            decision = next_attempt(
                pool.retry_class,
                self._outcomes,
                idempotent=pool.idempotent,
                max_endpoint_attempts=pool.max_attempts,
            )
            if decision == "stop_unknown_outcome":
                return "unknown_outcome"
            if decision == "stop_exhausted":
                return "exhausted"
            if decision == "done":
                raise DispatchError("a completed call takes no further step")
        if now >= self._deadline:
            return "unknown_outcome" if self.had_ambiguous else "deadline_exceeded"
        return None

    def _allowed(self) -> list[_Slot]:
        pool = self._pool
        slots = [
            pool._slots[url]
            for url in pool._order
            if not pool._slots[url].excluded and url not in self._excluded_urls
        ]
        if self._pin is not None:
            return [slot for slot in slots if slot.url == self._pin]
        if not self._outcomes:
            return slots
        decision = next_attempt(
            pool.retry_class,
            self._outcomes,
            idempotent=pool.idempotent,
            max_endpoint_attempts=pool.max_attempts,
        )
        if decision == "resend_same_endpoint":
            return [slot for slot in slots if slot.url == self._last_url]
        if decision == "resend_other_endpoint":
            # Only an idempotent, unpaid call reaches this decision. It prefers a replica that
            # was not ambiguous for this call; once every replica was (or the only one was),
            # a repeated read costs nothing and the profile's attempt total is the bound.
            others = [slot for slot in slots if slot.url not in self._ambiguous_urls]
            return others or slots
        return slots

    def _direct(self, now: float, allowed: list[_Slot]) -> DispatchStep:
        ready = [slot for slot in allowed if slot.cooldown_until <= now]
        if ready:
            return self._reserve(ready[0], now)
        return self._wait_until(now, min(slot.cooldown_until for slot in allowed))

    def _pinned(self, now: float, allowed: list[_Slot]) -> DispatchStep:
        """A pinned run goes to its endpoint whatever its reading says (a poll or a cancel
        must reach the service that holds the job), but only after the endpoint's identity
        agreed with the pool's baseline (class 16)."""
        if allowed[0].verified:
            return self._direct(now, allowed)
        probe = self._due_probe(now, allowed)
        if probe is not None:
            return probe
        return self._wait_until(now, self._next_probe_time(now, allowed))

    def _multi(self, now: float, allowed: list[_Slot]) -> DispatchStep:
        pool = self._pool
        probe = self._due_probe(now, allowed)
        if probe is not None:
            return probe
        verified = [slot for slot in allowed if slot.verified]
        if not verified:
            return self._wait_until(now, self._next_probe_time(now, allowed))
        choice = choose_endpoint(
            [slot.state() for slot in verified],
            now=now,
            deadline=self._deadline,
            policy=pool.policy,
            capacity_poll_seconds=pool.poll,
            capacity_ttl_seconds=pool.ttl,
        )
        if choice.endpoint is not None:
            return self._reserve(pool._slots[choice.endpoint], now)
        if choice.deadline_exceeded or choice.retry_at is None:
            return DispatchStep(
                "stop", reason="unknown_outcome" if self.had_ambiguous else "deadline_exceeded"
            )
        return self._wait_until(now, choice.retry_at)

    def _due_probe(self, now: float, allowed: list[_Slot]) -> DispatchStep | None:
        pool = self._pool
        for slot in sorted(allowed, key=lambda item: item.verified):
            if slot.cooldown_until > now or self._probing(slot, now):
                continue
            if slot.need_info or (not slot.verified and self._due(slot.last_info_at, now)):
                kind: ProbeKind = "info"
                slot.last_info_at = now
            elif slot.verified and self._due(slot.last_ready_at, now):
                kind = "ready"
                slot.last_ready_at = now
            else:
                continue
            step = DispatchStep(
                "probe", url=slot.url, probe=kind, timeout=min(pool.poll, self._deadline - now)
            )
            slot.probe_started_at = now
            slot.probe_step = self._probe = step
            return step
        return None

    def _probing(self, slot: _Slot, now: float) -> bool:
        # A probe whose caller vanished stops blocking the next poll after one ttl.
        started = slot.probe_started_at
        if slot.probing and started is not None and now - started >= self._pool.ttl:
            slot.probe_step = None
        return slot.probing

    def _due(self, last: float | None, now: float) -> bool:
        return last is None or now - last >= self._pool.poll

    def _next_probe_time(self, now: float, allowed: list[_Slot]) -> float:
        # Nothing is verified: the next change is a cooldown end or the next info poll.
        times = []
        for slot in allowed:
            retry = now if slot.last_info_at is None else slot.last_info_at + self._pool.poll
            times.append(max(slot.cooldown_until, retry, now))
        return min(times)

    def _reserve(self, slot: _Slot, now: float) -> DispatchStep:
        slot.in_flight += 1
        slot.sent_since_reading += 1
        self._open_sends += 1
        return DispatchStep("send", url=slot.url, timeout=max(self._deadline - now, 0.0))

    def _wait_until(self, now: float, until: float) -> DispatchStep:
        if until >= self._deadline:
            if self.had_ambiguous:
                return DispatchStep("stop", reason="unknown_outcome")
            # Nothing can change before the deadline except a request in flight finishing.
            until = self._deadline
        # Re-evaluate at least once per poll interval so a freed slot is noticed.
        until = min(until, now + self._pool.poll, self._deadline)
        if until <= now:
            until = min(now + self._pool.poll, self._deadline)
        if until <= now:
            return DispatchStep("stop", reason="deadline_exceeded")
        return DispatchStep("wait", until=until)

    def finish(
        self,
        url: str,
        outcome: AttemptOutcome,
        retry_after: str | None = None,
        *,
        exclude_for_call: bool = False,
    ) -> None:
        """Record the end of the attempt a ``send`` step opened.

        ``exclude_for_call`` is set when the answer proved the endpoint is misconfigured, not
        busy (the ``backend_identity_mismatch`` gateway code): no later attempt of this call goes
        to it, whatever ``next_attempt`` allows, and a call whose every endpoint is excluded
        stops. The attempt's outcome and the endpoint's cooldown are recorded as for any answer.
        """
        pool = self._pool
        if self._open_sends != 1:
            raise DispatchError("no attempt is open")
        with pool._lock:
            slot = pool._slots[url]
            now = pool._clock()
            slot.in_flight = max(slot.in_flight - 1, 0)
            self._open_sends = 0
            self._outcomes.append(outcome)
            self._last_url = url
            if exclude_for_call:
                self._excluded_urls.add(url)
            if outcome == "ambiguous":
                self._ambiguous_urls.add(url)
            if outcome in ("refused_before_start", "not_sent", "ambiguous"):
                slot.reading = None
                slot.read_at = None
                slot.sent_since_reading = 0
                advice = (
                    parse_retry_after(retry_after) if outcome == "refused_before_start" else None
                )
                # Without a choice to make (one endpoint, or no readings) the profile's default
                # cooldown would only delay the caller's own backoff; a server's Retry-After is
                # still honoured.
                if pool.polling or advice is not None:
                    slot.cooldown_until = cooldown_end(now, advice, pool.cooldown)
                if outcome != "refused_before_start":
                    # An endpoint that lost or never got a request must agree again.
                    slot.verified = False
                    slot.identity = None

    def abandon(self, url: str) -> None:
        """Release the attempt a ``send`` step opened when nothing was sent (a cancelled pause).

        No outcome is recorded: the call's attempts, the endpoint's reading and its identity
        stay as they were, because the caller never reached the transport.
        """
        pool = self._pool
        if self._open_sends != 1:
            raise DispatchError("no attempt is open")
        with pool._lock:
            slot = pool._slots[url]
            slot.in_flight = max(slot.in_flight - 1, 0)
            slot.sent_since_reading = max(slot.sent_since_reading - 1, 0)
            self._open_sends = 0

    def abandon_probe(self, step: DispatchStep) -> None:
        """Release the probe a ``probe`` step opened when the caller was cancelled mid-read.

        A cancelled caller proves nothing about the endpoint, so only the in-flight mark is
        cleared (the next probe is due again at once instead of after one ttl).
        """
        with self._pool._lock:
            if self._probe is step:
                self._discard_probe(step)
                self._end_demand()

    def _discard_probe(self, step: DispatchStep) -> None:
        slot = self._take_probe(step)
        if slot is not None:
            if step.probe == "ready":
                slot.last_ready_at = None
            else:
                slot.last_info_at = None

    def _take_probe(self, step: DispatchStep) -> _Slot | None:
        """Settle this run's reservation under the pool lock, if the slot still owns it."""
        if self._probe is not step:
            return None
        self._probe = None
        assert step.url is not None
        slot = self._pool._slots[step.url]
        if slot.probe_step is not step:
            return None
        slot.probe_step = None
        return slot

    def _live_probe(self, step: DispatchStep, now: float) -> _Slot | None:
        slot = self._take_probe(step)
        if slot is None:
            return None
        started = slot.probe_started_at
        assert started is not None
        if now >= self._deadline or now - started >= self._pool.ttl:
            return None
        return slot

    def probe_done(
        self,
        step: DispatchStep,
        status_code: int,
        body: object,
        retry_after: str | None = None,
    ) -> None:
        """Report one probe answer; a body that cannot be checked leaves the reading unknown."""
        pool = self._pool
        with pool._lock:
            now = pool._clock()
            slot = self._live_probe(step, now)
            if slot is None:
                return
            if step.probe == "ready":
                self._ready_answer(slot, now, status_code, body, retry_after)
            else:
                self._info_answer(slot, now, status_code, body)

    def probe_failed(self, step: DispatchStep) -> None:
        """The probe got no HTTP answer (connect failure, timeout): cool the endpoint down."""
        pool = self._pool
        with pool._lock:
            now = pool._clock()
            slot = self._live_probe(step, now)
            if slot is None:
                return
            slot.reading = None
            slot.read_at = None
            slot.verified = False
            slot.identity = None
            slot.cooldown_until = cooldown_end(now, None, pool.cooldown)

    def _ready_answer(
        self, slot: _Slot, now: float, status: int, body: object, retry_after: str | None
    ) -> None:
        reading = parse_ready_reading(status, body)
        if reading is not None:
            slot.reading = reading
            slot.read_at = now
            slot.sent_since_reading = 0
            slot.need_info = False
            slot.ready_flag = None
            return
        slot.reading = None
        slot.read_at = None
        if (
            status in (200, 503)
            and isinstance(body, Mapping)
            and set(body) == {"ready"}
            and type(body["ready"]) is bool
            and body["ready"] == (status == 200)
        ):
            # Public body-less answer: capacity comes from the keyed service-info.
            slot.need_info = True
            slot.ready_flag = body["ready"]
            if status == 503:
                advice = parse_retry_after(retry_after)
                slot.cooldown_until = max(
                    slot.cooldown_until, cooldown_end(now, advice, self._pool.cooldown)
                )

    def _info_answer(self, slot: _Slot, now: float, status: int, body: object) -> None:
        pool = self._pool
        identity = None
        if status == 200 and isinstance(body, Mapping) and pool._identity_of is not None:
            identity = pool._identity_of(body)
        if identity is None:
            slot.verified = False
            slot.identity = None
            slot.need_info = False
            return
        if pool._baseline is None:
            pool._baseline = identity
        if identity != pool._baseline:
            slot.excluded = True
            slot.verified = False
            slot.identity = identity
            return
        slot.identity = identity
        slot.verified = True
        if slot.need_info and isinstance(body, Mapping):
            signals = body.get("signals")
            capacity = signals.get("capacity") if isinstance(signals, Mapping) else None
            if isinstance(capacity, Mapping) and slot.ready_flag is not None:
                ready = slot.ready_flag
                reading = parse_ready_reading(200 if ready else 503, {"ready": ready, **capacity})
                if reading is not None:
                    slot.reading = reading
                    slot.read_at = now
                    slot.sent_since_reading = 0
            slot.need_info = False
            slot.ready_flag = None

    def excluded(self) -> tuple[str, ...]:
        """Endpoints refused for an identity that disagrees with the baseline."""
        with self._pool._lock:
            return tuple(url for url in self._pool._order if self._pool._slots[url].excluded)
