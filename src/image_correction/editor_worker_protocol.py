"""Bounded framed JSON protocol for one transient editor micro-batch."""

from __future__ import annotations

import base64
import json
import struct
from collections.abc import Sequence
from typing import Any, BinaryIO

from pydantic import ValidationError

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded
from image_correction.wait_limits import UINT32_MAX

from .auto_reference_access import explicit_bytes
from .editor_contracts import EditorResult, EditRequest
from .editor_progress import EditPhase
from .sam3_worker_protocol import (
    WorkerProtocolError,
    WorkerResidencyReport,
    residency_report_from_wire,
)

PROTOCOL_VERSION = "editor-worker-1"
# Protocol-bound: the u32 length prefix (``!I``); the profile chooses the actual frame limit.
MAX_FRAME_BYTES = UINT32_MAX
MAX_BATCH_ITEMS = 8
MAX_GENERATION = 2**63 - 1
RESULT_FRAME_ENVELOPE_BYTES = 4 * 1024
RESULT_METADATA_BYTES_PER_ITEM = 32 * 1024
REQUEST_METADATA_BYTES_PER_ITEM = 256 * 1024
# Bounded parser limits of the step-progress stream between ``ready`` and the result
# (protocol-bound): at most this many progress frames per generation. One frame is one
# step, so the cumulative count, a call's step index and its total share the bound.
MAX_PROGRESS_FRAMES = 65_536
MAX_PROGRESS_STEPS = MAX_PROGRESS_FRAMES
PROGRESS_FIELDS = frozenset({"steps_completed", "call_step", "total_steps"})


class EditorWorkerProtocolError(RuntimeError):
    """A generation-fatal worker protocol violation."""


def validate_limit(limit: int) -> None:
    if type(limit) is not int or not 1 <= limit <= MAX_FRAME_BYTES:
        raise ValueError("editor worker frame limit is invalid")


def minimum_result_frame_bytes(*, max_output_bytes: int, max_batch_size: int) -> int:
    """Return a conservative bound for one Base64 JSON result micro-batch."""

    if (
        type(max_output_bytes) is not int
        or max_output_bytes < 1
        or type(max_batch_size) is not int
        or not 1 <= max_batch_size <= MAX_BATCH_ITEMS
    ):
        raise ValueError("editor worker result bounds are invalid")
    encoded_candidate_bytes = 4 * ((max_output_bytes + 2) // 3)
    return RESULT_FRAME_ENVELOPE_BYTES + max_batch_size * (
        encoded_candidate_bytes + RESULT_METADATA_BYTES_PER_ITEM
    )


def minimum_reference_request_frame_bytes(
    *, max_request_body_bytes: int, max_batch_size: int
) -> int:
    """Reserve space for Base64 input bytes and bounded request metadata."""

    if (
        type(max_request_body_bytes) is not int
        or max_request_body_bytes < 1
        or type(max_batch_size) is not int
        or not 1 <= max_batch_size <= MAX_BATCH_ITEMS
    ):
        raise ValueError("editor worker reference frame bounds are invalid")
    return RESULT_FRAME_ENVELOPE_BYTES + max_batch_size * (
        4 * ((max_request_body_bytes + 2) // 3) + REQUEST_METADATA_BYTES_PER_ITEM
    )


def envelope(generation: int, kind: str, **fields: Any) -> dict[str, Any]:
    if type(generation) is not int or not 1 <= generation <= MAX_GENERATION:
        raise EditorWorkerProtocolError("editor worker generation is invalid")
    return {"version": PROTOCOL_VERSION, "generation": generation, "kind": kind, **fields}


def check_envelope(payload: dict[str, Any], generation: int, kind: str, fields: set[str]) -> None:
    if (
        set(payload) != {"version", "generation", "kind"} | fields
        or payload["version"] != PROTOCOL_VERSION
        or payload["generation"] != generation
        or type(payload["generation"]) is not int
        or payload["kind"] != kind
    ):
        raise EditorWorkerProtocolError("editor worker envelope identity mismatch")


def encode_frame(payload: dict[str, Any], limit: int) -> bytes:
    validate_limit(limit)
    try:
        data = json.dumps(payload, separators=(",", ":"), allow_nan=False).encode("utf-8")
    except (TypeError, ValueError, RecursionError) as error:
        raise EditorWorkerProtocolError("editor worker payload is not bounded JSON") from error
    if not 0 < len(data) <= limit:
        raise EditorWorkerProtocolError("editor worker frame exceeds its bound")
    return struct.pack("!I", len(data)) + data


def write_frame(stream: BinaryIO, payload: dict[str, Any], limit: int) -> None:
    remaining = memoryview(encode_frame(payload, limit))
    while remaining:
        written = stream.write(remaining)
        if not written:
            raise EditorWorkerProtocolError("editor worker output pipe closed")
        remaining = remaining[written:]


def read_frame_or_eof(stream: BinaryIO, limit: int) -> dict[str, Any] | None:
    """Read one frame, or ``None`` when the peer closed the stream between frames."""

    validate_limit(limit)
    first = stream.read(1)
    if not first:
        return None
    return _read_body(stream, limit, first + _read_exact(stream, 3))


def read_frame(stream: BinaryIO, limit: int) -> dict[str, Any]:
    validate_limit(limit)
    return _read_body(stream, limit, _read_exact(stream, 4))


def _read_body(stream: BinaryIO, limit: int, header: bytes) -> dict[str, Any]:
    size = struct.unpack("!I", header)[0]
    if not 0 < size <= limit:
        raise EditorWorkerProtocolError("editor worker frame exceeds its bound")
    try:
        value = loads_bounded(
            _read_exact(stream, size),
            object_pairs_hook=_unique_object,
            parse_constant=_reject_constant,
            max_depth=MAX_STORED_JSON_DEPTH,
        )
    except (UnicodeError, ValueError, RecursionError) as error:
        raise EditorWorkerProtocolError("editor worker frame is invalid JSON") from error
    if not isinstance(value, dict):
        raise EditorWorkerProtocolError("editor worker frame must be an object")
    return value


def batch_payload(requests: Sequence[EditRequest], generation: int) -> dict[str, Any]:
    if not 1 <= len(requests) <= MAX_BATCH_ITEMS:
        raise EditorWorkerProtocolError("editor worker batch size is invalid")
    identities = [request.request_id for request in requests]
    if len(identities) != len(set(identities)):
        raise EditorWorkerProtocolError("editor worker request identities are duplicated")
    return envelope(
        generation,
        "run",
        requests=[_request_to_wire(request) for request in requests],
    )


def parse_requests(
    payload: dict[str, Any],
    generation: int,
    *,
    max_image_bytes: int,
    max_request_body_bytes: int,
) -> tuple[EditRequest, ...]:
    check_envelope(payload, generation, "run", {"requests"})
    raw = payload["requests"]
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_BATCH_ITEMS:
        raise EditorWorkerProtocolError("editor worker batch size is invalid")
    requests = []
    try:
        for item in raw:
            if not isinstance(item, dict):
                raise EditorWorkerProtocolError("editor worker request is invalid")
            decoded = _decode_request_wire(item, max_image_bytes, max_request_body_bytes)
            requests.append(EditRequest.model_validate(decoded))
    except (ValidationError, ValueError, TypeError) as error:
        raise EditorWorkerProtocolError("editor worker request is invalid") from error
    identities = [request.request_id for request in requests]
    if len(identities) != len(set(identities)):
        raise EditorWorkerProtocolError("editor worker request identities are duplicated")
    return tuple(requests)


def result_payload(results: Sequence[EditorResult], generation: int) -> dict[str, Any]:
    return envelope(
        generation,
        "result",
        results=[_result_to_wire(result) for result in results],
    )


def report_frame(generation: int, report: WorkerResidencyReport | None) -> dict[str, Any]:
    """The frame a persistent editor child sends after every result (warm-pool proof)."""

    return envelope(generation, "report", report=None if report is None else report.as_wire())


def parse_report(payload: dict[str, Any], generation: int) -> WorkerResidencyReport | None:
    """Validate one ``report`` frame; ``None`` means the child could not measure itself."""

    check_envelope(payload, generation, "report", {"report"})
    try:
        return residency_report_from_wire(payload["report"])
    except WorkerProtocolError as error:
        raise EditorWorkerProtocolError(str(error)) from error


def parse_phase(payload: dict[str, Any], generation: int) -> EditPhase:
    check_envelope(payload, generation, "phase", {"phase"})
    if type(payload["phase"]) is not str:
        raise EditorWorkerProtocolError("editor worker phase must be a string")
    try:
        return EditPhase(payload["phase"])
    except ValueError as error:
        raise EditorWorkerProtocolError("editor worker phase is invalid") from error


def progress_payload(
    generation: int, *, steps_completed: int, call_step: int, total_steps: int | None
) -> dict[str, Any]:
    """One denoising-step frame: cumulative steps, the step within its call and its total."""

    payload = envelope(
        generation,
        "progress",
        steps_completed=steps_completed,
        call_step=call_step,
        total_steps=total_steps,
    )
    parse_progress(payload, generation, previous_steps=steps_completed - 1)
    return payload


def parse_progress(
    payload: dict[str, Any], generation: int, *, previous_steps: int
) -> tuple[int, int, int | None]:
    """Validate one progress frame; cumulative steps advance by exactly one."""

    check_envelope(payload, generation, "progress", set(PROGRESS_FIELDS))
    steps = payload["steps_completed"]
    call_step = payload["call_step"]
    total = payload["total_steps"]
    if (
        type(steps) is not int
        or type(call_step) is not int
        or steps != previous_steps + 1
        or not 1 <= steps <= MAX_PROGRESS_STEPS
        or not 1 <= call_step <= MAX_PROGRESS_STEPS
        or (
            total is not None
            and (type(total) is not int or not call_step <= total <= MAX_PROGRESS_STEPS)
        )
    ):
        raise EditorWorkerProtocolError("editor worker progress frame is invalid")
    return steps, call_step, total


def parse_results(
    payload: dict[str, Any],
    generation: int,
    requests: Sequence[EditRequest],
    *,
    max_output_bytes: int,
) -> tuple[EditorResult, ...]:
    check_envelope(payload, generation, "result", {"results"})
    raw = payload["results"]
    if not isinstance(raw, list) or len(raw) != len(requests):
        raise EditorWorkerProtocolError("editor worker result count mismatch")
    try:
        results = tuple(
            EditorResult.model_validate(_decode_result_wire(item, max_output_bytes)) for item in raw
        )
    except (ValidationError, ValueError, TypeError) as error:
        raise EditorWorkerProtocolError("editor worker result is invalid") from error
    for request, result in zip(requests, results, strict=True):
        if (
            result.request_id != request.request_id
            or result.capability_id != request.capabilities.capability_id
        ):
            raise EditorWorkerProtocolError("editor worker result identity mismatch")
    return results


def _request_to_wire(request: EditRequest) -> dict[str, Any]:
    payload = request.model_dump(mode="python")
    payload["source"]["data"] = base64.b64encode(request.source.data).decode("ascii")
    if request.native_mask is not None:
        payload["native_mask"]["image"]["data"] = base64.b64encode(
            request.native_mask.image.data
        ).decode("ascii")
    for index, reference in enumerate(request.references):
        # The worker wire carries explicit bytes only; an automatic carrier is refused.
        payload["references"][index]["image"]["data"] = base64.b64encode(
            explicit_bytes(reference.image)
        ).decode("ascii")
    if request.region_guide is not None:
        payload["region_guide"]["image"]["data"] = base64.b64encode(
            request.region_guide.image.data
        ).decode("ascii")
    safe = _json_safe(payload)
    if not isinstance(safe, dict):
        raise EditorWorkerProtocolError("editor worker request is invalid")
    return safe


def _decode_request_wire(
    payload: dict[str, Any], max_image_bytes: int, max_request_body_bytes: int
) -> dict[str, Any]:
    encoded_values: list[tuple[dict[str, Any], str]] = []
    source = payload.get("source")
    if isinstance(source, dict) and isinstance(source.get("data"), str):
        encoded_values.append((source, source["data"]))
    native = payload.get("native_mask")
    if isinstance(native, dict):
        image = native.get("image")
        if isinstance(image, dict) and isinstance(image.get("data"), str):
            encoded_values.append((image, image["data"]))
    guide = payload.get("region_guide")
    if isinstance(guide, dict):
        image = guide.get("image")
        if isinstance(image, dict) and isinstance(image.get("data"), str):
            encoded_values.append((image, image["data"]))
    references = payload.get("references")
    if isinstance(references, list):
        for reference in references:
            if isinstance(reference, dict) and isinstance(reference.get("image"), dict):
                image = reference["image"]
                if isinstance(image.get("data"), str):
                    encoded_values.append((image, image["data"]))
    total = 0
    for container, encoded in encoded_values:
        if len(encoded) > 4 * ((max_image_bytes + 2) // 3):
            raise EditorWorkerProtocolError("editor worker image exceeds its bound")
        data = base64.b64decode(encoded, validate=True)
        if not 0 < len(data) <= max_image_bytes:
            raise EditorWorkerProtocolError("editor worker image exceeds its bound")
        total += len(data)
        container["data"] = data
    # The source is required; masks and references are optional wire parts whose
    # presence each backend validates against its capability (a Qwen request has none).
    if not encoded_values or encoded_values[0][0] is not source or total > max_request_body_bytes:
        raise EditorWorkerProtocolError("editor worker request body exceeds its bound")
    return payload


def _result_to_wire(result: EditorResult) -> dict[str, Any]:
    payload = result.model_dump(mode="python")
    if result.candidate is not None:
        payload["candidate"]["data"] = base64.b64encode(result.candidate.data).decode("ascii")
    return payload


def _decode_result_wire(payload: object, max_output_bytes: int) -> object:
    if not isinstance(payload, dict):
        return payload
    candidate = payload.get("candidate")
    if candidate is None:
        return payload
    if not isinstance(candidate, dict) or not isinstance(candidate.get("data"), str):
        raise EditorWorkerProtocolError("editor worker candidate is invalid")
    encoded = candidate["data"]
    if len(encoded) > 4 * ((max_output_bytes + 2) // 3):
        raise EditorWorkerProtocolError("editor worker candidate exceeds its bound")
    data = base64.b64decode(encoded, validate=True)
    if not 0 < len(data) <= max_output_bytes:
        raise EditorWorkerProtocolError("editor worker candidate exceeds its bound")
    candidate["data"] = data
    return payload


def _read_exact(stream: BinaryIO, size: int) -> bytes:
    data = bytearray()
    while len(data) < size:
        chunk = stream.read(min(size - len(data), 1024 * 1024))
        if not chunk:
            raise EditorWorkerProtocolError("editor worker closed an incomplete frame")
        data.extend(chunk)
    return bytes(data)


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise EditorWorkerProtocolError("duplicate editor worker JSON field")
        result[key] = value
    return result


def _reject_constant(_: str) -> None:
    raise EditorWorkerProtocolError("non-finite editor worker JSON value")


def _json_safe(value: object) -> object:
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (tuple, list, set, frozenset)):
        return [_json_safe(item) for item in value]
    return value
