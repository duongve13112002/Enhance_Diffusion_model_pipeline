"""R3-REFVERIFY-B: the Claude reference verifier (decisions 454, 457, 477).

A synchronous ``ReferenceVerifyCallable`` for the profile value
``generation_pipeline.retrieval.reference_verification.provider_id = claude``. Every call goes
through the one ``ClaudeEscalationController`` choke point, so it is booked in the project ledger
under the primary-VLM arm window as the arm role ``reference_verify_primary`` (its own role: the
arm verifier's per-role ledger count never includes it, and the client does not treat a reference
as spatial evidence, so an EXIF-rotated reference is transposed, not refused).

Fail-closed invariant (an allowlist): a call is made only when the job allows cloud use, the job is
in the arm's pre-registered manifest and the verifier was built with the arm's controller and
manifest for a window that grants the role; a reply is returned only when the client proved the
answering model is the profile's. Every other case raises ``ReferenceVerifierError`` with a closed
code (``window_exhausted`` among them) and there is no fallback to the local verifier. Nothing in
this module touches the candidate verifier's trust: a reference verdict is never an attestation.

The verifier is called from a worker thread. Each call runs in its own event loop
(``asyncio.run``), so nothing is shared between jobs and nothing is left running afterwards: the
client closes its HTTP client inside the call and the loop is closed on return.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any, Final

from image_correction.call_limits import remaining
from image_correction.claude_arm_manifest import ARM_JOB_MODES, ArmJobManifest, admit_primary_job
from image_correction.claude_call_ledger import ClaudeNamedSamAdmission, claude_window_budget_hash
from image_correction.claude_capabilities import ClaudeSetupError
from image_correction.claude_client import (
    ClaudeClientFactory,
    ClaudeImage,
    ClaudeStageRequest,
    transfer_entries,
)
from image_correction.claude_escalation import ClaudeEscalationController, escalation_call_id
from image_correction.claude_settings import (
    CLAUDE_MODEL_MEMORY_ROLE,
    CLAUDE_NAMED_PRIMARY_TRIGGER,
    CLAUDE_NAMED_SAM_CONCEPT_TRIGGER,
    CLAUDE_PRIMARY_VLM_TRIGGER,
    CLAUDE_REFERENCE_VERIFY_ROLE,
    CLAUDE_SAM_CONCEPT_ROLE,
    ArmLimits,
    ClaudeCallRole,
)
from image_correction.concept_selection_schema import (
    CLOUD_NOT_ALLOWED,
    JOB_NOT_REGISTERED,
    WINDOW_EXHAUSTED,
)
from image_correction.generation_reference_verification import (
    ReferenceVerifierError,
    VerifierReply,
)
from image_correction.qwen_client import InlineImageAttachment
from image_correction.requirement_ledger import (
    PlannerAttemptOutcome,
    PlannerEscalationFailureCode,
)
from image_correction.requirement_planner import PlannerProviderError
from image_correction.verifier_attestation import verifier_may_attest
from image_correction.vlm_provider_ids import PROVIDER_CLAUDE

if TYPE_CHECKING:
    from image_correction.claude_call_ledger import ClaudeCallLedger
    from image_correction.config import ResolvedRuntimeSettings
    from image_correction.secrets import SecretLoader

# Protocol-bound ledger call-id prefix (a reference verification never shares a call id with the
# arm's other roles) and the manifest job mode of a generation job.
CALL_PREFIX: Final = "claude-reference-verify"
# The same, for the model-memory confirmation role (T-E2f): a distinct call-id family.
MODEL_MEMORY_CALL_PREFIX: Final = "claude-model-memory"
_ARM_GENERATION_MODE: Final = "generate"
# Protocol-bound attachment label of the generated image in a candidate-versus-reference call
# (the second look, decision 945): it keeps its own label beside the ``REFERENCE:`` ones.
CANDIDATE_LABEL: Final = "CANDIDATE"
# Protocol-bound prompt revision recorded with the call (the code-owned template ids name the text).
_PROMPT_REVISION: Final = "reference_verification"
# Protocol-bound closed failure codes (the verification record carries ``vlm_<code>``).
CODE_USD_BUDGET_EXHAUSTED: Final = "usd_budget_exhausted"
CODE_BUDGET_EXHAUSTED: Final = "budget_exhausted"
CODE_OUTPUT_TRUNCATED: Final = "output_truncated"
CODE_MODEL_UNVERIFIED: Final = "model_unverified"
CODE_SETUP_REFUSED: Final = "claude_setup_refused"
CODE_CLAUDE_FAILED: Final = "claude_failed"
_LEDGER_CODES: Final[Mapping[PlannerEscalationFailureCode, str]] = {
    PlannerEscalationFailureCode.ARM_WINDOW_EXHAUSTED: WINDOW_EXHAUSTED,
    PlannerEscalationFailureCode.USD_BUDGET_EXHAUSTED: CODE_USD_BUDGET_EXHAUSTED,
    PlannerEscalationFailureCode.BUDGET_EXHAUSTED: CODE_BUDGET_EXHAUSTED,
    PlannerEscalationFailureCode.OUTPUT_TRUNCATED: CODE_OUTPUT_TRUNCATED,
}
_OUTCOME_CODES: Final[Mapping[PlannerAttemptOutcome, str]] = {
    PlannerAttemptOutcome.DEADLINE_EXCEEDED: "deadline_exceeded",
    PlannerAttemptOutcome.RATE_LIMITED: "rate_limited",
    PlannerAttemptOutcome.SAFETY_BLOCKED: "safety_blocked",
    PlannerAttemptOutcome.PROVIDER_FAILURE: "provider_failure",
    PlannerAttemptOutcome.RESPONSE_FAILURE: "response_failure",
}


class ClaudeReferenceVerifier:
    """The metered Claude arm as a reference verifier: one counted call per verification call."""

    def __init__(
        self,
        *,
        controller: ClaudeEscalationController,
        manifest: ArmJobManifest,
        role: ClaudeCallRole = CLAUDE_REFERENCE_VERIFY_ROLE,
        call_prefix: str = CALL_PREFIX,
        candidate_image: bool = False,
        job_mode: str = _ARM_GENERATION_MODE,
        prompt_revision: str = _PROMPT_REVISION,
        named_sam_role_cap: int | None = None,
        named_primary_role_cap: int | None = None,
    ) -> None:
        # ``named_primary_role_cap`` (decision 755): the reference verifier booked in a named
        # window under the named primary grant, beside the planner and without the arm; only the
        # reference role of a generation job, with reference images, may take this branch (C5).
        # ``role``, ``call_prefix`` and ``candidate_image`` let the model-memory confirmation
        # (T-E2f) reuse this one image-capable choke point under its own ledger role; the defaults
        # are the reference verifier's, unchanged. ``candidate_image`` labels the one attached
        # image ``CANDIDATE`` (a generated image) instead of ``REFERENCE:<label>``. The sam
        # English-concept call (decision 555, 1B) is a text-only call of an edit job: it passes
        # ``job_mode`` ``edit`` and its own ``prompt_revision``.
        if role not in {
            CLAUDE_REFERENCE_VERIFY_ROLE,
            CLAUDE_MODEL_MEMORY_ROLE,
            CLAUDE_SAM_CONCEPT_ROLE,
        }:
            raise ClaudeSetupError("verifier serves only the reference, memory or concept role")
        if job_mode not in ARM_JOB_MODES:
            raise ClaudeSetupError("the arm job mode is unknown")
        if not controller.allows(role):
            raise ClaudeSetupError(f"the Claude {role} role is not enabled")
        if named_primary_role_cap is not None:
            primary = controller.client.settings.escalation.named_primary_roles
            if (
                named_sam_role_cap is not None
                or role != CLAUDE_REFERENCE_VERIFY_ROLE
                or job_mode != _ARM_GENERATION_MODE
                or candidate_image
                or named_primary_role_cap < 1
                or primary is None
                or not primary.grants(role)
                or manifest.authorizing_decision != primary.authorizing_decision
                or manifest.sha256 != primary.job_manifest_sha256
            ):
                raise ClaudeSetupError("the named primary job manifest does not grant this route")
        elif named_sam_role_cap is None:
            arm = controller.arm_admission()
            if role not in arm.granted_roles:
                raise ClaudeSetupError(f"the arm window does not grant the {role} role")
            if manifest.authorizing_decision != arm.authorizing_decision:
                raise ClaudeSetupError("the arm job manifest names another authorizing decision")
        else:
            grant = controller.client.settings.escalation.named_sam_concept
            if (
                role != CLAUDE_SAM_CONCEPT_ROLE
                or job_mode != "edit"
                or grant is None
                or manifest.authorizing_decision != grant.authorizing_decision
                or manifest.sha256 != grant.job_manifest_sha256
            ):
                raise ClaudeSetupError("the named SAM job manifest does not grant this route")
        self._controller = controller
        self._manifest = manifest
        self._role: ClaudeCallRole = role
        self._call_prefix = call_prefix
        self._candidate_image = candidate_image
        self._job_mode = job_mode
        self._prompt_revision = prompt_revision
        self._named_sam_role_cap = named_sam_role_cap
        self._named_primary_role_cap = named_primary_role_cap
        self.model_id = controller.model_id

    def admission_refusal(self, *, allow_cloud: bool, original_prompt_sha256: str) -> str | None:
        """The closed code of a job this verifier may not serve at all, else ``None``.

        Checked before any call, so a refused job reserves and sends nothing.
        """

        if allow_cloud is not True:
            return CLOUD_NOT_ALLOWED
        if not admit_primary_job(
            self._manifest,
            self._controller.client.settings,
            mode=self._job_mode,
            original_sha256=original_prompt_sha256,
        ).admitted:
            return JOB_NOT_REGISTERED
        return None

    def booked_calls(self, job_prefix: str) -> int:
        """Read-only: the window's reservations of this role under jobs starting ``job_prefix``."""

        return self._controller.ledger.escalation_role_reservations_under(job_prefix, self._role)

    def window_remaining(self) -> int | None:
        """Read-only: the calls the arm window still admits (``None``: no limit)."""

        if self._named_sam_role_cap is not None:
            return (
                self._controller.ledger.named_sam_remaining()
                // self._controller.client.settings.attempts_per_call
            )
        if self._named_primary_role_cap is not None:
            return (
                self._controller.ledger.named_role_remaining(self._role)
                // self._controller.client.settings.attempts_per_call
            )
        arm = self._controller.arm_admission()
        status = self._controller.ledger.arm_window_status(arm.authorizing_decision)
        if status is None:  # before first use the window is the profile's own
            return remaining(0, arm.ceiling)
        return status.remaining

    def __call__(
        self,
        *,
        system_text: str,
        user_text: str,
        images: Sequence[InlineImageAttachment],
        owner_run_id: str,
        response_schema: Mapping[str, Any],
        timeout_seconds: float,
        original_prompt_sha256: str | None = None,
        allow_cloud: bool = False,
    ) -> VerifierReply:
        named_sam = None
        if self._named_sam_role_cap is not None:
            if (
                images
                or original_prompt_sha256 is None
                or self.admission_refusal(
                    allow_cloud=allow_cloud, original_prompt_sha256=original_prompt_sha256
                )
                is not None
            ):
                raise ReferenceVerifierError(CODE_SETUP_REFUSED)
            named_sam = ClaudeNamedSamAdmission(
                owner_run_id,
                claude_window_budget_hash(self._controller.client.settings.ledger),
                self._manifest.sha256,
            )
        elif self._named_primary_role_cap is not None:
            # Decision 755: the job admission was checked before the stage ran (the returned
            # ``admission_refusal``, as on the arm); the ledger and client bind the grant again.
            # The call does not carry the prompt digest, so it names the share an unregistered job
            # needs (``None`` unless the profile admits one).
            named_sam = ClaudeNamedSamAdmission(
                owner_run_id,
                claude_window_budget_hash(self._controller.client.settings.ledger),
                self._manifest.sha256,
                self._controller.client.settings.unregistered_share_id,
            )
        # The call id binds everything that tells two calls of one job apart: the texts, the wire
        # ids and bytes of the images and the schema (its reference-id enum), so a refill call can
        # never reuse the reservation of the first-round call.
        digest = hashlib.sha256(
            "\x00".join(
                [
                    system_text,
                    user_text,
                    json.dumps(response_schema, sort_keys=True, separators=(",", ":")),
                    *(f"{item.label}\x01{item.image_id}\x01{item.sha256}" for item in images),
                ]
            ).encode()
        ).hexdigest()
        try:
            # A fresh event loop per call: no loop or client outlives it, and concurrent jobs
            # (each in its own worker thread) never share one.
            return asyncio.run(
                self._call(
                    system_text=system_text,
                    user_text=user_text,
                    images=images,
                    job_id=owner_run_id,
                    schema=response_schema,
                    timeout_seconds=timeout_seconds,
                    digest=digest,
                    named_sam=named_sam,
                )
            )
        except ReferenceVerifierError:
            raise
        except ClaudeSetupError:
            raise ReferenceVerifierError(CODE_SETUP_REFUSED) from None
        except Exception:
            raise ReferenceVerifierError(CODE_CLAUDE_FAILED) from None

    async def _call(
        self,
        *,
        system_text: str,
        user_text: str,
        images: Sequence[InlineImageAttachment],
        job_id: str,
        schema: Mapping[str, Any],
        timeout_seconds: float,
        digest: str,
        named_sam: ClaudeNamedSamAdmission | None,
    ) -> VerifierReply:
        controller = self._controller
        call_id = await controller.resumed_call_id(
            escalation_call_id(self._call_prefix, job_id, digest)
        )
        request = ClaudeStageRequest(
            role=self._role,
            call_id=call_id,
            prompt_revision=self._prompt_revision,
            system_text=system_text,
            user_text=user_text,
            schema=schema,
            images=tuple(
                ClaudeImage(
                    "CANDIDATE"
                    if self._candidate_image or item.label == CANDIDATE_LABEL
                    else f"REFERENCE:{item.label}",
                    item.image_id,
                    item.media_type,
                    item.width,
                    item.height,
                    item.sha256,
                    item.data,
                )
                for item in images
            ),
        )
        try:
            completion = await controller.complete(
                request,
                dict,
                job_id=job_id,
                trigger=(
                    CLAUDE_PRIMARY_VLM_TRIGGER
                    if named_sam is None
                    else CLAUDE_NAMED_PRIMARY_TRIGGER
                    if self._named_primary_role_cap is not None
                    else CLAUDE_NAMED_SAM_CONCEPT_TRIGGER
                ),
                deadline=asyncio.get_running_loop().time() + timeout_seconds,
                role_cap=(
                    self._named_primary_role_cap
                    if self._named_primary_role_cap is not None
                    else self._named_sam_role_cap
                ),
                named_sam=named_sam,
            )
        except PlannerProviderError as error:
            raise ReferenceVerifierError(
                _failure_code(error),
                () if error.response_sha256 is None else (error.response_sha256,),
                call_id=call_id,
            ) from None
        if completion.receipt.get("response_identity_verified") is not True:
            # The reply is bound to the call but the answering model is not proven the profile's.
            raise ReferenceVerifierError(
                CODE_MODEL_UNVERIFIED, (completion.sha256,), call_id=call_id
            )
        return VerifierReply(
            content=completion.content,
            sha256=completion.sha256,
            model=controller.model_id,
            image_transfers=_transfers(completion.receipt.get("images")),
            call_id=call_id,
        )


def _transfers(manifests: object) -> tuple[dict[str, Any], ...]:
    """The job-record transfer entries of the receipt's image manifests.

    A reference is sent in its displayed (EXIF-transposed) frame, so each entry also records the
    orientation tag the stored original carried; the original bytes stay unchanged."""

    if not isinstance(manifests, list):
        return ()
    return tuple(
        {**entry, "exif_orientation": manifest["exif_orientation"]}
        for entry, manifest in zip(transfer_entries(manifests), manifests, strict=True)
    )


def _failure_code(error: PlannerProviderError) -> str:
    """The closed code of a failed call: the ledger's budget label first, then the outcome."""

    if error.escalation_failure_code is not None:
        return _LEDGER_CODES[error.escalation_failure_code]
    return _OUTCOME_CODES.get(error.outcome, CODE_CLAUDE_FAILED)


def claude_reference_verifier_from_settings(
    resolved: ResolvedRuntimeSettings,
    *,
    ledger: ClaudeCallLedger | None,
    client_factory: ClaudeClientFactory | None = None,
    secret_loader: SecretLoader | None = None,
    role: ClaudeCallRole = CLAUDE_REFERENCE_VERIFY_ROLE,
    call_prefix: str = CALL_PREFIX,
    candidate_image: bool = False,
    job_mode: str = _ARM_GENERATION_MODE,
    prompt_revision: str = _PROMPT_REVISION,
) -> ClaudeReferenceVerifier:
    """The Claude reference verifier of a profile whose provider is ``claude``.

    Inert: no credential is read and nothing is sent here. A profile that does not admit the role,
    or a missing shared ledger, fails the composition (never a local verifier). ``client_factory``
    and ``secret_loader`` are the seams of the Claude transport (tests inject labelled doubles).
    """

    from image_correction.claude_arm_manifest import (
        load_arm_job_manifest,
        load_named_primary_manifest,
        load_named_sam_manifest,
    )
    from image_correction.claude_escalation import escalation_controller_from_settings

    if role != CLAUDE_SAM_CONCEPT_ROLE and not verifier_may_attest(
        PROVIDER_CLAUDE, resolved.settings.verification.attesting_providers
    ):
        # Decision 537: the verdict of an unlisted provider (a reference verdict, or a model-memory
        # confirmation that lifts a cap) is not an attestation. The concept call returns a
        # translation, not a verdict, so it needs no listing.
        raise ClaudeSetupError(
            "reference_verifier_not_listed: claude is not in verification.attesting_providers"
        )
    claude = resolved.settings.claude
    if claude is None or ledger is None:
        raise ClaudeSetupError("the Claude reference verifier needs the Claude profile and ledger")
    controller = escalation_controller_from_settings(
        resolved,
        role,
        client_factory=client_factory,
        secret_loader=secret_loader,
        ledger=ledger,
    )
    if controller is None:
        raise ClaudeSetupError(f"the Claude {role} role is not enabled")
    named_cap = None
    primary_cap = None
    primary_grant = claude.escalation.named_primary_roles
    if role == CLAUDE_REFERENCE_VERIFY_ROLE and primary_grant is not None:
        # Decision 755: the named grant, never the arm, serves this role when it is declared
        # (``allows`` routes it there); the per-job cap is the profile's finite reference limit,
        # the second look's and the identity judge's (decision 950) added while claude serves them.
        pipeline = resolved.settings.generation_pipeline
        job_cap = None if pipeline is None else pipeline.reference_role_calls(PROVIDER_CLAUDE)
        if job_cap is None:
            raise ClaudeSetupError("the named reference verification job limit is missing")
        primary_cap = job_cap * claude.attempts_per_call
        manifest = load_named_primary_manifest(resolved.project_paths, claude)
    elif role == CLAUDE_SAM_CONCEPT_ROLE and claude.escalation.named_sam_concept is not None:
        count = resolved.settings.count_verification
        cap = None if count is None or count.sam is None else count.sam.concept_max_calls_per_job
        if cap is None:
            raise ClaudeSetupError("the named SAM concept job limit is missing")
        named_cap = cap * claude.attempts_per_call
        manifest = load_named_sam_manifest(resolved.project_paths, claude, named_cap)
    else:
        manifest = load_arm_job_manifest(
            resolved.project_paths, claude.escalation.primary_vlm_arm, ArmLimits.of(claude)
        )
    return ClaudeReferenceVerifier(
        controller=controller,
        manifest=manifest,
        role=role,
        call_prefix=call_prefix,
        candidate_image=candidate_image,
        job_mode=job_mode,
        prompt_revision=prompt_revision,
        named_sam_role_cap=named_cap,
        named_primary_role_cap=primary_cap,
    )


__all__ = [
    "CALL_PREFIX",
    "MODEL_MEMORY_CALL_PREFIX",
    "ClaudeReferenceVerifier",
    "claude_reference_verifier_from_settings",
]
