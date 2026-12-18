"""The user mask clips the planned support and reaches the editor request (decision 384)."""

from __future__ import annotations

import io
from dataclasses import replace

import pytest
from PIL import Image
from test_support_assembly import (
    SamExecutor,
    _approved,
    _capabilities,
    _mask,
    _request,
)

from image_correction.correction_pipeline import SupportStatus
from image_correction.deterministic_composite import NATIVE_ONLY_PRESERVATION
from image_correction.editor_contracts import MaskTransport
from image_correction.support_assembly import (
    SupportAssemblyRequest,
    assemble_correction_pipeline_input,
)
from image_correction.user_mask import (
    USER_MASK_EDITOR_UNSUPPORTED,
    USER_MASK_EXCLUDES_PLAN,
)

PLAN_BOX = (1, 1, 5, 6)


def pixels(data: bytes) -> list[int]:
    with Image.open(io.BytesIO(data)) as image:
        assert image.mode == "L" and image.size == (8, 8)
        return list(image.tobytes())


def assemble(user_mask: bytes | None, capabilities=None):  # type: ignore[no-untyped-def]
    executor = SamExecutor((_mask(PLAN_BOX),))
    request = _approved(
        _request(capabilities=capabilities) if capabilities else _request(), executor
    )
    request = replace(request, user_mask=user_mask)
    work = assemble_correction_pipeline_input(
        request,
        sam_executor=executor,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    return work, executor


def test_mask_inside_the_plan_reaches_the_editor_with_identical_pixels() -> None:
    user = _mask((2, 2, 4, 4))
    work, _ = assemble(user)
    assert work.support_status is SupportStatus.READY
    assert work.edit_request is not None and work.edit_request.native_mask is not None
    assert pixels(work.edit_request.native_mask.image.data) == pixels(user)


def test_mask_covering_the_plan_leaves_the_planned_support_unchanged() -> None:
    work, _ = assemble(_mask((0, 0, 8, 8)))
    assert work.edit_request is not None and work.edit_request.native_mask is not None
    assert pixels(work.edit_request.native_mask.image.data) == pixels(_mask(PLAN_BOX))


def test_partial_overlap_sends_exactly_the_intersection() -> None:
    work, _ = assemble(_mask((3, 3, 8, 8)))
    assert work.edit_request is not None and work.edit_request.native_mask is not None
    assert pixels(work.edit_request.native_mask.image.data) == pixels(_mask((3, 3, 5, 6)))


def test_no_mask_keeps_the_planned_support_bytes() -> None:
    work, _ = assemble(None)
    assert work.edit_request is not None and work.edit_request.native_mask is not None
    assert work.edit_request.native_mask.image.data == _mask(PLAN_BOX)


def test_plan_wholly_outside_the_mask_stops_by_name_without_an_edit_request() -> None:
    work, _ = assemble(_mask((6, 6, 8, 8)))
    assert work.support_status is SupportStatus.NEEDS_REVIEW
    assert work.support_reason_code == USER_MASK_EXCLUDES_PLAN
    assert work.edit_request is None


def test_soft_guide_editor_gets_the_clipped_guide_and_no_native_mask() -> None:
    work, _ = assemble(_mask((2, 2, 4, 4)), _capabilities(MaskTransport.VISUAL_HINT))
    assert work.support_status is SupportStatus.READY
    assert work.edit_request is not None
    assert work.edit_request.native_mask is None
    assert work.edit_request.region_guide is not None


def test_mask_free_editor_refuses_a_masked_job_instead_of_dropping_the_mask() -> None:
    work, _ = assemble(_mask((2, 2, 4, 4)), _capabilities(MaskTransport.NONE))
    assert work.support_status is SupportStatus.UNSUPPORTED
    assert work.support_reason_code == USER_MASK_EDITOR_UNSUPPORTED
    assert work.edit_request is None


@pytest.mark.parametrize("bad", ["x", bytearray(b"x"), b""])
def test_user_mask_must_be_immutable_non_empty_bytes(bad: object) -> None:
    base = _request()
    with pytest.raises((TypeError, ValueError)):
        SupportAssemblyRequest(
            **{**{f: getattr(base, f) for f in base.__dataclass_fields__}, "user_mask": bad}
        )
