"""The route-A provider seam (decision 450: every VLM feature is provider-neutral).

Route A asks one model to classify a keyword against a concept pool. *Which* model is a profile
value, not a property of the stage: ``provider_id`` names an adapter of the closed vocabulary in
``concept_selection_schema.PROVIDERS``.

* ``claude-api`` (``ClaudeSelectionProvider``): the metered cloud arm. Today's behaviour moved
  behind the interface without change: the arm's window, manifest, per-job role cap, USD guard and
  the raw-reply capture wrapper (``route_a_reply_capture``).
* ``vlm-role`` (``VlmRoleSelectionProvider``): a configured VLM role of the profile's ``vlm``
  selection (an OpenAI-compatible endpoint, managed or external, text only). The model behind the
  role (a local Qwen today, a larger one later) is the role's configuration, never a code path.
  It has no ledger or window; its per-job call count is the stage's own, and the profile's
  ``max_calls_per_job`` still bounds it.

Both feed the same prompt, strict parser, ``missing_context`` handling and ``reply_failure``
capture: an adapter reports a failed call as a ``PlannerProviderError`` (the provider-neutral
failure type) and fills the ``ReplyCapture`` the stage passes with the closed cause and, when it
holds no credential shape, the reply text. Provider-specific wire knowledge stays in the adapter.
"""

from __future__ import annotations

import asyncio
import contextvars
import hashlib
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final, Protocol, TypeVar, cast

from image_correction.call_limits import admits
from image_correction.claude_arm_manifest import ArmJobManifest
from image_correction.claude_capabilities import ClaudeSetupError
from image_correction.claude_client import ClaudeStageRequest
from image_correction.claude_escalation import ClaudeEscalationController, escalation_call_id
from image_correction.claude_settings import (
    CLAUDE_CONCEPT_SELECT_ROLE,
    CLAUDE_PRIMARY_VLM_TRIGGER,
    CLAUDE_PROVIDER_ID,
)
from image_correction.concept_selection_schema import (
    CLOUD_NOT_ALLOWED,
    JOB_NOT_REGISTERED,
    LOCAL_VLM_STAGES,
    PROVIDER_CLAUDE,
    PROVIDER_VLM_ROLE,
)
from image_correction.json_depth import MAX_REQUEST_JSON_DEPTH, loads_bounded
from image_correction.requirement_ledger import PlannerAttemptOutcome
from image_correction.requirement_planner import PlannerProviderError
from image_correction.resources import run_non_abandonable_thread
from image_correction.route_a_credential_shape import credential_shaped
from image_correction.route_a_reply_capture import CREDENTIAL_IN_REPLY, ReplyCapture, capturing
from image_correction.vlm_runtime import VlmStageRole

if TYPE_CHECKING:
    from image_correction.config import GenerationConceptSelectionSettings

T = TypeVar("T")

# Protocol-bound: the ledger call-id prefix of the Claude provider (one call per job and keyword;
# unchanged from run 439) and of the VLM-role provider (an evidence id only; no ledger sees it).
CLAUDE_CALL_PREFIX: Final = "claude-concept-select"
VLM_ROLE_CALL_PREFIX: Final = "vlm-concept-select"
# Protocol-bound: the manifest job mode of a generation job.
_ARM_GENERATION_MODE: Final = "generate"

# Protocol-bound mapping of the local client's closed ``QwenClientError.code`` values to the closed
# reply-failure codes of the record. Only the codes that say the endpoint answered with something
# unusable are here: every other client failure (an unreachable endpoint, a deadline) is a
# transport failure and carries no reply code.
_REPLY_CODE_OF_CLIENT_CODE: Final[Mapping[str, str]] = {
    "truncated_response": "truncated",
    "model_mismatch": "model_mismatch",
    "unsupported_finish_state": "stop_reason_unexpected",
    "invalid_completion": "content_blocks_invalid",
    "response_too_large": "reply_too_large",
    "runtime_response_mismatch": "reasoning_unexpected",
    "unexpected_reasoning_output": "reasoning_unexpected",
}


class SelectionSetupError(RuntimeError):
    """The provider cannot run (no open VLM session, an unusable role): the stage ends the keyword
    as ``setup_refused`` without counting a call."""


@dataclass(frozen=True, slots=True)
class SelectionRequest:
    """One classification call, provider-neutral."""

    call_id: str
    prompt_revision: str
    system_text: str
    user_text: str
    schema: Mapping[str, Any]


@dataclass(frozen=True, slots=True)
class ProviderReply:
    """What a provider returns for a call whose reply it could read.

    ``identity_verified`` says the provider proved the answering model is the profile's: the stage
    refuses a pick otherwise (``model_unverified``).
    """

    content: str
    sha256: str
    identity_verified: bool


@dataclass(frozen=True, slots=True)
class ArmIdentity:
    """The window a metered provider books into (the record's arm fields)."""

    arm_id: str
    window_decision: str
    arm_role: str


class SelectionProvider(Protocol):
    """The seam the route-A stage calls; every method is safe to call from many jobs at once."""

    @property
    def provider_id(self) -> str: ...

    @property
    def model_id(self) -> str: ...

    # The provider's own cap on a job's calls is the profile's ``max_calls_per_job``; ``metered``
    # only says a USD or window ledger exists (and so a ledger count backs the record).
    @property
    def metered(self) -> bool: ...

    @property
    def arm(self) -> ArmIdentity | None: ...

    @property
    def vlm_stage(self) -> str | None: ...

    def admission_refusal(self, *, allow_cloud: bool, original_prompt_sha256: str) -> str | None:
        """A closed outcome code when the provider may not serve this job at all, else ``None``."""
        ...

    async def call_id(self, job_id: str, keyword_id: str) -> str: ...

    async def reservations(self, job_id: str) -> int | None:
        """The provider's own count of the job's calls (``None``: unreadable)."""
        ...

    def session(self, seconds: float) -> AbstractAsyncContextManager[None]:
        """Hold the provider's resources (a leased VLM server) for the calls made inside."""
        ...

    async def complete(
        self,
        request: SelectionRequest,
        validate: Callable[[Mapping[str, Any]], T],
        *,
        job_id: str,
        deadline: float,
        role_cap: int | None,
        seen: ReplyCapture,
    ) -> ProviderReply:
        """Run one call; raise ``PlannerProviderError`` (a reply failure fills ``seen``)."""
        ...


class ClaudeSelectionProvider:
    """The metered Claude arm behind the seam: the pre-seam behaviour, moved without change."""

    provider_id = PROVIDER_CLAUDE
    metered = True
    vlm_stage = None

    def __init__(
        self,
        *,
        settings: GenerationConceptSelectionSettings,
        controller: ClaudeEscalationController,
        manifest: ArmJobManifest,
    ) -> None:
        if not controller.allows(CLAUDE_CONCEPT_SELECT_ROLE):
            raise ClaudeSetupError("the route-A concept pick is not enabled by the Claude profile")
        arm = controller.arm_admission()
        if (
            manifest.authorizing_decision != arm.authorizing_decision
            or settings.window_key != arm.authorizing_decision
            or settings.arm_role != CLAUDE_CONCEPT_SELECT_ROLE
            or settings.provider_id != CLAUDE_PROVIDER_ID
            or settings.model_id != controller.model_id
        ):
            raise ClaudeSetupError("the route-A settings name another window, role or model")
        self.model_id = controller.model_id
        self.arm = ArmIdentity(arm.arm_id, arm.authorizing_decision, CLAUDE_CONCEPT_SELECT_ROLE)
        self._controller = controller
        self._manifest = manifest

    def admission_refusal(self, *, allow_cloud: bool, original_prompt_sha256: str) -> str | None:
        if allow_cloud is not True:
            return CLOUD_NOT_ALLOWED
        if not self._manifest.admits(
            mode=_ARM_GENERATION_MODE, original_sha256=original_prompt_sha256
        ):
            return JOB_NOT_REGISTERED
        return None

    async def call_id(self, job_id: str, keyword_id: str) -> str:
        return await self._controller.resumed_call_id(
            escalation_call_id(CLAUDE_CALL_PREFIX, job_id, keyword_id)
        )

    async def reservations(self, job_id: str) -> int | None:
        try:
            return int(
                await run_non_abandonable_thread(
                    self._controller.ledger.escalation_role_reservations,
                    job_id,
                    CLAUDE_CONCEPT_SELECT_ROLE,
                )
            )
        except Exception:
            return None

    @asynccontextmanager
    async def session(self, seconds: float) -> AsyncIterator[None]:
        yield

    async def complete(
        self,
        request: SelectionRequest,
        validate: Callable[[Mapping[str, Any]], T],
        *,
        job_id: str,
        deadline: float,
        role_cap: int | None,
        seen: ReplyCapture,
    ) -> ProviderReply:
        stage_request = ClaudeStageRequest(
            role=CLAUDE_CONCEPT_SELECT_ROLE,
            call_id=request.call_id,
            prompt_revision=request.prompt_revision,
            system_text=request.system_text,
            user_text=request.user_text,
            schema=request.schema,
        )
        # The capture wrapper (route_a_reply_capture) keeps the raw reply the client discards.
        with capturing(seen):
            completion = await self._controller.complete(
                stage_request,
                validate,
                job_id=job_id,
                trigger=CLAUDE_PRIMARY_VLM_TRIGGER,
                deadline=deadline,
                role_cap=role_cap,
            )
        return ProviderReply(
            completion.content,
            completion.sha256,
            completion.receipt.get("response_identity_verified") is True,
        )


# The open client of the task that holds a session (a context variable, so concurrent jobs sharing
# one provider never mix clients).
_CLIENT: contextvars.ContextVar[Any] = contextvars.ContextVar("route_a_vlm_client", default=None)

VlmClientContext = Callable[[float, float], AbstractAsyncContextManager[Any]]


class VlmRoleSelectionProvider:
    """A configured VLM role of the profile behind the seam (text only, no ledger).

    ``client_context(shutdown_deadline, work_deadline)`` is the lease of an async Qwen client of
    the role (the managed pool's ``lease`` or an external client), the shape the prompt enhancer
    already uses; the composition builds it, so the lifecycle (start on demand, stop when the
    stage's calls end) stays the pool's.
    """

    provider_id = PROVIDER_VLM_ROLE
    metered = False
    arm = None

    def __init__(
        self,
        *,
        model_id: str,
        vlm_stage: str,
        client_context: VlmClientContext,
        cleanup_timeout_seconds: float,
        drain: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self.model_id = model_id
        self.vlm_stage = vlm_stage
        self._client_context = client_context
        self._cleanup_timeout = cleanup_timeout_seconds
        self._drain = drain
        self._counts: dict[str, int] = {}

    async def close(self) -> None:
        """Wait for the cancellation cleanup of a leased managed server (the pool's own drain)."""

        if self._drain is not None:
            await self._drain()

    def admission_refusal(self, *, allow_cloud: bool, original_prompt_sha256: str) -> str | None:
        # A configured VLM role is the profile's own model: no cloud permission or window applies.
        return None

    async def call_id(self, job_id: str, keyword_id: str) -> str:
        return escalation_call_id(VLM_ROLE_CALL_PREFIX, job_id, keyword_id)

    async def reservations(self, job_id: str) -> int | None:
        return self._counts.get(job_id, 0)

    @asynccontextmanager
    async def session(self, seconds: float) -> AsyncIterator[None]:
        loop = asyncio.get_running_loop()
        work_deadline = loop.time() + seconds
        async with self._client_context(
            work_deadline + self._cleanup_timeout, work_deadline
        ) as client:
            token = _CLIENT.set(client)
            try:
                yield
            finally:
                _CLIENT.reset(token)

    async def complete(
        self,
        request: SelectionRequest,
        validate: Callable[[Mapping[str, Any]], T],
        *,
        job_id: str,
        deadline: float,
        role_cap: int | None,
        seen: ReplyCapture,
    ) -> ProviderReply:
        from image_correction.qwen_client import QwenClientError

        client = _CLIENT.get()
        if client is None:
            raise SelectionSetupError("the route-A VLM role has no open session")
        remaining = deadline - asyncio.get_running_loop().time()
        if remaining <= 0:
            raise PlannerProviderError(PlannerAttemptOutcome.DEADLINE_EXCEEDED)
        if not admits(self._counts.get(job_id, 0) + 1, role_cap):
            # The stage checks the cap first; this is the provider's own backstop (the ledger's
            # role cap has no counterpart for an unmetered provider); ``None`` is no cap.
            raise SelectionSetupError("the route-A VLM role is at its per-job cap")
        self._counts[job_id] = self._counts.get(job_id, 0) + 1
        seen.code = seen.text = None
        try:
            owned = await client.request_inline_completion(
                system_text=request.system_text,
                user_text=request.user_text,
                images=(),
                owner_run_id=request.call_id,
                stage=self.vlm_stage,
                response_schema=request.schema,
                timeout_seconds=remaining,
            )
        except QwenClientError as error:
            raise _failure(error, seen) from None
        except TimeoutError:
            raise PlannerProviderError(PlannerAttemptOutcome.DEADLINE_EXCEEDED) from None
        content = owned.content
        digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
        if credential_shaped(content):
            # A local model holds no key, so a credential shape is an echo of something it read:
            # the reply is refused whole and never stored (the Claude wrapper does the same for
            # the configured key).
            seen.code, seen.text = CREDENTIAL_IN_REPLY, None
            raise PlannerProviderError(
                PlannerAttemptOutcome.RESPONSE_FAILURE, response_sha256=digest
            )
        seen.text = content
        try:
            payload = loads_bounded(content, max_depth=MAX_REQUEST_JSON_DEPTH)
            if not isinstance(payload, dict):
                raise ValueError("the reply is not a JSON object")
            validate(payload)
        except ValueError:
            # The stage's strict parser names the defect on the stored text; no coarse code here.
            raise PlannerProviderError(
                PlannerAttemptOutcome.RESPONSE_FAILURE, response_sha256=digest
            ) from None
        return ProviderReply(content, digest, owned.model_identity is not None)


def vlm_role_provider_from_settings(
    resolved: Any,
    selection: GenerationConceptSelectionSettings,
    *,
    managed_clients: Any = None,
) -> VlmRoleSelectionProvider:
    """The ``vlm-role`` provider of a profile: the lease of its configured VLM role's client.

    The same composition the prompt enhancer uses: a managed role leases the shared pool the
    planner already owns (one server, started on demand and released when the stage's calls end),
    an external role opens its own client. Nothing is started here and no credential is read.
    The role's configured model must be the one the profile's ``model_id`` names.
    """

    from contextlib import asynccontextmanager

    from image_correction.qwen_client import (
        async_managed_qwen_client_pool_from_settings,
        async_qwen_client_from_settings,
    )
    from image_correction.vlm_selection import connection_payload, identity_digest, role_settings

    planner = resolved.settings.requirement_planner
    if selection.vlm_stage not in LOCAL_VLM_STAGES or planner is None:
        # The planner profile owns the cleanup budget of every VLM lease (as for the enhancer).
        raise SelectionSetupError("a vlm-role route A needs vlm_stage and requirement_planner")
    stage = cast(VlmStageRole, selection.vlm_stage)
    selected = role_settings(resolved, stage)
    vlm = selected.settings.vlm
    if vlm is None or vlm.descriptor(stage).model_id != selection.model_id:
        raise SelectionSetupError("the route-A model is not the model of its vlm role")
    vision = selected.settings.require_vision()
    drain: Callable[[], Awaitable[None]] | None = None
    context: VlmClientContext
    if vision.deployment_mode == "managed_local":
        if managed_clients is None:
            raise SelectionSetupError("a managed vlm role needs the shared managed pool")
        if managed_clients.connection_digest != identity_digest(connection_payload(vision)):
            raise SelectionSetupError("the managed pool serves another VLM connection")
        clients = async_managed_qwen_client_pool_from_settings(
            selected, pool=managed_clients.pool, stage=stage
        )
        if clients.cleanup_reserve_seconds >= planner.cleanup_timeout_seconds:
            raise SelectionSetupError("the planner cleanup budget cannot hold the pool teardown")
        context, drain = clients.lease, clients.drain_cleanup
    else:

        @asynccontextmanager
        async def external(_shutdown: float, _work: float) -> AsyncIterator[Any]:
            async with async_qwen_client_from_settings(selected, stage=stage) as client:
                yield client

        context = external
    return VlmRoleSelectionProvider(
        model_id=selection.model_id,
        vlm_stage=stage,
        client_context=context,
        cleanup_timeout_seconds=planner.cleanup_timeout_seconds,
        drain=drain,
    )


def _failure(error: Exception, seen: ReplyCapture) -> PlannerProviderError:
    """The provider-neutral failure of a local client error; a reply the endpoint did send is kept
    in ``seen`` (code and, when it holds no credential shape, text)."""

    code = getattr(error, "code", None)
    if code == "deadline_exceeded":
        return PlannerProviderError(PlannerAttemptOutcome.DEADLINE_EXCEEDED)
    reply_code = _REPLY_CODE_OF_CLIENT_CODE.get(code) if isinstance(code, str) else None
    if reply_code is None:
        return PlannerProviderError(PlannerAttemptOutcome.PROVIDER_FAILURE)
    raw = getattr(error, "raw_responses", ())
    content = getattr(raw[0], "content", None) if raw else None
    digest = (
        hashlib.sha256(content.encode("utf-8")).hexdigest() if isinstance(content, str) else None
    )
    seen.code = reply_code
    seen.text = content if isinstance(content, str) and not credential_shaped(content) else None
    return PlannerProviderError(PlannerAttemptOutcome.RESPONSE_FAILURE, response_sha256=digest)


__all__ = [
    "CLAUDE_CALL_PREFIX",
    "VLM_ROLE_CALL_PREFIX",
    "ArmIdentity",
    "ClaudeSelectionProvider",
    "ProviderReply",
    "SelectionProvider",
    "SelectionRequest",
    "SelectionSetupError",
    "VlmClientContext",
    "VlmRoleSelectionProvider",
    "vlm_role_provider_from_settings",
]
