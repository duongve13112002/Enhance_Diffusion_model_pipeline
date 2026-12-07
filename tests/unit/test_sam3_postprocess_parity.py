"""CPU parity and response budget regressions for SAM 3 candidate postprocessing."""

from __future__ import annotations

import base64
import hashlib
import random
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import torch
from PIL import Image

import image_correction.sam3_adapter as adapter_module
from image_correction.masking import (
    MaskValidationError,
    ValidatedMask,
    encode_binary_mask,
    validate_mask_png,
)
from image_correction.sam3_adapter import Sam3AdapterError
from image_correction.sam3_contracts import (
    PixelBox,
    SamCandidate,
    SamQuery,
    SamQueryResult,
    SamResponse,
)
from image_correction.sam3_worker_protocol import (
    MAX_GENERATION,
    bounded_responses,
    encode_frame,
    envelope,
    result_payload_size,
)
from tests.support.precision import configured_cudnn
from tests.unit.test_sam3_adapter import FakeModel, FakeProcessor, adapter, mask, work_item
from tests.unit.test_sam3_worker import _candidate_response


@pytest.fixture
def owned_cpu_precision() -> Iterator[None]:
    with configured_cudnn(torch, False):
        yield


def test_top_k_requires_valid_explicit_cap() -> None:
    base = {"query_id": "cap", "text": "cup"}
    with pytest.raises(ValueError, match="max_candidates"):
        SamQuery.model_validate(base)
    for invalid in (0, 129, True):
        with pytest.raises(ValueError, match="max_candidates"):
            SamQuery.model_validate({**base, "max_candidates": invalid})


@pytest.mark.usefixtures("owned_cpu_precision")
def test_top_k_wire_bytes_and_worker_budget_match_baseline(project_tmp: Path) -> None:
    best = mask((2, 1, 4, 3))
    first_tie = mask((0, 0, 2, 2))
    second_tie = mask((1, 1, 2, 2))
    other_box = mask((3, 1, 5, 2))
    raw = {
        "scores": torch.tensor([0.5, 0.5, 0.5, 0.75]),
        "boxes": torch.tensor([[3, 1, 5, 2], [0, 0, 2, 2], [0, 0, 2, 2], [2, 1, 4, 3]]),
        "masks": torch.stack((other_box, first_tie, second_tie, best)),
    }
    item = work_item(SamQuery(query_id="tied", text="cup", max_candidates=2))

    def png(pixels: torch.Tensor) -> bytes:
        return encode_binary_mask(Image.frombytes("L", (6, 4), bytes(pixels.flatten() * 255)))

    tie = min((first_tie, second_tie), key=lambda pixels: hashlib.sha256(png(pixels)).hexdigest())
    expected_pngs = (png(best), png(tie))
    expected = []
    for rank, (pixels, box, score, encoded) in enumerate(
        zip((best, tie), ((2, 1, 4, 3), (0, 0, 2, 2)), (0.75, 0.5), expected_pngs, strict=True)
    ):
        digest = hashlib.sha256(encoded).hexdigest()
        expected.append(
            SamCandidate(
                candidate_id=f"tied-{rank:04d}-{digest[:12]}",
                query_id="tied",
                score=score,
                box=PixelBox(x0=box[0], y0=box[1], x1=box[2], y1=box[3]),
                area_pixels=int(pixels.sum()),
                mask_png_base64=base64.b64encode(encoded).decode("ascii"),
                mask_sha256=digest,
            )
        )
    expected_result = SamQueryResult(
        query_id="tied", status="review_required", candidates=tuple(expected)
    )

    def run(limit: int) -> SamResponse:
        instance = adapter(project_tmp, FakeProcessor([raw]), FakeModel(), max_response_bytes=limit)
        try:
            return instance.process_batch((item,))[0]
        finally:
            instance.unload()

    actual = run(4096)
    expected_response = actual.model_copy(update={"results": (expected_result,)})
    assert actual.model_dump_json().encode() == expected_response.model_dump_json().encode()
    assert (
        tuple(base64.b64decode(c.mask_png_base64) for c in actual.results[0].candidates)
        == expected_pngs
    )

    payload = envelope(
        MAX_GENERATION, "result", responses=[expected_response.model_dump(mode="json")]
    )
    expected_frame = encode_frame(payload, 4096)
    limit = len(expected_frame) - 4
    assert result_payload_size(MAX_GENERATION, (expected_response,)) == limit
    assert run(limit).model_dump_json() == expected_response.model_dump_json()
    assert bounded_responses((actual,), generation=MAX_GENERATION, max_response_bytes=limit) == (
        expected_response,
    )
    limited = run(limit - 1)
    assert limited.results == (SamQueryResult(query_id="tied", status="resource_limited"),)
    assert bounded_responses(
        (actual,), generation=MAX_GENERATION, max_response_bytes=limit - 1
    ) == (limited,)


@pytest.mark.parametrize(
    ("bad", "error", "message"),
    [(0, MaskValidationError, "at least one selected pixel"), (2, Sam3AdapterError, "not binary")],
)
def test_discarded_raw_mask_still_refuses(
    project_tmp: Path, bad: int, error: type[Exception], message: str
) -> None:
    query = SamQuery(query_id="discarded", text="cup", max_candidates=1)
    instance = adapter(project_tmp, FakeProcessor([]), FakeModel())
    raw = {
        "scores": [0.75, 0.5],
        "boxes": [[0, 0, 6, 4]] * 2,
        "masks": [[[1] * 6] * 4, [[bad] * 6] * 4],
    }
    with pytest.raises(error, match=message):
        instance._parse_query_result(
            query, raw, work_item(query).request, can_accept=lambda _: True
        )


def test_top_k_only_encodes_and_decodes_cutoff_contenders(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    encoded: list[bytes] = []
    checked: list[bytes] = []
    encode = adapter_module._binary_mask_png

    def record_png(value: Any, width: int, height: int) -> bytes:
        png = encode(value, width, height)
        encoded.append(png)
        return png

    def record_validation(png: bytes, *, width: int, height: int) -> ValidatedMask:
        checked.append(png)
        return validate_mask_png(png, width=width, height=height)

    monkeypatch.setattr(adapter_module, "_binary_mask_png", record_png)
    monkeypatch.setattr(adapter_module, "validate_mask_png", record_validation)
    query = SamQuery(query_id="signed-zero", text="cup", max_candidates=2)
    shared = [[1] * 6] * 4
    raw = {
        "scores": [0.0, 0.0, -0.0, 0.75],
        "boxes": [[1, 0, 6, 4], [0, 0, 6, 4], [0, 0, 6, 4], [0, 0, 6, 4]],
        "masks": [shared] * 4,
    }
    instance = adapter(project_tmp, FakeProcessor([]), FakeModel())
    result = instance._parse_query_result(
        query, raw, work_item(query).request, can_accept=lambda _: True
    )
    assert len(encoded) == 3
    assert encoded == checked
    # A stronger late arrival evicts the first of two equal candidates, preserving -0.0 on wire.
    assert '"score":-0.0' in result.model_dump_json()


def test_mask_error_precedes_a_later_malformed_rank(project_tmp: Path) -> None:
    query = SamQuery(query_id="first-error", text="cup", max_candidates=1)
    instance = adapter(project_tmp, FakeProcessor([]), FakeModel())
    raw = {
        "scores": [0.75, float("nan")],
        "boxes": [[0, 0, 6, 4]] * 2,
        "masks": [[[0] * 6] * 4, [[1] * 6] * 4],
    }
    with pytest.raises(MaskValidationError, match="at least one selected pixel"):
        instance._parse_query_result(
            query, raw, work_item(query).request, can_accept=lambda _: True
        )


def test_staging_oversize_refusal_survives_later_winner(project_tmp: Path) -> None:
    query = SamQuery(query_id="sticky", text="cup", max_candidates=1)
    request = work_item(query).request.model_copy(update={"image_width": 64, "image_height": 64})
    random_bits = random.Random(6)
    noise = [[random_bits.randrange(2) for _ in range(64)] for _ in range(64)]
    raw: dict[str, list[Any]] = {
        "scores": [0.5, 0.75],
        "boxes": [[0, 0, 64, 64]] * 2,
        "masks": [noise, [[1] * 64] * 64],
    }
    instance = adapter(project_tmp, FakeProcessor([]), FakeModel(), max_response_bytes=512)
    result = instance._parse_query_result(query, raw, request, can_accept=lambda _: True)
    assert result.status == "resource_limited"
    winner_only = {name: values[1:] for name, values in raw.items()}
    assert (
        instance._parse_query_result(query, winner_only, request, can_accept=lambda _: True).status
        == "detected"
    )


def test_response_budget_preserves_order_when_later_outcome_shrinks_the_frame() -> None:
    detected = _candidate_response(mask_bytes=128)
    limited = SamQueryResult(query_id="query", status="resource_limited")
    empty = SamQueryResult(query_id="query", status="not_detected")
    later = detected.model_copy(update={"request_id": "later", "results": (empty,)})
    placeholder = later.model_copy(update={"results": (limited,)})
    proposed = envelope(
        MAX_GENERATION,
        "result",
        responses=[detected.model_dump(mode="json"), placeholder.model_dump(mode="json")],
    )
    exact = len(encode_frame(proposed, 4096)) - 4

    assert bounded_responses(
        (detected, later), generation=MAX_GENERATION, max_response_bytes=exact
    ) == (detected, later)
    assert bounded_responses(
        (detected, later), generation=MAX_GENERATION, max_response_bytes=exact - 1
    ) == (detected.model_copy(update={"results": (limited,)}), later)
