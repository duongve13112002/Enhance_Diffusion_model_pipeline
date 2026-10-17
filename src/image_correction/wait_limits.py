"""Platform limit of a finite wait (R3-CEILING-SWEEP; decision 315, CLAUDE.md section 5).

A timeout, deadline or interval is a validated profile value without a source ceiling. The
platform still cannot wait arbitrarily long, so the *last hop* that hands a duration to the
operating system or a C library is capped here. The cap is protocol-bound: it is the largest value
every sink below accepts and honours, measured on Windows 11 / CPython 3.12 (``Lock.acquire`` and
``Event.wait`` raise ``OverflowError`` above ``threading.TIMEOUT_MAX``, ``socket.settimeout`` above
about 4_294_966 s because its ``timeval`` field is 32 bits, and SQLite's busy handler takes a C
``int`` of milliseconds: ``sqlite3.connect(timeout=)`` above 2_147_483 s silently stops waiting and
fails with "database is locked" at once). Waits of this length are 24 days, so no deployment choice
is lost by the cap. It is applied where the value is consumed, never in the settings model.
"""

from __future__ import annotations

import threading
from datetime import UTC, datetime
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
    first argument) so the sink reports it; the settings models already refuse NaN and infinity.
    """

    if seconds is None:
        return None
    return min(seconds, WAIT_PLATFORM_MAX_SECONDS)


# ``datetime + timedelta`` raises ``OverflowError`` past year 9999 (``timedelta`` itself stops at
# 999_999_999 days). Counting from the start of 2100 keeps any clock reading before that year safe.
DATETIME_OFFSET_MAX_SECONDS: Final = float(
    int((datetime.max.replace(tzinfo=UTC) - datetime(2100, 1, 1, tzinfo=UTC)).total_seconds())
)


def bounded_offset(seconds: float) -> float:
    """``seconds`` capped so that adding it to a present-day ``datetime`` cannot overflow."""

    return min(seconds, DATETIME_OFFSET_MAX_SECONDS)
