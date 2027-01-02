"""The VLM provider registry (R3-VLM-NEUTRAL R1; decisions 450, 454, 456, 457).

Every VLM stage can run on one of three provider families, chosen by configuration:

* ``local`` (``LocalVlmProvider``): any OpenAI-compatible deployment (llama.cpp, vLLM, SGLang);
  the stage leases the profile's own VLM role client. Unmetered; the images and text stay on the
  deployment the profile names.
* ``claude`` (``ClaudeVlmProvider``): the metered cloud arm. Wraps ``ClaudeEscalationController``
  without behaviour change: the arm window, the pre-registered job manifest, the per-job role cap,
  the USD guard and the raw-reply capture wrapper stay the controller's.
* ``gemini`` (``gemini_vlm_provider.GeminiVlmProvider``): the metered third-party cloud family.
  Its own ledger, window, pre-registered job list and USD guard (``gemini_vlm`` profile block);
  the SDK is imported lazily, so a missing ``google-genai`` is a setup refusal. A family a build
  has no adapter for is refused with ``vlm_provider_unavailable``, never served by another one.

A stage keeps its own prompt, parser, binder and evidence; only the call moves behind the
registry (``provider_from_registry``). An adapter reports a failed call as a
``PlannerProviderError`` (the provider-neutral failure type) and fills the ``ReplyCapture`` the
stage passes with the closed cause and, when it holds no credential shape, the reply text.
Provider-specific wire knowledge stays in the adapter. There is no fallback between families.

Route A (``route_a_provider``) is the first consumer; its types are aliases of the ones here.
"""

from __future__ import annotations

import asyncio
import contextvars
import hashlib
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Final, Literal, Protocol, TypeVar

from image_correction.call_limits import admits
from image_correction.claude_arm_manifest import ArmJobManifest, admit_primary_job
from image_correction.claude_call_ledger import ClaudeNamedSamAdmission, claude_window_budget_hash
from image_correction.claude_capabilities import ClaudeSetupError
from image_correction.claude_client import ClaudeImage, ClaudeStageRequest
from image_correction.claude_escalation import ClaudeEscalationController, escalation_call_id
from image_correction.claude_settings import (
    CLAUDE_CONCEPT_SELECT_ROLE,
    CLAUDE_EDIT_CONCEPT_SELECT_ROLE,
    CLAUDE_EDIT_PLANNING_ROLES,
    CLAUDE_NAMED_PRIMARY_TRIGGER,
    CLAUDE_PRIMARY_VLM_TRIGGER,
    CLAUDE_REFERENCE_JUDGE_ROLE,
    ArmLimits,
    ClaudeCallRole,
)
from image_correction.concept_selection_schema import (
    CLOUD_NOT_ALLOWED,
    GEMINI_EDIT_CONCEPT_STAGE,
    JOB_NOT_REGISTERED,
    LOCAL_VLM_STAGES,
)
from image_correction.json_depth import MAX_REQUEST_JSON_DEPTH, loads_bounded
from image_correction.requirement_ledger import PlannerAttemptOutcome
from image_correction.requirement_planner import PlannerProviderError
from image_correction.resources import run_non_abandonable_thread
from image_correction.route_a_credential_shape import credential_shaped
from image_correction.route_a_reply_capture import CREDENTIAL_IN_REPLY, ReplyCapture, capturing
from image_correction.vlm_provider_ids import (
    PROVIDER_CLAUDE,
    PROVIDER_GEMINI,
    PROVIDER_LOCAL,
    PROVIDER_OPENAI,
    ProviderIdError,
    profile_provider_id,
)
from image_correction.vlm_runtime import VlmStageRole

if TYPE_CHECKING:
    from image_correction.claude_call_ledger import ClaudeCallLedger
    from image_correction.config import ResolvedRuntimeSettings
    from image_correction.requirement_planner import PlannerProvider

T = TypeVar("T")

# Protocol-bound: the stable refusal code of a provider the registry names but has no adapter for.
UNAVAILABLE_CODE: Final = "vlm_provider_unavailable"
# Protocol-bound: the manifest job mode of a generation job (the arm's pre-registered jobs).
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
# Protocol-bound drift set (T93 4E): the codes of ``qwen_client.QWEN_CLIENT_FAILURE_CODES`` the
# mapping above leaves out on purpose, so each is a transport failure with no reply code. A test
# requires every exported code to be a key above or listed here; a new client code fails it until
# someone decides which. No value of the mapping depends on this set.
_CLIENT_CODES_WITHOUT_REPLY_CODE: Final = frozenset(
    {
        "deadline_exceeded",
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
        "service_unavailable",
        "unrepairable_response",
        "unsupported_image",
    }
)


class ProviderSetupError(RuntimeError):
    """The provider cannot run (no open VLM session, an unusable role): the stage ends the call
    as ``setup_refused`` without counting a call."""


@dataclass(frozen=True, slots=True)
class StageBinding:
    """Role and flow fixed by the stage factory."""

    role: str
    mode: Literal["generate", "edit"]


@dataclass(frozen=True, slots=True)
class JobIdentity:
    """The input digest comes from the admitted job before any rewrite."""

    stage: StageBinding
    original_sha256: str
    source_receipts: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ProviderImage:
    """One encoded image of a call; only a provider whose profile sets ``send_images`` accepts any,
    and it fits each to its own ``image_transfer`` bound before anything leaves the host. The
    bytes never appear in a repr."""

    label: str
    mime_type: str
    data: bytes = field(repr=False)
    image_id: str | None = None
    geometry: tuple[int, int] | None = None


def image_label_text(label: str) -> str:
    """The text part before a picture that names it as the prompts do (``prompts/README.md``)."""

    return f"IMAGE_LABEL: {label}"


@dataclass(frozen=True, slots=True)
class ProviderRequest:
    """One call, provider-neutral. ``images`` is empty for a text stage; a provider that sends no
    images refuses a request that carries some, and the field never appears in a repr."""

    call_id: str
    prompt_revision: str
    system_text: str
    user_text: str
    schema: Mapping[str, Any]
    images: tuple[ProviderImage, ...] = field(default=(), repr=False)
    # Decision 755 (D4): a completion bound below the provider's own for this call (the rewrite
    # bound); ``None`` keeps the provider's. A provider that cannot honour it refuses the call.
    max_output_tokens: int | None = None
    identity: JobIdentity | None = None
    # These bounds are authored by the stage and do not go into the provider payload.
    call_timeout_seconds: float | None = None
    job_is_current: Callable[[], bool] | None = field(default=None, repr=False)


@dataclass(frozen=True, slots=True)
class ProviderReply:
    """What a provider returns for a call whose reply it could read.

    ``identity_verified`` says the provider proved the answering model is the profile's: the stage
    refuses a pick otherwise (``model_unverified``).
    """

    content: str
    sha256: str
    identity_verified: bool
    ledger_call_id: str | None = None
    request_sha256: str | None = None


@dataclass(frozen=True, slots=True)
class ArmIdentity:
    """The window a metered provider books into (the record's arm fields)."""

    arm_id: str
    window_decision: str
    arm_role: str


class VlmProvider(Protocol):
    """The seam a stage calls; every method is safe to call from many jobs at once."""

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
        request: ProviderRequest,
        validate: Callable[[Mapping[str, Any]], T],
        *,
        job_id: str,
        deadline: float,
        role_cap: int | None,
        seen: ReplyCapture,
    ) -> ProviderReply:
        """Run one call; raise ``PlannerProviderError`` (a reply failure fills ``seen``).

        ``role_cap`` is the profile's per-job call limit: ``None`` is unlimited, ``0`` refuses
        every call (``call_limits.admits``)."""
        ...


class ClaudeVlmProvider:
    """The metered Claude primary arm or named Route A window.

    The stage names its arm role, ledger call-id prefix and the profile's window; the adapter
    checks them against the controller's arm so no call can book into another window, role or
    model.
    """

    provider_id = PROVIDER_CLAUDE
    metered = True
    vlm_stage = None

    def __init__(
        self,
        *,
        controller: ClaudeEscalationController,
        manifest: ArmJobManifest,
        role: ClaudeCallRole,
        call_prefix: str,
        model_id: str,
        window_key: str | None,
        arm_role: str | None,
    ) -> None:
        if not controller.allows(role):
            raise ClaudeSetupError(f"the Claude role {role} is not enabled by the Claude profile")
        settings = controller.client.settings
        named = settings.escalation.named_primary_roles
        self._named_role_cap: int | None = None
        if role == CLAUDE_CONCEPT_SELECT_ROLE and named is not None:
            window = settings.ledger.reader_window
            if (
                window is None
                or named.concept_select_max_calls_per_job is None
                or manifest.sha256 != named.job_manifest_sha256
            ):
                raise ClaudeSetupError("Route A needs its named manifest and configured job cap")
            self._named_role_cap = named.concept_select_max_calls_per_job
            arm = ArmIdentity(window, named.authorizing_decision, role)
        else:
            admission = controller.arm_admission()
            arm = ArmIdentity(admission.arm_id, admission.authorizing_decision, role)
        if (
            manifest.authorizing_decision != arm.window_decision
            or window_key != arm.window_decision
            or arm_role != role
            or model_id != controller.model_id
        ):
            raise ClaudeSetupError("the stage settings name another window, role or model")
        self.model_id = controller.model_id
        self.arm = arm
        self._controller = controller
        self._manifest = manifest
        self._role = role
        self._call_prefix = call_prefix
        self.timeout_seconds = settings.request_timeout_seconds
        self._edit_stage = role in CLAUDE_EDIT_PLANNING_ROLES
        self._original: contextvars.ContextVar[str | None] = contextvars.ContextVar(
            "claude_edit_planning_original", default=None
        )

    def admission_refusal(self, *, allow_cloud: bool, original_prompt_sha256: str) -> str | None:
        self._original.set(None)
        if allow_cloud is not True:
            return CLOUD_NOT_ALLOWED
        if self._edit_stage:
            if not self._manifest.admits(mode="edit", original_sha256=original_prompt_sha256):
                return JOB_NOT_REGISTERED
            self._original.set(original_prompt_sha256)
            return None
        if not admit_primary_job(
            self._manifest,
            self._controller.client.settings,
            mode=_ARM_GENERATION_MODE,
            original_sha256=original_prompt_sha256,
        ).admitted:
            return JOB_NOT_REGISTERED
        return None

    async def call_id(self, job_id: str, keyword_id: str) -> str:
        return await self._controller.resumed_call_id(
            escalation_call_id(self._call_prefix, job_id, keyword_id)
        )

    async def reservations(self, job_id: str) -> int | None:
        try:
            return int(
                await run_non_abandonable_thread(
                    self._controller.ledger.escalation_role_reservations, job_id, self._role
                )
            )
        except Exception:
            return None

    def booked_judge_calls(self, job_id: str) -> Mapping[str, tuple[str, str | None]]:
        return self._controller.ledger.edit_judge_calls(job_id)

    @asynccontextmanager
    async def session(self, seconds: float) -> AsyncIterator[None]:
        yield

    async def complete(
        self,
        request: ProviderRequest,
        validate: Callable[[Mapping[str, Any]], T],
        *,
        job_id: str,
        deadline: float,
        role_cap: int | None,
        seen: ReplyCapture,
    ) -> ProviderReply:
        if request.images and self._role != CLAUDE_REFERENCE_JUDGE_ROLE:
            # This adapter sends text only; the refusal precedes any ledger count.
            raise ProviderSetupError("the claude provider sends no images in this build")
        is_active = None
        images: list[ClaudeImage] = []
        if self._edit_stage:
            if (
                request.identity
                != JobIdentity(StageBinding(self._role, "edit"), self._original.get() or "")
                or self._original.get() is None
            ):
                raise ProviderSetupError("Claude edit planning requires its own reviewed job")

            def current() -> bool:
                return time.monotonic() < deadline and (
                    request.job_is_current is None or request.job_is_current()
                )

            is_active = current
            for image in request.images:
                if image.image_id is None or image.geometry is None:
                    raise ProviderSetupError("Claude reference judgement requires image metadata")
                images.append(
                    ClaudeImage(
                        image.label.replace("REFERENCE ", "REFERENCE:", 1),
                        image.image_id,
                        image.mime_type,
                        *image.geometry,
                        hashlib.sha256(image.data).hexdigest(),
                        image.data,
                    )
                )
        named_admission = None
        if self._named_role_cap is not None:
            if role_cap != self._named_role_cap:
                raise ProviderSetupError("Route A's job cap differs from its named grant")
            # The call does not carry the prompt digest ``admission_refusal`` checked, so it names
            # the share an unregistered job needs (``None`` unless the profile admits one).
            named_admission = ClaudeNamedSamAdmission(
                job_id,
                claude_window_budget_hash(self._controller.client.settings.ledger),
                self._manifest.sha256,
                self._controller.client.settings.unregistered_share_id,
            )
        stage_request = ClaudeStageRequest(
            role=self._role,
            call_id=request.call_id,
            prompt_revision=request.prompt_revision,
            system_text=request.system_text,
            user_text=request.user_text,
            schema=request.schema,
            images=tuple(images),
            call_timeout_seconds=request.call_timeout_seconds,
        )
        # The capture wrapper (route_a_reply_capture) keeps the raw reply the client discards.
        with capturing(seen):
            completion = await self._controller.complete(
                stage_request,
                validate,
                job_id=job_id,
                trigger=(
                    CLAUDE_PRIMARY_VLM_TRIGGER
                    if named_admission is None
                    else CLAUDE_NAMED_PRIMARY_TRIGGER
                ),
                deadline=deadline,
                role_cap=role_cap,
                named_sam=named_admission,
                is_active=is_active,
            )
        if self._role == CLAUDE_REFERENCE_JUDGE_ROLE:
            transfers = completion.receipt.get("images")
            if isinstance(transfers, (list, tuple)):
                seen.image_transfers = tuple(transfers)
        if is_active is not None and not is_active():
            raise PlannerProviderError(PlannerAttemptOutcome.DEADLINE_EXCEEDED, request_sent=True)
        return ProviderReply(
            completion.content,
            completion.sha256,
            completion.receipt.get("response_identity_verified") is True,
            request.call_id if self._edit_stage else None,
            completion.request_sha256 if self._edit_stage else None,
        )


# The open client of the task that holds a session (a context variable, so concurrent jobs sharing
# one provider never mix clients).
_CLIENT: contextvars.ContextVar[Any] = contextvars.ContextVar("vlm_provider_client", default=None)

VlmClientContext = Callable[[float, float], AbstractAsyncContextManager[Any]]


class LocalVlmProvider:
    """A configured VLM role of the profile behind the seam (an OpenAI-compatible deployment).

    ``client_context(shutdown_deadline, work_deadline)`` is the lease of an async client of the
    role (the managed pool's ``lease`` or an external client); the composition builds it, so the
    lifecycle (start on demand, stop when the stage's calls end) stays the pool's. No ledger or
    window exists; the per-job call count is the provider's own and the stage's
    ``max_calls_per_job`` still bounds it. Text only for now.
    """

    provider_id = PROVIDER_LOCAL
    metered = False
    arm = None

    def __init__(
        self,
        *,
        model_id: str,
        vlm_stage: str,
        client_context: VlmClientContext,
        cleanup_timeout_seconds: float,
        call_prefix: str,
        drain: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self.model_id = model_id
        self.vlm_stage = vlm_stage
        self._client_context = client_context
        self._cleanup_timeout = cleanup_timeout_seconds
        self._call_prefix = call_prefix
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
        return escalation_call_id(self._call_prefix, job_id, keyword_id)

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
        request: ProviderRequest,
        validate: Callable[[Mapping[str, Any]], T],
        *,
        job_id: str,
        deadline: float,
        role_cap: int | None,
        seen: ReplyCapture,
    ) -> ProviderReply:
        from image_correction.qwen_client import QwenClientError

        if request.images:
            # This adapter sends text only; the refusal precedes any count.
            raise ProviderSetupError("the local provider sends no images in this build")
        client = _CLIENT.get()
        if client is None:
            raise ProviderSetupError("the VLM role has no open session")
        remaining = deadline - asyncio.get_running_loop().time()
        if remaining <= 0:
            raise PlannerProviderError(PlannerAttemptOutcome.DEADLINE_EXCEEDED)
        if not admits(self._counts.get(job_id, 0) + 1, role_cap):
            # The stage checks the cap first; this is the provider's own backstop (the ledger's
            # role cap has no counterpart for an unmetered provider). ``None`` is no cap, ``0``
            # refuses every call (decisions 315, 457).
            raise ProviderSetupError("the VLM role is at its per-job cap")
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


@dataclass(frozen=True, slots=True)
class ProviderBuild:
    """What a stage hands the registry to compose its provider: the stage's own names, taken from
    its profile block (``model_id`` always; the Claude arm values or the local role as the family
    needs them). ``managed_clients`` and ``ledger`` are the process's shared resources."""

    model_id: str
    call_prefix: str
    # The Claude role the stage implements (a code constant of the stage) and the arm values its
    # profile block states (``arm_role`` must equal the role; ``window_key`` the arm's decision).
    claude_role: ClaudeCallRole | None = None
    arm_role: str | None = None
    window_key: str | None = None
    vlm_stage: str | None = None
    managed_clients: Any = None
    ledger: ClaudeCallLedger | None = None
    # The Gemini stage the call belongs to (a code constant of the stage; the profile's
    # ``gemini_vlm.stages`` must list it).
    gemini_stage: str | None = None
    backend_role: str | None = None
    stage_identity: StageBinding | None = None
    backend_member_index: int | None = None


ProviderFactory = Callable[[Any, ProviderBuild], VlmProvider]
# The planner with its repair calls, its fresh calls and its fresh calls after a refusal.
PlannerFactory = Callable[["ResolvedRuntimeSettings"], tuple["PlannerProvider", int, int, int]]


@dataclass(frozen=True, slots=True)
class ProviderEntry:
    """One registry row: what the family is and how to compose it (``factory`` is ``None`` when
    this build has no adapter)."""

    provider_id: str
    cloud: bool
    metered: bool
    factory: ProviderFactory | None
    edit_catalogue_role: str | None = None
    planner_factory: PlannerFactory | None = None


def _claude_factory(resolved: Any, build: ProviderBuild) -> VlmProvider:
    from image_correction.claude_arm_manifest import (
        load_arm_job_manifest,
        load_named_primary_manifest,
    )
    from image_correction.claude_client import official_claude_client
    from image_correction.claude_escalation import escalation_controller_from_settings
    from image_correction.route_a_reply_capture import capturing_client_factory

    claude = resolved.settings.claude
    if (
        build.claude_role is None
        or claude is None
        or (build.ledger is None and build.claude_role not in CLAUDE_EDIT_PLANNING_ROLES)
    ):
        raise ClaudeSetupError(
            "a claude provider needs the Claude profile, its ledger and the stage's Claude role"
        )
    # The wrapper keeps the raw reply of a failed call for the evidence (route_a_reply_capture);
    # the client itself, the transport and the ledger are the ones every Claude role uses.
    controller = escalation_controller_from_settings(
        resolved,
        build.claude_role,
        client_factory=capturing_client_factory(official_claude_client, claude.model_id),
        ledger=build.ledger,
    )
    if controller is None:
        raise ClaudeSetupError("the stage's Claude role is not enabled by the profile")
    manifest = (
        load_named_primary_manifest(resolved.project_paths, claude)
        if build.claude_role == CLAUDE_CONCEPT_SELECT_ROLE
        and claude.escalation.named_primary_roles is not None
        else load_arm_job_manifest(
            resolved.project_paths, claude.escalation.primary_vlm_arm, ArmLimits.of(claude)
        )
    )
    return ClaudeVlmProvider(
        controller=controller,
        manifest=manifest,
        role=build.claude_role,
        call_prefix=build.call_prefix,
        model_id=build.model_id,
        window_key=build.window_key,
        arm_role=build.arm_role,
    )


def _local_factory(resolved: Any, build: ProviderBuild) -> VlmProvider:
    return local_provider_from_settings(
        resolved,
        vlm_stage=build.vlm_stage,
        model_id=build.model_id,
        call_prefix=build.call_prefix,
        managed_clients=build.managed_clients,
        backend_role=build.backend_role,
    )


def _gemini_factory(resolved: Any, build: ProviderBuild) -> VlmProvider:
    block = resolved.settings.gemini_vlm
    if build.window_key is not None and (
        block is None or block.window.authorizing_decision != build.window_key
    ):
        raise ProviderSetupError("Gemini selector window does not match its grant")
    # Lazy: the module imports ``google-genai``; a missing SDK is a setup refusal, not an
    # ImportError at registry import.
    try:
        from image_correction.gemini_vlm_provider import gemini_provider_from_settings
    except ModuleNotFoundError as error:
        if (error.name or "").split(".")[0] not in {"google", "httpx"}:
            raise
        raise ProviderSetupError(
            "vlm_gemini_sdk_unavailable: the google-genai SDK cannot be imported"
        ) from None
    return gemini_provider_from_settings(
        resolved,
        stage=build.gemini_stage,
        model_id=build.model_id,
        call_prefix=build.call_prefix,
    )


def _openai_factory(resolved: Any, build: ProviderBuild) -> VlmProvider:
    from image_correction.openai_vlm_provider import openai_provider_from_settings

    return openai_provider_from_settings(resolved, build)


def _openai_planner_factory(
    resolved: ResolvedRuntimeSettings,
) -> tuple[PlannerProvider, int, int, int]:
    from image_correction.openai_requirement_provider import OpenAIRequirementPlannerProvider

    planner = OpenAIRequirementPlannerProvider(resolved)
    counts = planner.attempts
    return (
        planner,
        counts.repair_attempts,
        counts.fresh_attempts,
        counts.fresh_attempts_after_safety_block,
    )


# Protocol-bound registry of the families. The keys are the current ids of
# ``vlm_provider_ids``; a row without a factory is refused, never substituted.
VLM_PROVIDERS: Final[Mapping[str, ProviderEntry]] = MappingProxyType(
    {
        PROVIDER_LOCAL: ProviderEntry(
            PROVIDER_LOCAL, cloud=False, metered=False, factory=_local_factory
        ),
        PROVIDER_CLAUDE: ProviderEntry(
            PROVIDER_CLAUDE,
            cloud=True,
            metered=True,
            factory=_claude_factory,
            edit_catalogue_role=CLAUDE_EDIT_CONCEPT_SELECT_ROLE,
        ),
        PROVIDER_GEMINI: ProviderEntry(
            PROVIDER_GEMINI,
            cloud=True,
            metered=True,
            factory=_gemini_factory,
            edit_catalogue_role=GEMINI_EDIT_CONCEPT_STAGE,
        ),
        PROVIDER_OPENAI: ProviderEntry(
            PROVIDER_OPENAI,
            cloud=True,
            metered=True,
            factory=_openai_factory,
            edit_catalogue_role="edit_concept_select",
            planner_factory=_openai_planner_factory,
        ),
    }
)


def provider_entry(provider_id: object, *, field: str = "provider_id") -> ProviderEntry:
    """The registry row of a current provider id; a retired or unknown id is refused."""

    current = profile_provider_id(provider_id, field=field)
    entry = VLM_PROVIDERS.get(current)
    if entry is None:  # pragma: no cover - the vocabulary and the registry are pinned together
        raise ProviderIdError(f"vlm_provider_unknown: {field} {current!r}")
    return entry


def provider_from_registry(
    provider_id: object, resolved: Any, build: ProviderBuild, *, field: str = "provider_id"
) -> VlmProvider:
    """Compose the provider a stage's profile names; nothing starts and no credential is read here.

    There is no fallback: a family without an adapter in this build is refused by name.
    """

    entry = provider_entry(provider_id, field=field)
    if entry.factory is None:
        raise ProviderSetupError(
            f"{UNAVAILABLE_CODE}: {field} {entry.provider_id!r} has no adapter in this build"
        )
    return entry.factory(resolved, build)


def local_provider_from_settings(
    resolved: Any,
    *,
    vlm_stage: str | None,
    model_id: str,
    call_prefix: str,
    managed_clients: Any = None,
    backend_role: str | None = None,
) -> LocalVlmProvider:
    """The ``local`` provider of a profile: the lease of its configured VLM role's client.

    The same composition the prompt enhancer uses: a managed role leases the shared pool the
    planner already owns (one server, started on demand and released when the stage's calls end),
    an external role opens its own client. Nothing is started here and no credential is read.
    The role's configured model must be the one the stage's profile block names.
    """

    from image_correction.qwen_client import (
        async_managed_qwen_client_pool_from_settings,
        async_qwen_client_from_settings,
    )
    from image_correction.vlm_backends import local_backend_override
    from image_correction.vlm_selection import (
        backend_descriptor,
        connection_payload,
        identity_digest,
        role_settings,
    )

    planner = resolved.settings.requirement_planner
    if vlm_stage not in LOCAL_VLM_STAGES or planner is None:
        # The planner profile owns the cleanup budget of every VLM lease (as for the enhancer).
        raise ProviderSetupError("a local VLM provider needs vlm_stage and requirement_planner")
    stage: VlmStageRole = vlm_stage  # type: ignore[assignment]
    override = (
        None
        if backend_role is None
        else local_backend_override(resolved.settings, backend_role, stage)
    )
    selected = role_settings(resolved, stage, backend_role=override)
    vlm = selected.settings.vlm
    descriptor = (
        None
        if vlm is None
        else (
            vlm.descriptor(stage)
            if override is None
            else backend_descriptor(selected.settings, stage, override)
        )
    )
    if descriptor is None or descriptor.model_id != model_id:
        raise ProviderSetupError("the stage model is not the model of its vlm role")
    vision = selected.settings.require_vision()
    drain: Callable[[], Awaitable[None]] | None = None
    context: VlmClientContext
    if vision.deployment_mode == "managed_local":
        if managed_clients is None:
            raise ProviderSetupError("a managed vlm role needs the shared managed pool")
        if managed_clients.connection_digest != identity_digest(connection_payload(vision)):
            raise ProviderSetupError("the managed pool serves another VLM connection")
        clients = async_managed_qwen_client_pool_from_settings(
            selected, pool=managed_clients.pool, stage=stage, backend_role=override
        )
        if clients.cleanup_reserve_seconds >= planner.cleanup_timeout_seconds:
            raise ProviderSetupError("the planner cleanup budget cannot hold the pool teardown")
        context, drain = clients.lease, clients.drain_cleanup
    else:

        @asynccontextmanager
        async def external(_shutdown: float, _work: float) -> AsyncIterator[Any]:
            async with async_qwen_client_from_settings(
                selected, stage=stage, backend_role=override
            ) as client:
                yield client

        context = external
    return LocalVlmProvider(
        model_id=model_id,
        vlm_stage=stage,
        client_context=context,
        cleanup_timeout_seconds=planner.cleanup_timeout_seconds,
        call_prefix=call_prefix,
        drain=drain,
    )


__all__ = [
    "UNAVAILABLE_CODE",
    "VLM_PROVIDERS",
    "ArmIdentity",
    "ClaudeVlmProvider",
    "LocalVlmProvider",
    "ProviderBuild",
    "ProviderEntry",
    "ProviderImage",
    "ProviderReply",
    "ProviderRequest",
    "ProviderSetupError",
    "VlmClientContext",
    "VlmProvider",
    "local_provider_from_settings",
    "provider_entry",
    "provider_from_registry",
]
