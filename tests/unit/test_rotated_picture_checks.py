"""Rotated photos in the cloud picture checks (decisions 1215, 1221).

Labelled doubles only: no socket, no key, no model. Every lane must show the model the displayed
picture, record the original and the sent bytes, and keep consent on the original bytes. The audit
cases are in ``test_openai_added_object_audit.py``.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import struct
import zlib
from pathlib import Path
from typing import Any, cast

import numpy as np
import pytest
from PIL import Image

from image_correction.claude_call_ledger import ClaudeLedgerError
from image_correction.claude_capabilities import ClaudeSetupError
from image_correction.claude_client import ClaudeImage
from image_correction.claude_settings import CLAUDE_RUNTIME_REVISION
from image_correction.claude_visual_transport import ClaudeVisualVerifierTransport
from image_correction.contracts import ImageSize
from image_correction.editor_contracts import (
    ImageDescriptor,
    ImageMediaType,
    ImagePayload,
    ImageRole,
)
from image_correction.image_transfer import ImageTransferLog, fit_encoded_image
from image_correction.openai_vlm_provider import transfer_receipt
from image_correction.visual_verifier import (
    VerificationReference,
    VisualVerificationRequest,
    VisualVerifier,
    VisualVerifierError,
    VisualVerifierSettings,
    observation_prompt,
)
from image_correction.vlm_providers import ProviderImage
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.claude_fixtures import (
    FakeClient,
    client,
    message,
    reserve_evaluation,
    settings,
)
from tests.unit.claude_fixtures import request as stage_request
from tests.unit.cmyk_jpegs import BROKEN_PROFILES, cmyk_jpeg
from tests.unit.gemini_edit_rig import make_edit_rig
from tests.unit.test_gemini_edit_verifier import (
    edit_request,
    gemini_settings,
    reply_text,
    verifier_for,
)
from tests.unit.test_gemini_vlm_provider import IMAGES, SpyLoader, response
from tests.unit.test_openai_visual_verifier import (  # noqa: F401  (credential_double is a fixture)
    EDIT,
    _content,
    _edit_verifier,
    _ledger,
    _sample,
    credential_double,
    raw_profile,
    requests,
    resolved_profile,
)
from tests.unit.test_openai_vlm import mock_sdk
from tests.unit.test_visual_verifier import valid_output, verification_request

pytestmark = pytest.mark.usefixtures("no_network")
ROOT = Path(__file__).parents[2]
# Test-only geometry: unequal sides show an axis swap, one corner marks the turn.
STORED, MARK = (48, 32), (16, 16)
# Light colours: each role has its own bytes and its corner still reads as light.
TINT = {
    ImageRole.SOURCE: (255, 255, 255),
    ImageRole.CANDIDATE: (255, 255, 0),
    ImageRole.REFERENCE: (0, 255, 255),
}
# The displayed corner (right, bottom) of the stored top-left corner, from the EXIF definition.
CORNER = {
    1: (False, False),
    2: (True, False),
    3: (True, True),
    4: (False, True),
    5: (False, False),
    6: (True, False),
    7: (True, True),
    8: (False, True),
}


def displayed_size(orientation: int) -> tuple[int, int]:
    return STORED[::-1] if orientation in {5, 6, 7, 8} else STORED


def photo(
    orientation: int, *, mode: str = "RGB", tint: str | int | tuple[int, int, int] = "white"
) -> bytes:
    """A black PNG with a light stored top-left corner and an EXIF orientation tag."""

    exif = Image.Exif()
    exif[274] = orientation
    with Image.new(mode, STORED) as picture, io.BytesIO() as output:
        picture.paste(tint, (0, 0, *MARK))
        picture.save(output, format="PNG", exif=exif)
        return output.getvalue()


def payload(
    role: ImageRole, orientation: int, *, size: tuple[int, int] | None = None
) -> ImagePayload:
    data = photo(orientation, tint=TINT[role])
    width, height = size or displayed_size(orientation)
    return ImagePayload(
        descriptor=ImageDescriptor(
            image_id=f"{role.value}-image",
            role=role,
            sha256=hashlib.sha256(data).hexdigest(),
            media_type=ImageMediaType.PNG,
            size=ImageSize(width=width, height=height),
            byte_count=len(data),
        ),
        data=data,
    )


def reference(request: VisualVerificationRequest, orientation: int) -> VerificationReference:
    return VerificationReference(
        reference_id="reference-1",
        image=payload(ImageRole.REFERENCE, orientation),
        role_description="the emblem to copy",
        requirement_ids=(request.requirements[0].requirement_id,),
    )


def assert_upright(sent: bytes, orientation: int) -> None:
    with Image.open(io.BytesIO(sent)) as opened:
        assert opened.size == displayed_size(orientation)
        assert opened.getexif().get(274, 1) == 1
        grey = opened.convert("L")
    lit = {
        (right, bottom)
        for right in (False, True)
        for bottom in (False, True)
        if grey.getpixel((grey.width - 3 if right else 2, grey.height - 3 if bottom else 2))
    }
    assert lit == {CORNER[orientation]}


def assert_recorded(
    record: Any, original: bytes, sent: bytes, orientation: int, *, derived: bool = False
) -> None:
    """The record of a call proves both the stored original and the bytes that were sent."""

    assert record["original_sha256"] == hashlib.sha256(original).hexdigest()
    assert record["transfer_sha256"] == hashlib.sha256(sent).hexdigest()
    differs = record["transfer_sha256"] != record["original_sha256"]
    assert differs == (derived or orientation != 1)
    size = displayed_size(orientation)
    assert (record["original_width"], record["original_height"]) == size
    assert (record["transfer_width"], record["transfer_height"]) == size


def claude_verifier(tmp_path: Path) -> tuple[VisualVerifier, Any, Any, Any]:
    """The verifier with its transport, client double, ledger and client factory."""

    fake = FakeClient(message(json.dumps(valid_output())))
    stage, ledger, factory = client(tmp_path, fake=fake)
    transport = ClaudeVisualVerifierTransport(stage, allow_cloud=True, transfers=ImageTransferLog())
    verifier = VisualVerifier(
        ROOT,
        VisualVerifierSettings(
            timeout_seconds=90.0,
            independence_scope="trust_all",
            verifier_provider_id="claude",
            verifier_model_id="claude-haiku-5-5",
            verifier_runtime_revision=CLAUDE_RUNTIME_REVISION,
            protocol="full_payload_v06",
            max_response_bytes=1_048_576,
            max_prompt_bytes=294_912,
            max_images=66,
        ),
        transport,
    )
    return verifier, fake, ledger, factory


def wire_images(kwargs: dict[str, Any]) -> list[bytes]:
    return [
        base64.b64decode(block["source"]["data"])
        for block in kwargs["messages"][0]["content"]
        if block["type"] == "image"
    ]


# --- Claude ---


@pytest.mark.asyncio
@pytest.mark.parametrize("orientation", range(1, 9))
async def test_claude_judges_every_rotated_picture_upright(
    tmp_path: Path, orientation: int
) -> None:
    verifier, fake, ledger, _ = claude_verifier(tmp_path)
    request = verification_request()
    request = request.model_copy(
        update={
            "allow_cloud": True,
            "source": payload(ImageRole.SOURCE, orientation),
            "candidate": payload(ImageRole.CANDIDATE, orientation),
            "references": (
                request.references[0].model_copy(
                    update={"image": payload(ImageRole.REFERENCE, orientation)}
                ),
            ),
        }
    )
    report = await verifier.verify_live(request)
    assert report.provenance.source_sha256 == request.source.descriptor.sha256
    assert ledger.counts()["successful"] == 1
    (kwargs,) = fake.calls
    sent = wire_images(kwargs)
    assert len(sent) == 3
    originals = (request.source, request.candidate, request.references[0].image)
    records = verifier._transport._transfers.entries(request.request_id)
    for record, image, item in zip(records, originals, sent, strict=True):
        assert_upright(item, orientation)
        assert isinstance(image, ImagePayload)
        # Claude always sends its own PNG derivative, so its two hashes differ at every value.
        assert_recorded(record, image.data, item, orientation, derived=True)
    # The prompt names the displayed size, so a box in the answer needs no later turn.
    width, height = displayed_size(orientation)
    text = "".join(b["text"] for b in kwargs["messages"][0]["content"] if b["type"] == "text")
    assert f'"dimensions":{{"height":{height},"width":{width}}}' in text


@pytest.mark.parametrize("role", ["audit", "verification"])
@pytest.mark.parametrize("orientation", [5, 6, 7, 8])
def test_a_claude_spatial_picture_must_declare_its_displayed_size(
    tmp_path: Path, role: str, orientation: int
) -> None:
    stage, _, _ = client(tmp_path)
    data = photo(orientation)
    stored = ClaudeImage("SOURCE", "source", "image/png", *STORED, _sha(data), data)
    with pytest.raises(ClaudeSetupError, match="geometry"):
        stage.prepare(stage_request(role=role, images=(stored,)))


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def exact(orientation: int, **options: Any) -> ClaudeImage:
    data = photo(orientation, **options)
    return ClaudeImage(
        "CANDIDATE", "candidate", "image/png", *displayed_size(orientation), _sha(data), data
    )


@pytest.mark.parametrize("orientation", range(1, 9))
def test_the_exact_proof_is_versioned_for_an_orientation_only_derivative(
    tmp_path: Path, orientation: int
) -> None:
    stage, _, _ = client(tmp_path)
    supplied = exact(orientation)
    request = stage_request(role="verification", images=(supplied,))
    kwargs, receipt = stage.prepare(request, exact_images=True)
    (sent,) = wire_images(kwargs)
    (proof,) = cast(list[dict[str, Any]], receipt["images"])
    if orientation != 1:
        assert_upright(sent, orientation)
    assert proof["original_sha256"] == supplied.sha256
    assert proof["transfer_sha256"] == _sha(sent)
    assert proof["bytes"] == len(sent) and proof["original_bytes"] == len(supplied.data)
    if orientation == 1:
        assert sent == supplied.data
        assert proof["normalization_revision"] == "named-edit-exact-v1"
        assert "exif_orientation" not in proof
    else:
        assert proof["normalization_revision"] == "named-edit-upright-v1"
        assert proof["exif_orientation"] == orientation
        assert proof["transfer_scaled"] is False
    # The same stored original gives the same request again, so a replay can compare both hashes.
    assert stage.prepare(request, exact_images=True) == (kwargs, receipt)


@pytest.mark.parametrize(
    ("mode", "tint"), [("RGBA", "white"), ("L", "white"), ("P", 1), ("I;16", 65_535)]
)
def test_the_exact_derivative_changes_no_sample(tmp_path: Path, mode: str, tint: str | int) -> None:
    stage, _, _ = client(tmp_path)
    supplied = exact(3, mode=mode, tint=tint)
    request = stage_request(role="verification", images=(supplied,))
    (sent,) = wire_images(stage.prepare(request, exact_images=True)[0])
    with (
        Image.open(io.BytesIO(sent)) as upright,
        Image.open(io.BytesIO(supplied.data)) as stored,
    ):
        assert upright.mode == stored.mode
        assert upright.tobytes() == stored.transpose(Image.Transpose.ROTATE_180).tobytes()


def test_the_exact_derivative_is_bounded_by_its_own_bytes(tmp_path: Path) -> None:
    """A small rotated JPEG can grow as a PNG: the profile bounds apply to what is sent."""

    exif = Image.Exif()
    exif[274] = 3
    with Image.effect_noise((64, 64), 90) as noise, io.BytesIO() as output:
        noise.save(output, format="JPEG", quality=20, exif=exif)
        data = output.getvalue()
    supplied = ClaudeImage("CANDIDATE", "candidate", "image/jpeg", 64, 64, _sha(data), data)
    request = stage_request(role="verification", images=(supplied,))
    _, receipt = client(tmp_path / "default")[0].prepare(request, exact_images=True)
    grown = cast(list[dict[str, Any]], receipt["images"])[0]["bytes"]
    assert grown > len(data) + 1
    image_bound = settings().image_transfer.model_copy(update={"max_transfer_bytes": grown - 1})
    for name, change, refusal in (
        ("image", {"image_transfer": image_bound.model_dump()}, "its transfer bounds"),
        ("total", {"max_total_image_bytes": grown - 1}, "the transfer byte budget"),
    ):
        stage, _, _ = client(tmp_path / name, configured=settings(**change))
        with pytest.raises(ClaudeSetupError, match=refusal):
            stage.prepare(request, exact_images=True)


def chunk(kind: bytes, body: bytes) -> bytes:
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))


def png_file(
    pixels: bytes, *, orientations: tuple[int, ...], colour: int = 2, depth: int = 8
) -> bytes:
    """A PNG of ``STORED`` size written by hand: ``pixels`` is the IDAT body as it stands."""

    exifs = []
    for orientation in orientations:
        exif = Image.Exif()
        exif[274] = orientation
        exifs.append(chunk(b"eXIf", exif.tobytes().removeprefix(b"Exif\x00\x00")))
    header = struct.pack(">IIBBBBB", *STORED, depth, colour, 0, 0, 0)
    body = (chunk(b"IHDR", header), *exifs, chunk(b"IDAT", pixels), chunk(b"IEND", b""))
    return b"\x89PNG\r\n\x1a\n" + b"".join(body)


def sixteen_bit_png(samples: Any, colour: int, orientation: int) -> bytes:
    rows = b"".join(b"\x00" + row.astype(">u2").tobytes() for row in samples)
    return png_file(zlib.compress(rows), orientations=(orientation,), colour=colour, depth=16)


def sixteen_bit_samples(data: bytes, channels: int) -> Any:
    """A decoder of its own for the None and Sub filters, so no library narrows a sample."""

    offset, packed = 8, b""
    while offset < len(data):
        length = int.from_bytes(data[offset : offset + 4], "big")
        kind, body = data[offset + 4 : offset + 8], data[offset + 8 : offset + 8 + length]
        offset += 12 + length
        if kind == b"IHDR":
            width, height, depth = struct.unpack(">IIB", body[:9])
        packed += body if kind == b"IDAT" else b""
    assert depth == 16
    raw, step = zlib.decompress(packed), channels * 2
    stride, rows = width * step + 1, []
    for start in range(0, height * stride, stride):
        row = bytearray(raw[start + 1 : start + stride])
        assert raw[start] in {0, 1}
        for index in range(step, len(row) if raw[start] == 1 else 0):
            row[index] = (row[index] + row[index - step]) % 256
        rows.append(np.frombuffer(bytes(row), ">u2").reshape(width, channels))
    return np.stack(rows)


# The displayed array of a stored array, from the EXIF definition.
TURNED: dict[int, Any] = {
    1: lambda a: a,
    2: lambda a: a[:, ::-1],
    3: lambda a: a[::-1, ::-1],
    4: lambda a: a[::-1],
    5: lambda a: a.swapaxes(0, 1),
    6: lambda a: a[::-1].swapaxes(0, 1),
    7: lambda a: a[::-1, ::-1].swapaxes(0, 1),
    8: lambda a: a[:, ::-1].swapaxes(0, 1),
}


@pytest.mark.parametrize(("colour", "channels"), [(2, 3), (4, 2), (6, 4)])
@pytest.mark.parametrize("orientation", range(1, 9))
def test_the_exact_derivative_keeps_both_bytes_of_a_sixteen_bit_colour_sample(
    tmp_path: Path, colour: int, channels: int, orientation: int
) -> None:
    stored = np.random.default_rng(7).integers(0, 65_536, (*STORED[::-1], channels), np.uint16)
    data = sixteen_bit_png(stored, colour, orientation)
    size = displayed_size(orientation)
    supplied = ClaudeImage("CANDIDATE", "candidate", "image/png", *size, _sha(data), data)
    stage, _, _ = client(tmp_path)
    request = stage_request(role="verification", images=(supplied,))
    kwargs, receipt = stage.prepare(request, exact_images=True)
    (sent,) = wire_images(kwargs)
    assert np.array_equal(sixteen_bit_samples(sent, channels), TURNED[orientation](stored))
    (proof,) = cast(list[dict[str, Any]], receipt["images"])
    assert proof["transfer_sha256"] == _sha(sent)
    assert (proof["width"], proof["height"], proof["tone_transform"]) == (*size, "none")
    with Image.open(io.BytesIO(sent)) as opened:
        opened.load()
        assert opened.size == size and opened.getexif().get(274, 1) == 1


def kind_of_photo(kind: str, orientation: int) -> tuple[bytes, str]:
    """The same marked picture as ``photo`` in one container and sample form."""

    if kind == "png16":
        samples = np.zeros((*STORED[::-1], 3), np.uint16)
        samples[: MARK[1], : MARK[0]] = 65_535
        return sixteen_bit_png(samples, 2, orientation), "image/png"
    if kind == "png8":
        return photo(orientation), "image/png"
    exif = Image.Exif()
    exif[274] = orientation
    mode = "CMYK" if kind == "jpeg-cmyk" else "RGB"
    with Image.new("RGB", STORED) as picture, io.BytesIO() as output:
        picture.paste("white", (0, 0, *MARK))
        with picture.convert(mode) as converted:
            if kind == "webp":
                converted.save(output, format="WEBP", lossless=True, exif=exif)
            else:
                converted.save(output, format="JPEG", quality=95, exif=exif)
        return output.getvalue(), "image/webp" if kind == "webp" else "image/jpeg"


@pytest.mark.parametrize("kind", ["jpeg-rgb", "jpeg-cmyk", "png8", "png16", "webp"])
@pytest.mark.parametrize("orientation", range(1, 9))
def test_every_lane_and_form_treats_one_kind_of_picture_the_same(
    tmp_path: Path, kind: str, orientation: int
) -> None:
    """Each cell is upright in every form of its lane. OpenAI and Gemini share a fit."""

    data, media_type = kind_of_photo(kind, orientation)
    size = displayed_size(orientation)
    fitted = fit_encoded_image(data, media_type, settings().image_transfer)
    sent = {"openai and gemini": fitted.data}
    stage, _, _ = client(tmp_path)
    supplied = ClaudeImage("CANDIDATE", "candidate", media_type, *size, _sha(data), data)
    request = stage_request(role="verification", images=(supplied,))
    for form in (False, True):
        (sent[f"claude exact={form}"],) = wire_images(stage.prepare(request, exact_images=form)[0])
    for name, item in sent.items():
        with Image.open(io.BytesIO(item)) as opened:
            assert opened.size == size, name
            assert opened.getexif().get(274, 1) == 1, name
            with opened.convert("L") as grey:
                right, bottom = CORNER[orientation]
                for x, y in ((False, False), (False, True), (True, False), (True, True)):
                    at = (grey.width - 3 if x else 2, grey.height - 3 if y else 2)
                    bright = cast(int, grey.getpixel(at)) > 127
                    assert bright == ((x, y) == (right, bottom)), name


@pytest.mark.parametrize("orientation", [0, 9])
def test_the_exact_proof_refuses_an_invalid_orientation(tmp_path: Path, orientation: int) -> None:
    stage, _, _ = client(tmp_path)
    data = photo(orientation)
    broken = ClaudeImage("CANDIDATE", "candidate", "image/png", *STORED, _sha(data), data)
    request = stage_request(role="verification", images=(broken,))
    with pytest.raises(ClaudeSetupError, match="not a canonical image"):
        stage.prepare(request, exact_images=True)


@pytest.mark.parametrize("forged", ["original_sha256", "transfer_sha256"])
def test_a_recorded_claude_call_is_replayed_only_with_both_hashes(
    tmp_path: Path, forged: str
) -> None:
    stage, ledger, _ = client(tmp_path)
    _, receipt = stage.prepare(stage_request(role="verification", images=(exact(6),)))
    reservation = reserve_evaluation(ledger, "test-call", "verification")
    ledger.dispatch(reservation)
    record = {"images": receipt["images"]}
    ledger.settle(reservation, "succeeded", record)
    ledger.settle(reservation, "succeeded", record)
    (entry,) = cast(list[dict[str, Any]], receipt["images"])
    with pytest.raises(ClaudeLedgerError):
        ledger.settle(reservation, "succeeded", {"images": [entry | {forged: "0" * 64}]})


# --- Gemini ---


@pytest.mark.asyncio
@pytest.mark.parametrize("orientation", range(1, 9))
async def test_gemini_judges_every_rotated_picture_upright(
    project_tmp: Path, orientation: int
) -> None:
    images = {**IMAGES, "max_images_per_call": 3}
    rig = make_edit_rig(project_tmp, response(reply_text()), images=images)
    _, transport = verifier_for(rig, 0)
    verifier = VisualVerifier(ROOT, gemini_settings(max_images=3), transport)
    request = edit_request(0)
    request = request.model_copy(
        update={
            "allow_cloud": True,
            "source": payload(ImageRole.SOURCE, orientation),
            "candidate": payload(ImageRole.CANDIDATE, orientation),
            "references": (reference(request, orientation),),
        }
    )
    try:
        await verifier.verify_live(request)
    finally:
        transport.close()
    (call,) = rig.calls
    parts = call["contents"].parts
    sent = [part.inline_data.data for part in parts if part.inline_data is not None]
    shown_reference = photo(orientation, tint=TINT[ImageRole.REFERENCE])
    originals = [request.source.data, request.candidate.data, shown_reference]
    assert len(sent) == len(originals)
    for item in sent:
        assert_upright(item, orientation)
    evidence = transport.evidence_store.for_request(request.request_id)
    assert evidence is not None
    records = evidence.response.image_transfers
    for record, original, item in zip(records, originals, sent, strict=True):
        assert_recorded(record, original, item, orientation)


# --- OpenAI ---


@pytest.mark.asyncio
@pytest.mark.usefixtures("credential_double")
@pytest.mark.parametrize("orientation", range(1, 9))
async def test_openai_judges_every_rotated_picture_upright_under_the_original_grant(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, orientation: int
) -> None:
    edit, generated = requests()
    edit = edit.model_copy(
        update={
            "source": payload(ImageRole.SOURCE, orientation),
            "candidate": payload(ImageRole.CANDIDATE, orientation),
        }
    )
    resolved = resolved_profile(tmp_path, raw_profile(), edit=edit, generated=generated)
    block = resolved.settings.openai_vlm
    assert block is not None
    # Consent names the original bytes. The sent bytes of a rotated picture are not in the grant.
    grant = block.registered(resolved.project_paths)["edit", _sha(edit.original_prompt.encode())]
    original = ProviderImage("SOURCE", "image/png", edit.source.data)
    assert grant.receipts(EDIT)[0] == transfer_receipt(0, original)
    body = json.dumps(_content(observation_prompt(edit).response_schema))
    posts = mock_sdk(monkeypatch, [_sample(True, body)], chat=True)
    verifier, transport = _edit_verifier(resolved, edit)
    await verifier.verify_live(edit)
    (post,) = posts
    parts = post["messages"][-1]["content"]
    sent = [
        base64.b64decode(part["image_url"]["url"].partition(",")[2])
        for part in parts
        if part["type"] == "image_url"
    ]
    records = transport._transfers.entries(edit.request_id)
    for record, image, item in zip(records, (edit.source, edit.candidate), sent, strict=True):
        assert_upright(item, orientation)
        assert_recorded(record, image.data, item, orientation)


# --- refusals before any spend ---


def unturnable(kind: str) -> tuple[bytes, str]:
    """A picture of ``STORED`` size that needs a turn no lane can make, and its media type."""

    if kind in BROKEN_PROFILES:  # Its colours are unknown, so its RGB form would be a guess.
        return cmyk_jpeg(kind, 6), "image/jpeg"
    if kind == "broken-pixels":  # Valid chunks and checksums around pixel data no decoder reads.
        return png_file(b"not-deflate", orientations=(6,)), "image/png"
    if kind in {"same-exif-twice", "conflicting-exif"}:
        rows = zlib.compress((b"\x00" + bytes(STORED[0] * 3)) * STORED[1])
        orientations = (6, 6) if kind == "same-exif-twice" else (6, 8)
        return png_file(rows, orientations=orientations), "image/png"
    exif = Image.Exif()
    exif[274] = 6
    with Image.effect_noise(STORED, 90) as noise, io.BytesIO() as output:
        noise.save(output, format="JPEG", quality=95, exif=exif)
        data = output.getvalue()
    if kind == "truncated-jpeg":
        return data[: len(data) * 2 // 3], "image/jpeg"
    assert kind == "jpeg-conflicting-exif"
    exif[274] = 8
    second = exif.tobytes()
    return data[:2] + b"\xff\xe1" + struct.pack(">H", len(second) + 2) + second + data[
        2:
    ], "image/jpeg"


UNTURNABLE = (
    "broken-pixels",
    "truncated-jpeg",
    "same-exif-twice",
    "conflicting-exif",
    "jpeg-conflicting-exif",
    *BROKEN_PROFILES,
)


@pytest.mark.asyncio
@pytest.mark.usefixtures("credential_double")
@pytest.mark.parametrize("lane", ["claude", "gemini", "openai"])
@pytest.mark.parametrize("kind", UNTURNABLE)
async def test_a_picture_that_cannot_be_turned_is_refused_before_key_and_spend(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, lane: str, kind: str
) -> None:
    data, media_type = unturnable(kind)
    width, height = displayed_size(6)
    source = ImagePayload(
        descriptor=ImageDescriptor(
            image_id="source-image",
            role=ImageRole.SOURCE,
            sha256=_sha(data),
            media_type=ImageMediaType(media_type),
            size=ImageSize(width=width, height=height),
            byte_count=len(data),
        ),
        data=data,
    )
    change = {"allow_cloud": True, "source": source}
    if lane == "claude":
        verifier, _, ledger, factory = claude_verifier(project_tmp)
        with pytest.raises(VisualVerifierError):
            await verifier.verify_live(verification_request().model_copy(update=change))
        assert not factory.calls and ledger.counts()["consumed_or_held"] == 0
    elif lane == "gemini":
        rig = make_edit_rig(project_tmp, response(reply_text()))
        verifier, transport = verifier_for(rig, 0)
        with pytest.raises(VisualVerifierError):
            await verifier.verify_live(edit_request(0).model_copy(update=change))
        transport.close()
        assert SpyLoader.reads == rig.builds == rig.calls == rig.rows() == []
    else:
        edit, generated = requests()
        # The job grant names these very bytes, so only the turn can refuse them.
        edit = edit.model_copy(update=change)
        raw = raw_profile()
        # The profile of these tests admits PNG originals only: a JPEG must not fail for its type.
        raw["openai_vlm"]["capability"]["vision"]["mime_types"] = ["image/png", "image/jpeg"]
        resolved = resolved_profile(project_tmp, raw, edit=edit, generated=generated)
        posts = mock_sdk(monkeypatch, [], chat=True)
        before = _ledger(resolved, EDIT, "edit").capacity()
        with pytest.raises(VisualVerifierError):
            await _edit_verifier(resolved, edit)[0].verify_live(edit)
        assert posts == [] and _ledger(resolved, EDIT, "edit").capacity() == before


@pytest.mark.asyncio
@pytest.mark.usefixtures("credential_double")
@pytest.mark.parametrize("lane", ["claude", "gemini", "openai"])
@pytest.mark.parametrize(
    ("orientation", "size", "code"),
    [
        (0, STORED, "invalid"),
        (9, STORED, "invalid"),
        (6, STORED, "visual_image_manifest_mismatch"),
        (3, STORED[::-1], "visual_image_manifest_mismatch"),
    ],
)
async def test_invalid_orientation_and_wrong_geometry_are_refused_before_spend(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    lane: str,
    orientation: int,
    size: tuple[int, int],
    code: str,
) -> None:
    source = payload(ImageRole.SOURCE, orientation, size=size)
    if code == "invalid":
        code = (
            "visual_image_header_invalid" if lane == "openai" else f"{lane}_spatial_image_invalid"
        )

    async def refused(verifier: VisualVerifier, request: VisualVerificationRequest) -> None:
        with pytest.raises(VisualVerifierError) as refusal:
            await verifier.verify_live(request.model_copy(update={"source": source}))
        assert refusal.value.code == code

    if lane == "claude":
        verifier, _, ledger, factory = claude_verifier(project_tmp)
        await refused(verifier, verification_request().model_copy(update={"allow_cloud": True}))
        assert not factory.calls and ledger.counts()["consumed_or_held"] == 0
    elif lane == "gemini":
        rig = make_edit_rig(project_tmp, response(reply_text()))
        verifier, transport = verifier_for(rig, 0)
        await refused(verifier, edit_request(0).model_copy(update={"allow_cloud": True}))
        transport.close()
        assert SpyLoader.reads == rig.builds == rig.calls == rig.rows() == []
    else:
        edit, generated = requests()
        resolved = resolved_profile(project_tmp, raw_profile(), edit=edit, generated=generated)
        posts = mock_sdk(monkeypatch, [], chat=True)
        before = _ledger(resolved, EDIT, "edit").capacity()
        await refused(_edit_verifier(resolved, edit)[0], edit)
        assert posts == [] and _ledger(resolved, EDIT, "edit").capacity() == before
