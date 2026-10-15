"""Typed client of the DINO embedding service for the generation identity metric.

The client speaks only the versioned ``dino-v1`` HTTP contract served by
``dino_server.py`` (``POST /v1/embeddings``, pooled float vectors); no filesystem path
and no in-process service object is shared with the receiver. The receiver checks the
Bearer service key, and the client sends it only in the ``Authorization`` header: it is
held in memory and never appears in an error, a log line or a ``repr``. The endpoint
rules (a loopback IP literal may use plain HTTP, every other host needs HTTPS and the
explicit remote approval) are enforced by ``GenerationDinoClientSettings``.

Every received byte is bounded while streaming. Retries are bounded by ``max_attempts``
and happen only for transport errors and 429/502/503/504. The whole call (connect, send,
every retry and the body read) is bounded by one wall-clock deadline: the earlier of
``total_deadline_seconds`` and the caller's job deadline, enforced around each attempt
because the httpx ``read`` timeout limits one chunk, not the body. Any failure is a fixed,
non-sensitive error code; the caller treats the metric as unavailable and never changes a
verdict because of it.
"""

from __future__ import annotations

import asyncio
import base64
import json
import math
import re
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from image_correction.config import (
    ConfigurationError,
    GenerationDinoClientSettings,
    ResolvedRuntimeSettings,
    outbound_ca_forbidden_secret_root,
    project_service_secret_loader,
)
from image_correction.json_depth import MAX_REQUEST_JSON_DEPTH, loads_bounded
from image_correction.outbound_tls import OutboundTlsError, client_verify, resolve_ca_bundle
from image_correction.secrets import SecretLoadError

# Protocol-bound: the versioned DINO route and protocol marker served by dino_server.py.
DINO_EMBEDDINGS_ROUTE = "/v1/embeddings"
DINO_PROTOCOL_HEADER = "x-dino-protocol"
DINO_PROTOCOL_VERSION = "dino-v1"
# Protocol-bound: the statuses that may be retried; every other status ends the call.
_RETRYABLE_STATUSES = frozenset({429, 502, 503, 504})
# Protocol-bound: the error-code grammar of the DINO error body.
_ERROR_CODE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
# Protocol-bound: the RFC 6750 b64token grammar the receiver accepts.
_BEARER_TOKEN = re.compile(r"^[A-Za-z0-9\-._~+/]+=*$")
# Safety-bound: an error body is read only to this size; its code is all that is kept.
_MAX_ERROR_BYTES = 16_384
# Protocol-bound: image media types the DINO request accepts as data URIs.
_MEDIA_TYPES = frozenset({"image/png", "image/jpeg", "image/webp"})


class DinoIdentityClientError(RuntimeError):
    """A metric failure with a fixed, non-sensitive code."""

    def __init__(self, code: str) -> None:
        if _ERROR_CODE.fullmatch(code) is None:
            code = "dino_error"
        super().__init__(code)
        self.code = code


@dataclass(frozen=True, slots=True)
class DinoImage:
    """One image to embed: its exact media type and encoded bytes."""

    media_type: str
    data: bytes

    def __post_init__(self) -> None:
        if self.media_type not in _MEDIA_TYPES:
            raise ValueError("DINO image media type is not allowed")
        if type(self.data) is not bytes or not self.data:
            raise ValueError("DINO image bytes must be non-empty bytes")


@dataclass(frozen=True, slots=True)
class DinoEmbeddings:
    """Pooled vectors in request order and the service identity that produced them."""

    identity_sha256: str
    vectors: tuple[tuple[float, ...], ...]


def dino_bearer_authorization(value: str) -> bytes:
    """Return the exact ``Authorization`` value for a loaded DINO service key.

    An unusable key is a setup failure whose error never contains the key.
    """

    if not isinstance(value, str) or _BEARER_TOKEN.fullmatch(value) is None:
        raise DinoIdentityClientError("service_key_invalid")
    return b"Bearer " + value.encode("ascii")


class DinoIdentityClient:
    """One bounded embeddings call per ``embed``; the HTTP client lives only inside it."""

    def __init__(
        self,
        settings: GenerationDinoClientSettings,
        *,
        authorization: bytes,
        ca_bundle: Path | None,
        transport: httpx.AsyncBaseTransport | None = None,
        monotonic: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        if not isinstance(settings, GenerationDinoClientSettings):
            raise TypeError("DINO client settings are invalid")
        if type(authorization) is not bytes or not authorization.startswith(b"Bearer "):
            raise ValueError("DINO client authorization must be a Bearer value")
        self._settings = settings
        self._authorization = authorization
        self._ca_bundle = ca_bundle
        self._transport = transport
        self._monotonic = monotonic
        self._sleep = sleep

    def __repr__(self) -> str:
        return "DinoIdentityClient(base_url=<configured>, authorization=<redacted>)"

    async def embed(
        self, images: Sequence[DinoImage], *, deadline_monotonic: float | None = None
    ) -> DinoEmbeddings:
        """Embed ``images`` in one request and return one pooled vector per image.

        ``deadline_monotonic`` is the caller's absolute deadline on this client's monotonic
        clock (``time.monotonic`` by default); the call ends at the earlier of it and
        ``total_deadline_seconds``, with ``deadline_exceeded``.
        """

        if not images or any(type(item) is not DinoImage for item in images):
            raise DinoIdentityClientError("request_invalid")
        if deadline_monotonic is not None and (
            type(deadline_monotonic) not in (int, float) or not math.isfinite(deadline_monotonic)
        ):
            raise DinoIdentityClientError("request_invalid")
        settings = self._settings
        body = _request_body(settings.model, images)
        deadline = self._monotonic() + settings.total_deadline_seconds
        if deadline_monotonic is not None:
            deadline = min(deadline, float(deadline_monotonic))
        client_kwargs: dict[str, Any] = {
            "base_url": settings.base_url,
            "follow_redirects": False,
            "trust_env": False,
            "timeout": httpx.Timeout(
                settings.read_timeout_seconds, connect=settings.connect_timeout_seconds
            ),
        }
        if self._transport is not None:
            client_kwargs["transport"] = self._transport
        else:
            try:
                client_kwargs["verify"] = client_verify(self._ca_bundle)
            except OutboundTlsError:
                raise DinoIdentityClientError("tls_configuration_invalid") from None
        async with httpx.AsyncClient(**client_kwargs) as client:
            raw, identity_sha256 = await self._exchange(client, body, deadline)
        return DinoEmbeddings(
            identity_sha256=identity_sha256,
            vectors=_parse_vectors(raw, expected=len(images), model=settings.model),
        )

    async def _exchange(
        self, client: httpx.AsyncClient, body: bytes, deadline: float
    ) -> tuple[bytes, str]:
        settings = self._settings
        headers = {
            "Authorization": self._authorization.decode("ascii"),
            "Accept": "application/json",
            "Content-Type": "application/json",
            # Identity encoding keeps the decoded byte count equal to the wire count.
            "Accept-Encoding": "identity",
        }
        last_code = "dino_unavailable"
        for attempt in range(settings.max_attempts):
            remaining = deadline - self._monotonic()
            if remaining <= 0:
                raise DinoIdentityClientError("deadline_exceeded")
            if attempt:
                pause = min(settings.retry_backoff_seconds, remaining)
                if pause > 0:
                    await self._sleep(pause)
                remaining = deadline - self._monotonic()
                if remaining <= 0:
                    raise DinoIdentityClientError("deadline_exceeded")
            timeout = httpx.Timeout(
                min(settings.read_timeout_seconds, remaining),
                connect=min(settings.connect_timeout_seconds, remaining),
            )
            try:
                # The httpx timeouts are per phase and per chunk; this bounds the attempt as
                # a whole, so a peer that trickles its body cannot outlive the deadline.
                async with asyncio.timeout(remaining) as scope:
                    async with client.stream(
                        "POST",
                        DINO_EMBEDDINGS_ROUTE,
                        content=body,
                        headers=headers,
                        timeout=timeout,
                    ) as response:
                        if response.status_code == 200:
                            return await _read_success(response, settings.max_response_bytes)
                        code = await _read_error_code(response)
                        if response.status_code not in _RETRYABLE_STATUSES:
                            raise DinoIdentityClientError(code)
                        last_code = code
            except DinoIdentityClientError:
                raise
            except TimeoutError:
                if scope.expired():
                    raise DinoIdentityClientError("deadline_exceeded") from None
                last_code = "dino_unavailable"
            except (httpx.TimeoutException, httpx.TransportError):
                last_code = "dino_unavailable"
        raise DinoIdentityClientError(last_code)


def dino_identity_client_from_settings(
    resolved: ResolvedRuntimeSettings,
    *,
    read_service_key: Callable[[str], str] | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> DinoIdentityClient | None:
    """Build the identity-metric client from ``generation_pipeline.acceptance.dino``.

    ``None`` when the profile declares no client (the metric is then ``not_configured``).
    The service key is read from ``dino.api_key_file`` through the project's strict
    secret loader and handed straight to the client (never logged or echoed); the CA
    bundle from ``dino.tls_ca_bundle_file`` is resolved, contained in the project root and
    preflighted. A key or bundle that cannot be used is a fixed setup error, never a
    silent fallback to the default trust store or to an unauthenticated call.
    ``read_service_key`` and ``transport`` are injection points for tests.
    """

    pipeline = resolved.settings.generation_pipeline
    dino = None if pipeline is None else pipeline.acceptance.dino
    if dino is None:
        return None
    try:
        if read_service_key is None:
            loader = project_service_secret_loader(resolved)
            key = loader.load(dino.api_key_file).value
        else:
            key = read_service_key(dino.api_key_file)
    except (SecretLoadError, ConfigurationError):
        raise DinoIdentityClientError("service_key_unavailable") from None
    authorization = dino_bearer_authorization(key)
    try:
        ca_bundle = resolve_ca_bundle(
            resolved.project_paths,
            dino.tls_ca_bundle_file,
            forbidden_secret_root=outbound_ca_forbidden_secret_root(resolved),
        )
    except (OutboundTlsError, ConfigurationError):
        raise DinoIdentityClientError("tls_ca_bundle_unavailable") from None
    return DinoIdentityClient(
        dino, authorization=authorization, ca_bundle=ca_bundle, transport=transport
    )


def _request_body(model: str, images: Sequence[DinoImage]) -> bytes:
    uris = [
        f"data:{item.media_type};base64,{base64.b64encode(item.data).decode('ascii')}"
        for item in images
    ]
    return json.dumps(
        {"model": model, "input": uris, "encoding_format": "float", "output_format": "pooled"},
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
            raise DinoIdentityClientError("response_too_large")
    return bytes(data)


async def _read_success(response: httpx.Response, limit: int) -> tuple[bytes, str]:
    if response.headers.get(DINO_PROTOCOL_HEADER) != DINO_PROTOCOL_VERSION:
        raise DinoIdentityClientError("protocol_mismatch")
    declared = response.headers.get("content-length")
    if declared is not None and (not declared.isdigit() or int(declared) > limit):
        raise DinoIdentityClientError("response_too_large")
    identity = response.headers.get("x-dino-identity", "")
    if re.fullmatch(r"[0-9a-f]{64}", identity) is None:
        raise DinoIdentityClientError("protocol_mismatch")
    return await _read_bounded(response, limit), identity


async def _read_error_code(response: httpx.Response) -> str:
    try:
        raw = await _read_bounded(response, _MAX_ERROR_BYTES)
        value = loads_bounded(raw.decode("utf-8"), max_depth=MAX_REQUEST_JSON_DEPTH)
        code = value["error"]["code"]
    except (DinoIdentityClientError, ValueError, KeyError, TypeError, RecursionError):
        return "dino_error"
    return code if isinstance(code, str) and _ERROR_CODE.fullmatch(code) else "dino_error"


def _parse_vectors(raw: bytes, *, expected: int, model: str) -> tuple[tuple[float, ...], ...]:
    try:
        payload = loads_bounded(raw.decode("utf-8"), max_depth=MAX_REQUEST_JSON_DEPTH)
    except (ValueError, RecursionError):
        raise DinoIdentityClientError("response_invalid") from None
    if (
        not isinstance(payload, dict)
        or payload.get("object") != "list"
        or payload.get("model") != model
        or not isinstance(payload.get("data"), list)
        or len(payload["data"]) != expected
    ):
        raise DinoIdentityClientError("response_invalid")
    vectors: list[tuple[float, ...] | None] = [None] * expected
    for entry in payload["data"]:
        if not isinstance(entry, dict) or entry.get("object") != "embedding":
            raise DinoIdentityClientError("response_invalid")
        index = entry.get("index")
        embedding = entry.get("embedding")
        if (
            type(index) is not int
            or not 0 <= index < expected
            or vectors[index] is not None
            or not isinstance(embedding, list)
            or not embedding
        ):
            raise DinoIdentityClientError("response_invalid")
        values: list[float] = []
        for number in embedding:
            if type(number) not in (int, float) or not math.isfinite(number):
                raise DinoIdentityClientError("response_invalid")
            values.append(float(number))
        vectors[index] = tuple(values)
    result = tuple(item for item in vectors if item is not None)
    if len(result) != expected or len({len(item) for item in result}) != 1:
        raise DinoIdentityClientError("response_invalid")
    return result


__all__ = [
    "DINO_EMBEDDINGS_ROUTE",
    "DINO_PROTOCOL_VERSION",
    "DinoEmbeddings",
    "DinoIdentityClient",
    "DinoIdentityClientError",
    "DinoImage",
    "dino_bearer_authorization",
    "dino_identity_client_from_settings",
]
