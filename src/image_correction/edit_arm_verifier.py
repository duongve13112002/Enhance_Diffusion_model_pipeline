"""Decision 527: the Claude edit verifier inside the primary VLM arm's window.

The post-edit visual verifier of an ``allow_cloud`` edit never spends on the evaluation budget.
When ``verification.provider_id`` is ``claude`` beside a declared arm, its transport carries an
escalation binding with the arm's stored role ``verification_primary`` and label
``primary_vlm_route``, so every call is reserved through ``reserve_escalation`` in the same
window as the planning call (one ledger, one witness, one count). The pre-registered manifest must
admit the job with ``mode="edit"``: a job it does not list gets a transport that refuses every
call before the ledger is touched. A window that has no call left, or a reservation the ledger
refuses, ends as the closed ``window_exhausted`` refusal and the result stays unverified; there
is no fallback to the evaluation role or to another verifier.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any, Final

from image_correction.claude_arm_manifest import load_arm_job_manifest
from image_correction.claude_capabilities import ClaudeSetupError, ClaudeWindowRefusedError
from image_correction.claude_escalation import escalation_controller_from_settings
from image_correction.claude_settings import (
    CLAUDE_PRIMARY_VERIFY_ROLE,
    CLAUDE_PRIMARY_VLM_TRIGGER,
    ArmLimits,
)
from image_correction.claude_visual_transport import (
    ClaudeVisualEscalationBinding,
    ClaudeVisualVerifierTransport,
)

if TYPE_CHECKING:
    from image_correction.config import ResolvedRuntimeSettings
    from image_correction.qwen_client import InlineImageAttachment
    from image_correction.visual_composition import VisualEvidenceStore, VisualProviderTransport
    from image_correction.visual_verifier import VisualVerifierCall

# Protocol-bound manifest job mode of an edit job (the merged step's ``MergedMode`` value).
ARM_EDIT_MODE: Final = "edit"


class UnregisteredEditTransport:
    """The transport of an edit job the arm manifest does not list: every call is refused."""

    def __init__(self, evidence_store: VisualEvidenceStore) -> None:
        self._evidence = evidence_store

    @property
    def evidence_store(self) -> VisualEvidenceStore:
        return self._evidence

    def verification_slot_refusal(self) -> str | None:
        return "arm_job_not_registered"

    async def __call__(self, call: VisualVerifierCall) -> object:
        raise ClaudeWindowRefusedError("arm_job_not_registered")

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
        raise ValueError("Claude escalation does not cover inline identity judgments")

    def close(self) -> None:
        return None


def edit_arm_transport(
    resolved: ResolvedRuntimeSettings,
    *,
    job_id: str,
    original_prompt_sha256: str,
    evidence_store: VisualEvidenceStore | None,
) -> VisualProviderTransport:
    """The arm-bound verifier transport of one edit job.

    Composition is inert (no credential read, nothing sent). A profile whose window does not grant
    ``verification_primary`` in its own list, or a missing ledger, raises ``ClaudeSetupError``: the
    caller has no other Claude route to fall back to.
    """

    from image_correction.visual_composition import VisualEvidenceStore

    claude = resolved.settings.claude
    if claude is None:
        raise ClaudeSetupError("the edit verifier needs the Claude profile")
    arm = claude.escalation.primary_vlm_arm
    if not arm.grants_explicitly(CLAUDE_PRIMARY_VERIFY_ROLE):
        raise ClaudeSetupError("the arm window does not grant the edit verifier")
    controller = escalation_controller_from_settings(resolved, CLAUDE_PRIMARY_VERIFY_ROLE)
    if controller is None:
        raise ClaudeSetupError("the arm's verification is not enabled by the profile")
    manifest = load_arm_job_manifest(resolved.project_paths, arm, ArmLimits.of(claude))
    admission = controller.arm_admission()
    if manifest.authorizing_decision != admission.authorizing_decision:
        raise ClaudeSetupError("the arm job manifest names another authorizing decision")
    store = evidence_store or VisualEvidenceStore()
    if not manifest.admits(mode=ARM_EDIT_MODE, original_sha256=original_prompt_sha256):
        # Before any ledger access or transport: nothing is reserved and nothing is sent.
        return UnregisteredEditTransport(store)
    return ClaudeVisualVerifierTransport(
        controller.client,
        store,
        allow_cloud=True,
        escalation=ClaudeVisualEscalationBinding(
            controller,
            job_id,
            CLAUDE_PRIMARY_VLM_TRIGGER,
            CLAUDE_PRIMARY_VERIFY_ROLE,
            window_refusal_is_unverified=True,
        ),
    )


__all__ = ["ARM_EDIT_MODE", "UnregisteredEditTransport", "edit_arm_transport"]
