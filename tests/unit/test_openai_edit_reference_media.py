"""Offline provenance, rights and static slots for the ordinary edit verifier (R-242, R-267)."""

from __future__ import annotations

import hashlib
import io
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import settings as hypothesis_settings
from hypothesis import strategies as st
from PIL import Image, ImageOps

from image_correction.auto_reference_access import AutomaticReferenceImage, AutoReferenceBlob
from image_correction.contracts import CorrectionPolicy, CorrectionRequest, ImageSize
from image_correction.correction_jobs import CorrectionArtifactKind, CorrectionArtifactRecord
from image_correction.correction_runtime import CorrectionRequestAssets
from image_correction.editor_contracts import (
    ImageDescriptor,
    ImageMediaType,
    ImagePayload,
    ImageRole,
)
from image_correction.image_transfer import ImageTransferSettings
from image_correction.openai_edit_reference_media import (
    EXACT_USER_ROSTER,
    OPENAI_EDIT_REFERENCE_BINDING,
    OPENAI_EDIT_REFERENCE_IMAGE,
    OPENAI_EDIT_REFERENCE_LIMIT,
    OPENAI_EDIT_REFERENCES_UNSUPPORTED,
    SOURCE_CANDIDATE_ONLY,
    EditReferenceMedia,
    EditReferenceMediaError,
    EditReferenceMode,
    preflight_edit_reference_media,
    require_edit_reference_slots,
)
from image_correction.openai_vlm_media import transfer_receipt
from image_correction.openai_vlm_settings import RuntimeSlot, Vision
from image_correction.reference_pipeline import bind_schema_05_request
from image_correction.user_supplied_references import (
    USER_REFERENCE_CLOUD_DIGESTS_KEY,
    USER_REFERENCES_CLOUD_NOT_ALLOWED,
    UserSuppliedReference,
    declare_user_references,
)
from image_correction.visual_verifier import VerificationReference, VisualVerificationRequest
from image_correction.vlm_providers import ProviderImage
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.test_correction_runtime import composed_runtime
from tests.unit.test_visual_verifier import verification_request

pytestmark = pytest.mark.usefixtures("no_network")

JOB = "offline-edit-reference-proof"
VISION = Vision(
    detail="low",
    mime_types=("image/png", "image/jpeg"),
    max_images=8,
    max_image_bytes=8_192,
    max_total_bytes=16_384,
    patch_edge_pixels=4,
    max_patches=64,
    max_text_bytes=4_096,
    image_transfer=ImageTransferSettings(
        max_transfer_bytes=8_192, max_edge_px=1024, min_edge_px=2, max_aspect_error=0.5
    ),
)


def picture(
    color: int,
    *,
    size: tuple[int, int] = (5, 3),
    orientation: int | None = None,
) -> UserSuppliedReference:
    with io.BytesIO() as output, Image.new("RGB", size, (color, 0, 0)) as image:
        if orientation is None:
            image.save(output, format="PNG")
        else:
            exif = Image.Exif()
            exif[274] = orientation
            image.save(output, format="JPEG", exif=exif)
        data = output.getvalue()
    return UserSuppliedReference(
        hashlib.sha256(data).hexdigest(),
        "image/png" if orientation is None else "image/jpeg",
        "fixture sample",
        data,
    )


def verified_assets(refs: tuple[UserSuppliedReference, ...]) -> CorrectionRequestAssets:
    visual = verification_request()
    source = visual.source
    metadata = {"fixture": "durable-test-input", **declare_user_references(refs)}
    if refs:
        metadata[USER_REFERENCE_CLOUD_DIGESTS_KEY] = ",".join(ref.sha256 for ref in refs)
    request = CorrectionRequest(
        request_id=JOB,
        original_prompt=visual.original_prompt,
        enhanced_prompt=None,
        source_image_id=source.descriptor.image_id,
        source_sha256=source.descriptor.sha256,
        source_size=source.descriptor.size,
        user_selections={},
        explicit_reference_ids=(),
        policy=CorrectionPolicy(allow_cloud=True),
        provider_profile_id="fixture-editor",
        output_dir=f"runs/{JOB}",
        upstream_metadata=metadata,
        edit_job="edit-v1",
    )
    source_record = CorrectionArtifactRecord(
        artifact_id="fixture-source",
        job_id=JOB,
        kind=CorrectionArtifactKind.SOURCE_IMAGE,
        media_type="image/png",
        sha256=source.descriptor.sha256,
        size_bytes=len(source.data),
        relative_path=f"runs/{JOB}/source.png",
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    return CorrectionRequestAssets(
        request, bind_schema_05_request(request), source_record, source.data, user_references=refs
    )


def displayed(data: bytes) -> ImageSize:
    with Image.open(io.BytesIO(data)) as opened, ImageOps.exif_transpose(opened) as upright:
        return ImageSize(width=upright.width, height=upright.height)


def observation(refs: tuple[UserSuppliedReference, ...]) -> VisualVerificationRequest:
    visual = verification_request()
    attachments = tuple(
        VerificationReference(
            reference_id=ref.reference_id,
            role_description="fixture approved sample",
            requirement_ids=("requirement-1",),
            image=ImagePayload(
                descriptor=ImageDescriptor(
                    image_id=ref.image_id,
                    role=ImageRole.REFERENCE,
                    sha256=ref.sha256,
                    media_type=ImageMediaType(ref.media_type),
                    size=displayed(ref.data),
                    byte_count=len(ref.data),
                ),
                data=ref.data,
            ),
        )
        for ref in refs
    )
    return visual.model_copy(update={"allow_cloud": True, "references": attachments})


def wire(observed: VisualVerificationRequest) -> tuple[ProviderImage, ...]:
    refs = []
    for ref in observed.references:
        assert type(ref.image) is ImagePayload
        refs.append(
            ProviderImage(
                f"REFERENCE:{ref.reference_id}",
                ref.image.descriptor.media_type.value,
                ref.image.data,
            )
        )
    return (
        ProviderImage("SOURCE", "image/png", observed.source.data),
        ProviderImage("CANDIDATE", "image/png", observed.candidate.data),
        *refs,
    )


def preflight(
    assets: CorrectionRequestAssets,
    *,
    mode: EditReferenceMode = EXACT_USER_ROSTER,
    deploy: bool = True,
    max_images: int = 8,
    vision: Vision | None = VISION,
) -> EditReferenceMedia | None:
    return preflight_edit_reference_media(
        assets,
        job_id=JOB,
        mode=mode,
        deployment_allows_cloud=deploy,
        max_images=max_images,
        vision=vision,
    )


def test_canonical_openai_transfer_receipt_keeps_the_existing_unicode_wire_grammar() -> None:
    image = ProviderImage("REFERENCE:mẫu", "image/png", b"")
    expected = (
        '[2,"REFERENCE:mẫu","image/png",'
        '"e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"]'
    ).encode()
    assert transfer_receipt(2, image) == hashlib.sha256(expected).hexdigest()


@pytest.mark.parametrize("mode", [SOURCE_CANDIDATE_ONLY, EXACT_USER_ROSTER])
def test_no_user_references_needs_no_media_proof_or_new_slots(mode: EditReferenceMode) -> None:
    assert preflight(verified_assets(()), mode=mode, vision=None) is None
    require_edit_reference_slots(("source", RuntimeSlot(runtime="candidate")), None)
    with pytest.raises(EditReferenceMediaError, match=OPENAI_EDIT_REFERENCE_BINDING):
        require_edit_reference_slots(("source", "candidate", "invented reference"), None)


def test_only_explicitly_enabled_mode_accepts_the_exact_static_reference_tail() -> None:
    refs = (picture(7), picture(11, orientation=6))
    assets = verified_assets(refs)
    observed = observation(refs)
    sent = wire(observed)
    with pytest.raises(EditReferenceMediaError, match=OPENAI_EDIT_REFERENCES_UNSUPPORTED):
        preflight(assets, mode=SOURCE_CANDIDATE_ONLY)
    admitted = preflight(assets, max_images=4)
    assert admitted is not None
    admitted.require_observation(JOB, observed)
    admitted.require_wire(JOB, sent)
    assert admitted.receipts == (transfer_receipt(2, sent[2]), transfer_receipt(3, sent[3]))
    require_edit_reference_slots(
        (RuntimeSlot(runtime="source"), "candidate", *admitted.receipts), admitted
    )
    for wrong in (
        (),
        admitted.receipts[:1],
        admitted.receipts[::-1],
        (*admitted.receipts, admitted.receipts[-1]),
        (*admitted.receipts[:1], RuntimeSlot(runtime="reference")),
    ):
        with pytest.raises(EditReferenceMediaError, match=OPENAI_EDIT_REFERENCE_BINDING):
            require_edit_reference_slots(("source", "candidate", *wrong), admitted)


@pytest.mark.asyncio
async def test_preflight_uses_the_declared_order_of_a_real_test_store(project_tmp: Path) -> None:
    refs = (picture(7), picture(11))
    inputs = verified_assets(refs)
    runtime = composed_runtime(project_tmp, allow_cloud=True)
    try:
        submitted = runtime.submit(
            inputs.request,
            actor_id="fixture-actor",
            source_bytes=inputs.source_bytes,
            source_media_type="image/png",
            reference_bundle=None,
            idempotency_key="fixture-idempotency",
            evaluated_at=datetime.now(UTC),
        )
        assert submitted.job.job_id == JOB
        runtime.store_user_references(JOB, refs[::-1])
        refreshed = runtime.load_request_assets(
            JOB, cloud_editor=False, evaluated_at=datetime.now(UTC)
        )
        assert refreshed.user_references == refs
        assert preflight(refreshed) == preflight(inputs)
    finally:
        await runtime.close()


def test_automatic_carriers_cannot_borrow_the_exact_user_image_descriptor() -> None:
    refs = (picture(13),)
    admitted = preflight(verified_assets(refs))
    assert admitted is not None
    observed = observation(refs)
    (reference,) = observed.references
    original = reference.image.descriptor
    carrier = AutomaticReferenceImage(
        original,
        AutoReferenceBlob(
            JOB,
            "fixture-bundle",
            "foreign-owned-image",
            original.sha256,
            original.media_type.value,
            original.size.width,
            original.size.height,
            original.byte_count,
            "fixture-authorization",
            "fixture-route",
        ),
    )
    copied = reference.model_copy(update={"image": carrier})
    with pytest.raises(EditReferenceMediaError, match=OPENAI_EDIT_REFERENCE_BINDING):
        admitted.require_observation(JOB, observed.model_copy(update={"references": (copied,)}))


@pytest.mark.parametrize("changed", ["job", "prompt", "cloud", "reference_id", "image_id", "bytes"])
def test_reference_proof_checks_the_observation_and_original_bytes(changed: str) -> None:
    refs = (picture(7),)
    admitted = preflight(verified_assets(refs))
    assert admitted is not None
    observed = observation(refs)
    (reference,) = observed.references
    if changed == "job":
        with pytest.raises(EditReferenceMediaError, match=OPENAI_EDIT_REFERENCE_BINDING):
            admitted.require_observation("foreign-job", observed)
        return
    if changed == "prompt":
        observed = observed.model_copy(update={"original_prompt": "different instruction"})
    elif changed == "cloud":
        observed = observed.model_copy(update={"allow_cloud": False})
    else:
        if changed == "reference_id":
            reference = reference.model_copy(update={"reference_id": "foreign-reference"})
        elif changed == "image_id":
            descriptor = reference.image.descriptor.model_copy(update={"image_id": "foreign-image"})
            reference = reference.model_copy(
                update={"image": reference.image.model_copy(update={"descriptor": descriptor})}
            )
        else:
            reference = reference.model_copy(
                update={"image": reference.image.model_copy(update={"data": picture(13).data})}
            )
        observed = observed.model_copy(update={"references": (reference,)})
    with pytest.raises(EditReferenceMediaError, match=OPENAI_EDIT_REFERENCE_BINDING):
        admitted.require_observation(JOB, observed)


@pytest.mark.parametrize(
    "changed", ["missing", "partial", "reordered", "request", "deploy", "optional"]
)
def test_each_sample_needs_individual_cloud_comparison_consent(changed: str) -> None:
    refs = (picture(7), picture(17))
    if changed == "optional":
        refs = tuple(replace(ref, required=False) for ref in refs)
    assets = verified_assets(refs)
    metadata = dict(assets.request.upstream_metadata)
    if changed == "missing":
        del metadata[USER_REFERENCE_CLOUD_DIGESTS_KEY]
    elif changed == "partial":
        metadata[USER_REFERENCE_CLOUD_DIGESTS_KEY] = refs[0].sha256
    elif changed == "reordered":
        metadata[USER_REFERENCE_CLOUD_DIGESTS_KEY] = ",".join(ref.sha256 for ref in reversed(refs))
    policy = CorrectionPolicy(allow_cloud=changed != "request")
    assets = replace(
        assets,
        request=assets.request.model_copy(update={"upstream_metadata": metadata, "policy": policy}),
    )
    with pytest.raises(EditReferenceMediaError, match=USER_REFERENCES_CLOUD_NOT_ALLOWED):
        preflight(assets, deploy=changed != "deploy")


@pytest.mark.parametrize(
    "changed", ["job", "stored_source", "catalogue", "subjects", "missing_bytes", "changed_bytes"]
)
def test_preflight_refuses_foreign_or_changed_durable_assets(changed: str) -> None:
    refs = (picture(17),)
    assets = verified_assets(refs)
    code = OPENAI_EDIT_REFERENCE_BINDING
    if changed == "job":
        assets = replace(assets, source_record=replace(assets.source_record, job_id="foreign"))
    elif changed == "stored_source":
        assets = replace(assets, source_bytes=picture(13).data)
    elif changed == "catalogue":
        assets = replace(
            assets,
            request=assets.request.model_copy(update={"explicit_reference_ids": ("catalogue",)}),
        )
        code = OPENAI_EDIT_REFERENCES_UNSUPPORTED
    elif changed == "subjects":
        assets = replace(assets, user_references=(replace(refs[0], subject="foreign subject"),))
    elif changed == "changed_bytes":
        object.__setattr__(refs[0], "data", picture(32).data)
    else:
        assets = replace(assets, user_references=())
    with pytest.raises(EditReferenceMediaError, match=code):
        preflight(assets)


@pytest.mark.parametrize("limit", ["selection", "vision", "mime", "exif"])
def test_preflight_uses_the_configured_limits_before_candidate_work(limit: str) -> None:
    # A JPEG with the identity orientation is refused only when the profile sends PNG alone.
    ref = picture(13, orientation=1 if limit == "mime" else 9)
    if limit in {"selection", "vision"}:
        ref = picture(17, size=(9, 9))
    assets = verified_assets((ref,))
    budget = 2 if limit == "selection" else 8
    changes: dict[str, dict[str, Any]] = {
        "vision": {"max_images": 2},
        "mime": {"mime_types": ("image/png",)},
    }
    vision = Vision.model_validate(VISION.model_dump() | changes.get(limit, {}))
    code = (
        OPENAI_EDIT_REFERENCE_LIMIT
        if limit in {"selection", "vision"}
        else OPENAI_EDIT_REFERENCE_IMAGE
    )
    with pytest.raises(EditReferenceMediaError, match=code):
        preflight(assets, max_images=budget, vision=vision)


@pytest.mark.parametrize(
    "bound",
    [
        {"max_image_bytes": 60, "max_total_bytes": 90, "transfer": 60},
        {"max_patches": 2},
    ],
    ids=["bytes", "patches"],
)
def test_preflight_admits_a_reference_that_the_transport_scales(bound: dict[str, Any]) -> None:
    ref = picture(17, size=(90, 90))
    assets = verified_assets((ref,))
    changes = dict(bound)
    transfer = changes.pop("transfer", None)
    raw = VISION.model_dump() | changes
    if transfer is not None:
        raw["image_transfer"]["max_transfer_bytes"] = transfer
    media = preflight(assets, vision=Vision.model_validate(raw))
    assert media is not None


@hypothesis_settings(max_examples=8)
@given(st.lists(st.integers(min_value=1, max_value=254), unique=True, min_size=2, max_size=5))
def test_reference_binding_accepts_only_the_exact_order_for_arbitrary_rosters(
    colors: list[int],
) -> None:
    refs = tuple(picture(color) for color in colors)
    admitted = preflight(verified_assets(refs))
    assert admitted is not None
    observed = observation(refs)
    sent = wire(observed)
    admitted.require_observation(JOB, observed)
    admitted.require_wire(JOB, sent)
    for altered in (
        (*sent[:2], *reversed(sent[2:])),
        sent[:-1],
        (*sent, sent[-1]),
        (*sent[:-1], replace(sent[-1], label="REFERENCE:foreign")),
        (*sent[:-1], replace(sent[-1], mime_type="image/jpeg")),
        (*sent[:-1], replace(sent[-1], data=picture(255).data)),
        (replace(sent[0], data=sent[1].data), *sent[1:]),
    ):
        with pytest.raises(EditReferenceMediaError, match=OPENAI_EDIT_REFERENCE_BINDING):
            admitted.require_wire(JOB, altered)
    with pytest.raises(EditReferenceMediaError, match=OPENAI_EDIT_REFERENCE_BINDING):
        admitted.require_observation(JOB, observation(refs[::-1]))
