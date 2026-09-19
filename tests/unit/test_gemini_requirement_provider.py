"""Shared durable Gemini PLANNER accounting adapter tests."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, cast

import pytest

from image_correction.gemini_call_ledger import (
    GeminiCallLedger,
    GeminiCallReservation,
    GeminiCallRole,
)
from image_correction.gemini_requirement_provider import GeminiLedgerPlannerProvider
from image_correction.requirement_ledger import PlannerAttemptKind, PlannerAttemptOutcome
from image_correction.requirement_planner import (
    PlannerProviderError,
    PlannerProviderKind,
    render_requirement_planner_prompt,
)
from tests.unit.test_requirement_planner import ScriptedProvider, invocation, valid_payload


@pytest.mark.asyncio
async def test_gemini_fallback_claims_and_settles_shared_planner_ledger(
    project_tmp: Path,
) -> None:
    ledger = GeminiCallLedger(project_tmp, ".tmp/gemini-shared.sqlite3")
    delegate = ScriptedProvider(PlannerProviderKind.GEMINI_FLASH_LITE, [valid_payload()])
    provider = GeminiLedgerPlannerProvider(provider=delegate, call_ledger=ledger)
    work = invocation("budgeted-planner")
    prompt = render_requirement_planner_prompt(
        work,
        attempt=PlannerAttemptKind.FALLBACK,
        previous_content=None,
    )

    result = await provider.complete(
        invocation=work,
        prompt=prompt,
        attempt=PlannerAttemptKind.FALLBACK,
    )

    assert result.provider_id == "gemini-fallback"
    assert await ledger.used(GeminiCallRole.PLANNER) == 1
    assert await ledger.used(GeminiCallRole.IMAGE_EDIT) == 0

    with pytest.raises(PlannerProviderError) as captured:
        await provider.complete(
            invocation=work,
            prompt=prompt,
            attempt=PlannerAttemptKind.FALLBACK,
        )
    assert captured.value.outcome is PlannerAttemptOutcome.PROVIDER_FAILURE
    assert delegate.calls == [PlannerAttemptKind.FALLBACK]


@pytest.mark.asyncio
async def test_gemini_planner_failure_is_settled_without_a_second_transport(
    project_tmp: Path,
) -> None:
    ledger = GeminiCallLedger(project_tmp, ".tmp/gemini-failure.sqlite3")
    delegate = ScriptedProvider(
        PlannerProviderKind.GEMINI_FLASH_LITE,
        [PlannerProviderError(PlannerAttemptOutcome.DEADLINE_EXCEEDED)],
    )
    provider = GeminiLedgerPlannerProvider(provider=delegate, call_ledger=ledger)
    work = invocation("timed-out-planner")
    prompt = render_requirement_planner_prompt(
        work,
        attempt=PlannerAttemptKind.FALLBACK,
        previous_content=None,
    )

    with pytest.raises(PlannerProviderError) as captured:
        await provider.complete(
            invocation=work,
            prompt=prompt,
            attempt=PlannerAttemptKind.FALLBACK,
        )
    assert captured.value.outcome is PlannerAttemptOutcome.DEADLINE_EXCEEDED
    assert await ledger.used(GeminiCallRole.PLANNER) == 1


@pytest.mark.asyncio
async def test_gemini_accounting_adapter_rejects_non_fallback_attempt(
    project_tmp: Path,
) -> None:
    ledger = GeminiCallLedger(project_tmp, ".tmp/gemini-invalid.sqlite3")
    delegate = ScriptedProvider(PlannerProviderKind.GEMINI_FLASH_LITE, [valid_payload()])
    provider = GeminiLedgerPlannerProvider(
        provider=delegate,
        call_ledger=ledger,
    )
    work = invocation("invalid-non-fallback")
    prompt = render_requirement_planner_prompt(
        work,
        attempt=PlannerAttemptKind.NORMAL,
        previous_content=None,
    )

    with pytest.raises(ValueError, match="fallback"):
        await provider.complete(
            invocation=work,
            prompt=prompt,
            attempt=PlannerAttemptKind.NORMAL,
        )
    assert delegate.calls == []
    assert await ledger.used(GeminiCallRole.PLANNER) == 0


def test_gemini_accounting_adapter_rejects_wrong_provider_kind(project_tmp: Path) -> None:
    wrong = ScriptedProvider(PlannerProviderKind.QWEN, [valid_payload()])
    with pytest.raises(ValueError, match="Flash-Lite"):
        GeminiLedgerPlannerProvider(
            provider=wrong,
            call_ledger=GeminiCallLedger(project_tmp, ".tmp/gemini-wrong.sqlite3"),
        )


@pytest.mark.asyncio
async def test_gemini_ledger_settlement_is_bounded_by_absolute_deadline() -> None:
    settlement_cancelled = asyncio.Event()

    class SlowLedger:
        async def reserve(self, *_args: Any) -> GeminiCallReservation:
            return cast(GeminiCallReservation, object())

        async def claim_transport_attempt(self, _reservation: GeminiCallReservation) -> bool:
            return True

        async def settle(self, *_args: Any) -> None:
            try:
                await asyncio.Event().wait()
            finally:
                settlement_cancelled.set()

    delegate = ScriptedProvider(PlannerProviderKind.GEMINI_FLASH_LITE, [valid_payload()])
    provider = GeminiLedgerPlannerProvider(
        provider=delegate,
        call_ledger=cast(GeminiCallLedger, SlowLedger()),
    )
    work = invocation("bounded-settlement")
    prompt = render_requirement_planner_prompt(
        work,
        attempt=PlannerAttemptKind.FALLBACK,
        previous_content=None,
    )
    loop = asyncio.get_running_loop()

    with pytest.raises(PlannerProviderError) as caught:
        await provider.complete(
            invocation=work,
            prompt=prompt,
            attempt=PlannerAttemptKind.FALLBACK,
            deadline=loop.time() + 0.02,
            work_deadline=loop.time() + 0.01,
        )

    assert caught.value.outcome is PlannerAttemptOutcome.DEADLINE_EXCEEDED
    assert settlement_cancelled.is_set()
