"""R3-EDIT-BATCHING (decision 301d, R-252): the balanced chained-pass partition.

CPU only; no provider, mask or model. Plans are real validated ``AuditPlan`` objects; the
brute-force partition oracle and the coupling oracle are test-only.
"""

from __future__ import annotations

import hashlib
import itertools
import json
from collections.abc import Mapping, Sequence
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

import image_correction.edit_batching as batching
from image_correction.audit_plan import AuditPlan, AuditPlanValidationContext, EditOperationKind
from image_correction.edit_batching import (
    PARTITION_DIGEST_VERSION,
    EditGroup,
    coupling_groups,
    narrow_pass,
    partition_digest,
    partition_passes,
)
from image_correction.reference_multipass import ReferencePass, ReferencePassRefusalError

SPAN = {"kind": "user_prompt", "ref": "original_prompt", "span": "objects"}
BOX = [0.1, 0.1, 0.5, 0.5]


def build_plan(
    entity_of: Sequence[int],
    *,
    deps: Mapping[int, Sequence[int]] | None = None,
    ops: Mapping[int, str] | None = None,
    refs: Mapping[int, Sequence[str]] | None = None,
    parent: Mapping[int, int] | None = None,
) -> AuditPlan:
    """A validated plan: edit i owns requirement qi and region ri.

    ``entity_of[i]`` is the visible entity edit i targets (an ``add`` gets its own absent
    entity); ``deps`` are requirement dependencies on earlier edits; ``parent`` makes ri a
    host subregion of rj, whose host region then also targets edit i's entity.
    """

    deps, ops, refs, parent = deps or {}, ops or {}, refs or {}, parent or {}
    hosted: dict[int, list[int]] = {}
    for child, host in parent.items():
        hosted.setdefault(host, []).append(child)
    requirements, entities, regions, edits = [], {}, [], []
    for index, entity in enumerate(entity_of):
        operation = ops.get(index, "attribute")
        added = operation == "add"
        entity_id = f"n{index}" if added else f"e{entity}"
        entities[entity_id] = {
            "id": entity_id,
            "description": f"Object {entity_id}",
            "visibility": "not_observed" if added else "visible",
            "box_xyxy_norm": None if added else BOX,
        }
        requirements.append(
            {
                "id": f"q{index}",
                "kind": "entity" if added else "attribute",
                "text": f"Requirement {index}",
                "source": SPAN,
                "depends_on": [f"q{value}" for value in deps.get(index, ())],
                "status": "violated",
                "evidence": "Not met.",
                "observation_type": "not_observed" if added else "visible",
            }
        )
        region: dict[str, Any] = {
            "id": f"r{index}",
            "kind": "existing",
            "target_entity_ids": [entity_id],
            "sam_text": "object",
            "selection": "roi",
            "selector_box_xyxy_norm": BOX,
            "parent_region_id": None,
            "box_xyxy_norm": None,
            "purpose": "Locate it.",
        }
        if added or index in parent:
            region.update(
                {
                    "kind": "placement" if added else "host_subregion",
                    "sam_text": None,
                    "selection": None,
                    "selector_box_xyxy_norm": None,
                    "parent_region_id": None if added else f"r{parent[index]}",
                    "box_xyxy_norm": [0.2, 0.2, 0.3, 0.3],
                }
            )
        regions.append(region)
        edits.append(
            {
                "id": f"ed{index}",
                "requirement_ids": [f"q{index}"],
                "operation": operation,
                "target_entity_ids": [entity_id],
                "region_ids": [f"r{index}"],
                "reference_ids": list(refs.get(index, ())),
                "change_instruction": "Change it.",
                "preserve_content": ["The rest of the image"],
            }
        )
    for host, children in hosted.items():
        regions[host]["target_entity_ids"] += [f"e{entity_of[child]}" for child in children]
    allowlist: dict[str, set[str]] = {}
    for index, values in refs.items():
        for value in values:
            allowlist.setdefault(value, set()).add(f"q{index}")
    context = AuditPlanValidationContext.model_validate(
        {
            "original_prompt": "objects",
            "user_selection_sources": {},
            "approved_standard_sources": {},
            "system_default_sources": {},
            "knowledge_candidate_ids": set(),
            "reference_ids": set(allowlist),
            "reference_requirement_allowlist": allowlist,
            "policy": {"placement_approval": "approved_scope"},
        }
    )
    payload = {
        "schema_version": "0.5",
        "stage": "audit_plan",
        "requirements": requirements,
        "entities": list(entities.values()),
        "knowledge_decisions": [],
        "regions": regions,
        "edits": edits,
        "retrieval_requests": [],
        "recommendation": "edit",
        "open_questions": [],
        "coverage_notes": "Covered.",
    }
    return AuditPlan.validate_payload(payload, context=context)


def groups_of(
    plan: AuditPlan,
    *,
    cap: int = 8,
    mandatory: frozenset[str] = frozenset(),
    policy: Any = "refuse",
) -> tuple[EditGroup, ...]:
    return coupling_groups(
        plan,
        references_by_edit={edit.id: tuple(edit.reference_ids) for edit in plan.edits},
        mandatory_reference_ids=mandatory,
        reference_cap=cap,
        overflow_policy=policy,
    )


def sizes(passes: Sequence[ReferencePass]) -> list[int]:
    return [len(item.edit_ids) for item in passes]


def refused(code: str) -> Any:
    return pytest.raises(ReferencePassRefusalError, match=f"^{code}$")


@pytest.mark.parametrize(
    ("count", "expected"),
    [(1, [1]), (5, [5]), (6, [3, 3]), (7, [4, 3]), (10, [5, 5]), (11, [4, 4, 3])],
)
def test_the_fewest_balanced_passes_for_independent_edits(count: int, expected: list[int]) -> None:
    # The user's examples (decision 301d): 6 -> 3 + 3, 11 -> 4 + 4 + 3 at a maximum of 5.
    plan = build_plan(range(count))
    passes = partition_passes(groups_of(plan), mode="batched", max_edits=5, reference_cap=0)
    assert sizes(passes) == expected
    assert [item.object_id for item in passes] == [f"batch-{n}" for n in range(1, len(passes) + 1)]
    assert sorted(edit for item in passes for edit in item.edit_ids) == sorted(
        edit.id for edit in plan.edits
    )


def test_a_coupled_group_shares_one_pass_and_an_oversized_one_refuses_by_name() -> None:
    # Six edits of one entity cannot be split across requests.
    plan = build_plan([0] * 6)
    (group,) = groups_of(plan)
    with refused("coupled_group_exceeds_editor_capacity"):
        partition_passes((group,), mode="batched", max_edits=5, reference_cap=0)
    (single,) = partition_passes((group,), mode="batched", max_edits=6, reference_cap=0)
    assert single.edit_ids == tuple(f"ed{index}" for index in range(6))


def test_dependencies_and_region_families_couple_but_shared_references_do_not() -> None:
    dependent = build_plan([0, 1, 2], deps={2: (0,)})
    assert [group.edit_ids for group in groups_of(dependent)] == [("ed0", "ed2"), ("ed1",)]
    family = build_plan([0, 1, 2], parent={1: 0})
    assert [group.edit_ids for group in groups_of(family)] == [("ed0", "ed1"), ("ed2",)]
    shared = build_plan([0, 1], refs={0: ("ref-a",), 1: ("ref-a",)})
    groups = groups_of(shared, cap=1)
    assert [group.edit_ids for group in groups] == [("ed0",), ("ed1",)]
    # Each pass sends the references its own edits bind.
    passes = partition_passes(groups, mode="batched", max_edits=1, reference_cap=1)
    assert [item.reference_ids for item in passes] == [("ref-a",), ("ref-a",)]


def test_removals_run_first_and_additions_last_in_plan_order_otherwise() -> None:
    plan = build_plan([0, 1, 2, 3], ops={0: "add", 2: "remove"})
    assert [group.edit_ids for group in groups_of(plan)] == [
        ("ed2",),
        ("ed1",),
        ("ed3",),
        ("ed0",),
    ]
    # Each group records its plan operations: the F2 order reads removals and additions there.
    assert [(group.removes, group.adds) for group in groups_of(plan)] == [
        (True, False),
        (False, False),
        (False, False),
        (False, True),
    ]
    passes = partition_passes(groups_of(plan), mode="sequential", max_edits=5, reference_cap=0)
    assert [item.edit_ids for item in passes] == [("ed2",), ("ed1",), ("ed3",), ("ed0",)]
    # Within a batched pass the edits keep plan order.
    (combined,) = partition_passes(groups_of(plan), mode="batched", max_edits=5, reference_cap=0)
    assert combined.edit_ids == ("ed0", "ed1", "ed2", "ed3")


def test_sequential_runs_one_pass_per_coupled_group_without_a_pass_cap() -> None:
    plan = build_plan([0, 0, 1, 2])
    passes = partition_passes(groups_of(plan), mode="sequential", max_edits=5, reference_cap=0)
    assert [item.edit_ids for item in passes] == [("ed0", "ed1"), ("ed2",), ("ed3",)]


def test_the_pass_count_has_no_product_cap() -> None:
    # R-248 (decision 278): only the runtime deadline bounds the chain.
    passes = partition_passes(
        groups_of(build_plan(range(40))), mode="batched", max_edits=1, reference_cap=0
    )
    assert sizes(passes) == [1] * 40


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"max_edits": 0}, "edit_batch_maximum_invalid"),
        ({"max_edits": True}, "edit_batch_maximum_invalid"),
        ({"max_edits": 2.0}, "edit_batch_maximum_invalid"),
        ({"groups": ()}, "edit_batch_plan_empty"),
        ({"reference_cap": 0}, "edit_batch_reference_limit_exceeded"),
    ],
)
def test_invalid_partition_inputs_refuse_by_name(change: dict[str, Any], code: str) -> None:
    arguments: dict[str, Any] = {
        "groups": groups_of(build_plan([0, 1], refs={0: ("ref-a",)})),
        "mode": "batched",
        "max_edits": 1,
        "reference_cap": 1,
    } | change
    with refused(code):
        partition_passes(**arguments)


def test_the_search_bound_refuses_by_name(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(batching, "PARTITION_SEARCH_NODE_LIMIT", 1)
    with refused("edit_batch_partition_search_exhausted"):
        partition_passes(
            groups_of(build_plan(range(6))), mode="batched", max_edits=5, reference_cap=0
        )


KINDS = {
    "remove": EditOperationKind.REMOVE,
    "add": EditOperationKind.ADD,
    "attribute": EditOperationKind.ATTRIBUTE,
}
RANKS = {"remove": 1, "attribute": 2, "add": 3}


def kind_groups(spec: Sequence[tuple[str, int]]) -> tuple[EditGroup, ...]:
    """Independent groups ``(kind, size)`` named ``{kind}{index}-{n}``, in rank order."""

    groups, position = [], 0
    for index, (kind, size) in enumerate(spec):
        groups.append(
            EditGroup(
                tuple(f"{kind}{index}-{item}" for item in range(size)),
                tuple(range(position, position + size)),
                (),
                (),
                RANKS[kind],
                frozenset({KINDS[kind]}),
            )
        )
        position += size
    return tuple(sorted(groups, key=lambda group: (group.rank, group.positions[0])))


# Balance-only first fit mixes a removal and an addition in two passes here: (remove0,
# add4) and (add1, remove2); the same sizes allow one mixed pass.
MIXED = (("remove", 3), ("add", 2), ("remove", 2), ("attribute", 3), ("add", 1))


def heads(passes: Sequence[ReferencePass]) -> list[tuple[str, ...]]:
    return [tuple(sorted({edit.split("-")[0] for edit in item.edit_ids})) for item in passes]


def test_removals_run_before_additions_inside_the_balanced_partition() -> None:
    # F2: never at the cost of more passes or a worse balance (3 + 4 + 4 either way).
    passes = partition_passes(kind_groups(MIXED), mode="batched", max_edits=5, reference_cap=0)
    assert sizes(passes) == [3, 4, 4]
    assert heads(passes) == [("remove0",), ("add1", "remove2"), ("add4", "attribute3")]
    # A mix the balance forces runs after the removal-only passes.
    forced = kind_groups((("remove", 1), ("add", 1), ("remove", 1), ("remove", 1)))
    passes = partition_passes(forced, mode="batched", max_edits=2, reference_cap=0)
    assert heads(passes) == [("remove0", "remove2"), ("add1", "remove3")]


def test_a_spent_order_bound_keeps_the_balanced_partition(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[int | None] = []
    search = batching._search

    def spent(*args: Any, max_mixed: int | None = None, **kwargs: Any) -> Any:
        calls.append(max_mixed)
        if max_mixed is not None:
            raise ReferencePassRefusalError("edit_batch_partition_search_exhausted")
        return search(*args, **kwargs)

    monkeypatch.setattr(batching, "_search", spent)
    passes = partition_passes(kind_groups(MIXED), mode="batched", max_edits=5, reference_cap=0)
    # Balance alone decides once the order bound is spent; it is tried only once, and
    # passes without an addition still run first.
    assert sizes(passes) == [3, 4, 4] and calls[0] == 1 and calls.count(1) == 1
    assert heads(passes) == [("attribute3",), ("add4", "remove0"), ("add1", "remove2")]
    # Two passes cannot hold 3 + 3 + 2 within 4 each: the spent bound stays spent across the
    # balance levels the search walks before three passes.
    calls.clear()
    uneven = kind_groups((("remove", 3), ("add", 3), ("remove", 2)))
    passes = partition_passes(uneven, mode="batched", max_edits=4, reference_cap=0)
    assert heads(passes) == [("remove0",), ("remove2",), ("add1",)]
    assert calls.count(1) == 1 and len(calls) > 2


def test_reference_trimming_follows_the_overflow_policy_per_group() -> None:
    plan = build_plan([0, 0], refs={0: ("ref-a", "ref-b"), 1: ("ref-c",)})
    with refused("edit_batch_reference_limit_exceeded"):
        groups_of(plan, cap=2)
    (group,) = groups_of(plan, cap=2, mandatory=frozenset({"ref-c"}), policy="subset_non_mandatory")
    assert (group.reference_ids, group.omitted_reference_ids) == (("ref-a", "ref-c"), ("ref-b",))
    with refused("edit_batch_mandatory_reference_limit_exceeded"):
        groups_of(
            plan,
            cap=1,
            mandatory=frozenset({"ref-a", "ref-c"}),
            policy="subset_non_mandatory",
        )


def test_a_reference_trimmed_by_one_group_but_kept_by_another_is_sent() -> None:
    first = EditGroup(("ed0",), (0,), ("ref-a",), ("ref-b",), 2)
    second = EditGroup(("ed1",), (1,), ("ref-b",), (), 2)
    (single,) = partition_passes((first, second), mode="batched", max_edits=2, reference_cap=2)
    assert (single.reference_ids, single.omitted_reference_ids) == (("ref-a", "ref-b"), ())


@pytest.mark.parametrize(
    ("bindings", "cap", "code"),
    [
        ({"ed0": ()}, 1, "edit_batch_reference_binding_incomplete"),
        ({"ed0": (), "ed1": (), "ed9": ()}, 1, "edit_batch_reference_binding_incomplete"),
        ({"ed0": (), "ed1": ()}, -1, "edit_batch_reference_cap_invalid"),
        ({"ed0": (), "ed1": ()}, True, "edit_batch_reference_cap_invalid"),
    ],
)
def test_incomplete_bindings_or_an_invalid_cap_refuse(
    bindings: dict[str, tuple[str, ...]], cap: Any, code: str
) -> None:
    with refused(code):
        coupling_groups(
            build_plan([0, 1]),
            references_by_edit=bindings,
            mandatory_reference_ids=frozenset(),
            reference_cap=cap,
            overflow_policy="refuse",
        )


def test_a_round_narrows_to_the_failed_coupled_groups_of_its_own_pass() -> None:
    groups = groups_of(build_plan([0, 0, 1, 2]))
    scope = ReferencePass("batch-2", ("ed0", "ed1", "ed2"), (), ())
    narrowed = narrow_pass(scope, groups, ("ed1",))
    # A failed edit brings its whole coupled group and keeps the pass's object ID.
    assert (narrowed.object_id, narrowed.edit_ids) == ("batch-2", ("ed0", "ed1"))
    assert narrow_pass(scope, groups, ("ed2",)).edit_ids == ("ed2",)
    for failing in ((), ("ed3",), ("ed2", "ed3"), ("unknown",)):
        with refused("edit_batch_round_scope_invalid"):
            narrow_pass(scope, groups, failing)


def test_the_digest_is_the_canonical_partition_document() -> None:
    passes = partition_passes(
        groups_of(build_plan(range(6))), mode="batched", max_edits=5, reference_cap=0
    )
    document = {
        "version": PARTITION_DIGEST_VERSION,
        "mode": "batched",
        "max_edits": 5,
        "reference_cap": 0,
        "passes": [
            [item.object_id, list(item.edit_ids), list(item.reference_ids), []] for item in passes
        ],
    }
    expected = hashlib.sha256(
        json.dumps(document, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    digest = partition_digest(passes, mode="batched", max_edits=5, reference_cap=0)
    assert digest == expected
    for changed in (
        partition_digest(passes, mode="sequential", max_edits=5, reference_cap=0),
        partition_digest(passes, mode="batched", max_edits=4, reference_cap=0),
        partition_digest(passes, mode="batched", max_edits=5, reference_cap=1),
        partition_digest(passes[::-1], mode="batched", max_edits=5, reference_cap=0),
    ):
        assert changed != digest


def examples(count: int) -> int:
    """F6: ``count`` under the default ``ci`` profile, scaled by a wider loaded profile."""

    scaled = count * settings().max_examples // settings.get_profile("ci").max_examples
    return max(count, scaled)


def _oracle(
    loads: Sequence[int],
    references: Sequence[frozenset[str]],
    kinds: Sequence[tuple[bool, bool]],
    *,
    max_edits: int,
    cap: int,
) -> tuple[tuple[int, int, int], int] | None:
    """Test-only brute force: (passes, largest, -smallest) of the best partition, and the
    fewest passes mixing a removal and an addition (``kinds`` = (removes, adds)) among the
    partitions of that balance."""

    best: tuple[int, int, int] | None = None
    mixed = 0
    for count in range(1, len(loads) + 1):
        for assignment in itertools.product(range(count), repeat=len(loads)):
            if len(set(assignment)) != count:
                continue
            totals, used = [0] * count, [set[str]() for _ in range(count)]
            removes, adds = [False] * count, [False] * count
            for index, target in enumerate(assignment):
                totals[target] += loads[index]
                used[target] |= references[index]
                removes[target] |= kinds[index][0]
                adds[target] |= kinds[index][1]
            if max(totals) > max_edits or any(len(item) > cap for item in used):
                continue
            key = (count, max(totals), -min(totals))
            both = sum(left and right for left, right in zip(removes, adds, strict=True))
            if best is None or key < best:
                best, mixed = key, both
            elif key == best:
                mixed = min(mixed, both)
        if best is not None:
            return best, mixed
    return None


OPERATIONS = st.sampled_from(
    [
        frozenset({EditOperationKind.REMOVE}),
        frozenset({EditOperationKind.ATTRIBUTE}),
        frozenset({EditOperationKind.ADD}),
        frozenset({EditOperationKind.GLOBAL, EditOperationKind.ADD}),
        frozenset({EditOperationKind.REMOVE, EditOperationKind.ADD}),
    ]
)
RANK_OF = {
    EditOperationKind.GLOBAL: 0,
    EditOperationKind.REMOVE: 1,
    EditOperationKind.ATTRIBUTE: 2,
    EditOperationKind.ADD: 3,
}


@settings(max_examples=examples(150), deadline=None)
@given(
    loads=st.lists(st.integers(min_value=1, max_value=4), min_size=1, max_size=6),
    max_edits=st.integers(min_value=1, max_value=6),
    cap=st.integers(min_value=0, max_value=3),
    data=st.data(),
)
def test_the_partition_is_minimal_balanced_whole_and_deterministic(
    loads: list[int], max_edits: int, cap: int, data: Any
) -> None:
    # Decision 130 invariant: the fewest passes, then the least largest and the largest
    # smallest pass, every coupled group whole, at most M edits and the cap per pass; no
    # product cap on the pass count (R-248). F2: within that balance, removals run
    # before additions whenever a partition with at most one mixed pass exists.
    references = [frozenset(data.draw(st.sets(st.sampled_from("abc"), max_size=2))) for _ in loads]
    operations = [data.draw(OPERATIONS) for _ in loads]
    groups, position = [], 0
    for index, load in enumerate(loads):
        groups.append(
            EditGroup(
                tuple(f"g{index}-{item}" for item in range(load)),
                tuple(range(position, position + load)),
                tuple(sorted(references[index])),
                (),
                min(RANK_OF[value] for value in operations[index]),
                operations[index],
            )
        )
        position += load
    ordered = tuple(sorted(groups, key=lambda group: (group.rank, group.positions[0])))
    arguments: dict[str, Any] = {"mode": "batched", "max_edits": max_edits, "reference_cap": cap}
    kinds = [(group.removes, group.adds) for group in groups]
    oracle = _oracle(loads, references, kinds, max_edits=max_edits, cap=cap)
    if max(loads) > max_edits:
        expected_code: str | None = "coupled_group_exceeds_editor_capacity"
    elif any(len(item) > cap for item in references):
        expected_code = "edit_batch_reference_limit_exceeded"
    else:
        expected_code = None
    if expected_code is not None:
        with refused(expected_code):
            partition_passes(ordered, **arguments)
        return
    assert oracle is not None
    best, fewest_mixed = oracle
    passes = partition_passes(ordered, **arguments)
    counts = sizes(passes)
    assert (len(passes), max(counts), -min(counts)) == best
    assert partition_passes(ordered, **arguments) == passes
    for group in groups:
        holders = [item for item in passes if set(group.edit_ids) & set(item.edit_ids)]
        assert len(holders) == 1 and set(group.edit_ids) <= set(holders[0].edit_ids)
    for item in passes:
        assert len(item.reference_ids) <= cap
        order = [int(edit.split("-")[0][1:]) for edit in item.edit_ids]
        assert order == sorted(order)
    assert sorted(edit for item in passes for edit in item.edit_ids) == sorted(
        edit for group in groups for edit in group.edit_ids
    )
    owner = {edit: group for group in groups for edit in group.edit_ids}
    shape = [
        (
            any(owner[edit].removes for edit in item.edit_ids),
            any(owner[edit].adds for edit in item.edit_ids),
        )
        for item in passes
    ]
    if fewest_mixed <= 1:
        assert sum(removes and adds for removes, adds in shape) <= 1
        for (_, earlier_adds), (later_removes, _) in itertools.combinations(shape, 2):
            assert not (earlier_adds and later_removes)


@settings(max_examples=examples(60), deadline=None)
@given(data=st.data())
def test_coupling_is_the_closure_of_shared_entities_and_dependencies(data: Any) -> None:
    count = data.draw(st.integers(min_value=1, max_value=7))
    entity_of = data.draw(st.lists(st.integers(0, 3), min_size=count, max_size=count))
    deps = {
        index: tuple(sorted(data.draw(st.sets(st.integers(0, index - 1), max_size=2))))
        for index in range(1, count)
    }
    plan = build_plan(entity_of, deps=deps)
    # Independent oracle: connected components over shared entity or a dependency edge.
    parent = list(range(count))

    def find(item: int) -> int:
        while parent[item] != item:
            item = parent[item]
        return item

    for left, right in itertools.combinations(range(count), 2):
        if entity_of[left] == entity_of[right] or left in deps.get(right, ()):
            parent[find(right)] = find(left)
    expected = {
        tuple(f"ed{index}" for index in range(count) if find(index) == root)
        for root in {find(index) for index in range(count)}
    }
    groups = groups_of(plan)
    assert {group.edit_ids for group in groups} == expected
    assert [group.positions[0] for group in groups] == sorted(
        group.positions[0] for group in groups
    )
