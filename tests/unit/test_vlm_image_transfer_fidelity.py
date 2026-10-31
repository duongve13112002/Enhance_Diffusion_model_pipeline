"""Run 439 fix round 1: the transfer fit stays a uniform transform on both providers.

Review findings B1, A1, A2, B2, multi-frame, bomb header, guarded references, the Claude job
record, the paid-escalation boundary and the two reviewer mutants (multi-image binding, alpha).
All CPU, in-process; the Claude client and the local completion transport are labelled doubles.
"""

from __future__ import annotations

import base64
import hashlib
import io
import struct
import zlib
from functools import cache
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
from PIL import Image

import image_correction.audit_provider_clients as audit_module
import image_correction.qwen_client as qwen_module
from image_correction.audit_provider_clients import ClaudeAuditClient
from image_correction.claude_capabilities import ClaudeImageTransferError, load_capabilities
from image_correction.claude_client import (
    CLAUDE_RUNTIME_REVISION,
    ClaudeImage,
    _normalise_image,
    transfer_entries,
)
from image_correction.claude_visual_transport import ClaudeVisualVerifierTransport
from image_correction.generation_acceptance import (
    GenerationReferenceItem,
    build_generation_verification_request,
)
from image_correction.generation_verifier_route import (
    VERIFIER_ROUTE_PRIMARY_CLOUD,
    VerifierJobRecord,
    _CountingVerifier,
)
from image_correction.image_transfer import (
    IMAGE_TRANSFER_CODES,
    IMAGE_TRANSFER_MULTIFRAME,
    IMAGE_TRANSFER_OVERSIZED,
    IMAGE_TRANSFER_TOTAL_UNFITTABLE,
    IMAGE_TRANSFER_UNFITTABLE,
    IMAGE_TRANSFER_UNSUPPORTED_MODE,
    ImageTransferError,
    ImageTransferLog,
    ImageTransferSettings,
    fit_encoded_image,
)
from image_correction.qwen_client import (
    InlineImageAttachment,
    LocalImageAttachment,
    QwenClient,
    QwenClientError,
    _build_inline_messages,
)
from image_correction.result_gate import FinalResultStatus
from image_correction.visual_verifier import VisualVerifier
from image_correction.vlm_prompts import ImageManifestEntry
from tests.config_factories import TestQwenClientConfig as QwenClientConfig
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.claude_fixtures import ROOT, client, settings
from tests.unit.claude_fixtures import paths as claude_paths
from tests.unit.claude_fixtures import request as claude_request
from tests.unit.generation_acceptance_doubles import (
    JOB_ID,
    ScriptedTransport,
    generation_candidate,
    tags_ledger,
    verifier_settings,
)
from tests.unit.test_claude_escalation import outcomes
from tests.unit.test_generation_verification_escalation import (
    accept,
    automatic_reference,
    claude_reply,
    escalation_for,
    request_for,
)
from tests.unit.test_qwen_client import FakeTransport
from tests.unit.test_vlm_image_transfer_pipeline import (
    SchemaReplyClient,
    jpeg_payload,
    photo_jpeg,
    sent_images,
)

pytestmark = pytest.mark.usefixtures("no_network")

ImagePayloadType = Any


def noise_array(width: int, height: int, seed: int = 5) -> np.ndarray:
    return np.random.default_rng(seed).integers(0, 256, size=(height, width, 3), dtype=np.uint8)


def png_of(image: Image.Image, **options: Any) -> bytes:
    with io.BytesIO() as output:
        image.save(output, format="PNG", **options)
        return output.getvalue()


@cache
def lossless_photo() -> bytes:
    """The reviewer's case: 3000x2000, about 18 MB as a lossless PNG, 6 Mpx."""

    with Image.fromarray(noise_array(3000, 2000), "RGB") as image:
        return png_of(image, compress_level=1)


def transfer(**updates: Any) -> ImageTransferSettings:
    values = {
        "max_transfer_bytes": 7_500_000,
        "max_edge_px": 16_384,
        "min_edge_px": 512,
        "max_aspect_error": 0.01,
    }
    return ImageTransferSettings.model_validate(values | updates)


def sent_mean(data: bytes) -> float:
    with Image.open(io.BytesIO(data)) as decoded:
        return float(np.asarray(decoded.convert("L")).mean())


def claude_png(data: bytes, size: tuple[int, int], image_id: str = "ref") -> ClaudeImage:
    return ClaudeImage(
        f"REFERENCE:{image_id}",
        image_id,
        "image/png",
        size[0],
        size[1],
        hashlib.sha256(data).hexdigest(),
        data,
    )


def inline(data: bytes, image_id: str, size: tuple[int, int], media: str = "image/png") -> Any:
    return InlineImageAttachment(
        "REF", image_id, hashlib.sha256(data).hexdigest(), media, size[0], size[1], data
    )


def local_config(**updates: Any) -> Any:
    return QwenClientConfig(
        base_url="http://127.0.0.1:8080/v1", expected_model="qwen-local", **updates
    )


# --- B1: no original-byte refusal before the fit ----------------------------------------------


def test_a_lossless_png_over_the_original_budget_is_fitted_and_sent_by_claude(
    tmp_path: Path,
) -> None:
    data = lossless_photo()
    assert len(data) > 16_000_000  # over the profile's original-bytes budget, 6 Mpx
    stage, ledger, factory = client(tmp_path)
    kwargs, receipt = stage.prepare(claude_request(images=(claude_png(data, (3000, 2000)),)))
    block = next(item for item in kwargs["messages"][0]["content"] if item["type"] == "image")
    wire = base64.b64decode(block["source"]["data"])
    assert len(wire) <= 7_500_000
    manifest = receipt["images"][0]
    assert manifest["original_bytes"] == len(data) and manifest["transfer_scaled"] is True
    assert (manifest["original_width"], manifest["original_height"]) == (3000, 2000)
    assert abs((manifest["width"] / manifest["height"]) / (3000 / 2000) - 1) <= 0.01
    assert not factory.calls and ledger.counts()["consumed_or_held"] == 0


def test_a_lossless_png_over_the_original_budget_is_fitted_and_sent_by_the_local_client() -> None:
    data = lossless_photo()
    config = local_config(max_image_bytes=16_777_216, image_transfer=transfer())
    assert len(data) > config.max_image_bytes
    records: list[Any] = []
    messages = _build_inline_messages(
        config, "system", "user", (inline(data, "ref-1", (3000, 2000)),), records
    )
    url = next(
        part["image_url"]["url"] for part in messages[1]["content"] if part["type"] == "image_url"
    )
    wire = base64.b64decode(url.split(",", 1)[1])
    assert len(wire) <= 7_500_000 and wire != data
    (record,) = records
    assert record["original_bytes"] == len(data) and record["transfer_scaled"] is True
    assert record["transfer_bytes"] == len(wire) and record["image_id"] == "ref-1"


# --- A1: a high-bit-depth image is rescaled by value range, never clipped ---------------------


def sixteen_bit(low: int, high: int, size: tuple[int, int] = (300, 200), seed: int = 3) -> bytes:
    values = np.random.default_rng(seed).integers(low, high + 1, size=size[::-1], dtype=np.uint16)
    return png_of(Image.fromarray(values))


@pytest.mark.parametrize(
    ("low", "high", "expected"),
    [(0, 255, 127.5 / 257), (0, 65_535, 127.5), (60_000, 65_535, 62_767.5 / 257)],
)
def test_a_16_bit_image_keeps_its_tone_through_the_local_fit(
    low: int, high: int, expected: float
) -> None:
    data = sixteen_bit(low, high)
    with Image.open(io.BytesIO(data)) as probe:
        assert probe.mode.startswith("I;16")
    sent = fit_encoded_image(data, "image/png", transfer(max_transfer_bytes=8_000, min_edge_px=32))
    assert sent.record.scaled is True and len(sent.data) <= 8_000
    assert abs(sent_mean(sent.data) - expected) <= 3.0


@pytest.mark.parametrize(("low", "high", "expected"), [(0, 255, 127.5 / 257), (0, 65_535, 127.5)])
def test_a_16_bit_image_keeps_its_tone_through_the_claude_fit(
    tmp_path: Path, low: int, high: int, expected: float
) -> None:
    stage, _, _ = client(tmp_path)
    model = load_capabilities(stage._paths, stage.settings)
    data = sixteen_bit(low, high)
    block, _ = _normalise_image(
        claude_png(data, (300, 200)), model, stage.settings.image_transfer, 1
    )
    sent = base64.b64decode(block["source"]["data"])  # type: ignore[index]
    assert abs(sent_mean(sent) - expected) <= 3.0


@pytest.mark.parametrize("mode", ["I", "F"])
def test_a_mode_without_a_nominal_range_is_refused_not_clipped(mode: str) -> None:
    with Image.new(mode, (64, 64), 200) as image, io.BytesIO() as output:
        image.save(output, format="TIFF")
        data = output.getvalue()
    with pytest.raises(ImageTransferError) as caught:
        fit_encoded_image(
            data, "image/png", transfer(max_transfer_bytes=len(data) - 1, min_edge_px=8)
        )
    assert caught.value.code == IMAGE_TRANSFER_UNSUPPORTED_MODE


# --- A2: the original is recorded in the oriented frame, by one function on both routes -------


def oriented_jpeg(orientation: int = 6, size: tuple[int, int] = (400, 200)) -> bytes:
    exif = Image.Exif()
    exif[274] = orientation
    with Image.fromarray(noise_array(*size), "RGB") as image, io.BytesIO() as output:
        image.save(output, format="JPEG", quality=100, exif=exif)
        return output.getvalue()


def test_the_record_binds_the_oriented_original_and_a_derivable_aspect_on_both_routes(
    tmp_path: Path,
) -> None:
    data = oriented_jpeg()
    sent = fit_encoded_image(
        data, "image/jpeg", transfer(max_transfer_bytes=20_000, min_edge_px=16)
    )
    local = sent.record.as_dict()
    assert (local["original_width"], local["original_height"]) == (200, 400)
    assert local["transfer_scaled"] is True
    assert (local["transfer_width"], local["transfer_height"]) == (sent.width, sent.height)
    original_aspect = local["original_width"] / local["original_height"]
    assert abs((sent.width / sent.height) / original_aspect - 1) <= 0.01
    # Pass-through keeps the same displayed frame and is not "scaled".
    kept = fit_encoded_image(data, "image/jpeg", transfer(max_transfer_bytes=10_000_000))
    assert (kept.record.original_width, kept.record.original_height) == (200, 400)
    assert (kept.record.transfer_width, kept.record.transfer_height) == (200, 400)
    assert kept.record.scaled is False

    stage, _, _ = client(
        tmp_path,
        configured=settings(
            image_transfer={
                "max_transfer_bytes": 20_000,
                "max_edge_px": 8000,
                "min_edge_px": 16,
                "max_aspect_error": 0.01,
            }
        ),
    )
    image = ClaudeImage(
        "REFERENCE:ref", "ref", "image/jpeg", 400, 200, hashlib.sha256(data).hexdigest(), data
    )
    _, receipt = stage.prepare(claude_request(images=(image,)))
    (entry,) = transfer_entries(receipt["images"])
    assert (entry["original_width"], entry["original_height"]) == (200, 400)
    assert set(entry) == set(local) | {"image_id"}
    assert entry["transfer_scaled"] is True
    assert abs((entry["transfer_width"] / entry["transfer_height"]) / original_aspect - 1) <= 0.01


# --- B2: a set over the total bound is scaled down as a set, never dropped ---------------------


def noise_png(width: int, height: int, seed: int) -> bytes:
    with Image.fromarray(noise_array(width, height, seed), "RGB") as image:
        return png_of(image)


def test_a_set_over_the_total_bound_is_fitted_jointly_on_the_local_route() -> None:
    sources = [noise_png(500, 400, seed) for seed in range(3)]
    config = local_config(
        max_image_bytes=400_000,
        max_total_image_bytes=600_000,
        image_transfer=transfer(max_transfer_bytes=400_000, min_edge_px=64),
    )
    records: list[Any] = []
    messages = _build_inline_messages(
        config,
        "system",
        "user",
        tuple(inline(data, f"ref-{index}", (500, 400)) for index, data in enumerate(sources)),
        records,
    )
    urls = [p["image_url"]["url"] for p in messages[1]["content"] if p["type"] == "image_url"]
    assert len(urls) == 3 and [r["image_id"] for r in records] == ["ref-0", "ref-1", "ref-2"]
    assert sum(r["transfer_bytes"] for r in records) <= 600_000
    for record in records:
        assert record["transfer_scaled"] is True
        assert abs((record["transfer_width"] / record["transfer_height"]) / (500 / 400) - 1) <= 0.01


def test_a_set_that_cannot_share_the_total_bound_is_refused_with_a_closed_code() -> None:
    sources = [noise_png(500, 400, seed) for seed in range(3)]
    config = local_config(
        max_image_bytes=400_000,
        max_total_image_bytes=400_000,
        image_transfer=transfer(max_transfer_bytes=400_000, min_edge_px=380),
    )
    with pytest.raises(QwenClientError) as caught:
        _build_inline_messages(
            config,
            "system",
            "user",
            tuple(inline(data, f"ref-{index}", (500, 400)) for index, data in enumerate(sources)),
            [],
        )
    assert caught.value.code == IMAGE_TRANSFER_TOTAL_UNFITTABLE
    assert "total transfer bound" in str(caught.value) and "per-image" not in str(caught.value)


def test_a_local_image_over_its_own_bound_names_the_per_image_bound() -> None:
    config = local_config(
        max_image_bytes=400_000,
        max_total_image_bytes=10_000_000,
        image_transfer=transfer(max_transfer_bytes=5_000, min_edge_px=380),
    )
    with pytest.raises(QwenClientError) as caught:
        _build_inline_messages(
            config,
            "system",
            "user",
            (inline(noise_png(500, 400, 0), "ref-0", (500, 400)),),
            [],
        )
    assert caught.value.code == IMAGE_TRANSFER_UNFITTABLE
    assert "per-image transfer bound" in str(caught.value) and "total" not in str(caught.value)


def claude_transfer_settings(total: int, floor: int, per_image: int = 400_000) -> Any:
    return settings(
        max_total_image_bytes=total,
        image_transfer={
            "max_transfer_bytes": per_image,
            "max_edge_px": 8000,
            "min_edge_px": floor,
            "max_aspect_error": 0.01,
        },
    )


def test_a_set_over_the_total_bound_is_fitted_jointly_on_the_claude_route(tmp_path: Path) -> None:
    stage, _, _ = client(tmp_path, configured=claude_transfer_settings(600_000, 64))
    images = tuple(
        claude_png(noise_png(500, 400, seed), (500, 400), f"ref-{seed}") for seed in range(3)
    )
    kwargs, receipt = stage.prepare(claude_request(images=images))
    blocks = [item for item in kwargs["messages"][0]["content"] if item["type"] == "image"]
    assert len(blocks) == 3 and [m["image_id"] for m in receipt["images"]] == [
        "ref-0",
        "ref-1",
        "ref-2",
    ]
    assert sum(m["bytes"] for m in receipt["images"]) <= 600_000
    assert all(m["transfer_scaled"] for m in receipt["images"])


def test_a_claude_set_that_cannot_share_the_total_bound_is_refused_with_a_closed_code(
    tmp_path: Path,
) -> None:
    stage, _, factory = client(tmp_path, configured=claude_transfer_settings(400_000, 380))
    images = tuple(
        claude_png(noise_png(500, 400, seed), (500, 400), f"ref-{seed}") for seed in range(3)
    )
    with pytest.raises(ClaudeImageTransferError) as caught:
        stage.prepare(claude_request(images=images))
    assert caught.value.code == IMAGE_TRANSFER_TOTAL_UNFITTABLE
    assert "total transfer bound" in str(caught.value) and "per-image" not in str(caught.value)
    assert not factory.calls


def test_a_claude_image_over_its_own_bound_names_the_per_image_bound(tmp_path: Path) -> None:
    # One image, a roomy total: only the per-image bound (floor 380, 5 kB) can be the cause.
    configured = claude_transfer_settings(10_000_000, 380, per_image=5_000)
    stage, _, factory = client(tmp_path, configured=configured)
    image = claude_png(noise_png(500, 400, 0), (500, 400))
    with pytest.raises(ClaudeImageTransferError) as caught:
        stage.prepare(claude_request(images=(image,)))
    assert caught.value.code == IMAGE_TRANSFER_UNFITTABLE
    assert "per-image transfer bound" in str(caught.value) and "total" not in str(caught.value)
    assert not factory.calls


def test_one_claude_image_within_its_bound_but_over_the_total_names_the_total_bound(
    tmp_path: Path,
) -> None:
    stage, _, factory = client(tmp_path, configured=claude_transfer_settings(5_000, 380))
    image = claude_png(noise_png(500, 400, 0), (500, 400))
    with pytest.raises(ClaudeImageTransferError) as caught:
        stage.prepare(claude_request(images=(image,)))
    assert caught.value.code == IMAGE_TRANSFER_TOTAL_UNFITTABLE
    assert "exceed the total transfer bound" in str(caught.value)
    assert not factory.calls


# --- multi-frame inputs are refused, never cut to the first frame ------------------------------


def animated(format_name: str) -> bytes:
    frames = [Image.fromarray(noise_array(160, 120, seed), "RGB") for seed in range(3)]
    with io.BytesIO() as output:
        frames[0].save(output, format=format_name, save_all=True, append_images=frames[1:])
        return output.getvalue()


@pytest.mark.parametrize("format_name", ["PNG", "WEBP"])
def test_a_multi_frame_image_is_refused_on_both_routes_when_it_would_be_cut(
    tmp_path: Path, format_name: str
) -> None:
    try:
        data = animated(format_name)
    except (OSError, ValueError, KeyError):
        pytest.skip("animated encoder unavailable")
    with Image.open(io.BytesIO(data)) as probe:
        if getattr(probe, "n_frames", 1) < 2:
            pytest.skip("animated encoder produced one frame")
    media = f"image/{format_name.lower()}"
    with pytest.raises(ImageTransferError) as caught:
        fit_encoded_image(data, media, transfer(max_transfer_bytes=len(data) - 1, min_edge_px=8))
    assert caught.value.code == IMAGE_TRANSFER_MULTIFRAME
    # In bound: the bytes go through untouched, so nothing is cut by the fit.
    assert fit_encoded_image(data, media, transfer()).data == data
    stage, _, _ = client(tmp_path)
    model = load_capabilities(stage._paths, stage.settings)
    frames = ClaudeImage(
        "REFERENCE:ref", "ref", media, 160, 120, hashlib.sha256(data).hexdigest(), data
    )
    with pytest.raises(ClaudeImageTransferError) as claude_caught:
        _normalise_image(frames, model, stage.settings.image_transfer, 1)
    assert claude_caught.value.code == IMAGE_TRANSFER_MULTIFRAME


# --- a decompression-bomb header is refused before any decode ----------------------------------


def bomb_png(width: int = 30_000, height: int = 30_000) -> bytes:
    def chunk(kind: bytes, body: bytes) -> bytes:
        return (
            struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
        )

    header = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(b""))
        + chunk(b"IEND", b"")
    )


def test_a_bomb_header_is_refused_and_never_passed_with_a_0x0_record(tmp_path: Path) -> None:
    data = bomb_png()
    assert len(data) < 200
    with pytest.raises(ImageTransferError) as caught:
        fit_encoded_image(data, "image/png", transfer())
    assert caught.value.code == IMAGE_TRANSFER_OVERSIZED
    stage, _, _ = client(tmp_path)
    model = load_capabilities(stage._paths, stage.settings)
    declared = claude_png(data, (100, 100))
    with pytest.raises(ClaudeImageTransferError) as claude_caught:
        _normalise_image(declared, model, stage.settings.image_transfer, 1)
    assert claude_caught.value.code == IMAGE_TRANSFER_OVERSIZED


# --- guarded automatic references are recorded too ---------------------------------------------


def guarded_attachment() -> Any:
    item = automatic_reference()
    carrier = item.image
    descriptor = carrier.descriptor
    return InlineImageAttachment(
        "AUTO",
        "ref-auto",
        descriptor.sha256,
        descriptor.media_type.value,
        descriptor.size.width,
        descriptor.size.height,
        carrier,
    ), descriptor


def test_a_guarded_reference_is_recorded_with_its_stored_size_and_digest() -> None:
    attachment, descriptor = guarded_attachment()
    records: list[Any] = []
    plain = noise_png(500, 400, 1)
    messages = _build_inline_messages(
        local_config(image_transfer=transfer(max_transfer_bytes=400_000, min_edge_px=64)),
        "system",
        "user",
        (attachment, inline(plain, "ref-plain", (500, 400))),
        records,
    )
    assert len([p for p in messages[1]["content"] if p["type"] == "image_url"]) == 2
    guarded, ordinary = records
    assert guarded["image_id"] == "ref-auto"
    assert guarded["original_sha256"] == guarded["transfer_sha256"] == descriptor.sha256
    assert guarded["original_bytes"] == guarded["transfer_bytes"] == descriptor.byte_count
    assert (guarded["transfer_width"], guarded["transfer_height"]) == (
        descriptor.size.width,
        descriptor.size.height,
    )
    assert guarded["transfer_scaled"] is False and ordinary["image_id"] == "ref-plain"


def test_a_guarded_reference_over_the_transfer_bound_is_refused_not_resent() -> None:
    attachment, descriptor = guarded_attachment()
    with pytest.raises(QwenClientError) as caught:
        _build_inline_messages(
            local_config(
                image_transfer=transfer(max_transfer_bytes=descriptor.byte_count - 1, min_edge_px=1)
            ),
            "system",
            "user",
            (attachment,),
            [],
        )
    assert caught.value.code == IMAGE_TRANSFER_UNFITTABLE
    assert "per-image transfer bound" in str(caught.value)


# --- reviewer mutants: every entry binds its own image, alpha survives the re-encode ----------


def test_each_entry_of_a_multi_image_call_binds_its_own_image_id_and_digest() -> None:
    first, second = noise_png(300, 200, 1), noise_png(280, 210, 2)
    records: list[Any] = []
    _build_inline_messages(
        local_config(image_transfer=transfer(max_transfer_bytes=60_000, min_edge_px=32)),
        "system",
        "user",
        (inline(first, "ref-a", (300, 200)), inline(second, "ref-b", (280, 210))),
        records,
    )
    assert [r["image_id"] for r in records] == ["ref-a", "ref-b"]
    assert [r["original_sha256"] for r in records] == [
        hashlib.sha256(first).hexdigest(),
        hashlib.sha256(second).hexdigest(),
    ]
    assert (records[0]["original_width"], records[1]["original_width"]) == (300, 280)


def alpha_png() -> bytes:
    rgba = np.dstack(
        [noise_array(300, 200), np.tile(np.linspace(0, 255, 300, dtype=np.uint8), (200, 1))]
    )
    with Image.fromarray(rgba, "RGBA") as image:
        return png_of(image)


def test_a_re_encode_keeps_the_alpha_channel_on_both_routes(tmp_path: Path) -> None:
    data = alpha_png()
    sent = fit_encoded_image(data, "image/png", transfer(max_transfer_bytes=80_000, min_edge_px=32))
    assert sent.record.scaled is True
    with Image.open(io.BytesIO(sent.data)) as decoded:
        assert decoded.mode == "RGBA"
        alpha = np.asarray(decoded.getchannel("A"))
    assert alpha.min() < 40 and alpha.max() > 215
    stage, _, _ = client(tmp_path)
    model = load_capabilities(stage._paths, stage.settings)
    block, _ = _normalise_image(
        claude_png(data, (300, 200)), model, stage.settings.image_transfer, 1
    )
    sent = base64.b64decode(block["source"]["data"])  # type: ignore[index]
    with Image.open(io.BytesIO(sent)) as decoded:
        assert decoded.mode == "RGBA" and np.asarray(decoded.getchannel("A")).min() < 40


# --- item 10: the Claude route copies the receipt entries into the job record ------------------


@pytest.mark.asyncio
async def test_the_claude_job_record_carries_the_receipt_transfer_entries(tmp_path: Path) -> None:
    original = photo_jpeg()
    reference = jpeg_payload("ref-G3", original)
    fake = SchemaReplyClient()
    stage, _, _ = client(tmp_path, fake=fake)
    log = ImageTransferLog()
    cloud = ClaudeVisualVerifierTransport(stage, allow_cloud=True, transfers=log)
    verifier = VisualVerifier(
        ROOT,
        verifier_settings(
            verifier_provider_id="claude",
            verifier_model_id="claude-haiku-5-5",
            verifier_runtime_revision=CLAUDE_RUNTIME_REVISION,
        ),
        cloud,
    )
    prompt, ledger = tags_ledger()
    request = build_generation_verification_request(
        job_id=JOB_ID,
        candidate=generation_candidate(0, "red"),
        ledger=ledger,
        original_prompt=prompt,
        references=(
            GenerationReferenceItem(
                keyword_id="G3",
                description="a horse",
                image=reference,
                requirement_ids=(ledger.requirements[0].id,),
            ),
        ),
        planner_provider_id="claude",
        planner_model_id="claude-haiku-5-5",
        allow_cloud=True,
    )
    record = VerifierJobRecord(
        "claude", "claude-haiku-5-5", VERIFIER_ROUTE_PRIMARY_CLOUD, transfers=log
    )
    await _CountingVerifier(verifier, record).verify_generation_live(request)

    entries = record.as_record()["image_transfers"]
    mine = [e for e in entries if e["original_sha256"] == reference.descriptor.sha256]
    assert mine and all(e["stage"] == "visual_verification" for e in mine)
    first = mine[0]
    assert first["transfer_scaled"] is True and first["original_bytes"] == len(original)
    assert (first["original_width"], first["original_height"]) == (4096, 2430)
    assert first["call_id"] == request.request_id and first["image_id"] == "ref-G3"
    # The entry binds the exact wire bytes the Claude client sent, by digest, size and geometry.
    wire = max(sent_images(fake), key=len)
    with Image.open(io.BytesIO(wire)) as sent:
        sent_size = sent.size
    assert first["transfer_sha256"] == hashlib.sha256(wire).hexdigest()
    assert first["transfer_bytes"] == len(wire) != first["original_bytes"]
    assert (first["transfer_width"], first["transfer_height"]) == sent_size
    record.release()
    assert log.entries(request.request_id) == []


# --- item 11: a local transfer refusal is an input property and never buys a Claude call -------


def test_a_local_transfer_refusal_leaves_no_claude_reservation(tmp_path: Path) -> None:
    candidate = generation_candidate(0, "red")
    # A Claude reply is scripted, so a wrongly triggered escalation would consume it.
    escalation, store, claude = escalation_for(tmp_path, claude_reply(request_for(candidate)))
    refusal = QwenClientError(IMAGE_TRANSFER_UNFITTABLE, "Image cannot be fitted.")
    result = accept([candidate], ScriptedTransport(error=refusal), escalation)
    verdict = result.ranked[0]
    assert verdict.status is not FinalResultStatus.PASSED_AUTOMATED_CHECKS
    assert not claude.calls
    assert store.escalation_counts(JOB_ID)["successful_24h"] == 0
    assert store.counts()["consumed_or_held"] == 0
    assert outcomes(store) == []


def test_every_closed_transfer_code_is_listed() -> None:
    assert {
        "image_transfer_unfittable",
        "image_transfer_undecodable",
        "image_transfer_multiframe",
        "image_transfer_unsupported_mode",
        "image_transfer_oversized",
        "image_transfer_total_unfittable",
    } == IMAGE_TRANSFER_CODES


# --- round 2: guarded bytes in the joint share, the guarded boundary, the read guards ----------


def test_guarded_bytes_take_room_from_the_total_before_the_plain_images_are_sent() -> None:
    attachment, descriptor = guarded_attachment()
    plain = noise_png(300, 200, 1)
    fitting = transfer(max_transfer_bytes=60_000, min_edge_px=32)
    alone = len(fit_encoded_image(plain, "image/png", fitting).data)
    # The plain image alone fits the total; together with the guarded bytes the set is 1 B over.
    config = local_config(
        max_image_bytes=alone,
        max_total_image_bytes=alone + descriptor.byte_count - 1,
        image_transfer=fitting,
    )
    records: list[Any] = []
    _build_inline_messages(
        config, "system", "user", (attachment, inline(plain, "ref-plain", (300, 200))), records
    )
    guarded, ordinary = records
    assert guarded["transfer_bytes"] == descriptor.byte_count
    assert guarded["transfer_bytes"] + ordinary["transfer_bytes"] <= config.max_total_image_bytes
    assert ordinary["transfer_bytes"] < alone and ordinary["transfer_scaled"] is True


def test_a_guarded_reference_at_the_transfer_bound_is_accepted_and_one_over_is_refused() -> None:
    attachment, descriptor = guarded_attachment()
    edge = max(descriptor.size.width, descriptor.size.height)

    def send(**updates: Any) -> list[Any]:
        values = {"max_transfer_bytes": descriptor.byte_count, "max_edge_px": edge} | updates
        records: list[Any] = []
        _build_inline_messages(
            local_config(image_transfer=transfer(min_edge_px=1, **values)),
            "system",
            "user",
            (attachment,),
            records,
        )
        return records

    (record,) = send()  # Exactly at both bounds: accepted.
    assert record["transfer_bytes"] == descriptor.byte_count
    for over in ({"max_transfer_bytes": descriptor.byte_count - 1}, {"max_edge_px": edge - 1}):
        with pytest.raises(QwenClientError) as caught:
            send(**over)
        assert caught.value.code == IMAGE_TRANSFER_UNFITTABLE


def test_the_local_read_guard_accepts_its_bound_and_refuses_one_byte_over(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = noise_png(60, 40, 1)
    path = tmp_path / "runs" / "run-1" / "source.png"
    path.parent.mkdir(parents=True)
    path.write_bytes(data)
    manifest = ImageManifestEntry(
        label="SOURCE",
        image_id="source-1",
        sha256=hashlib.sha256(data).hexdigest(),
        width=60,
        height=40,
    )
    reader = QwenClient(project_root=tmp_path, config=local_config(), transport=FakeTransport([]))
    attachment = LocalImageAttachment(manifest=manifest, path=path)
    monkeypatch.setattr(qwen_module, "MAX_SOURCE_READ_BYTES", len(data))
    assert reader._read_image(attachment)[0] == data
    monkeypatch.setattr(qwen_module, "MAX_SOURCE_READ_BYTES", len(data) - 1)
    with pytest.raises(QwenClientError) as caught:
        reader._read_image(attachment)
    assert caught.value.code == "image_budget_exceeded"


def test_the_audit_read_guard_accepts_its_bound_and_refuses_one_byte_over(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = noise_png(60, 40, 1)
    path = tmp_path / "runs" / "run-1" / "source.png"
    path.parent.mkdir(parents=True)
    path.write_bytes(data)
    manifest = ImageManifestEntry(
        label="SOURCE",
        image_id="source-1",
        sha256=hashlib.sha256(data).hexdigest(),
        width=60,
        height=40,
    )
    stage = SimpleNamespace(settings=SimpleNamespace(model_id="claude-haiku-5-5"))
    client = ClaudeAuditClient(claude_paths(tmp_path), stage)  # type: ignore[arg-type]
    attachment = LocalImageAttachment(manifest=manifest, path=path)
    monkeypatch.setattr(audit_module, "MAX_SOURCE_READ_BYTES", len(data))
    (image,) = client._load_images((attachment,))
    assert image.data == data
    monkeypatch.setattr(audit_module, "MAX_SOURCE_READ_BYTES", len(data) - 1)
    with pytest.raises(QwenClientError) as refused:
        client._load_images((attachment,))
    assert refused.value.code == "audit_image_unreadable"


# --- round 2: the value transform is a named field of the entry -------------------------------


def test_the_16_bit_rescale_is_a_named_field_of_the_entry_on_both_routes(tmp_path: Path) -> None:
    sixteen = sixteen_bit(0, 65_535)
    eight = noise_png(300, 200, 1)
    fitting = transfer(max_transfer_bytes=8_000, min_edge_px=32)
    assert fit_encoded_image(sixteen, "image/png", fitting).record.tone_transform == (
        "rescale_16_to_8"
    )
    assert fit_encoded_image(eight, "image/png", fitting).record.tone_transform == "none"
    # In bound the bytes pass through untouched, so no value transform happened.
    kept = fit_encoded_image(sixteen, "image/png", transfer(max_transfer_bytes=1_000_000))
    assert kept.data == sixteen and kept.record.tone_transform == "none"

    stage, _, _ = client(tmp_path)
    model = load_capabilities(stage._paths, stage.settings)
    for source, expected in ((sixteen, "rescale_16_to_8"), (eight, "none")):
        _, manifest = _normalise_image(
            claude_png(source, (300, 200)), model, stage.settings.image_transfer, 1
        )
        assert manifest["tone_transform"] == expected
        assert transfer_entries([manifest])[0]["tone_transform"] == expected


def test_the_scale_of_an_unread_record_is_one_not_a_division_by_zero() -> None:
    opaque = fit_encoded_image(b"\x89PNG\r\n\x1a\nnot-an-image", "image/png", transfer()).record
    assert (opaque.original_width, opaque.original_height) == (0, 0)
    assert opaque.scale == 1.0 and opaque.scaled is False
