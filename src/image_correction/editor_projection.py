"""Project a validated audit plan into the obligations of one editor call."""

from __future__ import annotations

import hashlib
from collections.abc import Collection

from image_correction.audit_plan import (
    AuditPlan,
    EditOperation,
    EditOperationKind,
    RequirementKind,
    RequirementStatus,
)
from image_correction.editor_contracts import (
    PreservationBinding,
    RequirementBinding,
    RequirementDisposition,
)
from image_correction.requirement_reconciliation import (
    pending_ids_from_rows,
    plan_replaced_entity_ids,
)


class UnboundPreservationError(ValueError):
    """A legacy goal cannot be classified against excluded requirement identities."""


def membership_targets(edit: EditOperation) -> tuple[str, ...]:
    """Decision 409 exempts only targets of the admitted membership-changing operation."""
    if edit.operation in (
        EditOperationKind.ADD,
        EditOperationKind.REMOVE,
        EditOperationKind.REPLACE,
    ):
        return edit.target_entity_ids
    return ()


def editor_requirements(
    plan: AuditPlan, edits: tuple[EditOperation, ...], *, withheld: Collection[str] = ()
) -> tuple[tuple[RequirementBinding, ...], frozenset[str]]:
    repair_ids = {identifier for edit in edits for identifier in edit.requirement_ids}
    membership_change = any(membership_targets(edit) for edit in edits)
    excluded = frozenset(withheld)
    if membership_change:
        current = plan.model_copy(update={"edits": edits})
        pending = pending_ids_from_rows(
            ((item.id, item.kind, item.depends_on) for item in plan.requirements),
            {item.id: item.status for item in plan.requirements},
            repair_ids,
        )
        excluded |= (
            plan_replaced_entity_ids(current)
            | pending
            | frozenset(
                item.id
                for item in plan.requirements
                if item.status is RequirementStatus.NOT_APPLICABLE and item.id not in repair_ids
            )
        )
    if repair_ids & excluded:
        raise ValueError("an editor repair binds an inapplicable requirement")
    bindings = []
    for item in plan.requirements:
        if item.id in excluded:
            continue
        if item.id in repair_ids:
            disposition = RequirementDisposition.REPAIR
        elif membership_change and item.kind is RequirementKind.NEGATIVE:
            disposition = RequirementDisposition.CONSTRAINT
        else:
            disposition = RequirementDisposition.PROTECT
        bindings.append(
            RequirementBinding(
                requirement_id=item.id, text=item.text, disposition=disposition, mandatory=True
            )
        )
    return tuple(bindings), excluded


def preservation_bindings(
    edits: tuple[EditOperation, ...],
) -> tuple[tuple[PreservationBinding, ...], dict[str, str]]:
    # Preserve the existing goal order and wire IDs. Merge equal display strings only for
    # rendering: every contributing requirement identity stays available for scoping.
    grouped: dict[str, list[tuple[str, ...] | None]] = {}
    for edit in edits:
        groups = edit.preserve_requirement_ids
        for index, content in enumerate(edit.preserve_content):
            grouped.setdefault(content, []).append(None if groups is None else groups[index])
    by_text = {
        text: f"preserve-{hashlib.sha256(text.encode()).hexdigest()[:24]}" for text in grouped
    }
    if len(set(by_text.values())) != len(by_text):
        raise ValueError("preservation identity collision")
    bindings = []
    for content, groups_for_content in grouped.items():
        if () in groups_for_content:
            bound: tuple[str, ...] | None = ()
        elif None in groups_for_content:
            bound = None
        else:
            bound = tuple(
                dict.fromkeys(
                    identifier for group in groups_for_content if group for identifier in group
                )
            )
        bindings.append(
            PreservationBinding(
                preservation_id=by_text[content],
                text=content,
                mandatory=True,
                bound_requirement_ids=bound,
            )
        )
    return tuple(bindings), by_text


def scope_preservation(
    bindings: tuple[PreservationBinding, ...], excluded: Collection[str]
) -> tuple[PreservationBinding, ...]:
    if not excluded:
        return bindings
    scoped = []
    for item in bindings:
        ids = item.bound_requirement_ids
        if ids is None:
            raise UnboundPreservationError("editor preservation provenance is unbound")
        if not ids or any(identifier not in excluded for identifier in ids):
            scoped.append(item)
    return tuple(scoped)
