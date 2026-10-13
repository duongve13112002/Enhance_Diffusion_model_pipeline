"""Balanced chained-pass partition of a reviewed plan (decision 301d, R-252).

Pure and deterministic: the passes are a function of the reviewed plan, the route's
configured maximum of edits per request, its reference cap and the reference policy, so a
re-run from the same inputs replays the identical partition, bound by digest into every
pass report. No provider, mask or authority is touched here.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Collection, Mapping
from dataclasses import dataclass, replace
from typing import Literal

from image_correction.audit_plan import AuditPlan, EditOperationKind
from image_correction.reference_multipass import ReferencePass, ReferencePassRefusalError

# Protocol-bound search bound: the balanced first-fit search over coupled groups stops with
# a named refusal instead of an unbounded run (``edit_batch_partition_search_exhausted``).
PARTITION_SEARCH_NODE_LIMIT = 200_000
# Wire constant: the version of the digested partition document (v2: removals-first order).
PARTITION_DIGEST_VERSION = "edit-batch-partition-v2"
# Safety-neutral order of edit kinds (PM decision pending user review): global changes
# first, then removals, then other edits, then additions; ties keep plan order. Passes
# without an addition run first, then at most one pass mixing a removal and an addition
# where a balance-optimal partition allows it, then addition-only passes (``_pass_order``).
# Dependencies never rely on it, because dependent edits are coupled into one pass.
_OPERATION_RANK: Mapping[EditOperationKind, int] = {
    EditOperationKind.GLOBAL: 0,
    EditOperationKind.REMOVE: 1,
    EditOperationKind.ADD: 3,
}
_OTHER_RANK = 2

BatchMode = Literal["batched", "sequential"]


@dataclass(frozen=True, slots=True)
class EditGroup:
    """Edits that must share one editor request, in plan order, with their references."""

    edit_ids: tuple[str, ...]
    # Plan index of each edit, ascending (the group's place in plan order).
    positions: tuple[int, ...]
    reference_ids: tuple[str, ...]
    omitted_reference_ids: tuple[str, ...]
    rank: int
    # The group's edit kinds; only REMOVE and ADD steer the pass order.
    operations: frozenset[EditOperationKind] = frozenset()

    @property
    def removes(self) -> bool:
        return EditOperationKind.REMOVE in self.operations

    @property
    def adds(self) -> bool:
        return EditOperationKind.ADD in self.operations


class _UnionFind:
    def __init__(self, size: int) -> None:
        self._parent = list(range(size))

    def find(self, item: int) -> int:
        while self._parent[item] != item:
            self._parent[item] = self._parent[self._parent[item]]
            item = self._parent[item]
        return item

    def union(self, left: int, right: int) -> None:
        roots = sorted((self.find(left), self.find(right)))
        self._parent[roots[1]] = roots[0]


def coupling_groups(
    plan: AuditPlan,
    *,
    references_by_edit: Mapping[str, tuple[str, ...]],
    mandatory_reference_ids: frozenset[str],
    reference_cap: int,
    overflow_policy: Literal["refuse", "subset_non_mandatory"],
) -> tuple[EditGroup, ...]:
    """Close coupling over shared entities, regions (and their parents) and requirements.

    Two edits share a pass when they target the same entity, use the same region or
    region family (``parent_region_id``), or own requirements of one ``depends_on``
    component (a shared requirement included). Shared references never couple: each pass
    sends the references its own edits bind.
    """

    edits = plan.edits
    if set(references_by_edit) != {edit.id for edit in edits}:
        raise ReferencePassRefusalError("edit_batch_reference_binding_incomplete")
    if type(reference_cap) is not int or reference_cap < 0:
        raise ReferencePassRefusalError("edit_batch_reference_cap_invalid")
    sets = _UnionFind(len(edits))
    regions = {region.id: region for region in plan.regions}
    region_family = _UnionFind(len(plan.regions))
    region_index = {region.id: index for index, region in enumerate(plan.regions)}
    for index, region in enumerate(plan.regions):
        if region.parent_region_id is not None and region.parent_region_id in region_index:
            region_family.union(index, region_index[region.parent_region_id])
    requirement_index = {item.id: index for index, item in enumerate(plan.requirements)}
    requirement_family = _UnionFind(len(plan.requirements))
    for index, item in enumerate(plan.requirements):
        for dependency in item.depends_on:
            if dependency in requirement_index:
                requirement_family.union(index, requirement_index[dependency])
    owner: dict[tuple[str, object], int] = {}

    def claim(key: tuple[str, object], index: int) -> None:
        if key in owner:
            sets.union(owner[key], index)
        else:
            owner[key] = index

    for index, edit in enumerate(edits):
        for entity_id in edit.target_entity_ids:
            claim(("entity", entity_id), index)
        for region_id in edit.region_ids:
            if region_id not in regions:
                raise ReferencePassRefusalError("edit_batch_region_binding_invalid")
            claim(("region", region_family.find(region_index[region_id])), index)
        for requirement_id in edit.requirement_ids:
            if requirement_id not in requirement_index:
                raise ReferencePassRefusalError("edit_batch_requirement_binding_invalid")
            claim(
                ("requirement", requirement_family.find(requirement_index[requirement_id])),
                index,
            )
    members: dict[int, list[int]] = {}
    for index in range(len(edits)):
        members.setdefault(sets.find(index), []).append(index)
    groups: list[EditGroup] = []
    for indexes in members.values():
        ordered_refs = tuple(
            dict.fromkeys(
                reference_id
                for index in indexes
                for reference_id in references_by_edit[edits[index].id]
            )
        )
        kept = _trim_references(
            ordered_refs,
            mandatory_reference_ids.intersection(ordered_refs),
            reference_cap=reference_cap,
            overflow_policy=overflow_policy,
        )
        groups.append(
            EditGroup(
                edit_ids=tuple(edits[index].id for index in indexes),
                positions=tuple(indexes),
                reference_ids=kept,
                omitted_reference_ids=tuple(value for value in ordered_refs if value not in kept),
                rank=min(
                    _OPERATION_RANK.get(edits[index].operation, _OTHER_RANK) for index in indexes
                ),
                operations=frozenset(edits[index].operation for index in indexes),
            )
        )
    return tuple(sorted(groups, key=lambda group: (group.rank, group.positions[0])))


def _trim_references(
    ordered: tuple[str, ...],
    mandatory: frozenset[str],
    *,
    reference_cap: int,
    overflow_policy: Literal["refuse", "subset_non_mandatory"],
) -> tuple[str, ...]:
    """The ``object_overflow_policy`` rule, per coupled group (mandatory never dropped)."""

    if len(ordered) <= reference_cap:
        return ordered
    if overflow_policy == "refuse":
        raise ReferencePassRefusalError("edit_batch_reference_limit_exceeded")
    if len(mandatory) > reference_cap:
        raise ReferencePassRefusalError("edit_batch_mandatory_reference_limit_exceeded")
    optional = tuple(value for value in ordered if value not in mandatory)
    selected = mandatory | frozenset(optional[: reference_cap - len(mandatory)])
    return tuple(value for value in ordered if value in selected)


def partition_passes(
    groups: tuple[EditGroup, ...],
    *,
    mode: BatchMode,
    max_edits: int,
    reference_cap: int,
) -> tuple[ReferencePass, ...]:
    """The fewest passes, then the least largest pass, then the largest smallest pass.

    ``sequential`` runs one pass per coupled group. Every pass holds at most ``max_edits``
    edits and ``reference_cap`` distinct references; a coupled group above ``max_edits``
    is refused by name, never split. The pass count has no product cap (R-248): the
    runtime refuses a chain its deadline cannot hold (``edit_batch_deadline_exceeded``).
    Within the chosen balance level, a partition with at most one pass mixing a removal
    and an addition is preferred, so removals run before additions (``_pass_order``).
    """

    if type(max_edits) is not int or max_edits < 1:
        raise ReferencePassRefusalError("edit_batch_maximum_invalid")
    if not groups:
        raise ReferencePassRefusalError("edit_batch_plan_empty")
    if any(len(group.edit_ids) > max_edits for group in groups):
        raise ReferencePassRefusalError("coupled_group_exceeds_editor_capacity")
    if any(len(group.reference_ids) > reference_cap for group in groups):
        raise ReferencePassRefusalError("edit_batch_reference_limit_exceeded")
    total = sum(len(group.edit_ids) for group in groups)
    if mode == "sequential":
        return _numbered([(group,) for group in groups])
    budget = [PARTITION_SEARCH_NODE_LIMIT]
    # The order tie-break has its own bound; once spent, balance alone decides (never
    # more passes or a worse balance for the order).
    order_budget = [PARTITION_SEARCH_NODE_LIMIT]
    # One group per pass always fits, so the search ends at ``len(groups)`` passes.
    for count in range(-(-total // max_edits), len(groups) + 1):
        for high in range(-(-total // count), max_edits + 1):
            for low in range(min(total // count, high), 0, -1):
                bins = None
                if order_budget[0] > 0:
                    try:
                        bins = _search(
                            groups,
                            count=count,
                            high=high,
                            low=low,
                            cap=reference_cap,
                            budget=order_budget,
                            max_mixed=1,
                        )
                    except ReferencePassRefusalError:
                        order_budget[0] = 0
                if bins is None:
                    bins = _search(
                        groups, count=count, high=high, low=low, cap=reference_cap, budget=budget
                    )
                if bins is not None:
                    return _numbered([tuple(groups[item] for item in members) for members in bins])
    raise AssertionError("one coupled group per pass always fits")


def _pass_order(groups: tuple[EditGroup, ...]) -> tuple[int, int, int]:
    """Passes without an addition, then a pass mixing both, then addition-only passes."""

    adds = any(group.adds for group in groups)
    phase = 0 if not adds else 1 if any(group.removes for group in groups) else 2
    return (phase, *min((group.rank, group.positions[0]) for group in groups))


def _numbered(bins: list[tuple[EditGroup, ...]]) -> tuple[ReferencePass, ...]:
    ordered = sorted(bins, key=_pass_order)
    return tuple(_pass(index, members) for index, members in enumerate(ordered, start=1))


def _search(
    groups: tuple[EditGroup, ...],
    *,
    count: int,
    high: int,
    low: int,
    cap: int,
    budget: list[int],
    max_mixed: int | None = None,
) -> list[list[int]] | None:
    """Deterministic first-fit DFS: groups in order, bins in order, one empty bin tried.

    ``max_mixed`` bounds the bins holding both a removal and an addition.
    """

    sizes = [len(group.edit_ids) for group in groups]
    suffix = [0] * (len(groups) + 1)
    for index in range(len(groups) - 1, -1, -1):
        suffix[index] = suffix[index + 1] + sizes[index]
    loads = [0] * count
    refs: list[set[str]] = [set() for _ in range(count)]
    members: list[list[int]] = [[] for _ in range(count)]
    removes = [0] * count
    adds = [0] * count

    def mixed() -> int:
        return sum(1 for target in range(count) if removes[target] and adds[target])

    def place(index: int) -> bool:
        budget[0] -= 1
        if budget[0] < 0:
            raise ReferencePassRefusalError("edit_batch_partition_search_exhausted")
        if index == len(groups):
            return all(low <= load <= high for load in loads)
        # Bounds: the rest must fit the free room and fill every bin to ``low``.
        if suffix[index] > sum(high - load for load in loads):
            return False
        if suffix[index] < sum(max(0, low - load) for load in loads):
            return False
        group = groups[index]
        tried_empty = False
        for target in range(count):
            if loads[target] == 0:
                if tried_empty:
                    continue
                tried_empty = True
            if loads[target] + sizes[index] > high:
                continue
            merged = refs[target].union(group.reference_ids)
            if len(merged) > cap:
                continue
            previous = refs[target]
            loads[target] += sizes[index]
            refs[target] = merged
            members[target].append(index)
            removes[target] += group.removes
            adds[target] += group.adds
            if (max_mixed is None or mixed() <= max_mixed) and place(index + 1):
                return True
            adds[target] -= group.adds
            removes[target] -= group.removes
            members[target].pop()
            refs[target] = previous
            loads[target] -= sizes[index]
        return False

    return [list(items) for items in members] if place(0) else None


def _pass(index: int, groups: tuple[EditGroup, ...]) -> ReferencePass:
    # Edits keep plan order; references keep each group's reviewed order, groups in plan
    # order. A reference trimmed in one group but kept by another is sent, not omitted.
    ordered = sorted(groups, key=lambda group: group.positions[0])
    edits = sorted(
        (position, edit_id)
        for group in groups
        for position, edit_id in zip(group.positions, group.edit_ids, strict=True)
    )
    kept = tuple(dict.fromkeys(value for group in ordered for value in group.reference_ids))
    return ReferencePass(
        f"batch-{index}",
        tuple(edit_id for _, edit_id in edits),
        kept,
        tuple(
            dict.fromkeys(
                value
                for group in ordered
                for value in group.omitted_reference_ids
                if value not in kept
            )
        ),
    )


def narrow_pass(
    scope: ReferencePass, groups: tuple[EditGroup, ...], failing_edit_ids: Collection[str]
) -> ReferencePass:
    """A re-edit round's scope: the coupled groups of the failed edits, within one pass.

    Coupled edits never split, so a failed edit brings its whole group; the round keeps
    the pass's object ID, which binds it to the pass it re-edits.
    """

    failing = frozenset(failing_edit_ids)
    members = tuple(
        group
        for group in groups
        if failing.intersection(group.edit_ids) and set(group.edit_ids) <= set(scope.edit_ids)
    )
    if not failing or not failing <= {value for group in members for value in group.edit_ids}:
        raise ReferencePassRefusalError("edit_batch_round_scope_invalid")
    return replace(_pass(1, members), object_id=scope.object_id)


def partition_digest(
    passes: tuple[ReferencePass, ...], *, mode: BatchMode, max_edits: int, reference_cap: int
) -> str:
    """SHA-256 of the canonical partition, bound into every pass report."""

    document = {
        "version": PARTITION_DIGEST_VERSION,
        "mode": mode,
        "max_edits": max_edits,
        "reference_cap": reference_cap,
        "passes": [
            [
                item.object_id,
                list(item.edit_ids),
                list(item.reference_ids),
                list(item.omitted_reference_ids),
            ]
            for item in passes
        ],
    }
    encoded = json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(encoded.encode("ascii")).hexdigest()
