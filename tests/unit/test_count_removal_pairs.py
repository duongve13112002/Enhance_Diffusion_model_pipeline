"""CPU tests of decision 303b: several counted removals in one plan, assembly and batching.

SAM responses and VLM selections are labelled doubles; no model, GPU or provider runs.
"""

from __future__ import annotations

import hashlib
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import image_correction.correction_review_operator as operator_module
from image_correction.automatic_review import AutomaticRefusal
from image_correction.correction_pipeline import PipelineStatus, SupportStatus
from image_correction.count_removal import CountSelectionOutcome, bind_selection, removal_task
from image_correction.edit_batching import coupling_groups, narrow_pass, partition_passes
from image_correction.edit_rounds import round_scope, round_skip_reason
from image_correction.evaluation_replay import canonical_plan_sha256
from image_correction.masking import combine_masks
from image_correction.support_assembly import effective_reference_ids
from image_correction.support_preview import (
    CountSelectionApproval,
    FrozenSupportPreview,
    PluralCandidateApproval,
    create_support_preview,
)
from tests.unit.test_count_removal import COUNT_REGION, SIDE, column_masks, pair_plan
from tests.unit.test_count_removal_support import (
    EVIDENCE,
    ON,
    PerQuerySam,
    _with_count_settings,
    assemble,
)
from tests.unit.test_edit_batching_execution import _round_inputs
from tests.unit.test_support_assembly import _mask, _request
from tests.unit.test_support_preview import settings as preview_settings
from tests.unit.test_support_preview_operator import SamDouble

ROOT = Path(__file__).resolve().parents[2]
PLATES_REGION = "region_count_2"


def columns(*indices: int) -> tuple[bytes, ...]:
    return tuple(_mask((index, 0, index + 1, SIDE)) for index in indices)


def pair_request(
    masks: dict[str, tuple[bytes, ...]], selected: dict[str, tuple[str, ...]]
) -> tuple[Any, FrozenSupportPreview]:
    """Two counted removals, each with its own bound k-selection, from one frozen preview."""

    plan = pair_plan()
    base = _request(selection="all")
    digest = canonical_plan_sha256(plan)
    replay = base.reviewed_plan.model_copy(
        update={
            "plan": plan,
            "provenance": base.reviewed_plan.provenance.model_copy(update={"plan_sha256": digest}),
        }
    )
    request = replace(
        base,
        reviewed_plan=replay,
        support_preview_settings=preview_settings(),
        evidence=replace(base.evidence, plan_sha256=digest),
    )
    payload = create_support_preview(request, PerQuerySam(masks), max_bytes=1_000_000)
    preview = FrozenSupportPreview.model_validate_json(payload, strict=True)
    assert preview.response is not None
    found = {item.query_id: item.candidates for item in preview.response.results}
    approvals = {}
    for item in preview.regions:
        candidates = found[item.region_id]
        task = removal_task(plan, item.region_id, candidates, width=SIDE, height=SIDE)
        binding = bind_selection(
            task,
            selected[item.region_id],
            candidates,
            width=SIDE,
            height=SIDE,
            selection_evidence_sha256=EVIDENCE,
        )
        approvals[item.region_id] = PluralCandidateApproval(
            region_id=item.region_id,
            candidate_ids=item.candidate_ids,
            sam_response_sha256=preview.sam_response_sha256,
            approve_envelope=False,
            count_selection=CountSelectionApproval.model_validate(
                {name: getattr(binding, name) for name in CountSelectionApproval.model_fields}
            ),
        )
    evidence = replace(
        request.evidence,
        preview_artifact_id="preview-1",
        preview_sha256=hashlib.sha256(payload).hexdigest(),
        plural_candidates=approvals,
    )
    return replace(request, evidence=evidence, frozen_support_preview=payload), preview


# PerQuerySam names query n's candidates ``cand-n1..``: the cups set is cand-0*, plates cand-1*.
DISJOINT = {COUNT_REGION: column_masks(3), PLATES_REGION: columns(4, 5, 6)}
DISJOINT_PICKS = {COUNT_REGION: ("cand-02",), PLATES_REGION: ("cand-12",)}


def test_import_origin_is_the_worktree() -> None:
    import image_correction

    assert Path(image_correction.__file__).resolve().parent == ROOT / "src" / "image_correction"


def test_two_removals_edit_exactly_both_unions_in_one_request() -> None:
    request, _ = pair_request(DISJOINT, DISJOINT_PICKS)
    work = assemble(request)
    assert work.support_status is SupportStatus.READY, work.support_reason_code
    expected = combine_masks((column_masks(3)[1], columns(5)[0]), width=SIDE, height=SIDE)
    assert work.edit_request.native_mask.image.descriptor.sha256 == expected.sha256
    assert [item.edit_id for item in work.edit_request.edits] == [
        "edit_requirement_0",
        "edit_requirement_2",
    ]


@pytest.mark.parametrize(
    "picks",
    [
        # Cups removes column 0, which plates keeps.
        {COUNT_REGION: ("cand-01",), PLATES_REGION: ("cand-12",)},
        # Plates removes column 0, which cups keeps.
        {COUNT_REGION: ("cand-02",), PLATES_REGION: ("cand-11",)},
    ],
)
def test_a_removal_of_an_instance_the_other_keeps_never_edits(
    picks: dict[str, tuple[str, ...]],
) -> None:
    # Decision 303b: each removal's must-keep includes the other removal's kept instances;
    # the assembly re-checks it, so a minted pair that breaks it never reaches the editor.
    request, _ = pair_request(
        {COUNT_REGION: column_masks(3), PLATES_REGION: columns(0, 4, 5)}, picks
    )
    work = assemble(request)
    assert (work.support_status, work.support_reason_code) == (
        SupportStatus.NEEDS_REVIEW,
        "count_removal_kept_instance_overlap",
    )
    assert work.edit_request is None


def test_two_removals_of_one_shared_instance_edit_it() -> None:
    # Both remove column 0 and neither keeps what the other removes: consistent, so edited.
    request, _ = pair_request(
        {COUNT_REGION: column_masks(3), PLATES_REGION: columns(0, 4, 5)},
        {COUNT_REGION: ("cand-01",), PLATES_REGION: ("cand-11",)},
    )
    work = assemble(request)
    assert work.support_status is SupportStatus.READY, work.support_reason_code


class UniqueSam(SamDouble):
    """Labelled SAM double: the shared one-pixel masks, with ids unique per query."""

    def segment(self, work_item: Any, *, timeout_seconds: float) -> Any:
        response = super().segment(work_item, timeout_seconds=timeout_seconds)
        results = tuple(
            result.model_copy(
                update={
                    "candidates": tuple(
                        item.model_copy(update={"candidate_id": f"c{number}-{index}"})
                        for index, item in enumerate(result.candidates)
                    )
                }
            )
            for number, result in enumerate(response.results)
        )
        return response.model_copy(update={"results": results})


@pytest.mark.asyncio
async def test_the_mint_refuses_a_removal_of_an_instance_the_other_keeps(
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

    monkeypatch.setattr(operator_module, "_durable_review_bundle", two_removals)
    # Both queries see the same three one-pixel instances; cups removes the first, which
    # plates keeps, while each selection alone is valid.
    picks = {COUNT_REGION: "c0-0", PLATES_REGION: "c1-1"}
    asked: list[str] = []

    def selector(task: Any, _ledger: Any, _deadline: float) -> Any:
        asked.append(task.region_id)
        return CountSelectionOutcome((picks[task.region_id],), None), EVIDENCE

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
            "automatic_count_removal_kept_instance_overlap",
        )
        assert asked == [COUNT_REGION, PLATES_REGION]
        assert sam.calls == 1 and mint_tests.routes_of(h) == []
    finally:
        await h.runtime.close()


def _pair_groups() -> tuple[Any, Any, Any]:
    support, _ = pair_request(DISJOINT, DISJOINT_PICKS)
    plan = support.reviewed_plan.plan
    groups = coupling_groups(
        plan,
        references_by_edit=effective_reference_ids(support),
        mandatory_reference_ids=frozenset(),
        reference_cap=0,
        overflow_policy="refuse",
    )
    return support, plan, groups


def test_two_removals_share_one_pass_and_both_passing_get_no_round() -> None:
    support, plan, groups = _pair_groups()
    cups, plates = plan.edits
    assert [group.edit_ids for group in groups] == [(cups.id,), (plates.id,)]
    (shared,) = partition_passes(groups, mode="batched", max_edits=5, reference_cap=0)
    assert shared.edit_ids == (cups.id, plates.id)
    result, binding = _round_inputs(plan, set())
    passed = SimpleNamespace(**{**vars(result), "status": PipelineStatus.PASSED_AUTOMATED_CHECKS})
    passed.reason_codes = ()
    assert round_scope(passed, binding, support, 2) is None
    assert round_skip_reason(passed, binding, support, within=shared.edit_ids) is None


def test_a_failed_removal_is_the_only_one_its_round_re_edits() -> None:
    support, plan, groups = _pair_groups()
    (shared,) = partition_passes(groups, mode="batched", max_edits=5, reference_cap=0)
    for failing in plan.edits:
        result, binding = _round_inputs(plan, set(failing.requirement_ids))
        owners = round_scope(result, binding, support, 2)
        assert owners is not None and owners.edit_ids == (failing.id,)
        assert narrow_pass(shared, groups, owners.edit_ids).edit_ids == (failing.id,)
        assert round_skip_reason(result, binding, support, within=shared.edit_ids) is None
    both = {value for edit in plan.edits for value in edit.requirement_ids}
    result, binding = _round_inputs(plan, both)
    owners = round_scope(result, binding, support, 2)
    assert owners is not None and owners.edit_ids == shared.edit_ids
