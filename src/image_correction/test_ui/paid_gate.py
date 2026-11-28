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
from collections.abc import Callable
from dataclasses import dataclass
from typing import Final

from image_correction.test_ui.settings import PaidSettings, ProfileSettings


class PaidGateRefusedError(Exception):
    """A refusal with a fixed, text-free code."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class WindowUnreadableError(Exception):
    """Raised by a reader that cannot read the provider window right now."""


@dataclass(frozen=True, slots=True)
class WindowReading:
    """One provider window as the ledger reports it; ``ceiling`` None is an unbounded window.

    ``flows`` are the flows the window's grant covers (required, no default): a run of any other
    flow is refused even when the window has room (decision 755 opens generation only, C10)."""

    used: int
    ceiling: int | None
    flows: frozenset[str]


WindowReader = Callable[[ProfileSettings], "WindowReading | None"]
Monotonic = Callable[[], float]

# Safety-bound: a token carries this many bytes of entropy; it is shown once and never logged.
_TOKEN_BYTES: Final = 32


@dataclass(frozen=True, slots=True)
class _Issued:
    profile_id: str
    calls: int
    expires_at: float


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
        self._reserved: dict[str, int] = {}

    def _remaining(
        self, profile: ProfileSettings, paid: PaidSettings, flow: str | None = None
    ) -> int:
        # ``flow`` None (token issue only): the window must cover at least one offered flow; the
        # reservation names the run's flow and is the authoritative check.
        profile_id = profile.profile_id
        if paid.window_decision is None:
            raise PaidGateRefusedError("paid_window_not_granted")
        try:
            reading = self._reader(profile)
        except WindowUnreadableError:
            raise PaidGateRefusedError("paid_ledger_unreadable") from None
        if reading is None:
            raise PaidGateRefusedError("paid_window_not_granted")
        if not isinstance(reading.flows, frozenset):
            raise PaidGateRefusedError("paid_ledger_unreadable")
        covered = set(profile.flows) & reading.flows if flow is None else {flow} & reading.flows
        if not covered:
            raise PaidGateRefusedError("paid_flow_not_granted")
        if reading.ceiling is None:
            raise PaidGateRefusedError("paid_window_unbounded")
        if reading.used < 0 or reading.ceiling < 0:
            raise PaidGateRefusedError("paid_ledger_unreadable")
        held = sum(
            calls for key, calls in self._reserved.items() if key.split("/", 1)[0] == profile_id
        )
        return reading.ceiling - reading.used - held

    def issue(self, profile: ProfileSettings) -> tuple[str, int, float]:
        """A confirmation token for one run of ``profile``: ``(token, calls, lifetime)``."""

        paid = profile.paid
        if paid is None:
            raise PaidGateRefusedError("profile_not_paid")
        with self._lock:
            if self._remaining(profile, paid) < paid.calls_per_run:
                raise PaidGateRefusedError("paid_allowance_too_low")
            token = secrets.token_urlsafe(_TOKEN_BYTES)
            now = self._monotonic()
            self._tokens = {
                key: item for key, item in self._tokens.items() if item.expires_at > now
            }
            self._tokens[_key(token)] = _Issued(
                profile.profile_id, paid.calls_per_run, now + self._lifetime
            )
            return token, paid.calls_per_run, self._lifetime

    def reserve(self, profile: ProfileSettings, token: object, run_id: str, flow: str) -> None:
        """Spend the token for ``run_id`` of ``flow`` and hold its calls until :meth:`release`."""

        paid = profile.paid
        if paid is None:
            raise PaidGateRefusedError("profile_not_paid")
        with self._lock:
            issued = self._tokens.pop(_key(token), None) if isinstance(token, str) else None
            if issued is None:
                raise PaidGateRefusedError("paid_token_invalid")
            if (
                issued.expires_at <= self._monotonic()
                or issued.profile_id != profile.profile_id
                or issued.calls != paid.calls_per_run
            ):
                raise PaidGateRefusedError("paid_token_invalid")
            if self._remaining(profile, paid, flow) < paid.calls_per_run:
                raise PaidGateRefusedError("paid_allowance_too_low")
            self._reserved[f"{profile.profile_id}/{run_id}"] = paid.calls_per_run

    def release(self, profile_id: str, run_id: str) -> None:
        with self._lock:
            self._reserved.pop(f"{profile_id}/{run_id}", None)

    @property
    def reserved_runs(self) -> int:
        with self._lock:
            return len(self._reserved)


def _key(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8", "replace")).hexdigest()
