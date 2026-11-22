"""Call limits as profile values: an integer of at least one, or an explicit ``null`` (unlimited).

Decisions 315 and 457: how many paid calls are allowed is the administrator's value, never a
source constant. Every call is counted whatever the limit; ``None`` removes only the refusal. A
key that is absent from a profile is refused by the profile models (an unlimited limit is always
written down), and ``0``, a negative number, a bool, a float or a string is never unlimited.

YAML spelling (decision 461): only an explicit ``null`` or ``None`` (any case, written plain) means
unlimited. An empty value (``max_window_calls:`` with nothing after it) and ``~`` are refused by the
profile loader (``UniqueKeySafeLoader``) for every key named in ``CALL_LIMIT_KEYS`` and below a key
of ``CALL_LIMIT_MAPPING_KEYS``, because a forgotten value must never read as "no limit". A quoted
``"None"`` is text and is refused by the models.
"""

from __future__ import annotations

from typing import Annotated, Final

from pydantic import Field, StrictInt

# Protocol-bound: the largest SQLite INTEGER. A limit is bound as an SQLite parameter or compared
# with a stored count, so it cannot exceed the signed 64-bit range; this is not a policy ceiling.
CALL_LIMIT_STORAGE_BOUND: Final = 2**63 - 1
# A limit: an integer of at least one, or ``None`` for no limit. ``Field(ge=1)`` constrains the
# integer branch only; ``StrictInt`` refuses a bool, float or numeric string.
CallLimit = Annotated[StrictInt, Field(ge=1, le=CALL_LIMIT_STORAGE_BOUND)] | None
# A cap whose ``0`` is a documented value (``cloud_route: none`` allows no cloud call; a case that
# is not Gemini-eligible has no Gemini call): ``0``, an integer, or ``None`` for no limit.
CallLimitOrZero = Annotated[StrictInt, Field(ge=0, le=CALL_LIMIT_STORAGE_BOUND)] | None
# Protocol-bound read-out word of a missing limit, shared by the ledger and the run reports.
UNLIMITED_LABEL: Final = "unlimited"
# Protocol-bound YAML words of "no limit" besides the YAML null tag (compared case-insensitively).
UNLIMITED_WORDS: Final = frozenset({"null", "none"})
# Parser-bound: the profile keys whose value is a call or paid-call limit. The loader refuses an
# empty or ``~`` scalar under each of them; a test pins this table to the ``CallLimit`` fields.
CALL_LIMIT_KEYS: Final = frozenset(
    {
        "max_window_calls",
        "max_calls_per_job",
        "max_calls_per_day",
        "max_calls_per_key_per_day",
        "max_calls_total",
        "max_calls_per_run",
        "max_successful_calls",
        "max_paid_calls",
        "max_cloud_calls_per_run",
        "max_cloud_calls_per_calendar_day",
        "gemini_planner_logical_call_limit",
        "gemini_reference_evidence_logical_call_limit",
        "max_gemini_calls",
        "gemini_call_ceiling",
        "max_extra_vlm_calls",
        "gemini_max_calls_per_job",
        "judge_max_calls_per_job",
        "concept_max_calls_per_job",
    }
)
# Keys whose mapping holds only limits: the lifetime role limits, the USD month credits and the
# Gemini VLM per-stage day limits.
CALL_LIMIT_MAPPING_KEYS: Final = frozenset(
    {"role_limits", "monthly_credit_usd", "stage_limits", "named_escalation_role_limits"}
)


def limit_label(limit: int | None) -> str:
    """The read-out of a limit: its decimal value, or ``unlimited``."""

    return UNLIMITED_LABEL if limit is None else str(limit)


def record_limit(limit: int | None) -> int | str:
    """The evidence value of a limit: the integer, or ``unlimited``."""

    return UNLIMITED_LABEL if limit is None else limit


def ledger_ceiling(limit: int | None) -> int:
    """The hard ceiling a ledger stores for ``limit``: the storage bound when there is no limit.

    The ledgers that need an integer (``GeminiCallLedger``) count every call and compare it with
    this value; the storage bound is unreachable, so ``None`` stays "no refusal".
    """

    return CALL_LIMIT_STORAGE_BOUND if limit is None else limit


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
    """Whether ``value`` is ``None`` or an ``int`` (no bool) in ``1..CALL_LIMIT_STORAGE_BOUND``."""

    return value is None or (type(value) is int and 1 <= value <= CALL_LIMIT_STORAGE_BOUND)


__all__ = [
    "CALL_LIMIT_KEYS",
    "CALL_LIMIT_MAPPING_KEYS",
    "CALL_LIMIT_STORAGE_BOUND",
    "UNLIMITED_LABEL",
    "UNLIMITED_WORDS",
    "CallLimit",
    "CallLimitOrZero",
    "admits",
    "fits_within",
    "ledger_ceiling",
    "limit_label",
    "record_limit",
    "remaining",
    "valid_limit",
]
