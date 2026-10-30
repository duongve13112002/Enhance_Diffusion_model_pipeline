"""Provider-neutral view of the call windows an edit may spend in (decisions 526, 527, 528).

Each paid provider counts its calls in its own ledger inside a window the user's decision opened
(``arm_window_store``: Claude and Gemini share the store and keep their own tables). This module
adds no counter and no storage. It is the read-only profile-side view the edit gate asks:

* which provider has a declared window, and which neutral edit role (planner, verifier) does that
  window let the provider book;
* whether every hosted surface an ``allow_cloud`` edit could reach belongs to a provider whose
  window grants the role the surface uses (``edit_cloud_refusal``).

Fail-closed allowlist: a provider spends on an edit only if this build has an adapter row for it
(``EDIT_ADAPTER_ROLES``), its window is declared and ledgered, and the profile's own list grants
the stored role. A legacy window (a byte-pinned overlay whose ``granted_roles`` the loader fills)
never grants the edit verifier: it was authorized before an edit verifier existed. Anything
unreadable, unknown or absent means no, with one closed reason code.
"""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
from typing import Any, Final, Protocol

from image_correction.claude_settings import CLAUDE_PRIMARY_VERIFY_ROLE, CLAUDE_PRIMARY_VLM_ROLE
from image_correction.gemini_vlm_settings import (
    GEMINI_EDIT_PLANNER_STAGE,
    GEMINI_EDIT_VERIFIER_STAGE,
)
from image_correction.verifier_attestation import configured_verifier_rule
from image_correction.vlm_provider_ids import (
    PROVIDER_CLAUDE,
    PROVIDER_GEMINI,
    PROVIDER_LOCAL,
    is_provider_id,
)

# Protocol-bound neutral edit roles: the planning call of the merged step and the post-edit visual
# verification. Each provider adapter maps them to the stored role its ledger books.
EDIT_ROLE_PLANNER: Final = "edit_planner"
EDIT_ROLE_VERIFIER: Final = "edit_verifier"

# Protocol-bound adapter table: the stored (ledger) role each provider books for a neutral edit
# role. A provider with an empty row has no edit adapter in this build and every edit use of it is
# the closed ``edit_provider_unsupported`` refusal. Gemini's rows are its ``gemini_vlm`` stages
# (decision 526: the merged route ``gemini_merged_primary`` and the verifier transport
# ``gemini_visual_transport`` exist). Stored Claude literals stay byte-identical to the Haiku arm's.
EDIT_ADAPTER_ROLES: Final[Mapping[str, Mapping[str, str]]] = MappingProxyType(
    {
        PROVIDER_CLAUDE: MappingProxyType(
            {
                EDIT_ROLE_PLANNER: CLAUDE_PRIMARY_VLM_ROLE,
                EDIT_ROLE_VERIFIER: CLAUDE_PRIMARY_VERIFY_ROLE,
            }
        ),
        PROVIDER_GEMINI: MappingProxyType(
            {
                EDIT_ROLE_PLANNER: GEMINI_EDIT_PLANNER_STAGE,
                EDIT_ROLE_VERIFIER: GEMINI_EDIT_VERIFIER_STAGE,
            }
        ),
    }
)

# Protocol-bound: the provider behind each planner chain member (``PlannerChainMemberKind``). A
# member that is not listed is refused; ``local_vlm`` is the local-family OpenAI-compatible server.
PLANNER_MEMBER_PROVIDERS: Final[Mapping[str, str]] = MappingProxyType(
    {
        "local_vlm": PROVIDER_LOCAL,
        "claude": PROVIDER_CLAUDE,
        "claude_escalation": PROVIDER_CLAUDE,
    }
)

# Safety-bound: planner chain members that call a metered provider outside every call window (the
# legacy Gemini Flash-Lite planner has its own ledger, no window and no pinned job list). They are
# refused BY SURFACE, whatever a ``gemini_vlm`` window grants: the ``gemini`` provider id of that
# window is a different surface (decision 526, pre-mortem P0-1).
LEGACY_UNMETERED_PLANNER_MEMBERS: Final = frozenset({"gemini"})

# Protocol-bound data boundaries of an editor route that never reach a third-party hosted service.
EDIT_ROUTE_BOUNDARIES: Final = frozenset({"project_operated", "self_hosted"})

# Closed refusal reasons of the gate (a stable part of the driver's error detail).
REASON_POLICY_OFF: Final = "cloud_policy_off"
REASON_MERGED_STEP_OFF: Final = "merged_step_off"
REASON_NO_WINDOW: Final = "no_window"
REASON_PROVIDER_UNSUPPORTED: Final = "edit_provider_unsupported"
REASON_VERIFIER_NOT_GRANTED: Final = "edit_verifier_not_granted"
REASON_SURFACE: Final = "hosted_surface_not_ledgered"
REASON_UNREADABLE: Final = "profile_unreadable"


class ProviderWindow(Protocol):
    """What the edit gate reads of one provider's window."""

    @property
    def provider_id(self) -> str: ...

    def grants_edit(self, edit_role: str) -> bool:
        """Whether the declared, ledgered window lets this provider book ``edit_role``."""
        ...


class ClaudeWindow:
    """The primary VLM arm window of ``claude.escalation`` (decision 412) as a neutral window."""

    provider_id = PROVIDER_CLAUDE

    def __init__(self, claude: Any) -> None:
        self._claude = claude

    def grants_edit(self, edit_role: str) -> bool:
        stored = EDIT_ADAPTER_ROLES[PROVIDER_CLAUDE].get(edit_role)
        claude = self._claude
        escalation = claude.escalation
        arm = escalation.primary_vlm_arm
        if (
            stored is None
            or claude.enabled is not True
            or claude.ledger is None
            or escalation.enabled is not True
            or arm.declared is not True
            or escalation.allows(stored) is not True
        ):
            return False
        # The loader fills the grants of a byte-pinned legacy window; only a window whose profile
        # wrote its own list may open the edit verifier (an edit verifier never had that grant).
        return edit_role != EDIT_ROLE_VERIFIER or arm.grants_explicitly(stored) is True


class GeminiWindow:
    """The ``gemini_vlm.window`` of a profile as a neutral window (decision 526).

    It grants an edit role only when the block is enabled with its window and lists the stage the
    adapter row names; a route-A-only window (``concept_select``) grants neither edit role.
    """

    provider_id = PROVIDER_GEMINI

    def __init__(self, gemini_vlm: Any) -> None:
        self._block = gemini_vlm

    def grants_edit(self, edit_role: str) -> bool:
        stored = EDIT_ADAPTER_ROLES[PROVIDER_GEMINI].get(edit_role)
        block = self._block
        return bool(
            stored is not None
            and block.enabled is True
            and block.window is not None
            and stored in block.stages
        )


def edit_windows(settings: Any) -> tuple[ProviderWindow, ...]:
    """The declared windows of the profile, one per paid provider that has a settings block."""

    windows: list[ProviderWindow] = []
    if settings.claude is not None:
        windows.append(ClaudeWindow(settings.claude))
    if getattr(settings, "gemini_vlm", None) is not None:
        windows.append(GeminiWindow(settings.gemini_vlm))
    return tuple(windows)


def window_grants_edit(settings: Any, provider_id: object, edit_role: str) -> bool:
    """Whether ``provider_id``'s window (exact current id) grants ``edit_role`` in this profile."""

    if not is_provider_id(provider_id):
        return False
    return any(
        window.provider_id == provider_id and window.grants_edit(edit_role)
        for window in edit_windows(settings)
    )


def _enabled(block: Any) -> bool:
    """Whether an optional settings block is present and switched on; a missing field is on."""

    return block is not None and getattr(block, "enabled", True) is not False


def _hosted_provider_reason(settings: Any, provider_id: str, edit_role: str) -> str | None:
    """Why a hosted surface of ``provider_id`` using ``edit_role`` is refused, else ``None``."""

    if edit_role not in EDIT_ADAPTER_ROLES.get(provider_id, {}):
        return REASON_PROVIDER_UNSUPPORTED
    if not window_grants_edit(settings, provider_id, edit_role):
        return REASON_NO_WINDOW if edit_role == EDIT_ROLE_PLANNER else REASON_VERIFIER_NOT_GRANTED
    return None


def _surface_reason(settings: Any) -> str | None:
    """The first refusal among the hosted surfaces ``policy.allow_cloud`` could open."""

    if _enabled(getattr(settings, "vlm_diagnostic", None)):
        # Its provider is ``gemini_developer_api`` only (``VlmDiagnosticSettings.provider``).
        return REASON_PROVIDER_UNSUPPORTED
    pipeline = getattr(settings, "generation_pipeline", None)
    if pipeline is not None and getattr(pipeline, "enabled", True) is not False:
        return REASON_SURFACE
    editor = settings.editor
    if _enabled(getattr(editor, "gemini", None)):
        return REASON_PROVIDER_UNSUPPORTED
    for route_id, route in editor.services.items():
        if getattr(route, "enabled", True) is False:
            continue
        if route.protocol == "gemini_interactions" or route.backend == "gemini":
            return REASON_PROVIDER_UNSUPPORTED
        if editor.route_data_boundary(route_id) not in EDIT_ROUTE_BOUNDARIES:
            return REASON_SURFACE
    planner = getattr(settings, "requirement_planner", None)
    if planner is not None:
        if _enabled(planner.gemini_fallback):
            return REASON_PROVIDER_UNSUPPORTED
        for entry in planner.chain:
            if entry.member in LEGACY_UNMETERED_PLANNER_MEMBERS:
                return REASON_PROVIDER_UNSUPPORTED
            provider_id = PLANNER_MEMBER_PROVIDERS.get(entry.member)
            if provider_id is None:
                return REASON_SURFACE
            if provider_id != PROVIDER_LOCAL:
                reason = _hosted_provider_reason(settings, provider_id, EDIT_ROLE_PLANNER)
                if reason is not None:
                    return reason
    # The verifier is the local deployment or a provider with a verifier rule whose window grants
    # the edit verifier (decision 429 for the Claude arm); no other id.
    verifier_id = settings.verification.provider_id
    if verifier_id == PROVIDER_LOCAL:
        return None
    rule = configured_verifier_rule(verifier_id)
    if rule is None or not rule.cloud:
        return REASON_PROVIDER_UNSUPPORTED
    return _hosted_provider_reason(settings, str(verifier_id), EDIT_ROLE_VERIFIER)


def edit_cloud_refusal(settings: Any) -> str | None:
    """Why an edit plan may not carry ``allow_cloud: true`` on this profile, or ``None`` if it may.

    The permission holds only when ALL hold; an unreadable or unknown field counts as a failure:
    (a) ``policy.allow_cloud`` is true, so the runtime's own request-policy check never sees a
    wider request than the deployment; (b) the merged step is on; (c) at least one provider's
    window is declared, ledgered and grants the edit planner (a purely local profile has none, so
    the empty set of hosted surfaces never counts as permitted); (d) every other hosted surface is
    owned by a provider whose adapter and window grant the role it uses.
    """

    try:
        if settings.policy.allow_cloud is not True:
            return REASON_POLICY_OFF
        if settings.merged_vlm.mode != "on":
            return REASON_MERGED_STEP_OFF
        if not any(window.grants_edit(EDIT_ROLE_PLANNER) for window in edit_windows(settings)):
            # No provider's window grants the planner (a purely local profile, a route-A-only
            # Gemini window, a Claude window without the planner role).
            return REASON_NO_WINDOW
        return _surface_reason(settings)
    except (AttributeError, TypeError, KeyError, ValueError):
        # Includes ConfigurationError (a ValueError): an unreadable surface is never permitted.
        return REASON_UNREADABLE


__all__ = [
    "EDIT_ADAPTER_ROLES",
    "EDIT_ROLE_PLANNER",
    "EDIT_ROLE_VERIFIER",
    "EDIT_ROUTE_BOUNDARIES",
    "LEGACY_UNMETERED_PLANNER_MEMBERS",
    "PLANNER_MEMBER_PROVIDERS",
    "REASON_MERGED_STEP_OFF",
    "REASON_NO_WINDOW",
    "REASON_POLICY_OFF",
    "REASON_PROVIDER_UNSUPPORTED",
    "REASON_SURFACE",
    "REASON_UNREADABLE",
    "REASON_VERIFIER_NOT_GRANTED",
    "ClaudeWindow",
    "GeminiWindow",
    "ProviderWindow",
    "edit_cloud_refusal",
    "edit_windows",
    "window_grants_edit",
]
