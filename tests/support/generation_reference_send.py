"""Reference-send fixtures shared by resize and preflight tests."""

import hashlib
import io
from typing import Any

from PIL import Image

from image_correction.config import GenerationReferenceSendSettings
from image_correction.generation_references import GenerationReferenceRecord

CAP = 1_048_576
SEND = GenerationReferenceSendSettings(
    max_pixels=CAP,
    size_multiple=16,
    max_decode_pixels=16_777_216,
    max_aspect_error=0.02,
    size_policy="keep_first_size",
    # Decision 349: a long side is chosen (above every test image), so a reference above the
    # hardware bound still shrinks to it; the unset case is tested on its own below.
    reference_long_side=8192,
)


def encode(image: Image.Image, fmt: str = "PNG", **options: Any) -> bytes:
    with io.BytesIO() as output:
        image.save(output, format=fmt, **options)
        return output.getvalue()


def gradient(width: int, height: int, mode: str = "RGB") -> Image.Image:
    """A non-uniform image, so a wrong resampling or a crop changes decoded pixels."""

    image = Image.new("RGB", (width, height))
    image.putdata(
        [
            (x * 255 // max(width, 1), y * 255 // max(height, 1), 90)
            for y in range(height)
            for x in range(width)
        ]
    )
    return image if mode == "RGB" else image.convert(mode)


def record(index: int, data: bytes, width: int, height: int, media: str = "image/png"):
    digest = hashlib.sha256(data).hexdigest()
    return GenerationReferenceRecord(
        roster_index=index,
        reference_asset_id=f"asset-{index}",
        reference_version_id=f"asset-{index}-v1",
        blob_id=digest,
        media_type=media,  # type: ignore[arg-type]
        width=width,
        height=height,
        byte_size=len(data),
        record_id=f"record-{index}",
        keyword_ids=("k1",),
        requirement_ids=("req-1",),
        subject=f"subject {index}",
        reference_role="component_evidence",
        binding_strength="must_match",
        allowed_transfers=("geometry",),
        fusion=0.9,
        raw_cosine=0.9,
        rights_policy_id="rights-1",
        rights_version_id="rights-1-v1",
        rights_payload_sha256="a" * 64,
        license_id=None,
        rights_holder=None,
        attribution_duties=(),
    )
