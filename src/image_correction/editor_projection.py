"""Project a validated audit plan into the obligations of one editor call."""

from __future__ import annotations

import hashlib
from collections.abc import Collection

from image_correction.audit_plan import (
    AuditPlan,
    EditOperation,
    EditOperationKind,
    ObservationType,
    Requirement,
    RequirementKind,
    RequirementStatus,
)
from image_correction.change_kinds import ChangeKind
from image_correction.editor_contracts import (
    PreservationBinding,
    RequirementBinding,
    RequirementDisposition,
)
from image_correction.requirement_reconciliation import (
    pending_ids_from_rows,
    plan_counted_removal_source_ids,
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


def _edit_is_removal(item: Requirement, edit: EditOperation) -> bool:
    change_kind = getattr(edit, "change_kind", None)
    if change_kind is not None:
        return change_kind is ChangeKind.OBJECT_REMOVE
    return edit.operation is EditOperationKind.REMOVE and item.kind is not RequirementKind.COUNT


def _is_removal_requirement(item: Requirement, bound_edits: Collection[EditOperation]) -> bool:
    """True when a repair requirement names a target to remove rather than a present state."""
    if item.kind is RequirementKind.NEGATIVE:
        return True
    return bool(bound_edits) and all(_edit_is_removal(item, edit) for edit in bound_edits)


def bound_requirement_ids(
    requirement_ids: Collection[str], excluded: Collection[str]
) -> tuple[str, ...]:
    """The ids of an edit or region that the editor request binds (excluded ids have no row)."""
    return tuple(identifier for identifier in requirement_ids if identifier not in excluded)


def attribute_edit_subject_ids(plan: AuditPlan, edits: tuple[EditOperation, ...]) -> frozenset[str]:
    """Return the exact observed subjects of approved, in-place attribute edits."""

    by_id = {item.id: item for item in plan.requirements}
    subjects: set[str] = set()
    for edit in edits:
        if (
            edit.operation is not EditOperationKind.ATTRIBUTE
            or edit.change_kind is not ChangeKind.ATTRIBUTE
        ):
            continue
        for requirement_id in edit.requirement_ids:
            requirement = by_id[requirement_id]
            if (
                requirement.kind is not RequirementKind.ATTRIBUTE
                or len(requirement.depends_on) != 1
            ):
                continue
            target = by_id[requirement.depends_on[0]]
            if (
                target.kind is RequirementKind.ENTITY
                and target.status is RequirementStatus.SATISFIED
                and target.observation_type is ObservationType.VISIBLE
            ):
                subjects.add(target.id)
    return frozenset(subjects)


def editor_requirements(
    plan: AuditPlan, edits: tuple[EditOperation, ...], *, withheld: Collection[str] = ()
) -> tuple[tuple[RequirementBinding, ...], frozenset[str]]:
    repair_ids = {identifier for edit in edits for identifier in edit.requirement_ids}
    edits_by_requirement: dict[str, list[EditOperation]] = {}
    for edit in edits:
        for identifier in edit.requirement_ids:
            edits_by_requirement.setdefault(identifier, []).append(edit)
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
            | (plan_counted_removal_source_ids(current) - repair_ids)
            | pending
            | frozenset(
                item.id
                for item in plan.requirements
                if item.status is RequirementStatus.NOT_APPLICABLE and item.id not in repair_ids
            )
        )
    # An edit's own replacement source is bound to that edit by design (the observe step marks
    # the still-visible source violated) and stays excluded from the prompt bindings; any other
    # excluded id bound by a repair is a real conflict. An edit with nothing left to bind after
    # the projection has no request row either, so every caller refuses it for this one reason.
    for edit in edits:
        if (set(edit.requirement_ids) - {edit.replacement_source_id}) & excluded:
            raise ValueError("an editor repair binds an inapplicable requirement")
        if not bound_requirement_ids(edit.requirement_ids, excluded):
            raise ValueError("an editor edit binds no requirement after projection")
    bindings = []
    attribute_subjects = attribute_edit_subject_ids(plan, edits)
    for item in plan.requirements:
        if item.id in excluded:
            continue
        removal = False
        text = item.text
        if item.id in repair_ids:
            if item.negative_target == "predicate":
                raise ValueError("a bound constraint cannot authorize an editor repair")
            disposition = RequirementDisposition.REPAIR
            removal = _is_removal_requirement(item, edits_by_requirement.get(item.id, ()))
        elif (
            membership_change
            and item.kind is RequirementKind.NEGATIVE
            and item.negative_target != "predicate"
        ):
            disposition = RequirementDisposition.CONSTRAINT
        else:
            disposition = RequirementDisposition.PROTECT
            if item.id in attribute_subjects:
                text = (
                    f"Keep the same subject and placement: {item.text}. "
                    "Preserve its other properties. Apply only the requested attribute change."
                )
        bindings.append(
            RequirementBinding(
                requirement_id=item.id,
                text=text,
                disposition=disposition,
                mandatory=True,
                removal=removal,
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


def editor_preservation(
    bindings: tuple[PreservationBinding, ...],
    excluded: Collection[str],
    plan: AuditPlan,
    edits: tuple[EditOperation, ...],
) -> tuple[PreservationBinding, ...]:
    """Project keep goals, using the property-scoped instruction for an edited subject."""

    subjects = attribute_edit_subject_ids(plan, edits)
    return tuple(
        item
        for item in scope_preservation(bindings, excluded)
        if not item.bound_requirement_ids or not subjects.issuperset(item.bound_requirement_ids)
    )
