"""Decision 236 for the merged VLM role: the Claude route of ``MergedVlmService``.

The service owns when to ask and trusts a reply exactly like a local one (``parse_merged_reply``
and ``bind_merged_plan`` stay the authority). This module only sends one rendered request through
the shared escalation controller, so admission, budgets and the ledger are the controller's, and
turns every failure into a ``MergedEscalationError`` with a closed ``claude_*`` code. No failure
text, credential or reply content is kept.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from functools import partial

from image_correction.claude_call_ledger import ClaudeBudgetExhaustedError, ClaudeLedgerError
from image_correction.claude_capabilities import ClaudeSetupError
from image_correction.claude_client import ClaudeImage, ClaudeStageRequest
from image_correction.claude_escalation import ClaudeEscalationController, escalation_call_id
from image_correction.claude_requirement_provider import claude_planner_descriptor
from image_correction.claude_settings import ClaudeCallRole
from image_correction.merged_concept_evidence import EscalationTrigger
from image_correction.merged_vlm_equivalence import CANDIDATE_STAGE, EQUIVALENCE_STAGE
from image_correction.merged_vlm_service import (
    CLAUDE_ARM_WINDOW_EXHAUSTED,
    CLAUDE_BUDGET_EXHAUSTED,
    CLAUDE_DEADLINE_EXCEEDED,
    CLAUDE_LEDGER_REFUSED,
    CLAUDE_SETUP_REFUSED,
    CLAUDE_USD_BUDGET_EXHAUSTED,
    MergedCheckContext,
    MergedEscalationError,
    MergedTransportReply,
)
from image_correction.requirement_ledger import PlannerAttemptOutcome, PlannerEscalationFailureCode
from image_correction.requirement_planner import PlannerImage, PlannerProviderError
from image_correction.resources import run_non_abandonable_thread
from image_correction.secrets import SecretLoadError

# Protocol-bound: the ledger call-id prefix of the merged role (a repair is a distinct call).
_CALL_PREFIX = "claude-escalation-merged"
# Protocol-bound: a reply that names another model than the one billed is never accepted.
_UNVERIFIED_MODEL = "unverified-response-model"
_BUDGET_CODES = {
    PlannerEscalationFailureCode.BUDGET_EXHAUSTED: CLAUDE_BUDGET_EXHAUSTED,
    PlannerEscalationFailureCode.USD_BUDGET_EXHAUSTED: CLAUDE_USD_BUDGET_EXHAUSTED,
    PlannerEscalationFailureCode.ARM_WINDOW_EXHAUSTED: CLAUDE_ARM_WINDOW_EXHAUSTED,
}

ClaudeCheckFollowups = Callable[
    [str, int | None, Callable[[ClaudeCallRole], int]], tuple[int | None, int | None]
]
ClaudeRoleFollowups = Callable[
    [str, int | None], tuple[dict[ClaudeCallRole, int] | None, int | None]
]


class ClaudeMergedEscalation:
    """The merged VLM role's ``MergedEscalationRoute`` over the shared escalation controller.

    ``_ROLE`` and ``_PREFIX`` are the only things the primary arm route
    (``claude_merged_primary``) changes: the role it is admitted under and its ledger call ids.
    """

    _ROLE: ClaudeCallRole = "merged_vlm"
    _PREFIX = _CALL_PREFIX
    # The fallback route asks Claude after (or instead of) the local call; the primary arm never
    # makes a local call (decision 412).
    primary = False

    def __init__(
        self,
        controller: ClaudeEscalationController,
        *,
        check_followups: ClaudeCheckFollowups | None = None,
        role_followups: ClaudeRoleFollowups | None = None,
    ) -> None:
        if not controller.allows(self._ROLE):
            raise ClaudeSetupError("Claude merged VLM escalation is not enabled by the profile")
        self._controller = controller
        self.descriptor = claude_planner_descriptor(controller.model_id)
        self._check_followups = check_followups
        self._role_followups = role_followups

    @property
    def per_request(self) -> bool:
        return self._controller.per_request(self._ROLE)

    @property
    def repair_attempts(self) -> int:
        return self._controller.repair_attempts(self._ROLE)

    async def window_route(self, job_id: str) -> bool:
        return await self._controller.window_route(job_id, self._ROLE) is not None

    async def record_local(self, job_id: str, *, failed: bool) -> None:
        await self._controller.record_local(job_id, self._ROLE, failed=failed)

    async def check_capacity(self, context: MergedCheckContext, calls: int) -> bool:
        try:
            return await run_non_abandonable_thread(self._check_capacity, context, calls)
        except ClaudeBudgetExhaustedError:
            return False
        except ClaudeSetupError:
            raise MergedEscalationError(
                CLAUDE_SETUP_REFUSED, PlannerAttemptOutcome.PROVIDER_FAILURE, sent=False
            ) from None
        except ClaudeLedgerError:
            raise MergedEscalationError(
                CLAUDE_LEDGER_REFUSED, PlannerAttemptOutcome.PROVIDER_FAILURE, sent=False
            ) from None

    def _check_capacity(self, context: MergedCheckContext, calls: int) -> bool:
        assert context.escalation_job_id is not None
        controller = self._controller
        settings = controller.client.settings
        budget = settings.escalation.budget
        if settings.ledger.reader_window is not None and self._role_followups is not None:
            roles, count = self._role_followups(context.mode, context.generation_candidates)
            return (
                roles is not None
                and count is not None
                and controller.ledger.rewrite_check_fits(
                    budget,
                    context.escalation_job_id,
                    None,
                    controller.client.max_priced_call(),
                    calls,
                    count_attempts=count,
                    named_followups=roles,
                )
            )
        followup, count_attempts = (
            (0, 0)
            if self._check_followups is None
            else self._check_followups(
                context.mode,
                context.generation_candidates,
                partial(controller.ledger.escalation_role_calls, context.escalation_job_id),
            )
        )
        if followup is None or count_attempts is None:
            return False
        needed = calls + followup
        arm = controller.arm_admission() if self.primary else None
        return controller.ledger.rewrite_check_fits(
            budget,
            context.escalation_job_id,
            arm,
            controller.client.max_priced_call(),
            needed,
            count_attempts=count_attempts,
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
                CLAUDE_SETUP_REFUSED, PlannerAttemptOutcome.PROVIDER_FAILURE, sent=False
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
        """One Claude call; the job's caps cover every merged call in it (the id names the call)."""

        if (repair and self._controller.repair_attempts(self._ROLE) < 1) or (
            purpose is not None and (repair or image is not None)
        ):
            raise MergedEscalationError(
                CLAUDE_SETUP_REFUSED, PlannerAttemptOutcome.PROVIDER_FAILURE, sent=False
            )
        try:
            parts = (job_id, owner_run_id, trigger, *(("repair",) if repair else ()))
            if purpose is not None:
                parts = (*parts, purpose)
            request = ClaudeStageRequest(
                role=self._ROLE,
                call_id=await self._controller.resumed_call_id(
                    escalation_call_id(self._PREFIX, *parts)
                ),
                prompt_revision=prompt_revision,
                system_text=system_text,
                user_text=user_text,
                schema=response_schema,
                images=() if image is None else (_claude_image(image),),
            )
            completed = await self._controller.complete(
                request, dict, job_id=job_id, trigger=trigger, deadline=deadline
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
                f"claude_{error.outcome.value}",
                error.outcome,
                sent=error.request_sent if purpose is not None else True,
                response_sha256=error.response_sha256,
                escalation_failure_code=error.escalation_failure_code,
            ) from None
        except (ClaudeSetupError, SecretLoadError):
            raise MergedEscalationError(
                CLAUDE_SETUP_REFUSED, PlannerAttemptOutcome.PROVIDER_FAILURE, sent=False
            ) from None
        except ClaudeLedgerError:
            # A ledger failure may follow a reservation, so it counts as a call (never undercounts).
            raise MergedEscalationError(
                CLAUDE_LEDGER_REFUSED, PlannerAttemptOutcome.PROVIDER_FAILURE, sent=purpose is None
            ) from None
        except TimeoutError:
            raise MergedEscalationError(
                CLAUDE_DEADLINE_EXCEEDED, PlannerAttemptOutcome.DEADLINE_EXCEEDED, sent=True
            ) from None
        verified = completed.receipt.get("response_identity_verified") is True
        return MergedTransportReply(
            content=completed.content,
            sha256=completed.sha256,
            model_id=self.descriptor.model_id if verified else _UNVERIFIED_MODEL,
            call_id=request.call_id,
        )


def _claude_image(image: PlannerImage) -> ClaudeImage:
    return ClaudeImage(
        image.label,
        image.image_id,
        image.media_type,
        image.width,
        image.height,
        image.sha256,
        image.data,
    )


__all__ = ["ClaudeMergedEscalation"]
