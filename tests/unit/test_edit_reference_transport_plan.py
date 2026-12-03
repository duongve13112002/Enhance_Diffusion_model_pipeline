import io

import pytest
from PIL import Image

from image_correction import reference_dispatch
from image_correction.editor_contracts import EditorReferenceBinding, ImageRole
from image_correction.images_edit_endpoint import build_image_payload
from image_correction.references import ReferenceRole


def _reference(width: int) -> EditorReferenceBinding:
    encoded = io.BytesIO()
    Image.new("RGB", (width, 4), "red").save(encoded, format="PNG")
    image = build_image_payload(
        encoded.getvalue(),
        media="image/png",
        image_id="ref",
        role=ImageRole.REFERENCE,
        max_image_pixels=64,
    )
    return EditorReferenceBinding(
        reference_id="ref",
        image=image,
        role=ReferenceRole.IDENTITY_REFERENCE,
        role_description="Reference subject",
        requirement_ids=("requirement",),
        edit_ids=("edit",),
        do_not_transfer=("background",),
    )


@pytest.mark.parametrize("width, expected", [(8, True), (4, False)])
def test_reference_dispatch_matches_planned_image(width: int, expected: bool) -> None:
    planned = _reference(8).image.descriptor
    scope = reference_dispatch.EDIT_REFERENCE_PLAN
    plan_token = scope.set(
        (
            reference_dispatch.PlannedEditReference(
                reference_id="ref",
                automatic=False,
                requirement_ids=(),
                original_sha256=planned.sha256,
                sent_sha256=planned.sha256,
                sent_width=8,
                sent_height=4,
                sent_byte_count=planned.byte_count,
            ),
        )
    )
    receipts: list[reference_dispatch.EditDispatch] = []
    dispatch_token = reference_dispatch.EDIT_DISPATCH.set(("job", receipts.append))
    sent = []
    try:
        try:
            reference = _reference(width)
            reference_dispatch.observe_edit_dispatch((reference,))
        except reference_dispatch.EditReferencePlanMismatchError:
            pass
        else:
            sent.append(reference.image.descriptor.sha256)
    finally:
        reference_dispatch.EDIT_DISPATCH.reset(dispatch_token)
        scope.reset(plan_token)
    assert bool(sent) is expected, "a fallback must refuse a different derivative before transport"
    assert len(receipts) == len(sent)
    if receipts:
        assert receipts[0].user[0].sent_sha256 == planned.sha256
