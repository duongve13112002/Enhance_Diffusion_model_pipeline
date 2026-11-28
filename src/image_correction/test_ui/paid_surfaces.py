"""Which paid providers a loaded runtime profile can spend through (R-267, S05 "paid run = go").

The paid gate must not depend on a hand-declared catalog block: this module derives the providers
from the loaded runtime profile, and the run manager refuses a run whose profile can spend through
a provider the catalog entry's ``paid`` block does not name. Anything this module cannot read is an
error (unclassifiable counts as paid), never an empty set.

Two kinds of surface. Always-on: an enabled Claude role, a declared primary VLM arm, the primary
merged-VLM escalation role, a declared decision-755 named primary grant, an enabled
``gemini_vlm`` block, an enabled Gemini generator, a
Gemini planner fallback, a cloud planner chain member, the VLM diagnostic. Request-gated: the
Claude escalation roles and the Gemini editor block, which spend only when the run's plan asks for
cloud (``allow_cloud``). The provider ids are the project's own (``vlm_provider_ids``).
"""

from __future__ import annotations

from typing import Any

from image_correction.config import PlannerChainMember
from image_correction.vlm_provider_ids import PROVIDER_CLAUDE, PROVIDER_GEMINI, PROVIDER_LOCAL


class PaidSurfaceUnreadableError(Exception):
    """The profile's paid surfaces could not be classified (fixed code, no profile text)."""

    code = "paid_surface_unclassifiable"


def _on(block: Any) -> bool:
    if block is None:
        return False
    enabled = block.enabled
    if type(enabled) is not bool:
        raise ValueError("unreadable enabled flag")
    return enabled


def runtime_paid_providers(settings: Any, *, cloud_requested: bool) -> frozenset[str]:
    """The paid providers ``settings`` (a loaded ``RuntimeSettings``) can reach for one run."""

    try:
        return _providers(settings, cloud_requested)
    except (AttributeError, TypeError, KeyError, ValueError) as error:
        raise PaidSurfaceUnreadableError from error


def cloud_permitted(providers: frozenset[str], entry_allows_cloud: object, settings: Any) -> bool:
    """Fail-closed cloud precedence (decision 755, C10) for one leg of a catalog entry.

    A leg that can reach a paid provider runs only when BOTH the catalog entry and the runtime
    profile (``policy.allow_cloud``) say cloud; either one saying no refuses the leg. A leg with no
    paid provider is unaffected. An unreadable flag raises (never classified as allowed).
    """

    if type(entry_allows_cloud) is not bool:
        raise PaidSurfaceUnreadableError
    if not providers:
        return True
    try:
        runtime_allows_cloud = settings.policy.allow_cloud
    except AttributeError as error:
        raise PaidSurfaceUnreadableError from error
    if type(runtime_allows_cloud) is not bool:
        raise PaidSurfaceUnreadableError
    return entry_allows_cloud and runtime_allows_cloud


def _providers(settings: Any, cloud_requested: bool) -> frozenset[str]:
    found: set[str] = set()
    claude = settings.claude
    if _on(claude):
        roles = claude.roles
        escalation = claude.escalation
        # The cloud reader (decision 589) is a paid surface of its own, whatever the audit is.
        switches = (
            roles.planner_primary,
            roles.planner_fallback,
            roles.audit,
            roles.verification,
            roles.reader,
        )
        if any(item.enabled is True for item in switches):
            found.add(PROVIDER_CLAUDE)
        if escalation.primary_vlm_arm.declared is True:
            found.add(PROVIDER_CLAUDE)
        # Decision 755: the named primary rewrite / reference-verify grant spends on every run.
        if escalation.named_primary_roles is not None:
            found.add(PROVIDER_CLAUDE)
        if escalation.enabled is True:
            if escalation.roles.merged_vlm_primary.enabled is True:
                found.add(PROVIDER_CLAUDE)
            gated = (
                escalation.roles.planner,
                escalation.roles.prompt_enhancement,
                escalation.roles.verification,
                escalation.roles.count,
                escalation.roles.concept_card,
                escalation.roles.merged_vlm,
                escalation.roles.audit,
            )
            if cloud_requested and any(item.enabled is True for item in gated):
                found.add(PROVIDER_CLAUDE)
    if _on(settings.gemini_vlm):
        found.add(PROVIDER_GEMINI)
    if _on(settings.vlm_diagnostic):
        found.add(PROVIDER_GEMINI)
    if settings.enabled_gemini_generators():
        found.add(PROVIDER_GEMINI)
    planner = settings.requirement_planner
    if planner is not None:
        if _on(planner.gemini_fallback):
            found.add(PROVIDER_GEMINI)
        for entry in planner.chain:
            if not isinstance(entry, PlannerChainMember):
                raise ValueError("planner chain entry was not validated")
            provider = entry.provider_id
            if entry.member == "claude_escalation":
                # The escalation member answers only a run that asked for cloud.
                if cloud_requested:
                    found.add(provider)
            elif provider != PROVIDER_LOCAL:
                found.add(provider)
    # Read the section even for a local request: a malformed runtime is never classified free.
    gemini_editor = settings.editor.gemini
    if cloud_requested and _on(gemini_editor):
        found.add(PROVIDER_GEMINI)
    return frozenset(found)
