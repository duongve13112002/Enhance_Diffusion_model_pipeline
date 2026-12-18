"""An edit's own replaced source may be bound in its edit; any other excluded id may not."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from image_correction.audit_plan import EditOperationKind, RequirementKind, RequirementStatus
from image_correction.change_kinds import ChangeKind
from image_correction.editor_contracts import RequirementDisposition
from image_correction.editor_projection import editor_requirements
from image_correction.flux_correction_prompt import compile_flux_correction_plan


def _row(identifier: str, text: str, *, status: RequirementStatus) -> SimpleNamespace:
    return SimpleNamespace(
        id=identifier,
        kind=RequirementKind.ENTITY,
        text=text,
        status=status,
        depends_on=(),
        requested_edit=False,
        negative_target=None,
        source=SimpleNamespace(start=None, end=None),
    )


def _edit(identifier: str, requirement_ids: tuple[str, ...], source: str | None) -> SimpleNamespace:
    return SimpleNamespace(
        id=identifier,
        requirement_ids=requirement_ids,
        operation=EditOperationKind.REPLACE,
        change_kind=ChangeKind.OBJECT_REPLACE,
        target_entity_ids=(f"target-{identifier}",),
        region_ids=("reg1",),
        reference_ids=(),
        change_instruction=f"Replace the {identifier} object.",
        preserve_content=("table surface",),
        preserve_requirement_ids=((),),
        replacement_source_id=source,
    )


def _plan(requirements: list[SimpleNamespace], edits: list[SimpleNamespace]) -> SimpleNamespace:
    def build(**fields: object) -> SimpleNamespace:
        plan = SimpleNamespace(**fields)
        plan.model_copy = lambda *, update: build(**{**fields, **update})
        return plan

    return build(
        edit_job="edit-v1",
        requirements=requirements,
        edits=edits,
        regions=[SimpleNamespace(id="reg1", kind="existing", purpose="Object area.")],
    )


def _replace_plan(*, bind_source: bool = True) -> SimpleNamespace:
    ids = ("src", "new") if bind_source else ("new",)
    return _plan(
        [
            _row("src", "old noodle bowl", status=RequirementStatus.VIOLATED),
            _row("new", "a bowl of beef pho", status=RequirementStatus.VIOLATED),
            _row("keep", "a wooden table", status=RequirementStatus.SATISFIED),
        ],
        [_edit("ed1", ids, "src")],
    )


@pytest.mark.parametrize("bind_source", [True, False])
def test_own_replacement_source_is_excluded_and_never_a_conflict(bind_source: bool) -> None:
    plan = _replace_plan(bind_source=bind_source)
    bindings, excluded = editor_requirements(plan, plan.edits)  # type: ignore[arg-type]
    by_id = {item.requirement_id: item.disposition for item in bindings}
    assert "src" in excluded and "src" not in by_id
    assert by_id == {
        "new": RequirementDisposition.REPAIR,
        "keep": RequirementDisposition.PROTECT,
    }


def test_compiled_prompt_omits_the_bound_replacement_source() -> None:
    text = compile_flux_correction_plan(_replace_plan())  # type: ignore[arg-type]
    assert "a bowl of beef pho" in text and "old noodle bowl" not in text


def test_a_replaced_source_bound_by_a_different_edit_still_raises() -> None:
    plan = _plan(
        [
            _row("src1", "old bowl", status=RequirementStatus.VIOLATED),
            _row("new1", "pho", status=RequirementStatus.VIOLATED),
            _row("other", "a lamp", status=RequirementStatus.VIOLATED),
        ],
        [_edit("ed1", ("src1", "new1"), "src1"), _edit("ed2", ("src1", "other"), None)],
    )
    with pytest.raises(ValueError, match="inapplicable requirement"):
        editor_requirements(plan, plan.edits)  # type: ignore[arg-type]


def test_several_edits_each_with_their_own_source_pass() -> None:
    plan = _plan(
        [
            _row("src1", "old bowl", status=RequirementStatus.VIOLATED),
            _row("new1", "pho", status=RequirementStatus.VIOLATED),
            _row("src2", "old cup", status=RequirementStatus.VIOLATED),
            _row("new2", "tea", status=RequirementStatus.VIOLATED),
        ],
        [_edit("ed1", ("src1", "new1"), "src1"), _edit("ed2", ("src2", "new2"), "src2")],
    )
    bindings, excluded = editor_requirements(plan, plan.edits)  # type: ignore[arg-type]
    assert {item.requirement_id for item in bindings} == {"new1", "new2"}
    assert {"src1", "src2"} <= excluded


def test_a_withheld_id_bound_by_a_repair_still_raises() -> None:
    plan = _replace_plan()
    with pytest.raises(ValueError, match="inapplicable requirement"):
        editor_requirements(plan, plan.edits, withheld=("new",))  # type: ignore[arg-type]


def _grouped_replace(payload: dict[str, Any]) -> None:
    """The reviewed fixture rewritten into the observe step's grouped replacement shape."""

    payload["edit_job"] = "edit-v1"
    payload["requirements"] = [
        {
            **payload["requirements"][0],
            "id": "q1",
            "kind": "entity",
            "text": "old noodle bowl",
        },
        {
            **payload["requirements"][0],
            "id": "q2",
            "kind": "entity",
            "text": "a bowl of beef pho",
            "observation_type": "not_observed",
        },
    ]
    edit = payload["edits"][0]
    edit.update(
        operation="replace",
        change_kind="object_replace",
        requirement_ids=["q1", "q2"],
        replacement_source_id="q1",
        preserve_requirement_ids=[[]],
    )


def test_grouped_replacement_reaches_the_request_binding_check_and_the_flux_route() -> None:
    from image_correction.correction_pipeline import SupportStatus, _request_binding_problem
    from image_correction.deterministic_composite import NATIVE_ONLY_PRESERVATION
    from image_correction.editor_contracts import MaskTransport
    from image_correction.flux_prompt_preflight import compile_flux_plan_prompt
    from image_correction.openai_images_editor import compile_images_edit_instruction
    from image_correction.support_assembly import assemble_correction_pipeline_input
    from tests.unit.test_support_assembly import SamExecutor, _approved, _mask, _request, with_plan

    executor = SamExecutor((_mask((1, 1, 5, 6)),))
    support = _approved(with_plan(_request(), _grouped_replace), executor)
    plan = support.reviewed_plan.plan
    assert plan.edits[0].replacement_source_id == "q1"
    assert plan.edits[0].requirement_ids == ("q1", "q2")
    work = assemble_correction_pipeline_input(
        support,
        sam_executor=executor,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    assert work.support_status is SupportStatus.READY, work.support_reason_code
    request = work.edit_request
    assert request is not None and _request_binding_problem(work, request) is None
    assert [item.requirement_id for item in request.requirements] == ["q2"]
    assert request.edits[0].requirement_ids == ("q2",)
    assert request.regions[0].requirement_ids == ("q2",)
    compiled = compile_images_edit_instruction(
        request, projection="flux_correction_compact_v1", reference_tag_style=None
    )
    assert compiled.text == compile_flux_plan_prompt(
        plan,
        projection="flux_correction_compact_v1",
        mask_transport=MaskTransport.NATIVE_MASK,
        rewritten_intent=request.rewritten_intent,
    )
    assert "a bowl of beef pho" in compiled.text and "old noodle bowl" not in compiled.text


def test_user_reference_on_a_grouped_replace_binds_only_the_projected_ids() -> None:
    import hashlib
    import io
    from dataclasses import replace

    from PIL import Image

    from image_correction.correction_pipeline import SupportStatus, _request_binding_problem
    from image_correction.deterministic_composite import NATIVE_ONLY_PRESERVATION
    from image_correction.editor_contracts import ReferenceSupport
    from image_correction.support_assembly import assemble_correction_pipeline_input
    from image_correction.user_supplied_references import UserSuppliedReference
    from tests.unit.test_support_assembly import (
        SamExecutor,
        _approved,
        _capabilities,
        _mask,
        _request,
        with_plan,
    )

    buffer = io.BytesIO()
    Image.new("RGB", (4, 4), (200, 10, 10)).save(buffer, format="PNG")
    data = buffer.getvalue()
    reference = UserSuppliedReference(
        sha256=hashlib.sha256(data).hexdigest(),
        media_type="image/png",
        subject="red coat",
        data=data,
    )
    executor = SamExecutor((_mask((1, 1, 5, 6)),))
    request = _request(capabilities=_capabilities(references=ReferenceSupport.MULTIPLE))
    support = replace(
        _approved(with_plan(request, _grouped_replace), executor), user_references=(reference,)
    )
    work = assemble_correction_pipeline_input(
        support,
        sam_executor=executor,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    assert work.support_status is SupportStatus.READY, work.support_reason_code
    assert work.edit_request is not None
    assert _request_binding_problem(work, work.edit_request) is None
    assert [item.requirement_ids for item in work.edit_request.references] == [("q2",)]


def test_an_edit_with_nothing_left_to_bind_is_refused_with_one_reason_everywhere() -> None:
    from image_correction.correction_pipeline import SupportStatus
    from image_correction.deterministic_composite import NATIVE_ONLY_PRESERVATION
    from image_correction.editor_contracts import MaskTransport
    from image_correction.flux_prompt_preflight import compile_flux_plan_prompt
    from image_correction.support_assembly import assemble_correction_pipeline_input
    from tests.unit.test_support_assembly import SamExecutor, _approved, _mask, _request, with_plan

    def only_source(payload: dict[str, Any]) -> None:
        _grouped_replace(payload)
        payload["edits"][0]["requirement_ids"] = ["q1"]
        del payload["requirements"][1]

    executor = SamExecutor((_mask((1, 1, 5, 6)),))
    support = _approved(with_plan(_request(), only_source), executor)
    plan = support.reviewed_plan.plan
    assert plan.edits[0].requirement_ids == ("q1",)
    with pytest.raises(ValueError, match="binds no requirement"):
        editor_requirements(plan, plan.edits)
    with pytest.raises(ValueError, match="binds no requirement"):
        compile_flux_plan_prompt(
            plan, projection="flux_correction_compact_v1", mask_transport=MaskTransport.NATIVE_MASK
        )
    work = assemble_correction_pipeline_input(
        support,
        sam_executor=executor,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    assert work.support_status is SupportStatus.NEEDS_REVIEW
    assert work.support_reason_code == "edit_request_binding_invalid"


@settings(max_examples=60, deadline=None)
@given(count=st.integers(min_value=1, max_value=4), data=st.data())
def test_property_own_source_never_raises_and_foreign_excluded_id_always_raises(
    count: int, data: st.DataObject
) -> None:
    rows = []
    edits = []
    for index in range(count):
        rows.append(_row(f"src{index}", f"old {index}", status=RequirementStatus.VIOLATED))
        rows.append(_row(f"new{index}", f"new {index}", status=RequirementStatus.VIOLATED))
        bound_source = data.draw(st.booleans())
        ids = (f"src{index}", f"new{index}") if bound_source else (f"new{index}",)
        edits.append(_edit(f"ed{index}", ids, f"src{index}"))
    plan = _plan(rows, edits)
    bindings, excluded = editor_requirements(plan, plan.edits)  # type: ignore[arg-type]
    assert {f"src{index}" for index in range(count)} <= excluded
    assert not {item.requirement_id for item in bindings} & excluded

    if count > 1:
        victim = data.draw(st.integers(min_value=0, max_value=count - 1))
        foreign = f"src{(victim + 1) % count}"
        edits[victim] = _edit(
            f"ed{victim}", (*edits[victim].requirement_ids, foreign), f"src{victim}"
        )
        with pytest.raises(ValueError, match="inapplicable requirement"):
            editor_requirements(_plan(rows, edits), tuple(edits))  # type: ignore[arg-type]
