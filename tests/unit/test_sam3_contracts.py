"""CPU contract tests for SAM 3 service metadata."""

from __future__ import annotations

import base64
import hashlib

import pytest

from image_correction.sam3_contracts import (
    NormalizedBox,
    PixelBox,
    SamCandidate,
    SamQuery,
    SamQueryResult,
    SamRequest,
)


def query(**overrides: object) -> SamQuery:
    payload: dict[str, object] = {"query_id": "q1", "text": "red mug", "max_candidates": 32}
    payload.update(overrides)
    return SamQuery.model_validate(payload)


def test_request_accepts_text_box_and_combined_queries() -> None:
    box = NormalizedBox(x0=0.0, y0=0.1, x1=1.0, y1=0.9)
    request = SamRequest(
        request_id="request-1",
        image_id="source-1",
        image_sha256="a" * 64,
        image_width=640,
        image_height=360,
        queries=(
            query(),
            query(query_id="q2", text=None, boxes=(box,), box_labels=(1,)),
            query(query_id="q3", boxes=(box,), box_labels=(0,)),
        ),
        timeout_seconds=45.0,
    )

    assert len(request.queries) == 3
    assert request.queries[1].text is None
    assert request.timeout_seconds == 45.0


def test_request_timeout_has_no_source_default_and_refuses_invalid_values() -> None:
    """R3-CONFIG-CLEANUP A4: the caller states the deadline; a missing or bad one is refused."""

    assert SamRequest.model_fields["timeout_seconds"].is_required()
    base: dict[str, object] = {
        "request_id": "r1",
        "image_id": "i1",
        "image_sha256": "a" * 64,
        "image_width": 1,
        "image_height": 1,
        "queries": (query(),),
    }
    with pytest.raises(ValueError, match="timeout_seconds"):
        SamRequest.model_validate(base)
    for invalid in (0.0, -1.0, float("nan"), float("inf"), "30", True):
        with pytest.raises(ValueError):
            SamRequest.model_validate({**base, "timeout_seconds": invalid})


@pytest.mark.parametrize(
    "payload",
    [
        {"text": None},
        {"boxes": ({"x0": 0.1, "y0": 0.1, "x1": 0.5, "y1": 0.5},)},
        {"box_labels": (1,)},
        {"query_id": "../escape"},
        {"text": 1},
    ],
)
def test_query_rejects_incomplete_or_coerced_input(payload: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        query(**payload)


def test_request_rejects_duplicate_query_ids_and_invalid_digest() -> None:
    with pytest.raises(ValueError, match="unique"):
        SamRequest(
            request_id="r1",
            image_id="i1",
            image_sha256="a" * 64,
            image_width=1,
            image_height=1,
            queries=(query(), query()),
            timeout_seconds=30.0,
        )
    with pytest.raises(ValueError, match="digest"):
        SamRequest(
            request_id="r1",
            image_id="i1",
            image_sha256="A" * 64,
            image_width=1,
            image_height=1,
            queries=(query(),),
            timeout_seconds=30.0,
        )


def test_candidate_payload_is_validated_and_bound_to_query() -> None:
    png = b"small-mask"
    candidate = SamCandidate(
        candidate_id="q1-0000-deadbeef",
        query_id="q1",
        score=0.9,
        box=PixelBox(x0=0, y0=0, x1=1, y1=1),
        area_pixels=1,
        mask_png_base64=base64.b64encode(png).decode("ascii"),
        mask_sha256=hashlib.sha256(png).hexdigest(),
    )
    result = SamQueryResult(query_id="q1", status="detected", candidates=(candidate,))
    assert result.candidates == (candidate,)

    with pytest.raises(ValueError):
        SamQueryResult(query_id="q2", status="detected", candidates=(candidate,))
    with pytest.raises(ValueError):
        SamQueryResult(query_id="q1", status="not_detected", candidates=(candidate,))


@pytest.mark.parametrize(
    "factory",
    [
        lambda: NormalizedBox(x0=0.5, y0=0.1, x1=0.5, y1=0.2),
        lambda: PixelBox(x0=2, y0=0, x1=2, y1=1),
        lambda: SamQueryResult(query_id="q1", status="detected"),
        lambda: SamCandidate(
            candidate_id="bad\nidentifier",
            query_id="q1",
            score=0.5,
            box=PixelBox(x0=0, y0=0, x1=1, y1=1),
            area_pixels=1,
            mask_png_base64="AA==",
            mask_sha256="a" * 64,
        ),
        lambda: SamCandidate(
            candidate_id="q1-candidate",
            query_id="q1",
            score=float("nan"),
            box=PixelBox(x0=0, y0=0, x1=1, y1=1),
            area_pixels=1,
            mask_png_base64="AA==",
            mask_sha256="invalid",
        ),
    ],
)
def test_contract_geometry_candidate_and_result_fail_closed(factory: object) -> None:
    with pytest.raises(ValueError):
        factory()  # type: ignore[operator]
