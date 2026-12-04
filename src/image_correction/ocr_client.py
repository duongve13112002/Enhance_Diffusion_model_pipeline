"""Typed client of an OCR service (``ocr-v1``) for the text check (decisions 347, 348, 458).

The client speaks only the versioned ``POST /v1/ocr`` contract served by ``ocr_server.py``; no
filesystem path and no in-process service object is shared with the receiver. The receiver
checks the Bearer service key and the client sends it only in the ``Authorization`` header: it
is held in memory and never appears in an error, a log line or a ``repr``. The endpoint rules
(a loopback IP literal may use plain HTTP, every other host needs HTTPS and the explicit remote
approval) are enforced by ``TextReaderSettings``.

Attempts, endpoint choice, deadlines and body bounds follow ``dino_identity_client``: a 429/503 or
a failed connect may be retried, a 502/504 or a lost reply is re-sent only for an idempotent
profile, and one wall-clock deadline bounds the whole call. Any failure is a fixed, non-sensitive
code; the text check turns every code into an excluded reader and never into a pass. The reply is
accepted only if it is a strict ``ocr-v1`` document for exactly this request: the model, the
reader the profile names, the identity header and one result.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import math
import re
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import httpx
from pydantic import ValidationError

from image_correction.client_dispatch import (
    PROBE_BODY_MAX_BYTES,
    DispatchRun,
    DispatchStep,
    connect_failed,
    probe_body,
    ready_url,
    service_info_url,
)
from image_correction.config import (
    ConfigurationError,
    ResolvedRuntimeSettings,
    TextReaderSettings,
    outbound_ca_forbidden_secret_root,
    project_service_secret_loader,
)
from image_correction.endpoint_identity import ocr_identity_of
from image_correction.endpoint_settings import build_pool
from image_correction.json_depth import MAX_REQUEST_JSON_DEPTH, loads_bounded
from image_correction.ocr_contracts import (
    CLOUD_OCR_READERS,
    EVIDENCE_REQUEST_HEADER,
    EVIDENCE_WIRE_VERSION,
    OBSERVED_READERS,
    READER_BUDGET_EXHAUSTED,
    WIRE_VERSION,
    OcrResponse,
)
from image_correction.outbound_tls import OutboundTlsError, client_verify, resolve_ca_bundle
from image_correction.secrets import SecretLoadError
from image_correction.service_dispatch import AttemptOutcome
from image_correction.wait_limits import bounded_wait

# Protocol-bound: the versioned OCR route and the headers ocr_server.py sets on a success.
OCR_ROUTE = "/v1/ocr"
OCR_PROTOCOL_HEADER = "x-ocr-protocol"
OCR_IDENTITY_HEADER = "x-ocr-identity"
# Protocol-bound: the statuses that may be retried; every other status ends the call.
_RETRYABLE_STATUSES = frozenset({429, 502, 503, 504})
# Protocol-bound: the statuses an OCR service answers before it started any work.
_REFUSAL_STATUSES = frozenset({429, 503})
# Protocol-bound: the error-code grammar of the OCR error body.
_ERROR_CODE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
# Protocol-bound: the RFC 6750 b64token grammar the receiver accepts.
_BEARER_TOKEN = re.compile(r"^[A-Za-z0-9\-._~+/]+=*$")
# Safety-bound: an error body is read only to this size; its code is all that is kept.
_MAX_ERROR_BYTES = 16_384
# Protocol-bound: the image container signatures the OCR request accepts as data URIs.
_SIGNATURES: tuple[tuple[bytes, str], ...] = (
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
)


class OcrClientError(RuntimeError):
    """A reader failure with a fixed, non-sensitive code."""

    def __init__(self, code: str) -> None:
        if _ERROR_CODE.fullmatch(code) is None:
            code = "ocr_error"
        super().__init__(code)
        self.code = code


def ocr_bearer_authorization(value: str) -> bytes:
    """Return the exact ``Authorization`` value for a loaded OCR service key.

    An unusable key is a setup failure whose error never contains the key.
    """

    if not isinstance(value, str) or _BEARER_TOKEN.fullmatch(value) is None:
        raise OcrClientError("service_key_invalid")
    return b"Bearer " + value.encode("ascii")


def image_media_type(data: bytes) -> str:
    """The media type of PNG, JPEG or WebP bytes by signature; anything else is refused."""

    for signature, media_type in _SIGNATURES:
        if data.startswith(signature):
            return media_type
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    raise OcrClientError("image_invalid")


class OcrReaderClient:
    """One bounded OCR call per ``read``; the HTTP client lives only inside it."""

    def __init__(
        self,
        settings: TextReaderSettings,
        *,
        authorization: bytes,
        ca_bundle: Path | None,
        transport: httpx.AsyncBaseTransport | None = None,
        monotonic: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        if not isinstance(settings, TextReaderSettings):
            raise TypeError("OCR client settings are invalid")
        if type(authorization) is not bytes or not authorization.startswith(b"Bearer "):
            raise ValueError("OCR client authorization must be a Bearer value")
        self._settings = settings
        self._authorization = authorization
        self._ca_bundle = ca_bundle
        self._transport = transport
        self._monotonic = monotonic
        self._sleep = sleep
        # An OCR read is a pure-compute call: the profile says whether a lost reply may be re-sent.
        self._pool = build_pool(
            settings.endpoints,
            settings.dispatch,
            retry_class="pure_compute",
            identity_of=ocr_identity_of,
            clock=monotonic,
        )

    def __repr__(self) -> str:
        return "OcrReaderClient(base_url=<configured>, authorization=<redacted>)"

    @property
    def reader_id(self) -> str:
        return self._settings.reader_id

    async def read(
        self, image_bytes: bytes, *, deadline_monotonic: float | None = None
    ) -> OcrResponse:
        """Read one image and return the validated ``ocr-v1`` reply for exactly that image.

        ``deadline_monotonic`` is the caller's absolute deadline on this client's monotonic
        clock; the call ends at the earlier of it and ``total_deadline_seconds``, with
        ``deadline_exceeded``.
        """

        if type(image_bytes) is not bytes or not image_bytes:
            raise OcrClientError("request_invalid")
        if deadline_monotonic is not None and (
            type(deadline_monotonic) not in (int, float) or not math.isfinite(deadline_monotonic)
        ):
            raise OcrClientError("request_invalid")
        settings = self._settings
        body = _request_body(settings.model, image_bytes)
        deadline = self._monotonic() + settings.total_deadline_seconds
        if deadline_monotonic is not None:
            deadline = min(deadline, float(deadline_monotonic))
        client_kwargs: dict[str, Any] = {
            "follow_redirects": False,
            "trust_env": False,
            "timeout": httpx.Timeout(
                bounded_wait(settings.read_timeout_seconds),
                connect=bounded_wait(settings.connect_timeout_seconds),
            ),
        }
        if self._transport is not None:
            client_kwargs["transport"] = self._transport
        else:
            try:
                client_kwargs["verify"] = client_verify(self._ca_bundle)
            except OutboundTlsError:
                raise OcrClientError("tls_configuration_invalid") from None
        async with httpx.AsyncClient(**client_kwargs) as client:
            raw, identity_sha256, protocol = await self._exchange(client, body, deadline)
        return _parse_response(
            raw,
            model=settings.model,
            reader=settings.reader_id,
            identity=identity_sha256,
            protocol=protocol,
            source_sha256=hashlib.sha256(image_bytes).hexdigest(),
        )

    async def _exchange(
        self, client: httpx.AsyncClient, body: bytes, deadline: float
    ) -> tuple[bytes, str, str]:
        settings = self._settings
        headers = {
            "Authorization": self._authorization.decode("ascii"),
            "Accept": "application/json",
            "Content-Type": "application/json",
            # Identity encoding keeps the decoded byte count equal to the wire count.
            "Accept-Encoding": "identity",
        }
        if settings.reader_id in OBSERVED_READERS:
            headers[EVIDENCE_REQUEST_HEADER] = EVIDENCE_WIRE_VERSION
        run = self._pool.run(deadline)
        last_code = "ocr_unavailable"
        failed_at: float | None = None
        while True:
            step = run.step()
            if step.kind == "wait":
                assert step.until is not None
                try:
                    await self._sleep(max(step.until - self._monotonic(), 0.0))
                except BaseException:
                    run.close()
                    raise
                continue
            if step.kind == "probe":
                await self._probe(client, run, step)
                continue
            if step.kind == "stop":
                if step.reason == "deadline_exceeded" or self._monotonic() >= deadline:
                    raise OcrClientError("deadline_exceeded")
                raise OcrClientError(last_code)
            assert step.url is not None
            if failed_at is not None:
                # The profile's backoff counts from the failed attempt.
                pause = min(
                    settings.retry_backoff_seconds - (self._monotonic() - failed_at),
                    deadline - self._monotonic(),
                )
                if pause > 0:
                    try:
                        await self._sleep(pause)
                    except BaseException:
                        # Cancelled before anything was sent: release the reservation.
                        run.abandon(step.url)
                        raise
            remaining = deadline - self._monotonic()
            if remaining <= 0:
                run.finish(step.url, "not_sent")
                raise OcrClientError("deadline_exceeded")
            timeout = httpx.Timeout(
                bounded_wait(min(settings.read_timeout_seconds, remaining)),
                connect=bounded_wait(min(settings.connect_timeout_seconds, remaining)),
            )
            outcome: AttemptOutcome = "ambiguous"
            retry_after: str | None = None
            try:
                # The httpx timeouts are per phase and per chunk; this bounds the attempt as a
                # whole, so a peer that trickles its body cannot outlive the deadline.
                async with asyncio.timeout(remaining) as scope:
                    async with client.stream(
                        "POST",
                        step.url + OCR_ROUTE,
                        content=body,
                        headers=headers,
                        timeout=timeout,
                    ) as response:
                        if response.status_code == 200:
                            result = await _read_success(
                                response,
                                settings.max_response_bytes,
                                evidence_requested=settings.reader_id in OBSERVED_READERS,
                            )
                            outcome = "completed"
                            return result
                        code = await _read_error_code(response)
                        if (
                            code == READER_BUDGET_EXHAUSTED
                            or response.status_code not in _RETRYABLE_STATUSES
                        ):
                            outcome = "completed"
                            raise OcrClientError(code)
                        last_code = code
                        failed_at = self._monotonic()
                        # 429 and 503 are admission refusals; a 502 or 504 may follow work.
                        if response.status_code in _REFUSAL_STATUSES:
                            outcome = "refused_before_start"
                            retry_after = response.headers.get("retry-after")
            except OcrClientError:
                raise
            except TimeoutError:
                if scope.expired():
                    raise OcrClientError("deadline_exceeded") from None
                last_code = "ocr_unavailable"
                failed_at = self._monotonic()
            except (httpx.TimeoutException, httpx.TransportError) as error:
                if connect_failed(error):
                    outcome = "not_sent"
                last_code = "ocr_unavailable"
                failed_at = self._monotonic()
            finally:
                run.finish(step.url, outcome, retry_after)

    async def _probe(self, client: httpx.AsyncClient, run: DispatchRun, step: DispatchStep) -> None:
        """One bounded ``/ready`` or service-info read; anything unreadable is unknown."""
        assert step.url is not None and step.probe is not None and step.timeout is not None
        try:
            target = ready_url(step.url) if step.probe == "ready" else service_info_url(step.url)
            async with asyncio.timeout(step.timeout):
                async with client.stream(
                    "GET",
                    target,
                    headers={
                        "Authorization": self._authorization.decode("ascii"),
                        "Accept": "application/json",
                        "Accept-Encoding": "identity",
                    },
                    timeout=httpx.Timeout(bounded_wait(step.timeout)),
                ) as response:
                    raw = await _read_bounded(response, PROBE_BODY_MAX_BYTES)
                    answer = (
                        response.status_code,
                        probe_body(raw),
                        response.headers.get("retry-after"),
                    )
        except (TimeoutError, httpx.TimeoutException, httpx.TransportError):
            run.probe_failed(step)
        except OcrClientError:
            run.probe_done(step, 0, None)
        except BaseException:
            # A cancelled caller proves nothing about the endpoint; free the probe slot.
            run.abandon_probe(step)
            raise
        else:
            run.probe_done(step, *answer)


class OcrTextReader:
    """The ``text_check.TextReader`` adapter of one reader: a blocking ``read`` for a worker thread.

    ``verify_text`` calls it from its own thread pool, so each call runs a private event loop;
    an async caller wraps ``verify_text`` in ``asyncio.to_thread``.
    """

    def __init__(self, client: OcrReaderClient) -> None:
        self._client = client

    @property
    def reader_id(self) -> str:
        return self._client.reader_id

    def read(self, image_bytes: bytes) -> OcrResponse:
        return asyncio.run(self._client.read(image_bytes))

    async def read_bound(self, data: bytes, *, deadline_monotonic: float) -> OcrResponse:
        return await self._client.read(data, deadline_monotonic=deadline_monotonic)

    def __repr__(self) -> str:
        return f"OcrTextReader(reader_id={self.reader_id!r})"


def text_readers_from_settings(
    resolved: ResolvedRuntimeSettings,
    *,
    read_service_key: Callable[[str], str] | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> tuple[OcrTextReader, ...]:
    """Build the readers of ``text_verification`` (empty when the profile declares none).

    Each service key is read from its ``api_key_file`` through the project's strict secret loader
    and handed straight to the client (never logged or echoed); the CA bundle from
    ``tls_ca_bundle_file`` is resolved, contained in the project root and preflighted. A key or
    bundle that cannot be used is a fixed setup error, never a silent fallback to the default
    trust store or to an unauthenticated call. ``read_service_key`` and ``transport`` are
    injection points for tests.
    """

    block = resolved.settings.text_verification
    if block is None:
        return ()
    readers: list[OcrTextReader] = []
    if any(
        reader.reader_id in CLOUD_OCR_READERS
        and reader.reader_id not in resolved.settings.verification.attesting_providers
        for reader in block.readers
    ):
        raise OcrClientError("reader_authorization_required")
    for reader in block.readers:
        try:
            if read_service_key is None:
                loader = project_service_secret_loader(resolved)
                key = loader.load(reader.api_key_file).value
            else:
                key = read_service_key(reader.api_key_file)
        except (SecretLoadError, ConfigurationError):
            raise OcrClientError("service_key_unavailable") from None
        authorization = ocr_bearer_authorization(key)
        try:
            ca_bundle = resolve_ca_bundle(
                resolved.project_paths,
                reader.tls_ca_bundle_file,
                forbidden_secret_root=outbound_ca_forbidden_secret_root(resolved),
            )
        except (OutboundTlsError, ConfigurationError):
            raise OcrClientError("tls_ca_bundle_unavailable") from None
        client = OcrReaderClient(
            reader, authorization=authorization, ca_bundle=ca_bundle, transport=transport
        )
        readers.append(OcrTextReader(client))
    return tuple(readers)


def _request_body(model: str, image_bytes: bytes) -> bytes:
    encoded = base64.b64encode(image_bytes).decode("ascii")
    uri = f"data:{image_media_type(image_bytes)};base64,{encoded}"
    return json.dumps(
        {"model": model, "images": [uri]},
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


async def _read_bounded(response: httpx.Response, limit: int) -> bytes:
    data = bytearray()
    async for chunk in response.aiter_raw():
        data.extend(chunk)
        if len(data) > limit:
            raise OcrClientError("response_too_large")
    return bytes(data)


async def _read_success(
    response: httpx.Response, limit: int, *, evidence_requested: bool
) -> tuple[bytes, str, str]:
    protocol = response.headers.get(OCR_PROTOCOL_HEADER, "")
    if protocol != WIRE_VERSION and not (evidence_requested and protocol == EVIDENCE_WIRE_VERSION):
        raise OcrClientError("protocol_mismatch")
    declared = response.headers.get("content-length")
    if declared is not None and (not declared.isdigit() or int(declared) > limit):
        raise OcrClientError("response_too_large")
    identity = response.headers.get(OCR_IDENTITY_HEADER, "")
    if re.fullmatch(r"[0-9a-f]{64}", identity) is None:
        raise OcrClientError("protocol_mismatch")
    return await _read_bounded(response, limit), identity, protocol


async def _read_error_code(response: httpx.Response) -> str:
    try:
        raw = await _read_bounded(response, _MAX_ERROR_BYTES)
        value = loads_bounded(raw.decode("utf-8"), max_depth=MAX_REQUEST_JSON_DEPTH)
        code = value["error"]["code"]
    except (OcrClientError, ValueError, KeyError, TypeError, RecursionError):
        return "ocr_error"
    return code if isinstance(code, str) and _ERROR_CODE.fullmatch(code) else "ocr_error"


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _parse_response(
    raw: bytes, *, model: str, reader: str, identity: str, protocol: str, source_sha256: str
) -> OcrResponse:
    """Validate the negotiated response and bind model observations to the input bytes."""

    try:
        text = raw.decode("utf-8")
        # The bounded pass refuses depth bombs, duplicate keys and NaN/Infinity; the model's
        # strict mode then validates the JSON text itself (a Python list is not a tuple there).
        loads_bounded(
            text,
            max_depth=MAX_REQUEST_JSON_DEPTH,
            object_pairs_hook=_reject_duplicate_keys,
            parse_constant=_reject_constant,
        )
        response = OcrResponse.model_validate_json(text)
    except (UnicodeError, ValueError, RecursionError, ValidationError):
        raise OcrClientError("response_invalid") from None
    if (
        response.model != model
        or response.schema_ != protocol
        or response.reader != reader
        or response.identity_sha256 != identity
        or len(response.results) != 1
        or response.results[0].index != 0
    ):
        raise OcrClientError("response_invalid")
    observation = response.results[0].observation
    if observation is not None and observation.source_sha256 != source_sha256:
        raise OcrClientError("response_invalid")
    return response


def _reject_constant(_: str) -> Any:
    raise ValueError("non-finite JSON constant")


__all__ = [
    "OCR_ROUTE",
    "OcrClientError",
    "OcrReaderClient",
    "OcrTextReader",
    "image_media_type",
    "ocr_bearer_authorization",
    "text_readers_from_settings",
]
