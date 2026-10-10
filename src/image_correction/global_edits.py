"""Fail-closed global scope: GL obligations without targets, scene-wide operation."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from image_correction.audit_plan import Requirement, _PlanData
    from image_correction.requirement_ledger import LedgerRequirement


def global_requirement_allowed(
    kind: str,
    target_entity_ids: tuple[str, ...],
    operation: str,
    *,
    request_permission: bool,
    deployment_permission: bool,
) -> bool:
    """GLOBAL is the wire equivalent of GL and a scene-wide transformation.

    Resolved local or unresolved dependency chains count as target bindings.
    Global-only dependency chains are not entity targets. Instruction text is untrusted data,
    never a keyword-based scope classifier.
    """
    return (
        request_permission is True
        and deployment_permission is True
        and kind == "global"
        and not target_entity_ids
        and operation == "global"
    )


def global_scope_targets(
    requirement_id: str, requirements: Iterable[Requirement | LedgerRequirement]
) -> tuple[str, ...]:
    """Resolve targets transitively; unknown/local dependencies or cycles refuse scope."""
    by_id = {item.id: item for item in requirements}
    states: dict[str, int] = {}
    targets: set[str] = set()
    # Safety-bound traversal states: visiting=1, complete=2; no graph recursion.
    stack = [(requirement_id, False)]
    while stack:
        item_id, exiting = stack.pop()
        if exiting:
            states[item_id] = 2
            continue
        if states.get(item_id) == 1:
            targets.add(item_id)
            continue
        if states.get(item_id) == 2:
            continue
        item = by_id.get(item_id)
        if item is None or item.kind.value != "global":
            targets.add(item_id)
            continue
        states[item_id] = 1
        stack.append((item_id, True))
        stack.extend((dependency, False) for dependency in item.depends_on)
    return tuple(sorted(targets))


def approved_global_regions(
    plan: _PlanData, *, request_permission: bool, deployment_permission: bool
) -> frozenset[str]:
    """Return exact eligible IDs, or refuse any global/local laundering in the plan."""
    from image_correction.audit_plan import EditOperationKind, RegionKind

    requirements = {item.id: item for item in plan.requirements}
    regions = {item.id: item for item in plan.regions}
    approved: set[str] = set()
    for edit in plan.edits:
        selected = [regions[item] for item in edit.region_ids]
        if edit.operation is not EditOperationKind.GLOBAL and not any(
            region.kind is RegionKind.GLOBAL for region in selected
        ):
            continue
        if (
            not selected
            or edit.target_entity_ids
            or not edit.requirement_ids
            or any(
                region.kind is not RegionKind.GLOBAL or region.target_entity_ids
                for region in selected
            )
            or any(
                not global_requirement_allowed(
                    requirements[item].kind.value,
                    global_scope_targets(item, plan.requirements),
                    edit.operation.value,
                    request_permission=request_permission,
                    deployment_permission=deployment_permission,
                )
                for item in edit.requirement_ids
            )
        ):
            raise ValueError(
                "global_edit_not_permitted: requires untargeted GL scene-wide requirements"
            )
        approved.update(region.id for region in selected)
    if approved != {item.id for item in plan.regions if item.kind is RegionKind.GLOBAL}:
        raise ValueError("global_edit_not_permitted: global region is not bound to an allowed edit")
    return frozenset(approved)


@dataclass(frozen=True, slots=True)
class AutomaticGlobalRegionApproval:
    """Registry-derived recipe, not a standalone execution authorization.

    AUTO-MODE must copy these bindings into support evidence, label the reviewer
    automatic, preserve independently obtained protected evidence, then register
    and resolve the ordinary execution authorization. Recompute after any change.
    """

    job_id: str
    plan_sha256: str
    config_sha256: str
    policy_sha256: str
    source_image_id: str
    source_sha256: str
    approved_global_region_ids: frozenset[str]
    approval_source: Literal["automatic"] = "automatic"
