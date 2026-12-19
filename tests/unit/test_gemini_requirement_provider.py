"""Shared durable Gemini PLANNER accounting adapter tests."""

from __future__ import annotations

import asyncio
import threading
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
from tests.sqlite_support import TEST_SQLITE_POLICY
from tests.unit.test_requirement_planner import ScriptedProvider, invocation, valid_payload


@pytest.mark.asyncio
async def test_planner_wrapper_drains_settlement_before_repeated_cancellation(
    project_tmp: Path,
    monkeypatch,
) -> None:
    ledger = GeminiCallLedger(
        project_tmp,
        ".tmp/gemini-wrapper-cancel.sqlite3",
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )
    original_settle = ledger._settle_sync
    settlement_started = threading.Event()
    release_settlement = threading.Event()

    def delayed_settle(*args):  # type: ignore[no-untyped-def]
        settlement_started.set()
        assert release_settlement.wait(timeout=2.0)
        original_settle(*args)

    monkeypatch.setattr(ledger, "_settle_sync", delayed_settle)
    delegate = ScriptedProvider(PlannerProviderKind.GEMINI, [valid_payload()])
    provider = GeminiLedgerPlannerProvider(
        provider=delegate, call_ledger=ledger, position="primary"
    )
    work = invocation("wrapper-cancelled-settlement")
    prompt = render_requirement_planner_prompt(
        work,
        attempt=PlannerAttemptKind.NORMAL,
        previous_content=None,
        include_source_image=True,
    )
    task = asyncio.create_task(
        provider.complete(
            invocation=work,
            prompt=prompt,
            attempt=PlannerAttemptKind.NORMAL,
        )
    )
    assert await asyncio.to_thread(settlement_started.wait, 1.0)
    task.cancel()
    await asyncio.sleep(0)
    task.cancel()
    await asyncio.sleep(0.02)
    assert not task.done()

    release_settlement.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    replay = await ledger.reserve(
        GeminiCallRole.PLANNER,
        "wrapper-cancelled-settlement:requirement-planner-primary-normal",
    )
    assert replay.state == "completed"


@pytest.mark.asyncio
async def test_gemini_planner_claims_and_settles_shared_planner_ledger(
    project_tmp: Path,
) -> None:
    ledger = GeminiCallLedger(
        project_tmp,
        ".tmp/gemini-shared.sqlite3",
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )
    delegate = ScriptedProvider(PlannerProviderKind.GEMINI, [valid_payload()])
    provider = GeminiLedgerPlannerProvider(
        provider=delegate, call_ledger=ledger, position="primary"
    )
    work = invocation("budgeted-planner")
    prompt = render_requirement_planner_prompt(
        work,
        attempt=PlannerAttemptKind.NORMAL,
        previous_content=None,
        include_source_image=True,
    )

    result = await provider.complete(
        invocation=work,
        prompt=prompt,
        attempt=PlannerAttemptKind.NORMAL,
    )

    assert result.provider_id == "gemini-planner"
    assert await ledger.used(GeminiCallRole.PLANNER) == 1
    assert await ledger.used(GeminiCallRole.IMAGE_EDIT) == 0

    with pytest.raises(PlannerProviderError) as captured:
        await provider.complete(
            invocation=work,
            prompt=prompt,
            attempt=PlannerAttemptKind.NORMAL,
        )
    assert captured.value.outcome is PlannerAttemptOutcome.PROVIDER_FAILURE
    assert delegate.calls == [PlannerAttemptKind.NORMAL]


@pytest.mark.asyncio
async def test_gemini_planner_failure_is_settled_without_a_second_transport(
    project_tmp: Path,
) -> None:
    ledger = GeminiCallLedger(
        project_tmp,
        ".tmp/gemini-failure.sqlite3",
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )
    delegate = ScriptedProvider(
        PlannerProviderKind.GEMINI,
        [PlannerProviderError(PlannerAttemptOutcome.DEADLINE_EXCEEDED)],
    )
    provider = GeminiLedgerPlannerProvider(
        provider=delegate, call_ledger=ledger, position="primary"
    )
    work = invocation("timed-out-planner")
    prompt = render_requirement_planner_prompt(
        work,
        attempt=PlannerAttemptKind.NORMAL,
        previous_content=None,
        include_source_image=True,
    )

    with pytest.raises(PlannerProviderError) as captured:
        await provider.complete(
            invocation=work,
            prompt=prompt,
            attempt=PlannerAttemptKind.NORMAL,
        )
    assert captured.value.outcome is PlannerAttemptOutcome.DEADLINE_EXCEEDED
    assert await ledger.used(GeminiCallRole.PLANNER) == 1


@pytest.mark.asyncio
async def test_gemini_planner_retries_only_explicit_safe_provider_failures(
    project_tmp: Path,
) -> None:
    ledger = GeminiCallLedger(
        project_tmp,
        ".tmp/gemini-safe-planner.sqlite3",
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )
    delegate = ScriptedProvider(
        PlannerProviderKind.GEMINI,
        [
            PlannerProviderError(
                PlannerAttemptOutcome.RATE_LIMITED,
                retry_safe=True,
                retry_at=asyncio.get_running_loop().time(),
            ),
            valid_payload(),
        ],
    )
    provider = GeminiLedgerPlannerProvider(
        provider=delegate,
        call_ledger=ledger,
        max_safe_transport_attempts=3,
        timeout_seconds=30.0,
        position="primary",
    )
    work = invocation("safe-planner-retry")
    prompt = render_requirement_planner_prompt(
        work,
        attempt=PlannerAttemptKind.NORMAL,
        previous_content=None,
        include_source_image=True,
    )

    result = await provider.complete(
        invocation=work,
        prompt=prompt,
        attempt=PlannerAttemptKind.NORMAL,
    )
    reservation = await ledger.reserve(
        GeminiCallRole.PLANNER,
        "safe-planner-retry:requirement-planner-primary-normal",
    )

    assert result.provider_id == "gemini-planner"
    assert delegate.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.NORMAL]
    assert await ledger.attempts_used(reservation) == 2


@pytest.mark.asyncio
async def test_planner_retry_skips_wait_at_paid_cap(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ledger = GeminiCallLedger(
        project_tmp,
        ".tmp/gemini-planner-paid-cap.sqlite3",
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=1,
        planner_limit=1,
        busy_timeout_ms=5_000,
    )
    delegate = ScriptedProvider(
        PlannerProviderKind.GEMINI,
        [
            PlannerProviderError(
                PlannerAttemptOutcome.RATE_LIMITED,
                retry_safe=True,
                retry_at=asyncio.get_running_loop().time() + 3,
            )
        ],
    )
    provider = GeminiLedgerPlannerProvider(
        provider=delegate,
        call_ledger=ledger,
        max_safe_transport_attempts=2,
        timeout_seconds=30.0,
        position="primary",
    )
    work = invocation("paid-cap")
    prompt = render_requirement_planner_prompt(
        work,
        attempt=PlannerAttemptKind.NORMAL,
        previous_content=None,
        include_source_image=True,
    )
    waits = []

    async def wait(retry_at: float | None, deadline: float) -> bool:
        waits.append((retry_at, deadline))
        return True

    monkeypatch.setattr("image_correction.gemini_requirement_provider.wait_for_gemini_retry", wait)
    with pytest.raises(PlannerProviderError) as error:
        await provider.complete(invocation=work, prompt=prompt, attempt=PlannerAttemptKind.NORMAL)
    assert error.value.outcome is PlannerAttemptOutcome.RATE_LIMITED
    assert delegate.calls == [PlannerAttemptKind.NORMAL]
    assert await ledger.used(GeminiCallRole.PLANNER) == 1
    assert waits == []


@pytest.mark.asyncio
async def test_planner_does_not_enter_provider_when_claim_exhausts_deadline(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ledger = GeminiCallLedger(
        project_tmp,
        ".tmp/gemini-claim-deadline.sqlite3",
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=1,
        planner_limit=1,
        busy_timeout_ms=5_000,
    )
    deadline_error = PlannerProviderError(PlannerAttemptOutcome.DEADLINE_EXCEEDED)
    delegate = ScriptedProvider(PlannerProviderKind.GEMINI, [deadline_error])
    provider = GeminiLedgerPlannerProvider(
        provider=delegate, call_ledger=ledger, position="primary"
    )
    work = invocation("post-claim-deadline")
    prompt = render_requirement_planner_prompt(
        work,
        attempt=PlannerAttemptKind.NORMAL,
        previous_content=None,
        include_source_image=True,
    )
    loop = asyncio.get_running_loop()
    now = loop.time
    offset = 0.0
    monkeypatch.setattr(loop, "time", lambda: now() + offset)
    original_claim = ledger.claim_transport_attempt

    async def claim(reservation: GeminiCallReservation) -> bool:
        nonlocal offset
        claimed = await original_claim(reservation)
        offset = 120.0
        return claimed

    monkeypatch.setattr(ledger, "claim_transport_attempt", claim)
    with pytest.raises(PlannerProviderError) as error:
        await provider.complete(
            invocation=work,
            prompt=prompt,
            attempt=PlannerAttemptKind.NORMAL,
            work_deadline=loop.time() + 60.0,
        )
    assert delegate.calls == [], "provider entered after the claim deadline"
    assert error.value.outcome is PlannerAttemptOutcome.DEADLINE_EXCEEDED
    assert error.value.request_sent is False
    assert await ledger.used(GeminiCallRole.PLANNER) == 1


@pytest.mark.asyncio
async def test_gemini_planner_does_not_retry_ambiguous_deadline(
    project_tmp: Path,
) -> None:
    ledger = GeminiCallLedger(
        project_tmp,
        ".tmp/gemini-ambiguous-planner.sqlite3",
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )
    delegate = ScriptedProvider(
        PlannerProviderKind.GEMINI,
        [
            PlannerProviderError(
                PlannerAttemptOutcome.DEADLINE_EXCEEDED,
                retry_safe=False,
            ),
            valid_payload(),
        ],
    )
    provider = GeminiLedgerPlannerProvider(
        provider=delegate,
        call_ledger=ledger,
        max_safe_transport_attempts=3,
        position="primary",
    )
    work = invocation("ambiguous-planner")
    prompt = render_requirement_planner_prompt(
        work,
        attempt=PlannerAttemptKind.NORMAL,
        previous_content=None,
        include_source_image=True,
    )

    with pytest.raises(PlannerProviderError):
        await provider.complete(
            invocation=work,
            prompt=prompt,
            attempt=PlannerAttemptKind.NORMAL,
        )
    reservation = await ledger.reserve(
        GeminiCallRole.PLANNER,
        "ambiguous-planner:requirement-planner-primary-normal",
    )
    assert delegate.calls == [PlannerAttemptKind.NORMAL]
    assert await ledger.attempts_used(reservation) == 1


@pytest.mark.asyncio
async def test_gemini_planner_ignores_retry_safe_flag_for_provider_failure(
    project_tmp: Path,
) -> None:
    ledger = GeminiCallLedger(
        project_tmp,
        ".tmp/gemini-provider-failure.sqlite3",
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )
    delegate = ScriptedProvider(
        PlannerProviderKind.GEMINI,
        [
            PlannerProviderError(
                PlannerAttemptOutcome.PROVIDER_FAILURE,
                retry_safe=True,
            ),
            valid_payload(),
        ],
    )
    provider = GeminiLedgerPlannerProvider(
        provider=delegate,
        call_ledger=ledger,
        max_safe_transport_attempts=3,
        position="primary",
    )
    work = invocation("provider-failure-planner")
    prompt = render_requirement_planner_prompt(
        work,
        attempt=PlannerAttemptKind.NORMAL,
        previous_content=None,
        include_source_image=True,
    )

    with pytest.raises(PlannerProviderError) as captured:
        await provider.complete(
            invocation=work,
            prompt=prompt,
            attempt=PlannerAttemptKind.NORMAL,
        )
    reservation = await ledger.reserve(
        GeminiCallRole.PLANNER,
        "provider-failure-planner:requirement-planner-primary-normal",
    )
    assert captured.value.outcome is PlannerAttemptOutcome.PROVIDER_FAILURE
    assert delegate.calls == [PlannerAttemptKind.NORMAL]
    assert await ledger.attempts_used(reservation) == 1


@pytest.mark.asyncio
async def test_gemini_accounting_adapter_rejects_the_retired_fallback_attempt_and_position(
    project_tmp: Path,
) -> None:
    ledger = GeminiCallLedger(
        project_tmp,
        ".tmp/gemini-invalid.sqlite3",
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )
    delegate = ScriptedProvider(PlannerProviderKind.GEMINI, [valid_payload()])
    provider = GeminiLedgerPlannerProvider(
        provider=delegate,
        call_ledger=ledger,
        position="primary",
    )
    work = invocation("invalid-retired-fallback")
    prompt = render_requirement_planner_prompt(
        work,
        attempt=PlannerAttemptKind.NORMAL,
        previous_content=None,
        include_source_image=True,
    )

    with pytest.raises(ValueError, match="does not accept fallback"):
        await provider.complete(
            invocation=work,
            prompt=prompt,
            attempt=PlannerAttemptKind.FALLBACK,
        )
    assert delegate.calls == []
    assert await ledger.used(GeminiCallRole.PLANNER) == 0
    with pytest.raises(ValueError, match="position must be primary"):
        GeminiLedgerPlannerProvider(
            provider=delegate,
            call_ledger=ledger,
            position="fallback",  # type: ignore[arg-type]
        )


def test_gemini_accounting_adapter_rejects_wrong_provider_kind(project_tmp: Path) -> None:
    wrong = ScriptedProvider(PlannerProviderKind.LOCAL, [valid_payload()])
    with pytest.raises(ValueError, match="Flash-Lite"):
        GeminiLedgerPlannerProvider(
            provider=wrong,
            call_ledger=GeminiCallLedger(
                project_tmp,
                ".tmp/gemini-wrong.sqlite3",
                sqlite_policy=TEST_SQLITE_POLICY,
                image_edit_limit=5,
                planner_limit=6,
                busy_timeout_ms=5_000,
            ),
            position="primary",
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

    delegate = ScriptedProvider(PlannerProviderKind.GEMINI, [valid_payload()])
    provider = GeminiLedgerPlannerProvider(
        provider=delegate,
        call_ledger=cast(GeminiCallLedger, SlowLedger()),
        position="primary",
    )
    work = invocation("bounded-settlement")
    prompt = render_requirement_planner_prompt(
        work,
        attempt=PlannerAttemptKind.NORMAL,
        previous_content=None,
        include_source_image=True,
    )
    loop = asyncio.get_running_loop()

    with pytest.raises(PlannerProviderError) as caught:
        await provider.complete(
            invocation=work,
            prompt=prompt,
            attempt=PlannerAttemptKind.NORMAL,
            deadline=loop.time() + 0.02,
            work_deadline=loop.time() + 0.01,
        )

    assert caught.value.outcome is PlannerAttemptOutcome.DEADLINE_EXCEEDED
    assert settlement_cancelled.is_set()
