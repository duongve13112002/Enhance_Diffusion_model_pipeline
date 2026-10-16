"""The platform rule behind the ``faulthandler_timeout`` refusal in ``tests/conftest.py``."""

from __future__ import annotations

# Delayed faulthandler timers (``faulthandler.dump_traceback_later``) crash Windows CPython
# 3.12.10 with an access violation. Linux has no such crash, so its CI may use the option to
# dump every thread's stack when a test stalls (R3-CI-FIX6; PM decision on the shard 4 hang).
TIMER_UNSAFE_PLATFORM = "win32"


def faulthandler_timeout_refusal(timeout: str | float | None, platform: str) -> str | None:
    """The refusal message for a positive delayed-traceback timeout on an unsafe platform."""

    if platform != TIMER_UNSAFE_PLATFORM or float(timeout or 0.0) <= 0:
        return None
    return (
        "faulthandler_timeout must be <= 0 on Windows: delayed traceback timers crash "
        "CPython 3.12.10; use -X faulthandler and tests' own timeouts"
    )
