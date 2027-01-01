"""The hosted OpenAI Images service as an editor of the correction pipeline.

Its mask is soft: the provider treats it as part of the prompt and may change any pixel. The
capability says so, claims no cancellation, idempotency or seed, and claims overlap only from a
pinned live record.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from typing import Final

from .auto_reference_access import AutomaticReferenceImage
from .config import ResolvedRuntimeSettings
from .contracts import ImageSize
from .csv_glossary import CompiledGlossary
from .edit_compiler import CompiledEditorInstruction
from .editor_contracts import (
    CancellationSupport,
    CanvasMode,
    CapabilityEvidenceBinding,
    ConcurrencyEvidence,
    ConcurrencyMode,
    EditorCapabilities,
    EditorResult,
    EditorResultStatus,
    EditRequest,
    IdempotencySupport,
    ImageDescriptor,
    ImageMediaType,
    ImagePayload,
    ImageRole,
    MaskTransport,
    PreservationMode,
    RawCandidateProvenance,
    ReferenceSupport,
    reference_input_manifest,
)
from .editor_source_media import SourceOrientationRecord
from .image_transfer import ImageTransferRecord
from .openai_image_backend import (
    ImageCandidate,
    ImageCode,
    ImageRequest,
    OpenAIImageBackend,
    OpenAIImageError,
)
from .openai_image_generator import (
    CODE_PREFIX,
    OPENAI_IMAGE_PROVIDER_ID,
    OPENAI_IMAGE_RUNTIME_REVISION,
    failure_code,
    hosted_revision,
)
from .openai_image_settings import Operation
from .reference_dispatch import (
    EDIT_REFERENCE_PLAN,
    observe_edit_dispatch,
    validate_edit_reference_plan,
)
from .reference_prompt_compiler import compile_openai_image_instruction

# Protocol-bound: this adapter's backend identity in capabilities and evidence.
OPENAI_IMAGE_BACKEND_ID: Final = "openai-image-api"
_STATUS: Final = {
    ImageCode.UNSUPPORTED: EditorResultStatus.UNSUPPORTED,
    ImageCode.SIZE_UNSUPPORTED: EditorResultStatus.UNSUPPORTED,
    ImageCode.MODERATION_BLOCKED: EditorResultStatus.PROVIDER_BLOCKED,
    ImageCode.TIMED_OUT: EditorResultStatus.TIMED_OUT,
    ImageCode.CANCELLED: EditorResultStatus.CANCELLED,
}


def openai_image_capabilities(
    resolved: ResolvedRuntimeSettings, service_id: str
) -> EditorCapabilities:
    """What the configured route can truthfully do.

    A ``qualified`` profile advertises only the operations and the overlap its pinned live record
    shows. In attended ``qualification`` mode the configured edits are offered one at a time.
    """

    settings = resolved.settings.openai_image
    route = resolved.settings.editor.services[service_id]
    if settings is None or settings.mode == "disabled" or route.openai_image_mask_transport is None:
        raise ValueError("the OpenAI image route is not enabled")
    record = settings.read_qualification(resolved.project_paths)
    operations = settings.model.operations if record is None else record.operations
    transport = MaskTransport(route.openai_image_mask_transport)
    needed: Operation = "global_edit" if transport is MaskTransport.NONE else "mask_edit"
    if needed not in operations:
        raise ValueError(f"the OpenAI image route has no evidence for {needed}")
    with_references = transport is not MaskTransport.NONE or "reference_edit" in operations
    references = settings.max_reference_images if with_references else 0
    revision = hosted_revision(settings)
    overlap = 1 if record is None else record.observed_concurrent_requests
    evidence: ConcurrencyEvidence | None = None
    if overlap > 1 and settings.max_in_flight > 1:
        pin = settings.qualification_evidence
        assert pin is not None
        evidence = ConcurrencyEvidence(
            binding=CapabilityEvidenceBinding(
                evidence_id=f"openai-image-{pin.sha256[:24]}",
                report_sha256=pin.sha256,
                backend_id=OPENAI_IMAGE_BACKEND_ID,
                model_revision=revision,
                runtime_revision=OPENAI_IMAGE_RUNTIME_REVISION,
            ),
            mode=ConcurrencyMode.REQUEST_OVERLAP,
            observed_concurrent_requests=overlap,
        )
    profile = "whole-image" if transport is MaskTransport.NONE else "soft-mask"
    return EditorCapabilities(
        capability_id=f"openai-image-{profile}-{settings.profile_sha256[:24]}",
        backend_id=OPENAI_IMAGE_BACKEND_ID,
        provider_id=OPENAI_IMAGE_PROVIDER_ID,
        model_id=settings.model_id,
        model_revision=revision,
        runtime_revision=OPENAI_IMAGE_RUNTIME_REVISION,
        mask_transport=transport,
        reference_support=(
            ReferenceSupport.NONE
            if references == 0
            else ReferenceSupport.SINGLE
            if references == 1
            else ReferenceSupport.MULTIPLE
        ),
        max_reference_images=references,
        # A source of another size than the requested canvas is refused, never resized.
        canvas_modes=frozenset({CanvasMode.SOURCE_SIZE}),
        cancellation=CancellationSupport.NONE,
        idempotency=IdempotencySupport.NONE,
        concurrency_mode=(
            ConcurrencyMode.CAPACITY_ONE if evidence is None else ConcurrencyMode.REQUEST_OVERLAP
        ),
        max_concurrent_requests=1 if evidence is None else min(settings.max_in_flight, overlap),
        raw_candidate_output=True,
        reference_manifest_required=references > 0,
        concurrency_evidence=evidence,
    )


def edit_operation(request: EditRequest) -> Operation:
    """The registered operation of a request. It comes from what is sent, never from wording."""

    if request.soft_mask is not None:
        return "mask_edit"
    return "reference_edit" if request.references else "global_edit"


def failed_result(request: EditRequest, status: EditorResultStatus, reason: str) -> EditorResult:
    return EditorResult(
        request_id=request.request_id,
        capability_id=request.capabilities.capability_id,
        status=status,
        reason_codes=(reason,),
    )


def _refusal(
    request: EditRequest,
    instruction: CompiledEditorInstruction,
    capabilities: EditorCapabilities,
    glossary: CompiledGlossary | None,
) -> tuple[EditorResultStatus, str] | None:
    unsupported, failed = EditorResultStatus.UNSUPPORTED, EditorResultStatus.FAILED
    if request.capabilities != capabilities:
        return failed, "capability_mismatch"
    if request.selected_mask_transport is not capabilities.mask_transport:
        return unsupported, "mask_transport_mismatch"
    soft = request.selected_mask_transport is MaskTransport.SOFT_ALPHA_MASK
    if soft != (request.soft_mask is not None):
        return failed, "soft_mask_binding_invalid"
    if request.native_mask is not None or request.region_guide is not None:
        return unsupported, "mask_transport_unsupported"
    if request.preservation_mode is not PreservationMode.SEMANTIC:
        return unsupported, "pixel_exact_unsupported"
    if request.canvas.mode not in capabilities.canvas_modes:
        return unsupported, "canvas_mode_unsupported"
    # The service has no such parameter, and this route sends only its own compiled text.
    for option in ("seed", "strength", "transport_prompt"):
        if getattr(request, option) is not None:
            return unsupported, f"{option}_unsupported"
    if len(request.references) > capabilities.max_reference_images:
        return unsupported, "reference_limit_exceeded"
    if any(isinstance(item.image, AutomaticReferenceImage) for item in request.references):
        # A stored reference has revocable pixels, and no registered job can name it in advance.
        return unsupported, "automatic_reference_unsupported"
    try:
        validate_edit_reference_plan(request.references, EDIT_REFERENCE_PLAN.get(), exact=True)
        if instruction != compile_openai_image_instruction(request, glossary=glossary):
            return failed, "instruction_binding_invalid"
    except (TypeError, ValueError):
        return failed, "instruction_binding_invalid"
    return None


class OpenAIImageEditor:
    """Maps one validated edit to one registered call of the shared service."""

    def __init__(
        self,
        backend: OpenAIImageBackend,
        capabilities: EditorCapabilities,
        *,
        glossary: CompiledGlossary | None = None,
    ) -> None:
        if (
            capabilities.backend_id != OPENAI_IMAGE_BACKEND_ID
            or capabilities.model_id != backend.settings.model_id
        ):
            raise ValueError("the OpenAI image capability belongs to another service")
        self._backend = backend
        self._capabilities = capabilities
        self._glossary = glossary

    async def edit(
        self,
        request: EditRequest,
        instruction: CompiledEditorInstruction,
        *,
        original_prompt: str,
        generated_source: bool,
        transfer_opt_in: Callable[[], bool],
        prior_debits: int,
        timeout: float,
    ) -> tuple[EditorResult, int]:
        """The typed result and the calls this live job has made so far."""

        refusal = _refusal(request, instruction, self._capabilities, self._glossary)
        if refusal is not None:
            return failed_result(request, refusal[0], CODE_PREFIX + refusal[1]), prior_debits
        operation = edit_operation(request)
        grant = self._backend.registered(operation, original_prompt)
        if grant is None:
            reason = failure_code(ImageCode.FORBIDDEN)
            return failed_result(request, EditorResultStatus.FAILED, reason), prior_debits

        def observe(
            orientation: SourceOrientationRecord | None,
            references: tuple[ImageTransferRecord, ...],
        ) -> None:
            observe_edit_dispatch(
                request.references,
                source_sha256=request.source.descriptor.sha256,
                source_orientation=orientation,
                reference_transfers=references,
            )

        try:
            candidate = await self._backend.run(
                ImageRequest(
                    job_id=grant.job_id,
                    operation=operation,
                    prompt=instruction.text,
                    source=request.source.data,
                    references=tuple(
                        item.image.data
                        for item in request.references
                        if isinstance(item.image, ImagePayload)
                    ),
                    mask=None if request.soft_mask is None else request.soft_mask.image.data,
                    transfer_opt_in=transfer_opt_in,
                    original_prompt=original_prompt,
                    generated_source=generated_source,
                    prior_debits=prior_debits,
                    on_edit_media_dispatch=observe,
                ),
                timeout=timeout,
            )
        except OpenAIImageError as error:
            status = _STATUS.get(error.code, EditorResultStatus.FAILED)
            return (
                failed_result(request, status, failure_code(error.code)),
                max(prior_debits, error.debits),
            )
        return _completed(request, candidate), candidate.evidence.debits


def _completed(request: EditRequest, candidate: ImageCandidate) -> EditorResult:
    evidence = candidate.evidence
    digest = hashlib.sha256(candidate.data).hexdigest()
    image = ImagePayload(
        descriptor=ImageDescriptor(
            image_id=f"openai-image-candidate-{digest[:32]}",
            role=ImageRole.CANDIDATE,
            sha256=digest,
            media_type=ImageMediaType(evidence.candidate_media_type),
            size=ImageSize(width=evidence.width, height=evidence.height),
            byte_count=len(candidate.data),
        ),
        data=candidate.data,
    )
    response_id = (
        None
        if evidence.request_id_sha256 is None
        else f"openai-response-{evidence.request_id_sha256[:32]}"
    )
    manifest = request.capabilities.reference_manifest_required
    return EditorResult(
        request_id=request.request_id,
        capability_id=request.capabilities.capability_id,
        status=EditorResultStatus.COMPLETED,
        candidate=image,
        provenance=RawCandidateProvenance(
            # The ledger row of this call id holds the request, response and candidate digests.
            provenance_id=f"openai-image-call-{evidence.call_id}",
            request_id=request.request_id,
            capability_id=request.capabilities.capability_id,
            provider_response_id=response_id,
            raw_candidate_image_id=image.descriptor.image_id,
            raw_candidate_sha256=digest,
            raw_candidate_byte_count=len(candidate.data),
            raw_candidate_retained=True,
            source_orientation=evidence.source_orientation,
            reference_transfers=evidence.reference_transfers,
            reference_inputs=reference_input_manifest(request) if manifest else (),
        ),
    )


__all__ = [
    "OPENAI_IMAGE_BACKEND_ID",
    "OpenAIImageEditor",
    "edit_operation",
    "failed_result",
    "openai_image_capabilities",
]
