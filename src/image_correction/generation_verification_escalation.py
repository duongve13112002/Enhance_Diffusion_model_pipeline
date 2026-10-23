"""Decision 236 and 248: a labelled Claude verification of one generated candidate.

Generation verifies every candidate locally first. Only the one candidate the acceptance
driver names (the top-ranked candidate whose local verification failed or left a check
unverifiable) reaches this module. Claude judges it with its own evidence identity; the
returned report is Claude's alone after a local error, or the decision 242 per-check merge
after an unverifiable local report (the stricter verdict wins, and a pass-versus-fail
conflict merges as failed and gets a ``claude-generation-verification-disagreement-v1``
record that binds the candidate index, ledger digest and references digest).
"""

from __future__ import annotations

import asyncio
import hashlib
from pathlib import Path
from typing import TYPE_CHECKING

from image_correction.claude_escalation import (
    ClaudeEscalationController,
    escalation_controller_from_settings,
)
from image_correction.claude_settings import CLAUDE_PROVIDER_ID, ClaudeFallbackTrigger
from image_correction.claude_visual_transport import (
    ClaudeVisualEscalationBinding,
    ClaudeVisualVerifierTransport,
    local_verification_failed,
)
from image_correction.paths import ProjectPaths
from image_correction.verification_merge import (
    GenerationDisagreementBinding,
    VerificationMergeError,
    merge_verification_payloads,
    write_generation_disagreement_records,
)
from image_correction.visual_verifier import (
    GenerationVerificationEscalation,
    GenerationVerificationProvenance,
    GenerationVerificationReport,
    GenerationVerificationRequest,
    VisualVerifier,
    VisualVerifierError,
    VisualVerifierSettings,
)

if TYPE_CHECKING:
    from image_correction.config import ResolvedRuntimeSettings
    from image_correction.visual_composition import VisualEvidenceStore


class ClaudeGenerationEscalation:
    """The generation counterpart of ``ClaudeVisualEscalation`` on the same controller.

    The controller owns the shared ``claude_call_ledger``: the per-job cap of 3, the day
    share and the API-error stop are enforced there for correction, generation, planner and
    enhancer alike (decisions 245 and 248.5). This class adds no admission rule of its own.
    """

    def __init__(
        self,
        controller: ClaudeEscalationController,
        *,
        project_root: Path,
        settings: VisualVerifierSettings,
        evidence_store: VisualEvidenceStore,
        disagreement_directory: str,
    ) -> None:
        if not controller.allows("verification"):
            raise ValueError("Claude verification escalation is not enabled by the profile")
        if (
            settings.verifier_provider_id != CLAUDE_PROVIDER_ID
            or settings.verifier_model_id != controller.model_id
            or settings.protocol != "observation_first_v1"
        ):
            raise ValueError("Claude generation escalation verifier identity mismatch")
        self._controller = controller
        self._root = project_root
        self._paths = ProjectPaths(project_root)
        self._settings = settings
        self._evidence = evidence_store
        self._disagreement_directory = disagreement_directory

    @property
    def per_request(self) -> bool:
        return self._controller.per_request("verification")

    async def window_route(self, job_id: str) -> ClaudeFallbackTrigger | None:
        return await self._controller.window_route(job_id, "verification")

    async def record_local(self, job_id: str, *, failed: bool) -> None:
        await self._controller.record_local(job_id, "verification", failed=failed)

    def local_failed(
        self, report: GenerationVerificationReport | None, error: VisualVerifierError | None
    ) -> bool | None:
        """True for a local VLM failure, False for a usable verdict, None for a preflight error."""

        return local_verification_failed(report, error)

    async def verify(
        self,
        request: GenerationVerificationRequest,
        *,
        job_id: str,
        candidate_index: int,
        trigger: ClaudeFallbackTrigger,
        local_report: GenerationVerificationReport | None,
        local_error: VisualVerifierError | None,
        deadline_monotonic: float | None = None,
    ) -> GenerationVerificationReport:
        """Run Claude on the same candidate; the local result is merged, never replaced."""

        if (local_report is None) == (local_error is None):
            # Generation is local-first: exactly one local result exists (decision 248.1).
            raise ValueError("a local generation verification has a report or an error")
        fields = {
            name: getattr(request, name) for name in GenerationVerificationRequest.model_fields
        }
        claude_request = GenerationVerificationRequest(
            **(
                fields
                | {
                    # Distinct evidence identity; the label links back to the local one.
                    "request_id": "claude-escalation."
                    + hashlib.sha256(request.request_id.encode()).hexdigest()[:40],
                    "allow_cloud": True,
                }
            )
        )
        transport = ClaudeVisualVerifierTransport(
            self._controller.client,
            self._evidence,
            allow_cloud=True,
            escalation=ClaudeVisualEscalationBinding(
                self._controller, job_id, trigger, "verification"
            ),
        )
        try:
            verifier = VisualVerifier(self._root, self._settings, transport)
            report = await verifier.verify_generation_live(
                claude_request,
                **(
                    {} if deadline_monotonic is None else {"deadline_monotonic": deadline_monotonic}
                ),
            )
        finally:
            transport.close()
        return await self._labelled(
            request,
            claude_request,
            report,
            job_id,
            candidate_index,
            trigger,
            local_report,
            local_error,
        )

    async def _labelled(
        self,
        request: GenerationVerificationRequest,
        claude_request: GenerationVerificationRequest,
        report: GenerationVerificationReport,
        job_id: str,
        candidate_index: int,
        trigger: ClaudeFallbackTrigger,
        local_report: GenerationVerificationReport | None,
        local_error: VisualVerifierError | None,
    ) -> GenerationVerificationReport:
        remote = report.provenance
        try:
            merged = None
            if local_report is not None:
                local = local_report.provenance
                if (
                    local.candidate_sha256 != remote.candidate_sha256
                    or local.candidate_sha256 != request.candidate.descriptor.sha256
                    or local.request_id != request.request_id
                ):
                    raise VerificationMergeError("both reports must judge the same candidate")
                merged = merge_verification_payloads(
                    local_report.payload,
                    report.payload,
                    context=request.validation_context(),
                    resolve_review=True,
                )
            label = GenerationVerificationEscalation(
                trigger=trigger,
                local_outcome="error" if local_error is not None else "unverifiable",
                local_error_code=None if local_error is None else local_error.code,
                local_evidence_request_id=request.request_id,
                claude_evidence_request_id=claude_request.request_id,
                local_provenance=None if local_report is None else local_report.provenance,
                claude_filled=() if merged is None else merged.claude_filled,
                disagreements=(
                    () if merged is None else tuple(item.check for item in merged.disagreements)
                ),
            )
            # The verdict binds a report to the candidate's own request id, so the final
            # provenance carries it; Claude's separate evidence id lives in the label.
            provenance = GenerationVerificationProvenance.model_validate(
                remote.model_dump(mode="python")
                | {"request_id": request.request_id, "escalation": label}
            )
            result = GenerationVerificationReport(
                payload=report.payload if merged is None else merged.payload,
                provenance=provenance,
            )
            if merged is not None and local_report is not None:
                # Written only for a report that validated; a replay rewrites nothing.
                local = local_report.provenance
                await asyncio.to_thread(
                    write_generation_disagreement_records,
                    self._paths,
                    self._disagreement_directory,
                    GenerationDisagreementBinding(
                        job_id=job_id,
                        trigger=trigger,
                        candidate_index=candidate_index,
                        candidate_sha256=remote.candidate_sha256,
                        ledger_sha256=remote.ledger_sha256,
                        references_sha256=remote.references_sha256,
                        local_evidence_request_id=request.request_id,
                        claude_evidence_request_id=claude_request.request_id,
                        local_verifier=(local.verifier_provider_id, local.verifier_model_id),
                        claude_verifier=(remote.verifier_provider_id, remote.verifier_model_id),
                    ),
                    merged.disagreements,
                )
        except (OSError, ValueError) as error:
            # VerificationMergeError and pydantic errors are ValueErrors. The caller keeps
            # the local result; nothing unmerged or unrecorded is returned.
            raise VisualVerifierError(
                "visual_escalation_merge_refused",
                "Claude verification could not be merged with the local verification.",
            ) from error
        return result


def generation_escalation_from_settings(
    resolved: ResolvedRuntimeSettings, evidence_store: VisualEvidenceStore
) -> ClaudeGenerationEscalation | None:
    """Decision 248 generation escalation, or ``None`` when the profile does not admit it.

    Inert until used: no credential is read and no request is sent here. It shares the
    ``claude_call_ledger`` (per-job cap, day share) with every other escalated role.
    """

    from image_correction.visual_composition import claude_verifier_settings_from_runtime

    controller = escalation_controller_from_settings(resolved, "verification")
    claude = resolved.settings.claude
    if controller is None or claude is None:
        return None
    return ClaudeGenerationEscalation(
        controller,
        project_root=resolved.project_paths.root,
        settings=claude_verifier_settings_from_runtime(resolved, controller),
        evidence_store=evidence_store,
        disagreement_directory=claude.escalation.disagreement_directory,
    )
