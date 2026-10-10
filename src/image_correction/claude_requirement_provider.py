"""Claude planner adapter; every call already passes through the sibling ledger."""

from __future__ import annotations

import hashlib

from image_correction.claude_call_ledger import ClaudeLedgerError
from image_correction.claude_capabilities import ClaudeSetupError
from image_correction.claude_client import ClaudeImage, ClaudeStageClient, ClaudeStageRequest
from image_correction.claude_settings import CLAUDE_PROVIDER_ID, CLAUDE_RUNTIME_REVISION
from image_correction.requirement_ledger import (
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    RequirementPlannerPayload,
)
from image_correction.requirement_planner import (
    PlannerDeploymentMode,
    PlannerProviderCompletion,
    PlannerProviderDescriptor,
    PlannerProviderError,
    PlannerProviderKind,
    RenderedPlannerPrompt,
    RequirementPlanningInvocation,
    require_prompt_source_image,
)
from image_correction.secrets import SecretLoadError


def claude_planner_descriptor(model_id: str) -> PlannerProviderDescriptor:
    return PlannerProviderDescriptor(
        provider_id=CLAUDE_PROVIDER_ID,
        provider_kind=PlannerProviderKind.CLAUDE,
        model_id=model_id,
        runtime_revision=CLAUDE_RUNTIME_REVISION,
        deployment_mode=PlannerDeploymentMode.CLOUD_HOSTED,
        production_eligible=True,
        credential_ref="claude-api-key",
    )


class ClaudeRequirementPlannerProvider:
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
        primary = self._client.settings.roles.planner_primary.enabled
        permitted = PlannerAttemptKind.NORMAL if primary else PlannerAttemptKind.FALLBACK
        if not invocation.allow_cloud or attempt is not permitted:
            raise PlannerProviderError(PlannerAttemptOutcome.PROVIDER_FAILURE)
        images: tuple[ClaudeImage, ...] = ()
        source = require_prompt_source_image(invocation, prompt)
        if source is not None:
            images = (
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
        request_identity = hashlib.sha256(invocation.request_id.encode()).hexdigest()
        request = ClaudeStageRequest(
            role="planner",
            call_id=f"claude-planner:{request_identity}:{attempt.value}",
            prompt_revision=prompt.prompt_revision,
            system_text=prompt.system_text,
            user_text=prompt.user_text,
            schema=prompt.response_schema,
            images=images,
        )
        try:
            completion = await self._client.complete(
                request,
                RequirementPlannerPayload.model_validate,
                deadline=work_deadline or deadline,
            )
        except (ClaudeSetupError, ClaudeLedgerError, SecretLoadError):
            raise PlannerProviderError(PlannerAttemptOutcome.PROVIDER_FAILURE) from None
        return PlannerProviderCompletion(
            provider_id=self.descriptor.provider_id,
            model_id=self.descriptor.model_id,
            content=completion.content,
            sha256=completion.sha256,
        )
