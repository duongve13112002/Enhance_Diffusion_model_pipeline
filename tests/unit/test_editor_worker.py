from __future__ import annotations

import io
import json
from types import SimpleNamespace

import pytest
from test_local_editor import failed_result, make_request

from image_correction.editor_contracts import EditorResultStatus
from image_correction.editor_worker import _cap_warm_flux_allocator, _run_generation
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
from image_correction.local_editor import LocalEditorError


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


def _launch(**overrides: object) -> str:
    values: dict[str, object] = {
        "project_root": "untrusted",
        "backend_id": "sdxl_inpaint",
        "backend": {},
        "max_image_bytes": 1,
        "max_request_body_bytes": 1,
        "max_frame_bytes": 1_024,
        "max_output_bytes": 1,
        "max_batch_size": 1,
        "startup_timeout_seconds": 1.0,
        "request_timeout_seconds": 1.0,
        "memory_poll_seconds": 0.2,
        "shutdown_seconds": 1.0,
        "kill_seconds": 1.0,
        "cpu_threads": 1,
        "max_process_rss_bytes": 1,
        "persistent": False,
    }
    values.update(overrides)
    return json.dumps({key: value for key, value in values.items() if value is not _MISSING})


_MISSING = object()


def _launch_message(launch_json: str) -> str:
    diagnostics = io.StringIO()
    assert _run_generation(launch_json, 1, io.BytesIO(), io.BytesIO(), diagnostics) == 1
    return str(json.loads(diagnostics.getvalue().splitlines()[0])["chain"][0]["message"])


@pytest.mark.parametrize(
    "overrides",
    [
        {"persistent": 1},
        {"persistent": "true"},
        {"persistent": None},
        {"persistent": True, "backend_id": "qwen_image_2_1"},
        {"persistent": True, "qwen_diagnostic": True},
    ],
)
def test_worker_refuses_an_invalid_persistent_launch(
    overrides: dict[str, object],
) -> None:
    assert _launch_message(_launch(**overrides)) == "invalid persistent editor launch"


def test_worker_requires_the_persistent_launch_key() -> None:
    message = _launch_message(_launch(persistent=_MISSING))
    assert message == "invalid trusted editor worker launch"


def test_warm_flux_allocator_applies_the_declared_bytes_and_refuses_overcommit() -> None:
    fractions: list[tuple[float, int]] = []
    cuda = SimpleNamespace(
        memory_allocated=lambda _gpu: 0,
        get_device_properties=lambda _gpu: SimpleNamespace(total_memory=1000),
        set_per_process_memory_fraction=lambda fraction, gpu: fractions.append((fraction, gpu)),
    )
    torch = SimpleNamespace(cuda=cuda)
    _cap_warm_flux_allocator(torch, 2, 500, 100)
    assert fractions == [(0.5, 2)]
    with pytest.raises(LocalEditorError, match="budget plus reserve"):
        _cap_warm_flux_allocator(torch, 2, 950, 100)
    cuda.memory_allocated = lambda _gpu: 1
    with pytest.raises(LocalEditorError, match="allocator is not empty"):
        _cap_warm_flux_allocator(torch, 2, 500, 100)
    assert fractions == [(0.5, 2)]


def test_worker_report_frame_round_trips_and_binds_the_generation() -> None:
    from image_correction.editor_worker_protocol import parse_report, report_frame
    from image_correction.sam3_worker_protocol import WorkerResidencyReport

    report = WorkerResidencyReport(4096, 10, 20, 30)
    assert parse_report(report_frame(5, report), 5) == report
    with pytest.raises(EditorWorkerProtocolError):
        parse_report(report_frame(5, report), 6)
    with pytest.raises(EditorWorkerProtocolError):
        parse_report(envelope(5, "result"), 5)


def test_worker_report_frame_without_a_measurement_parses_to_none_and_is_never_warm() -> None:
    from image_correction.editor_worker_protocol import parse_report, report_frame

    # The service refuses a missing report (``warm_refused_budget``) and unloads.
    assert parse_report(report_frame(5, None), 5) is None


def test_worker_reads_end_of_input_as_none_and_a_torn_frame_as_an_error() -> None:
    from image_correction.editor_worker_protocol import read_frame_or_eof

    assert read_frame_or_eof(io.BytesIO(b""), 1_024) is None
    frame = encode_frame(envelope(1, "run"), 1_024)
    assert read_frame_or_eof(io.BytesIO(frame), 1_024) == envelope(1, "run")
    with pytest.raises(EditorWorkerProtocolError):
        read_frame_or_eof(io.BytesIO(frame[:-1]), 1_024)
    with pytest.raises(EditorWorkerProtocolError):
        read_frame_or_eof(io.BytesIO(frame[:2]), 1_024)


def test_worker_measurement_fails_closed_when_memory_cannot_be_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import image_correction.process_memory as process_memory
    from image_correction.editor_worker import _measure_residency

    def unavailable(*_args: object) -> None:
        raise process_memory.ProcessMemoryError("synthetic")

    monkeypatch.setattr(process_memory, "process_resident_bytes", unavailable)
    assert _measure_residency(object(), "cpu") is None
