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


def test_worker_failure_writes_one_bounded_diagnostic_line() -> None:
    output = io.BytesIO()
    diagnostics = io.StringIO()
    exit_code = _run_generation(
        json.dumps({"project_root": "untrusted"}),
        3,
        io.BytesIO(),
        output,
        diagnostics,
    )
    assert exit_code == 1
    lines = diagnostics.getvalue().splitlines()
    assert len(lines) == 1
    record = json.loads(lines[0])
    assert record["event"] == "editor_worker_failure"
    assert record["envelope_code"] == "runtime_failed"
    assert record["chain"][0]["type"] == "ValueError"
    assert record["chain"][0]["message"] == "invalid trusted editor worker launch"
    assert record["chain"][0]["frame"].startswith("editor_worker.py:")


def test_failure_diagnostic_redacts_request_text_and_bounds_the_cause_chain() -> None:
    from image_correction.editor_worker import (
        DIAGNOSTIC_CAUSE_DEPTH,
        DIAGNOSTIC_TEXT_CHARACTERS,
        failure_diagnostic,
    )
    from image_correction.local_editor import LocalEditorError

    prompt = "recolor the mug handle to a deep red"
    try:
        try:
            try:
                raise KeyError("inner")
            except KeyError as inner:
                raise RuntimeError(
                    f"shape mismatch while encoding '{prompt}'\n" + "x" * 900
                ) from inner
        except RuntimeError as cause:
            raise LocalEditorError(
                "runtime_failed", "FLUX native-mask inference failed."
            ) from cause
    except LocalEditorError as error:
        record = json.loads(failure_diagnostic(error, "runtime_failed", (prompt,)))

    chain = record["chain"]
    assert [item["type"] for item in chain] == ["LocalEditorError", "RuntimeError", "KeyError"]
    assert len(chain) <= DIAGNOSTIC_CAUSE_DEPTH
    assert chain[0]["code"] == "runtime_failed"
    assert chain[0]["message"] == "FLUX native-mask inference failed."
    assert prompt not in json.dumps(record)
    assert "<redacted-request-text>" in chain[1]["message"]
    assert "\n" not in chain[1]["message"]
    assert len(chain[1]["message"]) == DIAGNOSTIC_TEXT_CHARACTERS
    assert chain[1]["frame"].startswith("test_editor_worker.py:")
