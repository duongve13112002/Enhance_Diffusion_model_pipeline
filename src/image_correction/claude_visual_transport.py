"""Claude visual transport, with explicit cloud provenance and owned cancellation."""

from __future__ import annotations

import asyncio
import hashlib
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from threading import Lock
from typing import TYPE_CHECKING, Any, Final, Literal, cast

from image_correction.call_limits import remaining
from image_correction.claude_call_ledger import ClaudeBudgetExhaustedError
from image_correction.claude_capabilities import WINDOW_EXHAUSTED_CODE, ClaudeWindowRefusedError
from image_correction.claude_client import (
    ClaudeImage,
    ClaudeStageClient,
    ClaudeStageCompletion,
    ClaudeStageRequest,
    transfer_entries,
)
from image_correction.claude_escalation import ClaudeEscalationController, escalation_call_id
from image_correction.claude_settings import ClaudeEscalationTrigger
from image_correction.image_transfer import ImageTransferLog
from image_correction.qwen_client import InlineImageAttachment, OwnedRawResponse
from image_correction.requirement_ledger import PlannerEscalationFailureCode
from image_correction.requirement_planner import PlannerProviderError
from image_correction.visual_verifier import (
    VisualVerifierCall,
)

if TYPE_CHECKING:
    from image_correction.visual_composition import VisualEvidenceStore


# Protocol-bound: the escalation failure codes that mean the ledger refused the reservation.
_RESERVATION_REFUSALS: Final = frozenset(
    {
        PlannerEscalationFailureCode.ARM_WINDOW_EXHAUSTED,
        PlannerEscalationFailureCode.BUDGET_EXHAUSTED,
        PlannerEscalationFailureCode.USD_BUDGET_EXHAUSTED,
    }
)

# Protocol-bound ledger call-id prefixes: a count reading and an escalated verification of
# the same request never share a call id.
_ESCALATION_CALL_PREFIXES: Final = {
    "verification": "claude-escalation-verify",
    "count": "claude-count",
    "verification_primary": "claude-primary-verify",
}


@dataclass(frozen=True, slots=True)
class ClaudeVisualEscalationBinding:
    """Routes a transport's calls through the escalation ledger budget.

    ``role`` is ``verification`` for a decision-236 escalation, ``count`` for the primary
    Claude count route (R-256, trigger ``primary_count_route``) and ``verification_primary``
    for the primary Haiku arm's generation verification (decision 412, trigger
    ``primary_vlm_route``); the client refuses any other pairing of role and trigger.
    ``role_cap`` caps the job's calls of that role inside the ledger reservation (the count
    route's per-job cap, decision 318(1)).
    """

    controller: ClaudeEscalationController
    job_id: str
    trigger: ClaudeEscalationTrigger
    role: Literal["verification", "count", "verification_primary"]
    role_cap: int | None = None
    # Decision 527: an edit verification whose reservation the arm window or a budget refuses
    # ends as the closed ``window_exhausted`` refusal (the result stays unverified), not as a
    # generic outage. Generation keeps its own failure vocabulary and leaves this off.
    window_refusal_is_unverified: bool = False


def claude_evaluation_verification_id(request_id: str) -> str:
    """Stable, protocol-bound identity of a direct verification reservation."""
    return f"claude-verify:{hashlib.sha256(request_id.encode()).hexdigest()}"


def claude_stage_request(
    call: VisualVerifierCall, escalation: ClaudeVisualEscalationBinding | None
) -> ClaudeStageRequest:
    """The Claude request of one visual call: the transport sends it, and a paid batch
    preflight prices exactly it (``ClaudeStageClient.prepare``) before the first call."""

    # Automatic-reference authority requires a qualified transport handoff. This route
    # refuses it, preserving mandatory references rather than dropping or directly reading
    # an AutomaticReferenceImage.
    if any(not isinstance(image.content, bytes) for image in call.images):
        raise ValueError("Claude automatic-reference transport is unsupported")
    images = tuple(
        ClaudeImage(
            image.label,
            image.image_id,
            image.media_type,
            image.width,
            image.height,
            image.sha256,
            image.data,
        )
        for image in call.images
    )
    return ClaudeStageRequest(
        "verification" if escalation is None else escalation.role,
        (
            claude_evaluation_verification_id(call.request_id)
            if escalation is None
            else escalation_call_id(
                _ESCALATION_CALL_PREFIXES[escalation.role], escalation.job_id, call.request_id
            )
        ),
        call.prompt_revision,
        call.system_text,
        call.user_text,
        call.response_schema,
        images,
    )


class ClaudeVisualVerifierTransport:
    def __init__(
        self,
        client: ClaudeStageClient,
        evidence_store: VisualEvidenceStore | None = None,
        *,
        allow_cloud: bool = False,
        escalation: ClaudeVisualEscalationBinding | None = None,
        transfers: ImageTransferLog | None = None,
        reserve_before_credentials: bool = False,
        exact_evaluation_candidate: bool = False,
        is_active: Callable[[], bool] | None = None,
    ) -> None:
        from image_correction.visual_composition import VisualEvidenceStore

        if escalation is not None and escalation.controller.client is not client:
            raise ValueError("Claude visual escalation must use its controller's client")
        self._client = client
        self._escalation = escalation
        self._reserve_before_credentials = reserve_before_credentials
        self._exact_evaluation_candidate = exact_evaluation_candidate
        self._is_active = is_active
        self._allow_cloud = allow_cloud is True
        self._evidence = evidence_store or VisualEvidenceStore()
        # Memory-only per-image transfer entries of the completed calls, for the job record.
        self._transfers = transfers
        self._closed = False
        self._lock = Lock()
        self._active: dict[asyncio.Task[Any], asyncio.AbstractEventLoop] = {}

    @property
    def evidence_store(self) -> VisualEvidenceStore:
        return self._evidence

    async def __call__(self, call: VisualVerifierCall) -> object:
        from image_correction.visual_composition import VisualRawEvidence

        if not self._allow_cloud or call.allow_cloud is not True:
            raise ValueError("Request policy forbids cloud verification")
        if call.evidence_source != "claude_live" or call.model_id != self._client.settings.model_id:
            raise ValueError("Claude visual call identity mismatch")
        escalation = self._escalation
        request = claude_stage_request(call, escalation)
        task = asyncio.current_task()
        assert task is not None
        with self._lock:
            if self._closed:
                raise ValueError("Claude visual transport is closed")
            self._active[task] = asyncio.get_running_loop()
        try:
            if self._reserve_before_credentials:
                completed = await self._client.complete(
                    request,
                    dict,
                    deadline=call.deadline_monotonic,
                    reserve_before_credentials=True,
                    exact_evaluation_candidate=self._exact_evaluation_candidate,
                    is_active=self._is_active,
                )
            elif escalation is None:
                completed = await self._client.complete(
                    request, dict, deadline=call.deadline_monotonic
                )
            else:
                completed = await self._complete_escalated(
                    request, escalation, deadline=call.deadline_monotonic
                )
            if self._transfers is not None:
                self._transfers.add(
                    call.request_id,
                    "visual_verification",
                    transfer_entries(
                        cast(Sequence[Mapping[str, object]], completed.receipt["images"])
                    ),
                )
            response = OwnedRawResponse(
                owner_run_id=call.request_id,
                stage="verify",
                content=completed.content,
                sha256=completed.sha256,
                utf8_bytes=len(completed.content.encode()),
                response_id=None,
                model=self._client.settings.model_id,
                finish_reason="end_turn",
            )
            with self._lock:
                if self._closed:
                    raise ValueError("Claude visual transport is closed")
                self._evidence.register(
                    VisualRawEvidence(
                        call.request_id, call.prompt_sha256, call.image_manifest_sha256, response
                    )
                )
            return completed.content
        finally:
            with self._lock:
                self._active.pop(task, None)

    def verification_slot_refusal(self) -> str | None:
        """Read-only, before the edit runs: the closed code when the arm window cannot admit the
        verification call that must follow it, else ``None`` (edf1008).

        Only the edit verifier inside the arm window is checked here (a binding that sets
        ``window_refusal_is_unverified``); another binding or the evaluation budget keeps its
        reservation-time refusal. Nothing is reserved, so a concurrent job may still take the last
        slot; the call's own reservation stays the authority and refuses it then.
        """

        escalation = self._escalation
        if escalation is None or not escalation.window_refusal_is_unverified:
            return None
        controller = escalation.controller
        arm = controller.arm_admission()
        status = controller.ledger.arm_window_status(arm.authorizing_decision)
        left = remaining(0, arm.ceiling) if status is None else status.remaining
        needed = controller.client.settings.attempts_per_call
        if left is not None and left < needed:
            return WINDOW_EXHAUSTED_CODE
        return None

    async def _complete_escalated(
        self,
        request: ClaudeStageRequest,
        escalation: ClaudeVisualEscalationBinding,
        *,
        deadline: float | None = None,
    ) -> ClaudeStageCompletion[dict[str, Any]]:
        """One call booked through the controller; a refused reservation maps when asked to.

        Only an escalation whose binding sets ``window_refusal_is_unverified`` (the edit
        verifier) turns the ledger's refusals into the closed ``window_exhausted`` code; the
        original error is never chained, so no ledger text can reach a record.
        """

        try:
            return await escalation.controller.complete(
                request,
                dict,
                job_id=escalation.job_id,
                trigger=escalation.trigger,
                deadline=deadline,
                role_cap=escalation.role_cap,
            )
        except PlannerProviderError as error:
            if (
                escalation.window_refusal_is_unverified
                and error.escalation_failure_code in _RESERVATION_REFUSALS
            ):
                raise ClaudeWindowRefusedError() from None
            raise
        except ClaudeBudgetExhaustedError:
            # Only a ceiling that admitted nothing is "unverified"; any other ledger error (a
            # settlement failure after a send, tamper) keeps its failure code.
            if escalation.window_refusal_is_unverified:
                raise ClaudeWindowRefusedError() from None
            raise

    def complete_inline(
        self,
        *,
        system_text: str,
        user_text: str,
        images: Sequence[InlineImageAttachment],
        owner_run_id: str,
        response_schema: Mapping[str, Any],
        deadline_monotonic: float | None = None,
    ) -> tuple[str, str]:
        from image_correction.claude_runtime import NamedEditStageClient

        if isinstance(self._client, NamedEditStageClient):
            raise ValueError("named edit does not authorize inline identity judgments")
        if not self._allow_cloud:
            raise ValueError("Request policy forbids cloud verification")
        if self._escalation is not None:
            # Escalation covers the verification call only; identity judgments stay local.
            raise ValueError("Claude escalation does not cover inline identity judgments")
        # Inline identity judgments with ordinary owned bytes share verification
        # accounting. Guarded automatic-reference objects refuse on .data access.
        attachments = tuple(
            ClaudeImage(
                image.label,
                image.image_id,
                image.media_type,
                image.width,
                image.height,
                image.sha256,
                image.data,
            )
            for image in images
        )
        with self._lock:
            if self._closed:
                raise ValueError("Claude visual transport is closed")
        identity = hashlib.sha256((owner_run_id + system_text + user_text).encode()).hexdigest()
        request = ClaudeStageRequest(
            "verification",
            f"claude-identity:{identity}",
            "V06",
            system_text,
            user_text,
            response_schema,
            attachments,
        )

        async def run_inline() -> Any:
            task = asyncio.current_task()
            assert task is not None
            with self._lock:
                if self._closed:
                    raise ValueError("Claude visual transport is closed")
                self._active[task] = asyncio.get_running_loop()
            try:
                if deadline_monotonic is None:
                    return await self._client.complete(request, dict)
                remaining = deadline_monotonic - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("Claude identity deadline expired")
                return await asyncio.wait_for(
                    self._client.complete(request, dict, deadline=deadline_monotonic),
                    timeout=remaining,
                )
            finally:
                with self._lock:
                    self._active.pop(task, None)

        completed = asyncio.run(run_inline())
        with self._lock:
            if self._closed:
                raise ValueError("Claude visual transport is closed")
        if self._transfers is not None:
            self._transfers.add(
                owner_run_id,
                "identity_judgement",
                transfer_entries(cast(Sequence[Mapping[str, object]], completed.receipt["images"])),
            )
        return completed.content, completed.sha256

    def close(self) -> None:
        with self._lock:
            self._closed = True
            for task, loop in self._active.items():
                loop.call_soon_threadsafe(task.cancel)
