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
from image_correction.requirement_ledger import PlannerAttemptKind, PlannerAttemptOutcome
from image_correction.requirement_planner import (
    PlannerProvider,
    PlannerProviderCompletion,
    PlannerProviderError,
    PlannerProviderKind,
    RenderedPlannerPrompt,
    RequirementPlanningInvocation,
)


class GeminiLedgerPlannerProvider:
    """Claim one durable PLANNER transport attempt before invoking Gemini."""

    def __init__(
        self,
        *,
        provider: PlannerProvider,
        call_ledger: GeminiCallLedger,
    ) -> None:
        if provider.descriptor.provider_kind is not PlannerProviderKind.GEMINI_FLASH_LITE:
            raise ValueError("Gemini planner accounting requires a Flash-Lite provider")
        self.descriptor = provider.descriptor
        self._provider = provider
        self._call_ledger = call_ledger

    async def complete(
        self,
        *,
        invocation: RequirementPlanningInvocation,
        prompt: RenderedPlannerPrompt,
        attempt: PlannerAttemptKind,
        deadline: float | None = None,
        work_deadline: float | None = None,
    ) -> PlannerProviderCompletion:
        if attempt is not PlannerAttemptKind.FALLBACK:
            raise ValueError("Gemini planner is permitted only for the fallback attempt")
        reservation: GeminiCallReservation | None = None
        transport_claimed = False
        ledger_outcome = "failed"
        try:
            reservation = await self._call_ledger.reserve(
                GeminiCallRole.PLANNER,
                f"{invocation.request_id}:requirement-planner-fallback",
            )
            transport_claimed = await self._call_ledger.claim_transport_attempt(reservation)
            if not transport_claimed:
                raise PlannerProviderError(PlannerAttemptOutcome.PROVIDER_FAILURE)
            completion = await self._provider.complete(
                invocation=invocation,
                prompt=prompt,
                attempt=attempt,
                deadline=deadline,
                work_deadline=work_deadline,
            )
            ledger_outcome = "completed"
            return completion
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
                        await asyncio.shield(settle_task)
                    else:
                        remaining = deadline - asyncio.get_running_loop().time()
                        if remaining <= 0:
                            raise TimeoutError
                        await asyncio.wait_for(
                            asyncio.shield(settle_task),
                            timeout=remaining,
                        )
                except TimeoutError:
                    settle_task.cancel()
                    with suppress(asyncio.CancelledError):
                        await settle_task
                    current_task = asyncio.current_task()
                    if current_task is None or not current_task.cancelling():
                        raise PlannerProviderError(
                            PlannerAttemptOutcome.DEADLINE_EXCEEDED
                        ) from None
                except Exception:
                    pass
