"""CPU tests of R3-COUNT-SAME-TARGET: no physical instance is removed by two counted removals.

Plans are application-assembled from labelled ledger and verdict fixtures; SAM responses,
VLM selections and count readings are labelled doubles; no model, GPU or provider runs.
Class ids cite the pre-mortem catalogue (tasks/R3_COUNT_SAME_TARGET_PREMORTEM_GEMINI.md).
"""

from __future__ import annotations

import math
from datetime import UTC, datetime
from itertools import permutations
from pathlib import Path
from typing import Any

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

import image_correction.correction_review_operator as operator_module
from image_correction.audit_plan import COUNT_REMOVAL_SAME_ENTITY, RegionSelection
from image_correction.automatic_review import AutomaticRefusal
from image_correction.config import load_runtime_settings
from image_correction.correction_pipeline import SupportStatus
from image_correction.count_removal import (
    COUNT_REMOVAL_SHARED_INSTANCE,
    CountRemovalError,
    CountSelectionOutcome,
    check_removals_distinct,
    count_bindings,
)
from image_correction.evaluation_replay import canonical_plan_sha256
from image_correction.masking import combine_masks
from image_correction.reviewed_authorizations import runtime_config_sha256
from tests.support.tracked_configs import copy_tracked_tree, tracked_configs
from tests.unit.test_count_removal import (
    COUNT_REGION,
    PAIR_PROMPT,
    SIDE,
    pair_plan,
    sam_candidates,
)
from tests.unit.test_count_removal_merge import assemble, ledger_for, proposal, task
from tests.unit.test_count_removal_pairs import (
    PLATES_REGION,
    UniqueSam,
    _MintedError,
    pair_request,
)
from tests.unit.test_count_removal_pairs import (
    assemble as assemble_support,
)
from tests.unit.test_count_removal_support import EVIDENCE, ON, _with_count_settings
from tests.unit.test_edit_batching import examples
from tests.unit.test_missing_object_placement import validate_plan
from tests.unit.test_support_assembly import _mask
from tests.unit.test_support_preview import settings as preview_settings

ROOT = Path(__file__).resolve().parents[2]
OVERLAP = 0.5


def test_import_origin_is_the_worktree() -> None:
    import image_correction

    assert Path(image_correction.__file__).resolve().parent == ROOT / "src" / "image_correction"


# Grammar clustering at plan assembly (classes 1.1, 1.2, 4.1, 5.1, 5.2).


@pytest.mark.parametrize(
    "first,second",
    [
        (("Remove one cup", "cup", 1), ("Remove one of the cups", "cups", 1)),
        (("Remove one of the cups", "cups", 1), ("Remove one cup", "cup", 1)),
        (("Remove one person", "person", 1), ("Remove two people", "people", 2)),
        (("Remove two children", "children", 2), ("Remove one child", "child", 1)),
        (("Remove one mouse", "mouse", 1), ("Remove one of the mice", "mice", 1)),
        (("Remove one knife", "knife", 1), ("Remove one of the knives", "knives", 1)),
    ],
)
def test_number_forms_of_one_target_merge_to_the_summed_k(
    first: tuple[str, str, int], second: tuple[str, str, int]
) -> None:
    # F1: before the fix "cup" and "cups" were two removals that could select one cup.
    ledger, prompt = ledger_for([("attribute", first[0]), ("attribute", second[0])])
    payload = assemble(ledger, {0: proposal(first[2], first[1]), 1: proposal(second[2], second[1])})
    plan = validate_plan(payload, prompt)
    ids = [item.id for item in ledger.requirements[:2]]
    total = first[2] + second[2]
    (region,) = [item for item in plan.regions if item.selection is RegionSelection.COUNT]
    # The merged region queries the lead's SAM text, which every member text reads.
    assert (region.sam_text, region.selection_count) == (first[1], total)
    assert [item.requirement_ids for item in plan.edits] == [tuple(ids)]
    bindings = count_bindings(plan)
    assert {
        key: (value.removed, value.merged_change) for key, value in bindings.items()
    } == dict.fromkeys(ids, (total, -total))
    assert task(plan, total + 1).selection_count == total


def test_three_removals_merge_transitively_and_a_synonym_stays_apart() -> None:
    # 5.1/5.2: "cup", "cups", "two cups" are one cluster; "mug" no grammar reads, so it
    # stays its own removal and only the SAM instance check can keep it from the cups.
    items = ["Remove one cup", "Remove one of the cups", "Remove two cups", "Remove one mug"]
    ledger, prompt = ledger_for([("attribute", text) for text in items])
    payload = assemble(
        ledger,
        {
            0: proposal(1, "cup"),
            1: proposal(1, "cups"),
            2: proposal(2, "cups"),
            3: proposal(1, "mug"),
        },
    )
    plan = validate_plan(payload, prompt)
    counted = [
        (item.sam_text, item.selection_count)
        for item in plan.regions
        if item.selection is RegionSelection.COUNT
    ]
    assert counted == [("cup", 4), ("mug", 1)]


def test_a_total_and_a_change_of_two_number_forms_refuse_by_name() -> None:
    # 4.1: "two cups" (COUNT total of "cups") and "Remove one cup" (target "cup").
    ledger, _ = ledger_for(
        [("count", "two cups"), ("entity", "cups"), ("attribute", "Remove one cup")]
    )
    payload = assemble(ledger, {0: proposal(1, "cups"), 2: proposal(1, "cup")})
    assert (payload["recommendation"], payload["edits"]) == ("review", [])
    assert payload["open_questions"] == [
        f"Requirement {ledger.requirements[index].id} asks for a counted removal of a "
        f"target another counted removal names ({COUNT_REMOVAL_SAME_ENTITY})."
        for index in (0, 2)
    ]


def test_a_cluster_met_through_another_target_refuses_unless_each_text_reads_the_lead() -> None:
    # Review F2: the first text reads the second's target ("cups"), so they meet, but the
    # lead's SAM text is "mugs" and "Remove one of the cups" reads no removal of it: two
    # different SAM texts never merge on a mere meeting (kills ``len(texts) >= 1``).
    ledger, _ = ledger_for(
        [("attribute", "Remove one of the cups"), ("attribute", "Remove one mug")]
    )
    payload = assemble(ledger, {0: proposal(1, "mugs"), 1: proposal(1, "cups")})
    assert (payload["recommendation"], payload["edits"]) == ("review", [])
    assert [item.split(" asks")[0] for item in payload["open_questions"]] == [
        f"Requirement {ledger.requirements[index].id}" for index in (0, 1)
    ]


def test_a_member_text_reading_an_addition_of_the_lead_never_merges() -> None:
    # A text that reads the lead's target as a change of +2 meets it, but only removals
    # merge: a positive change refuses by name (kills dropping ``change < 0``).
    ledger, _ = ledger_for([("attribute", "Remove one cup"), ("attribute", "Add two more cups")])
    payload = assemble(ledger, {0: proposal(1, "cup"), 1: proposal(2, "cups")})
    assert (payload["recommendation"], payload["edits"]) == ("review", [])
    assert [item.split(" asks")[0] for item in payload["open_questions"]] == [
        f"Requirement {ledger.requirements[index].id}" for index in (0, 1)
    ]


def test_the_plan_validator_refuses_two_count_regions_whose_texts_read_each_other() -> None:
    # A plan from any producer: the plates region retargeted to "cup", which the cups
    # total "two cups" reads, is one entity counted by two removals.
    data = pair_plan().model_dump(mode="json")
    (plates,) = [item for item in data["regions"] if item["id"] == PLATES_REGION]
    plates["sam_text"] = "cup"
    with pytest.raises(ValidationError, match=COUNT_REMOVAL_SAME_ENTITY):
        validate_plan(data, PAIR_PROMPT)


# The selected-instance check (classes 1.3, 1.4, 2.1-2.3, 3.2-3.4, 8.1, 8.2).


def _selections(*boxes: tuple[tuple[int, int, int, int], ...]) -> dict[str, Any]:
    return {
        f"region_count_{number}": sam_candidates(
            tuple(_mask(box) for box in group), f"region_count_{number}"
        )
        for number, group in enumerate(boxes)
    }


def _check(selections: dict[str, Any], min_overlap: float = OVERLAP) -> None:
    check_removals_distinct(selections, width=SIDE, height=SIDE, min_overlap=min_overlap)


@pytest.mark.parametrize(
    "left,right,shared",
    [
        # 2.1 synonym or 1.3/1.4 unfolded spelling: SAM finds the same mask twice.
        ((0, 0, 2, SIDE), (0, 0, 2, SIDE), True),
        # 3.3 mask jitter: 24 of 32 pixels shared.
        ((0, 0, 4, SIDE), (1, 0, 5, SIDE), True),
        # 3.4 part-whole and 8.2 nesting: the smaller mask lies inside the larger.
        ((0, 0, 4, SIDE), (1, 1, 3, 3), True),
        # Exactly the configured half of the smaller mask.
        ((0, 0, 4, SIDE), (2, 0, 6, SIDE), True),
        # 8.1 touching instances: 8 of 32 pixels shared, so two objects.
        ((0, 0, 4, SIDE), (3, 0, 7, SIDE), False),
        ((0, 0, 2, SIDE), (4, 0, 6, SIDE), False),
    ],
)
def test_selections_sharing_an_instance_refuse_by_name(
    left: tuple[int, int, int, int], right: tuple[int, int, int, int], shared: bool
) -> None:
    selections = _selections((left,), (right,))
    if not shared:
        _check(selections)
        return
    with pytest.raises(CountRemovalError, match=COUNT_REMOVAL_SHARED_INSTANCE):
        _check(selections)


def test_the_threshold_is_the_configured_fraction_of_the_smaller_mask() -> None:
    half = _selections(((0, 0, 4, SIDE),), ((2, 0, 6, SIDE),))
    with pytest.raises(CountRemovalError, match=COUNT_REMOVAL_SHARED_INSTANCE):
        _check(half, 0.5)
    _check(half, 0.51)
    touching = _selections(((0, 0, 4, SIDE),), ((3, 0, 7, SIDE),))
    with pytest.raises(CountRemovalError, match=COUNT_REMOVAL_SHARED_INSTANCE):
        _check(touching, 0.25)
    _check(touching, 0.26)


def test_any_pair_of_any_selection_refuses() -> None:
    # 3.2: k = 2 apples {A1, A3} and one red apple {A1}; a third removal is disjoint.
    selections = _selections(
        ((0, 0, 1, SIDE), (4, 0, 5, SIDE)), ((6, 0, 7, SIDE),), ((4, 0, 5, SIDE),)
    )
    with pytest.raises(CountRemovalError, match=COUNT_REMOVAL_SHARED_INSTANCE):
        _check(selections)
    del selections["region_count_2"]
    _check(selections)
    _check({})


@pytest.mark.parametrize("value", [0, 0.0, -0.1, 1.5, math.nan, math.inf, True, "0.5"])
def test_an_invalid_threshold_refuses_by_name(value: Any) -> None:
    selections = _selections(((0, 0, 1, SIDE),), ((4, 0, 5, SIDE),))
    with pytest.raises(CountRemovalError, match="count_removal_overlap_unconfigured"):
        _check(selections, value)


def test_a_mask_its_digest_does_not_name_refuses() -> None:
    selections = _selections(((0, 0, 1, SIDE),), ((4, 0, 5, SIDE),))
    (item,) = selections["region_count_1"]
    selections["region_count_1"] = (item.model_copy(update={"mask_sha256": "0" * 64}),)
    with pytest.raises(CountRemovalError, match="count_removal_mask_invalid"):
        _check(selections)


def _pixels(box: tuple[int, int, int, int]) -> frozenset[tuple[int, int]]:
    return frozenset((x, y) for x in range(box[0], box[2]) for y in range(box[1], box[3]))


_box = st.tuples(
    st.integers(0, SIDE - 1), st.integers(0, SIDE - 1), st.integers(1, 4), st.integers(1, 4)
).map(lambda v: (v[0], v[1], min(SIDE, v[0] + v[2]), min(SIDE, v[1] + v[3])))


@settings(max_examples=examples(80), deadline=None)
@given(
    groups=st.lists(st.lists(_box, min_size=1, max_size=2), min_size=2, max_size=3),
    min_overlap=st.sampled_from([0.25, 0.5, 0.75, 1.0]),
)
@example(groups=[[(0, 0, 4, SIDE)], [(0, 0, 4, SIDE)]], min_overlap=1.0)
def test_no_instance_is_selected_by_two_removals_property(
    groups: list[list[tuple[int, int, int, int]]], min_overlap: float
) -> None:
    # Decision 130 invariant: the check refuses exactly when two selections of different
    # removals hold masks sharing at least ``min_overlap`` of the smaller one, in any order.
    def meets(left: tuple[int, int, int, int], right: tuple[int, int, int, int]) -> bool:
        a, b = _pixels(left), _pixels(right)
        return len(a & b) >= min_overlap * min(len(a), len(b))

    expected = any(
        meets(left, right)
        for number, group in enumerate(groups)
        for other in groups[number + 1 :]
        for left in group
        for right in other
    )
    for order in permutations(groups):
        selections = _selections(*(tuple(group) for group in order))
        if expected:
            with pytest.raises(CountRemovalError, match=COUNT_REMOVAL_SHARED_INSTANCE):
                _check(selections, min_overlap)
        else:
            _check(selections, min_overlap)


# Support assembly and the mint (the check runs on the bound selections at both).

# Cups A0 (x 0-3) and plates B0 (x 1-4) share 24 of 32 pixels; the rest are disjoint.
JITTER = {
    COUNT_REGION: (_mask((0, 0, 4, SIDE)), _mask((5, 0, 6, SIDE)), _mask((7, 0, 8, SIDE))),
    PLATES_REGION: (_mask((1, 0, 5, SIDE)), _mask((6, 0, 7, 4)), _mask((6, 4, 7, SIDE))),
}
JITTER_PICKS = {COUNT_REGION: ("cand-01",), PLATES_REGION: ("cand-11",)}


@pytest.mark.parametrize("min_overlap,ready", [(0.5, False), (0.75, False), (0.9, True)])
def test_assembly_reads_the_configured_threshold(min_overlap: float, ready: bool) -> None:
    request, _ = pair_request(
        JITTER, JITTER_PICKS, settings=preview_settings(same_instance_min_overlap=min_overlap)
    )
    work = assemble_support(request)
    if not ready:
        assert (work.support_status, work.support_reason_code) == (
            SupportStatus.NEEDS_REVIEW,
            COUNT_REMOVAL_SHARED_INSTANCE,
        )
        assert work.edit_request is None
        return
    assert work.support_status is SupportStatus.READY, work.support_reason_code
    expected = combine_masks(
        (JITTER[COUNT_REGION][0], JITTER[PLATES_REGION][0]), width=SIDE, height=SIDE
    )
    assert work.edit_request.native_mask.image.descriptor.sha256 == expected.sha256


def test_assembly_allows_a_selection_of_another_removals_kept_instance() -> None:
    # Decision 306b: cups removes A0, which overlaps B0 that plates keeps; plates removes
    # B1. Nothing is selected twice, so the editor runs and the count checks decide.
    request, _ = pair_request(JITTER, {COUNT_REGION: ("cand-01",), PLATES_REGION: ("cand-12",)})
    work = assemble_support(request)
    assert work.support_status is SupportStatus.READY, work.support_reason_code


@pytest.mark.asyncio
async def test_the_mint_refuses_two_selections_of_one_instance(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.unit import test_automatic_mint as mint_tests

    plan = pair_plan()
    h = await mint_tests.planned(project_tmp, project_root, monkeypatch)
    _with_count_settings(h, ON)
    original = operator_module._durable_review_bundle

    def two_removals(*args: Any, **kwargs: Any) -> Any:
        # Labelled setup: the stored bundle reads as the two-removal plan.
        record, bundle = original(*args, **kwargs)
        update = {"audit_plan": plan, "audit_plan_sha256": canonical_plan_sha256(plan)}
        return record, bundle.model_copy(update=update)

    def registration(_composition: Any, review: Any, **_kwargs: Any) -> Any:
        raise _MintedError(review.support_evidence.plural_candidates)

    monkeypatch.setattr(operator_module, "_durable_review_bundle", two_removals)
    monkeypatch.setattr(operator_module, "register_human_reviewed_plan", registration)
    # Both queries see the same three instances (a synonym pair, 2.1); each selection
    # alone is valid, but both pick the first instance.
    picks = {COUNT_REGION: "c0-0", PLATES_REGION: "c1-0"}
    asked: list[str] = []

    def selector(item: Any, _ledger: Any, _deadline: float) -> Any:
        asked.append(item.region_id)
        return CountSelectionOutcome((picks[item.region_id],), None), EVIDENCE

    sam = UniqueSam(count=3)
    try:
        with pytest.raises(AutomaticRefusal) as caught:
            operator_module.register_automatic_plan(
                h.composition,
                h.parent_id,
                evaluated_at=datetime.now(UTC),
                sam_executor=sam,
                count_selector=selector,
            )
        assert (caught.value.gate_id, caught.value.reason_code) == (
            "G29",
            f"automatic_{COUNT_REMOVAL_SHARED_INSTANCE}",
        )
        assert (asked, sam.calls) == ([COUNT_REGION, PLATES_REGION], 1)
    finally:
        await h.runtime.close()


# Configuration: every tracked profile declares the documented default; overrides load.


def _profiles(project_root: Path) -> list[Path]:
    configs = project_root / "configs"
    found = [configs / "dev.yaml", configs / "linux-h200.yaml"]
    for subdir in ("configs", "configs/services", "configs/evaluation"):
        found += tracked_configs(project_root, "*.example.yaml", subdir=subdir, recursive=False)
    return found


def test_every_correction_profile_declares_the_default(project_root: Path) -> None:
    import yaml

    declared = []
    for profile in _profiles(project_root):
        raw = yaml.safe_load(profile.read_text(encoding="utf-8"))
        if raw.get("correction") is not None:
            declared.append(raw["correction"]["support_preview"]["same_instance_min_overlap"])
    assert declared and declared == [OVERLAP] * len(declared)


@pytest.mark.parametrize("value", ["0.9", "0", "1.5", ".nan", "true", "'0.5'", None])
def test_the_threshold_override_loads_from_a_profile(
    project_tmp: Path, project_root: Path, value: str | None
) -> None:
    from image_correction.config import ConfigurationError

    root = project_tmp / "same-instance-config"
    copy_tracked_tree(project_root, root)
    text = (root / "configs" / "dev.yaml").read_text(encoding="utf-8")
    marker = "    same_instance_min_overlap: 0.5\n"
    assert text.count(marker) == 1
    replacement = "" if value is None else f"    same_instance_min_overlap: {value}\n"
    (root / "configs" / "overlap-dev.yaml").write_bytes(
        text.replace(marker, replacement).encode("utf-8")
    )
    if value != "0.9":
        with pytest.raises(ConfigurationError):
            load_runtime_settings("configs/overlap-dev.yaml", root)
        return
    changed = load_runtime_settings("configs/overlap-dev.yaml", root)
    default = load_runtime_settings("configs/dev.yaml", root)
    assert changed.settings.correction is not None
    assert changed.settings.correction.support_preview.same_instance_min_overlap == 0.9
    assert runtime_config_sha256(changed) != runtime_config_sha256(default)
