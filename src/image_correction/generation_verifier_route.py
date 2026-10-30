"""R3-GEN-VERIFIER-SELECT: which verifier judges a generated candidate, and what a job records.

The route is the profile's ``verification.provider_id`` and nothing else. ``local`` keeps the one
shared local verifier. ``claude`` is the primary Haiku arm's verification (decision 412): one
verifier per job whose transport carries the job id and the arm label ``primary_vlm_route``, so
every call is counted in the arm window ledger (role ``verification_primary``). There is no
fallback in either direction: a Claude failure leaves the candidate unverified and never reaches
the Qwen verifier, and the Qwen route never reaches the cloud. A job that is not cloud-permitted
or not in the arm's pre-registered manifest gets a verifier that refuses every candidate before
the ledger is touched. A verifier whose provider the profile's ``verification.attesting_providers``
does not list is refused the same way (decision 537): its verdict could never attest, so no call
is made and nothing is reserved; the candidate ends unverified (``verifier_not_listed``). The
per-job record is what ``job.json`` carries, so a reader can check the route without reading the
run's arm file.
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
from image_correction.image_transfer import ImageTransferLog
from image_correction.resources import run_non_abandonable_thread
from image_correction.verifier_attestation import VERIFIER_NOT_LISTED_REASON, verifier_may_attest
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
# Decision 537: the profile does not list the verifier's provider (the closed reason of the edit
# path, so a job record and a verdict name it the same way on both).
REFUSAL_VERIFIER_NOT_LISTED: Final = VERIFIER_NOT_LISTED_REASON
_NOT_LISTED_MESSAGE: Final = (
    "The verifier's provider is not listed in verification.attesting_providers."
)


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
    # One closed entry per call that ended in a ``VisualVerifierError`` (request id, code and the
    # closed reason behind it); never the exception message or any image bytes.
    failures: list[dict[str, str]] = field(default_factory=list)
    # The per-image transfer entries of both routes (stage, call id, original and transfer size
    # and sha256), read lazily from ``transfers`` for each request the job verified; the cloud
    # route's entries come from the Claude receipt ``images`` manifest.
    transfers: ImageTransferLog | None = field(default=None, repr=False, compare=False)
    request_ids: list[str] = field(default_factory=list, repr=False, compare=False)

    def image_transfers(self) -> list[dict[str, Any]]:
        if self.transfers is None:
            return []
        return [item for rid in self.request_ids for item in self.transfers.entries(rid)]

    def release(self) -> None:
        """Drop the transfer entries held in memory for this job's requests."""

        if self.transfers is not None:
            for rid in self.request_ids:
                self.transfers.discard(rid)

    def as_record(self) -> dict[str, Any]:
        """The ``job.json`` block: the same seven keys on both routes (null window on local).

        ``failures`` is added only when a call failed, ``refusal`` only when the job was refused.
        """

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
        if self.failures:
            record["failures"] = [dict(item) for item in self.failures]
        sent = self.image_transfers()
        if sent:
            record["image_transfers"] = sent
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
        if request.request_id not in self._record.request_ids:
            self._record.request_ids.append(request.request_id)
        try:
            report = await self._inner.verify_generation_live(
                request, deadline_monotonic=deadline_monotonic
            )
        except VisualVerifierError as error:
            entry = {"request_id": request.request_id, "code": error.code}
            if error.reason is not None:
                entry["reason"] = error.reason
            self._record.failures.append(entry)
            raise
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

    def __init__(
        self,
        verifier: GenerationVerifier,
        *,
        provider_id: str,
        model_id: str,
        attesting_providers: tuple[str, ...],
        transfers: ImageTransferLog | None = None,
    ) -> None:
        self._verifier = verifier
        self._provider_id = provider_id
        self._model_id = model_id
        # The profile's ``verification.attesting_providers`` (required: no default can attest).
        self._attesting_providers = attesting_providers
        self._transfers = transfers

    def new_record(self) -> VerifierJobRecord:
        return VerifierJobRecord(
            self._provider_id, self._model_id, VERIFIER_ROUTE_LOCAL, transfers=self._transfers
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
        if not verifier_may_attest(self._provider_id, self._attesting_providers):
            # Decision 537: a verdict that could never attest is not worth the verifier's time.
            record.refusal = REFUSAL_VERIFIER_NOT_LISTED
            yield RefusedGenerationVerifier(REFUSAL_VERIFIER_NOT_LISTED, _NOT_LISTED_MESSAGE)
            return
        yield _CountingVerifier(self._verifier, record)


@dataclass(frozen=True, slots=True)
class ClaudeArmVerifierSettings:
    """The validated inputs of the arm verifier, resolved once at composition."""

    verifier: VisualVerifierSettings
    arm_id: str
    authorizing_decision: str
    # The profile's ``verification.attesting_providers``; an unlisted ``claude`` spends no call.
    attesting_providers: tuple[str, ...]
    project_root: Path = field(repr=False)


class ClaudeArmGenerationVerifierSource:
    """The ``claude`` route: the primary Haiku arm's verification (decision 412).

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
        self._transfers = ImageTransferLog()

    def new_record(self) -> VerifierJobRecord:
        verifier = self._settings.verifier
        return VerifierJobRecord(
            verifier.verifier_provider_id,
            verifier.verifier_model_id,
            VERIFIER_ROUTE_PRIMARY_CLOUD,
            arm_id=self._settings.arm_id,
            window_decision=self._settings.authorizing_decision,
            transfers=self._transfers,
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
        if not verifier_may_attest(
            self._settings.verifier.verifier_provider_id, self._settings.attesting_providers
        ):
            refusal = (REFUSAL_VERIFIER_NOT_LISTED, _NOT_LISTED_MESSAGE)
        elif allow_cloud is not True:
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
            transfers=self._transfers,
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
    """The arm verifier of a profile whose ``verification.provider_id`` is ``claude``.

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
        load_arm_job_manifest(resolved.project_paths, arm, ArmLimits.of(claude)),
        ClaudeArmVerifierSettings(
            verifier=verifier,
            arm_id=arm.arm_id,
            authorizing_decision=arm.authorizing_decision,
            attesting_providers=settings.verification.attesting_providers,
            project_root=resolved.project_paths.root,
        ),
    )


__all__ = [
    "ARM_GENERATION_MODE",
    "REFUSAL_CLOUD_NOT_ALLOWED",
    "REFUSAL_JOB_NOT_REGISTERED",
    "REFUSAL_VERIFIER_NOT_LISTED",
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
