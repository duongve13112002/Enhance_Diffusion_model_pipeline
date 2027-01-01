"""Platform limits of a wait and of a C or SQLite integer (R3-CEILING-SWEEP; decision 315).

A timeout, deadline or interval is a validated profile value without a source ceiling. The
platform still cannot wait arbitrarily long, so the *last hop* that hands a duration to the
operating system or a C library is capped here. The cap is protocol-bound: it is the largest value
every sink below accepts and honours, measured on Windows 11 / CPython 3.12 (``Lock.acquire`` and
``Event.wait`` raise ``OverflowError`` above ``threading.TIMEOUT_MAX``, ``socket.settimeout`` above
about 4_294_966 s because its ``timeval`` field is 32 bits, and SQLite's busy handler takes a C
``int`` of milliseconds: ``sqlite3.connect(timeout=)`` above 2_147_483 s silently stops waiting and
fails with "database is locked" at once). Waits of this length are 24 days, so no deployment choice
is lost by the cap. It is applied where the value is consumed, never in the settings model. The
one settings-level bound is ``SQLITE_COUNT_LIMIT_MAX``, the integer width of a count that is bound
into a SQLite statement.
"""

from __future__ import annotations

import sys
import threading
from datetime import UTC, datetime, timedelta
from typing import Final, overload

# C ``int`` of milliseconds (SQLite busy timeout, ``poll``/``select`` on Windows).
INT32_MILLISECONDS_MAX_SECONDS: Final = 2_147_483.0

# Largest wait every sink accepts: the C int-millisecond range or the thread wait limit, whichever
# is smaller on this platform.
WAIT_PLATFORM_MAX_SECONDS: Final = min(INT32_MILLISECONDS_MAX_SECONDS, threading.TIMEOUT_MAX)


@overload
def bounded_wait(seconds: None) -> None: ...


@overload
def bounded_wait(seconds: float) -> float: ...


def bounded_wait(seconds: float | None) -> float | None:
    """The wait that the platform can honour: ``seconds`` capped at ``WAIT_PLATFORM_MAX_SECONDS``.

    ``None`` (wait without a limit) is returned unchanged. A NaN passes through (``min`` keeps its
    first argument) so the sink reports it. The settings models refuse NaN and infinity on every
    timeout-like float (R3-CONFIG-CLEANUP A3: an infinite timeout is a hang, not a choice); a
    finite value above the platform limit is what this cap is for. "Wait without a limit" is
    ``None`` on the fields that allow it.
    """

    if seconds is None:
        return None
    return min(seconds, WAIT_PLATFORM_MAX_SECONDS)


# ``datetime +/- timedelta`` raises ``OverflowError`` outside the years 1..9999 (``timedelta``
# itself stops at 999_999_999 days). 366_000 days (about 1002 years) in either direction keeps any
# clock reading between the years 1003 and 8997 inside the range, so a retention, TTL or deadline
# subtracted from or added to "now" never overflows.
DATETIME_OFFSET_MAX_SECONDS: Final = float(1_000 * 366 * 86_400)


def bounded_offset(seconds: float) -> float:
    """``seconds`` capped so that ``now + seconds`` and ``now - seconds`` cannot overflow."""

    return min(seconds, DATETIME_OFFSET_MAX_SECONDS)


def utc_deadline(now: datetime, seconds: float, *, saturate: bool = False) -> datetime:
    """Add seconds in UTC, optionally saturating at the last serializable instant."""
    utc = now.astimezone(UTC)
    try:
        return utc + timedelta(seconds=seconds)
    except OverflowError:
        if not saturate:
            raise
        return datetime.max.replace(tzinfo=UTC)


# C ``int``: ``socket.listen(backlog)`` and the SQLite ``PRAGMA busy_timeout`` argument. The pragma
# is the harmful case: a value above this reads back as 0 and the busy handler stops waiting
# ("database is locked" at once, measured on SQLite 3.x / Windows 11 / CPython 3.12).
INT32_MAX: Final = 2**31 - 1


# The worker frame length prefix is ``struct.pack("!I", len(data))``: an unsigned 32-bit integer.
# A configured frame or response limit above it could never be reached, so it is the field bound.
UINT32_MAX: Final = 2**32 - 1


def bounded_int32(value: int) -> int:
    """``value`` capped at the largest C ``int`` (a limit, backlog or millisecond count)."""

    return min(value, INT32_MAX)


def bounded_ssize(value: int) -> int:
    """``value`` capped at ``sys.maxsize``, the largest count ``islice`` and ``read`` accept.

    ``islice(..., stop)`` raises ``ValueError`` and ``IO.read(size)`` raises ``OverflowError`` above
    it (measured on CPython 3.12). No sequence or stream holds more items or bytes than that, so the
    cap never changes a result: a capped ``limit + 1`` probe can only mean "read everything".
    """

    return min(value, sys.maxsize)


def milliseconds_to_seconds(milliseconds: int) -> float:
    """Seconds for a millisecond count, capped first so an enormous ``int`` cannot overflow.

    ``int / int`` raises ``OverflowError`` once the quotient no longer fits a float, so the count
    is capped at the C ``int`` range (24 days) before the division. The result still goes through
    ``bounded_wait`` at the sink that waits on it.
    """

    return bounded_int32(milliseconds) / 1_000


# SQLite INTEGER is a signed 64-bit value and ``sqlite3`` raises ``OverflowError`` when a Python
# ``int`` above it is bound (``LIMIT ?``). Store limits are also added to (``limit + 1``) and
# compared, so a limit that reaches a bind keeps one bit of headroom below 2**63 - 1. A real
# integrity limit (decision 315 precedent: ``GEMINI_CALL_LIMIT_STORAGE_BOUND``); no database holds
# 4.6e18 rows.
SQLITE_COUNT_LIMIT_MAX: Final = 2**62
