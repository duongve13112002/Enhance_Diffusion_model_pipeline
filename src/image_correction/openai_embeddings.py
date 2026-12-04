"""Bounded OpenAI-compatible Embeddings transport for external services."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import math
import re
import threading
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass
from itertools import islice
from pathlib import Path
from typing import Any, Literal, Protocol, TypeVar

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictFloat,
    StrictInt,
    field_validator,
    model_validator,
)

from image_correction.admitted_threads import OwnedOperation, submit_ephemeral_cpu_work
from image_correction.client_dispatch import EndpointPool
from image_correction.embedding_families import (
    EMBEDDING_IDENTITY_REQUEST_HEADER,
    EMBEDDING_IDENTITY_RESPONSE_HEADER,
    EMBEDDING_IDENTITY_SCHEMA,
    MISTRAL_EMBEDDING_FAMILY,
    EmbeddingRunIdentity,
)
from image_correction.endpoint_identity import embedding_identity_of
from image_correction.endpoint_settings import DispatchSettings
from image_correction.json_depth import MAX_REQUEST_JSON_DEPTH, loads_bounded
from image_correction.openai_transport_safety import (
    reject_ambient_openai_configuration,
    validate_openai_model_identifier,
)
from image_correction.outbound_tls import client_verify, require_https_for_bundle
from image_correction.qwen_client import CredentialProvider, validate_base_url
from image_correction.sdk_dispatch import AsyncSdkDispatcher, SyncSdkDispatcher, build_sdk_pool
from image_correction.wait_limits import bounded_ssize, bounded_wait

OPENAI_EMBEDDINGS_PROTOCOL: Literal["openai_embeddings"] = "openai_embeddings"
OPENAI_SDK_REVISION: Literal["openai-3.13.0"] = "openai-3.13.0"
OPENAI_EMBEDDINGS_ROUTE: Literal["/embeddings"] = "/embeddings"
EMBEDDING_PROBE_REVISION: Literal["openai_embeddings_probe_v2"] = "openai_embeddings_probe_v2"
# Protocol-bound: the evidence revision that qualifies the ``input_kind_header_v1`` role
# contract. Plain ``openai_embeddings_probe_v2`` evidence never qualifies it (R3-E2 A2).
EMBEDDING_ROLE_PROBE_REVISION: Literal["openai_embeddings_role_probe_v1"] = (
    "openai_embeddings_role_probe_v1"
)
_ParsedT = TypeVar("_ParsedT")


def _unique_service_info_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate embedding service-info field")
        result[key] = value
    return result


# Protocol-bound: the grammar of a service error ``code`` and its additive ``cause`` field. A
# value outside it is dropped (never passed on), so the field can carry only a fixed code.
EMBEDDING_ERROR_CODE_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
# Safety-bound: an error body is read only to this size; its two codes are all that is kept.
_MAX_ERROR_BODY_BYTES = 16_384
logger = logging.getLogger(__name__)


def embedding_error_code(value: object) -> str | None:
    """``value`` when it is a fixed-grammar error code, else ``None`` (fail closed)."""

    if isinstance(value, str) and EMBEDDING_ERROR_CODE_PATTERN.fullmatch(value):
        return value
    return None


class OpenAIEmbeddingError(RuntimeError):
    """A fixed, redacted embedding transport or response failure.

    ``status_code``, ``remote_code`` (the service ``error.code``) and ``cause`` (the optional
    additive ``error.cause``: the backend refusal code) are set only when the service answered
    with an HTTP error; each is a fixed-grammar code or integer, never message text.
    """

    def __init__(
        self,
        code: str,
        message: str,
        *,
        retryable: bool = False,
        status_code: int | None = None,
        remote_code: str | None = None,
        cause: str | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.retryable = retryable
        self.status_code = status_code
        self.remote_code = remote_code
        self.cause = cause

    @property
    def specific_code(self) -> str | None:
        """The most specific service code: the backend cause, else the service error code."""

        return self.cause or self.remote_code


def _error_body_fields(body: object) -> tuple[str | None, str | None]:
    """``(code, cause)`` of a parsed OpenAI-style error body (``{"error": {...}}`` or inner)."""

    if isinstance(body, Mapping) and isinstance(body.get("error"), Mapping):
        body = body["error"]
    if not isinstance(body, Mapping):
        return None, None
    return embedding_error_code(body.get("code")), embedding_error_code(body.get("cause"))


def _status_failure(
    error: BaseException,
    *,
    status_code: int | None = None,
    body: object = None,
    retryable: bool = False,
) -> OpenAIEmbeddingError:
    """Build and log the redacted failure of a transport error, keeping status and codes."""

    if status_code is None:
        raw = getattr(error, "status_code", None)
        status_code = raw if isinstance(raw, int) and not isinstance(raw, bool) else None
        body = getattr(error, "body", None)
    if status_code is not None and not 100 <= status_code <= 599:
        status_code = None
    remote_code, cause = _error_body_fields(body)
    logger.warning(
        "embedding_request_failed status=%s code=%s cause=%s exception=%s",
        status_code,
        remote_code,
        cause,
        type(error).__name__,
    )
    return OpenAIEmbeddingError(
        "embedding_request_failed",
        "Embedding request failed.",
        retryable=retryable,
        status_code=status_code,
        remote_code=remote_code,
        cause=cause,
    )


class OpenAIEmbeddingConfig(BaseModel):
    """Explicit operational settings for one external Embeddings endpoint."""

    model_config = ConfigDict(
        extra="forbid", frozen=True, hide_input_in_errors=True, allow_inf_nan=False
    )

    protocol: Literal["openai_embeddings"]
    protocol_revision: Literal["openai-3.13.0"]
    endpoint_route: Literal["/embeddings"]
    base_url: str
    model: str
    dimensions: StrictInt | None
    encoding_format: Literal["float"]
    max_batch_size: StrictInt
    max_concurrent_requests: StrictInt
    request_timeout_seconds: StrictFloat
    max_input_characters: StrictInt
    max_response_bytes: StrictInt
    # SDK ``max_retries`` of both transports (timeouts, connection errors, 408/409/429/5xx);
    # an embedding request is idempotent. Each attempt gets the full ``request_timeout_seconds``
    # and the SDK waits between attempts (backoff up to 8 s, or a server ``Retry-After`` up to
    # 120 s), so the profile validator bounds (1 + n) x timeout by the enclosing deadline.
    transport_retries: StrictInt
    # ``forbid`` sends the plain OpenAI request. ``input_kind_header_v1`` adds only the
    # project role header for this project's own embed-serve, which then owns the prompts
    # (R3-E2 PM decision 1); no other extension is ever sent.
    backend_extension_policy: Literal["forbid", "input_kind_header_v1"]
    # Resolved, preflighted CA bundle of the binding (``tls_ca_bundle_file``); None
    # keeps the default trust store.
    tls_ca_bundle: Path | None = None
    # The binding's ``endpoints`` and ``dispatch``; empty/None is the one ``base_url`` with
    # the SDK's own retries. ``base_url`` is the first endpoint: the probe and service-info
    # evidence are bound to it, and the other endpoints are used only after their
    # service-info identity matched the first one's.
    endpoints: tuple[str, ...] = ()
    dispatch: DispatchSettings | None = None

    @field_validator("base_url")
    @classmethod
    def normalize_base_url(cls, value: str) -> str:
        return validate_base_url(value, allow_remote_endpoint=True)

    @field_validator("endpoints")
    @classmethod
    def normalize_endpoints(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(validate_base_url(url, allow_remote_endpoint=True) for url in value)

    @field_validator("model")
    @classmethod
    def validate_model(cls, value: str) -> str:
        return validate_openai_model_identifier(value)

    @model_validator(mode="after")
    def validate_tls_ca_bundle(self) -> OpenAIEmbeddingConfig:
        for url in self.endpoints or (self.base_url,):
            require_https_for_bundle(self.tls_ca_bundle, url, "OpenAI embeddings")
        return self

    @model_validator(mode="after")
    def validate_endpoint_dispatch(self) -> OpenAIEmbeddingConfig:
        if (self.dispatch is None) != (not self.endpoints):
            raise ValueError("endpoints and dispatch must be set together")
        if self.endpoints and self.endpoints[0] != self.base_url:
            raise ValueError("base_url must be the first configured endpoint")
        return self

    @model_validator(mode="after")
    def validate_operational_bounds(self) -> OpenAIEmbeddingConfig:
        if self.dimensions is not None and self.dimensions < 1:
            raise ValueError("dimensions is below its supported minimum 1")
        integer_floors = {
            "max_batch_size": (self.max_batch_size, 1),
            "max_concurrent_requests": (self.max_concurrent_requests, 2),
            "max_input_characters": (self.max_input_characters, 1),
            "max_response_bytes": (self.max_response_bytes, 1),
        }
        for name, (value, lower) in integer_floors.items():
            if value < lower:
                raise ValueError(f"{name} is below its supported minimum {lower}")
        if not math.isfinite(self.request_timeout_seconds) or self.request_timeout_seconds <= 0.0:
            raise ValueError("request_timeout_seconds must be finite and positive")
        if self.transport_retries < 0:
            raise ValueError("transport_retries cannot be negative")
        return self


@dataclass(frozen=True, slots=True)
class EmbeddingBatchResult:
    """Ordered finite vectors returned by the explicitly selected model."""

    model: str
    dimensions: int
    vectors: tuple[tuple[float, ...], ...]
    response_sha256: str
    prompt_tokens: int | None = None
    # Absent on legacy transports; digest-v2 callers must require an exact match.
    identity_sha256: str | None = None


class EmbeddingProbeEvidence(BaseModel):
    """Hash-bound observation from an exercised Embeddings request."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    probe_revision: Literal["openai_embeddings_probe_v2"]
    protocol: Literal["openai_embeddings"]
    protocol_revision: Literal["openai-3.13.0"]
    endpoint_route: Literal["/embeddings"]
    base_url: str
    model: str
    backend_revision: str
    dimensions: StrictInt
    encoding_format: Literal["float"]
    observed_batch_size: StrictInt
    response_sha256: str

    @field_validator("base_url")
    @classmethod
    def normalize_base_url(cls, value: str) -> str:
        return validate_base_url(value, allow_remote_endpoint=True)

    @field_validator("model")
    @classmethod
    def validate_model(cls, value: str) -> str:
        return validate_openai_model_identifier(value)

    @field_validator("backend_revision")
    @classmethod
    def validate_backend_revision(cls, value: str) -> str:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}", value):
            raise ValueError("backend_revision must be explicit and bounded")
        return value

    @field_validator("response_sha256")
    @classmethod
    def validate_digest(cls, value: str) -> str:
        if len(value) != 64 or any(character not in "0123456789abcdef" for character in value):
            raise ValueError("response_sha256 must be a lowercase SHA-256 digest")
        return value

    @model_validator(mode="after")
    def validate_observation(self) -> EmbeddingProbeEvidence:
        if self.dimensions < 1:
            raise ValueError("dimensions is below its supported minimum 1")
        if self.observed_batch_size < 1:
            raise ValueError("observed_batch_size is below its supported minimum 1")
        return self


# Protocol-bound: the project role header and its values (embedding_server.py). The
# server echoes the role it applied in the same response header.
EMBEDDING_INPUT_KIND_HEADER: Literal["X-Image-Correction-Input-Kind"] = (
    "X-Image-Correction-Input-Kind"
)
_INPUT_KIND_VALUES = {"query": "query-v1", "document": "document-v1"}
# Protocol-bound: the role the service echoes for an image batch, and the media types its
# data-URI grammar accepts (the service re-checks the configured subset).
_IMAGE_ROLE_VALUE = "image-v1"
_IMAGE_MEDIA_TYPES = frozenset({"image/png", "image/jpeg", "image/webp"})
# Both text roles, in the order a role probe exercises them.
_PROBED_ROLES: tuple[Literal["query", "document"], ...] = ("query", "document")


@dataclass(frozen=True, slots=True)
class EmbeddingRoleReply:
    """A role-header response plus the role value the endpoint echoed (None if absent).

    Under ``input_kind_header_v1`` a transport returns this instead of the bare response,
    so the client can refuse an endpoint that did not acknowledge the requested role.
    """

    response: Any
    acknowledged_input_kind: str | None


class EmbeddingRoleObservation(BaseModel):
    """One exercised text role: the header sent, the echo observed and the output hashes."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    input_kind: Literal["query", "document"]
    header_value: Literal["query-v1", "document-v1"]
    acknowledged_value: Literal["query-v1", "document-v1"]
    response_sha256: str
    vectors_sha256: str

    @field_validator("response_sha256", "vectors_sha256")
    @classmethod
    def validate_digest(cls, value: str) -> str:
        return _require_sha256(value)

    @model_validator(mode="after")
    def validate_acknowledgement(self) -> EmbeddingRoleObservation:
        if self.header_value != _INPUT_KIND_VALUES[self.input_kind]:
            raise ValueError("header_value does not encode input_kind")
        if self.acknowledged_value != self.header_value:
            raise ValueError("the endpoint did not acknowledge the requested role")
        return self


class _RoleProbeEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    protocol: Literal["openai_embeddings"]
    protocol_revision: Literal["openai-3.13.0"]
    endpoint_route: Literal["/embeddings"]
    base_url: str
    model: str
    backend_revision: str
    dimensions: StrictInt
    encoding_format: Literal["float"]
    backend_extension_policy: Literal["input_kind_header_v1"]
    observed_batch_size: StrictInt
    roles: tuple[EmbeddingRoleObservation, ...]

    @field_validator("base_url")
    @classmethod
    def normalize_base_url(cls, value: str) -> str:
        return validate_base_url(value, allow_remote_endpoint=True)

    @field_validator("model")
    @classmethod
    def validate_model(cls, value: str) -> str:
        return validate_openai_model_identifier(value)

    @field_validator("backend_revision")
    @classmethod
    def validate_backend_revision(cls, value: str) -> str:
        return _require_backend_revision(value)

    @model_validator(mode="after")
    def validate_observation(self) -> _RoleProbeEvidence:
        if self.dimensions < 1:
            raise ValueError("dimensions is below its supported minimum 1")
        if self.observed_batch_size < 1:
            raise ValueError("observed_batch_size is below its supported minimum 1")
        if tuple(role.input_kind for role in self.roles) != _PROBED_ROLES:
            raise ValueError("a role probe exercises exactly the query and document roles")
        return self


class EmbeddingRoleProbeEvidence(_RoleProbeEvidence):
    """The prompted roles acknowledge each request and generate distinct vectors."""

    probe_revision: Literal["openai_embeddings_role_probe_v1"]

    @model_validator(mode="after")
    def validate_distinct_roles(self) -> EmbeddingRoleProbeEvidence:
        if self.roles[0].vectors_sha256 == self.roles[1].vectors_sha256:
            raise ValueError("the endpoint returned the same vectors for both roles")
        return self


class MistralRoleProbeEvidence(_RoleProbeEvidence):
    """Qualify two acknowledged raw-text roles and bind the observed service identity."""

    probe_revision: Literal["openai_embeddings_mistral_role_probe_v1"]
    identity: EmbeddingRunIdentity
    parity_atol: StrictFloat = Field(ge=0, allow_inf_nan=False)
    observed_max_delta: StrictFloat = Field(ge=0, allow_inf_nan=False)
    contrast_vector_sha256: tuple[str, str]

    @model_validator(mode="after")
    def validate_raw_roles(self) -> MistralRoleProbeEvidence:
        if (
            self.identity.family != MISTRAL_EMBEDDING_FAMILY
            or self.identity.model != self.model
            or self.identity.revision != self.backend_revision
            or self.identity.dimensions != self.dimensions
            or self.observed_batch_size != len(self.contrast_vector_sha256)
            or self.observed_max_delta > self.parity_atol
            or len(set(self.contrast_vector_sha256)) != len(self.contrast_vector_sha256)
            or any(
                not re.fullmatch(r"[0-9a-f]{64}", digest) for digest in self.contrast_vector_sha256
            )
        ):
            raise ValueError("Mistral raw-role evidence does not qualify this embedding identity")
        return self


class AsyncEmbeddingTransport(Protocol):
    """Injectable seam matching the supported OpenAI async request shape.

    Under ``input_kind_header_v1`` the client also passes ``extra_headers`` (a mapping
    with the role header and, for digest-v2 calls, the identity request header). Such a
    transport must accept it and
    return an ``EmbeddingRoleReply`` carrying the echoed role, as the official transports
    do; anything else fails the request closed. The ``forbid`` call shape is unchanged.
    """

    async def create_embeddings(
        self,
        *,
        input_texts: Sequence[str],
        model: str,
        dimensions: int | None,
        encoding_format: Literal["float"],
        timeout_seconds: float,
    ) -> Any: ...

    async def close(self) -> None: ...


class EmbeddingTransport(Protocol):
    """Injectable seam matching the supported OpenAI synchronous request shape.

    The ``extra_headers`` contract of ``AsyncEmbeddingTransport`` applies here too.
    """

    def create_embeddings(
        self,
        *,
        input_texts: Sequence[str],
        model: str,
        dimensions: int | None,
        encoding_format: Literal["float"],
        timeout_seconds: float,
    ) -> Any: ...

    def close(self) -> None: ...


def embedding_extension_headers(
    config: OpenAIEmbeddingConfig,
    input_kind: str | None,
) -> dict[str, str] | None:
    """Return the only extension header the configured policy permits, or fail closed."""

    if config.backend_extension_policy == "forbid":
        if input_kind is not None:
            raise OpenAIEmbeddingError(
                "embedding_extension_forbidden",
                "Embedding role extensions are forbidden by the configured policy.",
            )
        return None
    value = _INPUT_KIND_VALUES.get(input_kind) if isinstance(input_kind, str) else None
    if value is None:
        raise OpenAIEmbeddingError(
            "embedding_input_kind_required",
            "Embedding requests under the role-header policy need a query or document role.",
        )
    return {EMBEDDING_INPUT_KIND_HEADER: value}


class _OfficialEmbeddingTransport:
    """OpenAI 3.13.0 synchronous transport with unsafe HTTP behavior disabled."""

    def __init__(
        self,
        config: OpenAIEmbeddingConfig,
        credential_provider: CredentialProvider,
    ) -> None:
        import openai
        from openai import DefaultHttpxClient, OpenAI

        if openai.__version__ != "3.13.0":
            raise RuntimeError("installed OpenAI SDK revision does not match configuration")
        reject_ambient_openai_configuration()

        self._config = config
        self._http_client = DefaultHttpxClient(
            follow_redirects=False,
            trust_env=False,
            verify=client_verify(config.tls_ca_bundle),
        )
        self._client: Any = OpenAI(
            api_key=_load_validated_credential(credential_provider),
            admin_api_key="",
            organization="",
            project="",
            webhook_secret="",
            base_url=config.base_url,
            timeout=bounded_wait(config.request_timeout_seconds),
            max_retries=config.transport_retries,
            default_headers={},
            default_query={},
            http_client=self._http_client,
        )

    def get_service_info(self) -> object:
        config = self._config
        with self._http_client.stream(
            "GET",
            config.base_url.rstrip("/") + "/service-info",
            headers={"Authorization": "Bearer " + self._client.api_key},
            timeout=bounded_wait(config.request_timeout_seconds),
        ) as response:
            response.raise_for_status()
            content = bytearray()
            for chunk in response.iter_bytes(chunk_size=min(config.max_response_bytes + 1, 65_536)):
                if len(content) + len(chunk) > config.max_response_bytes:
                    raise ValueError("embedding service-info exceeds its response bound")
                content.extend(chunk)
            return loads_bounded(
                content,
                max_depth=MAX_REQUEST_JSON_DEPTH,
                object_pairs_hook=_unique_service_info_fields,
            )

    def create_embeddings(
        self,
        *,
        input_texts: Sequence[str],
        model: str,
        dimensions: int | None,
        encoding_format: Literal["float"],
        timeout_seconds: float,
        extra_headers: Mapping[str, str] | None = None,
    ) -> Any:
        kwargs: dict[str, Any] = {
            "input": list(input_texts),
            "model": model,
            "encoding_format": encoding_format,
            "timeout": timeout_seconds,
        }
        if dimensions is not None:
            kwargs["dimensions"] = dimensions
        if extra_headers is None:
            return self._client.embeddings.create(**kwargs)
        kwargs["extra_headers"] = dict(extra_headers)
        raw = self._client.embeddings.with_raw_response.create(**kwargs)
        return _raw_embedding_role_reply(raw, extra_headers)

    def close(self) -> None:
        self._client.close()


class _OfficialAsyncEmbeddingTransport:
    """OpenAI 3.13.0 transport with redirects and ambient proxying disabled."""

    def __init__(
        self,
        config: OpenAIEmbeddingConfig,
        credential_provider: CredentialProvider,
    ) -> None:
        import openai
        from openai import AsyncOpenAI, DefaultAsyncHttpxClient

        if openai.__version__ != "3.13.0":
            raise RuntimeError("installed OpenAI SDK revision does not match configuration")
        reject_ambient_openai_configuration()

        self._config = config
        self._http_client = DefaultAsyncHttpxClient(
            follow_redirects=False,
            trust_env=False,
            verify=client_verify(config.tls_ca_bundle),
        )
        self._client: Any = AsyncOpenAI(
            api_key=_load_validated_credential(credential_provider),
            admin_api_key="",
            organization="",
            project="",
            webhook_secret="",
            base_url=config.base_url,
            timeout=bounded_wait(config.request_timeout_seconds),
            max_retries=config.transport_retries,
            default_headers={},
            default_query={},
            http_client=self._http_client,
        )

    async def get_service_info(self) -> object:
        """Read the protocol endpoint with the same TLS, credential and HTTP owner."""

        config = self._config
        async with self._http_client.stream(
            "GET",
            config.base_url.rstrip("/") + "/service-info",
            headers={"Authorization": "Bearer " + self._client.api_key},
            timeout=bounded_wait(config.request_timeout_seconds),
        ) as response:
            response.raise_for_status()
            content = bytearray()
            # Protocol-bound streaming granule: never accumulate past the configured cap.
            async for chunk in response.aiter_bytes(
                chunk_size=min(config.max_response_bytes + 1, 65_536)
            ):
                if len(content) + len(chunk) > config.max_response_bytes:
                    raise ValueError("embedding service-info exceeds its response bound")
                content.extend(chunk)
            return loads_bounded(
                content,
                max_depth=MAX_REQUEST_JSON_DEPTH,
                object_pairs_hook=_unique_service_info_fields,
            )

    async def create_embeddings(
        self,
        *,
        input_texts: Sequence[str],
        model: str,
        dimensions: int | None,
        encoding_format: Literal["float"],
        timeout_seconds: float,
        extra_headers: Mapping[str, str] | None = None,
    ) -> Any:
        kwargs: dict[str, Any] = {
            "input": list(input_texts),
            "model": model,
            "encoding_format": encoding_format,
            "timeout": timeout_seconds,
        }
        if dimensions is not None:
            kwargs["dimensions"] = dimensions
        if extra_headers is None:
            return await self._client.embeddings.create(**kwargs)
        kwargs["extra_headers"] = dict(extra_headers)
        raw = await self._client.embeddings.with_raw_response.create(**kwargs)
        return _raw_embedding_role_reply(raw, extra_headers)

    async def create_image_embeddings(
        self,
        *,
        conversations: Sequence[object],
        model: str,
        dimensions: int | None,
        timeout_seconds: float,
        bind_identity: bool,
    ) -> EmbeddingRoleReply:
        """POST one ``messages`` image batch through the same hardened HTTP owner.

        The OpenAI SDK's ``embeddings.create`` requires the ``input`` form, so the vLLM-style
        ``messages`` body is sent directly. One attempt only: the caller owns any retry.
        """

        config = self._config
        body: dict[str, Any] = {
            "model": model,
            "messages": list(conversations),
            "encoding_format": "float",
        }
        if dimensions is not None:
            body["dimensions"] = dimensions
        headers = {
            "Accept": "application/json",
            "Accept-Encoding": "identity",
            "Authorization": "Bearer " + self._client.api_key,
        }
        if bind_identity:
            headers[EMBEDDING_IDENTITY_REQUEST_HEADER] = EMBEDDING_IDENTITY_SCHEMA
        async with self._http_client.stream(
            "POST",
            config.base_url.rstrip("/") + OPENAI_EMBEDDINGS_ROUTE,
            json=body,
            headers=headers,
            timeout=bounded_wait(timeout_seconds),
        ) as response:
            if response.status_code != 200:
                raw_error = bytearray()
                # Bounded read of the error body: only its two fixed-grammar codes are kept.
                with suppress(Exception):
                    async for chunk in response.aiter_bytes(chunk_size=_MAX_ERROR_BODY_BYTES):
                        raw_error.extend(chunk)
                        if len(raw_error) > _MAX_ERROR_BODY_BYTES:
                            break
                error_body: object = None
                if 0 < len(raw_error) <= _MAX_ERROR_BODY_BYTES:
                    with suppress(ValueError):
                        error_body = loads_bounded(raw_error, max_depth=MAX_REQUEST_JSON_DEPTH)
                raise _status_failure(
                    RuntimeError("embedding image request refused"),
                    status_code=response.status_code,
                    body=error_body,
                    retryable=response.status_code in {502, 503, 504},
                )
            content = bytearray()
            # Protocol-bound streaming granule: never accumulate past the configured cap.
            async for chunk in response.aiter_bytes(
                chunk_size=min(config.max_response_bytes + 1, 65_536)
            ):
                if len(content) + len(chunk) > config.max_response_bytes:
                    raise OpenAIEmbeddingError(
                        "embedding_response_invalid",
                        "Embedding response exceeds its response bound.",
                    )
                content.extend(chunk)
            acknowledged = response.headers.get(EMBEDDING_INPUT_KIND_HEADER)
            identity = response.headers.get(EMBEDDING_IDENTITY_RESPONSE_HEADER)
        parsed = loads_bounded(content, max_depth=MAX_REQUEST_JSON_DEPTH)
        if not isinstance(parsed, dict):
            raise OpenAIEmbeddingError(
                "embedding_response_invalid", "Embedding response is invalid."
            )
        if bind_identity:
            # Protocol-bound internal field: overwrite any body-supplied identity.
            parsed["_identity_sha256"] = identity
        return EmbeddingRoleReply(response=parsed, acknowledged_input_kind=acknowledged)

    async def close(self) -> None:
        await self._client.close()


def _embedding_endpoint_config(config: OpenAIEmbeddingConfig, url: str) -> OpenAIEmbeddingConfig:
    return config.model_copy(update={"base_url": url, "endpoints": (), "dispatch": None})


def _embedding_pool(config: OpenAIEmbeddingConfig, clock: Callable[[], float]) -> EndpointPool:
    assert config.dispatch is not None
    return build_sdk_pool(
        config.endpoints or (config.base_url,),
        config.dispatch,
        embedding_identity_of,
        clock,
        service="managed-embedding",
    )


def _embedding_probe_headers(
    credential_provider: CredentialProvider,
) -> Callable[[], dict[str, str]]:
    def headers() -> dict[str, str]:
        return {
            "Accept": "application/json",
            "Accept-Encoding": "identity",
            "Authorization": "Bearer " + _load_validated_credential(credential_provider),
        }

    return headers


class _DispatchingEmbeddingTransport:
    """Chooses an endpoint per embedding batch; an embedding request is idempotent pure compute.

    ``service-info`` evidence is read from the first endpoint, the one the binding names.
    """

    def __init__(
        self,
        config: OpenAIEmbeddingConfig,
        credential_provider: CredentialProvider,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        pool = _embedding_pool(config, clock)
        self._inner = {
            url: _OfficialEmbeddingTransport(
                _embedding_endpoint_config(config, url), credential_provider
            )
            for url in pool.urls
        }
        self._dispatcher = SyncSdkDispatcher(
            pool,
            ca_bundle=config.tls_ca_bundle,
            auth_headers=_embedding_probe_headers(credential_provider),
            clock=clock,
            sleep=sleep,
        )

    def create_embeddings(
        self,
        *,
        input_texts: Sequence[str],
        model: str,
        dimensions: int | None,
        encoding_format: Literal["float"],
        timeout_seconds: float,
        extra_headers: Mapping[str, str] | None = None,
    ) -> Any:
        return self._dispatcher.call(
            lambda url, remaining: self._inner[url].create_embeddings(
                input_texts=input_texts,
                model=model,
                dimensions=dimensions,
                encoding_format=encoding_format,
                timeout_seconds=remaining,
                extra_headers=extra_headers,
            ),
            timeout_seconds,
        )

    def get_service_info(self) -> object:
        return next(iter(self._inner.values())).get_service_info()

    def close(self) -> None:
        for transport in self._inner.values():
            transport.close()
        self._dispatcher.close()


class _AsyncDispatchingEmbeddingTransport:
    """The cancellable counterpart of :class:`_DispatchingEmbeddingTransport`."""

    def __init__(
        self,
        config: OpenAIEmbeddingConfig,
        credential_provider: CredentialProvider,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        pool = _embedding_pool(config, clock)
        self._inner = {
            url: _OfficialAsyncEmbeddingTransport(
                _embedding_endpoint_config(config, url), credential_provider
            )
            for url in pool.urls
        }
        self._first = pool.urls[0]
        self._dispatcher = AsyncSdkDispatcher(
            pool,
            ca_bundle=config.tls_ca_bundle,
            auth_headers=_embedding_probe_headers(credential_provider),
            clock=clock,
            sleep=sleep,
        )

    async def get_service_info(self) -> object:
        return await self._inner[self._first].get_service_info()

    async def create_embeddings(
        self,
        *,
        input_texts: Sequence[str],
        model: str,
        dimensions: int | None,
        encoding_format: Literal["float"],
        timeout_seconds: float,
        extra_headers: Mapping[str, str] | None = None,
    ) -> Any:
        return await self._dispatcher.call(
            lambda url, remaining: self._inner[url].create_embeddings(
                input_texts=input_texts,
                model=model,
                dimensions=dimensions,
                encoding_format=encoding_format,
                timeout_seconds=remaining,
                extra_headers=extra_headers,
            ),
            timeout_seconds,
        )

    async def create_image_embeddings(
        self,
        *,
        conversations: Sequence[object],
        model: str,
        dimensions: int | None,
        timeout_seconds: float,
        bind_identity: bool,
    ) -> EmbeddingRoleReply:
        reply: EmbeddingRoleReply = await self._dispatcher.call(
            lambda url, remaining: self._inner[url].create_image_embeddings(
                conversations=conversations,
                model=model,
                dimensions=dimensions,
                timeout_seconds=remaining,
                bind_identity=bind_identity,
            ),
            timeout_seconds,
        )
        return reply

    async def close(self) -> None:
        for transport in self._inner.values():
            await transport.close()
        await self._dispatcher.close()


class AsyncOpenAIEmbeddingClient:
    """Run bounded concurrent embedding batches with strict ordered validation."""

    def __init__(
        self,
        config: OpenAIEmbeddingConfig,
        credential_provider: CredentialProvider,
        *,
        transport: AsyncEmbeddingTransport | None = None,
    ) -> None:
        if not isinstance(config, OpenAIEmbeddingConfig):
            raise TypeError("config must be OpenAIEmbeddingConfig")
        if not callable(credential_provider):
            raise TypeError("credential_provider must be callable")
        self._config = config
        self._transport = transport or (
            _AsyncDispatchingEmbeddingTransport(config, credential_provider)
            if config.dispatch is not None
            else _OfficialAsyncEmbeddingTransport(config, credential_provider)
        )
        self._closed = False
        self._transport_closed = False
        self._active_requests = 0
        self._idle = asyncio.Event()
        self._idle.set()
        self._close_lock = asyncio.Lock()
        self._close_task: asyncio.Task[None] | None = None
        self._detached_operations: set[OwnedOperation] = set()

    def __repr__(self) -> str:
        return (
            "OpenAIEmbeddingClient("
            f"protocol={self._config.protocol!r}, model={self._config.model!r}, "
            f"max_concurrent_requests={self._config.max_concurrent_requests})"
        )

    async def close(self) -> None:
        self._closed = True
        async with self._close_lock:
            if self._transport_closed:
                return
            if self._close_task is None or self._close_task.done():
                self._close_task = asyncio.create_task(self._close_transport_when_idle())
            close_task = self._close_task
        try:
            await asyncio.shield(close_task)
        except asyncio.CancelledError:
            current = asyncio.current_task()
            while not close_task.done():
                if current is not None and current.cancelling():
                    current.uncancel()
                try:
                    await asyncio.shield(close_task)
                except asyncio.CancelledError:
                    continue
                except Exception:
                    break
            with suppress(asyncio.CancelledError, Exception):
                close_task.result()
            raise

    async def _close_transport_when_idle(self) -> None:
        await self._idle.wait()
        if not self._transport_closed:
            try:
                await self._transport.close()
            except asyncio.CancelledError:
                raise
            except Exception:
                raise OpenAIEmbeddingError(
                    "embedding_close_failed",
                    "Embedding transport could not be closed.",
                ) from None
            self._transport_closed = True

    async def __aenter__(self) -> AsyncOpenAIEmbeddingClient:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.close()

    async def service_info(self) -> EmbeddingRunIdentity:
        """Require complete schema-0.2 evidence; unsupported transports fail closed."""

        return await self._read_service_info(EmbeddingRunIdentity.from_service_info)

    async def image_preprocessing(self) -> dict[str, object]:
        """The pixel pipeline and bounds an image-serving Qwen3-VL service echoes.

        Read from the same service-info document as the identity; a service that does not echo
        a block this build would derive itself is refused (reviews A F-5 and B B-6).
        """

        return await self._read_service_info(EmbeddingRunIdentity.image_preprocessing_of)

    async def _read_service_info(self, parse: Callable[[object], _ParsedT]) -> _ParsedT:
        if self._closed:
            raise OpenAIEmbeddingError("embedding_client_closed", "Embedding client is closed.")
        if self._active_requests >= self._config.max_concurrent_requests:
            raise OpenAIEmbeddingError("embedding_overloaded", "Embedding capacity is full.")
        self._active_requests += 1
        self._idle.clear()
        try:
            operation = getattr(self._transport, "get_service_info", None)
            if not callable(operation):
                raise ValueError("embedding service-info is unsupported")
            async with asyncio.timeout(self._config.request_timeout_seconds):
                payload = await operation()
            return parse(payload)
        except asyncio.CancelledError:
            raise
        except Exception:
            raise OpenAIEmbeddingError(
                "embedding_identity_unavailable", "Embedding service-info failed validation."
            ) from None
        finally:
            self._active_requests -= 1
            if self._active_requests == 0:
                self._idle.set()

    async def embed(
        self,
        input_texts: Sequence[str],
        *,
        input_kind: Literal["query", "document"] | None = None,
        bind_identity: bool = False,
    ) -> EmbeddingBatchResult:
        """Embed one explicitly bounded batch without order repair.

        Transport retries are only the SDK's own, bounded by ``transport_retries``.

        ``input_kind`` is required under ``input_kind_header_v1`` and refused under
        ``forbid``; it only selects the role header, never the request body. Under the
        role policy the endpoint must echo the requested role, or the request fails.
        """

        result, _acknowledged = await self._embed(
            input_texts, input_kind=input_kind, bind_identity=bind_identity
        )
        return result

    async def _embed(
        self,
        input_texts: Sequence[str],
        *,
        input_kind: Literal["query", "document"] | None,
        bind_identity: bool = False,
    ) -> tuple[EmbeddingBatchResult, str | None]:
        if self._closed:
            raise OpenAIEmbeddingError(
                "embedding_client_closed",
                "Embedding client is closed.",
            )
        extension_headers = _embedding_request_headers(self._config, input_kind, bind_identity)
        if self._active_requests >= self._config.max_concurrent_requests:
            raise OpenAIEmbeddingError(
                "embedding_overloaded",
                "Embedding client has reached its configured concurrent capacity.",
            )
        self._active_requests += 1
        self._idle.clear()
        release_here = True
        transport_task: asyncio.Task[Any] | None = None
        try:
            input_future = submit_ephemeral_cpu_work(self._validate_inputs, input_texts)
            try:
                # Awaiting admitted work is shielded; cancellation revokes its admission.
                texts = await input_future
            except asyncio.CancelledError:
                release_here = False
                self._detach_operation(input_future, cancel=False)
                raise
            try:
                operation = self._transport.create_embeddings(
                    **_transport_arguments(self._config, texts, extension_headers)
                )
            except TypeError:
                # A transport without the ``extra_headers`` seam cannot carry the role
                # header; fail with the documented code, as the synchronous client does.
                raise OpenAIEmbeddingError(
                    "embedding_request_failed",
                    "Embedding request failed.",
                ) from None
            transport_task = asyncio.create_task(operation)
            try:
                done, _ = await asyncio.wait(
                    (transport_task,),
                    timeout=self._config.request_timeout_seconds,
                )
            except asyncio.CancelledError:
                if not transport_task.done():
                    release_here = False
                    self._detach_operation(transport_task, cancel=True)
                else:
                    with suppress(asyncio.CancelledError, Exception):
                        transport_task.result()
                raise
            if not done:
                release_here = False
                self._detach_operation(transport_task, cancel=True)
                raise OpenAIEmbeddingError(
                    "embedding_timeout",
                    "Embedding request reached its deadline with an ambiguous outcome.",
                )
            try:
                response = transport_task.result()
            except asyncio.CancelledError:
                raise
            except Exception as error:
                if isinstance(error, OpenAIEmbeddingError):
                    raise
                if _is_timeout_error(error):
                    raise OpenAIEmbeddingError(
                        "embedding_timeout",
                        "Embedding request reached its deadline with an ambiguous outcome.",
                    ) from None
                raise _status_failure(error) from None
            body, acknowledged = _acknowledged_response(extension_headers, response)
            response_future = submit_ephemeral_cpu_work(
                _validate_embedding_response_safely,
                self._config,
                body,
                expected_count=len(texts),
            )
            try:
                # Admitted work retains backing ownership and revokes on owner cancel.
                return await response_future, acknowledged
            except asyncio.CancelledError:
                release_here = False
                self._detach_operation(response_future, cancel=False)
                raise
        finally:
            if release_here:
                self._release_active_request()

    async def embed_images(
        self,
        images: Sequence[tuple[str, bytes]],
        *,
        max_image_bytes: int,
        bind_identity: bool = False,
    ) -> EmbeddingBatchResult:
        """Embed one bounded batch of ``(media_type, bytes)`` images via the ``messages`` wire.

        Images travel only as ``data:`` URIs, one image per conversation, and the endpoint
        must echo the ``image-v1`` role (an image's role is fixed by its modality, so no
        input-kind header is sent). ``max_image_bytes`` is the caller's validated bound
        (``knowledge.embedding.max_image_bytes``); the service re-checks every limit.
        """

        if self._closed:
            raise OpenAIEmbeddingError("embedding_client_closed", "Embedding client is closed.")
        if self._active_requests >= self._config.max_concurrent_requests:
            raise OpenAIEmbeddingError(
                "embedding_overloaded",
                "Embedding client has reached its configured concurrent capacity.",
            )
        operation = getattr(self._transport, "create_image_embeddings", None)
        if not callable(operation):
            raise OpenAIEmbeddingError(
                "embedding_image_unsupported", "This embedding transport carries no images."
            )
        self._active_requests += 1
        self._idle.clear()
        release_here = True
        transport_task: asyncio.Task[Any] | None = None
        try:
            input_future = submit_ephemeral_cpu_work(
                _image_conversations, self._config, images, max_image_bytes
            )
            try:
                conversations = await input_future
            except asyncio.CancelledError:
                release_here = False
                self._detach_operation(input_future, cancel=False)
                raise
            transport_task = asyncio.create_task(
                operation(
                    conversations=conversations,
                    model=self._config.model,
                    dimensions=self._config.dimensions,
                    timeout_seconds=self._config.request_timeout_seconds,
                    bind_identity=bind_identity,
                )
            )
            try:
                done, _ = await asyncio.wait(
                    (transport_task,), timeout=self._config.request_timeout_seconds
                )
            except asyncio.CancelledError:
                if not transport_task.done():
                    release_here = False
                    self._detach_operation(transport_task, cancel=True)
                else:
                    with suppress(asyncio.CancelledError, Exception):
                        transport_task.result()
                raise
            if not done:
                release_here = False
                self._detach_operation(transport_task, cancel=True)
                raise OpenAIEmbeddingError(
                    "embedding_timeout",
                    "Embedding request reached its deadline with an ambiguous outcome.",
                )
            try:
                reply = transport_task.result()
            except asyncio.CancelledError:
                raise
            except Exception as error:
                if isinstance(error, OpenAIEmbeddingError):
                    raise
                if _is_timeout_error(error):
                    raise OpenAIEmbeddingError(
                        "embedding_timeout",
                        "Embedding request reached its deadline with an ambiguous outcome.",
                    ) from None
                raise _status_failure(error) from None
            if not isinstance(reply, EmbeddingRoleReply) or (
                reply.acknowledged_input_kind != _IMAGE_ROLE_VALUE
            ):
                raise OpenAIEmbeddingError(
                    "embedding_role_not_acknowledged",
                    "Embedding endpoint did not acknowledge the image role.",
                )
            if bind_identity:
                identity = _field(reply.response, "_identity_sha256")
                if not isinstance(identity, str) or not re.fullmatch(r"[0-9a-f]{64}", identity):
                    raise OpenAIEmbeddingError(
                        "embedding_identity_unavailable",
                        "Embedding endpoint did not return a valid identity digest.",
                    )
            response_future = submit_ephemeral_cpu_work(
                _validate_embedding_response_safely,
                self._config,
                reply.response,
                expected_count=len(conversations),
            )
            try:
                return await response_future
            except asyncio.CancelledError:
                release_here = False
                self._detach_operation(response_future, cancel=False)
                raise
        finally:
            if release_here:
                self._release_active_request()

    async def probe(
        self,
        input_texts: Sequence[str],
        *,
        backend_revision: str,
    ) -> EmbeddingProbeEvidence:
        """Exercise the plain ``forbid`` route and retain non-secret identity evidence.

        Plain evidence never qualifies the role contract, so this refuses the
        ``input_kind_header_v1`` policy; ``probe_roles`` qualifies that policy.
        """

        _require_probe_policy(self._config, "forbid")
        result = await self.embed(input_texts)
        return _embedding_probe_evidence(
            self._config,
            result,
            backend_revision=backend_revision,
        )

    async def probe_roles(
        self,
        input_texts: Sequence[str],
        *,
        backend_revision: str,
    ) -> EmbeddingRoleProbeEvidence:
        """Qualify ``input_kind_header_v1``: embed the same inputs under both text roles.

        Each request must be acknowledged with its role, and the roles must yield
        different vectors; otherwise the endpoint ignores the header and this fails.
        """

        _require_probe_policy(self._config, "input_kind_header_v1")
        # One bounded immutable snapshot for both roles: re-reading a mutable caller
        # sequence per request could pass changed text off as role processing.
        texts = self._validate_inputs(input_texts)
        observations = [
            (kind, *await self._embed(texts, input_kind=kind)) for kind in _PROBED_ROLES
        ]
        return _embedding_role_probe_evidence(
            self._config,
            observations,
            backend_revision=backend_revision,
        )

    def _validate_inputs(self, input_texts: Sequence[str]) -> tuple[str, ...]:
        return _validate_embedding_inputs(self._config, input_texts)

    def _validate_response(self, response: Any, *, expected_count: int) -> EmbeddingBatchResult:
        return _validate_embedding_response_safely(
            self._config,
            response,
            expected_count=expected_count,
        )

    def _detach_operation(self, operation: OwnedOperation, *, cancel: bool) -> None:
        self._detached_operations.add(operation)
        operation.add_done_callback(self._finish_detached_operation)
        if cancel:
            operation.cancel()

    def _finish_detached_operation(self, operation: OwnedOperation) -> None:
        self._detached_operations.discard(operation)
        with suppress(asyncio.CancelledError, Exception):
            operation.result()
        self._release_active_request()

    def _release_active_request(self) -> None:
        self._active_requests -= 1
        if self._active_requests == 0:
            self._idle.set()


class OpenAIEmbeddingClient:
    """Synchronous embedding client for direct retrieval-pipeline integration."""

    def __init__(
        self,
        config: OpenAIEmbeddingConfig,
        credential_provider: CredentialProvider,
        *,
        transport: EmbeddingTransport | None = None,
    ) -> None:
        if not isinstance(config, OpenAIEmbeddingConfig):
            raise TypeError("config must be OpenAIEmbeddingConfig")
        if not callable(credential_provider):
            raise TypeError("credential_provider must be callable")
        self._config = config
        self._transport = transport or (
            _DispatchingEmbeddingTransport(config, credential_provider)
            if config.dispatch is not None
            else _OfficialEmbeddingTransport(config, credential_provider)
        )
        self._condition = threading.Condition()
        self._close_lock = threading.Lock()
        self._closed = False
        self._transport_closed = False
        self._active_requests = 0

    def __repr__(self) -> str:
        return (
            "OpenAIEmbeddingClient("
            f"protocol={self._config.protocol!r}, model={self._config.model!r}, "
            f"max_concurrent_requests={self._config.max_concurrent_requests})"
        )

    def close(self) -> None:
        with self._close_lock:
            if self._transport_closed:
                return
            with self._condition:
                self._closed = True
                while self._active_requests:
                    self._condition.wait()
            try:
                self._transport.close()
            except Exception:
                raise OpenAIEmbeddingError(
                    "embedding_close_failed",
                    "Embedding transport could not be closed.",
                ) from None
            self._transport_closed = True

    def __enter__(self) -> OpenAIEmbeddingClient:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def embed(
        self,
        input_texts: Sequence[str],
        *,
        input_kind: Literal["query", "document"] | None = None,
        bind_identity: bool = False,
    ) -> EmbeddingBatchResult:
        """Embed one bounded batch while permitting independent caller threads."""

        result, _acknowledged = self._embed(
            input_texts, input_kind=input_kind, bind_identity=bind_identity
        )
        return result

    def _embed(
        self,
        input_texts: Sequence[str],
        *,
        input_kind: Literal["query", "document"] | None,
        bind_identity: bool = False,
    ) -> tuple[EmbeddingBatchResult, str | None]:
        extension_headers = _embedding_request_headers(self._config, input_kind, bind_identity)
        with self._condition:
            if self._closed:
                raise OpenAIEmbeddingError(
                    "embedding_client_closed",
                    "Embedding client is closed.",
                )
            if self._active_requests >= self._config.max_concurrent_requests:
                raise OpenAIEmbeddingError(
                    "embedding_overloaded",
                    "Embedding client has reached its configured concurrent capacity.",
                )
            self._active_requests += 1
        try:
            texts = _validate_embedding_inputs(self._config, input_texts)
            try:
                response = self._transport.create_embeddings(
                    **_transport_arguments(self._config, texts, extension_headers)
                )
            except Exception as error:
                if isinstance(error, OpenAIEmbeddingError):
                    raise
                if _is_timeout_error(error):
                    raise OpenAIEmbeddingError(
                        "embedding_timeout",
                        "Embedding request reached its deadline with an ambiguous outcome.",
                    ) from None
                raise _status_failure(error) from None
            body, acknowledged = _acknowledged_response(extension_headers, response)
            return (
                _validate_embedding_response_safely(
                    self._config,
                    body,
                    expected_count=len(texts),
                ),
                acknowledged,
            )
        finally:
            with self._condition:
                self._active_requests -= 1
                if self._active_requests == 0:
                    self._condition.notify_all()

    def probe(
        self,
        input_texts: Sequence[str],
        *,
        backend_revision: str,
    ) -> EmbeddingProbeEvidence:
        """Exercise the plain synchronous route; it refuses the role policy (see async)."""

        _require_probe_policy(self._config, "forbid")
        result = self.embed(input_texts)
        return _embedding_probe_evidence(
            self._config,
            result,
            backend_revision=backend_revision,
        )

    def probe_roles(
        self,
        input_texts: Sequence[str],
        *,
        backend_revision: str,
    ) -> EmbeddingRoleProbeEvidence:
        """Qualify ``input_kind_header_v1`` synchronously (see the async client)."""

        _require_probe_policy(self._config, "input_kind_header_v1")
        texts = _validate_embedding_inputs(self._config, input_texts)  # one snapshot, both roles
        observations = [(kind, *self._embed(texts, input_kind=kind)) for kind in _PROBED_ROLES]
        return _embedding_role_probe_evidence(
            self._config,
            observations,
            backend_revision=backend_revision,
        )

    def probe_mistral_roles(
        self,
        input_texts: tuple[str, str],
        *,
        backend_revision: str,
        parity_atol: float,
    ) -> MistralRoleProbeEvidence:
        _require_probe_policy(self._config, "input_kind_header_v1")
        texts = _validate_embedding_inputs(self._config, input_texts)
        if len(texts) != 2 or texts[0] == texts[1]:
            raise ValueError("Mistral role proof requires two distinct text inputs")
        try:
            service_info = getattr(self._transport, "get_service_info", None)
            if not callable(service_info):
                raise ValueError("embedding service-info is unsupported")
            identity = EmbeddingRunIdentity.from_service_info(service_info())
        except Exception:
            raise OpenAIEmbeddingError(
                "embedding_identity_unavailable", "Mistral service-info failed validation."
            ) from None
        if identity.family != MISTRAL_EMBEDDING_FAMILY or identity.model != self._config.model:
            raise ValueError("Mistral role proof requires a Mistral service identity")
        observations = [
            (kind, *self._embed(texts, input_kind=kind, bind_identity=True))
            for kind in _PROBED_ROLES
        ]
        query, document = (result for _, result, _ in observations)
        if any(result.identity_sha256 != identity.sha256() for result in (query, document)):
            raise ValueError("Mistral roles do not bind the probed service identity")
        max_delta = max(
            abs(left - right)
            for query_vector, document_vector in zip(query.vectors, document.vectors, strict=True)
            for left, right in zip(query_vector, document_vector, strict=True)
        )
        return MistralRoleProbeEvidence(
            probe_revision="openai_embeddings_mistral_role_probe_v1",
            protocol=self._config.protocol,
            protocol_revision=self._config.protocol_revision,
            endpoint_route=self._config.endpoint_route,
            base_url=self._config.base_url,
            model=query.model,
            backend_revision=backend_revision,
            dimensions=query.dimensions,
            encoding_format=self._config.encoding_format,
            backend_extension_policy="input_kind_header_v1",
            observed_batch_size=len(texts),
            roles=_role_observations(observations),
            identity=identity,
            parity_atol=parity_atol,
            observed_max_delta=max_delta,
            contrast_vector_sha256=(
                _vectors_sha256(query.vectors[:1]),
                _vectors_sha256(query.vectors[1:]),
            ),
        )


def _image_conversations(
    config: OpenAIEmbeddingConfig,
    images: Sequence[tuple[str, bytes]],
    max_image_bytes: int,
) -> list[list[dict[str, object]]]:
    """Validate one image batch and render it as one ``messages`` conversation per image."""

    if isinstance(images, (str, bytes)) or not isinstance(images, Sequence):
        raise TypeError("images must be a sequence of (media_type, bytes) pairs")
    if not 1 <= len(images) <= config.max_batch_size:
        raise OpenAIEmbeddingError(
            "embedding_batch_size_invalid",
            "Embedding batch size is outside its configured bound.",
        )
    if type(max_image_bytes) is not int or max_image_bytes < 1:
        raise OpenAIEmbeddingError(
            "embedding_input_invalid", "Embedding image byte bound is invalid."
        )
    conversations: list[list[dict[str, object]]] = []
    for item in images:
        if not isinstance(item, tuple) or len(item) != 2:
            raise OpenAIEmbeddingError(
                "embedding_input_invalid", "Embedding images must be (media_type, bytes) pairs."
            )
        media_type, data = item
        if media_type not in _IMAGE_MEDIA_TYPES or not isinstance(data, bytes) or not data:
            raise OpenAIEmbeddingError(
                "embedding_input_invalid", "Embedding image media type or bytes are invalid."
            )
        if len(data) > max_image_bytes:
            raise OpenAIEmbeddingError(
                "embedding_input_too_large", "Embedding image exceeds its configured byte bound."
            )
        uri = f"data:{media_type};base64," + base64.b64encode(data).decode("ascii")
        conversations.append(
            [
                {
                    "role": "user",
                    "content": [{"type": "image_url", "image_url": {"url": uri}}],
                }
            ]
        )
    return conversations


def _embedding_request_headers(
    config: OpenAIEmbeddingConfig,
    input_kind: Literal["query", "document"] | None,
    bind_identity: bool,
) -> dict[str, str] | None:
    headers = embedding_extension_headers(config, input_kind)
    if bind_identity:
        if headers is None:
            raise OpenAIEmbeddingError(
                "embedding_identity_unavailable",
                "Identity binding requires server-owned prompts.",
            )
        headers[EMBEDDING_IDENTITY_REQUEST_HEADER] = EMBEDDING_IDENTITY_SCHEMA
    return headers


def _raw_embedding_role_reply(
    raw: Any,
    extension_headers: Mapping[str, str],
) -> EmbeddingRoleReply:
    """Parse one SDK raw response; both acknowledgements come only from its headers."""

    body = raw.parse()
    if EMBEDDING_IDENTITY_REQUEST_HEADER in extension_headers:
        body = body.model_dump(mode="python")
        # Protocol-bound internal field: overwrite any body-supplied identity.
        body["_identity_sha256"] = raw.headers.get(EMBEDDING_IDENTITY_RESPONSE_HEADER)
    return EmbeddingRoleReply(
        response=body,
        acknowledged_input_kind=raw.headers.get(EMBEDDING_INPUT_KIND_HEADER),
    )


def _transport_arguments(
    config: OpenAIEmbeddingConfig,
    texts: tuple[str, ...],
    extension_headers: dict[str, str] | None,
) -> dict[str, Any]:
    """Build one transport call; ``forbid`` keeps the pre-R3-E2 keyword set exactly."""

    arguments: dict[str, Any] = {
        "input_texts": texts,
        "model": config.model,
        "dimensions": config.dimensions,
        "encoding_format": config.encoding_format,
        "timeout_seconds": config.request_timeout_seconds,
    }
    if extension_headers is not None:
        arguments["extra_headers"] = extension_headers
    return arguments


def _validate_embedding_inputs(
    config: OpenAIEmbeddingConfig,
    input_texts: Sequence[str],
) -> tuple[str, ...]:
    if isinstance(input_texts, (str, bytes)) or not isinstance(input_texts, Sequence):
        raise TypeError("input_texts must be a sequence of strings")
    try:
        texts = tuple(islice(iter(input_texts), bounded_ssize(config.max_batch_size + 1)))
    except Exception:
        raise OpenAIEmbeddingError(
            "embedding_input_invalid",
            "Embedding inputs could not be read safely.",
        ) from None
    if not 1 <= len(texts) <= config.max_batch_size:
        raise OpenAIEmbeddingError(
            "embedding_batch_size_invalid",
            "Embedding batch size is outside its configured bound.",
        )
    if any(not isinstance(item, str) or not item for item in texts):
        raise OpenAIEmbeddingError(
            "embedding_input_invalid",
            "Embedding inputs must be non-empty strings.",
        )
    if sum(len(item) for item in texts) > config.max_input_characters:
        raise OpenAIEmbeddingError(
            "embedding_input_too_large",
            "Embedding input exceeds its configured character budget.",
        )
    return texts


def _validate_embedding_response(
    config: OpenAIEmbeddingConfig,
    response: Any,
    *,
    expected_count: int,
) -> EmbeddingBatchResult:
    response_bytes, response_sha256 = _bounded_response_identity(
        response,
        config.max_response_bytes,
    )
    del response_bytes
    if _field(response, "object") not in {None, "list"}:
        raise OpenAIEmbeddingError(
            "embedding_response_invalid",
            "Embedding response object type is invalid.",
        )
    response_model = _field(response, "model")
    if response_model != config.model:
        raise OpenAIEmbeddingError(
            "embedding_model_mismatch",
            "Embedding response belongs to a different model.",
        )
    data = _field(response, "data")
    if not isinstance(data, (list, tuple)) or len(data) != expected_count:
        raise OpenAIEmbeddingError(
            "embedding_count_mismatch",
            "Embedding response count does not match its request.",
        )

    vectors: list[tuple[float, ...]] = []
    expected_dimensions = config.dimensions
    for expected_index, item in enumerate(data):
        if _field(item, "object") not in {None, "embedding"}:
            raise OpenAIEmbeddingError(
                "embedding_response_invalid",
                "Embedding item object type is invalid.",
            )
        index = _field(item, "index")
        if type(index) is not int or index != expected_index:
            raise OpenAIEmbeddingError(
                "embedding_index_mismatch",
                "Embedding response indexes are not complete and ordered.",
            )
        raw_vector = _field(item, "embedding")
        if not isinstance(raw_vector, (list, tuple)) or not raw_vector:
            raise OpenAIEmbeddingError(
                "embedding_vector_invalid",
                "Embedding response vector is invalid.",
            )
        if expected_dimensions is not None and len(raw_vector) != expected_dimensions:
            raise OpenAIEmbeddingError(
                "embedding_dimension_mismatch",
                "Embedding response dimensions are inconsistent.",
            )
        vector: list[float] = []
        for value in raw_vector:
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise OpenAIEmbeddingError(
                    "embedding_vector_invalid",
                    "Embedding response vector is invalid.",
                )
            try:
                normalized = float(value)
            except (OverflowError, TypeError, ValueError):
                raise OpenAIEmbeddingError(
                    "embedding_vector_invalid",
                    "Embedding response vector is invalid.",
                ) from None
            if not math.isfinite(normalized):
                raise OpenAIEmbeddingError(
                    "embedding_vector_non_finite",
                    "Embedding response contains a non-finite value.",
                )
            vector.append(normalized)
        if expected_dimensions is None:
            expected_dimensions = len(vector)
        if len(vector) != expected_dimensions:
            raise OpenAIEmbeddingError(
                "embedding_dimension_mismatch",
                "Embedding response dimensions are inconsistent.",
            )
        vectors.append(tuple(vector))

    if expected_dimensions is None:
        raise OpenAIEmbeddingError(
            "embedding_dimension_mismatch",
            "Embedding response did not establish a dimension.",
        )
    return EmbeddingBatchResult(
        model=response_model,
        dimensions=expected_dimensions,
        vectors=tuple(vectors),
        response_sha256=response_sha256,
        identity_sha256=_field(response, "_identity_sha256"),
    )


def _validate_embedding_response_safely(
    config: OpenAIEmbeddingConfig,
    response: Any,
    *,
    expected_count: int,
) -> EmbeddingBatchResult:
    try:
        return _validate_embedding_response(config, response, expected_count=expected_count)
    except OpenAIEmbeddingError:
        raise
    except Exception:
        raise OpenAIEmbeddingError(
            "embedding_response_invalid",
            "Embedding response is invalid.",
        ) from None


def _embedding_probe_evidence(
    config: OpenAIEmbeddingConfig,
    result: EmbeddingBatchResult,
    *,
    backend_revision: str,
) -> EmbeddingProbeEvidence:
    return EmbeddingProbeEvidence(
        probe_revision=EMBEDDING_PROBE_REVISION,
        protocol=config.protocol,
        protocol_revision=config.protocol_revision,
        endpoint_route=config.endpoint_route,
        base_url=config.base_url,
        model=result.model,
        backend_revision=backend_revision,
        dimensions=result.dimensions,
        encoding_format=config.encoding_format,
        observed_batch_size=len(result.vectors),
        response_sha256=result.response_sha256,
    )


def _require_sha256(value: str) -> str:
    if len(value) != 64 or any(character not in "0123456789abcdef" for character in value):
        raise ValueError("digest must be a lowercase SHA-256 value")
    return value


def _require_backend_revision(value: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}", value):
        raise ValueError("backend_revision must be explicit and bounded")
    return value


def _acknowledged_response(
    extension_headers: Mapping[str, str] | None,
    reply: Any,
) -> tuple[Any, str | None]:
    """Return the response body, refusing a role request the endpoint did not echo."""

    if extension_headers is None:
        return reply, None
    expected = extension_headers[EMBEDDING_INPUT_KIND_HEADER]
    if not isinstance(reply, EmbeddingRoleReply) or reply.acknowledged_input_kind != expected:
        raise OpenAIEmbeddingError(
            "embedding_role_not_acknowledged",
            "Embedding endpoint did not acknowledge the requested role.",
        )
    if EMBEDDING_IDENTITY_REQUEST_HEADER in extension_headers:
        identity = _field(reply.response, "_identity_sha256")
        if not isinstance(identity, str) or not re.fullmatch(r"[0-9a-f]{64}", identity):
            raise OpenAIEmbeddingError(
                "embedding_identity_unavailable",
                "Embedding endpoint did not return a valid identity digest.",
            )
    return reply.response, reply.acknowledged_input_kind


def _require_probe_policy(
    config: OpenAIEmbeddingConfig,
    policy: Literal["forbid", "input_kind_header_v1"],
) -> None:
    if config.backend_extension_policy != policy:
        raise OpenAIEmbeddingError(
            "embedding_probe_policy_mismatch",
            "This embedding probe does not qualify the configured extension policy.",
        )


def _vectors_sha256(vectors: tuple[tuple[float, ...], ...]) -> str:
    # Validated finite floats; ``repr`` round-trips each value exactly.
    encoded = json.dumps(
        [list(vector) for vector in vectors],
        allow_nan=False,
        separators=(",", ":"),
    ).encode("ascii")
    return hashlib.sha256(encoded).hexdigest()


def _embedding_role_probe_evidence(
    config: OpenAIEmbeddingConfig,
    observations: Sequence[tuple[Literal["query", "document"], EmbeddingBatchResult, str | None]],
    *,
    backend_revision: str,
) -> EmbeddingRoleProbeEvidence:
    results = [result for _, result, _ in observations]
    if len({(result.model, result.dimensions, len(result.vectors)) for result in results}) != 1:
        raise OpenAIEmbeddingError(
            "embedding_role_not_processed",
            "Embedding roles returned inconsistent results.",
        )
    if len({result.vectors for result in results}) != len(results):
        raise OpenAIEmbeddingError(
            "embedding_role_not_processed",
            "Embedding endpoint returned the same vectors for different roles.",
        )
    return EmbeddingRoleProbeEvidence(
        probe_revision=EMBEDDING_ROLE_PROBE_REVISION,
        protocol=config.protocol,
        protocol_revision=config.protocol_revision,
        endpoint_route=config.endpoint_route,
        base_url=config.base_url,
        model=results[0].model,
        backend_revision=backend_revision,
        dimensions=results[0].dimensions,
        encoding_format=config.encoding_format,
        backend_extension_policy="input_kind_header_v1",
        observed_batch_size=len(results[0].vectors),
        roles=_role_observations(observations),
    )


def _role_observations(
    observations: Sequence[tuple[Literal["query", "document"], EmbeddingBatchResult, str | None]],
) -> tuple[EmbeddingRoleObservation, ...]:
    return tuple(
        # Validated, so an unacknowledged or mislabelled role cannot be recorded.
        EmbeddingRoleObservation.model_validate(
            {
                "input_kind": kind,
                "header_value": _INPUT_KIND_VALUES[kind],
                "acknowledged_value": acknowledged,
                "response_sha256": result.response_sha256,
                "vectors_sha256": _vectors_sha256(result.vectors),
            }
        )
        for kind, result, acknowledged in observations
    )


def _bounded_response_identity(response: Any, max_response_bytes: int) -> tuple[int, str]:
    try:
        dump = getattr(response, "model_dump_json", None)
        if callable(dump):
            encoded = dump().encode("utf-8")
        elif isinstance(response, Mapping):
            encoded = json.dumps(
                response,
                ensure_ascii=False,
                allow_nan=True,
                separators=(",", ":"),
            ).encode("utf-8")
        else:
            data = _field(response, "data")
            if not isinstance(data, (list, tuple)):
                raise TypeError("embedding response data is invalid")
            encoded = json.dumps(
                {
                    "object": _field(response, "object"),
                    "model": _field(response, "model"),
                    "data": [
                        {
                            "object": _field(item, "object"),
                            "index": _field(item, "index"),
                            "embedding": _field(item, "embedding"),
                        }
                        for item in data
                    ],
                },
                ensure_ascii=False,
                allow_nan=True,
                separators=(",", ":"),
            ).encode("utf-8")
    except (TypeError, ValueError, UnicodeError):
        raise OpenAIEmbeddingError(
            "embedding_response_invalid",
            "Embedding response could not be measured safely.",
        ) from None
    if len(encoded) > max_response_bytes:
        raise OpenAIEmbeddingError(
            "embedding_response_too_large",
            "Embedding response exceeds its configured byte budget.",
        )
    return len(encoded), hashlib.sha256(encoded).hexdigest()


def _field(value: Any, name: str) -> Any:
    if isinstance(value, Mapping):
        return value.get(name)
    return getattr(value, name, None)


def _is_timeout_error(error: Exception) -> bool:
    if isinstance(error, TimeoutError):
        return True
    try:
        from openai import APITimeoutError
    except ImportError:
        return False
    return isinstance(error, APITimeoutError)


def _validated_credential(value: object) -> str:
    if (
        not isinstance(value, str)
        or not value
        or len(value) > 8_192
        or any(character in value for character in "\r\n\x00")
    ):
        raise ValueError("credential provider returned an invalid credential")
    return value


def _load_validated_credential(provider: CredentialProvider) -> str:
    try:
        value = provider()
    except Exception:
        raise ValueError("credential provider could not load the service credential") from None
    return _validated_credential(value)
