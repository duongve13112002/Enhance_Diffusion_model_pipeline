"""B4a: an edit wholly outside the user mask is dropped, never edited, never widened.

Decisions 375-378, 384 (R-261). The reviewed plan stays whole and hash-bound; the editor request
is a narrowed view, and the dropped requirements stay in the verification list so the job can
never pass. Doubles here are labelled: a SAM double answering fixed masks, a stub request for the
helper's refusal branches, and editor/verifier doubles that record what they were sent.
"""

from __future__ import annotations

import io
import json
from dataclasses import replace
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from out_of_region_fixtures import (
    BOX_A,
    BOX_B,
    DROPPED_TEXTS,
    KEPT_TEXTS,
    masked_request,
    two_edit_plan,
)
from PIL import Image
from pydantic import ValidationError
from test_support_assembly import _mask

from image_correction.audit_plan import RegionKind
from image_correction.correction_pipeline import (
    CorrectionPipelineInput,
    SupportStatus,
    _request_binding_problem,
)
from image_correction.deterministic_composite import NATIVE_ONLY_PRESERVATION
from image_correction.masking import validate_mask_png
from image_correction.region_scope import narrowed_plan, validated_drop, withheld_requirement_ids
from image_correction.support_assembly import (
    _out_of_region_scope,
    assemble_correction_pipeline_input,
)
from image_correction.user_mask import (
    OUT_OF_REGION_SCOPE_MISMATCH,
    OUT_OF_REGION_UNSUPPORTED,
    USER_MASK_EXCLUDES_PLAN,
)

PLAN = two_edit_plan().plan
USER_ON_A = _mask((0, 0, 4, 4))


def assemble(user_mask: bytes | None, **kwargs: Any) -> Any:
    request, sam = masked_request(user_mask, **kwargs)
    return assemble_correction_pipeline_input(
        request,
        sam_executor=sam,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )


def pixels(data: bytes) -> list[int]:
    with Image.open(io.BytesIO(data)) as image:
        return list(image.convert("L").tobytes())


def test_the_plan_fixture_has_two_independent_edits() -> None:
    assert [edit.id for edit in PLAN.edits] == ["ed1", "ed2"]
    assert [item.id for item in PLAN.requirements] == ["q1", "q2"]


def test_an_edit_outside_the_mask_is_dropped_and_the_request_is_the_kept_view() -> None:
    work = assemble(USER_ON_A)
    assert work.support_status is SupportStatus.READY
    assert work.dropped_edit_ids == ("ed2",)
    assert work.dropped_requirement_ids == ("q2",)
    request = work.edit_request
    assert request is not None
    assert [edit.edit_id for edit in request.edits] == ["ed1"]
    assert {item.requirement_id for item in request.requirements} == {"q1"}
    assert {item.region_id for item in request.regions} == {"r-a"}
    assert {item.text for item in request.preservation} == {KEPT_TEXTS[2]}
    assert request.preservation[0].bound_requirement_ids == ()
    assert request.native_mask is not None
    assert request.native_mask.region_ids == ("r-a",) and request.native_mask.edit_ids == ("ed1",)


def test_a_legacy_unbound_goal_cannot_be_scoped_across_a_drop() -> None:
    work = assemble(USER_ON_A, legacy_preservation=True)
    assert work.support_status is SupportStatus.NEEDS_REVIEW
    assert work.support_reason_code == "editor_preservation_provenance_unbound"
    assert work.edit_request is None
    assert {item.requirement_id for item in work.requirements} == {"q1", "q2"}


def test_the_dropped_requirement_stays_in_the_frozen_verification_list() -> None:
    work = assemble(USER_ON_A)
    assert {item.requirement_id for item in work.requirements} == {"q1", "q2"}
    assert all(item.mandatory and item.applicable for item in work.requirements)
    # The preservation goals follow the kept edits; the dropped edit's goal leaves with it.
    assert {item.preservation_id for item in work.preservation_goals} == {
        item.preservation_id for item in work.edit_request.preservation
    }


def test_nothing_the_dropped_edit_says_reaches_the_editor_request() -> None:
    work = assemble(USER_ON_A)
    assert work.edit_request is not None
    # Image bytes are not text; everything else (ids, instructions, requirement text) is.
    wire = json.dumps(work.edit_request.model_dump(mode="python"), default=lambda _: "<opaque>")
    for text in DROPPED_TEXTS:
        assert text not in wire
    for text in (KEPT_TEXTS[0], KEPT_TEXTS[1]):
        assert text in wire
    assert "ed2" not in wire and "q2" not in wire and "r-b" not in wire


def test_the_editor_visible_edits_are_a_subset_of_the_authorized_plan() -> None:
    work = assemble(USER_ON_A)
    assert work.edit_request is not None
    authorized = {edit.id for edit in work.reviewed_plan.plan.edits}
    visible = {edit.edit_id for edit in work.edit_request.edits}
    assert visible < authorized and not visible & set(work.dropped_edit_ids)
    assert visible | set(work.dropped_edit_ids) == authorized


def test_the_sent_support_is_the_kept_regions_inside_the_mask_and_never_wider() -> None:
    work = assemble(_mask((0, 0, 2, 8)))
    assert work.edit_request is not None and work.edit_request.native_mask is not None
    sent = pixels(work.edit_request.native_mask.image.data)
    # r-a (0,0,3,3) AND the mask (columns 0-1) is columns 0-1 of rows 0-2: 6 pixels.
    assert pixels(_mask((0, 0, 2, 3))) == sent
    diagnostic = work.diagnostic_support_mask_png
    assert diagnostic is not None and pixels(diagnostic) == sent


def test_a_mask_over_both_regions_drops_nothing_and_keeps_the_full_request() -> None:
    work = assemble(_mask((0, 0, 8, 8)))
    assert work.dropped_edit_ids == () and work.dropped_requirement_ids == ()
    assert work.edit_request is not None
    assert [edit.edit_id for edit in work.edit_request.edits] == ["ed1", "ed2"]


def test_a_job_without_a_mask_never_drops() -> None:
    work = assemble(None)
    assert work.dropped_edit_ids == ()
    assert work.edit_request is not None and len(work.edit_request.edits) == 2


def test_every_edit_outside_the_mask_keeps_the_existing_named_source_refusal() -> None:
    work = assemble(_mask((3, 3, 5, 5)))
    assert work.support_status is SupportStatus.NEEDS_REVIEW
    assert work.support_reason_code == USER_MASK_EXCLUDES_PLAN
    assert work.edit_request is None and work.dropped_edit_ids == ()


def test_a_declared_scope_equal_to_the_geometry_is_accepted() -> None:
    work = assemble(USER_ON_A, dropped=("ed2",))
    assert work.support_status is SupportStatus.READY and work.dropped_edit_ids == ("ed2",)


@pytest.mark.parametrize("declared", [(), ("ed1",), ("ed1", "ed2")])
def test_a_declared_scope_that_differs_from_the_geometry_is_refused(
    declared: tuple[str, ...],
) -> None:
    work = assemble(USER_ON_A, dropped=declared)
    assert work.support_status is SupportStatus.NEEDS_REVIEW
    assert work.support_reason_code == OUT_OF_REGION_SCOPE_MISMATCH
    assert work.edit_request is None and work.dropped_edit_ids == ()


def test_a_declared_empty_scope_for_an_in_region_plan_is_accepted() -> None:
    work = assemble(_mask((0, 0, 8, 8)), dropped=())
    assert work.support_status is SupportStatus.READY and work.dropped_edit_ids == ()


@pytest.mark.parametrize(
    "declared",
    [("ed9",), ("ed2", "ed1"), ("ed2", "ed2"), ["ed2"], "ed2"],
)
def test_the_request_refuses_a_malformed_declared_scope(declared: Any) -> None:
    request, _ = masked_request(USER_ON_A)
    with pytest.raises(ValueError):
        replace(request, dropped_edit_ids=declared)


def test_the_request_refuses_a_declared_drop_for_an_unmasked_job() -> None:
    request, _ = masked_request(None)
    with pytest.raises(ValueError):
        replace(request, dropped_edit_ids=("ed2",))


def test_the_pipeline_input_refuses_a_scope_that_is_not_a_function_of_the_plan() -> None:
    work = assemble(USER_ON_A)
    fields = {name: getattr(work, name) for name in CorrectionPipelineInput.model_fields}
    for bad in (
        {"dropped_requirement_ids": ()},
        {"dropped_requirement_ids": ("q1",)},
        {"dropped_edit_ids": ("ed9",), "dropped_requirement_ids": ()},
        {"dropped_edit_ids": ("ed1", "ed2"), "dropped_requirement_ids": ("q1", "q2")},
    ):
        with pytest.raises(ValidationError):
            CorrectionPipelineInput(**{**fields, **bad})


def test_the_editor_request_of_the_full_plan_is_refused_beside_a_dropped_scope() -> None:
    dropped_work = assemble(USER_ON_A)
    full_work = assemble(_mask((0, 0, 8, 8)))
    assert full_work.edit_request is not None and dropped_work.edit_request is not None
    assert _request_binding_problem(dropped_work, dropped_work.edit_request) is None
    # A request that still carries the dropped edit is a tamper, not a narrowing.
    assert _request_binding_problem(dropped_work, full_work.edit_request) is not None


@pytest.mark.parametrize("declared", [(), ("ed2",)])
def test_a_stored_authorization_never_carries_the_drop_scope(declared: tuple[str, ...]) -> None:
    from image_correction.reviewed_authorizations import (
        ReviewedAuthorizationError,
        _encode_authorization,
    )

    request, _ = masked_request(USER_ON_A, dropped=declared)
    authorization = SimpleNamespace(support_request=request)
    with pytest.raises(ReviewedAuthorizationError, match="route overlay"):
        _encode_authorization(authorization)  # type: ignore[arg-type]


# --- the narrowing helpers ---


def test_the_narrowed_plan_is_a_subset_view_and_the_full_plan_is_unchanged() -> None:
    view = narrowed_plan(PLAN, ("ed2",))
    assert [edit.id for edit in view.edits] == ["ed1"]
    assert [region.id for region in view.regions] == ["r-a"]
    assert [edit.id for edit in PLAN.edits] == ["ed1", "ed2"]
    assert narrowed_plan(PLAN, ()) is PLAN
    assert withheld_requirement_ids(PLAN, ("ed2",)) == ("q2",)
    assert withheld_requirement_ids(PLAN, ()) == ()


@pytest.mark.parametrize("bad", [("ed9",), ("ed1", "ed1")])
def test_the_helpers_refuse_unknown_or_repeated_ids(bad: tuple[str, ...]) -> None:
    for helper in (validated_drop, narrowed_plan, withheld_requirement_ids):
        with pytest.raises(ValueError):
            helper(PLAN, bad)


@given(
    dropped=st.lists(st.sampled_from(["ed1", "ed2"]), unique=True, max_size=2),
)
def test_the_narrowed_view_only_ever_removes(dropped: list[str]) -> None:
    view = narrowed_plan(PLAN, tuple(dropped))
    assert {edit.id for edit in view.edits} == {"ed1", "ed2"} - set(dropped)
    assert {region.id for region in view.regions} <= {region.id for region in PLAN.regions}
    assert set(withheld_requirement_ids(PLAN, tuple(dropped))) <= {
        item.id for item in PLAN.requirements
    }
    # A requirement is withheld only when no kept edit serves it.
    served = {value for edit in view.edits for value in edit.requirement_ids}
    assert not served & set(withheld_requirement_ids(PLAN, tuple(dropped)))


# --- the property: geometry decides, the region is never widened ---


def boxes() -> st.SearchStrategy[tuple[int, int, int, int]]:
    return st.tuples(
        st.integers(0, 7), st.integers(0, 7), st.integers(1, 8), st.integers(1, 8)
    ).filter(lambda box: box[2] > box[0] and box[3] > box[1])


def covered(box: tuple[int, int, int, int]) -> set[tuple[int, int]]:
    return {(x, y) for x in range(box[0], box[2]) for y in range(box[1], box[3])}


@settings(
    max_examples=60,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.function_scoped_fixture],
)
@given(box_a=boxes(), box_b=boxes(), user_box=boxes())
def test_the_drop_follows_the_geometry_and_the_sent_support_is_never_widened(
    box_a: tuple[int, int, int, int],
    box_b: tuple[int, int, int, int],
    user_box: tuple[int, int, int, int],
) -> None:
    user = covered(user_box)
    hits = {"ed1": bool(covered(box_a) & user), "ed2": bool(covered(box_b) & user)}
    work = assemble(_mask(user_box), boxes={"r-a": box_a, "r-b": box_b})
    if not any(hits.values()):
        assert work.support_reason_code == USER_MASK_EXCLUDES_PLAN and work.edit_request is None
        return
    assert work.support_status is SupportStatus.READY
    assert set(work.dropped_edit_ids) == {edit for edit, hit in hits.items() if not hit}
    assert work.edit_request is not None and work.edit_request.native_mask is not None
    sent = {
        (index % 8, index // 8)
        for index, value in enumerate(pixels(work.edit_request.native_mask.image.data))
        if value == 255
    }
    kept_union: set[tuple[int, int]] = set()
    if hits["ed1"]:
        kept_union |= covered(box_a)
    if hits["ed2"]:
        kept_union |= covered(box_b)
    # Exactly the kept regions AND the mask: inside the mask, inside the plan, nothing added.
    assert sent == kept_union & user
    assert {edit.edit_id for edit in work.edit_request.edits} == {
        edit for edit, hit in hits.items() if hit
    }


# --- the helper's refusal branches (labelled stub request: only the fields it reads) ---


def stub(**overrides: Any) -> Any:
    request, _ = masked_request(USER_ON_A)
    values = {
        "reviewed_plan": request.reviewed_plan,
        "user_mask": request.user_mask,
        "dropped_edit_ids": None,
        "auto_references": None,
    }
    return SimpleNamespace(**{**values, **overrides})


def region_masks() -> dict[str, Any]:
    return {
        region_id: validate_mask_png(_mask(box), width=8, height=8)
        for region_id, box in (("r-a", BOX_A), ("r-b", BOX_B))
    }


def source_payload() -> Any:
    request, _ = masked_request(USER_ON_A)
    from image_correction.support_assembly import _source_payload

    return _source_payload(request)


def test_a_relation_envelope_beside_a_drop_is_refused_by_name() -> None:
    envelopes: Any = (object(),)
    outcome = _out_of_region_scope(stub(), source_payload(), region_masks(), envelopes, None)
    assert outcome.reason == OUT_OF_REGION_UNSUPPORTED


def test_automatic_references_beside_a_drop_are_refused_by_name() -> None:
    outcome = _out_of_region_scope(
        stub(auto_references=object()), source_payload(), region_masks(), (), None
    )
    assert outcome.reason == OUT_OF_REGION_UNSUPPORTED


NARROWABLE_KINDS = frozenset({RegionKind.EXISTING, RegionKind.HOST_SUBREGION})


@pytest.mark.parametrize("kind", list(RegionKind))
def test_only_an_allowlisted_region_kind_may_sit_beside_a_drop(kind: RegionKind) -> None:
    # Fail closed: iterating the enum means a kind added later is refused until it is
    # deliberately allowlisted here and in ``_DROP_NARROWABLE_REGION_KINDS``.
    request, _ = masked_request(USER_ON_A)
    plan = request.reviewed_plan.plan
    regions = (plan.regions[0].model_copy(update={"kind": kind}), *plan.regions[1:])
    changed = SimpleNamespace(plan=plan.model_copy(update={"regions": regions}))
    outcome = _out_of_region_scope(
        stub(reviewed_plan=changed), source_payload(), region_masks(), (), None
    )
    if kind in NARROWABLE_KINDS:
        assert outcome == ("ed2",)
    else:
        assert outcome.reason == OUT_OF_REGION_UNSUPPORTED


def test_the_narrowable_region_kind_allowlist_is_exactly_the_two_plain_kinds() -> None:
    from image_correction.support_assembly import _DROP_NARROWABLE_REGION_KINDS

    assert _DROP_NARROWABLE_REGION_KINDS == NARROWABLE_KINDS


def test_those_branches_stay_silent_when_nothing_is_dropped() -> None:
    outcome = _out_of_region_scope(
        stub(user_mask=_mask((0, 0, 8, 8)), auto_references=object()),
        source_payload(),
        region_masks(),
        (object(),),
        None,
    )
    assert outcome == ()
