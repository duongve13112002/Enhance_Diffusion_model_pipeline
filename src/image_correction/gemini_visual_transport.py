"""Decision 526: the Gemini edit verifier inside the ``gemini_vlm`` window.

The post-edit visual verifier of an ``allow_cloud`` edit can be Gemini. Its transport sends one
verification call through ``GeminiVlmProvider`` for the stage ``edit_verifier``, so the call is
reserved in the same window and ledger as the edit planner's call (``edit_planner``), counted
before dispatch, and refused when the window, a budget or the pre-registered job list does not
admit it. Such a refusal ends as the closed ``WindowRefusedError`` (the result stays unverified);
every other failure is an outage. There is no fallback to another verifier, to local or to Claude.

Fail-closed order of one call: cloud policy of the profile and of the call, the call's evidence
source and model, then admission (the job's ``(edit, original prompt sha256)`` must be on the
pinned manifest) and the send, both in THIS coroutine: the provider binds the admitted digest to
the running task, so admission and send never straddle a task switch. A reply whose model identity
is not proven is never evidence.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Mapping, Sequence
from threading import Lock
from typing import TYPE_CHECKING, Any, Final

from image_correction.claude_capabilities import WINDOW_EXHAUSTED_CODE
from image_correction.concept_selection_schema import JOB_NOT_REGISTERED
from image_correction.gemini_vlm_provider import (
    JOB_NOT_ADMITTED,
    GeminiClientFactory,
    GeminiVlmProvider,
    gemini_provider_from_settings,
)
from image_correction.gemini_vlm_settings import GEMINI_EDIT_VERIFIER_STAGE
from image_correction.qwen_client import OwnedRawResponse
from image_correction.requirement_ledger import PlannerEscalationFailureCode
from image_correction.requirement_planner import PlannerProviderError
from image_correction.route_a_reply_capture import ReplyCapture
from image_correction.vlm_provider_ids import PROVIDER_GEMINI
from image_correction.vlm_providers import ProviderImage, ProviderRequest, ProviderSetupError
from image_correction.window_refusal import WindowRefusedError

if TYPE_CHECKING:
    from image_correction.config import ResolvedRuntimeSettings
    from image_correction.qwen_client import InlineImageAttachment
    from image_correction.visual_composition import VisualEvidenceStore
    from image_correction.visual_verifier import VisualVerifierCall

# Protocol-bound: the stage the edit verifier books under (the ``gemini_vlm.stages`` value), its
# ledger call-id prefix and the evidence source of its calls.
EDIT_VERIFIER_STAGE: Final = GEMINI_EDIT_VERIFIER_STAGE
EDIT_VERIFIER_CALL_PREFIX: Final = "gemini-edit-verify"
GEMINI_EVIDENCE_SOURCE: Final = "gemini_live"
# Protocol-bound: a reservation the ledger refused for a ceiling (window, USD, call caps) means
# nothing was sent.
_RESERVATION_REFUSALS: Final = frozenset(
    {
        PlannerEscalationFailureCode.ARM_WINDOW_EXHAUSTED,
        PlannerEscalationFailureCode.USD_BUDGET_EXHAUSTED,
        PlannerEscalationFailureCode.BUDGET_EXHAUSTED,
    }
)


def reservation_refused(error: BaseException) -> bool:
    """Whether ``error`` is the ledger's refusal of a reservation for a ceiling (window, USD or
    call caps): nothing was sent and nothing was counted."""

    return (
        isinstance(error, PlannerProviderError)
        and error.escalation_failure_code in _RESERVATION_REFUSALS
    )


def _accept_any(payload: Mapping[str, Any]) -> None:
    """The verifier parses and validates its own output; the provider only reads JSON."""

    return None


class GeminiVisualVerifierTransport:
    """One configured ``VisualProviderTransport`` over the Gemini edit-verifier stage."""

    def __init__(
        self,
        provider: GeminiVlmProvider,
        evidence_store: VisualEvidenceStore | None = None,
        *,
        allow_cloud: bool,
        job_id: str,
        original_prompt_sha256: str,
        role_cap: int | None = None,
    ) -> None:
        from image_correction.call_limits import valid_limit
        from image_correction.visual_composition import VisualEvidenceStore

        if not isinstance(provider, GeminiVlmProvider):
            raise ValueError("the Gemini verifier transport needs a Gemini provider")
        if type(job_id) is not str or not job_id or type(original_prompt_sha256) is not str:
            raise ValueError("the Gemini verifier transport needs the job's identity")
        if not valid_limit(role_cap):
            raise ValueError("the Gemini verifier stage cap must be a positive integer or null")
        # The stage's own per-job cap in the ledger reservation (``None``: no per-stage cap).
        self._role_cap = role_cap
        self._provider = provider
        self._allow_cloud = allow_cloud is True
        self._job_id = job_id
        self._original_sha256 = original_prompt_sha256
        self._evidence = evidence_store or VisualEvidenceStore()
        self._closed = False
        self._lock = Lock()
        self._active: dict[asyncio.Task[Any], asyncio.AbstractEventLoop] = {}

    @property
    def evidence_store(self) -> VisualEvidenceStore:
        return self._evidence

    def verification_slot_refusal(self) -> str | None:
        """Read-only, before the edit runs: the closed code when the window cannot admit the
        verification call that must follow it, else ``None`` (edf1008; nothing is reserved)."""

        refusal = self._provider.admission_refusal(
            allow_cloud=self._allow_cloud, original_prompt_sha256=self._original_sha256
        )
        if refusal == JOB_NOT_REGISTERED:
            return "arm_job_not_registered"
        if refusal is not None:
            return refusal
        left = self._provider.window_remaining()
        return WINDOW_EXHAUSTED_CODE if left is not None and left < 1 else None

    async def __call__(self, call: VisualVerifierCall) -> object:
        from image_correction.visual_composition import VisualRawEvidence

        if not self._allow_cloud or call.allow_cloud is not True:
            raise ValueError("Request policy forbids cloud verification")
        if (
            call.evidence_source != GEMINI_EVIDENCE_SOURCE
            or call.model_id != self._provider.model_id
        ):
            raise ValueError("Gemini visual call identity mismatch")
        if any(type(image.content) is not bytes for image in call.images):
            raise ValueError("Gemini automatic-reference transport is unsupported")
        task = asyncio.current_task()
        assert task is not None
        with self._lock:
            if self._closed:
                raise ValueError("Gemini visual transport is closed")
            self._active[task] = asyncio.get_running_loop()
        try:
            refusal = self._provider.admission_refusal(
                allow_cloud=True, original_prompt_sha256=self._original_sha256
            )
            if refusal == JOB_NOT_REGISTERED:
                raise WindowRefusedError(PROVIDER_GEMINI, "arm_job_not_registered")
            if refusal is not None:
                raise ValueError("Request policy forbids cloud verification")
            request = visual_provider_request(
                call, await self._provider.call_id(self._job_id, call.request_id)
            )
            loop = asyncio.get_running_loop()
            remaining = self._provider.timeout_seconds
            if call.deadline_monotonic is not None:
                remaining = min(remaining, call.deadline_monotonic - time.monotonic())
            seen = ReplyCapture()
            try:
                reply = await self._provider.complete(
                    request,
                    _accept_any,
                    job_id=self._job_id,
                    deadline=loop.time() + remaining,
                    role_cap=self._role_cap,
                    seen=seen,
                )
            except PlannerProviderError as error:
                if reservation_refused(error):
                    # The ledger refused before reserving: no call was made.
                    raise WindowRefusedError(PROVIDER_GEMINI, WINDOW_EXHAUSTED_CODE) from None
                raise
            except ProviderSetupError as error:
                if str(error).startswith(f"{JOB_NOT_ADMITTED}:"):
                    raise WindowRefusedError(PROVIDER_GEMINI, "arm_job_not_registered") from None
                raise
            if not reply.identity_verified:
                # The call was billed, but a reply that does not prove the profile's model is no
                # evidence: the result stays unverified.
                raise ValueError("Gemini reply identity is not verified")
            response = OwnedRawResponse(
                owner_run_id=call.request_id,
                stage="verify",
                content=reply.content,
                sha256=reply.sha256,
                utf8_bytes=len(reply.content.encode()),
                response_id=None,
                model=self._provider.model_id,
                finish_reason="stop",
                # The evidence proves both the stored original and the picture that was judged.
                image_transfers=seen.image_transfers,
            )
            with self._lock:
                if self._closed:
                    raise ValueError("Gemini visual transport is closed")
                self._evidence.register(
                    VisualRawEvidence(
                        call.request_id, call.prompt_sha256, call.image_manifest_sha256, response
                    )
                )
            return reply.content
        finally:
            with self._lock:
                self._active.pop(task, None)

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
        # The window covers the verification call only; identity judgments stay local.
        raise ValueError("Gemini edit verification does not cover inline identity judgments")

    def close(self) -> None:
        with self._lock:
            self._closed = True
            for task, loop in self._active.items():
                loop.call_soon_threadsafe(task.cancel)


def visual_provider_request(call: VisualVerifierCall, call_id: str) -> ProviderRequest:
    """The provider request one verifier call sends (shared with the read-only pre-pricing)."""

    return ProviderRequest(
        call_id=call_id,
        prompt_revision=str(call.prompt_revision),
        system_text=call.system_text,
        user_text=call.user_text,
        schema=_thaw(call.response_schema),
        images=tuple(
            ProviderImage(image.label, image.media_type, _bytes(image.content))
            for image in call.images
        ),
    )


def _thaw(node: object) -> Any:
    """The call's frozen schema as plain JSON containers (the provider projects ``dict`` only)."""

    if isinstance(node, Mapping):
        return {key: _thaw(value) for key, value in node.items()}
    if isinstance(node, (list, tuple)):
        return [_thaw(item) for item in node]
    return node


def _bytes(content: object) -> bytes:
    assert type(content) is bytes
    return content


def edit_gemini_transport(
    resolved: ResolvedRuntimeSettings,
    *,
    job_id: str,
    original_prompt_sha256: str,
    evidence_store: VisualEvidenceStore | None,
    client_factory: GeminiClientFactory | None = None,
) -> GeminiVisualVerifierTransport:
    """The Gemini verifier transport of one edit job.

    Composition is inert (no credential read, nothing sent); it opens the window's ledger and
    loads the pinned job list. A profile whose ``gemini_vlm`` is off, lacks the stage
    ``edit_verifier`` or the cloud policy raises ``ProviderSetupError``; there is no other
    Gemini route to fall back to.
    """

    block = resolved.settings.gemini_vlm
    if block is None or not block.enabled or EDIT_VERIFIER_STAGE not in block.stages:
        raise ProviderSetupError("the Gemini window does not grant the edit verifier")
    provider = gemini_provider_from_settings(
        resolved,
        stage=EDIT_VERIFIER_STAGE,
        model_id=block.model,
        call_prefix=EDIT_VERIFIER_CALL_PREFIX,
        client_factory=client_factory,
    )
    return GeminiVisualVerifierTransport(
        provider,
        evidence_store,
        allow_cloud=resolved.settings.policy.allow_cloud,
        job_id=job_id,
        original_prompt_sha256=original_prompt_sha256,
    )


__all__ = [
    "EDIT_VERIFIER_CALL_PREFIX",
    "EDIT_VERIFIER_STAGE",
    "GEMINI_EVIDENCE_SOURCE",
    "GeminiVisualVerifierTransport",
    "edit_gemini_transport",
    "reservation_refused",
    "visual_provider_request",
]
