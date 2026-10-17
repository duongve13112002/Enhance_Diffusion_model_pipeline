"""Pure client-side dispatch and retry decisions across service replicas (decision 371).

Retry classes are fixed in code per route (PM answer Q2): a profile can never relabel a call;
it may only mark a ``pure_compute`` call ``idempotent``.

* ``pure_compute`` (embedding, DINO, OCR, SAM, VLM chat, local editor): may move to any
  endpoint after ``not_sent`` or ``refused_before_start``; after an ``ambiguous`` attempt only
  when the call is ``idempotent``, and then as often as the profile's
  ``max_endpoint_attempts`` allows (decision 315: the total is a profile value, never a
  source cap). The caller prefers an endpoint that was not ambiguous for this call and goes
  back to one that was only when every endpoint has been tried; a repeated unpaid read costs
  nothing. A call not marked ``idempotent`` stops at its first ambiguous attempt.
* ``job_submission`` (``Idempotency-Key`` routes): re-sent only to the same endpoint, because
  the idempotency store is local to it (class 9).
* ``paid`` (paid or irreversible: Gemini, Claude, third-party Images Edit): never re-sent after
  an ambiguous attempt, on any endpoint (class 2).

Once any attempt was ambiguous, a final failure is ``stop_unknown_outcome`` even if a later
attempt was refused: a later refusal does not prove the earlier one did nothing.

Endpoint choice uses only checked ``/ready`` readings: a fresh reading that admits work is
preferred; an endpoint without a fresh reading (never read, expired, or invalidated by a
429/503) is used only when no fresh candidate exists and only with nothing in flight, which
is also the slow start after a cooldown (classes 13 and 15). ``Retry-After`` advice is never
shortened; when no endpoint can become usable before the deadline the choice says so
(class 14). An endpoint awaiting its in-flight requests always can, and a fresh reading that
does not admit can be replaced by an admitting one at its next poll
(``capacity_poll_seconds`` after it was taken), not only at its expiry.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from fractions import Fraction
from typing import Literal, get_args

from .service_signals import ReadyReading

RetryClass = Literal["pure_compute", "job_submission", "paid"]
AttemptOutcome = Literal["not_sent", "refused_before_start", "ambiguous", "completed"]
RetryDecision = Literal[
    "done",
    "resend_any_endpoint",
    # Idempotent pure_compute after an ambiguous attempt: prefer an endpoint that was not
    # ambiguous for this call, else any endpoint (the caller decides which).
    "resend_other_endpoint",
    "resend_same_endpoint",
    "stop_unknown_outcome",
    "stop_exhausted",
]
DispatchPolicy = Literal["least_loaded", "ordered"]

_RETRY_CLASSES = frozenset(get_args(RetryClass))
_OUTCOMES = frozenset(get_args(AttemptOutcome))
_POLICIES = frozenset(get_args(DispatchPolicy))
# Parser bound on a Retry-After field value (protocol-bound; same bound as the reference
# collector, scripts/r3_e2e/collect_references.py).
_RETRY_AFTER_MAX_CHARS = 128


def next_attempt(
    retry_class: RetryClass,
    outcomes: Sequence[AttemptOutcome],
    *,
    idempotent: bool,
    max_endpoint_attempts: int,
) -> RetryDecision:
    """Decide what follows the attempts made so far (oldest first)."""
    if retry_class not in _RETRY_CLASSES:
        raise ValueError("unknown retry class")
    if type(idempotent) is not bool or (idempotent and retry_class != "pure_compute"):
        raise ValueError("only a pure_compute call can be marked idempotent")
    if type(max_endpoint_attempts) is not int or max_endpoint_attempts < 1:
        raise ValueError("max_endpoint_attempts must be a positive integer")
    if not outcomes or any(outcome not in _OUTCOMES for outcome in outcomes):
        raise ValueError("outcomes must name at least one known attempt outcome")
    if "completed" in outcomes[:-1]:
        raise ValueError("no attempt follows a completed one")
    if len(outcomes) > max_endpoint_attempts:
        raise ValueError("more attempts were made than allowed")
    if outcomes[-1] == "completed":
        return "done"
    ambiguous = outcomes.count("ambiguous")
    # Safety-bound (class 2): work that may have run is never repeated unless the profile
    # marks an unpaid pure_compute call idempotent. How often an idempotent call repeats is
    # the profile's max_endpoint_attempts alone.
    if ambiguous and (retry_class == "paid" or (retry_class == "pure_compute" and not idempotent)):
        return "stop_unknown_outcome"
    if len(outcomes) >= max_endpoint_attempts:
        return "stop_unknown_outcome" if ambiguous else "stop_exhausted"
    if retry_class == "pure_compute":
        return "resend_other_endpoint" if ambiguous else "resend_any_endpoint"
    return "resend_same_endpoint"


def parse_retry_after(value: str | None) -> int | None:
    """``Retry-After`` delay-seconds, or ``None`` when absent or not a plain decimal.

    HTTP-date advice is not used by these clients (our services send delay-seconds); it
    falls back to the profile's ``cooldown_seconds`` like any malformed value.
    """
    if value is None or len(value) > _RETRY_AFTER_MAX_CHARS:
        return None
    text = value.strip(" \t")
    if not text or not (text.isascii() and text.isdecimal()):
        return None
    return int(text)


def cooldown_end(now: float, retry_after: int | None, cooldown_seconds: float) -> float:
    """When a refused or unreachable endpoint may be tried again; advice is never shortened."""
    if not (math.isfinite(now) and math.isfinite(cooldown_seconds) and cooldown_seconds > 0.0):
        raise ValueError("now and cooldown_seconds must be finite, cooldown positive")
    if retry_after is None:
        return now + cooldown_seconds
    if type(retry_after) is not int or retry_after < 0:
        raise ValueError("retry_after must be a non-negative integer")
    return now + retry_after


@dataclass(frozen=True, slots=True)
class EndpointState:
    """What the client knows about one endpoint at decision time."""

    name: str
    reading: ReadyReading | None
    read_at: float | None
    cooldown_until: float
    in_flight: int
    sent_since_reading: int

    def __post_init__(self) -> None:
        if not self.name:
            raise ValueError("an endpoint needs a name")
        if (self.reading is None) != (self.read_at is None):
            raise ValueError("read_at is set exactly when a reading is held")
        if self.read_at is not None and not math.isfinite(self.read_at):
            raise ValueError("read_at must be finite")
        if not math.isfinite(self.cooldown_until):
            raise ValueError("cooldown_until must be finite")
        for count in (self.in_flight, self.sent_since_reading):
            if type(count) is not int or count < 0:
                raise ValueError("in-flight counts must be non-negative integers")

    def is_fresh(self, now: float, ttl: float) -> bool:
        # Half-open window, so a fresh reading's expiry is always later than ``now``.
        return self.read_at is not None and self.read_at <= now and now - self.read_at < ttl

    def free_now(self) -> int:
        """Free request slots after the requests sent since the reading was taken."""
        if self.reading is None:
            return 0
        return self.reading.capacity.requests_free - self.sent_since_reading

    def admits(self) -> bool:
        reading = self.reading
        return (
            reading is not None
            and reading.ready
            and reading.capacity.accepting
            and not reading.capacity.saturated
            and self.free_now() > 0
        )


@dataclass(frozen=True, slots=True)
class DispatchChoice:
    """An endpoint to use now, or when a re-evaluation can next change the answer.

    * ``endpoint`` set: send the attempt there now.
    * ``deadline_exceeded``: give up; no endpoint can become usable before the deadline.
    * Otherwise ``retry_at`` is always set, ``now < retry_at <= deadline``: wait until then,
      until a request in flight to an eligible endpoint completes, or until a new ``/ready``
      reading arrives, whichever is first, and choose again. The wait is bounded by the
      deadline and never zero (no busy loop).
    """

    endpoint: str | None
    retry_at: float | None
    deadline_exceeded: bool


def choose_endpoint(
    endpoints: Sequence[EndpointState],
    *,
    now: float,
    deadline: float,
    policy: DispatchPolicy,
    capacity_poll_seconds: float,
    capacity_ttl_seconds: float,
) -> DispatchChoice:
    """Choose an endpoint for a new attempt; never one cooling down or known not to admit."""
    if policy not in _POLICIES:
        raise ValueError("unknown dispatch policy")
    for value in (capacity_poll_seconds, capacity_ttl_seconds):
        if not (math.isfinite(value) and value > 0.0):
            raise ValueError("capacity_poll_seconds and capacity_ttl_seconds must be positive")
    if not (math.isfinite(now) and math.isfinite(deadline)):
        raise ValueError("now and deadline must be finite")
    names = [endpoint.name for endpoint in endpoints]
    if not names or len(set(names)) != len(names):
        raise ValueError("endpoints must be a non-empty list of unique names")
    if now >= deadline:
        return DispatchChoice(endpoint=None, retry_at=None, deadline_exceeded=True)
    ttl = capacity_ttl_seconds
    eligible = [endpoint for endpoint in endpoints if endpoint.cooldown_until <= now]
    candidates = [e for e in eligible if e.is_fresh(now, ttl) and e.admits()]
    if candidates:
        if policy == "ordered":
            return DispatchChoice(candidates[0].name, None, False)
        best = candidates[0]
        for endpoint in candidates[1:]:
            if _load_key(endpoint) > _load_key(best):
                best = endpoint
        return DispatchChoice(best.name, None, False)
    probes = [e for e in eligible if not e.is_fresh(now, ttl) and e.in_flight == 0]
    if probes:
        return DispatchChoice(probes[0].name, None, False)
    # Each endpoint's next time-driven change: its cooldown end, else its reading's expiry.
    changes: list[float] = []
    for endpoint in endpoints:
        if endpoint.cooldown_until > now:
            changes.append(endpoint.cooldown_until)
        elif endpoint.read_at is not None and endpoint.is_fresh(now, ttl):
            changes.append(endpoint.read_at + ttl)
    in_time = [change for change in changes if change < deadline]
    poll = capacity_poll_seconds
    if min(_usable_from(endpoint, now, poll, ttl) for endpoint in endpoints) < deadline:
        return DispatchChoice(None, min(in_time, default=deadline), False)
    return DispatchChoice(None, min(changes, default=None), True)


def _usable_from(endpoint: EndpointState, now: float, poll: float, ttl: float) -> float:
    """Earliest time ``endpoint`` can be chosen, assuming its requests in flight complete.

    Completion times are unpredictable, so an endpoint waiting only on them counts as usable
    once it leaves cooldown. A fresh reading that does not admit (saturated, not ready, its
    free slots used by local sends) holds until the next poll can replace it, or until it
    expires if that is sooner; a poll already due may answer at any moment.
    """
    start = max(now, endpoint.cooldown_until)
    read_at = endpoint.read_at
    if read_at is not None and endpoint.is_fresh(start, ttl) and not endpoint.admits():
        return max(start, read_at + min(poll, ttl))
    return start


def _load_key(endpoint: EndpointState) -> tuple[Fraction, int, int]:
    # Largest free share first, then the larger free queue, then fewer local requests.
    assert endpoint.reading is not None
    capacity = endpoint.reading.capacity
    return (
        Fraction(endpoint.free_now(), capacity.requests_limit),
        capacity.queue_free,
        -endpoint.in_flight,
    )
