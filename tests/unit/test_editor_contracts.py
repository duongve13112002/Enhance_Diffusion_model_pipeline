"""Adversarial CPU tests for provider-neutral editor contracts."""

from __future__ import annotations

import hashlib
from copy import deepcopy

import pytest
from pydantic import ValidationError

from image_correction.contracts import ImageSize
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
    EditorResult,
    EditorResultStatus,
    IdempotencySupport,
    ImageDescriptor,
    ImageMediaType,
    ImagePayload,
    ImageRole,
    MaskExecutionEvidence,
    MaskTransport,
    NativeMaskBinding,
    PixelExactEvidence,
    PreservationBinding,
    PreservationMode,
    RawCandidateProvenance,
    ReferenceSupport,
    RegionBinding,
    RegionGuideBinding,
    RegionSupportKind,
    RequirementBinding,
    RequirementDisposition,
)
from image_correction.references import ReferenceRole


def image_payload(image_id: str, role: ImageRole, data: bytes | None = None) -> ImagePayload:
    content = data or f"bytes-for-{image_id}".encode()
    return ImagePayload(
        descriptor=ImageDescriptor(
            image_id=image_id,
            role=role,
            sha256=hashlib.sha256(content).hexdigest(),
            media_type=ImageMediaType.PNG,
            size=ImageSize(width=8, height=6),
            byte_count=len(content),
        ),
        data=content,
    )


def evidence() -> CapabilityEvidenceBinding:
    return CapabilityEvidenceBinding(
        evidence_id="evidence-1",
        report_sha256="e" * 64,
        backend_id="backend-1",
        model_revision="model-rev-1",
        runtime_revision="runtime-rev-1",
    )


def capabilities(
    *,
    mask_transport: MaskTransport = MaskTransport.VISUAL_HINT,
    reference_support: ReferenceSupport = ReferenceSupport.MULTIPLE,
    max_reference_images: int = 4,
    pixel_exact: bool = False,
) -> EditorCapabilities:
    mask_evidence = None
    if mask_transport is MaskTransport.NATIVE_MASK:
        mask_evidence = MaskExecutionEvidence(
            binding=evidence(),
            convention="white pixels identify editable source pixels",
            empty_full_partial_tested=True,
            source_canvas_tested=True,
        )
    exact_evidence = None
    if pixel_exact:
        exact_evidence = PixelExactEvidence(
            binding=evidence(),
            strict_preservation_tested=True,
            source_pixel_reinsertion_used=False,
        )
    concurrency = ConcurrencyEvidence(
        binding=evidence(),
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
        reference_support=reference_support,
        max_reference_images=max_reference_images,
        canvas_modes=frozenset({CanvasMode.SOURCE_SIZE}),
        cancellation=CancellationSupport.BEST_EFFORT,
        idempotency=IdempotencySupport.NONE,
        concurrency_mode=ConcurrencyMode.REQUEST_OVERLAP,
        max_concurrent_requests=2,
        raw_candidate_output=True,
        mask_execution_evidence=mask_evidence,
        pixel_exact_evidence=exact_evidence,
        concurrency_evidence=concurrency,
    )


def request_payload(
    *,
    mask_transport: MaskTransport = MaskTransport.VISUAL_HINT,
    active_capabilities: EditorCapabilities | None = None,
    preservation_mode: PreservationMode = PreservationMode.SEMANTIC,
) -> dict[str, object]:
    source = image_payload("source-image", ImageRole.SOURCE)
    reference = EditorReferenceBinding(
        reference_id="reference-1",
        image=image_payload("reference-image", ImageRole.REFERENCE),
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
            image=image_payload("guide-image", ImageRole.REGION_GUIDE),
            region_ids=("region-1",),
            edit_ids=("edit-1",),
        )
    elif mask_transport is MaskTransport.NATIVE_MASK:
        native_mask = NativeMaskBinding(
            image=image_payload("mask-image", ImageRole.NATIVE_MASK),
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
        "capabilities": active_capabilities or capabilities(mask_transport=mask_transport),
    }


def request(**kwargs: object) -> EditorRequest:
    return EditorRequest.model_validate(request_payload(**kwargs))  # type: ignore[arg-type]


def test_request_is_strict_immutable_and_round_trips_ordered_bindings() -> None:
    item = request()

    assert item.references[0].reference_id == "reference-1"
    assert item.edits[0].reference_ids == ("reference-1",)
    assert item.model_json_schema()["additionalProperties"] is False
    with pytest.raises(ValidationError):
        EditorRequest.model_validate({**request_payload(), "credential": "secret"})
    with pytest.raises(ValidationError):
        item.request_id = "changed"  # type: ignore[misc]


def test_image_payload_rejects_hash_size_role_and_byte_bound_mismatches() -> None:
    descriptor = ImageDescriptor(
        image_id="image-1",
        role=ImageRole.SOURCE,
        sha256="a" * 64,
        media_type=ImageMediaType.PNG,
        size=ImageSize(width=1, height=1),
        byte_count=3,
    )
    with pytest.raises(ValidationError, match="hash"):
        ImagePayload(descriptor=descriptor, data=b"abc")
    with pytest.raises(ValidationError, match="byte count"):
        ImagePayload(descriptor=descriptor, data=b"abcd")
    with pytest.raises(ValidationError, match="role-specific"):
        ImageDescriptor(
            image_id="reference-1",
            role=ImageRole.REFERENCE,
            sha256="a" * 64,
            media_type=ImageMediaType.PNG,
            size=ImageSize(width=1, height=1),
            byte_count=32 * 1024 * 1024 + 1,
        )
    with pytest.raises(ValidationError, match="dimensions"):
        ImageDescriptor(
            image_id="source-oversized",
            role=ImageRole.SOURCE,
            sha256="a" * 64,
            media_type=ImageMediaType.PNG,
            size=ImageSize(width=32_769, height=1),
            byte_count=1,
        )

    payload = request_payload()
    payload["source"] = image_payload("source-image", ImageRole.REFERENCE)
    with pytest.raises(ValidationError, match="source-role"):
        EditorRequest.model_validate(payload)


def test_duplicate_and_nonreciprocal_binding_ids_fail_closed() -> None:
    payload = request_payload()
    payload["requirements"] = (  # type: ignore[index]
        payload["requirements"][0],
        payload["requirements"][0],
    )
    with pytest.raises(ValidationError, match="requirement identifiers"):
        EditorRequest.model_validate(payload)

    payload = request_payload()
    edit = payload["edits"][0].model_copy(  # type: ignore[index,union-attr]
        update={"reference_ids": ()}
    )
    payload["edits"] = (edit,)
    with pytest.raises(ValidationError, match="reciprocal"):
        EditorRequest.model_validate(payload)

    payload = request_payload()
    reference = payload["references"][0]  # type: ignore[index]
    payload["references"] = (
        reference.model_copy(  # type: ignore[union-attr]
            update={"image": image_payload("source-image", ImageRole.REFERENCE)}
        ),
    )
    with pytest.raises(ValidationError, match="image identifiers"):
        EditorRequest.model_validate(payload)


def test_source_hash_and_unknown_assignments_fail_closed() -> None:
    payload = request_payload()
    region = payload["regions"][0].model_copy(  # type: ignore[index,union-attr]
        update={"source_sha256": "f" * 64}
    )
    payload["regions"] = (region,)
    with pytest.raises(ValidationError, match="different source hash"):
        EditorRequest.model_validate(payload)

    payload = request_payload()
    edit = payload["edits"][0].model_copy(  # type: ignore[index,union-attr]
        update={"region_ids": ("unknown-region",)}
    )
    payload["edits"] = (edit,)
    with pytest.raises(ValidationError, match="unknown region"):
        EditorRequest.model_validate(payload)


def test_reference_transfer_scope_rejects_wildcards_overlap_and_wrong_image_role() -> None:
    base = request().references[0]
    with pytest.raises(ValidationError, match="explicit"):
        EditorReferenceBinding.model_validate({**base.model_dump(), "allowed_transfers": ("*",)})
    with pytest.raises(ValidationError, match="both allowed and prohibited"):
        EditorReferenceBinding.model_validate(
            {
                **base.model_dump(),
                "allowed_transfers": ("face",),
                "do_not_transfer": ("face",),
            }
        )
    with pytest.raises(ValidationError, match="reference-role"):
        EditorReferenceBinding.model_validate(
            {**base.model_dump(), "image": image_payload("other", ImageRole.SOURCE)}
        )
    with pytest.raises(ValidationError, match="verification-only"):
        EditorReferenceBinding.model_validate(
            {**base.model_dump(), "role": ReferenceRole.VERIFICATION_ONLY}
        )


def test_evidence_flags_are_strict_booleans_and_cannot_downgrade_required_tests() -> None:
    with pytest.raises(ValidationError):
        MaskExecutionEvidence.model_validate(
            {
                "binding": evidence(),
                "convention": "white is editable",
                "empty_full_partial_tested": 1,
                "source_canvas_tested": True,
            }
        )
    with pytest.raises(ValidationError, match="requires a strict test"):
        PixelExactEvidence(
            binding=evidence(),
            strict_preservation_tested=True,
            source_pixel_reinsertion_used=True,
        )


def test_native_mask_transport_requires_same_runtime_execution_evidence() -> None:
    base = capabilities(mask_transport=MaskTransport.NATIVE_MASK)
    with pytest.raises(ValidationError, match="requires execution evidence"):
        EditorCapabilities.model_validate({**base.model_dump(), "mask_execution_evidence": None})
    wrong = evidence().model_copy(update={"runtime_revision": "other-runtime"})
    mask_evidence = MaskExecutionEvidence(
        binding=wrong,
        convention="white is editable",
        empty_full_partial_tested=True,
        source_canvas_tested=True,
    )
    with pytest.raises(ValidationError, match="different runtime identity"):
        EditorCapabilities.model_validate(
            {**base.model_dump(), "mask_execution_evidence": mask_evidence}
        )


def test_native_mask_does_not_imply_pixel_exact_support() -> None:
    native = capabilities(mask_transport=MaskTransport.NATIVE_MASK)
    assert not native.supports_pixel_exact
    with pytest.raises(ValidationError, match="pixel_exact_unsupported"):
        request(
            mask_transport=MaskTransport.NATIVE_MASK,
            active_capabilities=native,
            preservation_mode=PreservationMode.PIXEL_EXACT,
        )

    exact = capabilities(mask_transport=MaskTransport.NATIVE_MASK, pixel_exact=True)
    accepted = request(
        mask_transport=MaskTransport.NATIVE_MASK,
        active_capabilities=exact,
        preservation_mode=PreservationMode.PIXEL_EXACT,
    )
    assert accepted.capabilities.supports_pixel_exact


def test_capability_rejects_unmeasured_concurrency_and_reference_lies() -> None:
    base = capabilities()
    with pytest.raises(ValidationError, match="requires measured evidence"):
        EditorCapabilities.model_validate({**base.model_dump(), "concurrency_evidence": None})
    with pytest.raises(ValidationError, match="zero reference limit"):
        EditorCapabilities.model_validate(
            {
                **base.model_dump(),
                "reference_support": ReferenceSupport.NONE,
                "max_reference_images": 1,
            }
        )


def test_request_rejects_unsupported_transport_reference_and_canvas_before_inference() -> None:
    no_reference = capabilities(
        mask_transport=MaskTransport.VISUAL_HINT,
        reference_support=ReferenceSupport.NONE,
        max_reference_images=0,
    )
    with pytest.raises(ValidationError, match="references_unsupported"):
        request(active_capabilities=no_reference)

    native = capabilities(mask_transport=MaskTransport.NATIVE_MASK)
    with pytest.raises(ValidationError, match="mask_transport_unavailable"):
        request(active_capabilities=native)

    payload = request_payload()
    payload["canvas"] = CanvasRequest(
        mode=CanvasMode.EXPLICIT_SIZE,
        size=ImageSize(width=1024, height=1024),
    )
    with pytest.raises(ValidationError, match="canvas_mode_unsupported"):
        EditorRequest.model_validate(payload)


@pytest.mark.parametrize("bound", [MaskTransport.VISUAL_HINT, MaskTransport.NATIVE_MASK])
def test_mask_bound_capability_never_runs_mask_free(bound: MaskTransport) -> None:
    # Pre-mortem 3.1 (decision 289a): selecting no mask must not drop a route's mask.
    with pytest.raises(ValidationError, match="mask_transport_unavailable"):
        request(
            mask_transport=MaskTransport.NONE,
            active_capabilities=capabilities(mask_transport=bound),
        )
    accepted = request(mask_transport=MaskTransport.NONE)
    assert accepted.capabilities.mask_transport is MaskTransport.NONE


def test_editor_result_retains_raw_candidate_provenance_without_claiming_acceptance() -> None:
    candidate = image_payload("candidate-1", ImageRole.CANDIDATE)
    provenance = RawCandidateProvenance(
        provenance_id="provenance-1",
        request_id="request-1",
        capability_id="capability-1",
        provider_response_id=None,
        raw_candidate_image_id=candidate.descriptor.image_id,
        raw_candidate_sha256=candidate.descriptor.sha256,
        raw_candidate_byte_count=candidate.descriptor.byte_count,
        raw_candidate_retained=True,
    )
    result = EditorResult(
        request_id="request-1",
        capability_id="capability-1",
        status=EditorResultStatus.COMPLETED,
        candidate=candidate,
        provenance=provenance,
    )
    assert result.status is EditorResultStatus.COMPLETED
    assert result.provenance is not None
    assert result.provenance.client_postprocessing == "none"

    with pytest.raises(ValidationError, match="raw provenance"):
        EditorResult(
            request_id="request-1",
            capability_id="capability-1",
            status=EditorResultStatus.COMPLETED,
            candidate=candidate,
            provenance=provenance.model_copy(update={"raw_candidate_sha256": "f" * 64}),
        )
    with pytest.raises(ValidationError, match="reason code"):
        EditorResult(
            request_id="request-1",
            capability_id="capability-1",
            status=EditorResultStatus.FAILED,
        )


def test_nested_unknown_fields_are_rejected() -> None:
    payload = deepcopy(request().model_dump())
    payload["requirements"][0]["provider_model"] = "forbidden"
    with pytest.raises(ValidationError, match="Extra inputs"):
        EditorRequest.model_validate(payload)
