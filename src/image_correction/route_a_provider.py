"""The route-A provider seam (decision 450: every VLM feature is provider-neutral).

Route A asks one model to classify a keyword against a concept pool. *Which* model is a profile
value, not a property of the stage: ``provider_id`` names a family of the registry
(``vlm_providers.VLM_PROVIDERS``) and route A is the first stage composed from it (R3-VLM-NEUTRAL
R1, decision 456):

* ``claude`` (``ClaudeSelectionProvider``): the metered cloud arm. Today's behaviour moved behind
  the registry without change: the arm's window, manifest, per-job role cap, USD guard and the
  raw-reply capture wrapper (``route_a_reply_capture``).
* ``local`` (``VlmRoleSelectionProvider``): a configured VLM role of the profile's ``vlm``
  selection (an OpenAI-compatible endpoint, managed or external, text only). The model behind the
  role (a local Qwen today, a larger one later) is the role's configuration, never a code path.
  It has no ledger or window; its per-job call count is the stage's own, and the profile's
  ``max_calls_per_job`` still bounds it.

Both feed the same prompt, strict parser, ``missing_context`` handling and ``reply_failure``
capture. The neutral types and both adapters live in ``vlm_providers``; this module binds route A's
fixed names (its Claude role, its ledger call-id prefixes) to them and keeps the old names as
aliases so the stage and the measurement harness keep their imports.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any, Final

from image_correction.claude_arm_manifest import ArmJobManifest
from image_correction.claude_capabilities import ClaudeSetupError
from image_correction.claude_escalation import ClaudeEscalationController
from image_correction.claude_settings import (
    CLAUDE_CONCEPT_SELECT_ROLE,
    CLAUDE_EDIT_CONCEPT_SELECT_ROLE,
    ClaudeCallRole,
)
from image_correction.concept_selection_schema import (
    GEMINI_CONCEPT_STAGE,
    PROVIDER_CLAUDE,
    PROVIDER_GEMINI,
)
from image_correction.vlm_provider_ids import PROVIDER_OPENAI
from image_correction.vlm_providers import (
    ArmIdentity,
    ClaudeVlmProvider,
    LocalVlmProvider,
    ProviderBuild,
    ProviderReply,
    ProviderRequest,
    ProviderSetupError,
    StageBinding,
    VlmClientContext,
    VlmProvider,
    provider_entry,
    provider_from_registry,
)

if TYPE_CHECKING:
    from image_correction.claude_call_ledger import ClaudeCallLedger
    from image_correction.config import GenerationConceptSelectionSettings

# Protocol-bound: the ledger call-id prefix of the Claude provider (one call per job and keyword;
# unchanged from run 439), of the Gemini provider (its own ledger) and of the local provider (an
# evidence id only; no ledger sees it).
CLAUDE_CALL_PREFIX: Final = "claude-concept-select"
GEMINI_CALL_PREFIX: Final = "gemini-concept-select"
VLM_ROLE_CALL_PREFIX: Final = "vlm-concept-select"

# Route A's names for the neutral types (the stage and the harness import these).
SelectionRequest = ProviderRequest
SelectionSetupError = ProviderSetupError
SelectionProvider = VlmProvider


class ClaudeSelectionProvider(ClaudeVlmProvider):
    """The metered Claude arm bound to route A's role and call-id prefix."""

    def __init__(
        self,
        *,
        settings: GenerationConceptSelectionSettings,
        controller: ClaudeEscalationController,
        manifest: ArmJobManifest,
    ) -> None:
        if settings.provider_id != PROVIDER_CLAUDE:
            raise ClaudeSetupError("the route-A settings name another provider")
        super().__init__(
            controller=controller,
            manifest=manifest,
            role=CLAUDE_CONCEPT_SELECT_ROLE,
            call_prefix=CLAUDE_CALL_PREFIX,
            model_id=settings.model_id,
            window_key=settings.window_key,
            arm_role=settings.arm_role,
        )


class VlmRoleSelectionProvider(LocalVlmProvider):
    """A configured local VLM role bound to route A's call-id prefix."""

    def __init__(
        self,
        *,
        model_id: str,
        vlm_stage: str,
        client_context: VlmClientContext,
        cleanup_timeout_seconds: float,
        drain: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        super().__init__(
            model_id=model_id,
            vlm_stage=vlm_stage,
            client_context=client_context,
            cleanup_timeout_seconds=cleanup_timeout_seconds,
            call_prefix=VLM_ROLE_CALL_PREFIX,
            drain=drain,
        )


def route_a_provider_from_registry(
    resolved: Any,
    selection: GenerationConceptSelectionSettings,
    *,
    managed_clients: Any = None,
    ledger: ClaudeCallLedger | None = None,
    edit_catalogue: bool = False,
) -> VlmProvider:
    """The provider the route-A block names, composed through the registry.

    Nothing is started and no credential is read here. A family the registry has no adapter for is
    refused by name; there is no fallback between families.
    """

    claude = selection.provider_id == PROVIDER_CLAUDE
    gemini = selection.provider_id == PROVIDER_GEMINI
    hosted = selection.provider_id == PROVIDER_OPENAI
    gemini_stage = GEMINI_CONCEPT_STAGE
    if edit_catalogue:
        entry = provider_entry(selection.provider_id)
        if entry.cloud and (
            entry.edit_catalogue_role is None or selection.arm_role != entry.edit_catalogue_role
        ):
            raise ProviderSetupError("correction catalogue selector requires its own provider role")
        if entry.edit_catalogue_role is not None:
            gemini_stage = entry.edit_catalogue_role
    gemini_prefix = GEMINI_CALL_PREFIX if not edit_catalogue else f"{GEMINI_CALL_PREFIX}-edit"
    stage = (
        StageBinding("edit_concept_select", "edit")
        if edit_catalogue
        else StageBinding("concept_select", "generate")
    )
    claude_role: ClaudeCallRole = (
        CLAUDE_EDIT_CONCEPT_SELECT_ROLE if edit_catalogue else CLAUDE_CONCEPT_SELECT_ROLE
    )
    claude_prefix = f"{CLAUDE_CALL_PREFIX}-edit" if edit_catalogue else CLAUDE_CALL_PREFIX
    return provider_from_registry(
        selection.provider_id,
        resolved,
        ProviderBuild(
            model_id=selection.model_id,
            call_prefix=(
                ("openai-edit-concept-select" if edit_catalogue else "openai-concept-select")
                if hosted
                else claude_prefix
                if claude
                else gemini_prefix
                if gemini
                else VLM_ROLE_CALL_PREFIX
            ),
            claude_role=claude_role if claude else None,
            arm_role=selection.arm_role,
            window_key=selection.window_key,
            vlm_stage=selection.vlm_stage,
            managed_clients=managed_clients,
            ledger=ledger,
            gemini_stage=gemini_stage if gemini else None,
            backend_role=stage.role,
            stage_identity=stage if hosted else None,
        ),
        field="generation concept_selection.provider_id",
    )


__all__ = [
    "CLAUDE_CALL_PREFIX",
    "GEMINI_CALL_PREFIX",
    "VLM_ROLE_CALL_PREFIX",
    "ArmIdentity",
    "ClaudeSelectionProvider",
    "ProviderReply",
    "SelectionProvider",
    "SelectionRequest",
    "SelectionSetupError",
    "VlmClientContext",
    "VlmRoleSelectionProvider",
    "route_a_provider_from_registry",
]
