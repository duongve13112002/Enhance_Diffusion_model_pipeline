"""Loopback HTTP, multipart encoding and strict parsers of the WP8 live harness.

Every request targets an owned, plain-HTTP loopback listener whose origin the run's
generated profile validated (no credentials, proxies, redirects or content encodings).
Responses are read under a byte bound and a wall deadline. Every parser here is strict:
it refuses unknown, missing or mistyped fields instead of guessing, so a protocol drift
stops the harness rather than producing a success-shaped record.
"""

from __future__ import annotations

import json
import math
import re
import secrets
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Literal, Protocol
from urllib.parse import urlsplit

import httpx

from image_correction.contracts import CorrectionRequest, CorrectionRequestV06
from image_correction.correction_api import CorrectionApiLimits
from image_correction.correction_jobs import CorrectionJobState
from image_correction.correction_jobs_api import (
    CorrectionJobsApiLimits,
    CorrectionJobSubmissionEnvelope,
)
from image_correction.deliverable_label import DeliverableLabel
from image_correction.job_queue import QUEUE_CONTRACT
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded
from image_correction.wait_limits import bounded_wait
from image_correction.wp8_contracts import WP8ContractError, load_strict_json

# Protocol-bound reason codes the live harness writes into receipts and phase records.
RUNTIME_BUDGET_EXHAUSTED = "runtime_budget_exhausted"
RESOURCE_ADMISSION = "resource_admission"
RESOURCE_RELEASE_UNVERIFIED = "resource_release_unverified"
OWNED_CLEANUP_UNVERIFIED = "owned_cleanup_unverified"
OWNED_PORT_IN_USE = "owned_port_in_use"
OWNED_SERVICE_EXITED = "owned_service_exited"
OWNED_SERVICE_NOT_READY = "owned_service_not_ready"
OWNED_SERVICE_UNVERIFIED = "owned_service_unverified"
OWNED_SERVICE_LAUNCH_FAILED = "owned_service_launch_failed"
DISPATCH_INTERRUPTED = "dispatch_interrupted"
JOB_CHANGED_AFTER_REVIEW = "job_changed_after_review"
PLAN_REVIEW_REGISTRATION_REFUSED = "plan_review_registration_refused"
PLAN_REVIEW_FORK_REFUSED = "plan_review_fork_refused"
PLAN_REVIEW_DISPATCH_REFUSED = "plan_review_dispatch_refused"
PLAN_REVIEW_DISPATCH_AMBIGUOUS = "plan_review_dispatch_ambiguous"
WATCHDOG_ESCALATED = "watchdog_escalated"
STEP_TELEMETRY_UNAVAILABLE = "step_telemetry_unavailable"
JOB_STATUS_UNAVAILABLE = "job_status_unavailable"
CALIBRATION_INTERRUPTED = "calibration_interrupted"
CALIBRATION_INCOMPLETE = "calibration_incomplete"
JOB_DEADLINE_INSUFFICIENT = "job_deadline_insufficient"
DURABLE_CANDIDATE_RESUME_PENDING = "durable_candidate_resume_pending"
DURABLE_JOB_RESUME_PENDING = "durable_job_resume_pending"
FOREIGN_DURABLE_JOB = "foreign_durable_job"
PLAN_BUNDLE_INVALID = "plan_bundle_invalid"
CANDIDATE_ARTIFACT_INVALID = "candidate_artifact_invalid"
REVIEWER_PACKET_INVALID = "reviewer_packet_invalid"
OPERATOR_COMMAND_UNRESOLVED = "operator_command_unresolved"
PLANNING_UNRESOLVED = "planning_unresolved"

# Parity copies of server protocol constants; tests compare them with the server code.
MULTIPART_BOUNDARY = re.compile(rb"[0-9A-Za-z'()+_,./:=?-]{1,70}")
TELEMETRY_SCHEMA = "editor-step-telemetry-v1"
TELEMETRY_PHASES = frozenset({"idle", "starting", "loaded", "denoising", "decoding", "finishing"})
# Bounded parser limits (protocol-bound).
MAX_TELEMETRY_WORKERS = 64
MAX_TELEMETRY_SLOT = 1_023
MAX_TELEMETRY_STEPS = 65_536
MAX_TELEMETRY_GENERATION = 2**31
MAX_CANDIDATE_INDEX = 1_024
MAX_ERROR_BODY_BYTES = 4_096
MAX_BOUNDARY_ATTEMPTS = 4
_SOURCE_FILENAMES: Mapping[str, str] = {
    "image/png": "source.png",
    "image/jpeg": "source.jpg",
    "image/webp": "source.webp",
}
_JOB_SEGMENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_REASON = re.compile(r"^[a-z0-9][a-z0-9_.:-]{0,127}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_JOB_STATES = frozenset(item.value for item in CorrectionJobState)


class WP8LiveError(RuntimeError):
    """A live WP8 step cannot continue without weakening a gate."""


class InfrastructureStopError(WP8LiveError):
    """Stop the whole phase: an owned resource or protocol is in an unknown state."""

    def __init__(self, reason_code: str, message: str) -> None:
        super().__init__(f"{reason_code}: {message}")
        self.reason_code = reason_code


class LoopbackTransportError(WP8LiveError):
    """The request's outcome is unknown (connect, read, bound or deadline failure)."""


class JobsApiError(WP8LiveError):
    """The correction jobs API answered with a non-success status."""

    def __init__(self, status: int, code: str | None) -> None:
        super().__init__(f"correction jobs API returned {status} ({code or 'no code'})")
        self.status = status
        self.code = code


class AdmissionFullError(JobsApiError):
    """HTTP 429: the service's bounded admission queue is full."""


def loopback_origin(url: str, *, allow_path: bool = False) -> str:
    """Return ``http://host:port`` of an explicit-port loopback URL or refuse it."""

    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError as error:
        raise WP8LiveError("loopback URL is malformed") from error
    if (
        parsed.scheme != "http"
        or parsed.hostname not in {"127.0.0.1", "::1"}
        or port is None
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or (not allow_path and parsed.path not in {"", "/"})
    ):
        raise WP8LiveError("the harness talks only to plain loopback origins with a port")
    host = "[::1]" if parsed.hostname == "::1" else "127.0.0.1"
    return f"http://{host}:{port}"


@dataclass(frozen=True, slots=True)
class HttpResponse:
    status: int
    body: bytes
    content_type: str | None


class HttpClient(Protocol):
    def request(
        self,
        method: Literal["GET", "POST"],
        url: str,
        *,
        headers: Mapping[str, str],
        body: bytes | None,
        timeout_seconds: float,
        max_response_bytes: int,
    ) -> HttpResponse: ...


class LoopbackHttpClient:
    """Bounded loopback HTTP: no environment proxies, redirects, retries or encodings."""

    def __init__(self, transport_factory: Callable[[], httpx.BaseTransport] | None = None) -> None:
        self._factory = transport_factory or (lambda: httpx.HTTPTransport(trust_env=False))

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
        loopback_origin(url, allow_path=True)
        if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
            raise WP8LiveError("loopback request timeout must be positive and finite")
        if max_response_bytes < 1:
            raise WP8LiveError("loopback response bound must be positive")
        deadline = time.monotonic() + timeout_seconds
        try:
            with (
                httpx.Client(
                    transport=self._factory(),
                    trust_env=False,
                    follow_redirects=False,
                    timeout=httpx.Timeout(bounded_wait(timeout_seconds)),
                ) as client,
                client.stream(
                    method,
                    url,
                    headers={**dict(headers), "Accept-Encoding": "identity"},
                    content=body,
                ) as response,
            ):
                if response.headers.get("content-encoding", "identity").casefold() != "identity":
                    raise LoopbackTransportError("loopback response is content-encoded")
                declared = response.headers.get("content-length")
                if declared is not None and (
                    not declared.isdigit() or int(declared) > max_response_bytes
                ):
                    raise LoopbackTransportError("loopback response exceeds its bound")
                data = bytearray()
                for chunk in response.iter_raw():
                    data.extend(chunk)
                    if len(data) > max_response_bytes:
                        raise LoopbackTransportError("loopback response exceeds its bound")
                    if time.monotonic() > deadline:
                        raise LoopbackTransportError("loopback response exceeded its deadline")
                return HttpResponse(
                    response.status_code, bytes(data), response.headers.get("content-type")
                )
        except (httpx.HTTPError, httpx.StreamError) as error:
            # The type name only: an exception text may echo request details.
            raise LoopbackTransportError(type(error).__name__) from None


@dataclass(frozen=True, slots=True)
class MultipartBody:
    content_type: str
    body: bytes


def encode_submission_multipart(
    metadata: bytes,
    source: bytes,
    media_type: str,
    *,
    limits: CorrectionApiLimits,
    token_factory: Callable[[], str] = lambda: secrets.token_hex(16),
) -> MultipartBody:
    """Encode the exact two-part form the correction jobs API accepts.

    The parts are ``metadata`` (``application/json``) then ``source``; each carries only
    the content-disposition and content-type headers. The boundary is random and never
    occurs in either payload; every configured bound is checked before any request.
    """

    filename = _SOURCE_FILENAMES.get(media_type)
    if filename is None:
        raise WP8LiveError("source media type is not an accepted image type")
    if not 0 < len(metadata) <= limits.max_metadata_bytes:
        raise WP8LiveError("submission metadata exceeds the service bound")
    if not 0 < len(source) <= limits.max_image_bytes:
        raise WP8LiveError("source image exceeds the service bound")
    if limits.max_parts < 2:
        raise WP8LiveError("the service admits fewer multipart parts than a submission needs")
    for _ in range(MAX_BOUNDARY_ATTEMPTS):
        boundary = f"wp8-{token_factory()}".encode("ascii")
        if MULTIPART_BOUNDARY.fullmatch(boundary) is None:
            raise WP8LiveError("multipart boundary token is invalid")
        delimiter = b"--" + boundary
        if delimiter in metadata or delimiter in source:
            continue
        parts = (
            ("metadata", "metadata.json", "application/json", metadata),
            ("source", filename, media_type, source),
        )
        chunks: list[bytes] = []
        for name, part_filename, part_type, payload in parts:
            disposition = f'form-data; name="{name}"; filename="{part_filename}"'
            chunks.append(
                delimiter
                + b"\r\n"
                + f"Content-Disposition: {disposition}".encode("ascii")
                + b"\r\n"
                + f"Content-Type: {part_type}".encode("ascii")
                + b"\r\n\r\n"
                + payload
                + b"\r\n"
            )
        chunks.append(delimiter + b"--\r\n")
        body = b"".join(chunks)
        if len(body) > limits.max_total_body_bytes:
            raise WP8LiveError("submission body exceeds the service bound")
        return MultipartBody(f"multipart/form-data; boundary={boundary.decode('ascii')}", body)
    raise WP8LiveError("no multipart boundary avoided the payload bytes")


def submission_metadata(
    request: CorrectionRequest | CorrectionRequestV06,
    *,
    idempotency_key: str,
    media_type: str,
    byte_count: int,
) -> bytes:
    """Serialize the submission envelope and prove it round-trips like the server."""

    try:
        envelope = CorrectionJobSubmissionEnvelope.model_validate(
            {
                "idempotency_key": idempotency_key,
                "request": request,
                "reference_bundle": None,
                "source_media_type": media_type,
                "source_byte_count": byte_count,
            }
        )
        encoded = envelope.model_dump_json().encode("utf-8")
        reread = CorrectionJobSubmissionEnvelope.model_validate(
            loads_bounded(encoded, max_depth=MAX_STORED_JSON_DEPTH)
        )
    except ValueError as error:
        raise WP8LiveError("submission envelope is invalid") from error
    if reread != envelope:
        raise WP8LiveError("submission envelope does not round-trip")
    return encoded


@dataclass(frozen=True, slots=True)
class JobReceipt:
    job_id: str
    state: str
    reason_code: str | None
    candidate_index: int
    cancel_requested: bool
    etag: str
    version: int


_RECEIPT_KEYS = frozenset(
    {"job_id", "state", "reason_code", "candidate_index", "cancel_requested", "etag", "version"}
)
# The server omits these when unset (exclude_if None); when present they must be valid.
_RECEIPT_OPTIONAL_VALUES: dict[str, frozenset[str]] = {
    "effective_preservation_mode": frozenset({"semantic", "pixel_exact"}),
    "preservation_mode_source": frozenset({"request", "deployment_default"}),
    "candidate_review_mode": frozenset({"automatic", "always_review", "policy_selectable"}),
}
# Decision 321(3): a labelled partial result is an object whose ``passed`` is the constant
# false. The diagnostic suite never asks for one, so the parser only checks that shape.
# ``deliverable`` (decisions 375 and 382) is checked field by field in ``_check_deliverable``.
_RECEIPT_OPTIONAL_OBJECTS = frozenset(
    {"partial_result", "deliverable", "licence", "licence_unreadable", "clarification", "queue"}
)
# R-260: the planner's advisory question (wire version "1"); the vocabulary is the server's.
_CLARIFICATION_INTERPRETATIONS = frozenset({"usable", "none"})
# Parity copies of ``CorrectionDeliverableDocument``; tests compare them with the server model.
_DELIVERABLE_KEYS = frozenset({"kind", "sha256", "label", "reason_codes", "unmet_requirement_ids"})
_DELIVERABLE_KINDS = frozenset(
    {"source", "raw_candidate", "composite_candidate", "restored_candidate"}
)


def _strict_object(data: bytes, *, max_bytes: int, label: str) -> dict[str, object]:
    try:
        value = load_strict_json(data, max_bytes=max_bytes)
    except WP8ContractError as error:
        raise WP8LiveError(f"{label} is not strict bounded JSON") from error
    if not isinstance(value, dict):
        raise WP8LiveError(f"{label} is not a JSON object")
    return value


def _bounded_int(value: object, low: int, high: int) -> int | None:
    """The value when it is a real int (never a bool) within [low, high], else None."""

    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        return None
    return value


def _check_deliverable(value: object) -> None:
    """Refuse a receipt ``deliverable`` that is not exactly what the server writes.

    The shape is the server model's; the label (the closed decision 382 vocabulary), its
    reason tokens and its unmet ids are then rebuilt through the shared ``DeliverableLabel``,
    so a ``passed`` with a reason or a ``not_met`` without an unmet id (which the server
    never sends) is refused too.
    """

    if not isinstance(value, dict) or set(value) != _DELIVERABLE_KEYS:
        raise WP8LiveError("job receipt deliverable is invalid")
    kind, sha256, label = value["kind"], value["sha256"], value["label"]
    reasons, unmet = value["reason_codes"], value["unmet_requirement_ids"]
    if (
        not isinstance(kind, str)
        or kind not in _DELIVERABLE_KINDS
        or not isinstance(sha256, str)
        or _SHA256.fullmatch(sha256) is None
        or not isinstance(label, str)
        or not isinstance(reasons, list)
        or not isinstance(unmet, list)
        or not all(isinstance(item, str) for item in (*reasons, *unmet))
    ):
        raise WP8LiveError("job receipt deliverable is invalid")
    try:
        DeliverableLabel(label, tuple(reasons), tuple(unmet))
    except ValueError as error:
        raise WP8LiveError("job receipt deliverable is invalid") from error


def _never_started(value: dict[str, object]) -> bool:
    """Whether the receipt's queue block says the job has not started, so stored no version."""

    if "queue" not in value:
        return False
    queue = value["queue"]
    if (
        not isinstance(queue, dict)
        or queue.get("contract") != QUEUE_CONTRACT
        or "started_at" not in queue
    ):
        raise WP8LiveError("job receipt queue block is invalid")
    return queue["started_at"] is None


def parse_job_receipt(data: bytes, *, expected_job_id: str, max_bytes: int) -> JobReceipt:
    """Parse one job receipt; it must echo the requested job and a known state."""

    value = _strict_object(data, max_bytes=max_bytes, label="job receipt")
    keys = set(value)
    optional = _RECEIPT_OPTIONAL_VALUES.keys() | _RECEIPT_OPTIONAL_OBJECTS
    if not keys >= _RECEIPT_KEYS or not keys <= _RECEIPT_KEYS | optional:
        raise WP8LiveError("job receipt fields differ from the protocol")
    partial = value.get("partial_result")
    if "partial_result" in value and (
        not isinstance(partial, dict) or partial.get("passed") is not False
    ):
        raise WP8LiveError("job receipt partial result is invalid")
    if "deliverable" in value:
        _check_deliverable(value["deliverable"])
    clarification = value.get("clarification")
    if "clarification" in value and (
        not isinstance(clarification, dict)
        or set(clarification) != {"schema_version", "interpretation", "question"}
        or clarification["schema_version"] != "1"
        or not isinstance(clarification["interpretation"], str)
        or clarification["interpretation"] not in _CLARIFICATION_INTERPRETATIONS
        or not isinstance(clarification["question"], str)
        or not clarification["question"]
    ):
        raise WP8LiveError("job receipt clarification is invalid")
    # R-238: the delivered edit's licence entries (a list of objects) and the flag that a
    # stored report could not be read; the server omits both while empty.
    licence = value.get("licence")
    if "licence" in value and (
        not isinstance(licence, list) or not all(isinstance(item, dict) for item in licence)
    ):
        raise WP8LiveError("job receipt licence is invalid")
    if "licence_unreadable" in value and value["licence_unreadable"] is not True:
        raise WP8LiveError("job receipt licence flag is invalid")
    for name, allowed in _RECEIPT_OPTIONAL_VALUES.items():
        if name in value and (not isinstance(value[name], str) or value[name] not in allowed):
            raise WP8LiveError(f"job receipt {name} is invalid")
    job_id = value["job_id"]
    state = value["state"]
    reason = value["reason_code"]
    index = value["candidate_index"]
    cancel = value["cancel_requested"]
    etag = value["etag"]
    version = value["version"]
    if not isinstance(job_id, str) or job_id != expected_job_id:
        raise WP8LiveError("job receipt names another job")
    if not isinstance(state, str) or state not in _JOB_STATES:
        raise WP8LiveError("job receipt names an unknown state")
    if reason is not None and (not isinstance(reason, str) or _REASON.fullmatch(reason) is None):
        raise WP8LiveError("job receipt reason code is invalid")
    candidate_index = _bounded_int(index, 0, MAX_CANDIDATE_INDEX)
    if candidate_index is None:
        raise WP8LiveError("job receipt candidate index is invalid")
    if not isinstance(cancel, bool):
        raise WP8LiveError("job receipt cancel flag is invalid")
    if not isinstance(etag, str) or _SHA256.fullmatch(etag) is None:
        raise WP8LiveError("job receipt ETag is invalid")
    job_version = _bounded_int(version, 0 if _never_started(value) else 1, 2**63 - 1)
    if job_version is None:
        raise WP8LiveError("job receipt version is invalid")
    return JobReceipt(job_id, state, reason, candidate_index, cancel, etag, job_version)


def error_code(body: bytes) -> str | None:
    """The ``{"error": code}`` code of an error response, or None when it has none."""

    try:
        value = _strict_object(body, max_bytes=MAX_ERROR_BODY_BYTES, label="error body")
    except WP8LiveError:
        return None
    code = value.get("error")
    if set(value) != {"error"} or not isinstance(code, str) or _REASON.fullmatch(code) is None:
        return None
    return code


class JobsClient:
    """The durable correction jobs API of one owned loopback correction-serve."""

    def __init__(
        self,
        http: HttpClient,
        base_url: str,
        limits: CorrectionJobsApiLimits,
        *,
        local_timeout_seconds: float,
    ) -> None:
        self._http = http
        self._base = loopback_origin(base_url)
        # The service's own request deadline plus the harness's loopback allowance.
        self._timeout = limits.request_timeout_seconds + local_timeout_seconds
        self._max = limits.max_response_bytes

    def _path(self, job_id: str, suffix: str = "") -> str:
        if _JOB_SEGMENT.fullmatch(job_id) is None:
            raise WP8LiveError("job ID is not a safe path segment")
        return f"{self._base}/v1/correction/jobs/{job_id}{suffix}"

    def _send(
        self,
        method: Literal["GET", "POST"],
        url: str,
        *,
        content_type: str | None,
        body: bytes | None,
    ) -> HttpResponse:
        headers = {"Accept": "application/json"}
        if content_type is not None:
            headers["Content-Type"] = content_type
        return self._http.request(
            method,
            url,
            headers=headers,
            body=body,
            timeout_seconds=self._timeout,
            max_response_bytes=self._max,
        )

    def _json(self, url: str, payload: Mapping[str, object]) -> HttpResponse:
        body = json.dumps(dict(payload), separators=(",", ":")).encode("utf-8")
        return self._send("POST", url, content_type="application/json", body=body)

    def _receipt(self, response: HttpResponse, job_id: str, accepted: set[int]) -> JobReceipt:
        if response.status in accepted:
            return parse_job_receipt(response.body, expected_job_id=job_id, max_bytes=self._max)
        code = error_code(response.body)
        if response.status == 429:
            raise AdmissionFullError(response.status, code)
        raise JobsApiError(response.status, code)

    def submit(self, body: MultipartBody, *, job_id: str) -> tuple[JobReceipt, bool]:
        """Submit one job; returns the receipt and whether this call created it."""

        response = self._send(
            "POST",
            f"{self._base}/v1/correction/jobs",
            content_type=body.content_type,
            body=body.body,
        )
        receipt = self._receipt(response, job_id, {200, 202})
        return receipt, response.status == 202

    def status(self, job_id: str) -> JobReceipt | None:
        response = self._send("GET", self._path(job_id), content_type=None, body=None)
        if response.status == 404 and error_code(response.body) == "correction_job_not_found":
            return None
        return self._receipt(response, job_id, {200})

    def plan_review(self, job_id: str, *, authorization_id: str, expected_etag: str) -> JobReceipt:
        response = self._json(
            self._path(job_id, "/plan-review"),
            {"authorization_id": authorization_id, "expected_etag": expected_etag},
        )
        return self._receipt(response, job_id, {202})

    def candidate_review(
        self, job_id: str, *, decision: Literal["accept", "reject"], expected_etag: str
    ) -> JobReceipt:
        response = self._json(
            self._path(job_id, "/candidate-review"),
            {"decision": decision, "expected_etag": expected_etag},
        )
        return self._receipt(response, job_id, {200, 202})

    def cancel(self, job_id: str, *, expected_etag: str) -> JobReceipt:
        response = self._json(self._path(job_id, "/cancel"), {"expected_etag": expected_etag})
        return self._receipt(response, job_id, {200, 202})


@dataclass(frozen=True, slots=True)
class WorkerTelemetry:
    slot: int
    generation: int
    phase: str
    steps_completed: int
    call_step: int | None
    total_steps: int | None
    seconds_since_start: float | None
    seconds_in_phase: float | None
    startup_seconds: float | None
    first_step_seconds: float | None
    max_step_seconds: float | None
    mean_step_seconds: float | None
    tail_seconds: float | None
    completed: bool


@dataclass(frozen=True, slots=True)
class TelemetrySnapshot:
    workers: tuple[WorkerTelemetry, ...]

    def by_slot(self) -> dict[int, WorkerTelemetry]:
        return {item.slot: item for item in self.workers}

    @property
    def all_idle(self) -> bool:
        return bool(self.workers) and all(item.phase == "idle" for item in self.workers)


_WORKER_KEYS = frozenset(
    {
        "slot",
        "generation",
        "phase",
        "steps_completed",
        "call_step",
        "total_steps",
        "seconds_since_start",
        "seconds_in_phase",
        "startup_seconds",
        "first_step_seconds",
        "max_step_seconds",
        "mean_step_seconds",
        "tail_seconds",
        "completed",
    }
)
_SECONDS_KEYS = (
    "seconds_since_start",
    "seconds_in_phase",
    "startup_seconds",
    "first_step_seconds",
    "max_step_seconds",
    "mean_step_seconds",
    "tail_seconds",
)


def _seconds(value: object) -> float | None:
    if value is None:
        return None
    if type(value) is not float or not math.isfinite(value) or value < 0:
        raise WP8LiveError("telemetry time is not a finite non-negative float")
    return value


def _optional_step(value: object) -> int | None:
    if value is None:
        return None
    step = _bounded_int(value, 1, MAX_TELEMETRY_STEPS)
    if step is None:
        raise WP8LiveError("telemetry step count is invalid")
    return step


def parse_telemetry(data: bytes, *, max_bytes: int) -> TelemetrySnapshot:
    """Parse the editor step-telemetry route strictly (unique slots, known phases)."""

    value = _strict_object(data, max_bytes=max_bytes, label="step telemetry")
    if set(value) != {"schema_version", "workers"} or value["schema_version"] != TELEMETRY_SCHEMA:
        raise WP8LiveError("step telemetry schema differs from the protocol")
    workers = value["workers"]
    if not isinstance(workers, list) or len(workers) > MAX_TELEMETRY_WORKERS:
        raise WP8LiveError("step telemetry worker list is invalid")
    parsed: list[WorkerTelemetry] = []
    for item in workers:
        if not isinstance(item, dict) or set(item) != _WORKER_KEYS:
            raise WP8LiveError("step telemetry worker fields differ from the protocol")
        slot = _bounded_int(item["slot"], 0, MAX_TELEMETRY_SLOT)
        generation = _bounded_int(item["generation"], 0, MAX_TELEMETRY_GENERATION)
        steps = _bounded_int(item["steps_completed"], 0, MAX_TELEMETRY_STEPS)
        if slot is None or generation is None or steps is None:
            raise WP8LiveError("step telemetry slot, generation or step count is invalid")
        phase = item["phase"]
        if not isinstance(phase, str) or phase not in TELEMETRY_PHASES:
            raise WP8LiveError("step telemetry phase is unknown")
        completed = item["completed"]
        if not isinstance(completed, bool):
            raise WP8LiveError("step telemetry completion flag is invalid")
        seconds = {key: _seconds(item[key]) for key in _SECONDS_KEYS}
        parsed.append(
            WorkerTelemetry(
                slot=slot,
                generation=generation,
                phase=phase,
                steps_completed=steps,
                call_step=_optional_step(item["call_step"]),
                total_steps=_optional_step(item["total_steps"]),
                seconds_since_start=seconds["seconds_since_start"],
                seconds_in_phase=seconds["seconds_in_phase"],
                startup_seconds=seconds["startup_seconds"],
                first_step_seconds=seconds["first_step_seconds"],
                max_step_seconds=seconds["max_step_seconds"],
                mean_step_seconds=seconds["mean_step_seconds"],
                tail_seconds=seconds["tail_seconds"],
                completed=completed,
            )
        )
    slots = [item.slot for item in parsed]
    if len(slots) != len(set(slots)):
        raise WP8LiveError("step telemetry slots are not unique")
    return TelemetrySnapshot(tuple(sorted(parsed, key=lambda item: item.slot)))


def fetch_telemetry(
    http: HttpClient, origin: str, *, timeout_seconds: float, max_bytes: int
) -> TelemetrySnapshot:
    response = http.request(
        "GET",
        f"{loopback_origin(origin)}/v1/step-telemetry",
        headers={"Accept": "application/json"},
        body=None,
        timeout_seconds=timeout_seconds,
        max_response_bytes=max_bytes,
    )
    if response.status != 200:
        raise WP8LiveError(f"step telemetry returned HTTP {response.status}")
    return parse_telemetry(response.body, max_bytes=max_bytes)


OperatorKind = Literal["register", "fork", "support-preview"]
_OPERATOR_KEYS: Mapping[str, frozenset[str]] = {
    "support-preview": frozenset(
        {
            "status",
            "job_id",
            "created",
            "preview_artifact_id",
            "preview_sha256",
            "preview_path",
            "editor_invoked",
        }
    ),
    "register": frozenset(
        {"authorization_id", "created", "job_id", "model_or_editor_invoked", "status"}
    ),
    "fork": frozenset(
        {
            "child_etag",
            "child_job_id",
            "child_state",
            "created",
            "lineage_sha256",
            "model_or_editor_invoked",
            "plan_sha256",
            "review_bundle_sha256",
            "semantic_content_sha256",
            "status",
        }
    ),
}
# Protocol-bound CLI outputs of correction-review-register / correction-review-fork.
_OPERATOR_STATUS: Mapping[str, str] = {
    "register": "registered",
    "fork": "imported",
    "support-preview": "previewed",
}
_OPERATOR_FAILURE: Mapping[str, str] = {
    "support-preview": "correction_support_preview",
    "register": "correction_review_registration",
    "fork": "correction_review_fork",
}
_OPERATOR_DIGESTS = ("lineage_sha256", "plan_sha256", "review_bundle_sha256")


@dataclass(frozen=True, slots=True)
class OperatorOutcome:
    """``succeeded`` with the typed payload, ``refused`` (exit 2) or ``unresolved``."""

    status: Literal["succeeded", "refused", "unresolved"]
    payload: Mapping[str, object] | None


def _operator_line(data: bytes, max_bytes: int) -> bytes | None:
    if not 0 < len(data) <= max_bytes:
        return None
    for ending in (b"\r\n", b"\n"):
        if data.endswith(ending):
            data = data[: -len(ending)]
            break
    if b"\n" in data or b"\r" in data or not data:
        return None
    return data


def parse_operator_output(
    data: bytes, *, kind: OperatorKind, exit_code: int, max_bytes: int
) -> OperatorOutcome:
    """Classify one operator CLI run from its exit code and its single JSON line."""

    unresolved = OperatorOutcome("unresolved", None)
    line = _operator_line(data, max_bytes)
    if line is None:
        return unresolved
    try:
        value = _strict_object(line, max_bytes=max_bytes, label="operator output")
    except WP8LiveError:
        return unresolved
    if exit_code == 2:
        expected = {"status": "failed", "reason": _OPERATOR_FAILURE[kind]}
        if kind == "support-preview" and set(value) == {*expected, "reason_code"}:
            from .support_preview import SUPPORT_PREVIEW_REASON_CODES

            if (
                all(value[key] == item for key, item in expected.items())
                and isinstance(value["reason_code"], str)
                and value["reason_code"] in SUPPORT_PREVIEW_REASON_CODES
            ):
                return OperatorOutcome("refused", value)
        return OperatorOutcome("refused", None) if value == expected else unresolved
    if exit_code != 0 or set(value) != _OPERATOR_KEYS[kind]:
        return unresolved
    if kind == "support-preview":
        if (
            value["status"] != "previewed"
            or value["editor_invoked"] is not False
            or type(value["created"]) is not bool
            or any(
                not isinstance(value[k], str) or not value[k]
                for k in ("job_id", "preview_artifact_id", "preview_sha256", "preview_path")
            )
            or _SHA256.fullmatch(str(value["preview_sha256"])) is None
            or "\\" in str(value["preview_path"])
        ):
            return unresolved
        return OperatorOutcome("succeeded", value)
    if value["status"] != _OPERATOR_STATUS[kind] or value["model_or_editor_invoked"] is not False:
        return unresolved
    if type(value["created"]) is not bool:
        return unresolved
    for key, item in value.items():
        if key in {"created", "model_or_editor_invoked"}:
            continue
        if not isinstance(item, str) or not item:
            return unresolved
    digests = (*_OPERATOR_DIGESTS, "semantic_content_sha256", "child_etag")
    if kind == "fork" and any(_SHA256.fullmatch(str(value[key])) is None for key in digests):
        return unresolved
    return OperatorOutcome("succeeded", value)


__all__ = [
    "AdmissionFullError",
    "HttpClient",
    "HttpResponse",
    "InfrastructureStopError",
    "JobReceipt",
    "JobsApiError",
    "JobsClient",
    "LoopbackHttpClient",
    "LoopbackTransportError",
    "MultipartBody",
    "OperatorOutcome",
    "TelemetrySnapshot",
    "WP8LiveError",
    "WorkerTelemetry",
    "encode_submission_multipart",
    "error_code",
    "fetch_telemetry",
    "loopback_origin",
    "parse_job_receipt",
    "parse_operator_output",
    "parse_telemetry",
    "submission_metadata",
]
