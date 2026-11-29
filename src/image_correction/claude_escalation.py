"""Decision 236: explicit, budgeted, labelled escalation from the local VLM to Claude.

One controller serves every role. It admits a call only when ``policy.allow_cloud``,
``claude.escalation.enabled`` and the role switch are all on; audit is never admitted
(R-093, decision 202j). Budgets live in the shared Claude call ledger (per job, rolling
24 h, API-error stop) and the failure-rate window is persisted there too, so every
process and restart sees one state. Escalated output is validated by the same code as
local output; this module only transports and labels it.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, TypeVar

from image_correction.claude_call_ledger import (
    ClaudeArmAdmission,
    ClaudeCallLedger,
    ClaudeLedgerError,
    ClaudeNamedSamAdmission,
)
from image_correction.claude_capabilities import ClaudeSetupError
from image_correction.claude_client import (
    ClaudeClientFactory,
    ClaudeEscalationTicket,
    ClaudeImage,
    ClaudeStageClient,
    ClaudeStageCompletion,
    ClaudeStageRequest,
)
from image_correction.claude_settings import (
    CLAUDE_ARM_ROLES,
    CLAUDE_COUNT_ROLE,
    CLAUDE_ESCALATION_CALL_ROLES,
    CLAUDE_NAMED_PRIMARY_TRIGGER,
    CLAUDE_PRIMARY_REWRITE_ROLE,
    CLAUDE_PRIMARY_VLM_ROLE,
    CLAUDE_PRIMARY_VLM_TRIGGER,
    CLAUDE_PROVIDER_ID,
    CLAUDE_RUNTIME_REVISION,
    ArmLimits,
    ClaudeCallRole,
    ClaudeEscalationTrigger,
    ClaudeFallbackTrigger,
    escalation_label_admitted,
)

if TYPE_CHECKING:
    from image_correction.config import ResolvedRuntimeSettings
    from image_correction.secrets import SecretLoader
    from image_correction.vlm_selection import SameIntentSettings

T = TypeVar("T")
_LOG = logging.getLogger(__name__)


class ClaudeEscalationController:
    """Single choke point for escalation admission, window routing and outcomes."""

    def __init__(
        self, client: ClaudeStageClient, ledger: ClaudeCallLedger, *, allow_cloud: bool
    ) -> None:
        if not isinstance(client, ClaudeStageClient) or not isinstance(ledger, ClaudeCallLedger):
            raise TypeError("Claude escalation needs a stage client and its call ledger")
        if allow_cloud is not True or not client.settings.escalation.enabled:
            raise ClaudeSetupError("Claude escalation requires allow_cloud and an enabled profile")
        # The client sends claude.model_id, so a split label would misname the billed model
        # (316(3)); refuse it even if the settings were swapped after validation.
        if client.settings.escalation.model_id != client.settings.model_id:
            raise ClaudeSetupError("Claude escalation model_id must equal claude.model_id")
        self._client = client
        self._ledger = ledger
        self._settings = client.settings.escalation

    def __repr__(self) -> str:
        return f"ClaudeEscalationController(model={self.model_id!r}, credentials=<redacted>)"

    @property
    def provider_id(self) -> str:
        return CLAUDE_PROVIDER_ID

    @property
    def model_id(self) -> str:
        # The escalation's own model; __init__ refuses one that differs from the client's.
        return self._settings.model_id

    @property
    def runtime_revision(self) -> str:
        return CLAUDE_RUNTIME_REVISION

    @property
    def client(self) -> ClaudeStageClient:
        return self._client

    @property
    def ledger(self) -> ClaudeCallLedger:
        return self._ledger

    def allows(self, role: str) -> bool:
        """The role switch is on (audit is never admitted)."""

        return self._settings.allows(role)

    def per_request(self, role: str) -> bool:
        """Trigger (a) applies to this role (never to a primary role: count or the VLM arm)."""

        return (
            role != CLAUDE_COUNT_ROLE
            and role not in CLAUDE_ARM_ROLES
            and self.allows(role)
            and self._settings.triggers.per_request.enabled
        )

    def repair_attempts(self, role: str) -> int:
        """Strict Claude repairs the profile allows for this role (0 or 1).

        The fallback roles take the per-request trigger's value; the primary VLM arm has no
        trigger and carries its own (``primary_vlm_arm.repair_attempts``).
        """

        if role == CLAUDE_PRIMARY_VLM_ROLE:
            repairs = self._settings.primary_vlm_arm.repair_attempts
            return repairs if self.allows(role) and repairs is not None else 0
        if role in CLAUDE_ARM_ROLES:
            # The arm's verification has no repair path (R3-GEN-VERIFIER-SELECT, Q3).
            return 0
        return self._settings.triggers.per_request.repair_attempts if self.per_request(role) else 0

    def arm_admission(self) -> ClaudeArmAdmission:
        """The window of the primary VLM arm, from the validated profile (decision 412)."""

        arm = self._settings.primary_vlm_arm
        if (
            not self.allows(CLAUDE_PRIMARY_VLM_ROLE)
            or arm.authorizing_decision is None
            or arm.arm_id is None
            or arm.job_manifest_sha256 is None
        ):
            raise ClaudeSetupError("the primary VLM arm is not enabled by the profile")
        # ``max_window_calls`` may be ``None``: an explicit null is a window with no limit.
        limits = ArmLimits.of(self._client.settings)
        try:
            return ClaudeArmAdmission(
                arm.authorizing_decision,
                arm.arm_id,
                arm.max_window_calls,
                limits.sha256(),
                arm.job_manifest_sha256,
                limits.ledger_path,
                limits.granted_roles,
            )
        except ClaudeLedgerError:
            raise ClaudeSetupError("the primary VLM arm window is not authorized") from None

    async def window_route(self, job_id: str, role: ClaudeCallRole) -> ClaudeFallbackTrigger | None:
        """Trigger (b): ``failure_rate_window`` when the persisted window routes this job.

        A ledger refusal keeps the job local (no cloud call) and is logged without content.
        """

        window = self._settings.triggers.failure_rate_window
        if (
            role == CLAUDE_COUNT_ROLE
            or role in CLAUDE_ARM_ROLES
            or not self.allows(role)
            or not window.enabled
        ):
            return None
        try:
            routed = await self._ledger.aroute_escalation_job(job_id, window)
        except ClaudeLedgerError:
            _LOG.warning("Claude escalation window routing refused; the job stays local")
            return None
        return "failure_rate_window" if routed else None

    async def resumed_call_id(self, call_id: str) -> str:
        """``call_id``, or its deterministic replacement when a resume exempted the original.

        A ledger refusal returns ``call_id`` unchanged, so reserving it fails closed.
        """

        try:
            return await self._ledger.aresumed_escalation_call_id(call_id)
        except ClaudeLedgerError:
            return call_id

    async def record_local(self, job_id: str, role: ClaudeCallRole, *, failed: bool) -> None:
        """Record one bounded local outcome; a refusal only weakens trigger (b)."""

        if not self.allows(role) or role in CLAUDE_ARM_ROLES:
            # An arm call has no local attempt before it, so no local outcome exists to record.
            return
        try:
            await self._ledger.arecord_local_outcome(job_id, role, failed)
        except ClaudeLedgerError:
            _LOG.warning("Claude escalation could not record a local outcome")

    async def complete(
        self,
        request: ClaudeStageRequest,
        validator: Callable[[Mapping[str, Any]], T],
        *,
        job_id: str,
        trigger: ClaudeEscalationTrigger,
        deadline: float | None = None,
        role_cap: int | None = None,
        named_sam: ClaudeNamedSamAdmission | None = None,
    ) -> ClaudeStageCompletion[T]:
        if request.role not in CLAUDE_ESCALATION_CALL_ROLES or not self.allows(request.role):
            raise ClaudeSetupError("Claude escalation role is not admitted by the profile")
        if not escalation_label_admitted(request.role, trigger):
            raise ClaudeSetupError("Claude escalation label does not admit the call role")
        arm = self.arm_admission() if trigger == CLAUDE_PRIMARY_VLM_TRIGGER else None
        ticket = ClaudeEscalationTicket(job_id, trigger, role_cap, arm, named_sam)
        return await self._client.complete(request, validator, deadline=deadline, escalation=ticket)


def escalation_controller_from_settings(
    resolved: ResolvedRuntimeSettings,
    role: ClaudeCallRole,
    *,
    client_factory: ClaudeClientFactory | None = None,
    secret_loader: SecretLoader | None = None,
    ledger: ClaudeCallLedger | None = None,
) -> ClaudeEscalationController | None:
    """Compose the controller for ``role``, or ``None`` when the profile does not admit it.

    Inert: no credential is read and no request is sent until an escalated call.
    """

    settings = resolved.settings
    claude = settings.claude
    if (
        getattr(settings, "named_edit_verification", None) is not None
        or claude is None
        or not claude.enabled
        or settings.policy.allow_cloud is not True
        or not claude.escalation.allows(role)
    ):
        return None
    from image_correction.claude_runtime import claude_stage_client_from_settings

    owned = ledger or ClaudeCallLedger(resolved.project_paths, claude.ledger)
    client = claude_stage_client_from_settings(
        resolved, client_factory=client_factory, secret_loader=secret_loader, ledger=owned
    )
    return ClaudeEscalationController(client, owned, allow_cloud=settings.policy.allow_cloud)


def escalation_call_id(prefix: str, *parts: str) -> str:
    """Unique, content-free ledger call id: a fixed prefix plus a digest of the parts."""

    digest = hashlib.sha256("\x00".join(parts).encode("utf-8")).hexdigest()
    return f"{prefix}:{digest}"


@dataclass(frozen=True, slots=True)
class EscalatedRawResponse:
    """The ``request_inline_completion`` result shape the enhancer reads."""

    content: str
    sha256: str
    model_identity: str | None = None


class ClaudeEnhancementClient:
    """Inline-completion adapter so the enhancer runs its own checks on Claude output.

    Text-only: reference images are refused (their free-form labels have no qualified
    Claude mapping), so a generation request with references stays on the plain prompt.
    """

    def __init__(
        self,
        controller: ClaudeEscalationController,
        *,
        job_id: str,
        trigger: ClaudeFallbackTrigger,
        deadline: float | None = None,
    ) -> None:
        self._controller = controller
        self._job_id = job_id
        self._trigger = trigger
        self._deadline = deadline

    @property
    def planner_identity(self) -> tuple[str, str, str]:
        """Provider, model and runtime revision that author a candidate ledger."""

        return (
            self._controller.provider_id,
            self._controller.model_id,
            self._controller.runtime_revision,
        )

    async def request_inline_completion(
        self,
        *,
        system_text: str,
        user_text: str,
        images: Sequence[Any],
        owner_run_id: str,
        stage: str,
        response_schema: Mapping[str, Any],
        timeout_seconds: float | None = None,
    ) -> EscalatedRawResponse:
        if images:
            raise ClaudeSetupError("Claude enhancement escalation refuses reference images")
        request = ClaudeStageRequest(
            role="prompt_enhancement",
            call_id=escalation_call_id(
                "claude-escalation-enhance", self._job_id, owner_run_id, stage
            ),
            prompt_revision=stage,
            system_text=system_text,
            user_text=user_text,
            schema=response_schema,
        )
        deadline = self._deadline
        if timeout_seconds is not None:
            local_deadline = asyncio.get_running_loop().time() + timeout_seconds
            deadline = local_deadline if deadline is None else min(deadline, local_deadline)
        completed = await self._controller.complete(
            request, dict, job_id=self._job_id, trigger=self._trigger, deadline=deadline
        )
        # ClaudeClient refuses a response whose canonical model differs from this identity.
        return EscalatedRawResponse(completed.content, completed.sha256, self._controller.model_id)


# Protocol-bound call-id prefix of the decision-755 primary rewrite.
PRIMARY_REWRITE_CALL_PREFIX = "claude-primary-rewrite"


def claude_reference_images(images: Sequence[Any]) -> tuple[ClaudeImage, ...]:
    """Map the enhancer's reference attachments to Claude image parts (decision 755, D1).

    The label is ``REFERENCE:<n>`` with ``n`` the 1-based send order, the number the rewrite's
    ``image_references`` use; it never carries a caption or a user label (closed grammar).
    """

    return tuple(
        ClaudeImage(
            f"REFERENCE:{order}",
            item.image_id,
            item.media_type,
            item.width,
            item.height,
            item.sha256,
            item.data,
        )
        for order, item in enumerate(images, start=1)
    )


class ClaudePrimaryRewriteClient:
    """Decision 755: the image-aware primary Claude rewrite in a named window.

    The image-aware rewrite and its optional text-only verdict share the named primary role,
    the manifest admission and the ledger. The enhancer handles fallback to the plain prompt.
    """

    def __init__(
        self,
        controller: ClaudeEscalationController,
        manifest: Any,
        *,
        job_id: str,
        original_prompt_sha256: str,
        allow_cloud: bool,
        rewrite_stage: str,
        deadline: float | None = None,
        same_intent_stage: str | None = None,
        same_intent: SameIntentSettings | None = None,
    ) -> None:
        from image_correction.claude_call_ledger import claude_window_budget_hash

        grant = controller.client.settings.escalation.named_primary_roles
        if (
            grant is None
            or not grant.grants(CLAUDE_PRIMARY_REWRITE_ROLE)
            or grant.rewrite_max_calls_per_job is None
            or grant.rewrite_max_output_tokens is None
            or manifest.authorizing_decision != grant.authorizing_decision
            or manifest.sha256 != grant.job_manifest_sha256
        ):
            raise ClaudeSetupError("the named primary rewrite is not granted by the profile")
        self._controller = controller
        self._job_id = job_id
        self._original_sha256 = original_prompt_sha256
        self._allow_cloud = allow_cloud
        self._rewrite_stage = rewrite_stage
        self._same_intent = same_intent if same_intent is not None and same_intent.enabled else None
        self._same_intent_stage = same_intent_stage if self._same_intent is not None else None
        self._deadline = deadline
        attempts = controller.client.settings.attempts_per_call
        check_calls = self._same_intent.max_calls_per_job if self._same_intent is not None else 0
        self._role_cap = (grant.rewrite_max_calls_per_job + check_calls) * attempts
        self._projected_calls = (1 + check_calls) * attempts
        self._max_output_tokens = grant.rewrite_max_output_tokens
        self._admission = ClaudeNamedSamAdmission(
            job_id,
            claude_window_budget_hash(controller.client.settings.ledger),
            manifest.sha256,
        )
        self._manifest = manifest
        # Original and sent lineage of the images of the one call (no bytes).
        self.image_transfers: tuple[Mapping[str, object], ...] = ()

    @property
    def planner_identity(self) -> tuple[str, str, str]:
        return (
            self._controller.provider_id,
            self._controller.model_id,
            self._controller.runtime_revision,
        )

    def admission_refusal(self) -> str | None:
        """The closed code of a job this route may not serve, checked before any call."""

        if self._allow_cloud is not True:
            return "cloud_not_allowed"
        if not self._manifest.admits(mode="generate", original_sha256=self._original_sha256):
            return "job_not_registered"
        return None

    async def request_inline_completion(
        self,
        *,
        system_text: str,
        user_text: str,
        images: Sequence[Any],
        owner_run_id: str,
        stage: str,
        response_schema: Mapping[str, Any],
        timeout_seconds: float | None = None,
        max_output_tokens: int | None = None,
    ) -> EscalatedRawResponse:
        from image_correction.claude_client import transfer_entries
        from image_correction.resources import run_non_abandonable_thread

        rewrite = stage == self._rewrite_stage
        check = self._same_intent
        if not rewrite and (
            check is None
            or stage != self._same_intent_stage
            or images
            or max_output_tokens != check.max_output_tokens
        ):
            raise ClaudeSetupError("the named primary rewrite serves only the rewrite stage")
        refusal = self.admission_refusal()
        if refusal is not None:
            raise ClaudeSetupError(refusal)
        if len(images) > self._controller.client.settings.max_images:
            # Decision 755 (scenario 11): named, before any call id or row; never truncated and
            # never a text-only retry (``claude.max_images`` is ge 1, so Claude always sends some).
            raise ClaudeSetupError("images_over_provider_cap")
        if rewrite and check is not None:
            await run_non_abandonable_thread(
                self._controller.ledger.require_named_rewrite_capacity,
                self._controller.client.settings.escalation.budget,
                self._job_id,
                self._controller.client.max_priced_call(),
                self._projected_calls,
                self._role_cap,
            )
        parts = claude_reference_images(images)
        # The call id binds the texts and the image bytes, so a resumed call with other bytes
        # never reuses another call's reservation.
        call_id = await self._controller.resumed_call_id(
            escalation_call_id(
                PRIMARY_REWRITE_CALL_PREFIX,
                self._job_id,
                owner_run_id,
                stage,
                system_text,
                user_text,
                *(f"{part.label}\x01{part.image_id}\x01{part.sha256}" for part in parts),
            )
        )
        request = ClaudeStageRequest(
            role=CLAUDE_PRIMARY_REWRITE_ROLE,
            call_id=call_id,
            prompt_revision=stage,
            system_text=system_text,
            user_text=user_text,
            schema=response_schema,
            images=parts,
            max_output_tokens=self._max_output_tokens if rewrite else max_output_tokens,
        )
        deadline = self._deadline
        if timeout_seconds is not None:
            local_deadline = asyncio.get_running_loop().time() + timeout_seconds
            deadline = local_deadline if deadline is None else min(deadline, local_deadline)
        completed = await self._controller.complete(
            request,
            dict,
            job_id=self._job_id,
            trigger=CLAUDE_NAMED_PRIMARY_TRIGGER,
            deadline=deadline,
            role_cap=self._role_cap,
            named_sam=self._admission,
        )
        manifests = completed.receipt.get("images")
        if rewrite and isinstance(manifests, list):
            self.image_transfers = tuple(transfer_entries(manifests))
        return EscalatedRawResponse(completed.content, completed.sha256, self._controller.model_id)
