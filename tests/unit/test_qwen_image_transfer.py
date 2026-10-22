"""The local OpenAI-compatible VLM client fits every wire image to the profile's transfer bound."""

from __future__ import annotations

import base64
import hashlib
import io
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PIL import Image

from image_correction.image_transfer import ImageTransferSettings, encode_png
from image_correction.qwen_client import (
    AsyncQwenClient,
    InlineImageAttachment,
    LocalImageAttachment,
    QwenClient,
    QwenClientError,
)
from image_correction.vlm_prompts import ImageManifestEntry
from tests.config_factories import TestQwenClientConfig as QwenClientConfig
from tests.unit.test_qwen_client import AsyncFakeTransport, FakeTransport, _prompt, _response

BOUND = 120_000


def transfer(**updates: Any) -> ImageTransferSettings:
    return ImageTransferSettings.model_validate(
        {
            "max_transfer_bytes": BOUND,
            "max_edge_px": 4096,
            "min_edge_px": 64,
            "max_aspect_error": 0.01,
        }
        | updates
    )


def config(**updates: Any) -> Any:
    return QwenClientConfig(
        base_url="http://127.0.0.1:8080/v1", expected_model="qwen-local", **updates
    )


def big_png(width: int = 600, height: int = 400) -> bytes:
    rng = np.random.default_rng(3)
    array = rng.integers(0, 256, size=(height, width, 3), dtype=np.uint8)
    with Image.fromarray(array, "RGB") as image:
        return encode_png(image)


def inline(data: bytes, width: int = 600, height: int = 400) -> InlineImageAttachment:
    return InlineImageAttachment(
        label="SOURCE",
        image_id="source-1",
        sha256=hashlib.sha256(data).hexdigest(),
        media_type="image/png",
        width=width,
        height=height,
        data=data,
    )


def wire_bytes(call: dict[str, Any]) -> list[bytes]:
    found: list[bytes] = []
    for message in call["messages"]:
        content = message["content"]
        for part in content if isinstance(content, list) else ():
            if part["type"] == "image_url":
                found.append(base64.b64decode(part["image_url"]["url"].split(",", 1)[1]))
    return found


def check_record(record: dict[str, Any], original: bytes, sent: bytes) -> None:
    assert record["original_sha256"] == hashlib.sha256(original).hexdigest()
    assert record["transfer_sha256"] == hashlib.sha256(sent).hexdigest()
    assert record["original_bytes"] == len(original) and record["transfer_bytes"] == len(sent)
    assert record["transfer_scaled"] is True and record["image_id"] == "source-1"


def test_an_inline_image_over_the_bound_is_fitted_and_recorded(project_tmp: Path) -> None:
    data = big_png()
    assert len(data) > BOUND
    root = project_tmp / "inline-fit"
    root.mkdir()
    fake = FakeTransport([_response('{"ok":true}')])
    client = QwenClient(project_root=root, config=config(image_transfer=transfer()), transport=fake)

    response = client.request_inline_completion(
        system_text="Return JSON.",
        user_text="Inspect SOURCE.",
        images=(inline(data),),
        owner_run_id="run-1",
        stage="requirement_normal",
        response_schema={"type": "object"},
    )

    (sent,) = wire_bytes(fake.calls[0])
    assert len(sent) <= BOUND and sent != data
    with Image.open(io.BytesIO(sent)) as decoded:
        assert abs((decoded.width / decoded.height) / (600 / 400) - 1) <= 0.01
        assert decoded.width < 600
    (record,) = response.image_transfers
    check_record(dict(record), data, sent)


def test_an_inline_image_within_the_bound_is_sent_unchanged(project_tmp: Path) -> None:
    data = big_png(40, 30)
    root = project_tmp / "inline-pass"
    root.mkdir()
    fake = FakeTransport([_response('{"ok":true}')])
    client = QwenClient(project_root=root, config=config(image_transfer=transfer()), transport=fake)

    response = client.request_inline_completion(
        system_text="Return JSON.",
        user_text="Inspect SOURCE.",
        images=(inline(data, 40, 30),),
        owner_run_id="run-1",
        stage="requirement_normal",
        response_schema={"type": "object"},
    )

    assert wire_bytes(fake.calls[0]) == [data]
    assert response.image_transfers[0]["transfer_scaled"] is False


def test_an_unfittable_inline_image_is_refused_with_a_closed_code_before_any_call(
    project_tmp: Path,
) -> None:
    data = big_png()
    root = project_tmp / "inline-refuse"
    root.mkdir()
    fake = FakeTransport([_response('{"ok":true}')])
    client = QwenClient(
        project_root=root,
        config=config(image_transfer=transfer(max_transfer_bytes=1_000, min_edge_px=300)),
        transport=fake,
    )

    with pytest.raises(QwenClientError) as caught:
        client.request_inline_completion(
            system_text="Return JSON.",
            user_text="Inspect SOURCE.",
            images=(inline(data),),
            owner_run_id="run-1",
            stage="requirement_normal",
            response_schema={"type": "object"},
        )

    assert caught.value.code == "image_transfer_unfittable"
    assert not fake.calls
    assert hashlib.sha256(data).hexdigest() not in str(caught.value)


@pytest.mark.asyncio
async def test_the_async_inline_path_fits_and_records(project_tmp: Path) -> None:
    data = big_png()
    root = project_tmp / "async-fit"
    root.mkdir()
    fake = AsyncFakeTransport([_response('{"ok":true}')])
    async with AsyncQwenClient(
        project_root=root, config=config(image_transfer=transfer()), transport=fake
    ) as client:
        response = await client.request_inline_completion(
            system_text="Return JSON.",
            user_text="Inspect SOURCE.",
            images=(inline(data),),
            owner_run_id="run-1",
            stage="requirement_normal",
            response_schema={"type": "object"},
            timeout_seconds=5.0,
        )

    (sent,) = wire_bytes(fake.calls[0])
    assert len(sent) <= BOUND
    check_record(dict(response.image_transfers[0]), data, sent)


def test_a_project_file_image_over_the_bound_is_fitted(
    project_root: Path, project_tmp: Path
) -> None:
    data = big_png()
    root = project_tmp / "file-fit"
    path = root / "runs" / "run-1" / "source.png"
    path.parent.mkdir(parents=True)
    path.write_bytes(data)
    manifest = ImageManifestEntry(
        label="SOURCE",
        image_id="source-1",
        sha256=hashlib.sha256(data).hexdigest(),
        width=600,
        height=400,
    )
    fake = FakeTransport([_response('{"ok":true}')])
    client = QwenClient(project_root=root, config=config(image_transfer=transfer()), transport=fake)

    result = client.request_validated(
        prompt=_prompt(project_root, manifest),
        images=(LocalImageAttachment(manifest=manifest, path=path),),
        owner_run_id="run-1",
        validator=dict,
    )

    (sent,) = wire_bytes(fake.calls[0])
    assert len(sent) <= BOUND and sent != data
    assert result.raw_responses[0].image_transfers
    check_record(dict(result.raw_responses[0].image_transfers[0]), data, sent)
