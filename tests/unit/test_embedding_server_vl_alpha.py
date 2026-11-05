"""Alpha handling of the Qwen3-VL embedding service image path (T-VL-EMBED attempt 3).

Evidence class: ``mock or contract``. The backend is a labelled role-aware test double; the HTTP
boundary, the ``messages`` parser and Pillow decoding are the real implementations. The card
composites an RGBA image onto a white background; the service must do the same for this family
only, and the decoder default of every other family must stay unchanged.
"""

from __future__ import annotations

import base64
import io
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from PIL import Image

from image_correction.embedding_inputs import EmbeddingImage
from image_correction.embedding_server import compose_managed_embedding_service
from image_correction.managed_embeddings import (
    ManagedEmbeddingBackendResult,
    ManagedEmbeddingSettings,
)
from tests.support.embedding_service_profile import (
    QWEN3_VL_TEXT_ENGINE,
    embedding_service_resolved,
)

_MODEL = "Qwen/Qwen3-VL-Embedding-2B"
_RED = (200, 30, 10)


class _RoleBackend:
    """Test double of a role-aware family backend; it records the decoded images."""

    def __init__(self, dimensions: int, seen: list[EmbeddingImage]) -> None:
        self._dimensions = dimensions
        self._seen = seen

    async def encode(self, input_texts: Sequence[str], *, instruction: str | None) -> Any:
        raise AssertionError("a role-aware family never uses the Qwen call shape")

    async def encode_role(
        self, inputs: Sequence[object], *, role: str
    ) -> ManagedEmbeddingBackendResult:
        for item in inputs:
            if isinstance(item, EmbeddingImage):
                self._seen.append(item)
        return ManagedEmbeddingBackendResult(
            vectors=tuple((0.5,) * self._dimensions for _ in inputs),
            token_counts=tuple(1 for _ in inputs),
        )

    async def aclose(self) -> None:
        return None


class _Factory:
    def __init__(self) -> None:
        self.seen: list[EmbeddingImage] = []

    async def __call__(self, settings: ManagedEmbeddingSettings, *, device_id: str) -> Any:
        assert settings.family == "qwen3_vl_embedding"
        return _RoleBackend(settings.dimensions, self.seen)


def _engine() -> dict[str, Any]:
    return {
        **QWEN3_VL_TEXT_ENGINE,
        "dimensions": 1024,
        "modalities": ("text", "image"),
        "image_max_soft_tokens": 70,
        "max_images_per_input": 1,
        "max_image_bytes": 65_536,
        "max_image_pixels": 4_096,
        "allowed_image_media_types": ("image/png",),
    }


def _png(alpha: int) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGBA", (8, 6), (*_RED, alpha)).save(buffer, format="PNG")
    return buffer.getvalue()


def _post(project_root: Path, project_tmp: Path, alpha: int) -> EmbeddingImage:
    factory = _Factory()
    composition = compose_managed_embedding_service(
        embedding_service_resolved(project_root, project_tmp, engine=_engine()),
        backend_factory=factory,
    )
    url = "data:image/png;base64," + base64.b64encode(_png(alpha)).decode("ascii")
    message = [{"role": "user", "content": [{"type": "image_url", "image_url": {"url": url}}]}]
    with TestClient(composition.app) as client:
        response = client.post("/v1/embeddings", json={"model": _MODEL, "messages": message})
    assert response.status_code == 200
    (image,) = factory.seen
    return image


def test_a_transparent_png_reaches_the_vl_backend_on_a_white_background(
    project_root: Path, project_tmp: Path
) -> None:
    image = _post(project_root, project_tmp, alpha=0)

    assert image.pixels.mode == "RGB"
    assert image.pixels.getcolors() == [(8 * 6, (255, 255, 255))]


def test_a_partly_transparent_png_is_blended_with_white_like_the_card(
    project_root: Path, project_tmp: Path
) -> None:
    image = _post(project_root, project_tmp, alpha=128)

    ((count, pixel),) = image.pixels.getcolors()
    assert count == 8 * 6
    # Pillow paste with the alpha channel as the mask: red * 128/255 + white * 127/255.
    expected = tuple(round(c * 128 / 255 + 255 * 127 / 255) for c in _RED)
    assert all(abs(got - want) <= 1 for got, want in zip(pixel, expected, strict=True))
