from __future__ import annotations

import io
import json

import pytest
from test_local_editor import failed_result, make_request

from image_correction.editor_contracts import EditorResultStatus
from image_correction.editor_worker import _run_generation
from image_correction.editor_worker_protocol import (
    EditorWorkerProtocolError,
    batch_payload,
    encode_frame,
    envelope,
    parse_requests,
    parse_results,
    read_frame,
    result_payload,
)


def test_worker_protocol_round_trips_binary_request_and_result() -> None:
    request = make_request()
    payload = batch_payload((request,), 7)
    parsed = parse_requests(
        payload,
        7,
        max_image_bytes=1_000_000,
        max_request_body_bytes=2_000_000,
    )
    assert parsed == (request,)

    result = failed_result(request)
    results = parse_results(
        result_payload((result,), 7),
        7,
        parsed,
        max_output_bytes=1_000_000,
    )
    assert results[0].status is EditorResultStatus.FAILED


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"\x00\x00\x00\x10{}",
        b"\xff\xff\xff\xff",
        b"\x00\x00\x00\x02[]",
        b'\x00\x00\x00\x0d{"a":1,"a":2}',
        b'\x00\x00\x00\x09{"a":NaN}',
    ],
)
def test_worker_protocol_rejects_partial_duplicate_nonfinite_and_nonobject(data: bytes) -> None:
    with pytest.raises(EditorWorkerProtocolError):
        read_frame(io.BytesIO(data), 1_024)


def test_worker_protocol_rejects_duplicate_ids_tampering_and_oversize() -> None:
    request = make_request()
    with pytest.raises(EditorWorkerProtocolError, match="duplicated"):
        batch_payload((request, request), 1)
    payload = batch_payload((request,), 1)
    payload["requests"][0]["source"]["descriptor"]["sha256"] = "0" * 64
    with pytest.raises(EditorWorkerProtocolError):
        parse_requests(
            payload,
            1,
            max_image_bytes=1_000_000,
            max_request_body_bytes=2_000_000,
        )
    with pytest.raises(EditorWorkerProtocolError):
        encode_frame(envelope(1, "run", value=float("nan")), 1_024)
    with pytest.raises(EditorWorkerProtocolError):
        encode_frame(envelope(1, "run"), 2)


def test_worker_invalid_trusted_launch_returns_only_redacted_error_frame() -> None:
    output = io.BytesIO()
    exit_code = _run_generation(
        json.dumps({"project_root": "untrusted"}),
        3,
        io.BytesIO(),
        output,
    )
    output.seek(0)
    payload = read_frame(output, 128 * 1024 * 1024)

    assert exit_code == 1
    assert payload == {
        "version": "editor-worker-1",
        "generation": 3,
        "kind": "error",
        "code": "runtime_failed",
    }
