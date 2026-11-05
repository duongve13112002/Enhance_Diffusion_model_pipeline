"""The service's Qwen3-VL image preprocessing equals the model card's official path.

Evidence class: ``unit`` (CPU, synthetic pixels). The reference is the pinned
``qwen-vl-utils`` 0.0.14 itself (``fetch_image(..., image_patch_size=16)``), never the
service's copy: the tests are skipped when the package is absent. The five sizes are those
of the attempt-2 parity images (PNG 1500x1000, JPEG 510x720, WEBP 720x480, PNG 640x480,
JPEG 452x678); the GPU parity re-run is scheduled by the PM.
"""

from __future__ import annotations

import contextlib
import io
import random
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from PIL import Image

from image_correction import qwen3_vl_embedding_backend as backend
from image_correction.embedding_inputs import (
    EmbeddingImageLimits,
    EncodedEmbeddingImage,
    decode_embedding_image,
)
from image_correction.qwen3_vl_embedding_backend import (
    QWEN3_VL_MIN_IMAGE_PIXELS,
    QWEN3_VL_PIXELS_PER_TOKEN,
    card_resize_image,
    card_smart_resize,
)

vision_process = pytest.importorskip("qwen_vl_utils.vision_process")

_PARITY_SIZES = ((1500, 1000), (510, 720), (720, 480), (640, 480), (452, 678))
_MAX_PIXELS = 1280 * QWEN3_VL_PIXELS_PER_TOKEN
_LIMITS = EmbeddingImageLimits(
    max_images_per_input=1,
    max_image_bytes=50_000_000,
    max_image_pixels=100_000_000,
    allowed_media_types=frozenset({"image/png", "image/jpeg", "image/webp"}),
)


def _card(image: Image.Image, *, max_pixels: int = _MAX_PIXELS) -> Image.Image:
    """The card's own helper: ``to_rgb``, ``smart_resize`` factor 32, Pillow resize."""

    result: Image.Image = vision_process.fetch_image(
        {"image": image, "min_pixels": QWEN3_VL_MIN_IMAGE_PIXELS, "max_pixels": max_pixels},
        image_patch_size=16,
    )
    return result


def _noise(size: tuple[int, int], mode: str = "RGB", seed: int = 7) -> Image.Image:
    rng = random.Random(seed)
    channels = len(mode)
    data = bytes(rng.randrange(256) for _ in range(size[0] * size[1] * channels))
    return Image.frombytes(mode, size, data)


def _png(image: Image.Image) -> EncodedEmbeddingImage:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    data = buffer.getvalue()
    return EncodedEmbeddingImage(media_type="image/png", data=data, sha256="0" * 64)


def _service(image: Image.Image, *, max_pixels: int = _MAX_PIXELS) -> Image.Image:
    decoded = decode_embedding_image(_png(image), _LIMITS, alpha_on_white=True)
    result: Image.Image = card_resize_image(
        decoded.pixels, min_pixels=QWEN3_VL_MIN_IMAGE_PIXELS, max_pixels=max_pixels
    )
    return result


def _same(left: Image.Image, right: Image.Image) -> bool:
    return left.mode == right.mode and left.size == right.size and left.tobytes() == right.tobytes()


@pytest.mark.parametrize("size", _PARITY_SIZES)
def test_the_parity_image_sizes_give_the_cards_pixel_grid_and_pixels(
    size: tuple[int, int],
) -> None:
    image = _noise(size)

    served = _service(image)

    assert served.size == _card(image).size
    assert _same(served, _card(image))
    # Both sides are factor-aligned, so the processor (do_resize=False) sees one grid.
    assert served.size[0] % 32 == 0 and served.size[1] % 32 == 0


@pytest.mark.parametrize(
    "size",
    [
        (48, 48),  # 1.5 rounds to 2 (banker's rounding)
        (80, 80),  # 2.5 rounds to 2
        (16, 16),  # under the minimum: the ceil branch
        (1, 1),
        (4000, 3000),  # over the maximum: the floor branch
        (1000, 5),  # extreme but allowed ratio (200)
        (33, 31),
    ],
)
def test_boundary_sizes_match_the_card(size: tuple[int, int]) -> None:
    image = _noise(size, seed=size[0])

    assert _same(_service(image), _card(image))


def test_an_aspect_ratio_above_the_card_limit_is_refused_by_both() -> None:
    image = _noise((1005, 5))

    with pytest.raises(ValueError):
        _card(image)
    with pytest.raises(ValueError):
        _service(image)


@pytest.mark.parametrize("alpha", [0, 1, 96, 200, 255])
def test_alpha_is_composited_onto_white_like_the_card(alpha: int) -> None:
    rgb = _noise((97, 61), seed=3)
    image = rgb.convert("RGBA")
    image.putalpha(alpha)

    assert _same(_service(image), _card(image))
    if alpha == 0:
        assert set(_service(image).getdata()) == {(255, 255, 255)}


def test_a_partly_transparent_gradient_matches_the_card() -> None:
    image = _noise((130, 70), "RGBA", seed=11)
    alpha = Image.linear_gradient("L").resize(image.size)
    image.putalpha(alpha)

    assert _same(_service(image), _card(image))


def test_the_shared_decoder_still_drops_alpha_by_default() -> None:
    image = _noise((40, 40), "RGBA", seed=5)
    image.putalpha(0)

    decoded = decode_embedding_image(_png(image), _LIMITS)

    assert _same(decoded.pixels, image.convert("RGB"))
    assert set(decoded.pixels.getdata()) != {(255, 255, 255)}


@pytest.mark.parametrize("mode", ["L", "LA", "P"])
def test_non_rgba_modes_convert_to_rgb_like_the_card(mode: str) -> None:
    base = _noise((60, 44), "RGB", seed=9).convert(mode)

    assert _same(_service(base), _card(base))


@settings(max_examples=150, deadline=None)
@given(
    height=st.integers(min_value=1, max_value=6000),
    width=st.integers(min_value=1, max_value=6000),
    max_tokens=st.integers(min_value=16, max_value=1800),
)
def test_the_grid_equals_the_cards_smart_resize_for_any_size(
    height: int, width: int, max_tokens: int
) -> None:
    max_pixels = max_tokens * QWEN3_VL_PIXELS_PER_TOKEN
    ratio = max(height, width) / min(height, width)
    if ratio > 200:
        with pytest.raises(ValueError):
            card_smart_resize(
                height, width, min_pixels=QWEN3_VL_MIN_IMAGE_PIXELS, max_pixels=max_pixels
            )
        return

    served = card_smart_resize(
        height, width, min_pixels=QWEN3_VL_MIN_IMAGE_PIXELS, max_pixels=max_pixels
    )
    card: Any = vision_process.smart_resize(
        height, width, factor=32, min_pixels=QWEN3_VL_MIN_IMAGE_PIXELS, max_pixels=max_pixels
    )

    assert served == tuple(card)
    assert served[0] % 32 == 0 and served[1] % 32 == 0


class _RecordingProcessor:
    """Captures the processor call, then fails so no model is needed."""

    unused_input_names: tuple[str, ...] = ()

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def apply_chat_template(self, *_args: Any, **_kwargs: Any) -> str:
        return "<image-turn>"

    def __call__(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        raise RuntimeError("stop after capture")


def test_the_image_role_resizes_before_the_processor_and_disables_its_resize(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    @contextlib.contextmanager
    def _no_tf32(_torch: object, _allow: bool) -> Any:
        yield {}

    monkeypatch.setattr(backend, "torch_tf32_scope", _no_tf32)
    processor = _RecordingProcessor()
    max_tokens = 64
    instance = object.__new__(backend.Qwen3VLEmbeddingBackend)
    instance.__dict__.update(
        _closed=False,
        _query_system="query system",
        _document_system="document system",
        _model=object(),
        _processor=processor,
        _libraries=SimpleNamespace(torch=object()),
        _settings=SimpleNamespace(
            allow_tf32=False, image_max_soft_tokens=max_tokens, max_length_tokens=4096
        ),
    )
    source_image = Image.new("RGB", (1500, 1000), (10, 20, 30))

    with pytest.raises(backend.Qwen3VLEmbeddingBackendError):
        instance._encode_sync((SimpleNamespace(pixels=source_image),), "image")

    assert len(processor.calls) == 1
    call = processor.calls[0]
    assert call["do_resize"] is False
    (served,) = call["images"]
    expected = card_resize_image(
        source_image,
        min_pixels=QWEN3_VL_MIN_IMAGE_PIXELS,
        max_pixels=max_tokens * QWEN3_VL_PIXELS_PER_TOKEN,
    )
    assert served.size == expected.size
    assert served.size != source_image.size
    assert served.size[0] % 32 == 0 and served.size[1] % 32 == 0
