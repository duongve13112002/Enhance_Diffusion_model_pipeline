"""Qwen client adapter for the provider-neutral requirement planner protocol."""

from __future__ import annotations

import asyncio
import math
from collections.abc import Callable, Mapping
from contextlib import AbstractAsyncContextManager, AsyncExitStack
from typing import Any, Final

from image_correction.fold_order_check import ORDER_CHECK_STAGE, RenderedOrderCheck
from image_correction.qwen_client import (
    AsyncQwenClient,
    InlineImageAttachment,
    OwnedRawResponse,
    QwenClientError,
)
from image_correction.qwen_service import QwenServiceError
from image_correction.requirement_ledger import (
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    PlannerQwenFailureCode,
)
from image_correction.requirement_planner import (
    PlannerImage,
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


async def run_qwen_inline_completion(
    client_context: AsyncQwenClientContext,
    *,
    system_text: str,
    user_text: str,
    response_schema: Mapping[str, Any],
    image: PlannerImage | None,
    owner_run_id: str,
    stage: str,
    deadline: float,
    work_deadline: float,
    request_timeout_seconds: float,
) -> OwnedRawResponse:
    """One cancellation-aware planner-stage completion inside absolute deadlines.

    Shared by the planner provider and the merged VLM transport so both lease the same client
    the same way. A text-only call passes ``image=None``. Raises ``QwenClientError`` (including
    ``deadline_exceeded`` for an expired work deadline), ``QwenServiceError`` or
    ``asyncio.CancelledError``; the caller maps them to its own closed failure.
    """

    loop = asyncio.get_running_loop()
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
    async with AsyncExitStack() as cleanup:
        try:
            async with asyncio.timeout_at(work_deadline):
                client = await cleanup.enter_async_context(client_context(deadline, work_deadline))
                remaining = work_deadline - loop.time()
                if remaining <= 0:
                    raise QwenClientError(
                        "deadline_exceeded",
                        "No planner deadline remains for the Qwen request.",
                    )
                return await client.request_inline_completion(
                    system_text=system_text,
                    user_text=user_text,
                    images=attachments,
                    owner_run_id=owner_run_id,
                    stage=stage,
                    response_schema=response_schema,
                    timeout_seconds=min(request_timeout_seconds, remaining),
                )
        except TimeoutError as error:
            raise QwenClientError(
                "deadline_exceeded",
                "The Qwen planner work deadline expired.",
            ) from error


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
        try:
            raw = await run_qwen_inline_completion(
                self._client_context,
                system_text=prompt.system_text,
                user_text=prompt.user_text,
                response_schema=prompt.response_schema,
                image=image,
                owner_run_id=invocation.request_id,
                stage=f"requirement_{attempt.value}",
                deadline=deadline,
                work_deadline=work_deadline,
                request_timeout_seconds=self._request_timeout_seconds,
            )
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

    async def check_order(
        self,
        *,
        request_id: str,
        allow_cloud: bool,
        attempt: str,
        prompt: RenderedOrderCheck,
        deadline: float,
        work_deadline: float,
    ) -> PlannerProviderCompletion:
        """The fold order check (T-FOLD-RISKS): one text-only call on the planner's own model.

        A local model has no cloud boundary and no per-attempt call id, so ``allow_cloud`` and
        ``attempt`` are part of the shared protocol only.
        """

        if prompt.stage != ORDER_CHECK_STAGE or work_deadline > deadline:
            raise ValueError("Qwen order check request is invalid")
        try:
            raw = await run_qwen_inline_completion(
                self._client_context,
                system_text=prompt.system_text,
                user_text=prompt.user_text,
                response_schema=prompt.response_schema,
                image=None,
                owner_run_id=request_id,
                stage="requirement_fold_order_check",
                deadline=deadline,
                work_deadline=work_deadline,
                request_timeout_seconds=self._request_timeout_seconds,
            )
        except asyncio.CancelledError:
            raise
        except TimeoutError as error:
            raise PlannerProviderError(PlannerAttemptOutcome.DEADLINE_EXCEEDED) from error
        except QwenClientError as error:
            raise planner_provider_error_from_qwen(error) from error
        except QwenServiceError:
            raise PlannerProviderError(PlannerAttemptOutcome.PROVIDER_FAILURE) from None
        return PlannerProviderCompletion(
            provider_id=self.descriptor.provider_id,
            model_id=self.descriptor.model_id,
            content=raw.content,
            sha256=raw.sha256,
        )


# The client codes that are a response failure; hoisted from the function with the same members.
_RESPONSE_FAILURE_CLIENT_CODES: Final = frozenset(
    {
        "invalid_completion",
        "truncated_response",
        "unsupported_finish_state",
        "response_too_large",
        "model_mismatch",
        "service_unavailable",
    }
)
# Protocol-bound drift set (T93 4E): the codes of ``qwen_client.QWEN_CLIENT_FAILURE_CODES`` that
# fall to ``PROVIDER_FAILURE`` on purpose (``deadline_exceeded`` has its own branch). A test
# requires every exported code to be a response-failure code, ``deadline_exceeded`` or listed
# here; a new client code fails it until someone decides which.
_CLIENT_CODES_AS_PROVIDER_FAILURE: Final = frozenset(
    {
        "evidence_write_failed",
        "image_budget_exceeded",
        "image_hash_mismatch",
        "image_manifest_mismatch",
        "image_read_failed",
        "image_transfer_multiframe",
        "image_transfer_oversized",
        "image_transfer_total_unfittable",
        "image_transfer_undecodable",
        "image_transfer_unfittable",
        "image_transfer_unsupported_mode",
        "invalid_image_path",
        "invalid_json_structure",
        "invalid_repair_response",
        "repair_prompt_failed",
        "repair_validation_failed",
        "request_budget_mismatch",
        "response_schema_required",
        "response_validation_failed",
        "runtime_response_mismatch",
        "unexpected_reasoning_output",
        "unrepairable_response",
        "unsupported_image",
    }
)


def _map_qwen_failure(code: str) -> PlannerAttemptOutcome:
    if code == "deadline_exceeded":
        return PlannerAttemptOutcome.DEADLINE_EXCEEDED
    if code in _RESPONSE_FAILURE_CLIENT_CODES:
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


def planner_provider_error_from_qwen(error: QwenClientError) -> PlannerProviderError:
    """The closed planner failure of a Qwen client error (shared with the merged transport)."""

    response_sha256 = None
    if error.raw_responses:
        candidate = error.raw_responses[-1]
        response_sha256 = getattr(candidate, "sha256", None)
    outcome = _map_qwen_failure(error.code)
    return PlannerProviderError(
        outcome,
        response_sha256=response_sha256,
        qwen_failure_code=_redacted_failure_code(error.code, outcome),
    )
