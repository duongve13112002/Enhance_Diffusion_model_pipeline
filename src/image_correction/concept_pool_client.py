"""Async client of the knowledge service's versioned concept-pool route (R3-ROUTE-A-W2).

The generation host asks the pool of one keyword text and later freezes the pick on the
auto-bundle request, so the client authenticates as the same ``generation_retrieval`` principal as
the bundle client (the service binds a pool to its principal). It speaks only the versioned HTTP
contract: ``POST /knowledge-v1/concept-pool`` with the scoped service key as a Bearer value, one
attempt inside ``pool_seconds`` (the connection included), no redirect, no retry and no
environment proxy. The body is read under ``max_response_bytes`` before it is buffered, parsed
with duplicate keys and non-finite numbers refused and validated by the strict
``ConceptPoolResponse`` model. It is accepted only when its version, job id and request digest
equal this request's; anything else is a closed ``ConceptPoolClientError`` code and the caller
skips route A for that keyword. The key lives in memory, travels only in the ``Authorization``
header and never appears in an error or a ``repr``.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any, Final

import httpx
from pydantic import ValidationError

from image_correction.concept_pool_contracts import (
    CONCEPT_POOL_CONTRACT_VERSION,
    CONTRACT_VERSION_UNSUPPORTED,
    POOL_CONTRACT_VERSIONS,
    ConceptPoolRequest,
    ConceptPoolResponse,
    PoolContractMismatchError,
    PoolContractVersion,
    configured_pool_version,
)
from image_correction.config import (
    CorrectionReferenceKnowledgeSettings,
    GenerationConceptSelectionSettings,
    ResolvedRuntimeSettings,
)
from image_correction.json_depth import MAX_REQUEST_JSON_DEPTH, loads_bounded
from image_correction.knowledge_service_identity import CONCEPT_POOL_ROUTE
from image_correction.outbound_tls import OutboundTlsError, client_verify
from image_correction.wait_limits import bounded_wait

# Protocol-bound: the error-code grammar of the knowledge error body.
_ERROR_CODE: Final = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
# Safety-bound: an error body is read only to this size; its code is all that is kept.
_MAX_ERROR_BYTES: Final = 16_384


class ConceptPoolClientError(RuntimeError):
    """A pool failure with a fixed, non-sensitive code."""

    def __init__(self, code: str, *, mismatch: PoolContractMismatchError | None = None) -> None:
        if _ERROR_CODE.fullmatch(code) is None:
            code = "knowledge_error"
        super().__init__(code if mismatch is None else str(mismatch))
        self.code = code


class KnowledgeConceptPoolClient:
    """One bounded pool request per call; the HTTP client lives only inside the call."""

    def __init__(
        self,
        *,
        base_url: str,
        authorization: bytes,
        ca_bundle: Path | None,
        connect_timeout_seconds: float,
        pool_seconds: float,
        max_response_bytes: int,
        transport: httpx.AsyncBaseTransport | None = None,
        contract_version: PoolContractVersion = CONCEPT_POOL_CONTRACT_VERSION,
    ) -> None:
        if type(authorization) is not bytes or not authorization.startswith(b"Bearer "):
            raise ValueError("concept pool client authorization must be a Bearer value")
        if (
            not isinstance(base_url, str)
            or not base_url
            or not pool_seconds > 0
            or not connect_timeout_seconds > 0
            or type(max_response_bytes) is not int
            or max_response_bytes < 1
            or contract_version not in POOL_CONTRACT_VERSIONS
        ):
            raise ValueError("concept pool client settings are invalid")
        self._base_url = base_url
        self._authorization = authorization
        self._ca_bundle = ca_bundle
        self._connect_timeout = connect_timeout_seconds
        self._pool_seconds = pool_seconds
        self._max_response_bytes = max_response_bytes
        self._transport = transport
        self._contract_version = contract_version

    def __repr__(self) -> str:
        return "KnowledgeConceptPoolClient(base_url=<configured>, authorization=<redacted>)"

    def make_request(self, *, job_id: str, text: str) -> ConceptPoolRequest:
        return ConceptPoolRequest(contract_version=self._contract_version, job_id=job_id, text=text)

    async def pool(self, request: ConceptPoolRequest) -> ConceptPoolResponse:
        """The verified response of one pool request, or a ``ConceptPoolClientError``."""

        if not isinstance(request, ConceptPoolRequest):
            raise ConceptPoolClientError("request_invalid")
        if request.contract_version != self._contract_version:
            raise ConceptPoolClientError(
                CONTRACT_VERSION_UNSUPPORTED,
                mismatch=PoolContractMismatchError(
                    self._contract_version, request.contract_version
                ),
            )
        kwargs: dict[str, Any] = {
            "base_url": self._base_url,
            "follow_redirects": False,
            "trust_env": False,
            "timeout": httpx.Timeout(
                bounded_wait(self._pool_seconds), connect=bounded_wait(self._connect_timeout)
            ),
        }
        if self._transport is not None:
            kwargs["transport"] = self._transport
        else:
            try:
                kwargs["verify"] = client_verify(self._ca_bundle)
            except OutboundTlsError:
                raise ConceptPoolClientError("tls_configuration_invalid") from None
        body = request.model_dump_json().encode("utf-8")
        headers = {
            "Authorization": self._authorization.decode("ascii"),
            "Accept": "application/json",
            "Content-Type": "application/json",
            # Identity encoding keeps the decoded byte count equal to the wire count.
            "Accept-Encoding": "identity",
        }
        try:
            async with asyncio.timeout(self._pool_seconds):
                async with httpx.AsyncClient(**kwargs) as client:
                    async with client.stream(
                        "POST", CONCEPT_POOL_ROUTE, content=body, headers=headers
                    ) as response:
                        data = await self._read(response)
        except TimeoutError:
            raise ConceptPoolClientError("knowledge_timeout") from None
        except httpx.TimeoutException:
            raise ConceptPoolClientError("knowledge_timeout") from None
        except (httpx.TransportError, httpx.StreamError):
            raise ConceptPoolClientError("knowledge_transport_failed") from None
        return _verified(_parse(data, self._contract_version), request)

    async def _read(self, response: httpx.Response) -> bytes:
        status = response.status_code
        if 300 <= status < 400:
            raise ConceptPoolClientError("redirect_refused")
        if status != 200:
            raise await _response_error(response, self._contract_version)
        media = response.headers.get("content-type", "").split(";", 1)[0].strip().casefold()
        if media != "application/json":
            raise ConceptPoolClientError("response_media_type_mismatch")
        if response.headers.get("content-encoding", "identity") != "identity":
            raise ConceptPoolClientError("response_encoding_refused")
        return await _read_bounded(response, self._max_response_bytes)


async def _read_bounded(response: httpx.Response, limit: int) -> bytes:
    declared = response.headers.get("content-length")
    if declared is not None:
        try:
            if int(declared) > limit:
                raise ConceptPoolClientError("response_too_large")
        except ValueError:
            raise ConceptPoolClientError("response_length_invalid") from None
    body = bytearray()
    async for chunk in response.aiter_bytes():
        if len(body) + len(chunk) > limit:
            raise ConceptPoolClientError("response_too_large")
        body.extend(chunk)
    if not body:
        raise ConceptPoolClientError("response_empty")
    return bytes(body)


def configured_concept_pool_client(
    resolved: ResolvedRuntimeSettings,
    knowledge: CorrectionReferenceKnowledgeSettings,
    selection: GenerationConceptSelectionSettings,
) -> Callable[[], KnowledgeConceptPoolClient]:
    """Use the same knowledge principal as the subsequent bundle freeze."""

    from image_correction.auto_reference_client import knowledge_bearer_authorization
    from image_correction.config import (
        outbound_ca_forbidden_secret_root,
        project_service_secret_loader,
    )
    from image_correction.outbound_tls import resolve_ca_bundle

    service = resolved.settings.knowledge
    version = configured_pool_version(
        has_reference_selection=service is not None and service.reference_selection is not None
    )

    def create() -> KnowledgeConceptPoolClient:
        secret = project_service_secret_loader(resolved).load(knowledge.api_key_file)
        return KnowledgeConceptPoolClient(
            base_url=knowledge.base_url,
            authorization=knowledge_bearer_authorization(secret),
            ca_bundle=resolve_ca_bundle(
                resolved.project_paths,
                knowledge.tls_ca_bundle_file,
                forbidden_secret_root=outbound_ca_forbidden_secret_root(resolved),
            ),
            connect_timeout_seconds=knowledge.connect_timeout_seconds,
            pool_seconds=selection.pool_timeout_seconds,
            max_response_bytes=selection.max_pool_response_bytes,
            contract_version=version,
        )

    return create


async def _response_error(
    response: httpx.Response, request_version: PoolContractVersion
) -> ConceptPoolClientError:
    status = response.status_code
    fallback = f"knowledge_http_{status}" if 400 <= status < 600 else "knowledge_error"
    try:
        payload = loads_bounded(
            await _read_bounded(response, _MAX_ERROR_BYTES), max_depth=MAX_REQUEST_JSON_DEPTH
        )
        error = payload["error"]
        code = error["code"]
    except (ConceptPoolClientError, ValueError, KeyError, TypeError):
        return ConceptPoolClientError(fallback)
    if code == CONTRACT_VERSION_UNSUPPORTED:
        for expected in POOL_CONTRACT_VERSIONS:
            mismatch = PoolContractMismatchError(expected, request_version)
            if expected != request_version and error.get("message") == str(mismatch):
                return ConceptPoolClientError(code, mismatch=mismatch)
    if isinstance(code, str) and _ERROR_CODE.fullmatch(code):
        return ConceptPoolClientError(code)
    return ConceptPoolClientError(fallback)


def _parse(
    data: bytes, expected_version: PoolContractVersion = CONCEPT_POOL_CONTRACT_VERSION
) -> ConceptPoolResponse:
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
        version = payload.get("contract_version") if isinstance(payload, dict) else None
        if isinstance(version, str) and version != expected_version:
            for received in POOL_CONTRACT_VERSIONS:
                if version == received:
                    raise ConceptPoolClientError(
                        CONTRACT_VERSION_UNSUPPORTED,
                        mismatch=PoolContractMismatchError(expected_version, received),
                    )
            raise ConceptPoolClientError(CONTRACT_VERSION_UNSUPPORTED)
        return ConceptPoolResponse.model_validate(payload)
    except ConceptPoolClientError:
        raise
    except (ValueError, ValidationError, RecursionError):
        raise ConceptPoolClientError("response_invalid") from None


def _verified(response: ConceptPoolResponse, request: ConceptPoolRequest) -> ConceptPoolResponse:
    if response.job_id != request.job_id:
        raise ConceptPoolClientError("response_job_mismatch")
    if response.request_sha256 != request.sha256():
        raise ConceptPoolClientError("response_request_mismatch")
    return response


__all__ = [
    "CONTRACT_VERSION_UNSUPPORTED",
    "ConceptPoolClientError",
    "KnowledgeConceptPoolClient",
]
