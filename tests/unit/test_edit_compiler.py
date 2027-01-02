"""Deterministic EDIT_INSTRUCTION_V06 compiler tests."""

from __future__ import annotations

import hashlib

from PIL import Image

from image_correction.contracts import ImageSize
from image_correction.edit_compiler import (
    GEMINI_GUIDE_APPENDIX_V06,
    LOCAL_NATIVE_MASK_APPENDIX_V06,
    EditorAppendixId,
    compile_edit_instruction,
)
from image_correction.editor_contracts import (
    CancellationSupport,
    CanvasMode,
    CanvasRequest,
    CapabilityEvidenceBinding,
    ConcurrencyEvidence,
    ConcurrencyMode,
    EditBinding,
    EditorCapabilities,
    EditorReferenceBinding,
    EditorRequest,
    IdempotencySupport,
    ImageDescriptor,
    ImageMediaType,
    ImagePayload,
    ImageRole,
    MaskExecutionEvidence,
    MaskTransport,
    NativeMaskBinding,
    PreservationBinding,
    PreservationMode,
    ReferenceSupport,
    RegionBinding,
    RegionGuideBinding,
    RegionSupportKind,
    RequirementBinding,
    RequirementDisposition,
)
from image_correction.masking import encode_binary_mask
from image_correction.references import ReferenceRole


def _image(image_id: str, role: ImageRole) -> ImagePayload:
    data = image_id.encode()
    if role in {ImageRole.REGION_GUIDE, ImageRole.NATIVE_MASK}:
        mask = Image.new("L", (8, 6))
        mask.putpixel((1, 1), 255)
        data = encode_binary_mask(mask)
    return ImagePayload(
        descriptor=ImageDescriptor(
            image_id=image_id,
            role=role,
            sha256=hashlib.sha256(data).hexdigest(),
            media_type=ImageMediaType.PNG,
            size=ImageSize(width=8, height=6),
            byte_count=len(data),
        ),
        data=data,
    )


def _evidence() -> CapabilityEvidenceBinding:
    return CapabilityEvidenceBinding(
        evidence_id="evidence-1",
        report_sha256="e" * 64,
        backend_id="backend-1",
        model_revision="model-rev-1",
        runtime_revision="runtime-rev-1",
    )


def capabilities(mask_transport: MaskTransport = MaskTransport.VISUAL_HINT) -> EditorCapabilities:
    mask_evidence = None
    if mask_transport is MaskTransport.NATIVE_MASK:
        mask_evidence = MaskExecutionEvidence(
            binding=_evidence(),
            convention="white pixels are editable",
            empty_full_partial_tested=True,
            source_canvas_tested=True,
        )
    concurrency = ConcurrencyEvidence(
        binding=_evidence(),
        mode=ConcurrencyMode.REQUEST_OVERLAP,
        observed_concurrent_requests=2,
    )
    return EditorCapabilities(
        capability_id="capability-1",
        backend_id="backend-1",
        provider_id="provider-1",
        model_id="model-1",
        model_revision="model-rev-1",
        runtime_revision="runtime-rev-1",
        mask_transport=mask_transport,
        reference_support=ReferenceSupport.MULTIPLE,
        max_reference_images=4,
        canvas_modes=frozenset({CanvasMode.SOURCE_SIZE}),
        cancellation=CancellationSupport.BEST_EFFORT,
        idempotency=IdempotencySupport.NONE,
        concurrency_mode=ConcurrencyMode.REQUEST_OVERLAP,
        max_concurrent_requests=2,
        raw_candidate_output=True,
        reference_manifest_required=False,
        mask_execution_evidence=mask_evidence,
        concurrency_evidence=concurrency,
    )


def request_payload(
    mask_transport: MaskTransport = MaskTransport.VISUAL_HINT,
    active_capabilities: EditorCapabilities | None = None,
    preservation_mode: PreservationMode = PreservationMode.SEMANTIC,
) -> dict[str, object]:
    source = _image("source-image", ImageRole.SOURCE)
    reference = EditorReferenceBinding(
        reference_id="reference-1",
        image=_image("reference-image", ImageRole.REFERENCE),
        role=ReferenceRole.COMPONENT_EVIDENCE,
        role_description="Approved identifying design for the requested detail.",
        requirement_ids=("requirement-1",),
        edit_ids=("edit-1",),
        region_ids=("region-1",),
        allowed_transfers=("cap emblem geometry",),
        do_not_transfer=("face", "background", "camera angle"),
    )
    guide = None
    native_mask = None
    if mask_transport is MaskTransport.VISUAL_HINT:
        guide = RegionGuideBinding(
            image=_image("guide-image", ImageRole.REGION_GUIDE),
            region_ids=("region-1",),
            edit_ids=("edit-1",),
        )
    elif mask_transport is MaskTransport.NATIVE_MASK:
        native_mask = NativeMaskBinding(
            image=_image("mask-image", ImageRole.NATIVE_MASK),
            region_ids=("region-1",),
            edit_ids=("edit-1",),
        )
    return {
        "request_id": "request-1",
        "plan_id": "plan-1",
        "plan_sha256": "a" * 64,
        "source": source,
        "requirements": (
            RequirementBinding(
                requirement_id="requirement-1",
                text="The cap includes the approved emblem.",
                disposition=RequirementDisposition.REPAIR,
                mandatory=True,
            ),
            RequirementBinding(
                requirement_id="requirement-2",
                text="The person's identity remains recognizable.",
                disposition=RequirementDisposition.PROTECT,
                mandatory=True,
            ),
        ),
        "preservation": (
            PreservationBinding(
                preservation_id="preserve-1",
                text="Preserve the face and background.",
                mandatory=True,
            ),
        ),
        "regions": (
            RegionBinding(
                region_id="region-1",
                support_kind=RegionSupportKind.VISIBLE,
                requirement_ids=("requirement-1",),
                edit_ids=("edit-1",),
                source_sha256=source.descriptor.sha256,
                description="Only the visible cap emblem area.",
            ),
        ),
        "edits": (
            EditBinding(
                edit_id="edit-1",
                requirement_ids=("requirement-1",),
                region_ids=("region-1",),
                reference_ids=("reference-1",),
                preservation_ids=("preserve-1",),
                change_instruction="Regenerate the emblem using its approved geometry.",
            ),
        ),
        "references": (reference,),
        "selected_mask_transport": mask_transport,
        "region_guide": guide,
        "native_mask": native_mask,
        "preservation_mode": preservation_mode,
        "canvas": CanvasRequest(mode=CanvasMode.SOURCE_SIZE),
        "capabilities": active_capabilities or capabilities(mask_transport),
    }


def request(
    mask_transport: MaskTransport = MaskTransport.VISUAL_HINT,
    active_capabilities: EditorCapabilities | None = None,
    preservation_mode: PreservationMode = PreservationMode.SEMANTIC,
) -> EditorRequest:
    return EditorRequest.model_validate(
        request_payload(mask_transport, active_capabilities, preservation_mode)
    )


def test_compiler_preserves_arbitrary_caption_language_without_inventing_a_plan() -> None:
    payload = request_payload()
    multilingual = "赤い傘、文字は『雨の日』— giữ nguyên khuôn mặt"
    requirements = list(payload["requirements"])  # type: ignore[arg-type]
    requirements[0] = requirements[0].model_copy(  # type: ignore[union-attr]
        update={"text": multilingual}
    )
    payload["requirements"] = tuple(requirements)
    edits = list(payload["edits"])  # type: ignore[arg-type]
    edits[0] = edits[0].model_copy(  # type: ignore[union-attr]
        update={"change_instruction": multilingual}
    )
    payload["edits"] = tuple(edits)

    compiled = compile_edit_instruction(EditorRequest.model_validate(payload))

    assert multilingual in compiled.text
    assert compiled.text.count(multilingual) == 2
    assert "EDIT:edit-1" in compiled.text
    assert "requirement-1" in compiled.text
    assert compiled.sha256 == compile_edit_instruction(EditorRequest.model_validate(payload)).sha256
    assert len(compiled.template_sha256) == 64


def test_compiler_preserves_source_reference_and_guide_order() -> None:
    compiled = compile_edit_instruction(request())

    assert [(item.order, item.label) for item in compiled.images] == [
        (0, "SOURCE"),
        (1, "REFERENCE:reference-1"),
        (2, "REGION_GUIDE"),
    ]
    assert "Role: component_evidence." in compiled.text
    assert "Transfer: only cap emblem geometry." in compiled.text
    assert "Do not transfer: face, background, camera angle." in compiled.text
    assert "edits edit-1; requirements requirement-1; regions region-1" in compiled.text


def test_soft_guide_selects_only_the_soft_appendix() -> None:
    compiled = compile_edit_instruction(request(mask_transport=MaskTransport.VISUAL_HINT))

    assert compiled.appendix_id is EditorAppendixId.GEMINI_GUIDE_APPENDIX_V06
    assert GEMINI_GUIDE_APPENDIX_V06 in compiled.text
    assert LOCAL_NATIVE_MASK_APPENDIX_V06 not in compiled.text
    assert "soft" not in LOCAL_NATIVE_MASK_APPENDIX_V06.lower()


def test_native_mask_selects_only_the_verified_native_appendix() -> None:
    native = capabilities(mask_transport=MaskTransport.NATIVE_MASK)
    compiled = compile_edit_instruction(
        request(MaskTransport.NATIVE_MASK, native, PreservationMode.SEMANTIC)
    )

    assert compiled.appendix_id is EditorAppendixId.LOCAL_NATIVE_MASK_APPENDIX_V06
    assert LOCAL_NATIVE_MASK_APPENDIX_V06 in compiled.text
    assert GEMINI_GUIDE_APPENDIX_V06 not in compiled.text
    assert compiled.images[-1].label == "NATIVE_MASK"


def test_none_mode_adds_no_mask_claim_or_capability_appendix() -> None:
    payload = request_payload()
    payload["selected_mask_transport"] = MaskTransport.NONE
    payload["region_guide"] = None
    # A mask-bound capability never runs mask-free (decision 289a), so the route is mask-free.
    payload["capabilities"] = capabilities(mask_transport=MaskTransport.NONE)
    no_mask_request = EditorRequest.model_validate(payload)

    compiled = compile_edit_instruction(no_mask_request)

    assert compiled.appendix_id is EditorAppendixId.NONE
    assert GEMINI_GUIDE_APPENDIX_V06 not in compiled.text
    assert LOCAL_NATIVE_MASK_APPENDIX_V06 not in compiled.text
    assert [item.label for item in compiled.images] == ["SOURCE", "REFERENCE:reference-1"]


def test_compiler_keeps_protected_requirements_and_each_binding_exactly_visible() -> None:
    item = request()
    compiled = compile_edit_instruction(item)

    protected = next(
        requirement
        for requirement in item.requirements
        if requirement.disposition is RequirementDisposition.PROTECT
    )
    assert f"Requirement [{protected.requirement_id}]: {protected.text}" in compiled.text
    assert "REGION:region-1" in compiled.text
    assert "Preserve: preserve-1." in compiled.text


def test_v06_labels_removal_requirements_and_contract_rejects_non_repair_removal() -> None:
    import pytest
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="only repair requirements can be removal targets"):
        RequirementBinding(
            requirement_id="req-bad",
            text="hat",
            disposition=RequirementDisposition.PROTECT,
            mandatory=True,
            removal=True,
        )

    payload = request_payload()
    requirements = list(payload["requirements"])  # type: ignore[arg-type]
    requirements[0] = requirements[0].model_copy(  # type: ignore[union-attr]
        update={"text": "chiếc xe máy ở góc trái", "removal": True}
    )
    payload["requirements"] = tuple(requirements)
    compiled = compile_edit_instruction(EditorRequest.model_validate(payload))
    assert "- [requirement-1] (remove, mandatory) Remove: chiếc xe máy ở góc trái" in compiled.text
    assert "(repair, mandatory) chiếc xe máy ở góc trái" not in compiled.text
