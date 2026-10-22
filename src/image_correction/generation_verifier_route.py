"""R3-GEN-VERIFIER-SELECT: which verifier judges a generated candidate, and what a job records.

The route is the profile's ``verification.provider_id`` and nothing else. ``qwen`` keeps the one
shared local verifier. ``claude-api`` is the primary Haiku arm's verification (decision 412): one
verifier per job whose transport carries the job id and the arm label ``primary_vlm_route``, so
every call is counted in the arm window ledger (role ``verification_primary``). There is no
fallback in either direction: a Claude failure leaves the candidate unverified and never reaches
the Qwen verifier, and the Qwen route never reaches the cloud. A job that is not cloud-permitted
or not in the arm's pre-registered manifest gets a verifier that refuses every candidate before
the ledger is touched. The per-job record is what ``job.json`` carries, so a reader can check the
route without reading the run's arm file.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, Protocol

from image_correction.claude_arm_manifest import ArmJobManifest
from image_correction.claude_capabilities import ClaudeSetupError
from image_correction.claude_settings import (
    CLAUDE_PRIMARY_VERIFY_ROLE,
    CLAUDE_PRIMARY_VLM_TRIGGER,
    CLAUDE_PROVIDER_ID,
)
from image_correction.claude_visual_transport import (
    ClaudeVisualEscalationBinding,
    ClaudeVisualVerifierTransport,
)
from image_correction.resources import run_non_abandonable_thread
from image_correction.visual_verifier import (
    GenerationVerificationReport,
    GenerationVerificationRequest,
    VisualVerifier,
    VisualVerifierError,
    VisualVerifierSettings,
)

if TYPE_CHECKING:
    from image_correction.claude_call_ledger import ClaudeCallLedger
    from image_correction.claude_escalation import ClaudeEscalationController
    from image_correction.config import ResolvedRuntimeSettings

# Protocol-bound record vocabulary (``job.json`` ``record["verifier"]``).
VERIFIER_ROUTE_LOCAL: Final = "local"
VERIFIER_ROUTE_PRIMARY_CLOUD: Final = "primary_cloud"
# The manifest job mode of a generation job (the merged step's ``MergedMode`` value).
ARM_GENERATION_MODE: Final = "generate"
# Closed refusal codes of a job the arm will not verify (never a verdict, never a fallback).
REFUSAL_CLOUD_NOT_ALLOWED: Final = "claude_cloud_not_allowed"
REFUSAL_JOB_NOT_REGISTERED: Final = "arm_job_not_registered"


class GenerationVerifier(Protocol):
    """What the acceptance driver needs of a verifier: one bounded call on one candidate."""

    async def verify_generation_live(
        self, request: GenerationVerificationRequest, *, deadline_monotonic: float | None = None
    ) -> GenerationVerificationReport: ...


@dataclass(slots=True)
class VerifierJobRecord:
    """The verifier identity of one job and the calls it made (accumulated across accepts).

    ``calls_dispatched`` counts calls handed to the verifier (a refused or preflight-failed
    candidate is still a call the driver made); ``calls_ok`` those that returned a validated
    report; ``ledger_calls`` is the arm ledger's own count of the job's calls (the billed truth,
    ``None`` when the ledger could not be read). ``arm_id`` and ``window_decision`` name the arm
    window of the cloud route and are ``None`` on the local route.
    """

    provider_id: str
    model_id: str
    route: str
    arm_id: str | None = None
    window_decision: str | None = None
    calls_dispatched: int = 0
    calls_ok: int = 0
    ledger_calls: int | None = None
    refusal: str | None = None

    def as_record(self) -> dict[str, Any]:
        """The ``job.json`` block: the same seven keys on both routes (null window on local)."""

        record: dict[str, Any] = {
            "provider_id": self.provider_id,
            "model_id": self.model_id,
            "route": self.route,
            "calls_dispatched": self.calls_dispatched,
            "calls_ok": self.calls_ok,
            "arm_id": self.arm_id,
            "window_decision": self.window_decision,
        }
        if self.route == VERIFIER_ROUTE_PRIMARY_CLOUD:
            record["ledger_calls"] = self.ledger_calls
            if self.refusal is not None:
                record["refusal"] = self.refusal
        return record


class _CountingVerifier:
    """Counts the calls and reports of one job around the verifier that serves them."""

    def __init__(self, inner: GenerationVerifier, record: VerifierJobRecord) -> None:
        self._inner = inner
        self._record = record

    async def verify_generation_live(
        self, request: GenerationVerificationRequest, *, deadline_monotonic: float | None = None
    ) -> GenerationVerificationReport:
        self._record.calls_dispatched += 1
        report = await self._inner.verify_generation_live(
            request, deadline_monotonic=deadline_monotonic
        )
        self._record.calls_ok += 1
        return report


class RefusedGenerationVerifier:
    """Refuses every candidate of a job the arm does not verify; makes no call at all."""

    def __init__(self, code: str, message: str) -> None:
        self._code = code
        self._message = message

    async def verify_generation_live(
        self, request: GenerationVerificationRequest, *, deadline_monotonic: float | None = None
    ) -> GenerationVerificationReport:
        raise VisualVerifierError(self._code, self._message)


class GenerationVerifierSource(Protocol):
    """Per-job verifier access; the record outlives the session so a reseed round adds to it."""

    def new_record(self) -> VerifierJobRecord: ...

    def session(
        self,
        *,
        job_id: str,
        allow_cloud: bool,
        original_prompt_sha256: str,
        record: VerifierJobRecord,
    ) -> AbstractAsyncContextManager[GenerationVerifier]: ...


class LocalGenerationVerifierSource:
    """The ``qwen`` route: the one shared local verifier, never the cloud."""

    def __init__(self, verifier: GenerationVerifier, *, provider_id: str, model_id: str) -> None:
        self._verifier = verifier
        self._provider_id = provider_id
        self._model_id = model_id

    def new_record(self) -> VerifierJobRecord:
        return VerifierJobRecord(self._provider_id, self._model_id, VERIFIER_ROUTE_LOCAL)

    @asynccontextmanager
    async def session(
        self,
        *,
        job_id: str,
        allow_cloud: bool,
        original_prompt_sha256: str,
        record: VerifierJobRecord,
    ) -> AsyncIterator[GenerationVerifier]:
        yield _CountingVerifier(self._verifier, record)


@dataclass(frozen=True, slots=True)
class ClaudeArmVerifierSettings:
    """The validated inputs of the arm verifier, resolved once at composition."""

    verifier: VisualVerifierSettings
    arm_id: str
    authorizing_decision: str
    project_root: Path = field(repr=False)


class ClaudeArmGenerationVerifierSource:
    """The ``claude-api`` route: the primary Haiku arm's verification (decision 412).

    One ``ClaudeVisualVerifierTransport`` per job (its binding names the job and the arm label),
    closed when the session ends, whatever the outcome. The controller, and so the ledger and its
    arm window, is shared with the rest of the arm; no admission rule is added here.
    """

    def __init__(
        self,
        controller: ClaudeEscalationController,
        manifest: ArmJobManifest,
        settings: ClaudeArmVerifierSettings,
    ) -> None:
        if not controller.allows(CLAUDE_PRIMARY_VERIFY_ROLE):
            raise ClaudeSetupError("the primary arm's verification is not enabled by the profile")
        verifier = settings.verifier
        if (
            verifier.verifier_provider_id != CLAUDE_PROVIDER_ID
            or verifier.verifier_model_id != controller.model_id
            or verifier.protocol != "observation_first_v1"
        ):
            raise ClaudeSetupError("the primary arm's verifier identity does not match")
        admission = controller.arm_admission()
        if (
            manifest.authorizing_decision != admission.authorizing_decision
            or settings.authorizing_decision != admission.authorizing_decision
            or settings.arm_id != admission.arm_id
        ):
            raise ClaudeSetupError("the arm job manifest names another authorizing decision")
        self._controller = controller
        self._manifest = manifest
        self._settings = settings

    def new_record(self) -> VerifierJobRecord:
        verifier = self._settings.verifier
        return VerifierJobRecord(
            verifier.verifier_provider_id,
            verifier.verifier_model_id,
            VERIFIER_ROUTE_PRIMARY_CLOUD,
            arm_id=self._settings.arm_id,
            window_decision=self._settings.authorizing_decision,
        )

    @asynccontextmanager
    async def session(
        self,
        *,
        job_id: str,
        allow_cloud: bool,
        original_prompt_sha256: str,
        record: VerifierJobRecord,
    ) -> AsyncIterator[GenerationVerifier]:
        refusal: tuple[str, str] | None = None
        if allow_cloud is not True:
            refusal = (REFUSAL_CLOUD_NOT_ALLOWED, "Request policy forbids cloud verification.")
        elif not self._manifest.admits(
            mode=ARM_GENERATION_MODE, original_sha256=original_prompt_sha256
        ):
            refusal = (REFUSAL_JOB_NOT_REGISTERED, "The job is not in the arm's job manifest.")
        if refusal is not None:
            # Before any ledger access or transport: nothing is reserved and nothing is sent.
            record.refusal = refusal[0]
            yield RefusedGenerationVerifier(*refusal)
            return
        transport = ClaudeVisualVerifierTransport(
            self._controller.client,
            None,
            allow_cloud=True,
            escalation=ClaudeVisualEscalationBinding(
                self._controller, job_id, CLAUDE_PRIMARY_VLM_TRIGGER, CLAUDE_PRIMARY_VERIFY_ROLE
            ),
        )
        try:
            verifier = VisualVerifier(
                self._settings.project_root, self._settings.verifier, transport
            )
            yield _CountingVerifier(verifier, record)
        finally:
            transport.close()
            record.ledger_calls = await self._ledger_calls(job_id)

    async def _ledger_calls(self, job_id: str) -> int | None:
        """The ledger's count of the job's arm verification calls; ``None`` when unreadable."""

        ledger = self._controller.ledger
        try:
            return int(
                await run_non_abandonable_thread(
                    ledger.escalation_role_calls, job_id, CLAUDE_PRIMARY_VERIFY_ROLE
                )
            )
        except Exception:
            return None


def claude_arm_verifier_source_from_settings(
    resolved: ResolvedRuntimeSettings, *, ledger: ClaudeCallLedger | None
) -> ClaudeArmGenerationVerifierSource:
    """The arm verifier of a profile whose ``verification.provider_id`` is ``claude-api``.

    Inert: no credential is read and nothing is sent here. A profile that does not admit the arm's
    verification, or a missing shared ledger, fails the composition (never a Qwen verifier).
    """

    from image_correction.claude_arm_manifest import load_arm_job_manifest
    from image_correction.claude_escalation import escalation_controller_from_settings
    from image_correction.claude_settings import ArmLimits
    from image_correction.visual_composition import claude_verifier_settings_from_runtime

    settings = resolved.settings
    claude = settings.claude
    if claude is None or ledger is None:
        raise ClaudeSetupError("the primary arm's verification needs the Claude profile and ledger")
    controller = escalation_controller_from_settings(
        resolved, CLAUDE_PRIMARY_VERIFY_ROLE, ledger=ledger
    )
    if controller is None:
        raise ClaudeSetupError("the primary arm's verification is not enabled by the profile")
    arm = claude.escalation.primary_vlm_arm
    if arm.authorizing_decision is None or arm.arm_id is None:
        raise ClaudeSetupError("the primary VLM arm is not declared")
    # The outer deadline is the profile's ``verification.timeout_seconds`` (validated not below the
    # Claude client's own deadline), not the client's.
    verifier = claude_verifier_settings_from_runtime(resolved, controller).model_copy(
        update={"timeout_seconds": settings.verification.timeout_seconds}
    )
    return ClaudeArmGenerationVerifierSource(
        controller,
        load_arm_job_manifest(resolved.project_paths, arm, ArmLimits.of(claude.escalation)),
        ClaudeArmVerifierSettings(
            verifier=verifier,
            arm_id=arm.arm_id,
            authorizing_decision=arm.authorizing_decision,
            project_root=resolved.project_paths.root,
        ),
    )


__all__ = [
    "ARM_GENERATION_MODE",
    "REFUSAL_CLOUD_NOT_ALLOWED",
    "REFUSAL_JOB_NOT_REGISTERED",
    "VERIFIER_ROUTE_LOCAL",
    "VERIFIER_ROUTE_PRIMARY_CLOUD",
    "ClaudeArmGenerationVerifierSource",
    "ClaudeArmVerifierSettings",
    "GenerationVerifier",
    "GenerationVerifierSource",
    "LocalGenerationVerifierSource",
    "RefusedGenerationVerifier",
    "VerifierJobRecord",
    "claude_arm_verifier_source_from_settings",
]
