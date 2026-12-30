"""Correction-side client of the knowledge-v1 automatic-bundle routes (R3-A3).

The client speaks only the versioned HTTP contract of R3-A2 (ATK-PRO-06: no shared
filesystem path exists in this module):

* ``POST /knowledge-v1/auto-bundles`` with the client's principal Bearer key
  (``correction_retrieval`` by default, ``generation_retrieval`` for GEN-RETRIEVAL; the
  principal is bound into the request digest and must own the bundle) returns the
  frozen bundle; the same (job, ledger, destination) request is idempotent
  on the server (decision D2), so a retry after a lost reply returns the stored bundle;
* ``GET /knowledge-v1/auto-bundles/{bundle_id}/blobs/{blob_id}`` returns one member blob
  with its ``X-Content-SHA256``.

Every byte bound is enforced while streaming, before more than the bound is buffered
(ATK-PRO-03/04). The bundle is accepted only when its self-hash validates, its owner,
job, ledger hash, destination and keyword set equal the request, and its
``request_sha256`` equals the digest recomputed here from the normalized request
(ATK-ID-01). A blob is accepted only when its header digest, content digest, size,
media type and raster dimensions equal the frozen entry; any mismatch is an integrity
failure of the whole retrieval, never a skipped blob.

Retries are bounded by ``max_attempts`` and ``total_deadline_seconds`` and happen only
for transport errors and 429/502/503/504 (decision D15). The key is held in memory, is
sent only in the ``Authorization`` header and never appears in an error, a log line or a
``repr``. One ``httpx.Client`` is opened per retrieval and closed on every path.

Cancellation (T5): while a response is open, a watcher thread polls the cancel flag. On
cancel it shuts the response's socket down (httpcore's documented ``network_stream``
extension, ``get_extra_info("socket")``), which wakes a read blocked in the socket, and
closes the response, so a cancelled job never waits for the read timeout.

Stated facets (T2): the request's facets are the A2 facets the ledger states for each
keyword; the frozen bundle must echo exactly those facets per keyword.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import re
import socket
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from types import MappingProxyType
from typing import Any

import httpx
from pydantic import ValidationError

from image_correction.config import (
    KNOWLEDGE_AUTO_BUNDLE_MAX_QUERY_CHARACTERS,
    KNOWLEDGE_SERVICE_PRINCIPAL_IDS,
    CorrectionReferenceKnowledgeSettings,
)
from image_correction.image_headers import read_encoded_image_header
from image_correction.json_depth import (
    MAX_REQUEST_JSON_DEPTH,
    MAX_STORED_JSON_DEPTH,
    loads_bounded,
)
from image_correction.knowledge_auto_bundles import (
    AUTO_BUNDLE_CONTRACT_VERSION,
    AUTO_BUNDLE_REPRESENTATIVE_VERSION,
    BUNDLE_EXCEEDS_CLIENT_BOUND,
    SERVICE_PRINCIPAL_ID,
    AutoBundleBlob,
    AutoBundleError,
    AutoBundleRequest,
    AutoReferenceBundle,
    AutoReferenceBundleV5,
    auto_bundle_request_sha256,
    normalize_auto_bundle_request,
)
from image_correction.knowledge_service_identity import AUTO_BUNDLE_ROUTE_PREFIX
from image_correction.outbound_tls import OutboundTlsError, client_verify
from image_correction.secrets import LoadedSecret
from image_correction.wait_limits import bounded_wait

# Protocol-bound: the statuses that may be retried (decision D15). Every other status
# ends retrieval at once with a recorded code.
_RETRYABLE_STATUSES = frozenset({429, 502, 503, 504})
# Protocol-bound: the error-code grammar of the knowledge error body.
_ERROR_CODE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
# Protocol-bound: the failure code of a bundle whose ``contract_version`` is not this build's.
BUNDLE_CONTRACT_VERSION_UNSUPPORTED = "bundle_contract_version_unsupported"
# Protocol-bound: the failure code of a size refusal whose echoed bound is not the budget sent.
BUNDLE_BOUND_MISMATCH = "bundle_bound_mismatch"
# Protocol-bound: the request-contract keyword cap (the server applies its own bound).
_CONTRACT_MAX_KEYWORDS = 256
# Safety-bound: an error body is read only to this size; its code is all that is kept.
_MAX_ERROR_BYTES = 16_384
# Protocol-bound: the RFC 6750 b64token grammar the knowledge service accepts.
_BEARER_TOKEN = re.compile(r"^[A-Za-z0-9\-._~+/]+=*$")


class AutoReferenceClientError(RuntimeError):
    """A retrieval failure with a fixed, non-sensitive code.

    ``status`` is the HTTP status of a service answer (None for a transport or local
    failure). It, not the code's shape, tells a consumer the failure class; the code stays
    the service's own specific cause.
    """

    def __init__(
        self,
        code: str,
        *,
        status: int | None = None,
        measured_bytes: int | None = None,
        bound_bytes: int | None = None,
    ) -> None:
        if _ERROR_CODE.fullmatch(code) is None:
            code = "knowledge_error"
        super().__init__(code)
        self.code = code
        self.status = status if type(status) is int and 100 <= status <= 599 else None
        # Strict integers only: ``measured_bytes`` is the service's exact measurement of the
        # refused response, ``bound_bytes`` the limit it was compared with. Never free text.
        self.measured_bytes = (
            measured_bytes if type(measured_bytes) is int and measured_bytes >= 0 else None
        )
        self.bound_bytes = bound_bytes if type(bound_bytes) is int and bound_bytes >= 1 else None


@dataclass(frozen=True, slots=True)
class RetrievedBundle:
    """A verified bundle, its exact received bytes and every member blob by digest."""

    bundle: AutoReferenceBundle
    bundle_bytes: bytes
    blobs: Mapping[str, bytes] = field(default_factory=lambda: MappingProxyType({}))


class BundleBlobReads(Mapping[str, bytes]):
    """Read only requested members of a bounded freeze, retaining verified bytes in memory."""

    def __init__(self, members: frozenset[str], read: Callable[[str], bytes]) -> None:
        self._members = members
        self._read = read
        self._loaded: dict[str, bytes] = {}
        self._lock = threading.Lock()

    def __iter__(self) -> Iterator[str]:
        return iter(self._members)

    def __len__(self) -> int:
        return len(self._members)

    def __contains__(self, blob_id: object) -> bool:
        return blob_id in self._members

    def __getitem__(self, blob_id: str) -> bytes:
        if blob_id not in self._members:
            raise KeyError(blob_id)
        with self._lock:
            if blob_id not in self._loaded:
                self._loaded[blob_id] = self._read(blob_id)
            return self._loaded[blob_id]


class AutoReferenceKnowledgeClient:
    """One bounded retrieval per call; the HTTP client lives only inside the call."""

    def __init__(
        self,
        settings: CorrectionReferenceKnowledgeSettings,
        *,
        authorization: bytes,
        ca_bundle: Path | None,
        transport: httpx.BaseTransport | None = None,
        monotonic: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        principal_id: str = SERVICE_PRINCIPAL_ID,
    ) -> None:
        if not isinstance(settings, CorrectionReferenceKnowledgeSettings):
            raise TypeError("knowledge client settings are invalid")
        if type(authorization) is not bytes or not authorization.startswith(b"Bearer "):
            raise ValueError("knowledge client authorization must be a Bearer value")
        # Fail-closed allowlist: the principal is bound into the request digest and every
        # received bundle must name it as owner, so an unknown id cannot be used.
        if principal_id not in KNOWLEDGE_SERVICE_PRINCIPAL_IDS:
            raise ValueError("knowledge client principal is not a protocol principal")
        self._principal_id = principal_id
        self._settings = settings
        self._authorization = authorization
        self._ca_bundle = ca_bundle
        self._transport = transport
        self._monotonic = monotonic
        self._sleep = sleep

    def __repr__(self) -> str:
        return "AutoReferenceKnowledgeClient(base_url=<configured>, authorization=<redacted>)"

    @property
    def principal_id(self) -> str:
        """The principal this client authenticates as and binds into every request."""

        return self._principal_id

    def retrieve(
        self,
        request: AutoBundleRequest,
        *,
        now: datetime,
        cancelled: Callable[[], bool] = lambda: False,
        defer_blobs: bool = False,
    ) -> RetrievedBundle:
        """Freeze or reread the job's bundle and download every member blob."""

        # ``cloud`` (decision 555, 1A): a Claude or Gemini reference judge looks at the bundle, so
        # the service freezes it under the cloud rights (``SEND_TO_CLOUD`` / ``CLOUD_VLM``).
        if not isinstance(request, AutoBundleRequest) or request.destination not in {
            "local",
            "cloud",
        }:
            raise AutoReferenceClientError("request_invalid")
        # The budget the service measures against is the one this client enforces on the read
        # below, by construction: a request built for another budget is never sent.
        if request.max_bundle_bytes != self._settings.max_bundle_bytes:
            raise AutoReferenceClientError("request_invalid")
        try:
            keywords = normalize_auto_bundle_request(
                request,
                max_keywords=_CONTRACT_MAX_KEYWORDS,
                max_query_characters=KNOWLEDGE_AUTO_BUNDLE_MAX_QUERY_CHARACTERS,
            )
        except AutoBundleError:
            raise AutoReferenceClientError("request_invalid") from None
        expected_request_sha256 = auto_bundle_request_sha256(self._principal_id, request, keywords)
        deadline = self._monotonic() + self._settings.total_deadline_seconds
        settings = self._settings
        timeout = httpx.Timeout(
            bounded_wait(settings.read_timeout_seconds),
            connect=bounded_wait(settings.connect_timeout_seconds),
        )
        client_kwargs: dict[str, Any] = {
            "base_url": settings.base_url,
            "follow_redirects": False,
            "trust_env": False,
            "timeout": timeout,
        }
        if self._transport is not None:
            client_kwargs["transport"] = self._transport
        else:
            try:
                client_kwargs["verify"] = client_verify(self._ca_bundle)
            except OutboundTlsError:
                raise AutoReferenceClientError("tls_configuration_invalid") from None
        body = json.dumps(
            request.model_dump(mode="json"),
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
        with httpx.Client(**client_kwargs) as client:
            network_stream: dict[str, Any] = {}
            bundle_bytes = self._exchange(
                client,
                "POST",
                AUTO_BUNDLE_ROUTE_PREFIX,
                body=body,
                limit=settings.max_bundle_bytes,
                expected_type="application/json",
                deadline=deadline,
                cancelled=cancelled,
                network_stream=network_stream,
                sent_budget=request.max_bundle_bytes,
            )[0]
            bundle = _parse_bundle(bundle_bytes)
            _verify_binding(
                bundle,
                request,
                principal_id=self._principal_id,
                expected_request_sha256=expected_request_sha256,
                requested={
                    item.requirement_id: (item.query_text, item.facets) for item in keywords
                },
                now=now,
            )
            members = {
                entry.blob.blob_id: entry.blob
                for keyword in bundle.keywords
                for entry in keyword.entries
            }
            if any(
                blob.media_type not in settings.allowed_media_types
                or blob.byte_size > settings.max_blob_bytes
                for blob in members.values()
            ):
                raise AutoReferenceClientError("blob_outside_client_bounds")
            if sum(blob.byte_size for blob in members.values()) > settings.max_total_blob_bytes:
                raise AutoReferenceClientError("blob_total_exceeds_bound")

            def read(active: httpx.Client, blob_id: str) -> bytes:
                return self._read_blob(
                    active, bundle, members[blob_id], deadline=deadline, cancelled=cancelled
                )

            has_reserve = any(
                entry.reserve for keyword in bundle.keywords for entry in keyword.entries
            )
            if not defer_blobs and not has_reserve:
                return RetrievedBundle(
                    bundle,
                    bundle_bytes,
                    MappingProxyType({key: read(client, key) for key in sorted(members)}),
                )

        def fetch(blob_id: str) -> bytes:
            # No socket or streaming response survives a stage boundary. The original
            # deadline, service-side rights check, and member byte bound govern refills too.
            with httpx.Client(**client_kwargs) as active:
                return read(active, blob_id)

        return RetrievedBundle(bundle, bundle_bytes, BundleBlobReads(frozenset(members), fetch))

    def _read_blob(
        self,
        client: httpx.Client,
        bundle: AutoReferenceBundle,
        blob: AutoBundleBlob,
        *,
        deadline: float,
        cancelled: Callable[[], bool],
    ) -> bytes:
        blob_id = blob.blob_id
        data, headers = self._exchange(
            client,
            "GET",
            f"{AUTO_BUNDLE_ROUTE_PREFIX}/{bundle.bundle_id}/blobs/{blob_id}",
            body=None,
            limit=blob.byte_size,
            expected_type=blob.media_type,
            deadline=deadline,
            cancelled=cancelled,
            network_stream={},
        )
        if headers.get("x-content-sha256") != blob_id:
            raise AutoReferenceClientError("blob_header_digest_mismatch")
        if len(data) != blob.byte_size or hashlib.sha256(data).hexdigest() != blob_id:
            raise AutoReferenceClientError("blob_digest_mismatch")
        try:
            header = read_encoded_image_header(data, max_image_pixels=blob.width * blob.height)
        except ValueError:
            raise AutoReferenceClientError("blob_not_decodable") from None
        if header.media_type != blob.media_type or sorted((header.width, header.height)) != sorted(
            (blob.width, blob.height)
        ):
            raise AutoReferenceClientError("blob_raster_mismatch")
        return data

    def _exchange(
        self,
        client: httpx.Client,
        method: str,
        path: str,
        *,
        body: bytes | None,
        limit: int,
        expected_type: str,
        deadline: float,
        cancelled: Callable[[], bool],
        network_stream: dict[str, Any],
        sent_budget: int | None = None,
    ) -> tuple[bytes, Mapping[str, str]]:
        """One idempotent exchange with bounded retries; returns the 200 body.

        ``sent_budget`` is the byte budget the request body states (the bundle POST only): a
        size refusal must echo exactly that bound.
        """

        settings = self._settings
        headers = {
            "Authorization": self._authorization.decode("ascii"),
            "Accept": expected_type,
            # Identity encoding keeps the decoded byte count equal to the wire count.
            "Accept-Encoding": "identity",
        }
        if body is not None:
            headers["Content-Type"] = "application/json"
        last_code = "knowledge_unavailable"
        last_status: int | None = None
        for attempt in range(settings.max_attempts):
            if cancelled():
                raise AutoReferenceClientError("cancelled")
            remaining = deadline - self._monotonic()
            if remaining <= 0:
                raise AutoReferenceClientError("deadline_exceeded")
            if attempt:
                pause = min(settings.retry_backoff_seconds, remaining)
                if pause > 0:
                    self._sleep(pause)
                remaining = deadline - self._monotonic()
                if remaining <= 0:
                    raise AutoReferenceClientError("deadline_exceeded")
                if cancelled():
                    raise AutoReferenceClientError("cancelled")
            timeout = httpx.Timeout(
                bounded_wait(min(settings.read_timeout_seconds, remaining)),
                connect=bounded_wait(min(settings.connect_timeout_seconds, remaining)),
            )
            try:
                with (
                    _pending_cancel_watcher(
                        network_stream, cancelled, settings.cancel_poll_interval_seconds
                    ) as trace,
                    client.stream(
                        method,
                        path,
                        content=body,
                        headers=headers,
                        timeout=timeout,
                        extensions={"trace": trace},
                    ) as response,
                    _cancel_watcher(response, cancelled, settings.cancel_poll_interval_seconds),
                ):
                    network_stream["headers_pending"] = False
                    status = response.status_code
                    if response.extensions.get("network_stream") is not None:
                        network_stream["stream"] = response.extensions["network_stream"]
                    if status == 200:
                        media = response.headers.get("content-type", "")
                        if media.split(";", 1)[0].strip().casefold() != expected_type:
                            raise AutoReferenceClientError("response_media_type_mismatch")
                        if response.headers.get("content-encoding", "identity") != "identity":
                            raise AutoReferenceClientError("response_encoding_refused")
                        data = _read_bounded(response, limit, deadline, self._monotonic, cancelled)
                        return data, {
                            key.casefold(): value for key, value in response.headers.items()
                        }
                    if status in _RETRYABLE_STATUSES:
                        # Keep the service's own specific code (an unavailable embedding names
                        # its cause here) and the status that classifies it; a missing or
                        # malformed body keeps the status code.
                        last_code = _error_result(
                            response, status, deadline, self._monotonic, cancelled
                        )[0]
                        last_status = status
                        continue
                    if 300 <= status < 400:
                        raise AutoReferenceClientError("redirect_refused")
                    code, measured, bound = _error_result(
                        response, status, deadline, self._monotonic, cancelled, sent_budget
                    )
                    # A 410 is its own fixed code (bundle_expired), not a status class.
                    raise AutoReferenceClientError(
                        code,
                        status=None if status == 410 else status,
                        measured_bytes=measured,
                        bound_bytes=bound,
                    )
            except AutoReferenceClientError:
                raise
            except (httpx.TimeoutException, httpx.TransportError, httpx.StreamClosed) as error:
                # A read the watcher interrupted surfaces as a transport error or a
                # closed stream; cancellation, not the transport, is the cause.
                if cancelled():
                    raise AutoReferenceClientError("cancelled") from None
                if isinstance(error, httpx.StreamClosed):
                    raise AutoReferenceClientError("knowledge_transport_failed") from None
                last_code = (
                    "knowledge_timeout"
                    if isinstance(error, httpx.TimeoutException)
                    else "knowledge_transport_failed"
                )
                last_status = None
        raise AutoReferenceClientError(last_code, status=last_status)


@contextlib.contextmanager
def _pending_cancel_watcher(
    state: dict[str, Any], cancelled: Callable[[], bool], poll_seconds: float
) -> Iterator[Callable[[str, dict[str, Any]], None]]:
    """Capture the connected stream before headers arrive, including a reused stream.

    httpcore 1.0.9 exposes connection results through its trace extension. Connect/DNS
    itself remains bounded by the configured connect timeout; after connection a
    cancellation wakes headers, uploads and body reads alike.
    """
    done = threading.Event()
    state["headers_pending"] = True

    def trace(event: str, info: dict[str, Any]) -> None:
        if event in {"connection.connect_tcp.complete", "connection.start_tls.complete"}:
            state["stream"] = info["return_value"]

    def watch() -> None:
        while not done.wait(bounded_wait(poll_seconds)):
            if state["headers_pending"] and cancelled():
                stream = state.get("stream")
                if stream is not None:
                    with contextlib.suppress(Exception):
                        raw = stream.get_extra_info("socket")
                        if isinstance(raw, socket.socket):
                            raw.shutdown(socket.SHUT_RDWR)
                # If cancellation preceded connect, keep watching until the stream
                # exists; the request owner exits after the bounded connect finishes.

    watcher = threading.Thread(target=watch, name="auto-reference-pending-cancel", daemon=True)
    watcher.start()
    try:
        yield trace
    finally:
        done.set()
        watcher.join()


@contextlib.contextmanager
def _cancel_watcher(
    response: httpx.Response, cancelled: Callable[[], bool], poll_seconds: float
) -> Iterator[None]:
    """Interrupt ``response`` from a watcher thread once ``cancelled()`` turns true (T5).

    The thread lives only while the response is open and is joined on every exit path.
    """

    done = threading.Event()

    def watch() -> None:
        while not done.wait(bounded_wait(poll_seconds)):
            try:
                stop = cancelled()
            except Exception:
                # A broken cancel flag is treated as a cancel: fail closed.
                stop = True
            if stop:
                _interrupt(response)
                return

    watcher = threading.Thread(target=watch, name="auto-reference-cancel", daemon=True)
    watcher.start()
    try:
        yield
    finally:
        done.set()
        watcher.join()


def _interrupt(response: httpx.Response) -> None:
    """Wake a read blocked in the socket, then close the response."""

    stream = response.extensions.get("network_stream")
    raw = None
    if stream is not None:
        with contextlib.suppress(Exception):
            raw = stream.get_extra_info("socket")
    if isinstance(raw, socket.socket):
        # shutdown wakes a blocked recv on every platform; close alone does not on Linux.
        with contextlib.suppress(OSError):
            raw.shutdown(socket.SHUT_RDWR)
    with contextlib.suppress(Exception):
        response.close()


def _read_bounded(
    response: httpx.Response,
    limit: int,
    deadline: float,
    monotonic: Callable[[], float],
    cancelled: Callable[[], bool],
) -> bytes:
    declared = response.headers.get("content-length")
    if declared is not None:
        try:
            if int(declared) > limit:
                # A peer that ignored the stated budget: only the client's own bound is
                # certain here; the declared length is the peer's claim, never a measurement.
                raise AutoReferenceClientError("response_too_large", bound_bytes=limit)
        except ValueError:
            raise AutoReferenceClientError("response_length_invalid") from None
    body = bytearray()
    for chunk in response.iter_bytes():
        if cancelled():
            raise AutoReferenceClientError("cancelled")
        if monotonic() >= deadline:
            raise AutoReferenceClientError("deadline_exceeded")
        if len(body) + len(chunk) > limit:
            raise AutoReferenceClientError("response_too_large", bound_bytes=limit)
        body.extend(chunk)
    if cancelled():
        # A stream the cancel watcher closed may end early; never return a partial body.
        raise AutoReferenceClientError("cancelled")
    if not body:
        raise AutoReferenceClientError("response_empty")
    return bytes(body)


def _error_result(
    response: httpx.Response,
    status: int,
    deadline: float,
    monotonic: Callable[[], float],
    cancelled: Callable[[], bool],
    sent_budget: int | None = None,
) -> tuple[str, int | None, int | None]:
    """The service's error code and, for the size refusal only, its two strict integers.

    The body is read under its own ``_MAX_ERROR_BYTES`` bound (independent of the bundle
    budget). Only ``bundle_exceeds_client_bound`` keeps numbers, and only when its details are
    exactly ``{measured_bytes, bound_bytes}`` as strict integers with measured above bound;
    anything else keeps the code alone. When ``sent_budget`` is given the echoed bound must
    equal it, else the answer is ``bundle_bound_mismatch`` (a peer that measured against
    another bound is not trusted with numbers). No message text is ever retained.
    """

    if status == 410:
        return "bundle_expired", None, None

    def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        value: dict[str, Any] = {}
        for key, item in pairs:
            if key in value:
                raise ValueError("duplicate error key")
            value[key] = item
        return value

    try:
        payload = loads_bounded(
            _read_bounded(response, _MAX_ERROR_BYTES, deadline, monotonic, cancelled),
            max_depth=MAX_REQUEST_JSON_DEPTH,
            object_pairs_hook=unique,
        )
        error = payload["error"]
        code = error["code"]
    except AutoReferenceClientError as read_error:
        # A cancel that arrives while the error body is read is a cancel, not an HTTP code.
        if read_error.code == "cancelled":
            raise
        return (
            (f"knowledge_http_{status}" if 400 <= status < 600 else "knowledge_error"),
            None,
            None,
        )
    except (ValueError, KeyError, TypeError):
        return (
            (f"knowledge_http_{status}" if 400 <= status < 600 else "knowledge_error"),
            None,
            None,
        )
    if not (isinstance(code, str) and _ERROR_CODE.fullmatch(code)):
        return f"knowledge_http_{status}", None, None
    if code != BUNDLE_EXCEEDS_CLIENT_BOUND:
        return code, None, None
    details = error.get("details")
    if (
        isinstance(details, dict)
        and set(details) == {"measured_bytes", "bound_bytes"}
        and type(details["measured_bytes"]) is int
        and type(details["bound_bytes"]) is int
        and details["measured_bytes"] > details["bound_bytes"] >= 1
    ):
        if sent_budget is not None and details["bound_bytes"] != sent_budget:
            raise AutoReferenceClientError(BUNDLE_BOUND_MISMATCH)
        return code, details["measured_bytes"], details["bound_bytes"]
    return code, None, None


def _parse_bundle(data: bytes, *, max_depth: int = MAX_REQUEST_JSON_DEPTH) -> AutoReferenceBundle:
    def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        value: dict[str, Any] = {}
        for key, item in pairs:
            if key in value:
                raise ValueError("duplicate bundle key")
            value[key] = item
        return value

    def reject_constant(_: str) -> None:
        raise ValueError("non-finite bundle value")

    try:
        payload = loads_bounded(
            data, max_depth=max_depth, object_pairs_hook=unique, parse_constant=reject_constant
        )
        # A bundle of another schema version is named, not reported as malformed: the peer
        # is at another build and the operator must align the services (F5).
        version = payload.get("contract_version") if isinstance(payload, dict) else None
        if version == AUTO_BUNDLE_REPRESENTATIVE_VERSION:
            return AutoReferenceBundleV5.from_wire(payload)
        if isinstance(version, str) and version != AUTO_BUNDLE_CONTRACT_VERSION:
            raise AutoReferenceClientError(BUNDLE_CONTRACT_VERSION_UNSUPPORTED)
        return AutoReferenceBundle.from_wire(payload)
    except (ValueError, ValidationError, RecursionError):
        raise AutoReferenceClientError("bundle_invalid") from None


def parse_stored_bundle(data: bytes) -> AutoReferenceBundle:
    """Parse durable bundle bytes with the same strict rules as the wire."""

    return _parse_bundle(data, max_depth=MAX_STORED_JSON_DEPTH)


def _verify_binding(
    bundle: AutoReferenceBundle,
    request: AutoBundleRequest,
    *,
    principal_id: str = SERVICE_PRINCIPAL_ID,
    expected_request_sha256: str,
    requested: Mapping[str, tuple[str, tuple[tuple[str, str], ...]]],
    now: datetime,
) -> None:
    if (
        bundle.owner_principal != principal_id
        or bundle.job_id != request.job_id
        or bundle.ledger_sha256 != request.ledger_sha256
        or bundle.destination != request.destination
    ):
        raise AutoReferenceClientError("bundle_binding_mismatch")
    if bundle.request_sha256 != expected_request_sha256:
        raise AutoReferenceClientError("bundle_request_mismatch")
    frozen_limit = (
        None if bundle.picture_selection is None else bundle.picture_selection.total_reference_limit
    )
    if frozen_limit != request.total_reference_limit:
        raise AutoReferenceClientError(BUNDLE_CONTRACT_VERSION_UNSUPPORTED)
    # T2: each keyword's query and stated facets must be exactly those requested.
    resolved = {
        item.requirement_id: (
            item.query_text,
            tuple((str(name), str(value)) for name, value in item.stated_facets),
        )
        for item in bundle.keywords
    }
    if resolved != dict(requested):
        raise AutoReferenceClientError("bundle_keyword_mismatch")
    # The request digest echoes the request, not the selection's concept authority.
    # Match the actual per-keyword evidence before fetching any of the selected blobs.
    bindings = {
        item.requirement_id: (item.concept_id, item.concept_pool_sha256) for item in bundle.keywords
    }
    expected_bindings = {
        item.requirement_id: (item.concept_id, item.pool_sha256) for item in request.keywords
    }
    if bindings != expected_bindings:
        raise AutoReferenceClientError("bundle_concept_binding_mismatch")
    if bundle.threshold_set.reserve_per_keyword != request.reserve_per_keyword or (
        request.reserve_per_keyword
        and any(entry.reserve is None for keyword in bundle.keywords for entry in keyword.entries)
    ):
        raise AutoReferenceClientError("bundle_reserve_partition_mismatch")
    if bundle.expires_at <= now:
        raise AutoReferenceClientError("bundle_expired")


def knowledge_bearer_authorization(secret: LoadedSecret) -> bytes:
    """Return the exact ``Authorization`` value for a loaded ``correction_retrieval`` key.

    The key never appears in the raised error; an unusable key is a setup failure.
    """

    if not isinstance(secret, LoadedSecret) or _BEARER_TOKEN.fullmatch(secret.value) is None:
        raise AutoReferenceClientError("service_key_invalid")
    return b"Bearer " + secret.value.encode("ascii")


__all__ = [
    "BUNDLE_BOUND_MISMATCH",
    "BUNDLE_CONTRACT_VERSION_UNSUPPORTED",
    "AutoReferenceClientError",
    "AutoReferenceKnowledgeClient",
    "RetrievedBundle",
    "knowledge_bearer_authorization",
    "parse_stored_bundle",
]
