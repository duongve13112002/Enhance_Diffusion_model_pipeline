"""Claude planner adapter; every call already passes through the sibling ledger."""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from functools import partial
from typing import Any, Literal

from image_correction.claude_call_ledger import ClaudeLedgerError, ClaudeNamedEditSlotReservedError
from image_correction.claude_capabilities import (
    NAMED_EDIT_SLOT_RESERVED,
    ClaudePreDispatchError,
    ClaudeSetupError,
)
from image_correction.claude_client import ClaudeImage, ClaudeStageClient, ClaudeStageRequest
from image_correction.claude_escalation import ClaudeEscalationController, escalation_call_id
from image_correction.claude_settings import (
    CLAUDE_PROVIDER_ID,
    CLAUDE_RUNTIME_REVISION,
    ClaudeFallbackTrigger,
)
from image_correction.fold_order_check import ORDER_CHECK_STAGE, RenderedOrderCheck
from image_correction.requirement_ledger import (
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    decode_planner_reply,
    planner_payload_version,
)
from image_correction.requirement_planner import (
    PlannerDeploymentMode,
    PlannerProviderCompletion,
    PlannerProviderDescriptor,
    PlannerProviderError,
    PlannerProviderKind,
    RenderedPlannerPrompt,
    RequirementPlanningInvocation,
    provider_failure_detail,
    require_prompt_source_image,
)
from image_correction.secrets import SecretLoadError


def planner_call_id_prefix(request_id: str) -> str:
    """Every Claude planner call id of one request starts with this (the attempt follows it)."""

    return f"claude-planner:{hashlib.sha256(request_id.encode()).hexdigest()}:"


def claude_planner_descriptor(model_id: str) -> PlannerProviderDescriptor:
    return PlannerProviderDescriptor(
        provider_id=CLAUDE_PROVIDER_ID,
        provider_kind=PlannerProviderKind.CLAUDE,
        model_id=model_id,
        runtime_revision=CLAUDE_RUNTIME_REVISION,
        deployment_mode=PlannerDeploymentMode.CLOUD_HOSTED,
        production_eligible=True,
        # A Claude primary keeps its first reply for one repair and stands first whatever the
        # request's cloud permission (its attempts are budgeted by the Claude ledger).
        structured_repair=True,
        cloud_first=False,
        local_runtime=False,
        credential_ref="claude-api-key",
    )


class ClaudeRequirementPlannerProvider:
    # Names a further normal call of one request apart (``RenderedPlannerPrompt.fresh_ordinal``);
    # the service reads it before it accepts ``primary_fresh_attempts``.
    fresh_attempts = True

    def __init__(self, client: ClaudeStageClient) -> None:
        self._client = client
        self.descriptor = claude_planner_descriptor(client.settings.model_id)

    async def complete(
        self,
        *,
        invocation: RequirementPlanningInvocation,
        prompt: RenderedPlannerPrompt,
        attempt: PlannerAttemptKind,
        deadline: float | None = None,
        work_deadline: float | None = None,
    ) -> PlannerProviderCompletion:
        from image_correction.claude_runtime import NamedEditStageClient
        from image_correction.named_edit_verification import current_edit_source

        if isinstance(self._client, NamedEditStageClient):
            source = current_edit_source()
            if (
                source is None
                or invocation.escalation_job_id != source.owner
                or invocation.original_prompt.sha256 != source.job.prompt_sha256
                or invocation.source_image is None
                or invocation.source_image.sha256 != source.job.source_sha256
                or invocation.enhanced_prompt is not None
                or not invocation.edit_instruction
            ):
                raise PlannerProviderError(
                    PlannerAttemptOutcome.PROVIDER_FAILURE,
                    request_sent=False,
                    pre_dispatch=ClaudePreDispatchError(
                        "request_admission", "named_edit_binding_refused"
                    ),
                )
        switch = self._client.settings.roles.planner_primary
        permitted = (
            {
                PlannerAttemptKind.NORMAL,
                *((PlannerAttemptKind.REPAIR,) if switch.repair_attempts >= 1 else ()),
                # A named-edit slot has no name for a further normal call: never offered there.
                *(
                    (PlannerAttemptKind.FRESH,)
                    if switch.max_fresh_attempts_after_unusable_reply >= 1
                    and not isinstance(self._client, NamedEditStageClient)
                    else ()
                ),
            }
            if switch.enabled
            else {PlannerAttemptKind.FALLBACK}
        )
        if not invocation.allow_cloud or attempt not in permitted:
            raise PlannerProviderError(
                PlannerAttemptOutcome.PROVIDER_FAILURE,
                request_sent=False,
                pre_dispatch=ClaudePreDispatchError("request_admission", "named_edit_call_refused")
                if isinstance(self._client, NamedEditStageClient)
                else None,
            )
        request = ClaudeStageRequest(
            role="planner",
            call_id=(
                f"{planner_call_id_prefix(invocation.request_id)}"
                f"{attempt.value}{prompt.fresh_ordinal if prompt.fresh_ordinal else ''}"
            ),
            prompt_revision=prompt.prompt_revision,
            system_text=prompt.system_text,
            user_text=prompt.user_text,
            schema=prompt.response_schema,
            images=_source_images(invocation, prompt),
            attempt="repair" if attempt is PlannerAttemptKind.REPAIR else "first",
            planner_payload_version=planner_payload_version(prompt.wire_revision),
        )
        try:
            completion = await self._client.complete(
                request,
                partial(decode_planner_reply, wire_revision=prompt.wire_revision),
                deadline=work_deadline or deadline,
            )
        except (ClaudeSetupError, ClaudeLedgerError, SecretLoadError) as error:
            # The class name tells a refused reservation (a call id already in the ledger, no
            # request sent) from a transport failure; no text of the error is kept.
            refusal = error if isinstance(error, ClaudePreDispatchError) else None
            if isinstance(error, ClaudeNamedEditSlotReservedError):
                refusal = ClaudePreDispatchError(
                    "ledger_reservation", NAMED_EDIT_SLOT_RESERVED, error
                )
            elif isinstance(error, SecretLoadError):
                refusal = ClaudePreDispatchError("client_setup", "claude_setup_refused", error)
            raise PlannerProviderError(
                PlannerAttemptOutcome.PROVIDER_FAILURE,
                provider_detail=provider_failure_detail(error),
                request_sent=refusal is None
                and not isinstance(error, (ClaudeSetupError, SecretLoadError)),
                pre_dispatch=refusal,
            ) from None
        return PlannerProviderCompletion(
            provider_id=self.descriptor.provider_id,
            model_id=self.descriptor.model_id,
            content=completion.content,
            sha256=completion.sha256,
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
        """The fold order check (T-FOLD-RISKS): one text-only Claude call, counted in the ledger.

        It passes through the same client, admission and call ledger as the planner call, under
        the ``planner`` role with its own prompt revision and call id, so the arm's window counts
        it. Only a primary planner serves it: a fallback or escalation planner has its own caps.
        """

        if (
            not allow_cloud
            or not self._client.settings.roles.planner_primary.enabled
            or prompt.stage != ORDER_CHECK_STAGE
        ):
            raise PlannerProviderError(PlannerAttemptOutcome.PROVIDER_FAILURE)
        request = ClaudeStageRequest(
            role="planner",
            call_id=f"{planner_call_id_prefix(request_id)}fold-order-{attempt}",
            prompt_revision=prompt.prompt_revision,
            system_text=prompt.system_text,
            user_text=prompt.user_text,
            schema=prompt.response_schema,
            images=(),
            attempt="first",
        )
        try:
            completion = await self._client.complete(
                request, _reply_object, deadline=work_deadline or deadline
            )
        except (ClaudeSetupError, ClaudeLedgerError, SecretLoadError) as error:
            raise PlannerProviderError(
                PlannerAttemptOutcome.PROVIDER_FAILURE,
                provider_detail=provider_failure_detail(error),
                request_sent=not isinstance(error, (ClaudeSetupError, SecretLoadError)),
            ) from None
        return PlannerProviderCompletion(
            provider_id=self.descriptor.provider_id,
            model_id=self.descriptor.model_id,
            content=completion.content,
            sha256=completion.sha256,
        )


def _reply_object(payload: Mapping[str, Any]) -> dict[str, object]:
    """The checker reply is parsed strictly by ``fold_order_check``; the client needs an object."""

    return dict(payload)


def _source_images(
    invocation: RequirementPlanningInvocation, prompt: RenderedPlannerPrompt
) -> tuple[ClaudeImage, ...]:
    source = require_prompt_source_image(invocation, prompt)
    if source is None:
        return ()
    return (
        ClaudeImage(
            "SOURCE",
            source.image_id,
            source.media_type,
            source.width,
            source.height,
            source.sha256,
            source.data,
        ),
    )


class ClaudeEscalationPlannerProvider:
    """FALLBACK Claude planner (plus one REPAIR when allowed) bound to one trigger label."""

    def __init__(
        self, controller: ClaudeEscalationController, trigger: ClaudeFallbackTrigger
    ) -> None:
        self._controller = controller
        self._trigger = trigger
        self.descriptor = claude_planner_descriptor(controller.model_id)

    async def complete(
        self,
        *,
        invocation: RequirementPlanningInvocation,
        prompt: RenderedPlannerPrompt,
        attempt: PlannerAttemptKind,
        deadline: float | None = None,
        work_deadline: float | None = None,
    ) -> PlannerProviderCompletion:
        job_id = invocation.escalation_job_id
        repair = attempt is PlannerAttemptKind.REPAIR
        if (
            not invocation.allow_cloud
            or job_id is None
            or not (
                attempt is PlannerAttemptKind.FALLBACK
                or (repair and self._controller.repair_attempts("planner") >= 1)
            )
        ):
            raise PlannerProviderError(PlannerAttemptOutcome.PROVIDER_FAILURE)
        # The job's caps cover every planner request in it (F4): the call id names the
        # request, the reservation names the shared job. A repair is its own ledger call;
        # the fallback id keeps its historical shape.
        parts = (job_id, invocation.request_id, self._trigger)
        request = ClaudeStageRequest(
            role="planner",
            call_id=await self._controller.resumed_call_id(
                escalation_call_id(
                    "claude-escalation-planner", *parts, *((attempt.value,) if repair else ())
                )
            ),
            prompt_revision=prompt.prompt_revision,
            system_text=prompt.system_text,
            user_text=prompt.user_text,
            schema=prompt.response_schema,
            images=_source_images(invocation, prompt),
            attempt="repair" if repair else "first",
            planner_payload_version=planner_payload_version(prompt.wire_revision),
        )
        try:
            completion = await self._controller.complete(
                request,
                partial(decode_planner_reply, wire_revision=prompt.wire_revision),
                job_id=job_id,
                trigger=self._trigger,
                deadline=work_deadline or deadline,
            )
        except (ClaudeSetupError, ClaudeLedgerError, SecretLoadError) as error:
            raise PlannerProviderError(
                PlannerAttemptOutcome.PROVIDER_FAILURE,
                provider_detail=provider_failure_detail(error),
            ) from None
        return PlannerProviderCompletion(
            provider_id=self.descriptor.provider_id,
            model_id=self.descriptor.model_id,
            content=completion.content,
            sha256=completion.sha256,
        )


class ClaudePlannerEscalation:
    """The planner's ``PlannerEscalation`` hook over the shared controller."""

    def __init__(self, controller: ClaudeEscalationController) -> None:
        if not controller.allows("planner"):
            raise ClaudeSetupError("Claude planner escalation is not enabled by the profile")
        self._controller = controller

    @property
    def per_request(self) -> bool:
        return self._controller.per_request("planner")

    @property
    def repair_attempts(self) -> int:
        return self._controller.repair_attempts("planner")

    async def window_route(self, job_id: str) -> Literal["failure_rate_window"] | None:
        trigger = await self._controller.window_route(job_id, "planner")
        return "failure_rate_window" if trigger == "failure_rate_window" else None

    async def record_local(self, job_id: str, *, failed: bool) -> None:
        await self._controller.record_local(job_id, "planner", failed=failed)

    def provider(self, trigger: ClaudeFallbackTrigger) -> ClaudeEscalationPlannerProvider:
        return ClaudeEscalationPlannerProvider(self._controller, trigger)
