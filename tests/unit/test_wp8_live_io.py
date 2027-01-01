"""WP8 live I/O tests: loopback HTTP bounds, multipart parity and strict parsers.

Everything runs on CPU. HTTP responses come from ``httpx.MockTransport`` handlers and
scripted client doubles (labelled test doubles); no listener, model or provider runs.
The multipart and envelope round trips go through the real server-side readers.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import typing
from collections.abc import Iterator, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import httpx
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from starlette.requests import Request
from test_wp8_evaluation import main_unit, prepare, wp8_root  # noqa: F401  (fixture import)

import image_correction
from image_correction import correction_api, editor_service
from image_correction.correction_api import CorrectionApiLimits
from image_correction.correction_jobs import CorrectionJobState
from image_correction.correction_jobs_api import (
    CorrectionDeliverableDocument,
    CorrectionJobReceipt,
    CorrectionJobsApiLimits,
    CorrectionJobSubmissionEnvelope,
)
from image_correction.deliverable_label import (
    DELIVERABLE_LABELS,
    LABEL_AWAITING_REVIEW,
    LABEL_NOT_EDITED,
    LABEL_NOT_MET,
    LABEL_PASSED,
    LABEL_UNVERIFIED,
    DeliverableLabel,
)
from image_correction.editor_process import EditorStepTelemetry, _StepClock
from image_correction.evaluation_cases import load_evaluation_suite
from image_correction.job_queue import QueuePosition, QueueReceipt, queue_document
from image_correction.wp8_evaluation import case_unit_request
from image_correction.wp8_live_io import (
    MULTIPART_BOUNDARY,
    TELEMETRY_PHASES,
    TELEMETRY_SCHEMA,
    AdmissionFullError,
    HttpResponse,
    JobsApiError,
    JobsClient,
    LoopbackHttpClient,
    LoopbackTransportError,
    OperatorKind,
    OperatorOutcome,
    TelemetrySnapshot,
    WP8LiveError,
    encode_submission_multipart,
    error_code,
    fetch_telemetry,
    loopback_origin,
    parse_job_receipt,
    submission_metadata,
)
from image_correction.wp8_live_io import parse_operator_output as parse_bounded_operator_output
from image_correction.wp8_live_io import parse_telemetry as parse_bounded_telemetry
from tests.config_factories import make_correction_api_limits, queue_settings

WORKTREE = Path(__file__).resolve().parents[2]
PROPERTY = settings(database=None, derandomize=True, deadline=None, max_examples=150)
JOB = "wp8-t1-0123456789abcdef0123"
ETAG = "e" * 64
DIGEST = "d" * 64
BASE = "http://127.0.0.1:8070"
TEST_REPLY_BYTES = 65_536


def parse_telemetry(data: bytes) -> TelemetrySnapshot:
    return parse_bounded_telemetry(data, max_bytes=TEST_REPLY_BYTES)


def parse_operator_output(data: bytes, *, kind: OperatorKind, exit_code: int) -> OperatorOutcome:
    return parse_bounded_operator_output(
        data, kind=kind, exit_code=exit_code, max_bytes=TEST_REPLY_BYTES
    )


def test_suite_imports_this_worktree_source() -> None:
    assert Path(image_correction.__file__).resolve().is_relative_to(WORKTREE / "src")


def test_parity_constants_equal_the_server_code() -> None:
    assert MULTIPART_BOUNDARY.pattern == correction_api._BOUNDARY.pattern
    assert TELEMETRY_SCHEMA == editor_service.STEP_TELEMETRY_SCHEMA
    worker_fields = {item.name for item in dataclasses.fields(EditorStepTelemetry)}
    from image_correction import wp8_live_io

    assert worker_fields | {"slot"} == wp8_live_io._WORKER_KEYS
    assert set(CorrectionJobReceipt.model_fields) == (
        wp8_live_io._RECEIPT_KEYS
        | wp8_live_io._RECEIPT_OPTIONAL_VALUES.keys()
        | wp8_live_io._RECEIPT_OPTIONAL_OBJECTS
    )
    for name, allowed in wp8_live_io._RECEIPT_OPTIONAL_VALUES.items():
        annotation = CorrectionJobReceipt.model_fields[name].annotation
        literal = next(arg for arg in typing.get_args(annotation) if arg is not type(None))
        assert allowed == frozenset(typing.get_args(literal)), name
    assert {item.value for item in CorrectionJobState} == wp8_live_io._JOB_STATES
    document = CorrectionDeliverableDocument.model_fields
    assert set(document) == wp8_live_io._DELIVERABLE_KEYS
    assert frozenset(typing.get_args(document["kind"].annotation)) == (
        wp8_live_io._DELIVERABLE_KINDS
    )
    assert frozenset(typing.get_args(document["label"].annotation)) == DELIVERABLE_LABELS


def _drive_clock() -> Iterator[EditorStepTelemetry]:
    """Every phase the real step clock reports, in its lifecycle order."""

    clock = _StepClock()
    yield clock.snapshot(0, 1.0)
    clock = _StepClock(10.0)
    yield clock.snapshot(1, 11.0)
    clock.ready_at = 12.0
    yield clock.snapshot(1, 12.5)
    clock.step(13.0, 1, 1, 3)
    yield clock.snapshot(1, 13.5)
    clock.step(14.0, 2, 2, 3)
    clock.step(15.5, 3, 3, 3)
    yield clock.snapshot(1, 16.0)
    clock.result_at = 17.0
    clock.completed = True
    yield clock.snapshot(1, 17.5)
    clock.active = False
    yield clock.snapshot(1, 18.0)


def _route_payload(items: list[EditorStepTelemetry]) -> bytes:
    """The editor route's JSON exactly as ``step_telemetry_snapshot`` builds it."""

    return json.dumps(
        {
            "schema_version": editor_service.STEP_TELEMETRY_SCHEMA,
            "workers": [
                {"slot": slot, **dataclasses.asdict(item)} for slot, item in enumerate(items)
            ],
        }
    ).encode()


def test_telemetry_parser_accepts_every_real_clock_phase() -> None:
    snapshots = list(_drive_clock())
    assert [item.phase for item in snapshots] == [
        "idle",
        "starting",
        "loaded",
        "denoising",
        "decoding",
        "finishing",
        "idle",
    ]
    assert {item.phase for item in snapshots} == TELEMETRY_PHASES
    parsed = parse_telemetry(_route_payload(snapshots))
    assert [item.slot for item in parsed.workers] == list(range(len(snapshots)))
    decoding = parsed.by_slot()[4]
    assert decoding.steps_completed == 3 and decoding.total_steps == 3
    assert decoding.max_step_seconds == pytest.approx(1.5)
    assert not parsed.all_idle
    idle = parse_telemetry(_route_payload([snapshots[0], snapshots[-1]]))
    assert idle.all_idle
    assert not parse_telemetry(_route_payload([])).all_idle


def _worker(**changes: object) -> dict[str, object]:
    base: dict[str, object] = {"slot": 0, **dataclasses.asdict(list(_drive_clock())[3])}
    base.update(changes)
    return base


def _telemetry(*workers: Mapping[str, object], schema: str = TELEMETRY_SCHEMA) -> bytes:
    return json.dumps({"schema_version": schema, "workers": list(workers)}).encode()


@pytest.mark.parametrize(
    "payload",
    [
        _telemetry(_worker(), schema="editor-step-telemetry-v2"),
        b'{"schema_version":"editor-step-telemetry-v1","workers":[],"extra":1}',
        _telemetry(_worker(slot=True)),
        _telemetry(_worker(slot=-1)),
        _telemetry(_worker(slot=1024)),
        _telemetry(_worker(generation=1.0)),
        _telemetry(_worker(steps_completed=None)),
        _telemetry(_worker(phase="sampling")),
        _telemetry(_worker(completed=1)),
        _telemetry(_worker(call_step=0)),
        _telemetry(_worker(total_steps=65_537)),
        _telemetry(_worker(seconds_since_start=-0.5)),
        _telemetry(_worker(seconds_in_phase=3)),
        _telemetry(_worker(max_step_seconds="1.0")),
        _telemetry({**_worker(), "request_id": "leak"}),
        _telemetry({key: value for key, value in _worker().items() if key != "tail_seconds"}),
        _telemetry(_worker(), _worker()),
        b'{"schema_version":"editor-step-telemetry-v1","workers":[{"slot":0,"slot":1}]}',
        b'{"schema_version":"editor-step-telemetry-v1","workers":NaN}',
        b"[]",
        b"\xff",
    ],
    ids=[
        "schema",
        "extra-top-level",
        "bool-slot",
        "negative-slot",
        "slot-bound",
        "float-generation",
        "null-steps",
        "unknown-phase",
        "int-completed",
        "zero-call-step",
        "step-bound",
        "negative-time",
        "int-time",
        "string-time",
        "extra-worker-field",
        "missing-worker-field",
        "duplicate-slot",
        "duplicate-key",
        "non-finite",
        "not-object",
        "not-utf8",
    ],
)
def test_telemetry_parser_refuses_protocol_drift(payload: bytes) -> None:
    with pytest.raises(WP8LiveError):
        parse_telemetry(payload)


def test_telemetry_worker_list_and_bytes_are_bounded() -> None:
    workers = [_worker(slot=index) for index in range(65)]
    with pytest.raises(WP8LiveError, match="worker list"):
        parse_telemetry(_telemetry(*workers))
    with pytest.raises(WP8LiveError, match="strict bounded"):
        parse_telemetry(b" " * 65_537 + b"{}")


_SECONDS = st.one_of(st.none(), st.floats(min_value=0, max_value=1e6, allow_nan=False))
_STEPS = st.one_of(st.none(), st.integers(min_value=1, max_value=65_536))


@st.composite
def worker_payloads(draw: st.DrawFn, slot: int) -> dict[str, object]:
    return {
        "slot": slot,
        "generation": draw(st.integers(min_value=0, max_value=2**31)),
        "phase": draw(st.sampled_from(sorted(TELEMETRY_PHASES))),
        "steps_completed": draw(st.integers(min_value=0, max_value=65_536)),
        "call_step": draw(_STEPS),
        "total_steps": draw(_STEPS),
        "seconds_since_start": draw(_SECONDS),
        "seconds_in_phase": draw(_SECONDS),
        "startup_seconds": draw(_SECONDS),
        "first_step_seconds": draw(_SECONDS),
        "max_step_seconds": draw(_SECONDS),
        "mean_step_seconds": draw(_SECONDS),
        "tail_seconds": draw(_SECONDS),
        "completed": draw(st.booleans()),
    }


@st.composite
def telemetry_documents(draw: st.DrawFn) -> list[dict[str, object]]:
    slots = draw(st.lists(st.integers(min_value=0, max_value=1_023), max_size=6, unique=True))
    return [draw(worker_payloads(slot)) for slot in slots]


@PROPERTY
@given(workers=telemetry_documents())
def test_valid_telemetry_round_trips_exactly(workers: list[dict[str, object]]) -> None:
    parsed = parse_telemetry(_telemetry(*workers))
    expected = sorted(workers, key=lambda item: int(str(item["slot"])))
    assert [dataclasses.asdict(item) for item in parsed.workers] == expected


@PROPERTY
@given(
    workers=telemetry_documents().filter(bool),
    field=st.sampled_from(
        ["slot", "generation", "steps_completed", "call_step", "phase", "completed"]
    ),
    wrong=st.sampled_from([True, "1", 1.5, -1, [], {}]),
)
def test_mistyped_telemetry_fields_are_refused(
    workers: list[dict[str, object]], field: str, wrong: object
) -> None:
    """Invariant: a field outside its typed domain never yields a snapshot."""

    if field == "completed" and wrong is True:
        return  # a boolean is the completion flag's own domain
    target = dict(workers[0])
    target[field] = wrong
    with pytest.raises(WP8LiveError):
        parse_telemetry(_telemetry(target, *workers[1:]))


class _Scripted:
    """Labelled test double of the HTTP client: canned responses, recorded calls."""

    def __init__(self, *responses: HttpResponse | Exception) -> None:
        self.responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    def request(
        self,
        method: Literal["GET", "POST"],
        url: str,
        *,
        headers: Mapping[str, str],
        body: bytes | None,
        timeout_seconds: float,
        max_response_bytes: int,
    ) -> HttpResponse:
        self.calls.append(
            {
                "method": method,
                "url": url,
                "headers": dict(headers),
                "body": body,
                "timeout": timeout_seconds,
                "max": max_response_bytes,
            }
        )
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def test_fetch_telemetry_targets_the_owned_origin_and_requires_200() -> None:
    payload = _telemetry(_worker())
    http = _Scripted(
        HttpResponse(200, payload, "application/json"),
        HttpResponse(200, payload, "application/json"),
        HttpResponse(401, b'{"detail":"unauthorized"}', "application/json"),
    )
    origin = "http://127.0.0.1:8100"
    snapshot = fetch_telemetry(http, origin, timeout_seconds=2.5, max_bytes=len(payload))
    assert snapshot.workers[0].phase == "denoising"
    assert http.calls[0]["url"] == "http://127.0.0.1:8100/v1/step-telemetry"
    assert http.calls[0]["timeout"] == 2.5 and http.calls[0]["max"] == len(payload)
    with pytest.raises(WP8LiveError, match="step telemetry"):
        fetch_telemetry(http, origin, timeout_seconds=2.5, max_bytes=len(payload) - 1)
    with pytest.raises(WP8LiveError, match="HTTP 401"):
        fetch_telemetry(http, origin, timeout_seconds=2.5, max_bytes=len(payload))
    with pytest.raises(WP8LiveError, match="loopback"):
        fetch_telemetry(
            http, "http://example.com:8100", timeout_seconds=2.5, max_bytes=len(payload)
        )


@pytest.mark.parametrize(
    ("url", "origin"),
    [
        ("http://127.0.0.1:8070", "http://127.0.0.1:8070"),
        ("http://127.0.0.1:8070/", "http://127.0.0.1:8070"),
        ("http://[::1]:8100", "http://[::1]:8100"),
    ],
)
def test_loopback_origin_accepts_explicit_loopback_ports(url: str, origin: str) -> None:
    assert loopback_origin(url) == origin


@pytest.mark.parametrize(
    "url",
    [
        "https://127.0.0.1:8070",
        "http://localhost:8070",
        "http://127.0.0.2:8070",
        "http://127.0.0.1",
        "http://user:pw@127.0.0.1:8070",
        "http://127.0.0.1:8070/v1",
        "http://127.0.0.1:8070?q=1",
        "http://127.0.0.1:8070#f",
        "http://127.0.0.1:99999",
        "http://[::1",
    ],
)
def test_loopback_origin_refuses_everything_else(url: str) -> None:
    with pytest.raises(WP8LiveError):
        loopback_origin(url)


def test_loopback_origin_allows_a_path_only_when_asked() -> None:
    assert loopback_origin("http://127.0.0.1:8070/v1/x", allow_path=True) == BASE


def _client(handler: Any) -> LoopbackHttpClient:
    return LoopbackHttpClient(lambda: httpx.MockTransport(handler))


def _get(client: LoopbackHttpClient, *, bound: int = 64, timeout: float = 5.0) -> HttpResponse:
    return client.request(
        "GET",
        f"{BASE}/health",
        headers={"Accept": "application/json"},
        body=None,
        timeout_seconds=timeout,
        max_response_bytes=bound,
    )


def test_loopback_client_reads_bounded_identity_responses() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        # An iterator body stays a live stream, as a real transport's body does.
        return httpx.Response(
            200,
            content=iter([b'{"ok":', b"true}"]),
            headers={"content-type": "x/y", "content-length": "11"},
        )

    response = _get(_client(handler))
    assert response == HttpResponse(200, b'{"ok":true}', "x/y")
    assert seen[0].headers["accept-encoding"] == "identity"
    assert seen[0].headers["accept"] == "application/json"


@pytest.mark.parametrize(
    ("handler", "message"),
    [
        (
            lambda _r: httpx.Response(200, content=b"x", headers={"content-encoding": "gzip"}),
            "content-encoded",
        ),
        (
            lambda _r: httpx.Response(
                200, content=iter([b"x" * 65]), headers={"content-length": "65"}
            ),
            "exceeds its bound",
        ),
        (lambda _r: httpx.Response(200, content=iter([b"x" * 40, b"y" * 40])), "exceeds"),
        (lambda _r: httpx.Response(200, headers={"content-length": "-1"}), "exceeds"),
    ],
    ids=["encoded", "declared-length", "streamed-length", "malformed-length"],
)
def test_loopback_client_refuses_unbounded_or_encoded_bodies(handler: Any, message: str) -> None:
    with pytest.raises(LoopbackTransportError, match=message):
        _get(_client(handler))


def test_loopback_client_reports_only_the_transport_error_type() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("detail that must not leak")

    with pytest.raises(LoopbackTransportError) as caught:
        _get(_client(handler))
    assert str(caught.value) == "ConnectError"
    assert caught.value.__cause__ is None


def test_loopback_client_validates_its_own_arguments() -> None:
    client = _client(lambda _r: httpx.Response(200))
    with pytest.raises(WP8LiveError, match="timeout"):
        _get(client, timeout=float("nan"))
    with pytest.raises(WP8LiveError, match="bound"):
        _get(client, bound=0)
    with pytest.raises(WP8LiveError, match="loopback"):
        client.request(
            "GET",
            "http://192.168.0.2:8070/health",
            headers={},
            body=None,
            timeout_seconds=1.0,
            max_response_bytes=10,
        )


LIMITS = make_correction_api_limits(
    max_metadata_bytes=4_096,
    max_image_bytes=8_192,
    max_total_body_bytes=16_384,
    max_image_pixels=1_048_576,
    max_parts=4,
    max_deadline_seconds=600.0,
    cleanup_timeout_seconds=5.0,
)


def _server_read(content_type: str, body: bytes, *, chunk: int = 7) -> Any:
    """Decode with the real correction server multipart reader (Starlette request)."""

    pieces = [body[index : index + chunk] for index in range(0, len(body), chunk)] or [b""]
    messages = [
        {"type": "http.request", "body": piece, "more_body": index < len(pieces) - 1}
        for index, piece in enumerate(pieces)
    ]

    async def receive() -> dict[str, object]:
        return messages.pop(0)

    scope = {
        "type": "http",
        "method": "POST",
        "path": "/v1/correction/jobs",
        "query_string": b"",
        "headers": [(b"content-type", content_type.encode("latin-1"))],
    }
    return asyncio.run(correction_api._read_multipart(Request(scope, receive), LIMITS))


MEDIA = ("image/png", "image/jpeg", "image/webp")


@PROPERTY
@given(
    metadata=st.binary(min_size=1, max_size=300),
    source=st.binary(min_size=1, max_size=600),
    media=st.sampled_from(MEDIA),
    token=st.text(alphabet="0123456789abcdef", min_size=1, max_size=32),
    chunk=st.integers(min_value=1, max_value=97),
)
def test_multipart_round_trips_through_the_server_reader(
    metadata: bytes, source: bytes, media: str, token: str, chunk: int
) -> None:
    """Invariant: the server decodes exactly the two parts the harness encoded."""

    delimiter = f"--wp8-{token}".encode()
    if delimiter in metadata or delimiter in source:
        with pytest.raises(WP8LiveError, match="no multipart boundary"):
            encode_submission_multipart(
                metadata, source, media, limits=LIMITS, token_factory=lambda: token
            )
        return
    encoded = encode_submission_multipart(
        metadata, source, media, limits=LIMITS, token_factory=lambda: token
    )
    decoded_metadata, parts, media_types = _server_read(
        encoded.content_type, encoded.body, chunk=chunk
    )
    assert decoded_metadata == metadata
    assert parts == {"source": source}
    assert media_types == {"metadata": "application/json", "source": media}


def test_multipart_skips_a_boundary_that_occurs_in_the_payload() -> None:
    tokens = iter(["aa", "bb"])
    metadata = b'{"x":"--wp8-aa"}'
    encoded = encode_submission_multipart(
        metadata, b"\x89PNG", "image/png", limits=LIMITS, token_factory=lambda: next(tokens)
    )
    assert encoded.content_type == "multipart/form-data; boundary=wp8-bb"
    assert _server_read(encoded.content_type, encoded.body)[0] == metadata
    with pytest.raises(WP8LiveError, match="no multipart boundary"):
        encode_submission_multipart(
            metadata, b"\x89PNG", "image/png", limits=LIMITS, token_factory=lambda: "aa"
        )


@pytest.mark.parametrize(
    ("metadata", "source", "media", "limits", "token", "message"),
    [
        (b"{}", b"x", "image/gif", LIMITS, "aa", "media type"),
        (b"", b"x", "image/png", LIMITS, "aa", "metadata"),
        (b"x" * 4_097, b"x", "image/png", LIMITS, "aa", "metadata"),
        (b"{}", b"", "image/png", LIMITS, "aa", "source image"),
        (b"{}", b"x" * 8_193, "image/png", LIMITS, "aa", "source image"),
        (b"{}", b"x", "image/png", dataclasses.replace(LIMITS, max_parts=1), "aa", "parts"),
        (
            b"x" * 4_096,
            b"x" * 8_192,
            "image/png",
            dataclasses.replace(LIMITS, max_total_body_bytes=12_288),
            "aa",
            "body exceeds",
        ),
        (b"{}", b"x", "image/png", LIMITS, "a b", "boundary token"),
    ],
    ids=[
        "media",
        "empty-metadata",
        "metadata-bound",
        "empty-source",
        "source-bound",
        "parts",
        "total-bound",
        "token",
    ],
)
def test_multipart_checks_every_bound_before_a_request(
    metadata: bytes,
    source: bytes,
    media: str,
    limits: CorrectionApiLimits,
    token: str,
    message: str,
) -> None:
    with pytest.raises(WP8LiveError, match=message):
        encode_submission_multipart(
            metadata, source, media, limits=limits, token_factory=lambda: token
        )


def test_submission_metadata_round_trips_like_the_server(
    wp8_root: Path,  # noqa: F811
) -> None:
    run = prepare(wp8_root)
    suite = load_evaluation_suite(wp8_root, run.settings.suite.suite_path)
    unit = run.unit(main_unit("C01"))
    request = case_unit_request(suite.case("C01"), unit, run_id=run.run_id)
    encoded = submission_metadata(
        request, idempotency_key=unit.job_id, media_type="image/png", byte_count=1_234
    )
    envelope = CorrectionJobSubmissionEnvelope.model_validate_json(encoded)
    assert envelope.request == request and envelope.reference_bundle is None
    assert envelope.source_media_type == "image/png" and envelope.source_byte_count == 1_234
    assert envelope.idempotency_key == unit.job_id
    with pytest.raises(WP8LiveError, match="envelope is invalid"):
        submission_metadata(
            request, idempotency_key=unit.job_id, media_type="image/gif", byte_count=1
        )
    with pytest.raises(WP8LiveError, match="envelope is invalid"):
        submission_metadata(
            request, idempotency_key=unit.job_id, media_type="image/png", byte_count=0
        )


def _receipt(**changes: object) -> dict[str, object]:
    value = CorrectionJobReceipt(
        job_id=JOB,
        state=CorrectionJobState.QUEUED.value,
        reason_code=None,
        candidate_index=0,
        cancel_requested=False,
        etag=ETAG,
        version=1,
    ).model_dump(mode="json")
    value.update(changes)
    return value


def test_job_receipt_parser_accepts_the_server_model() -> None:
    receipt = parse_job_receipt(
        json.dumps(_receipt(reason_code="planning_failed", version=7)).encode(),
        expected_job_id=JOB,
        max_bytes=4_096,
    )
    assert receipt.state == "queued" and receipt.version == 7
    assert receipt.reason_code == "planning_failed" and receipt.etag == ETAG


def test_job_receipt_parser_accepts_the_optional_mode_fields() -> None:
    value = CorrectionJobReceipt(
        job_id=JOB,
        state=CorrectionJobState.QUEUED.value,
        reason_code=None,
        candidate_index=0,
        cancel_requested=False,
        etag=ETAG,
        version=1,
        effective_preservation_mode="pixel_exact",
        preservation_mode_source="request",
        candidate_review_mode="automatic",
    ).model_dump(mode="json")
    assert value["candidate_review_mode"] == "automatic"
    receipt = parse_job_receipt(json.dumps(value).encode(), expected_job_id=JOB, max_bytes=4_096)
    assert receipt.state == "queued"


def test_job_receipt_parser_accepts_the_server_clarification_and_refuses_malformed_ones() -> None:
    """R-260: the advisory question is part of the receipt protocol (wire version 1)."""

    good = {"schema_version": "1", "interpretation": "usable", "question": "Which colour?"}
    receipt = parse_job_receipt(
        json.dumps(_receipt(clarification=good)).encode(), expected_job_id=JOB, max_bytes=4_096
    )
    assert receipt.state == "queued"
    for bad in (
        None,
        "Which colour?",
        {},
        good | {"schema_version": "2"},
        good | {"interpretation": "maybe"},
        good | {"interpretation": ["usable"]},
        good | {"question": ""},
        good | {"question": 3},
        good | {"extra": 1},
        {key: value for key, value in good.items() if key != "question"},
    ):
        with pytest.raises(WP8LiveError, match="clarification"):
            parse_job_receipt(
                json.dumps(_receipt(clarification=bad)).encode(),
                expected_job_id=JOB,
                max_bytes=4_096,
            )


def _queue_block(started_at: datetime | None) -> dict[str, Any]:
    now = datetime(2026, 1, 1, tzinfo=UTC)
    receipt = QueueReceipt(
        job_id=JOB,
        actor_id="wp8-test-actor",
        request_sha256=DIGEST,
        state="waiting" if started_at is None else "claimed",
        accepted_at=now,
        expires_at=None,
        started_at=started_at,
        deadline_at=None,
        finished_at=None,
        reason=None,
        config_sha256=DIGEST,
    )
    return queue_document(QueuePosition(receipt, 1 if started_at is None else None, 3), now)


def test_job_receipt_parser_reads_version_zero_only_for_a_job_that_never_started() -> None:
    """``job-queue/1``: a waiting correction job has no store row, so its version is 0."""

    waiting = _queue_block(None)
    working = _queue_block(datetime(2026, 1, 1, tzinfo=UTC))

    def parse(**changes: object) -> int:
        body = json.dumps(_receipt(**changes)).encode()
        return parse_job_receipt(body, expected_job_id=JOB, max_bytes=4_096).version

    assert parse(queue=waiting, version=0) == 0
    assert parse(queue=working, version=1) == 1
    with pytest.raises(WP8LiveError, match="version"):
        parse(queue=working, version=0)
    for bad in (
        None,
        "waiting",
        {},
        waiting | {"contract": "job-queue/2"},
        {key: value for key, value in waiting.items() if key != "started_at"},
    ):
        with pytest.raises(WP8LiveError, match="queue"):
            parse(queue=bad, version=0)


@pytest.mark.parametrize(
    "name", ["effective_preservation_mode", "preservation_mode_source", "candidate_review_mode"]
)
@pytest.mark.parametrize("bad", [["semantic"], {"semantic": 1}, 1, None, True, ""])
def test_job_receipt_parser_refuses_a_non_string_optional_mode(name: str, bad: object) -> None:
    with pytest.raises(WP8LiveError, match=name):
        parse_job_receipt(
            json.dumps(_receipt(**{name: bad})).encode(), expected_job_id=JOB, max_bytes=4_096
        )


@pytest.mark.parametrize(
    "payload",
    [
        _receipt(candidate_review_mode="manual"),
        _receipt(effective_preservation_mode=3),
        _receipt(preservation_mode_source="env"),
        _receipt(job_id="wp8-t1-another"),
        _receipt(state="paused"),
        _receipt(reason_code="Bad Code"),
        _receipt(reason_code=7),
        _receipt(candidate_index=True),
        _receipt(candidate_index=-1),
        _receipt(candidate_index=1_025),
        _receipt(cancel_requested=0),
        _receipt(etag="E" * 64),
        _receipt(etag="e" * 63),
        _receipt(version=0),
        _receipt(version=False),
        {**_receipt(), "extra": 1},
        {key: value for key, value in _receipt().items() if key != "version"},
    ],
    ids=[
        "review-mode-value",
        "preservation-mode-type",
        "preservation-source-value",
        "other-job",
        "unknown-state",
        "reason-shape",
        "reason-type",
        "bool-index",
        "negative-index",
        "index-bound",
        "int-cancel",
        "etag-case",
        "etag-length",
        "zero-version",
        "bool-version",
        "extra-field",
        "missing-field",
    ],
)
def test_job_receipt_parser_refuses_drift(payload: dict[str, object]) -> None:
    with pytest.raises(WP8LiveError):
        parse_job_receipt(json.dumps(payload).encode(), expected_job_id=JOB, max_bytes=4_096)


_DELIVERABLE_LABELS_BY_NAME: dict[str, DeliverableLabel] = {
    LABEL_PASSED: DeliverableLabel(LABEL_PASSED),
    LABEL_UNVERIFIED: DeliverableLabel(LABEL_UNVERIFIED, ("composite_not_certified",)),
    LABEL_NOT_MET: DeliverableLabel(LABEL_NOT_MET, ("pass_gate_not_met",), ("R-1", "req.2")),
    LABEL_NOT_EDITED: DeliverableLabel(LABEL_NOT_EDITED, ("mask_free_best_effort",)),
    LABEL_AWAITING_REVIEW: DeliverableLabel(LABEL_AWAITING_REVIEW, ("awaiting_selection",)),
}


def _deliverable_document(label: str, kind: str = "raw_candidate") -> dict[str, object]:
    return CorrectionDeliverableDocument.model_validate(
        {"kind": kind, "sha256": DIGEST, **_DELIVERABLE_LABELS_BY_NAME[label].record()}
    ).model_dump(mode="json")


def _receipt_bytes(**changes: object) -> bytes:
    return json.dumps(_receipt(**changes)).encode()


def test_deliverable_fixture_covers_every_label() -> None:
    assert set(_DELIVERABLE_LABELS_BY_NAME) == DELIVERABLE_LABELS


@pytest.mark.parametrize("label", sorted(DELIVERABLE_LABELS))
@pytest.mark.parametrize("kind", ["source", "raw_candidate", "composite_candidate"])
def test_job_receipt_parser_accepts_a_server_deliverable(label: str, kind: str) -> None:
    value = CorrectionJobReceipt(
        job_id=JOB,
        state=CorrectionJobState.COMPLETED_UNVERIFIED.value,
        reason_code=None,
        candidate_index=0,
        cancel_requested=False,
        etag=ETAG,
        version=3,
        deliverable=CorrectionDeliverableDocument.model_validate(
            _deliverable_document(label, kind)
        ),
    ).model_dump(mode="json")
    assert value["deliverable"] == _deliverable_document(label, kind)
    receipt = parse_job_receipt(json.dumps(value).encode(), expected_job_id=JOB, max_bytes=4_096)
    assert receipt.state == "completed_unverified" and receipt.version == 3


def test_job_receipt_parser_accepts_an_absent_deliverable() -> None:
    assert "deliverable" not in _receipt()
    parse_job_receipt(_receipt_bytes(), expected_job_id=JOB, max_bytes=4_096)


def _without(document: dict[str, object], key: str) -> dict[str, object]:
    return {name: item for name, item in document.items() if name != key}


@pytest.mark.parametrize(
    "bad",
    [
        None,
        [],
        "unverified",
        7,
        {**_deliverable_document(LABEL_UNVERIFIED), "extra": 1},
        _without(_deliverable_document(LABEL_UNVERIFIED), "kind"),
        _without(_deliverable_document(LABEL_UNVERIFIED), "sha256"),
        _without(_deliverable_document(LABEL_UNVERIFIED), "label"),
        _without(_deliverable_document(LABEL_UNVERIFIED), "reason_codes"),
        _without(_deliverable_document(LABEL_NOT_MET), "unmet_requirement_ids"),
        {**_deliverable_document(LABEL_UNVERIFIED), "kind": "generation"},
        {**_deliverable_document(LABEL_UNVERIFIED), "kind": 1},
        {**_deliverable_document(LABEL_UNVERIFIED), "sha256": "D" * 64},
        {**_deliverable_document(LABEL_UNVERIFIED), "sha256": "d" * 63},
        {**_deliverable_document(LABEL_UNVERIFIED), "sha256": None},
        {**_deliverable_document(LABEL_UNVERIFIED), "label": "verified"},
        {**_deliverable_document(LABEL_UNVERIFIED), "label": "Passed"},
        {**_deliverable_document(LABEL_UNVERIFIED), "label": ["unverified"]},
        {**_deliverable_document(LABEL_UNVERIFIED), "reason_codes": "composite_not_certified"},
        {**_deliverable_document(LABEL_UNVERIFIED), "reason_codes": [1]},
        {**_deliverable_document(LABEL_UNVERIFIED), "reason_codes": ["Bad Code"]},
        {**_deliverable_document(LABEL_UNVERIFIED), "reason_codes": ["a", "a"]},
        {**_deliverable_document(LABEL_UNVERIFIED), "reason_codes": []},
        {**_deliverable_document(LABEL_UNVERIFIED), "unmet_requirement_ids": ["R-1"]},
        {**_deliverable_document(LABEL_NOT_MET), "unmet_requirement_ids": "R-1"},
        {**_deliverable_document(LABEL_NOT_MET), "unmet_requirement_ids": [None]},
        {**_deliverable_document(LABEL_NOT_MET), "unmet_requirement_ids": ["bad id"]},
        {**_deliverable_document(LABEL_NOT_MET), "unmet_requirement_ids": []},
        {**_deliverable_document(LABEL_PASSED), "reason_codes": ["composite_not_certified"]},
        {**_deliverable_document(LABEL_PASSED), "unmet_requirement_ids": ["R-1"]},
    ],
    ids=[
        "null",
        "list",
        "string",
        "int",
        "extra-key",
        "missing-kind",
        "missing-sha256",
        "missing-label",
        "missing-reasons",
        "missing-unmet",
        "unknown-kind",
        "kind-type",
        "sha256-case",
        "sha256-length",
        "sha256-type",
        "unknown-label",
        "label-case",
        "label-type",
        "reasons-string",
        "reasons-item-type",
        "reasons-grammar",
        "reasons-duplicate",
        "unverified-without-reason",
        "unverified-with-unmet",
        "unmet-string",
        "unmet-item-type",
        "unmet-grammar",
        "not-met-without-unmet",
        "passed-with-reason",
        "passed-with-unmet",
    ],
)
def test_job_receipt_parser_refuses_a_malformed_deliverable(bad: object) -> None:
    with pytest.raises(WP8LiveError, match="deliverable is invalid"):
        parse_job_receipt(_receipt_bytes(deliverable=bad), expected_job_id=JOB, max_bytes=65_536)


def test_job_receipt_size_is_bounded() -> None:
    with pytest.raises(WP8LiveError, match="strict bounded"):
        parse_job_receipt(json.dumps(_receipt()).encode(), expected_job_id=JOB, max_bytes=32)


@pytest.mark.parametrize(
    ("body", "code"),
    [
        (b'{"error":"correction_job_not_found"}', "correction_job_not_found"),
        (b'{"error":"Not Found"}', None),
        (b'{"error":"x","detail":"y"}', None),
        (b'{"detail":"unauthorized"}', None),
        (b"<html>", None),
        (b'{"error":"' + b"x" * 5_000 + b'"}', None),
    ],
)
def test_error_code_reads_only_the_protocol_shape(body: bytes, code: str | None) -> None:
    assert error_code(body) == code


JOBS_LIMITS = CorrectionJobsApiLimits(
    multipart=LIMITS,
    max_response_bytes=65_536,
    max_concurrent_jobs=2,
    queue=queue_settings(),
    request_timeout_seconds=30.0,
    shutdown_timeout_seconds=5.0,
    allowed_origins=(),
    trusted_gateway_required=False,
    development_actor_id="wp8-test-actor",
)


def _ok(status: int, **changes: object) -> HttpResponse:
    return HttpResponse(status, json.dumps(_receipt(**changes)).encode(), "application/json")


def _error(status: int, code: str) -> HttpResponse:
    return HttpResponse(status, json.dumps({"error": code}).encode(), "application/json")


def test_jobs_client_maps_each_route_and_status() -> None:
    http = _Scripted(
        _ok(202),
        _ok(200),
        _error(429, "correction_queue_full"),
        _ok(200, state="awaiting_plan_review"),
        _error(404, "correction_job_not_found"),
        _ok(202, state="candidate_queued"),
        _ok(200, state="completed"),
        _ok(202, state="candidate_running", cancel_requested=True),
        _error(409, "plan_review_conflict"),
        _ok(200, state="candidate_queued"),
    )
    client = JobsClient(http, BASE, JOBS_LIMITS, local_timeout_seconds=2.0)
    body = encode_submission_multipart(b"{}", b"x", "image/png", limits=LIMITS)
    assert client.submit(body, job_id=JOB)[1] is True
    assert client.submit(body, job_id=JOB)[1] is False
    with pytest.raises(AdmissionFullError) as full:
        client.submit(body, job_id=JOB)
    assert full.value.status == 429 and full.value.code == "correction_queue_full"
    status = client.status(JOB)
    assert status is not None and status.state == "awaiting_plan_review"
    assert client.status(JOB) is None
    assert client.plan_review(JOB, authorization_id="a-1", expected_etag=ETAG).state == (
        "candidate_queued"
    )
    assert client.candidate_review(JOB, decision="accept", expected_etag=ETAG).state == "completed"
    assert client.cancel(JOB, expected_etag=ETAG).cancel_requested is True
    with pytest.raises(JobsApiError) as conflict:
        client.plan_review(JOB, authorization_id="a-1", expected_etag=ETAG)
    assert conflict.value.code == "plan_review_conflict"
    # Plan review is asynchronous: only 202 is the protocol's success.
    with pytest.raises(JobsApiError):
        client.plan_review(JOB, authorization_id="a-1", expected_etag=ETAG)
    urls = [(call["method"], call["url"]) for call in http.calls]
    assert urls[0] == ("POST", f"{BASE}/v1/correction/jobs")
    assert urls[3] == ("GET", f"{BASE}/v1/correction/jobs/{JOB}")
    assert urls[5] == ("POST", f"{BASE}/v1/correction/jobs/{JOB}/plan-review")
    assert urls[6] == ("POST", f"{BASE}/v1/correction/jobs/{JOB}/candidate-review")
    assert urls[7] == ("POST", f"{BASE}/v1/correction/jobs/{JOB}/cancel")
    assert http.calls[0]["headers"]["Content-Type"] == body.content_type
    assert http.calls[0]["body"] == body.body
    assert json.loads(http.calls[5]["body"]) == {"authorization_id": "a-1", "expected_etag": ETAG}
    assert json.loads(http.calls[6]["body"]) == {"decision": "accept", "expected_etag": ETAG}
    assert http.calls[5]["headers"]["Content-Type"] == "application/json"
    assert {call["timeout"] for call in http.calls} == {32.0}
    assert {call["max"] for call in http.calls} == {65_536}


def test_jobs_client_refuses_unsafe_ids_other_404s_and_foreign_receipts() -> None:
    http = _Scripted(_error(404, "not_found"), _ok(200, job_id="wp8-t1-other"))
    client = JobsClient(http, BASE, JOBS_LIMITS, local_timeout_seconds=2.0)
    with pytest.raises(WP8LiveError, match="path segment"):
        client.status("../jobs")
    with pytest.raises(JobsApiError) as missing:
        client.status(JOB)
    assert missing.value.status == 404 and missing.value.code == "not_found"
    with pytest.raises(WP8LiveError, match="another job"):
        client.status(JOB)
    with pytest.raises(WP8LiveError, match="loopback"):
        JobsClient(http, "http://127.0.0.1:8070/v1", JOBS_LIMITS, local_timeout_seconds=1.0)


def _register_line(**changes: object) -> bytes:
    value: dict[str, object] = {
        "status": "registered",
        "job_id": JOB,
        "authorization_id": f"{JOB}-authorization",
        "created": True,
        "model_or_editor_invoked": False,
    }
    value.update(changes)
    return (json.dumps(value, sort_keys=True) + "\n").encode()


def _fork_line(**changes: object) -> bytes:
    value: dict[str, object] = {
        "status": "imported",
        "child_job_id": JOB,
        "child_etag": ETAG,
        "child_state": "awaiting_plan_review",
        "review_bundle_sha256": DIGEST,
        "plan_sha256": DIGEST,
        "semantic_content_sha256": DIGEST,
        "lineage_sha256": DIGEST,
        "created": False,
        "model_or_editor_invoked": False,
    }
    value.update(changes)
    return (json.dumps(value, sort_keys=True) + "\r\n").encode()


def test_operator_output_parser_accepts_the_cli_lines() -> None:
    data = _register_line()
    exact = parse_bounded_operator_output(data, kind="register", exit_code=0, max_bytes=len(data))
    short = parse_bounded_operator_output(
        data, kind="register", exit_code=0, max_bytes=len(data) - 1
    )
    assert exact.status == "succeeded"
    assert short.status == "unresolved"
    register = parse_operator_output(_register_line(), kind="register", exit_code=0)
    assert register.status == "succeeded" and register.payload is not None
    assert register.payload["authorization_id"] == f"{JOB}-authorization"
    fork = parse_operator_output(_fork_line(), kind="fork", exit_code=0)
    assert fork.status == "succeeded" and fork.payload is not None
    assert fork.payload["child_state"] == "awaiting_plan_review"
    failed = json.dumps({"status": "failed", "reason": "correction_review_fork"}) + "\n"
    assert parse_operator_output(failed.encode(), kind="fork", exit_code=2).status == "refused"
    failed = json.dumps({"status": "failed", "reason": "correction_review_registration"})
    assert parse_operator_output(failed.encode(), kind="register", exit_code=2).status == "refused"


@pytest.mark.parametrize(
    ("data", "kind", "exit_code"),
    [
        (_register_line(), "register", 1),
        (_register_line(), "fork", 0),
        (_register_line(status="imported"), "register", 0),
        (_register_line(model_or_editor_invoked=True), "register", 0),
        (_register_line(created=1), "register", 0),
        (_register_line(job_id=""), "register", 0),
        (_register_line(extra="x"), "register", 0),
        (_register_line() + _register_line(), "register", 0),
        (b"warning\n" + _register_line(), "register", 0),
        (_fork_line(plan_sha256="x" * 64), "fork", 0),
        (_fork_line(child_etag=None), "fork", 0),
        (
            json.dumps({"status": "failed", "reason": "correction_review_registration"}).encode(),
            "fork",
            2,
        ),
        (json.dumps({"status": "failed", "reason": "other"}).encode(), "register", 2),
        (b"", "register", 0),
        (b"\n", "register", 0),
        (b"x" * 65_537, "register", 0),
        (b"not json\n", "register", 0),
    ],
    ids=[
        "exit-1",
        "wrong-kind",
        "wrong-status",
        "model-invoked",
        "int-created",
        "empty-field",
        "extra-field",
        "two-lines",
        "noise-line",
        "non-hex-digest",
        "null-etag",
        "other-refusal",
        "unknown-refusal",
        "empty",
        "blank-line",
        "oversized",
        "not-json",
    ],
)
def test_operator_output_parser_marks_drift_unresolved(
    data: bytes, kind: Literal["register", "fork"], exit_code: int
) -> None:
    assert parse_operator_output(data, kind=kind, exit_code=exit_code).status == "unresolved"
