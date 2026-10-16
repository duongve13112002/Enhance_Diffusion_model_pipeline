"""The platform rule behind the ``faulthandler_timeout`` refusal in ``tests/conftest.py``."""

from __future__ import annotations

import faulthandler
from types import ModuleType

import pytest
from _pytest.faulthandler import fault_handler_stderr_fd_key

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


def rearm_stall_timer(node: object, timer: ModuleType = faulthandler) -> bool:
    """Arm the stall timer again for the rest of a failed test; True when it was armed.

    pytest cancels the timer in ``pytest_exception_interact`` (its own hook, which exists for
    pdb), so a test whose call phase fails runs its teardown unguarded. R3-CI-FIX10: a failed
    ``test_async_managed_pool_bounds_client_close_before_lease_release`` then hung 63 minutes in
    event-loop teardown with no traceback. The new window is a full ``faulthandler_timeout`` for
    the teardown; pytest's protocol wrapper cancels it when the test ends. Only a test item is
    re-armed, because a collection error has no wrapper that would cancel the timer later.
    """

    if not isinstance(node, pytest.Item):
        return False
    config = node.config
    timeout = float(config.getini("faulthandler_timeout") or 0.0)
    if timeout <= 0:
        return False
    timer.dump_traceback_later(
        timeout,
        file=config.stash[fault_handler_stderr_fd_key],
        exit=bool(config.getini("faulthandler_exit_on_timeout")),
    )
    return True
