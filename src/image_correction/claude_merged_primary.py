"""Decision 412: the primary Haiku route of the merged VLM step (the labelled 8 GB arm).

The merged call goes to Claude first and only: there is no local attempt before it and no
fallback after it. The route is the M4 Claude route (same request, same controller, same ledger,
same parse and plan binding downstream) under its own role ``merged_vlm_primary`` and its own
label ``primary_vlm_route``; the shared ledger admits it only inside the arm's window, which is
keyed on the authorizing decision and counts calls, never SDK attempts. A job outside the
pre-registered manifest is refused before any ledger access.
"""

from __future__ import annotations

from image_correction.claude_arm_manifest import ArmJobManifest
from image_correction.claude_capabilities import ClaudeSetupError
from image_correction.claude_escalation import ClaudeEscalationController
from image_correction.claude_merged_escalation import ClaudeMergedEscalation
from image_correction.claude_settings import CLAUDE_PRIMARY_VLM_ROLE, ClaudeCallRole

# Protocol-bound: the ledger call-id prefix of the arm (a repair is a distinct call).
_ARM_PREFIX = "claude-primary-merged"


class ClaudeMergedPrimary(ClaudeMergedEscalation):
    """The merged VLM role's ``MergedPrimaryRoute`` over the shared escalation controller."""

    _ROLE: ClaudeCallRole = CLAUDE_PRIMARY_VLM_ROLE
    _PREFIX = _ARM_PREFIX
    primary = True

    def __init__(
        self,
        controller: ClaudeEscalationController,
        manifest: ArmJobManifest,
        *,
        edit_verifier_calls: int = 0,
        generation_verifier_calls: int = 0,
    ) -> None:
        if not isinstance(manifest, ArmJobManifest):
            raise ClaudeSetupError("the primary VLM arm needs its job manifest")
        arm = controller.arm_admission()
        if manifest.authorizing_decision != arm.authorizing_decision:
            raise ClaudeSetupError("the arm job manifest names another authorizing decision")
        super().__init__(
            controller,
            edit_verifier_calls=edit_verifier_calls,
            generation_verifier_calls=generation_verifier_calls,
        )
        self._manifest = manifest

    @property
    def per_request(self) -> bool:
        # The arm has no trigger: nothing local ran, so nothing "failed first".
        return False

    async def window_route(self, job_id: str) -> bool:
        # No failure-rate window: it routes jobs away from a local call the arm never makes.
        return False

    async def record_local(self, job_id: str, *, failed: bool) -> None:
        # No local outcome exists, so none is recorded (it would feed the fallback's window).
        return None

    def admits(self, *, mode: str, original_sha256: str) -> bool:
        """Whether the job is in the pre-registered manifest."""

        return self._manifest.admits(mode=mode, original_sha256=original_sha256)


__all__ = ["ClaudeMergedPrimary"]
