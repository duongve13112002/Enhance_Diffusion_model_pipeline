"""Qwen client adapter for the provider-neutral requirement planner protocol."""

from __future__ import annotations

import asyncio
import math
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager, AsyncExitStack

from image_correction.qwen_client import AsyncQwenClient, InlineImageAttachment, QwenClientError
from image_correction.qwen_service import QwenServiceError
from image_correction.requirement_ledger import (
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    PlannerQwenFailureCode,
)
from image_correction.requirement_planner import (
    PlannerProviderCompletion,
    PlannerProviderDescriptor,
    PlannerProviderError,
    RenderedPlannerPrompt,
    RequirementPlanningInvocation,
    require_prompt_source_image,
)

AsyncQwenClientContext = Callable[
    [float, float],
    AbstractAsyncContextManager[AsyncQwenClient],
]


class QwenRequirementPlannerProvider:
    """Run cancellation-aware Qwen calls within one planner absolute deadline."""

    def __init__(
        self,
        *,
        descriptor: PlannerProviderDescriptor,
        client_context: AsyncQwenClientContext,
        request_timeout_seconds: float,
        cleanup_reserve_seconds: float = 0.0,
    ) -> None:
        for name, value, allow_zero in (
            ("request timeout", request_timeout_seconds, False),
            ("cleanup reserve", cleanup_reserve_seconds, True),
        ):
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                or value < 0
                or (not allow_zero and value == 0)
            ):
                raise ValueError(f"Qwen planner {name} is invalid")
        self.descriptor = descriptor
        self._client_context = client_context
        self._request_timeout_seconds = float(request_timeout_seconds)
        self._cleanup_reserve_seconds = float(cleanup_reserve_seconds)

    async def complete(
        self,
        *,
        invocation: RequirementPlanningInvocation,
        prompt: RenderedPlannerPrompt,
        attempt: PlannerAttemptKind,
        deadline: float | None = None,
        work_deadline: float | None = None,
    ) -> PlannerProviderCompletion:
        if prompt.stage != "requirement_planning":
            raise ValueError("Qwen requirement planning prompt stage is invalid")
        loop = asyncio.get_running_loop()
        if deadline is None:
            deadline = loop.time() + self._request_timeout_seconds + self._cleanup_reserve_seconds
        if work_deadline is None:
            work_deadline = deadline - self._cleanup_reserve_seconds
        for name, value in (("absolute", deadline), ("work", work_deadline)):
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
            ):
                raise ValueError(f"Qwen planner {name} deadline must be finite")
        if work_deadline > deadline:
            raise ValueError("Qwen planner work deadline cannot exceed its absolute deadline")
        # A text-only prompt (generation, or include_source_image false) sends no image and
        # never dereferences the invocation image.
        image = require_prompt_source_image(invocation, prompt)
        attachments = (
            ()
            if image is None
            else (
                InlineImageAttachment(
                    label=image.label,
                    image_id=image.image_id,
                    sha256=image.sha256,
                    media_type=image.media_type,
                    width=image.width,
                    height=image.height,
                    data=image.data,
                ),
            )
        )
        try:
            async with AsyncExitStack() as cleanup:
                try:
                    async with asyncio.timeout_at(work_deadline):
                        client = await cleanup.enter_async_context(
                            self._client_context(deadline, work_deadline)
                        )
                        remaining = work_deadline - loop.time()
                        if remaining <= 0:
                            raise QwenClientError(
                                "deadline_exceeded",
                                "No planner deadline remains for the Qwen request.",
                            )
                        raw = await client.request_inline_completion(
                            system_text=prompt.system_text,
                            user_text=prompt.user_text,
                            images=attachments,
                            owner_run_id=invocation.request_id,
                            stage=f"requirement_{attempt.value}",
                            response_schema=prompt.response_schema,
                            timeout_seconds=min(self._request_timeout_seconds, remaining),
                        )
                except TimeoutError as error:
                    raise QwenClientError(
                        "deadline_exceeded",
                        "The Qwen planner work deadline expired.",
                    ) from error
        except asyncio.CancelledError:
            raise
        except TimeoutError as error:
            raise PlannerProviderError(PlannerAttemptOutcome.DEADLINE_EXCEEDED) from error
        except QwenClientError as error:
            response_sha256 = None
            if error.raw_responses:
                candidate = error.raw_responses[-1]
                response_sha256 = getattr(candidate, "sha256", None)
            outcome = _map_qwen_failure(error.code)
            raise PlannerProviderError(
                outcome,
                response_sha256=response_sha256,
                qwen_failure_code=_redacted_failure_code(error.code, outcome),
            ) from error
        except QwenServiceError:
            raise PlannerProviderError(PlannerAttemptOutcome.PROVIDER_FAILURE) from None
        return PlannerProviderCompletion(
            provider_id=self.descriptor.provider_id,
            model_id=self.descriptor.model_id,
            content=raw.content,
            sha256=raw.sha256,
        )


def _map_qwen_failure(code: str) -> PlannerAttemptOutcome:
    if code == "deadline_exceeded":
        return PlannerAttemptOutcome.DEADLINE_EXCEEDED
    if code in {
        "invalid_completion",
        "truncated_response",
        "unsupported_finish_state",
        "response_too_large",
        "model_mismatch",
        "service_unavailable",
    }:
        return PlannerAttemptOutcome.RESPONSE_FAILURE
    return PlannerAttemptOutcome.PROVIDER_FAILURE


def _redacted_failure_code(
    code: str,
    outcome: PlannerAttemptOutcome,
) -> PlannerQwenFailureCode | None:
    if outcome is PlannerAttemptOutcome.DEADLINE_EXCEEDED:
        return None
    if outcome is PlannerAttemptOutcome.RESPONSE_FAILURE:
        try:
            return PlannerQwenFailureCode(code)
        except (TypeError, ValueError):
            return PlannerQwenFailureCode.OTHER_QWEN_FAILURE
    return PlannerQwenFailureCode.OTHER_QWEN_FAILURE
