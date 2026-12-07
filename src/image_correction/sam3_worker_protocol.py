"""Bounded JSON frames for a single owned SAM compute generation.

The wire contains typed request metadata and inline image/mask bytes only. Runtime
configuration is supplied by the trusted launcher, never by an inference caller.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import struct
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, BinaryIO

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded
from image_correction.wait_limits import UINT32_MAX

from .sam3_client import validate_sam_response
from .sam3_contracts import SamQueryResult, SamRequest, SamResponse, SamWorkItem

PROTOCOL_VERSION = "sam3-worker-1"
# Protocol-bound: the u32 length prefix (``!I``); the profile chooses the actual frame limit.
MAX_FRAME_BYTES = UINT32_MAX
MAX_BATCH_ITEMS = 32
# The adapter sizes outputs against this maximum-width generation field before the
# parent assigns the actual (smaller or equal) generation identifier.
MAX_GENERATION = 2**63 - 1


class WorkerProtocolError(RuntimeError):
    """A generation-fatal protocol violation with no untrusted error text."""


# Protocol-bound: a failure diagnostic names classes and a code only, never a message or
# payload: ``Class[:code][<-CauseClass]``.
_NAME = r"[A-Za-z_][A-Za-z0-9_]{0,63}"
_CODE = re.compile(r"[a-z_]{1,64}")
_DIAGNOSTIC = re.compile(rf"{_NAME}(?::[a-z_]{{1,64}})?(?:<-{_NAME})?")
UNNAMED_DIAGNOSTIC = "unnamed"


def failure_diagnostic(error: BaseException) -> str:
    """The class, bounded code and cause class of a failure, for operator logs only."""

    text = type(error).__name__
    code = getattr(error, "code", None)
    if isinstance(code, str) and _CODE.fullmatch(code):
        text += f":{code}"
    if error.__cause__ is not None:
        text += f"<-{type(error.__cause__).__name__}"
    return text if _DIAGNOSTIC.fullmatch(text) else UNNAMED_DIAGNOSTIC


def check_diagnostic(value: object) -> str:
    """A worker-sent diagnostic, refused unless it has the bounded name form."""

    if not isinstance(value, str) or not (
        value == UNNAMED_DIAGNOSTIC or _DIAGNOSTIC.fullmatch(value)
    ):
        raise WorkerProtocolError("worker failure diagnostic is invalid")
    return value


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise WorkerProtocolError("duplicate worker JSON field")
        result[key] = value
    return result


def _reject_constant(_: str) -> None:
    raise WorkerProtocolError("non-finite worker JSON value")


def encode_frame(payload: dict[str, Any], limit: int) -> bytes:
    validate_limit(limit)
    try:
        data = _canonical_json(payload)
    except (ValueError, TypeError, RecursionError) as error:
        raise WorkerProtocolError("worker payload is not bounded JSON") from error
    if not 0 < len(data) <= limit:
        raise WorkerProtocolError("worker frame exceeds its bound")
    return struct.pack("!I", len(data)) + data


def validate_limit(limit: int) -> None:
    if type(limit) is not int or not 1 <= limit <= MAX_FRAME_BYTES:
        raise ValueError("worker frame limit is outside the supported bound")


def write_frame(stream: BinaryIO, payload: dict[str, Any], limit: int) -> None:
    """Handle partial raw pipe writes without truncating a valid frame."""

    remaining = memoryview(encode_frame(payload, limit))
    while remaining:
        written = stream.write(remaining)
        if not written:
            raise WorkerProtocolError("worker output pipe closed")
        remaining = remaining[written:]


def _read_exact(stream: BinaryIO, size: int) -> bytes:
    data = bytearray()
    while len(data) < size:
        block = stream.read(min(size - len(data), 1024 * 1024))
        if not block:
            raise WorkerProtocolError("worker closed an incomplete frame")
        data.extend(block)
    return bytes(data)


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
        raise WorkerProtocolError("worker frame exceeds its bound")
    try:
        payload = loads_bounded(
            _read_exact(stream, size),
            object_pairs_hook=_unique_object,
            parse_constant=_reject_constant,
            max_depth=MAX_STORED_JSON_DEPTH,
        )
    except (ValueError, UnicodeError, RecursionError) as error:
        raise WorkerProtocolError("worker frame is invalid JSON") from error
    if not isinstance(payload, dict):
        raise WorkerProtocolError("worker frame must be an object")
    return payload


@dataclass(frozen=True, slots=True)
class WorkerResidencyReport:
    """Memory of a persistent worker, measured by the worker itself (warm-pool proof)."""

    rss_bytes: int
    cuda_reserved_bytes: int | None
    cuda_free_bytes: int | None
    cuda_total_bytes: int | None

    def as_wire(self) -> dict[str, int | None]:
        return {
            "rss_bytes": self.rss_bytes,
            "cuda_reserved_bytes": self.cuda_reserved_bytes,
            "cuda_free_bytes": self.cuda_free_bytes,
            "cuda_total_bytes": self.cuda_total_bytes,
        }


_REPORT_KEYS = frozenset(
    {"rss_bytes", "cuda_reserved_bytes", "cuda_free_bytes", "cuda_total_bytes"}
)


def report_frame(generation: int, report: WorkerResidencyReport | None) -> dict[str, Any]:
    """Build the frame a persistent worker sends after ``ready`` and after every result."""

    return envelope(generation, "report", report=None if report is None else report.as_wire())


def parse_report(payload: dict[str, Any], generation: int) -> WorkerResidencyReport | None:
    """Validate one ``report`` frame; ``None`` means the worker could not measure itself."""

    check_envelope(payload, generation, "report", {"report"})
    return residency_report_from_wire(payload["report"])


def residency_report_from_wire(raw: object) -> WorkerResidencyReport | None:
    """Validate the wire form of a residency report (shared by every persistent worker)."""

    if raw is None:
        return None
    if not isinstance(raw, dict) or set(raw) != _REPORT_KEYS:
        raise WorkerProtocolError("worker residency report is invalid")
    values = {name: raw[name] for name in sorted(_REPORT_KEYS)}
    if any(
        value is not None and (type(value) is not int or value < 0) for value in values.values()
    ):
        raise WorkerProtocolError("worker residency report values are invalid")
    cuda = (values["cuda_reserved_bytes"], values["cuda_free_bytes"], values["cuda_total_bytes"])
    if values["rss_bytes"] is None or values["rss_bytes"] <= 0:
        raise WorkerProtocolError("worker residency report has no resident size")
    if any(item is None for item in cuda) != all(item is None for item in cuda):
        raise WorkerProtocolError("worker residency report CUDA fields are incomplete")
    return WorkerResidencyReport(**values)


def check_envelope(payload: dict[str, Any], generation: int, kind: str, fields: set[str]) -> None:
    if (
        set(payload) != {"version", "generation", "kind"} | fields
        or payload["version"] != PROTOCOL_VERSION
        or type(payload["generation"]) is not int
        or payload["generation"] != generation
        or payload["kind"] != kind
    ):
        raise WorkerProtocolError("worker envelope identity mismatch")


def envelope(generation: int, kind: str, **fields: Any) -> dict[str, Any]:
    if type(generation) is not int or not 1 <= generation <= MAX_GENERATION:
        raise WorkerProtocolError("worker generation must be positive")
    return {"version": PROTOCOL_VERSION, "generation": generation, "kind": kind, **fields}


def bounded_responses(
    responses: Sequence[SamResponse],
    *,
    generation: int,
    max_response_bytes: int,
) -> tuple[SamResponse, ...]:
    """Fit complete query outcomes in one result frame without partial candidates.

    A candidate set is indivisible: returning only a prefix would hide the omitted
    instances.  Start from a compact, explicit ``resource_limited`` result for every
    query, then restore complete query results in stable request/query order while
    each canonical worker payload still fits.  This happens before frame encoding so
    an accepted model result cannot turn into a generic IPC failure merely because
    masks are large or numerous.
    """

    validate_limit(max_response_bytes)
    bounded = [
        response.model_copy(
            update={
                "results": tuple(
                    SamQueryResult(query_id=result.query_id, status="resource_limited")
                    for result in response.results
                )
            }
        )
        for response in responses
    ]
    budget = ResultPayloadBudget(generation, bounded, max_response_bytes)
    if budget.size > max_response_bytes:
        raise WorkerProtocolError("worker response budget cannot encode explicit outcomes")

    for response_index, response in enumerate(responses):
        current = bounded[response_index]
        results = list(current.results)
        for result_index, original in enumerate(response.results):
            if budget.admit(results[result_index], original):
                results[result_index] = original
        bounded[response_index] = current.model_copy(update={"results": tuple(results)})
    return tuple(bounded)


class ResultPayloadBudget:
    """Account for exact worker frame payload bytes as query slots are replaced."""

    def __init__(
        self, generation: int, responses: Sequence[SamResponse], max_response_bytes: int
    ) -> None:
        self.size = result_payload_size(generation, responses)
        self.max_response_bytes = max_response_bytes

    def admit(self, previous: SamQueryResult, replacement: SamQueryResult) -> bool:
        # Both results occupy the same JSON array slot. Commas and outer fields are fixed.
        try:
            previous_size = len(_canonical_json(previous.model_dump(mode="json")))
            replacement_size = len(_canonical_json(replacement.model_dump(mode="json")))
        except (ValueError, TypeError, RecursionError) as error:
            raise WorkerProtocolError("worker response is not bounded JSON") from error
        size = self.size - previous_size + replacement_size
        if size > self.max_response_bytes:
            return False
        self.size = size
        return True


def _canonical_json(payload: dict[str, Any]) -> bytes:
    return json.dumps(payload, separators=(",", ":"), allow_nan=False).encode("utf-8")


def result_payload_size(generation: int, responses: Sequence[SamResponse]) -> int:
    """Return the exact canonical JSON byte count for one worker result payload."""

    try:
        encoded = _canonical_json(
            envelope(
                generation,
                "result",
                responses=[response.model_dump(mode="json") for response in responses],
            ),
        )
    except (ValueError, TypeError, RecursionError) as error:
        raise WorkerProtocolError("worker response is not bounded JSON") from error
    return len(encoded)


def batch_payload(items: Sequence[SamWorkItem], generation: int) -> dict[str, Any]:
    if not 1 <= len(items) <= MAX_BATCH_ITEMS:
        raise WorkerProtocolError("worker batch size is invalid")
    identities = [item.request.request_id for item in items]
    if len(identities) != len(set(identities)):
        raise WorkerProtocolError("worker batch request identities are duplicated")
    return envelope(
        generation,
        "run",
        items=[
            {
                "request": item.request.model_dump(mode="json"),
                "image_base64": base64.b64encode(item.image_bytes).decode("ascii"),
            }
            for item in items
        ],
    )


def parse_batch(
    payload: dict[str, Any], generation: int, max_image_bytes: int
) -> tuple[SamWorkItem, ...]:
    check_envelope(payload, generation, "run", {"items"})
    raw_items = payload["items"]
    if not isinstance(raw_items, list) or not 1 <= len(raw_items) <= MAX_BATCH_ITEMS:
        raise WorkerProtocolError("worker batch size is invalid")
    items = []
    try:
        for raw in raw_items:
            if not isinstance(raw, dict) or set(raw) != {"request", "image_base64"}:
                raise WorkerProtocolError("worker item fields are invalid")
            encoded = raw["image_base64"]
            if not isinstance(encoded, str) or len(encoded) > ((max_image_bytes + 2) // 3) * 4:
                raise WorkerProtocolError("worker image exceeds its bound")
            image = base64.b64decode(encoded, validate=True)
            request = SamRequest.model_validate(raw["request"])
            if (
                not 0 < len(image) <= max_image_bytes
                or hashlib.sha256(image).hexdigest() != request.image_sha256
            ):
                raise WorkerProtocolError("worker image identity mismatch")
            items.append(SamWorkItem(request=request, image_bytes=image))
    except (ValueError, TypeError) as error:
        raise WorkerProtocolError("worker batch is invalid") from error
    identities = [item.request.request_id for item in items]
    if len(identities) != len(set(identities)):
        raise WorkerProtocolError("worker batch request identities are duplicated")
    return tuple(items)


def parse_responses(
    payload: dict[str, Any], generation: int, items: Sequence[SamWorkItem]
) -> tuple[SamResponse, ...]:
    check_envelope(payload, generation, "result", {"responses"})
    raw = payload["responses"]
    if not isinstance(raw, list) or len(raw) != len(items):
        raise WorkerProtocolError("worker result count mismatch")
    try:
        responses = tuple(SamResponse.model_validate(value) for value in raw)
        for response, item in zip(responses, items, strict=True):
            validate_sam_response(response, item.request)
    except (ValueError, RuntimeError) as error:
        raise WorkerProtocolError("worker response identity or data is invalid") from error
    return responses
