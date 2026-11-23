"""Decision 526: the Gemini edit planner, a primary route of the merged VLM step.

The merged call goes to Gemini first and only: no local attempt before it and no fallback after
it, exactly like the Haiku arm (decision 412). The route sends one rendered request through
``GeminiVlmProvider`` for the stage ``edit_planner``: the call is reserved in the profile's
``gemini_vlm`` window before dispatch (the same window the edit verifier books in), a repair is a
distinct call with its own reservation, and a job outside the pinned manifest is refused before
the ledger is touched. The service keeps the parse and plan binding of every reply; this module
only turns the provider's outcomes into the closed ``gemini_*`` labels of
``MergedEscalationError`` and names the answering model only when the reply proved it.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final

from image_correction.gemini_vlm_provider import (
    GEMINI_VLM_RUNTIME_REVISION,
    GeminiVlmProvider,
)
from image_correction.gemini_vlm_settings import GEMINI_EDIT_PLANNER_STAGE
from image_correction.merged_concept_evidence import EscalationTrigger
from image_correction.merged_vlm_equivalence import CANDIDATE_STAGE, EQUIVALENCE_STAGE
from image_correction.merged_vlm_service import (
    MergedCheckContext,
    MergedEscalationError,
    MergedTransportReply,
)
from image_correction.requirement_ledger import PlannerAttemptOutcome, PlannerEscalationFailureCode
from image_correction.requirement_planner import (
    PlannerDeploymentMode,
    PlannerImage,
    PlannerProviderDescriptor,
    PlannerProviderError,
    PlannerProviderKind,
)
from image_correction.route_a_reply_capture import ReplyCapture
from image_correction.secrets import SecretLoadError
from image_correction.vlm_provider_ids import PROVIDER_GEMINI
from image_correction.vlm_providers import ProviderImage, ProviderRequest, ProviderSetupError

# Protocol-bound: the stage the planner books under and its ledger call-id prefix (a repair is a
# distinct call, so its id carries one more part).
EDIT_PLANNER_STAGE: Final = GEMINI_EDIT_PLANNER_STAGE
EDIT_PLANNER_CALL_PREFIX: Final = "gemini-edit-merged"
# Protocol-bound: a reply that does not prove the answering model is never accepted.
_UNVERIFIED_MODEL: Final = "unverified-response-model"
# Protocol-bound closed failure labels of the Gemini side (``MergedEscalationError.code``).
GEMINI_BUDGET_EXHAUSTED: Final = "gemini_budget_exhausted"
GEMINI_USD_BUDGET_EXHAUSTED: Final = "gemini_usd_budget_exhausted"
GEMINI_ARM_WINDOW_EXHAUSTED: Final = "gemini_arm_window_exhausted"
GEMINI_DEADLINE_EXCEEDED: Final = "gemini_deadline_exceeded"
GEMINI_SETUP_REFUSED: Final = "gemini_setup_refused"
_BUDGET_CODES: Final = {
    PlannerEscalationFailureCode.BUDGET_EXHAUSTED: GEMINI_BUDGET_EXHAUSTED,
    PlannerEscalationFailureCode.USD_BUDGET_EXHAUSTED: GEMINI_USD_BUDGET_EXHAUSTED,
    PlannerEscalationFailureCode.ARM_WINDOW_EXHAUSTED: GEMINI_ARM_WINDOW_EXHAUSTED,
}


def gemini_merged_descriptor(model_id: str) -> PlannerProviderDescriptor:
    """The identity a Gemini-authored merged reply carries (provider, model, SDK revision)."""

    return PlannerProviderDescriptor(
        provider_id=PROVIDER_GEMINI,
        provider_kind=PlannerProviderKind.GEMINI,
        model_id=model_id,
        runtime_revision=GEMINI_VLM_RUNTIME_REVISION,
        deployment_mode=PlannerDeploymentMode.CLOUD_HOSTED,
        production_eligible=True,
        structured_repair=True,
        cloud_first=True,
        local_runtime=False,
        credential_ref="gemini-api-key",
    )


def _accept_any(payload: Mapping[str, Any]) -> None:
    """The merged service parses and binds its own reply; the provider only reads JSON."""

    return None


class GeminiMergedPrimary:
    """The merged VLM role's ``MergedPrimaryRoute`` over the Gemini edit-planner stage.

    ``repair_attempts`` is 0 or 1 and comes from the composition; with 0 a repair is refused
    before the ledger (a setup refusal, nothing counted), with 1 the repair reserves its own call.
    """

    primary = True
    # The primary route has no trigger and makes no local call, so nothing "failed first".
    per_request = False

    def __init__(
        self,
        provider: GeminiVlmProvider,
        *,
        repair_attempts: int,
        followup_stages: Mapping[str, int | None] | None = None,
        max_check_input_bytes: int | None = None,
    ) -> None:
        if not isinstance(provider, GeminiVlmProvider):
            raise ValueError("the Gemini merged route needs a Gemini provider")
        if type(repair_attempts) is not int or repair_attempts not in {0, 1}:
            raise ValueError("the Gemini merged route repairs 0 or 1 times")
        self._provider = provider
        self._repair_attempts = repair_attempts
        self._followup_stages = dict(followup_stages or {})
        self._max_check_input_bytes = max_check_input_bytes
        self.descriptor = gemini_merged_descriptor(provider.model_id)

    @property
    def repair_attempts(self) -> int:
        return self._repair_attempts

    async def window_route(self, job_id: str) -> bool:
        return False

    async def record_local(self, job_id: str, *, failed: bool) -> None:
        return None

    def admits(self, *, mode: str, original_sha256: str) -> bool:
        """Whether the job is on the pinned manifest; binds the admitted digest to this task.

        The service calls this and ``complete`` from the same coroutine, so the provider's
        per-task binding is set where it is read. A refused job (or another mode) drops the
        previous binding, so a digest never rides over to the next job.
        """

        if type(mode) is not str or mode != self._provider.job_mode:
            self._provider.admission_refusal(allow_cloud=False, original_prompt_sha256="")
            return False
        return (
            self._provider.admission_refusal(
                allow_cloud=True, original_prompt_sha256=original_sha256
            )
            is None
        )

    async def check_capacity(self, context: MergedCheckContext, calls: int) -> bool:
        assert context.escalation_job_id is not None
        if self._max_check_input_bytes is None:
            return False
        return await self._provider.rewrite_check_fits(
            context.escalation_job_id, calls, self._followup_stages, self._max_check_input_bytes
        )

    async def complete_text(
        self,
        *,
        system_text: str,
        user_text: str,
        response_schema: Mapping[str, object],
        prompt_revision: str,
        job_id: str,
        owner_run_id: str,
        trigger: EscalationTrigger,
        stage: str,
        deadline: float,
    ) -> MergedTransportReply:
        if stage not in {CANDIDATE_STAGE, EQUIVALENCE_STAGE}:
            raise MergedEscalationError(
                GEMINI_SETUP_REFUSED, PlannerAttemptOutcome.PROVIDER_FAILURE, sent=False
            )
        return await self.complete(
            system_text=system_text,
            user_text=user_text,
            response_schema=response_schema,
            image=None,
            prompt_revision=prompt_revision,
            job_id=job_id,
            owner_run_id=owner_run_id,
            trigger=trigger,
            repair=False,
            deadline=deadline,
            purpose=stage,
        )

    async def complete(
        self,
        *,
        system_text: str,
        user_text: str,
        response_schema: Mapping[str, object],
        image: PlannerImage | None,
        prompt_revision: str,
        job_id: str,
        owner_run_id: str,
        trigger: EscalationTrigger,
        repair: bool,
        deadline: float,
        purpose: str | None = None,
    ) -> MergedTransportReply:
        """One Gemini call (or its repair); every failure is a ``MergedEscalationError``."""

        if (repair and self._repair_attempts < 1) or (
            purpose is not None and (repair or image is not None)
        ):
            raise MergedEscalationError(
                GEMINI_SETUP_REFUSED, PlannerAttemptOutcome.PROVIDER_FAILURE, sent=False
            )
        seen = ReplyCapture()
        try:
            keyword = "\x00".join((owner_run_id, trigger, *(("repair",) if repair else ())))
            if purpose is not None:
                keyword = "\x00".join((keyword, purpose))
            request = ProviderRequest(
                call_id=await self._provider.call_id(job_id, keyword),
                prompt_revision=prompt_revision,
                system_text=system_text,
                user_text=user_text,
                schema=response_schema,
                images=() if image is None else (_provider_image(image),),
            )
            if purpose is not None and (
                self._max_check_input_bytes is None
                or self._provider.usd_call(request).input_tokens_upper > self._max_check_input_bytes
            ):
                raise MergedEscalationError(
                    GEMINI_SETUP_REFUSED, PlannerAttemptOutcome.PROVIDER_FAILURE, sent=False
                )
            reply = await self._provider.complete(
                request,
                _accept_any,
                job_id=job_id,
                deadline=deadline,
                role_cap=None,
                seen=seen,
            )
        except PlannerProviderError as error:
            budget = (
                None
                if error.escalation_failure_code is None
                else _BUDGET_CODES.get(error.escalation_failure_code)
            )
            if budget is not None:
                # The ledger refused before reserving: no call was made.
                raise MergedEscalationError(
                    budget,
                    error.outcome,
                    sent=False,
                    escalation_failure_code=error.escalation_failure_code,
                ) from None
            raise MergedEscalationError(
                f"gemini_{error.outcome.value}",
                error.outcome,
                sent=seen.sent if purpose is not None else True,
                response_sha256=error.response_sha256,
                escalation_failure_code=error.escalation_failure_code,
            ) from None
        except (ProviderSetupError, SecretLoadError):
            raise MergedEscalationError(
                GEMINI_SETUP_REFUSED, PlannerAttemptOutcome.PROVIDER_FAILURE, sent=False
            ) from None
        except TimeoutError:
            raise MergedEscalationError(
                GEMINI_DEADLINE_EXCEEDED, PlannerAttemptOutcome.DEADLINE_EXCEEDED, sent=seen.sent
            ) from None
        return MergedTransportReply(
            content=reply.content,
            sha256=reply.sha256,
            model_id=self.descriptor.model_id if reply.identity_verified else _UNVERIFIED_MODEL,
            call_id=request.call_id,
        )


def _provider_image(image: PlannerImage) -> ProviderImage:
    return ProviderImage(image.label, image.media_type, image.data)


__all__ = [
    "EDIT_PLANNER_CALL_PREFIX",
    "EDIT_PLANNER_STAGE",
    "GEMINI_ARM_WINDOW_EXHAUSTED",
    "GEMINI_BUDGET_EXHAUSTED",
    "GEMINI_DEADLINE_EXCEEDED",
    "GEMINI_SETUP_REFUSED",
    "GEMINI_USD_BUDGET_EXHAUSTED",
    "GeminiMergedPrimary",
    "gemini_merged_descriptor",
]
