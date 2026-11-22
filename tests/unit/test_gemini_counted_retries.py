"""Counted Gemini retries (decision 319(7)): units, bounds and the retired switch."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.config import CorrectionCloudBudgetSettings
from image_correction.gemini_call_ledger import (
    GeminiBudgetExhaustedError,
    GeminiCallLedger,
    GeminiCallRole,
)
from tests.sqlite_support import TEST_SQLITE_POLICY


def make_ledger(root: Path, name: str, *, editor_limit: int) -> GeminiCallLedger:
    return GeminiCallLedger(
        root,
        f".tmp/{name}.sqlite3",
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=editor_limit,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )


@pytest.mark.asyncio
async def test_a_retry_consumes_one_ledger_unit(project_tmp: Path) -> None:
    ledger = make_ledger(project_tmp, "retry-unit", editor_limit=3)
    reservation = await ledger.reserve(GeminiCallRole.IMAGE_EDIT, "call-1")
    assert await ledger.claim_transport_attempt(reservation, max_attempts=2)
    assert await ledger.used(GeminiCallRole.IMAGE_EDIT) == 1
    assert await ledger.mark_retryable_failure(reservation, "rate_limited")
    assert await ledger.claim_transport_attempt(reservation, max_attempts=2)
    assert await ledger.used(GeminiCallRole.IMAGE_EDIT) == 2
    assert await ledger.attempts_used(reservation) == 2


@pytest.mark.asyncio
async def test_a_retry_at_the_role_limit_is_refused_without_a_dispatch(
    project_tmp: Path,
) -> None:
    ledger = make_ledger(project_tmp, "retry-limit", editor_limit=1)
    reservation = await ledger.reserve(GeminiCallRole.IMAGE_EDIT, "call-1")
    assert await ledger.claim_transport_attempt(reservation, max_attempts=2)
    assert await ledger.mark_retryable_failure(reservation, "rate_limited")
    with pytest.raises(GeminiBudgetExhaustedError):
        await ledger.claim_transport_attempt(reservation, max_attempts=2)
    assert await ledger.attempts_used(reservation) == 1
    assert await ledger.used(GeminiCallRole.IMAGE_EDIT) == 1


@pytest.mark.asyncio
async def test_a_timeout_is_not_a_retryable_outcome(project_tmp: Path) -> None:
    ledger = make_ledger(project_tmp, "retry-timeout", editor_limit=3)
    reservation = await ledger.reserve(GeminiCallRole.IMAGE_EDIT, "call-1")
    assert await ledger.claim_transport_attempt(reservation, max_attempts=3)
    with pytest.raises(ValueError):
        await ledger.mark_retryable_failure(reservation, "timed_out")
    assert not await ledger.claim_transport_attempt(reservation, max_attempts=3)
    assert await ledger.attempts_used(reservation) == 1


@pytest.mark.asyncio
async def test_attempts_never_exceed_the_per_call_bound(project_tmp: Path) -> None:
    ledger = make_ledger(project_tmp, "retry-bound", editor_limit=5)
    reservation = await ledger.reserve(GeminiCallRole.IMAGE_EDIT, "call-1")
    assert await ledger.claim_transport_attempt(reservation, max_attempts=2)
    assert await ledger.mark_retryable_failure(reservation, "rate_limited")
    assert await ledger.claim_transport_attempt(reservation, max_attempts=2)
    assert await ledger.mark_retryable_failure(reservation, "rate_limited")
    assert not await ledger.claim_transport_attempt(reservation, max_attempts=2)
    assert await ledger.attempts_used(reservation) == 2


async def _spend(ledger: GeminiCallLedger, limit: int, retries: int, calls: int) -> None:
    for index in range(calls):
        try:
            reservation = await ledger.reserve(GeminiCallRole.IMAGE_EDIT, f"call-{index}")
        except GeminiBudgetExhaustedError:
            break
        for _ in range(1 + retries):
            try:
                if not await ledger.claim_transport_attempt(reservation, max_attempts=1 + retries):
                    break
            except GeminiBudgetExhaustedError:
                break
            if not await ledger.mark_retryable_failure(reservation, "rate_limited"):
                break
        assert await ledger.used(GeminiCallRole.IMAGE_EDIT) <= limit


@settings(
    max_examples=25,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(
    limit=st.integers(min_value=1, max_value=4),
    retries=st.integers(min_value=0, max_value=4),
    calls=st.integers(min_value=1, max_value=4),
)
def test_units_never_exceed_the_role_limit(
    project_tmp: Path, limit: int, retries: int, calls: int
) -> None:
    # Invariant: however many 429s are retried, paid units never pass the role limit.
    name = f"units-{limit}-{retries}-{calls}"
    ledger = make_ledger(project_tmp, name, editor_limit=limit)
    asyncio.run(_spend(ledger, limit, retries, calls))


def test_the_retired_transport_attempt_switch_is_refused_by_name() -> None:
    with pytest.raises(ValidationError, match="max_safe_transport_attempts is retired"):
        CorrectionCloudBudgetSettings.model_validate(
            {
                "reference_manifest_required": False,
                "max_planner_logical_calls": 1,
                "max_editor_logical_calls": 1,
                "max_safe_transport_attempts": 1,
            }
        )
