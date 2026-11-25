"""Async client of the knowledge service's ``concept-retrieval-v2`` route (C2).

The client speaks only the versioned HTTP contract (no shared filesystem, no model). One call:
``POST /knowledge-v1/concept-retrieval`` with the scoped service key as a Bearer value, a single
attempt inside ``retrieval_seconds`` (the connection included), no redirect, no retry and no
environment proxy. The response body is read under ``max_response_bytes`` before it is buffered,
parsed with duplicate keys and non-finite numbers refused, and validated by the strict
``ConceptRetrievalResponse`` model. It is accepted only when its version, job id and request
digest equal this request's; anything else is a closed ``ConceptRetrievalClientError`` code and
the caller treats it as "no concepts". The key lives in memory, travels only in the
``Authorization`` header and never appears in an error or a ``repr``.
"""

from __future__ import annotations

import asyncio
import re
from pathlib import Path
from typing import Any, Final

import httpx
from pydantic import ValidationError

from image_correction.concept_retrieval_contracts import (
    CONCEPT_RETRIEVAL_CONTRACT_VERSION,
    ConceptRetrievalIdentity,
    ConceptRetrievalRequest,
    ConceptRetrievalResponse,
)
from image_correction.config import ConceptRetrievalClientSettings
from image_correction.json_depth import MAX_REQUEST_JSON_DEPTH, loads_bounded
from image_correction.knowledge_service_identity import CONCEPT_RETRIEVAL_ROUTE
from image_correction.outbound_tls import OutboundTlsError, client_verify
from image_correction.wait_limits import bounded_wait

# Protocol-bound: the error-code grammar of the knowledge error body.
_ERROR_CODE: Final = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
# Safety-bound: an error body is read only to this size; its code is all that is kept.
_MAX_ERROR_BYTES: Final = 16_384
# Protocol-bound: the failure code of a reply of another contract version.
CONTRACT_VERSION_UNSUPPORTED: Final = "contract_version_unsupported"
# Protocol-bound: the failure code of an ``ok`` reply whose identity (the snapshot and the five
# component digests) is missing, null, incomplete or malformed. The concepts cannot be tied to what
# produced them, so the caller treats the plan as untrusted (``ledger_untrusted``), not just empty.
IDENTITY_UNBOUND: Final = "identity_unbound"


class ConceptRetrievalClientError(RuntimeError):
    """A retrieval failure with a fixed, non-sensitive code.

    ``status`` is the HTTP status of a service answer (None otherwise); it classifies the
    failure, while the code stays the service's own specific cause.
    """

    def __init__(self, code: str, *, status: int | None = None) -> None:
        if _ERROR_CODE.fullmatch(code) is None:
            code = "knowledge_error"
        super().__init__(code)
        self.code = code
        self.status = status if type(status) is int and 100 <= status <= 599 else None


class KnowledgeConceptClient:
    """One bounded retrieval per call; the HTTP client lives only inside the call."""

    def __init__(
        self,
        settings: ConceptRetrievalClientSettings,
        *,
        authorization: bytes,
        ca_bundle: Path | None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if not isinstance(settings, ConceptRetrievalClientSettings):
            raise TypeError("concept client settings are invalid")
        if type(authorization) is not bytes or not authorization.startswith(b"Bearer "):
            raise ValueError("concept client authorization must be a Bearer value")
        self._settings = settings
        self._authorization = authorization
        self._ca_bundle = ca_bundle
        self._transport = transport

    def __repr__(self) -> str:
        return "KnowledgeConceptClient(base_url=<configured>, authorization=<redacted>)"

    async def retrieve(self, request: ConceptRetrievalRequest) -> ConceptRetrievalResponse:
        """The verified response of one retrieval, or a ``ConceptRetrievalClientError``."""

        if not isinstance(request, ConceptRetrievalRequest):
            raise ConceptRetrievalClientError("request_invalid")
        settings = self._settings
        kwargs: dict[str, Any] = {
            "base_url": settings.base_url,
            "follow_redirects": False,
            "trust_env": False,
            "timeout": httpx.Timeout(
                bounded_wait(settings.retrieval_seconds),
                connect=bounded_wait(settings.connect_timeout_seconds),
            ),
        }
        if self._transport is not None:
            kwargs["transport"] = self._transport
        else:
            try:
                kwargs["verify"] = client_verify(self._ca_bundle)
            except OutboundTlsError:
                raise ConceptRetrievalClientError("tls_configuration_invalid") from None
        body = request.model_dump_json().encode("utf-8")
        headers = {
            "Authorization": self._authorization.decode("ascii"),
            "Accept": "application/json",
            "Content-Type": "application/json",
            # Identity encoding keeps the decoded byte count equal to the wire count.
            "Accept-Encoding": "identity",
        }
        try:
            async with asyncio.timeout(settings.retrieval_seconds):
                async with httpx.AsyncClient(**kwargs) as client:
                    async with client.stream(
                        "POST", CONCEPT_RETRIEVAL_ROUTE, content=body, headers=headers
                    ) as response:
                        data = await self._read(response)
        except TimeoutError:
            raise ConceptRetrievalClientError("knowledge_timeout") from None
        except httpx.TimeoutException:
            raise ConceptRetrievalClientError("knowledge_timeout") from None
        except (httpx.TransportError, httpx.StreamError):
            raise ConceptRetrievalClientError("knowledge_transport_failed") from None
        return _verified(_parse(data), request)

    async def _read(self, response: httpx.Response) -> bytes:
        status = response.status_code
        if 300 <= status < 400:
            raise ConceptRetrievalClientError("redirect_refused")
        if status != 200:
            raise ConceptRetrievalClientError(await _error_code(response, status), status=status)
        media = response.headers.get("content-type", "").split(";", 1)[0].strip().casefold()
        if media != "application/json":
            raise ConceptRetrievalClientError("response_media_type_mismatch")
        if response.headers.get("content-encoding", "identity") != "identity":
            raise ConceptRetrievalClientError("response_encoding_refused")
        return await _read_bounded(response, self._settings.max_response_bytes)


async def _read_bounded(response: httpx.Response, limit: int) -> bytes:
    declared = response.headers.get("content-length")
    if declared is not None:
        try:
            if int(declared) > limit:
                raise ConceptRetrievalClientError("response_too_large")
        except ValueError:
            raise ConceptRetrievalClientError("response_length_invalid") from None
    body = bytearray()
    async for chunk in response.aiter_bytes():
        if len(body) + len(chunk) > limit:
            raise ConceptRetrievalClientError("response_too_large")
        body.extend(chunk)
    if not body:
        raise ConceptRetrievalClientError("response_empty")
    return bytes(body)


async def _error_code(response: httpx.Response, status: int) -> str:
    try:
        payload = loads_bounded(
            await _read_bounded(response, _MAX_ERROR_BYTES), max_depth=MAX_REQUEST_JSON_DEPTH
        )
        code = payload["error"]["code"]
    except (ConceptRetrievalClientError, ValueError, KeyError, TypeError):
        return f"knowledge_http_{status}" if 400 <= status < 600 else "knowledge_error"
    if isinstance(code, str) and _ERROR_CODE.fullmatch(code):
        return code
    return f"knowledge_http_{status}"


def _parse(data: bytes) -> ConceptRetrievalResponse:
    def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        value: dict[str, Any] = {}
        for key, item in pairs:
            if key in value:
                raise ValueError("duplicate response key")
            value[key] = item
        return value

    def reject_constant(_: str) -> None:
        raise ValueError("non-finite response value")

    try:
        payload = loads_bounded(
            data,
            max_depth=MAX_REQUEST_JSON_DEPTH,
            object_pairs_hook=unique,
            parse_constant=reject_constant,
        )
        # A reply of another version is named, not reported as malformed: the peer is at
        # another build and the operator must align the services.
        version = payload.get("contract_version") if isinstance(payload, dict) else None
        if isinstance(version, str) and version != CONCEPT_RETRIEVAL_CONTRACT_VERSION:
            raise ConceptRetrievalClientError(CONTRACT_VERSION_UNSUPPORTED)
        if isinstance(payload, dict) and payload.get("status") == "ok":
            try:
                ConceptRetrievalIdentity.model_validate(payload.get("identity"))
            except ValidationError:
                raise ConceptRetrievalClientError(IDENTITY_UNBOUND) from None
        return ConceptRetrievalResponse.model_validate(payload)
    except ConceptRetrievalClientError:
        raise
    except (ValueError, ValidationError, RecursionError):
        raise ConceptRetrievalClientError("response_invalid") from None


def _verified(
    response: ConceptRetrievalResponse, request: ConceptRetrievalRequest
) -> ConceptRetrievalResponse:
    if response.job_id != request.job_id:
        raise ConceptRetrievalClientError("response_job_mismatch")
    if response.request_sha256 != request.sha256():
        raise ConceptRetrievalClientError("response_request_mismatch")
    return response


__all__ = [
    "CONTRACT_VERSION_UNSUPPORTED",
    "IDENTITY_UNBOUND",
    "ConceptRetrievalClientError",
    "KnowledgeConceptClient",
]
