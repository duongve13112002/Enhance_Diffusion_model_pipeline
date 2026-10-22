"""Call limits as profile values: an integer of at least one, or an explicit ``null`` (unlimited).

Decisions 315 and 457: how many paid calls are allowed is the administrator's value, never a
source constant. Every call is counted whatever the limit; ``None`` removes only the refusal. A
key that is absent from a profile is refused by the profile models (an unlimited limit is always
written down), and ``0``, a negative number, a bool, a float or a string is never unlimited.
"""

from __future__ import annotations

from typing import Annotated, Final

from pydantic import Field, StrictInt

# A limit: an integer of at least one, or ``None`` for no limit. ``Field(ge=1)`` constrains the
# integer branch only; ``StrictInt`` refuses a bool, float or numeric string.
CallLimit = Annotated[StrictInt, Field(ge=1)] | None
# Protocol-bound read-out word of a missing limit, shared by the ledger and the run reports.
UNLIMITED_LABEL: Final = "unlimited"


def limit_label(limit: int | None) -> str:
    """The read-out of a limit: its decimal value, or ``unlimited``."""

    return UNLIMITED_LABEL if limit is None else str(limit)


def admits(used_after: int, limit: int | None) -> bool:
    """Whether ``used_after`` calls stay inside ``limit`` (``None`` admits every count)."""

    return limit is None or used_after <= limit


def remaining(used: int, limit: int | None) -> int | None:
    """Calls left under ``limit``; ``None`` when there is no limit to count down to."""

    return None if limit is None else max(0, limit - used)


def fits_within(inner: int | None, outer: int | None) -> bool:
    """Whether the ``inner`` limit is no larger than ``outer`` (``None`` is the largest)."""

    if outer is None:
        return True
    return inner is not None and inner <= outer


def valid_limit(value: object) -> bool:
    """Whether ``value`` is ``None`` or an ``int`` (not a bool) of at least one."""

    return value is None or (type(value) is int and value >= 1)


__all__ = [
    "UNLIMITED_LABEL",
    "CallLimit",
    "admits",
    "fits_within",
    "limit_label",
    "remaining",
    "valid_limit",
]
