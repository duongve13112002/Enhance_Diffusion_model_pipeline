"""Exact user-reference media for one ordinary OpenAI edit verification."""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Final

from image_correction.claude_capabilities import ClaudeSetupError, refuse_noncanonical_spatial_exif
from image_correction.editor_contracts import EditorReferenceBinding, ImagePayload, ImageRole
from image_correction.openai_vlm_media import (
    EDIT_LEAD_LABELS,
    EXACT_USER_ROSTER,
    SOURCE_CANDIDATE_ONLY,
    EditReferenceMode,
    inspect_vision_image,
    transfer_receipt,
)
from image_correction.user_supplied_references import (
    USER_REFERENCE_CLOUD_DIGESTS_KEY,
    USER_REFERENCE_MODE_KEY,
    USER_REFERENCE_ROLE,
    USER_REFERENCES_CLOUD_NOT_ALLOWED,
    UserReferenceError,
    declared_user_references,
    user_reference_cloud_allowed,
)
from image_correction.vlm_backends import bound_backend
from image_correction.vlm_provider_ids import PROVIDER_OPENAI
from image_correction.vlm_providers import ProviderImage

if TYPE_CHECKING:
    from image_correction.audit_receipt import GeneratedSourceDispatch
    from image_correction.config import ResolvedRuntimeSettings
    from image_correction.correction_runtime import (
        CorrectionRequestAssets,
        DurableCorrectionRuntime,
    )
    from image_correction.openai_vlm_settings import Vision
    from image_correction.visual_verifier import VerificationReference, VisualVerificationRequest

# Protocol-bound closed refusal codes of the edit verifier.
OPENAI_EDIT_REFERENCES_UNSUPPORTED: Final = "openai_verifier_references_unsupported"
OPENAI_EDIT_REFERENCE_BINDING: Final = "openai_verifier_reference_binding"
OPENAI_EDIT_REFERENCE_STORE_BUSY: Final = "openai_verifier_reference_store_busy"
OPENAI_EDIT_REFERENCE_LIMIT: Final = "openai_verifier_reference_limit"
OPENAI_EDIT_REFERENCE_IMAGE: Final = "openai_verifier_reference_image"


class EditReferenceMediaError(ValueError):
    """A closed refusal from the reference media or static grant check."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True, slots=True)
class _ReferencePicture:
    reference_id: str
    image_id: str
    sha256: str
    media_type: str
    width: int
    height: int
    byte_count: int
    receipt: str

    def matches(self, reference: VerificationReference) -> bool:
        return (
            self.matches_original(reference.reference_id, reference.image)
            and bool(reference.requirement_ids)
            and not reference.preservation_ids
        )

    def matches_original(self, reference_id: str, image: object) -> bool:
        if (
            type(image) is not ImagePayload
            or type(image.data) is not bytes
            or reference_id != self.reference_id
        ):
            return False
        descriptor = image.descriptor
        return (
            descriptor.role is ImageRole.REFERENCE
            and descriptor.image_id == self.image_id
            and descriptor.sha256 == self.sha256
            and descriptor.media_type.value == self.media_type
            and (descriptor.size.width, descriptor.size.height) == (self.width, self.height)
            and descriptor.byte_count == self.byte_count == len(image.data)
            and hashlib.sha256(image.data).hexdigest() == self.sha256
        )


@dataclass(frozen=True, slots=True)
class EditReferenceMedia:
    """Canonical slots admitted from the owning job's freshly revalidated request assets."""

    job_id: str
    source_sha256: str
    original_sha256: str
    _pictures: tuple[_ReferencePicture, ...]

    @property
    def receipts(self) -> tuple[str, ...]:
        return tuple(picture.receipt for picture in self._pictures)

    @property
    def byte_count(self) -> int:
        return sum(picture.byte_count for picture in self._pictures)

    def require_editor_references(self, references: tuple[EditorReferenceBinding, ...]) -> None:
        """Refuse an assembled projection that would leave the ordinary user-roster path."""

        if len(references) != len(self._pictures) or any(
            actual.role is not USER_REFERENCE_ROLE
            or actual.store_transfer_proof is not None
            or actual.allowed_transfers
            or not expected.matches_original(actual.reference_id, actual.image)
            for expected, actual in zip(self._pictures, references, strict=True)
        ):
            raise EditReferenceMediaError(OPENAI_EDIT_REFERENCE_BINDING)

    def require_observation(self, job_id: str, observation: VisualVerificationRequest) -> None:
        """Refuse a reference projection or envelope that differs from the trusted originals."""

        if (
            job_id != self.job_id
            or observation.allow_cloud is not True
            or hashlib.sha256(observation.original_prompt.encode()).hexdigest()
            != self.original_sha256
            or observation.source.descriptor.sha256 != self.source_sha256
            or len(observation.references) != len(self._pictures)
            or any(
                not expected.matches(actual)
                for expected, actual in zip(self._pictures, observation.references, strict=True)
            )
        ):
            raise EditReferenceMediaError(OPENAI_EDIT_REFERENCE_BINDING)

    def require_wire(self, job_id: str, images: tuple[ProviderImage, ...]) -> None:
        """Check that the actual ordered bytes give the admitted static reference receipts."""

        lead = len(EDIT_LEAD_LABELS)
        if (
            job_id != self.job_id
            or len(images) != lead + len(self._pictures)
            or any(
                type(image) is not ProviderImage or type(image.data) is not bytes
                for image in images
            )
            or tuple(image.label for image in images[:lead]) != EDIT_LEAD_LABELS
            or hashlib.sha256(images[0].data).hexdigest() != self.source_sha256
            or tuple(
                transfer_receipt(index, image) for index, image in enumerate(images[lead:], lead)
            )
            != self.receipts
        ):
            raise EditReferenceMediaError(OPENAI_EDIT_REFERENCE_BINDING)


@dataclass(frozen=True, slots=True)
class LiveEditReferenceMedia:
    """A local store-owned recheck for exact media at debit and HTTP authorization."""

    media: EditReferenceMedia
    guard: Callable[[EditReferenceMedia, GeneratedSourceDispatch], AbstractContextManager[bool]] = (
        field(repr=False)
    )


def require_edit_reference_slots(slots: Sequence[object], media: EditReferenceMedia | None) -> None:
    """Check the static tail after the two existing SOURCE and CANDIDATE grant slots."""

    lead = len(EDIT_LEAD_LABELS)
    tail = () if media is None else media.receipts
    if len(slots) != lead + len(tail) or tuple(slots[lead:]) != tail:
        raise EditReferenceMediaError(OPENAI_EDIT_REFERENCE_BINDING)


def preflight_edit_reference_media(
    assets: CorrectionRequestAssets,
    *,
    job_id: str,
    mode: EditReferenceMode,
    deployment_allows_cloud: bool,
    max_images: int,
    vision: Vision | None,
) -> EditReferenceMedia | None:
    """Bind required, individually consented original samples from one durable edit read."""

    if mode not in (SOURCE_CANDIDATE_ONLY, EXACT_USER_ROSTER):
        raise EditReferenceMediaError(OPENAI_EDIT_REFERENCES_UNSUPPORTED)
    request = assets.request
    metadata = request.upstream_metadata
    refs = assets.user_references
    try:
        declared = declared_user_references(metadata)
        consented = user_reference_cloud_allowed(metadata, tuple(ref.sha256 for ref in refs))
    except UserReferenceError:
        raise EditReferenceMediaError(OPENAI_EDIT_REFERENCE_BINDING) from None
    if (
        request.explicit_reference_ids
        or assets.references.editor_references
        or assets.references.verifier_references
        or assets.references.destination_bindings
    ):
        raise EditReferenceMediaError(OPENAI_EDIT_REFERENCES_UNSUPPORTED)
    if not refs:
        if (
            declared
            or USER_REFERENCE_MODE_KEY in metadata
            or USER_REFERENCE_CLOUD_DIGESTS_KEY in metadata
        ):
            raise EditReferenceMediaError(OPENAI_EDIT_REFERENCE_BINDING)
        return None
    if mode != EXACT_USER_ROSTER:
        raise EditReferenceMediaError(OPENAI_EDIT_REFERENCES_UNSUPPORTED)
    if (
        deployment_allows_cloud is not True
        or request.policy.allow_cloud is not True
        or not consented
        or any(ref.required is not True for ref in refs)
    ):
        raise EditReferenceMediaError(USER_REFERENCES_CLOUD_NOT_ALLOWED)
    if (
        assets.source_record.job_id != job_id
        or request.request_id != job_id
        or assets.source_record.sha256 != request.source_sha256
        or len(assets.source_bytes) != assets.source_record.size_bytes
        or hashlib.sha256(assets.source_bytes).hexdigest() != request.source_sha256
        or tuple((ref.sha256, ref.subject) for ref in refs) != declared
        or len({ref.reference_id for ref in refs}) != len(refs)
    ):
        raise EditReferenceMediaError(OPENAI_EDIT_REFERENCE_BINDING)

    lead = len(EDIT_LEAD_LABELS)
    if (
        vision is None
        or lead + len(refs) > min(max_images, vision.max_images)
        or len(assets.source_bytes) + sum(len(ref.data) for ref in refs) >= vision.max_total_bytes
    ):
        raise EditReferenceMediaError(OPENAI_EDIT_REFERENCE_LIMIT)
    pictures = []
    for index, ref in enumerate(refs, lead):
        if hashlib.sha256(ref.data).hexdigest() != ref.sha256:
            raise EditReferenceMediaError(OPENAI_EDIT_REFERENCE_BINDING)
        image = ProviderImage(f"REFERENCE:{ref.reference_id}", ref.media_type, ref.data)
        try:
            header, _ = inspect_vision_image(image, vision)
            refuse_noncanonical_spatial_exif(ref.data)
        except (ValueError, ClaudeSetupError):
            raise EditReferenceMediaError(OPENAI_EDIT_REFERENCE_IMAGE) from None
        pictures.append(
            _ReferencePicture(
                ref.reference_id,
                ref.image_id,
                ref.sha256,
                ref.media_type,
                header.width,
                header.height,
                len(ref.data),
                transfer_receipt(index, image),
            )
        )
    return EditReferenceMedia(
        job_id,
        request.source_sha256,
        hashlib.sha256(request.original_prompt.encode()).hexdigest(),
        tuple(pictures),
    )


def bind_route_edit_reference_media(
    resolved: ResolvedRuntimeSettings,
    runtime: DurableCorrectionRuntime,
    assets: CorrectionRequestAssets,
    *,
    job_id: str,
    request_sha256: str,
    cloud_editor: bool,
) -> LiveEditReferenceMedia | None:
    """Compose a live guard from the same stored evidence that the route revalidated."""

    settings = resolved.settings
    if settings.verification.provider_id != PROVIDER_OPENAI:
        return None
    block = settings.openai_vlm
    backend = bound_backend(settings, "edit_verifier")
    if block is None or block.edit_verifier is None or backend is None:
        raise EditReferenceMediaError(OPENAI_EDIT_REFERENCE_BINDING)
    mode = block.edit_verifier.reference_media
    vision = block.capability.vision
    max_images = min(settings.verification.max_images, backend.capabilities.max_images)

    def checked(current: CorrectionRequestAssets) -> EditReferenceMedia | None:
        return preflight_edit_reference_media(
            current,
            job_id=job_id,
            mode=mode,
            deployment_allows_cloud=settings.policy.allow_cloud,
            max_images=max_images,
            vision=vision,
        )

    media = checked(assets)
    if media is None:
        return None

    def guard(
        expected: EditReferenceMedia, dispatch: GeneratedSourceDispatch
    ) -> AbstractContextManager[bool]:
        def recheck() -> bool:
            # The correction writer prevents a competing job change throughout this check.
            current = runtime.load_request_assets(
                job_id, cloud_editor=cloud_editor, evaluated_at=datetime.now(UTC)
            )
            return checked(current) == expected

        return runtime.store.guard_edit_reference_dispatch(
            job_id, request_sha256, dispatch, recheck
        )

    return LiveEditReferenceMedia(media, guard)
