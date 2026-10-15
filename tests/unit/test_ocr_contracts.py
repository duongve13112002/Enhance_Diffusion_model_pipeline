"""``ocr-v1`` request grammar, response shapes and error codes."""

from __future__ import annotations

import json
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.ocr_contracts import (
    ERROR_STATUS,
    OcrError,
    OcrImageResult,
    OcrLine,
    OcrResponse,
    OcrSize,
    parse_ocr_request,
    response_bytes,
)


def body(**overrides: Any) -> bytes:
    return json.dumps(
        {"model": "surya-ocr", "images": ["data:image/png;base64,AAAA"], **overrides}
    ).encode()


def code_of(raw: bytes) -> str:
    with pytest.raises(OcrError) as caught:
        parse_ocr_request(raw)
    return caught.value.code


def test_valid_request_parses() -> None:
    request = parse_ocr_request(body())
    assert request.model == "surya-ocr" and len(request.images) == 1


@pytest.mark.parametrize(
    "raw",
    [
        b"",
        b"\xff",
        b"[]",
        b'"x"',
        b"null",
        b'{"model":"m"}',
        b'{"images":["x"]}',
        b'{"model":"m","images":[]}',
        b'{"model":"m","images":[1]}',
        b'{"model":"","images":["x"]}',
        b'{"model":"m","images":["x"],"extra":1}',
        b'{"model":"m","model":"n","images":["x"]}',
        b'{"model":"m","images":["x"],"n":NaN}',
        b'{"model":true,"images":["x"]}',
    ],
)
def test_invalid_requests_are_refused_with_one_code(raw: bytes) -> None:
    assert code_of(raw) == "invalid_request"


def test_depth_is_a_distinct_code() -> None:
    assert (
        code_of(b'{"model":"m","images":["x"],"k":{"a":{"b":{"c":{}}}}}') == "json_depth_exceeded"
    )
    assert code_of(b'{"model":"m","images":["x"],"k":{"a":{"b":1}}}') == "invalid_request"


def test_model_length_is_bounded_by_the_wire() -> None:
    assert code_of(body(model="m" * 257)) == "invalid_request"
    parse_ocr_request(body(model="m" * 256))


@given(raw=st.binary(max_size=120))
def test_arbitrary_bytes_only_raise_ocr_errors(raw: bytes) -> None:
    try:
        parse_ocr_request(raw)
    except OcrError as error:
        assert error.code in ERROR_STATUS


def test_error_codes_are_closed_and_statuses_are_http() -> None:
    assert all(400 <= status <= 599 for status in ERROR_STATUS.values())
    with pytest.raises(ValueError):
        OcrError("not_a_code")
    assert str(OcrError("service_busy")) == "service_busy"


def line(**overrides: Any) -> OcrLine:
    data: dict[str, Any] = {
        "text": "a",
        "plain_text": "a",
        "confidence": 0.5,
        "box": (1, 1, 5, 5),
        "polygon": ((1, 1), (5, 1), (5, 5), (1, 5)),
    }
    data.update(overrides)
    return OcrLine(**data)


@pytest.mark.parametrize(
    "overrides",
    [
        {"confidence": 1.5},
        {"confidence": -0.1},
        {"confidence": float("nan")},
        {"box": (5, 1, 1, 5)},
        {"box": (1, 1, 1, 5)},
        {"box": (1, 1, float("inf"), 5)},
        {"polygon": ((1, 1), (5, 1), (5, 5))},
        {"text": 1},
    ],
)
def test_lines_refuse_invalid_values(overrides: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        line(**overrides)


def test_a_line_may_omit_confidence_box_and_polygon() -> None:
    bare = line(confidence=None, box=None, polygon=None)
    assert (bare.confidence, bare.box, bare.polygon) == (None, None, None)


def result(**overrides: Any) -> OcrImageResult:
    data: dict[str, Any] = {
        "index": 0,
        "image_size": OcrSize(width=10, height=10),
        "reader_input_size": OcrSize(width=10, height=10),
        "coordinate_frame": "stored_pixels",
        "text": "a",
        "plain_text": "a",
        "lines": (line(),),
        "complete": True,
        "truncated": False,
        "malformed_rows": 0,
    }
    data.update(overrides)
    return OcrImageResult(**data)


def test_a_box_must_lie_inside_the_image() -> None:
    result()
    with pytest.raises(ValueError):
        result(lines=(line(box=(1, 1, 11, 5)),))
    with pytest.raises(ValueError):
        result(lines=(line(box=(-1, 1, 5, 5)),))


def test_frame_and_counts_are_closed() -> None:
    with pytest.raises(ValueError):
        result(coordinate_frame="screen")
    with pytest.raises(ValueError):
        result(malformed_rows=-1)
    with pytest.raises(ValueError):
        OcrSize(width=0, height=1)


def test_response_serialises_with_the_schema_key_and_ascii_only() -> None:
    response = OcrResponse(
        schema="ocr-v1",
        model="surya-ocr",
        reader="surya",
        identity_sha256="0" * 64,
        results=(result(text="Đà \ud800", plain_text="Da", lines=(line(text="Đà \ud800"),)),),
    )
    raw = response_bytes(response)
    assert raw.isascii()
    decoded = json.loads(raw)
    assert decoded["schema"] == "ocr-v1" and "schema_" not in decoded
    assert decoded["results"][0]["lines"][0]["box"] == [1, 1, 5, 5]


def test_response_schema_is_fixed() -> None:
    with pytest.raises(ValueError):
        OcrResponse(
            schema="ocr-v2", model="m", reader="surya", identity_sha256="0" * 64, results=()
        )
