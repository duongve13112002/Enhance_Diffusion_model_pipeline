"""Durable Gemini planner accounting around an injected provider transport."""

from __future__ import annotations

import asyncio
from contextlib import suppress

from image_correction.gemini_call_ledger import (
    GeminiBudgetExhaustedError,
    GeminiCallLedger,
    GeminiCallLedgerError,
    GeminiCallReservation,
    GeminiCallRole,
)
from image_correction.gemini_client_pin import wait_for_gemini_retry
from image_correction.gemini_flash_lite_planner import (
    GEMINI_POSITION_ATTEMPTS,
    GeminiPlannerPosition,
)
from image_correction.requirement_ledger import PlannerAttemptKind, PlannerAttemptOutcome
from image_correction.requirement_planner import (
    PlannerProvider,
    PlannerProviderCompletion,
    PlannerProviderError,
    PlannerProviderKind,
    RenderedPlannerPrompt,
    RequirementPlanningInvocation,
)
from image_correction.resources import wait_non_abandonable_task
from image_correction.wait_limits import bounded_wait


class GeminiLedgerPlannerProvider:
    """Claim one durable PLANNER transport attempt before invoking Gemini."""

    def __init__(
        self,
        *,
        provider: PlannerProvider,
        call_ledger: GeminiCallLedger,
        position: GeminiPlannerPosition,
        max_safe_transport_attempts: int = 1,
        timeout_seconds: float | None = None,
    ) -> None:
        if position not in GEMINI_POSITION_ATTEMPTS:
            raise ValueError("Gemini planner position must be primary or fallback")
        self._position = position
        if provider.descriptor.provider_kind is not PlannerProviderKind.GEMINI:
            raise ValueError("Gemini planner accounting requires a Flash-Lite provider")
        self.descriptor = provider.descriptor
        self._provider = provider
        self._call_ledger = call_ledger
        # 1 + the profile's ``transport_retries``; the PLANNER call limit bounds the spend.
        if type(max_safe_transport_attempts) is not int or max_safe_transport_attempts < 1:
            raise ValueError("Gemini planner attempt count must be at least one")
        self._max_safe_transport_attempts = max_safe_transport_attempts
        self._timeout_seconds = timeout_seconds

    def _reservation_key(
        self, invocation: RequirementPlanningInvocation, attempt: PlannerAttemptKind
    ) -> str:
        # The fallback key is the long-standing one; a primary reserves once per attempt.
        if self._position == "fallback":
            return f"{invocation.request_id}:requirement-planner-fallback"
        return f"{invocation.request_id}:requirement-planner-primary-{attempt.value}"

    async def complete(
        self,
        *,
        invocation: RequirementPlanningInvocation,
        prompt: RenderedPlannerPrompt,
        attempt: PlannerAttemptKind,
        deadline: float | None = None,
        work_deadline: float | None = None,
    ) -> PlannerProviderCompletion:
        if attempt not in GEMINI_POSITION_ATTEMPTS[self._position]:
            raise ValueError(f"Gemini planner does not accept {attempt.value} as {self._position}")
        loop = asyncio.get_running_loop()
        if deadline is not None:
            work_deadline = deadline if work_deadline is None else min(deadline, work_deadline)
        elif work_deadline is None and self._timeout_seconds is not None:
            work_deadline = loop.time() + bounded_wait(self._timeout_seconds)
        reservation: GeminiCallReservation | None = None
        transport_claimed = False
        ledger_outcome = "failed"
        rate_limit: PlannerProviderError | None = None
        try:
            reservation = await self._call_ledger.reserve(
                GeminiCallRole.PLANNER,
                self._reservation_key(invocation, attempt),
            )
            for attempt_index in range(self._max_safe_transport_attempts):
                if work_deadline is not None and loop.time() >= work_deadline:
                    raise rate_limit or PlannerProviderError(
                        PlannerAttemptOutcome.DEADLINE_EXCEEDED, request_sent=False
                    )
                claimed = (
                    await self._call_ledger.claim_transport_attempt(reservation)
                    if self._max_safe_transport_attempts == 1
                    else await self._call_ledger.claim_transport_attempt(
                        reservation,
                        max_attempts=self._max_safe_transport_attempts,
                    )
                )
                if not claimed:
                    transport_claimed = False
                    raise PlannerProviderError(PlannerAttemptOutcome.PROVIDER_FAILURE)
                transport_claimed = True
                if work_deadline is not None and loop.time() >= work_deadline:
                    raise rate_limit or PlannerProviderError(
                        PlannerAttemptOutcome.DEADLINE_EXCEEDED, request_sent=False
                    )
                try:
                    completion = await self._provider.complete(
                        invocation=invocation,
                        prompt=prompt,
                        attempt=attempt,
                        deadline=deadline,
                        work_deadline=work_deadline,
                    )
                except PlannerProviderError as error:
                    final_attempt = attempt_index + 1 >= self._max_safe_transport_attempts
                    if (
                        error.retry_safe
                        and error.outcome is PlannerAttemptOutcome.RATE_LIMITED
                        and not final_attempt
                        and work_deadline is not None
                        and error.retry_at is not None
                        and error.retry_at < work_deadline
                    ):
                        await self._call_ledger.require_transport_retry_budget(reservation.role)
                        if await wait_for_gemini_retry(error.retry_at, work_deadline) and (
                            await self._call_ledger.mark_retryable_failure(
                                reservation, "rate_limited"
                            )
                        ):
                            rate_limit = error
                            continue
                    if error.outcome is PlannerAttemptOutcome.DEADLINE_EXCEEDED:
                        ledger_outcome = "timed_out"
                    raise
                ledger_outcome = "completed"
                return completion
            raise PlannerProviderError(PlannerAttemptOutcome.PROVIDER_FAILURE)
        except GeminiBudgetExhaustedError as error:
            raise PlannerProviderError(PlannerAttemptOutcome.RATE_LIMITED) from error
        except GeminiCallLedgerError as error:
            raise PlannerProviderError(PlannerAttemptOutcome.PROVIDER_FAILURE) from error
        except PlannerProviderError as error:
            if error.outcome is PlannerAttemptOutcome.DEADLINE_EXCEEDED:
                ledger_outcome = "timed_out"
            raise
        except asyncio.CancelledError:
            ledger_outcome = "cancelled"
            raise
        finally:
            if reservation is not None and transport_claimed:
                settle_task = asyncio.create_task(
                    self._call_ledger.settle(reservation, ledger_outcome)
                )
                try:
                    if deadline is None:
                        await wait_non_abandonable_task(settle_task)
                    else:
                        remaining = deadline - asyncio.get_running_loop().time()
                        if remaining <= 0:
                            raise TimeoutError
                        await asyncio.wait_for(
                            asyncio.shield(settle_task),
                            timeout=remaining,
                        )
                except asyncio.CancelledError as cancellation:
                    settle_task.cancel()
                    with suppress(asyncio.CancelledError):
                        await wait_non_abandonable_task(settle_task)
                    raise cancellation from None
                except TimeoutError:
                    settle_task.cancel()
                    with suppress(asyncio.CancelledError):
                        await wait_non_abandonable_task(settle_task)
                    current_task = asyncio.current_task()
                    if current_task is None or not current_task.cancelling():
                        raise PlannerProviderError(
                            PlannerAttemptOutcome.DEADLINE_EXCEEDED
                        ) from None
                except Exception:
                    pass
