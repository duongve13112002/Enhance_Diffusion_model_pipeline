"""What every VLM lane does with a picture and with a stopped reply (R-200, R-267, decision 1210).

The provider replies are labelled doubles of the HTTP transport. Nothing here is live evidence.
"""

from __future__ import annotations

import asyncio
import base64
import copy
import hashlib
import io
import random
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from PIL import Image
from pydantic import ValidationError

from image_correction.claude_reference_verifier import _LEDGER_CODES as CLAUDE_LEDGER_CODES
from image_correction.claude_reference_verifier import _OUTCOME_CODES as CLAUDE_OUTCOME_CODES
from image_correction.image_transfer import ImageTransferSettings, fit_encoded_image
from image_correction.openai_reference_verifier import _BUDGET_CODES, _OUTCOME_CODES
from image_correction.openai_vlm_media import fit_vision_images, transfer_receipt
from image_correction.openai_vlm_provider import wire_input
from image_correction.openai_vlm_settings import (
    CallAdmission,
    JobGrant,
    OpenAIVlmSettings,
    RoleTransfer,
    Vision,
)
from image_correction.requirement_ledger import PlannerAttemptOutcome, PlannerEscalationFailureCode
from image_correction.requirement_planner import PlannerProviderError
from image_correction.route_a_reply_capture import ReplyCapture
from image_correction.vlm_providers import ProviderImage, ProviderRequest
from tests.unit.test_openai_vlm import EXAMPLE, ORIGINAL, OTHER, ask, build_provider, mock_sdk

TRANSFER = {
    "max_transfer_bytes": 2_000_000,
    "max_edge_px": 2048,
    "min_edge_px": 16,
    "max_aspect_error": 0.02,
}
VISION = OTHER["capability.vision"] | {
    "max_image_bytes": 2_000_000,
    "max_total_bytes": 4_000_000,
    "max_patches": 4096,
    "image_transfer": TRANSFER,
}


def picture(width: int, height: int, *, noise: int | None = None) -> bytes:
    if noise is None:
        image = Image.new("RGB", (width, height), (10, 120, 200))
    else:
        data = random.Random(noise).randbytes(width * height * 3)
        image = Image.frombytes("RGB", (width, height), data)
    with io.BytesIO() as output:
        image.save(output, format="PNG")
        return output.getvalue()


def size_of(data: bytes) -> tuple[int, int]:
    with Image.open(io.BytesIO(data)) as opened:
        opened.load()
        return opened.size


def block(api: str = "responses", **vision: Any) -> OpenAIVlmSettings:
    raw = copy.deepcopy(EXAMPLE["openai_vlm"])
    raw["wire_api"] = api
    raw["capability"]["vision"] = copy.deepcopy(VISION) | vision
    raw["capability"]["max_input_tokens"] = 800_000
    raw["max_request_bytes"] = 8_000_000
    raw["window"]["role_limits"]["edit_verifier"] = 1
    raw["edit_verifier"] = {"reference_media": "source_candidate_only"}
    return OpenAIVlmSettings.model_validate(raw)


def shown(originals: tuple[bytes, ...]) -> tuple[ProviderImage, ...]:
    source, candidate = originals
    return (
        ProviderImage("SOURCE", "image/png", source),
        ProviderImage("CANDIDATE", "image/png", candidate),
    )


def send(
    originals: tuple[bytes, ...], configured: OpenAIVlmSettings, *, granted: Any = None
) -> tuple[list[bytes], list[dict[str, Any]]]:
    """The decoded wire pictures and their records for one edit check of ``originals``."""

    images = shown(originals)
    named = images if granted is None else granted
    receipts = tuple(transfer_receipt(index, image) for index, image in enumerate(named))
    records: list[dict[str, Any]] = []
    content = wire_input(
        ProviderRequest("offline", "r1", "sys", "user", {}, images=images),
        configured,
        CallAdmission(
            role="edit_verifier", mode="edit", original_sha256=ORIGINAL, source_receipts=receipts
        ),
        JobGrant(
            mode="edit",
            original_sha256=ORIGINAL,
            roles=("edit_verifier",),
            transfers=(RoleTransfer(role="edit_verifier", receipts=receipts),),
            parent=None,
        ),
        records=records,
    )
    assert isinstance(content, list)
    chat = configured.wire_api == "chat_completions"
    parts = content if chat else content[0]["content"]
    urls = [
        part["image_url"]["url"] if chat else part["image_url"]
        for part in parts
        if "image_url" in part
    ]
    return [base64.b64decode(url.partition(",")[2]) for url in urls], records


@pytest.mark.parametrize("api", ["responses", "chat_completions"])
@pytest.mark.parametrize(("edge", "size"), [(1024, (1024, 512)), (300, (300, 150))])
def test_openai_scales_a_large_picture_to_the_profile_bound(
    api: str, edge: int, size: tuple[int, int]
) -> None:
    originals = (picture(4096, 2048), picture(64, 32))
    sent, records = send(originals, block(api, image_transfer=TRANSFER | {"max_edge_px": edge}))
    assert size_of(sent[0]) == size
    # A picture inside the bound keeps its bytes.
    assert sent[1] == originals[1]
    for original, wire, record in zip(originals, sent, records, strict=True):
        assert record["original_sha256"] == hashlib.sha256(original).hexdigest()
        assert record["transfer_sha256"] == hashlib.sha256(wire).hexdigest()
    assert [record["transfer_scaled"] for record in records] == [True, False]


def test_openai_fits_the_patch_limit_with_the_largest_scale() -> None:
    sent, _ = send((picture(2048, 2048), picture(32, 32)), block(max_patches=100))
    assert size_of(sent[0]) == (320, 320)  # 10 by 10 patches of 32 pixels


def test_openai_fits_the_set_under_its_total_and_drops_no_picture() -> None:
    originals = (picture(300, 300, noise=1), picture(300, 300, noise=2))
    total = sum(map(len, originals)) // 2
    sent, records = send(
        originals,
        block(
            max_image_bytes=total,
            max_total_bytes=total,
            image_transfer=TRANSFER | {"max_transfer_bytes": total},
        ),
    )
    assert len(sent) == 2 and sum(map(len, sent)) <= total
    assert all(record["transfer_scaled"] for record in records)


def test_openai_refuses_what_cannot_be_fitted_and_never_sends_a_changed_original() -> None:
    originals = (picture(4096, 2048), picture(64, 32))
    with pytest.raises(ValueError, match="cannot be fitted"):
        send(originals, block(image_transfer=TRANSFER | {"min_edge_px": 2000}, max_patches=16))
    # The grant names the original. Its scaled copy is another picture.
    scaled, _ = send(originals, block(image_transfer=TRANSFER | {"max_edge_px": 512}))
    with pytest.raises(ValueError, match="transfer identity refused"):
        send(originals, block(), granted=shown(tuple(scaled)))


@pytest.mark.parametrize(
    "vision",
    [
        {"image_transfer": {key: TRANSFER[key] for key in TRANSFER if key != "min_edge_px"}},
        {"image_transfer": TRANSFER | {"max_transfer_bytes": 2_000_001}},
        {"mime_types": ["image/jpeg"]},
    ],
    ids=["missing-key", "above-the-image-bound", "no-png"],
)
def test_openai_refuses_an_incomplete_or_contradicting_transfer_block(
    vision: dict[str, Any],
) -> None:
    block()
    with pytest.raises(ValidationError):
        block(**vision)


@settings(max_examples=40, deadline=None)
@given(
    width=st.integers(1, 700),
    height=st.integers(1, 700),
    edge=st.integers(8, 64),
    limit=st.integers(1, 60),
)
def test_property_a_sent_picture_never_exceeds_the_patch_limit(
    width: int, height: int, edge: int, limit: int
) -> None:
    vision = Vision.model_validate(
        copy.deepcopy(VISION)
        | {
            "patch_edge_pixels": edge,
            "max_patches": limit,
            "image_transfer": TRANSFER | {"min_edge_px": 1, "max_aspect_error": 0.9},
        }
    )
    image = ProviderImage("SOURCE", "image/png", picture(width, height))
    try:
        ((sent, patches),) = fit_vision_images((image,), vision)
    except ValueError:
        return  # An extreme ratio may have no scale within the aspect error.
    columns, rows = -(-sent.width // edge), -(-sent.height // edge)
    assert columns * rows == patches <= limit
    assert size_of(sent.data) == (sent.width, sent.height)
    if -(-width // edge) * -(-height // edge) <= limit:
        assert sent.data == image.data


def rotated(orientation: int) -> bytes:
    exif = Image.Exif()
    exif[274] = orientation
    with Image.new("RGB", (40, 20), "red") as image, io.BytesIO() as output:
        image.paste("blue", (20, 0, 40, 20))
        image.save(output, format="JPEG", quality=95, exif=exif)
        return output.getvalue()


@pytest.mark.parametrize("orientation", range(1, 9))
def test_the_shared_fit_sends_a_rotated_picture_upright(orientation: int) -> None:
    """The fit of the local, Gemini and OpenAI lanes. Claude normalises in its own adapter."""

    data = rotated(orientation)
    sent = fit_encoded_image(data, "image/jpeg", ImageTransferSettings.model_validate(TRANSFER))
    if orientation == 1:
        assert sent.data == data
        return
    with Image.open(io.BytesIO(sent.data)) as opened:
        assert opened.getexif().get(274, 1) == 1
        assert opened.size == (sent.width, sent.height)
        assert opened.size == ((20, 40) if orientation in {5, 6, 7, 8} else (40, 20))
        red = opened.convert("RGB").getpixel((3, 3))
    assert isinstance(red, tuple)
    # The red half is on the displayed left or top for these orientations.
    assert (red[0] > red[2]) == (orientation in {4, 5, 6})
    assert sent.record.scaled is False


CUT = PlannerEscalationFailureCode.OUTPUT_TRUNCATED
BLOCKED, FAILED = PlannerAttemptOutcome.SAFETY_BLOCKED, PlannerAttemptOutcome.RESPONSE_FAILURE


def refusal_output(status: str = "completed") -> list[dict[str, Any]]:
    part = {"type": "refusal", "refusal": "declined"}
    return [{"type": "message", "role": "assistant", "status": status, "content": [part]}]


@pytest.mark.parametrize(
    ("chat", "reply", "outcome", "code"),
    [
        (True, {"finish": "length"}, FAILED, CUT),
        (True, {"finish": "content_filter"}, BLOCKED, None),
        (True, {"answer": {"refusal": "declined", "content": None}}, BLOCKED, None),
        (True, {"finish": "tool_calls"}, FAILED, None),
        (
            False,
            {"status": "incomplete", "incomplete_details": {"reason": "max_output_tokens"}},
            FAILED,
            CUT,
        ),
        (
            False,
            {"status": "incomplete", "incomplete_details": {"reason": "content_filter"}},
            BLOCKED,
            None,
        ),
        (False, {"output": refusal_output()}, BLOCKED, None),
        (
            False,
            {"status": "incomplete", "incomplete_details": {"reason": "steered"}},
            FAILED,
            None,
        ),
        # A reply of another model proves nothing about this model's refusal.
        (False, {"output": refusal_output(), "model": "wrong"}, FAILED, None),
    ],
)
def test_openai_names_a_refusal_and_a_cut_reply_as_the_other_lanes_do(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    chat: bool,
    reply: dict[str, Any],
    outcome: PlannerAttemptOutcome,
    code: PlannerEscalationFailureCode | None,
) -> None:
    adapter = build_provider(
        tmp_path, monkeypatch, wire_api="chat_completions" if chat else "responses"
    )
    calls = mock_sdk(monkeypatch, [copy.deepcopy(reply)], chat=chat)
    seen = ReplyCapture()
    with pytest.raises(PlannerProviderError) as refused:
        asyncio.run(ask(adapter, seen))
    assert (refused.value.outcome, refused.value.escalation_failure_code) == (outcome, code)
    assert len(calls) == 1 and seen.text is None
    expected = "truncated" if code is CUT else None if outcome is BLOCKED else True
    assert seen.code == ("content_blocks_invalid" if expected is True else expected)


def test_the_reference_check_names_every_stop_alike_on_openai_and_claude() -> None:
    assert dict(_OUTCOME_CODES) == dict(CLAUDE_OUTCOME_CODES)
    assert dict(_BUDGET_CODES) == dict(CLAUDE_LEDGER_CODES)
