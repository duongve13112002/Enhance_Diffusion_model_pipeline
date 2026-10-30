"""The spatial-EXIF preflight of the Gemini edit verifier (fix round 1, finding F2).

``fit_encoded_image`` forwards an image that fits the transfer bounds byte for byte, EXIF
orientation tag included, so the verifier refuses a non-canonical orientation before anything is
sent, as the Claude verifier does. CPU only, no socket, no key.
"""

from __future__ import annotations

import hashlib
import io
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from image_correction.contracts import ImageSize
from image_correction.editor_contracts import (
    ImageDescriptor,
    ImageMediaType,
    ImagePayload,
    ImageRole,
)
from image_correction.visual_verifier import VerificationReference, VisualVerifierError
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.gemini_edit_rig import make_edit_rig
from tests.unit.test_gemini_edit_verifier import edit_request, reply_text, verifier_for
from tests.unit.test_gemini_vlm_provider import SpyLoader, response

pytestmark = pytest.mark.usefixtures("no_network")

# --- F2: the spatial-EXIF preflight of the Gemini verifier ---


def exif_image(image_id: str, role: ImageRole, orientation: int | None) -> ImagePayload:
    buffer = io.BytesIO()
    image = Image.new("RGB", (256, 256), "blue")
    exif = Image.Exif()
    if orientation is not None:
        exif[274] = orientation
    image.save(buffer, format="PNG", exif=exif)
    data = buffer.getvalue()
    return ImagePayload(
        descriptor=ImageDescriptor(
            image_id=image_id,
            role=role,
            sha256=hashlib.sha256(data).hexdigest(),
            media_type=ImageMediaType.PNG,
            size=ImageSize(width=256, height=256),
            byte_count=len(data),
        ),
        data=data,
    )


async def verify_with(project_tmp: Path, **update: Any) -> tuple[Any, Any]:
    rig = make_edit_rig(project_tmp, response(reply_text()))
    verifier, transport = verifier_for(rig, 0)
    request = edit_request(0).model_copy(update={"allow_cloud": True, **update})
    try:
        try:
            outcome: Any = await verifier.verify_live(request)
        except VisualVerifierError as error:
            outcome = error
    finally:
        transport.close()
    return rig, outcome


def nothing_was_sent(rig: Any) -> bool:
    return SpyLoader.reads == [] and rig.builds == [] and rig.calls == [] and rig.rows() == []


@pytest.mark.asyncio
@pytest.mark.parametrize("which", ["source", "candidate"])
@pytest.mark.parametrize("orientation", [2, 3, 6, 8])
async def test_a_rotated_image_is_refused_before_anything_is_sent(
    project_tmp: Path, which: str, orientation: int
) -> None:
    role = ImageRole.SOURCE if which == "source" else ImageRole.CANDIDATE
    rotated = exif_image(f"{which}-image", role, orientation)

    rig, outcome = await verify_with(project_tmp, **{which: rotated})

    assert isinstance(outcome, VisualVerifierError)
    assert outcome.code == "gemini_spatial_exif_not_canonical"
    assert nothing_was_sent(rig)


def reference_with(orientation: int | None) -> VerificationReference:
    request = edit_request(0)
    return VerificationReference(
        reference_id="reference-1",
        image=exif_image("reference-image", ImageRole.REFERENCE, orientation),
        role_description="the emblem to copy",
        requirement_ids=(request.requirements[0].requirement_id,),
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("orientation", [2, 3, 6, 8])
async def test_a_rotated_reference_is_refused_before_anything_is_sent(
    project_tmp: Path, orientation: int
) -> None:
    # Reviewer mutant C (fix round 1): a verifier that dropped the references from the preflight
    # sent a rotated reference with its EXIF tag.
    rig, outcome = await verify_with(project_tmp, references=(reference_with(orientation),))

    assert isinstance(outcome, VisualVerifierError)
    assert outcome.code == "gemini_spatial_exif_not_canonical"
    assert nothing_was_sent(rig)


@pytest.mark.asyncio
@pytest.mark.parametrize("orientation", [0, 9])
async def test_an_invalid_reference_orientation_is_refused_not_sent(
    project_tmp: Path, orientation: int
) -> None:
    rig, outcome = await verify_with(project_tmp, references=(reference_with(orientation),))

    assert isinstance(outcome, VisualVerifierError)
    assert outcome.code == "gemini_spatial_image_invalid"
    assert nothing_was_sent(rig)


@pytest.mark.asyncio
@pytest.mark.parametrize("orientation", [None, 1])
async def test_a_canonical_orientation_passes_the_preflight_and_is_sent(
    project_tmp: Path, orientation: int | None
) -> None:
    upright = exif_image("source-image", ImageRole.SOURCE, orientation)

    rig, outcome = await verify_with(project_tmp, source=upright)

    assert not isinstance(outcome, Exception), outcome
    assert len(rig.calls) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("orientation", [0, 9, 99])
async def test_an_invalid_orientation_value_is_refused_not_sent(
    project_tmp: Path, orientation: int
) -> None:
    broken = exif_image("source-image", ImageRole.SOURCE, orientation)

    rig, outcome = await verify_with(project_tmp, source=broken)

    assert isinstance(outcome, VisualVerifierError)
    assert outcome.code == "gemini_spatial_image_invalid"
    assert nothing_was_sent(rig)


@pytest.mark.asyncio
async def test_undecodable_image_metadata_is_refused_not_sent(project_tmp: Path) -> None:
    good = exif_image("source-image", ImageRole.SOURCE, None)
    bad = good.model_copy(update={"data": b"not an image at all"})

    rig, outcome = await verify_with(project_tmp, source=bad)

    assert isinstance(outcome, VisualVerifierError)
    assert outcome.code == "gemini_spatial_image_invalid"
    assert nothing_was_sent(rig)


@pytest.mark.asyncio
async def test_a_request_without_cloud_permission_is_refused_by_the_preflight(
    project_tmp: Path,
) -> None:
    rig, outcome = await verify_with(project_tmp, allow_cloud=False)

    assert isinstance(outcome, VisualVerifierError)
    assert outcome.code == "gemini_cloud_not_allowed"
    assert nothing_was_sent(rig)
