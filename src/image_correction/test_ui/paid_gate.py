"""The paid gate of the R3 test UI (R-267, 3A): a profile that may spend runs only on a fresh,
single-use confirmation token, and only while its provider window can still cover the run.

Fail closed: no window granted, an unreadable or unbounded window, a stale or replayed token, a
token for another profile, a flow the window's grant does not cover, or too little remaining
allowance each refuse with one fixed code.
The window is read on the host that owns the ledger (the reader is injected); this module holds
no ledger, credential or provider client. Allowance of runs that are still going is reserved, so
two overlapping paid runs cannot both spend the same remainder.
"""

from __future__ import annotations

import hashlib
import secrets
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from fractions import Fraction
from typing import Final, cast

from image_correction.test_ui.settings import Flow, PaidSettings, ProfileSettings


class PaidGateRefusedError(Exception):
    """A refusal with a fixed, text-free code."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class WindowUnreadableError(Exception):
    """Raised by a reader that cannot read the provider window right now."""


@dataclass(frozen=True, slots=True)
class Capacity:
    key: tuple[str, ...]
    remaining: int | Fraction
    demand: int | Fraction


@dataclass(frozen=True, slots=True)
class WindowRoom:
    """What the confirmation shows of the window, as the ledger counts it now (nothing is held).

    ``share_*`` are ``None`` for a profile without a window share; ``smallest_role`` is the role of
    the window with the fewest calls left, whether or not this run calls it."""

    window_left: int
    window_cap: int
    share_left: int | None
    share_cap: int | None
    smallest_role: str | None
    smallest_role_left: int | None


@dataclass(frozen=True, slots=True)
class WindowReading:
    """One provider window as the ledger reports it; ``ceiling`` None is an unbounded window.

    ``flows`` are the flows the window's grant covers (required, no default): a run of any other
    flow is refused even when the window has room (decision 755 opens generation only, C10)."""

    used: int
    ceiling: int | None
    flows: frozenset[str]
    binding: tuple[str, ...] = ()
    capacities: tuple[Capacity, ...] = ()
    calls: int | None = None
    unit: str = "calls"
    # ``None``: the reader has no figures to show (not a refusal; ``capacities`` decide).
    room: WindowRoom | None = None


@dataclass(frozen=True, slots=True)
class PaidQuote:
    token: str
    calls: int
    remaining_calls: int
    valid_seconds: float
    unit: str
    room: WindowRoom | None


WindowReader = Callable[[ProfileSettings], "WindowReading | None"]
Monotonic = Callable[[], float]

# Safety-bound: a token carries this many bytes of entropy; it is shown once and never logged.
_TOKEN_BYTES: Final = 32


@dataclass(frozen=True, slots=True)
class _Issued:
    profile_id: str
    flow: str
    binding: tuple[str, ...]
    demand: tuple[tuple[tuple[str, ...], int | Fraction], ...]
    expires_at: float


@dataclass(frozen=True, slots=True)
class _Hold:
    token: str
    demand: tuple[tuple[tuple[str, ...], int | Fraction], ...]


class PaidGate:
    def __init__(
        self,
        reader: WindowReader,
        *,
        lifetime_seconds: float,
        monotonic: Monotonic = time.monotonic,
    ) -> None:
        if not lifetime_seconds > 0:
            raise ValueError("lifetime_seconds must be positive")
        self._reader = reader
        self._lifetime = lifetime_seconds
        self._monotonic = monotonic
        self._lock = threading.Lock()
        self._tokens: dict[str, _Issued] = {}
        self._reserved: dict[tuple[str, str], _Hold] = {}

    def _reading(self, profile: ProfileSettings, paid: PaidSettings, flow: str) -> WindowReading:
        if paid.window_decision is None:
            raise PaidGateRefusedError("paid_window_not_granted")
        if flow not in profile.flows:
            raise PaidGateRefusedError("paid_flow_not_granted")
        try:
            reading = self._reader(profile.model_copy(update={"flows": (flow,)}))
        except WindowUnreadableError:
            raise PaidGateRefusedError("paid_ledger_unreadable") from None
        if reading is None:
            raise PaidGateRefusedError("paid_window_not_granted")
        if not isinstance(reading.flows, frozenset):
            raise PaidGateRefusedError("paid_ledger_unreadable")
        if flow not in reading.flows:
            raise PaidGateRefusedError("paid_flow_not_granted")
        if reading.ceiling is None:
            raise PaidGateRefusedError("paid_window_unbounded")
        if reading.used < 0 or reading.ceiling < 0:
            raise PaidGateRefusedError("paid_ledger_unreadable")
        return reading

    def _plan(
        self, profile: ProfileSettings, paid: PaidSettings, reading: WindowReading, flow: str
    ) -> tuple[tuple[str, ...], tuple[Capacity, ...], int]:
        assert reading.ceiling is not None and paid.window_decision is not None
        # ``_reading`` admitted ``flow`` as one of the profile's, and each of those has a value.
        allowance = paid.calls_per_run[cast(Flow, flow)]
        calls = allowance if reading.calls is None else reading.calls
        if calls <= 0 or calls > allowance:
            raise PaidGateRefusedError("paid_allowance_too_low")
        binding = reading.binding or (
            paid.provider,
            paid.window_decision,
            profile.generation_runtime_profile,
            profile.edit_runtime_profile,
        )
        capacities = reading.capacities or (
            Capacity(binding, reading.ceiling - reading.used, calls),
        )
        if any(item.demand <= 0 for item in capacities) or len(
            {item.key for item in capacities}
        ) != len(capacities):
            raise PaidGateRefusedError("paid_ledger_unreadable")
        return binding, capacities, calls

    def _remaining(self, capacities: tuple[Capacity, ...], calls: int) -> int:
        held: dict[tuple[str, ...], int | Fraction] = {}
        for item in self._reserved.values():
            for key, demand in item.demand:
                held[key] = held.get(key, 0) + demand
        # Display capacity in the quoted plan's units. This includes a partial run's allowance.
        return min(
            ((item.remaining - held.get(item.key, 0)) * calls) // item.demand for item in capacities
        )

    def issue(self, profile: ProfileSettings) -> tuple[str, int, float]:
        """Issue consent for the catalog's first flow for clients using the original endpoint."""
        quote = self.quote(profile, profile.flows[0])
        return quote.token, quote.calls, quote.valid_seconds

    def quote(self, profile: ProfileSettings, flow: str) -> PaidQuote:
        paid = profile.paid
        if paid is None:
            raise PaidGateRefusedError("profile_not_paid")
        with self._lock:
            reading = self._reading(profile, paid, flow)
            binding, capacities, calls = self._plan(profile, paid, reading, flow)
            room = self._remaining(capacities, calls)
            if room < calls:
                raise PaidGateRefusedError("paid_allowance_too_low")
            token = secrets.token_urlsafe(_TOKEN_BYTES)
            now = self._monotonic()
            self._tokens = {
                key: item for key, item in self._tokens.items() if item.expires_at > now
            }
            self._tokens[_key(token)] = _Issued(
                profile.profile_id, flow, binding, self._demand(capacities), now + self._lifetime
            )
            return PaidQuote(token, calls, room, self._lifetime, reading.unit, reading.room)

    @staticmethod
    def _demand(
        capacities: tuple[Capacity, ...],
    ) -> tuple[tuple[tuple[str, ...], int | Fraction], ...]:
        return tuple(sorted((item.key, item.demand) for item in capacities))

    def reserve(self, profile: ProfileSettings, token: object, run_id: str, flow: str) -> None:
        with self.pending(profile, token, run_id, flow):
            pass

    @contextmanager
    def pending(
        self, profile: ProfileSettings, token: object, run_id: str, flow: str
    ) -> Iterator[int]:
        """Hold capacity during UI setup. Spend consent when setup commits successfully."""
        paid = profile.paid
        if paid is None:
            raise PaidGateRefusedError("profile_not_paid")
        token_key = _key(token) if isinstance(token, str) else ""
        run_key = (profile.profile_id, run_id)
        with self._lock:
            issued = self._tokens.get(token_key)
            if (
                issued is None
                or issued.expires_at <= self._monotonic()
                or issued.profile_id != profile.profile_id
                or run_key in self._reserved
                or any(hold.token == token_key for hold in self._reserved.values())
            ):
                raise PaidGateRefusedError("paid_token_invalid")
            reading = self._reading(profile, paid, flow)
            binding, capacities, calls = self._plan(profile, paid, reading, flow)
            demand = self._demand(capacities)
            if issued.flow != flow or issued.binding != binding or issued.demand != demand:
                raise PaidGateRefusedError("paid_token_invalid")
            if self._remaining(capacities, calls) < calls:
                raise PaidGateRefusedError("paid_allowance_too_low")
            self._reserved[run_key] = _Hold(token_key, demand)
        try:
            yield calls
        except BaseException:
            self.release(*run_key)
            raise
        else:
            with self._lock:
                self._tokens.pop(token_key, None)

    def release(self, profile_id: str, run_id: str) -> None:
        with self._lock:
            self._reserved.pop((profile_id, run_id), None)

    @property
    def reserved_runs(self) -> int:
        with self._lock:
            return len(self._reserved)


def _key(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8", "replace")).hexdigest()
