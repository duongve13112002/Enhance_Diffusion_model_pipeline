"""The user mask reaches the SDXL, FLUX.2 and Qwen-Image editor clients unchanged (decision 384).

Each spy sits at the last hop before the wire. The mask under test is the one the support
step hands the editor: the planned support clipped to the user mask by the production
``_clip_to_user_mask``, here at each client fixture's own geometry.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
from types import SimpleNamespace
from typing import Any

import pytest
from PIL import Image
from test_editor_client import Transport, config, wire_result
from test_local_editor import make_request, png
from test_openai_images_editor import (
    FakeTransport,
    adapter,
    edit_request,
    route_instruction,
)

from image_correction.contracts import ImageSize
from image_correction.editor_client import EditorExternalClient, MultipartResponse
from image_correction.editor_contracts import (
    ImageDescriptor,
    ImageMediaType,
    ImagePayload,
    ImageRole,
    NativeMaskBinding,
)
from image_correction.masking import encode_binary_mask, validate_mask_png
from image_correction.support_assembly import _clip_to_user_mask


def box_mask(size: tuple[int, int], box: tuple[int, int, int, int]) -> bytes:
    image = Image.new("L", size, 0)
    image.paste(255, box)
    return encode_binary_mask(image)


def pixels(data: bytes) -> list[int]:
    with Image.open(io.BytesIO(data)) as image:
        assert image.mode == "L"
        return list(image.tobytes())


def _payload_of(data: bytes, size: tuple[int, int]) -> ImagePayload:
    return ImagePayload(
        descriptor=ImageDescriptor(
            image_id="mask-image",
            role=ImageRole.NATIVE_MASK,
            sha256=hashlib.sha256(data).hexdigest(),
            media_type=ImageMediaType.PNG,
            size=ImageSize(width=size[0], height=size[1]),
            byte_count=len(data),
        ),
        data=data,
    )


def clipped(size: tuple[int, int], plan: bytes, user: bytes) -> bytes:
    """The editor mask for a planned support and a user mask (production clip)."""

    support = validate_mask_png(plan, width=size[0], height=size[1])
    request: Any = SimpleNamespace(user_mask=user)
    return _clip_to_user_mask(request, support).png


GRID = (8, 6)
CASES = {
    # The plan covers the user mask: the editor gets exactly the user's pixels.
    "plan_covers_mask": ((0, 0, 6, 4), (2, 2, 4, 4), (2, 2, 4, 4)),
    # The plan is a strict subset of the mask: the editor gets the plan (the intersection).
    "plan_inside_mask": ((2, 2, 6, 4), (0, 0, 8, 6), (2, 2, 6, 4)),
    "partial_overlap": ((0, 0, 4, 4), (2, 2, 8, 6), (2, 2, 4, 4)),
}


def scaled(box: tuple[int, int, int, int], size: tuple[int, int]) -> tuple[int, int, int, int]:
    return (
        box[0] * size[0] // GRID[0],
        box[1] * size[1] // GRID[1],
        box[2] * size[0] // GRID[0],
        box[3] * size[1] // GRID[1],
    )


def editor_mask_for(case: str, size: tuple[int, int]) -> tuple[bytes, bytes]:
    """(editor mask from the production clip, the expected pixels' PNG) at ``size``."""

    plan_box, user_box, expected_box = CASES[case]
    editor_mask = clipped(
        size, box_mask(size, scaled(plan_box, size)), box_mask(size, scaled(user_box, size))
    )
    expected = box_mask(size, scaled(expected_box, size))
    assert pixels(editor_mask) == pixels(expected)
    return editor_mask, expected


@pytest.mark.parametrize("case", sorted(CASES))
def test_sdxl_client_posts_the_exact_mask_bytes_as_the_mask_part(case: str) -> None:
    size = GRID
    editor_mask, expected = editor_mask_for(case, size)
    request = make_request(mask_bytes=editor_mask, source_bytes=png(*size, color=(1, 2, 3)))
    transport = Transport(MultipartResponse(200, "application/json", wire_result()))
    client = EditorExternalClient(config(), transport=transport)
    try:
        client.edit(request)
    except Exception:
        pass
    finally:
        client.close()
    files = transport.calls[0]["files"]
    parts = {item[0]: item[1] for item in files}  # type: ignore[union-attr]
    assert list(parts).count("mask") == 1 and not any(
        name.startswith("reference-") for name in parts
    )
    assert parts["mask"][1] == editor_mask
    assert pixels(parts["mask"][1]) == pixels(expected)


@pytest.mark.asyncio
@pytest.mark.parametrize("case", sorted(CASES))
async def test_images_adapter_posts_the_exact_mask_for_flux_and_qwen_images_edit(
    case: str,
) -> None:
    """FLUX.2 Klein and Qwen-Image 2.1 share this adapter and its one ``mask`` multipart."""

    base = edit_request()
    base_mask = base.native_mask
    assert base_mask is not None
    size = (base.source.descriptor.size.width, base.source.descriptor.size.height)
    editor_mask, _ = editor_mask_for(case, size)
    request = base.model_copy(
        update={
            "native_mask": NativeMaskBinding(
                image=_payload_of(editor_mask, size),
                region_ids=base_mask.region_ids,
                edit_ids=base_mask.edit_ids,
            )
        }
    )
    assert request.native_mask is not None
    assert request.native_mask.image.data == editor_mask
    transport = FakeTransport()
    instance = adapter(transport)
    with contextlib.suppress(Exception):
        await instance.edit(request, route_instruction(request))
    call = transport.calls[0]
    assert call["mask"] == ("000-native-mask.png", request.native_mask.image.data, "image/png")
    assert pixels(call["mask"][1]) == pixels(editor_mask)  # type: ignore[index]
    assert call["mask"][1] != call["images"][0][1]  # type: ignore[index]
    assert all("mask" not in item[0] for item in call["images"])  # type: ignore[union-attr]
