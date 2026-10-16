"""The narrowed plan a masked job edits after its out-of-region edits are dropped (B4a).

Decisions 375-378, 384: an edit whose own support lies wholly outside the user's mask is a
planner error. It is dropped, never edited and never widened to fit. The reviewed plan stays
whole and hash-bound (``ReviewedPlanReplay`` validates its digest); the editor request, the
pass planners and the edit rounds read a *view* of it without the dropped edits, the same
derivation the reference-pass scope uses. A view only ever removes: its edits are a subset of
the reviewed plan's, so a drop can never add authority.

Fail-closed rule: a dropped edit and every requirement that only it served are absent from
everything an editor sees. The requirements stay in the verification list (``work.requirements``
and the visual request), so a job with a dropped edit can never pass.
"""

from __future__ import annotations

from collections.abc import Collection

from image_correction.audit_plan import AuditPlan


def validated_drop(plan: AuditPlan, dropped: Collection[str]) -> tuple[str, ...]:
    """The dropped edit ids in plan order; unknown or repeated ids are refused."""

    ids = tuple(dropped)
    planned = [edit.id for edit in plan.edits]
    if len(set(ids)) != len(ids) or not set(ids) <= set(planned):
        raise ValueError("dropped edit ids must be distinct reviewed plan edits")
    return tuple(edit_id for edit_id in planned if edit_id in set(ids))


def narrowed_plan(plan: AuditPlan, dropped: Collection[str]) -> AuditPlan:
    """The plan without the dropped edits and the regions only they used.

    No validator runs on the copy (the full plan was validated and hashed); the copy exists
    only so the readers of ``plan.edits`` on the edit path see one consistent, smaller plan.
    """

    ids = set(validated_drop(plan, dropped))
    if not ids:
        return plan
    kept = tuple(edit for edit in plan.edits if edit.id not in ids)
    used = {region_id for edit in kept for region_id in edit.region_ids}
    return plan.model_copy(
        update={
            "edits": kept,
            "regions": tuple(region for region in plan.regions if region.id in used),
        }
    )


def withheld_requirement_ids(plan: AuditPlan, dropped: Collection[str]) -> tuple[str, ...]:
    """The requirements only dropped edits served, in plan order.

    They leave the editor request (a repair requirement needs an edit, and a protect one
    would be printed as "keep") but stay in the verification list.
    """

    ids = set(validated_drop(plan, dropped))
    if not ids:
        return ()
    kept = {
        requirement_id
        for edit in plan.edits
        if edit.id not in ids
        for requirement_id in edit.requirement_ids
    }
    gone = {
        requirement_id
        for edit in plan.edits
        if edit.id in ids
        for requirement_id in edit.requirement_ids
    }
    return tuple(item.id for item in plan.requirements if item.id in gone - kept)
