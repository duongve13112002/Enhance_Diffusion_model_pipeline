"""Cross-encoder reranker: profile, ``rerank-v1`` wire contract and client (R3-CONCEPT-RETRIEVAL).

The reranker is its own service (CLAUDE.md section 8): callers reach it only through the
versioned ``POST /v1/rerank`` route, with a receiver-checked Bearer service key, never through
a shared process or file. The request is ``{model, query, documents, top_n, instruction}``;
the answer is ``{id, model, usage, results}`` with one ``{index, relevance_score}`` per kept
document, sorted by score (highest first). For the ``qwen3_reranker`` family the score is the
model's "yes" probability, ``sigmoid(logit_yes - logit_no)`` (Qwen3-Reranker model card), so
it lies in [0, 1].

Scores feed fitted thresholds, so a score is only usable under the exact identity that
produced it: family, model, revision, instruction, dtype and token bound. The service names
its identity digest in ``x-rerank-identity`` and the client refuses any other.

This module holds the validated profile (service and client blocks) and the client; the
Transformers backend is ``qwen_reranker_backend`` (the evaluation runs it in-process, the
service process that wraps it is a later step).

Endpoint rules: a loopback IP literal may use plain HTTP; every other host needs HTTPS and
the explicit remote approval. Every received byte is bounded while streaming, and one
wall-clock deadline bounds the whole call with its retries (429/502/503/504 and transport
errors only). Failures are fixed, non-sensitive codes; the key never appears in an error,
a log line or a ``repr``.
"""

from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import itertools
import json
import math
import re
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Final, Literal, Self
from urllib.parse import urlsplit

import httpx
import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    field_validator,
    model_validator,
)

from image_correction.json_depth import MAX_REQUEST_JSON_DEPTH, loads_bounded
from image_correction.outbound_tls import (
    OutboundTlsError,
    client_verify,
    resolve_ca_bundle,
    validate_ca_bundle_setting,
)
from image_correction.paths import ProjectPaths
from image_correction.secrets import SecretLoader, SecretLoadError

# Protocol-bound: the versioned route, protocol marker and identity header of rerank-v1.
RERANK_ROUTE: Final = "/v1/rerank"
RERANK_PROTOCOL_HEADER: Final = "x-rerank-protocol"
RERANK_PROTOCOL_VERSION: Final = "rerank-v1"
RERANK_IDENTITY_HEADER: Final = "x-rerank-identity"
# Protocol-bound: the statuses that may be retried; every other status ends the call.
_RETRYABLE_STATUSES: Final = frozenset({429, 502, 503, 504})
# Protocol-bound: the error-code grammar of the error body.
_ERROR_CODE: Final = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
# Protocol-bound: the RFC 6750 b64token grammar the receiver accepts.
_BEARER_TOKEN: Final = re.compile(r"^[A-Za-z0-9\-._~+/]+=*$")
# Safety-bound: an error body is read only to this size; its code is all that is kept.
_MAX_ERROR_BYTES: Final = 16_384
# Protocol-bound: Hugging Face repository ids, git revisions and device ids.
_REPOSITORY: Final = r"^[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*$"
_REVISION: Final = r"^[0-9a-f]{40}$"
# Safety-bound: the CUDA index range the host lease recognises (gpu_lease.cuda_index_of),
# so no accepted GPU id can load outside the lease.
_DEVICE: Final = re.compile(r"cpu|cuda:(0|[1-9][0-9]?)")
_SHA256: Final = re.compile(r"[0-9a-f]{64}")
# Protocol-bound: TCP port range.
_MAX_PORT: Final = 65_535
# Protocol-bound bound of a reranker profile file.
_MAX_PROFILE_BYTES: Final = 262_144

RerankerFamily = Literal["qwen3_reranker"]
RerankerDtype = Literal["float32", "float16", "bfloat16"]
RerankerAttention = Literal["eager", "sdpa"]


class RerankerError(RuntimeError):
    """A reranker call failure with a fixed, non-sensitive code."""

    def __init__(self, code: str) -> None:
        if _ERROR_CODE.fullmatch(code) is None:
            code = "rerank_error"
        super().__init__(code)
        self.code = code


class RerankerModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


def _finite(values: Sequence[float], label: str) -> None:
    if any(not math.isfinite(value) for value in values):
        raise ValueError(f"{label} must be finite")


def _relative_under(value: str, first: str, label: str) -> str:
    normalized = value.replace("\\", "/")
    path = PurePosixPath(normalized.removeprefix("./"))
    if (
        normalized.startswith("/")
        or ":" in normalized
        or len(path.parts) < 2
        or path.parts[0] != first
        or any(part in {"", ".", ".."} for part in path.parts)
    ):
        raise ValueError(f"{label} must be a relative path under {first}/")
    return value


def _secret_child(value: str, label: str) -> str:
    path = PurePosixPath(value.replace("\\", "/"))
    if path.is_absolute() or len(path.parts) != 2 or path.parts[0] != ".secrets":
        raise ValueError(f"{label} must be a direct child of .secrets")
    if path.name in {"", ".", ".."}:
        raise ValueError(f"{label} must be a direct child of .secrets")
    return value


class RerankerIdentity(RerankerModel):
    """Everything a score depends on; thresholds bind to its digest."""

    family: RerankerFamily
    model: StrictStr = Field(pattern=_REPOSITORY, max_length=256)
    revision: StrictStr = Field(pattern=_REVISION)
    instruction: StrictStr = Field(min_length=1)
    dtype: RerankerDtype
    # TF32 matmuls change float32 scores, so the policy is part of the identity.
    allow_tf32: StrictBool
    max_length_tokens: StrictInt = Field(ge=1)

    def digest(self) -> str:
        payload = {**self.model_dump(mode="json"), "protocol": RERANK_PROTOCOL_VERSION}
        data = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        return hashlib.sha256(data.encode("utf-8")).hexdigest()


class RerankerHostLease(RerankerModel):
    mode: Literal["host_lease"]
    lease_directory: StrictStr
    lease_timeout_seconds: StrictFloat = Field(gt=0)

    @field_validator("lease_directory")
    @classmethod
    def under_tmp(cls, value: str) -> str:
        return _relative_under(value, ".tmp", "reranker lease_directory")

    @model_validator(mode="after")
    def finite(self) -> Self:
        _finite((self.lease_timeout_seconds,), "reranker lease_timeout_seconds")
        return self


class RerankerTls(RerankerModel):
    mode: Literal["none", "https"]
    certificate_file: StrictStr | None
    private_key_file: StrictStr | None

    @model_validator(mode="after")
    def files(self) -> Self:
        if self.mode == "none" and (self.certificate_file or self.private_key_file):
            raise ValueError("reranker TLS files need tls mode https")
        if self.mode == "https":
            if not self.certificate_file or not self.private_key_file:
                raise ValueError("reranker tls mode https needs a certificate and a key file")
            _secret_child(self.certificate_file, "reranker certificate_file")
            _secret_child(self.private_key_file, "reranker private_key_file")
        return self


class RerankerApi(RerankerModel):
    bind_host: StrictStr = Field(min_length=1, max_length=255)
    port: StrictInt = Field(ge=1, le=_MAX_PORT)
    allow_remote_bind: StrictBool
    inbound_api_key_file: StrictStr
    tls: RerankerTls

    @field_validator("inbound_api_key_file")
    @classmethod
    def key_child(cls, value: str) -> str:
        return _secret_child(value, "reranker inbound_api_key_file")

    @model_validator(mode="after")
    def remote_rules(self) -> Self:
        if self.bind_host not in {"127.0.0.1", "::1"}:
            if not self.allow_remote_bind:
                raise ValueError("a non-loopback reranker bind requires allow_remote_bind")
            if self.tls.mode != "https":
                raise ValueError("a non-loopback reranker bind must use HTTPS")
        return self


class RerankerServiceSettings(RerankerModel):
    """The reranker service host: model artifacts, devices, admission and lifecycle."""

    identity: RerankerIdentity
    snapshot_path: StrictStr
    manifest_sha256: StrictStr | None
    allow_download: StrictBool
    device_ids: tuple[StrictStr, ...] = Field(min_length=1)
    attention_implementation: RerankerAttention
    max_batch_pairs: StrictInt = Field(ge=1)
    max_documents_per_request: StrictInt = Field(ge=1)
    max_query_characters: StrictInt = Field(ge=1)
    max_document_characters: StrictInt = Field(ge=1)
    max_concurrent_requests: StrictInt = Field(ge=1)
    max_queue_requests: StrictInt = Field(ge=0)
    request_timeout_seconds: StrictFloat = Field(gt=0)
    load_timeout_seconds: StrictFloat = Field(gt=0)
    close_timeout_seconds: StrictFloat = Field(gt=0)
    resource_probe_timeout_seconds: StrictFloat = Field(gt=0)
    unload_when_idle: StrictBool
    idle_timeout_seconds: StrictFloat = Field(ge=0)
    max_ram_bytes: StrictInt = Field(ge=1)
    max_vram_bytes_per_worker: StrictInt = Field(ge=0)
    gpu_sharing: RerankerHostLease | None
    cache_path: StrictStr
    temp_path: StrictStr
    api: RerankerApi

    @field_validator("snapshot_path")
    @classmethod
    def under_models(cls, value: str) -> str:
        return _relative_under(value, "models", "reranker snapshot_path")

    @field_validator("cache_path")
    @classmethod
    def under_cache(cls, value: str) -> str:
        return _relative_under(value, ".cache", "reranker cache_path")

    @field_validator("temp_path")
    @classmethod
    def under_tmp(cls, value: str) -> str:
        return _relative_under(value, ".tmp", "reranker temp_path")

    @field_validator("manifest_sha256")
    @classmethod
    def manifest_digest(cls, value: str | None) -> str | None:
        if value is not None and _SHA256.fullmatch(value) is None:
            raise ValueError("reranker manifest_sha256 must be sha256 hex")
        return value

    @field_validator("device_ids")
    @classmethod
    def devices(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if any(_DEVICE.fullmatch(item) is None for item in value):
            raise ValueError("reranker device ids are cpu or cuda:<index>")
        if len(set(value)) != len(value):
            raise ValueError("reranker device ids must be unique")
        if "cpu" in value and len(value) > 1:
            raise ValueError("reranker cpu cannot be mixed with GPU devices")
        return value

    @model_validator(mode="after")
    def consistent(self) -> Self:
        _finite(
            (
                self.request_timeout_seconds,
                self.load_timeout_seconds,
                self.close_timeout_seconds,
                self.resource_probe_timeout_seconds,
                self.idle_timeout_seconds,
            ),
            "reranker timeouts",
        )
        on_cpu = self.device_ids == ("cpu",)
        if on_cpu and (self.gpu_sharing is not None or self.max_vram_bytes_per_worker != 0):
            raise ValueError("a CPU reranker takes no GPU lease and no VRAM budget")
        if not on_cpu and (self.gpu_sharing is None or self.max_vram_bytes_per_worker == 0):
            raise ValueError("a GPU reranker needs the host lease and a VRAM budget")
        if self.allow_download and self.manifest_sha256 is not None:
            raise ValueError("a pinned reranker manifest is verified, not downloaded")
        if not self.allow_download and self.manifest_sha256 is None:
            raise ValueError("a local reranker snapshot needs its manifest_sha256")
        if not self.unload_when_idle and self.idle_timeout_seconds == 0:
            raise ValueError("a resident reranker needs a positive idle_timeout_seconds")
        return self


class RerankerClientSettings(RerankerModel):
    """The caller side: endpoint, expected score identity, bounds and deadlines."""

    provider: Literal["managed_local", "external"]
    base_url: StrictStr = Field(min_length=1, max_length=2_048)
    allow_remote_endpoint: StrictBool
    api_key_file: StrictStr
    tls_ca_bundle_file: StrictStr | None
    identity: RerankerIdentity
    max_documents_per_request: StrictInt = Field(ge=1)
    max_query_characters: StrictInt = Field(ge=1)
    max_document_characters: StrictInt = Field(ge=1)
    connect_timeout_seconds: StrictFloat = Field(gt=0)
    read_timeout_seconds: StrictFloat = Field(gt=0)
    total_deadline_seconds: StrictFloat = Field(gt=0)
    max_attempts: StrictInt = Field(ge=1)
    retry_backoff_seconds: StrictFloat = Field(ge=0)
    max_response_bytes: StrictInt = Field(ge=1)

    @field_validator("api_key_file")
    @classmethod
    def key_child(cls, value: str) -> str:
        return _secret_child(value, "reranker client api_key_file")

    @model_validator(mode="after")
    def endpoint(self) -> Self:
        from image_correction.config import validate_knowledge_client_url

        label = "reranker client"
        normalized = validate_knowledge_client_url(
            self.base_url, allow_remote_endpoint=self.allow_remote_endpoint, label=label
        )
        if normalized != self.base_url:
            raise ValueError(f"{label} base_url must be in canonical form")
        validate_ca_bundle_setting(self.tls_ca_bundle_file, base_url=self.base_url, label=label)
        host = urlsplit(self.base_url).hostname or ""
        try:
            loopback = ipaddress.ip_address(host).is_loopback
        except ValueError:
            loopback = False
        # managed_local is started on this host and reached on loopback; external is a
        # remote service, which the URL rules above already hold to HTTPS and approval.
        if self.provider == "managed_local" and (not loopback or self.allow_remote_endpoint):
            raise ValueError("a managed_local reranker is reached on loopback only")
        if self.provider == "external" and loopback:
            raise ValueError("an external reranker is not a loopback endpoint")
        _finite(
            (
                self.connect_timeout_seconds,
                self.read_timeout_seconds,
                self.total_deadline_seconds,
                self.retry_backoff_seconds,
            ),
            f"{label} timeouts",
        )
        if self.total_deadline_seconds <= self.retry_backoff_seconds * (self.max_attempts - 1):
            raise ValueError(f"{label} deadline cannot cover its retries")
        return self


class RerankerProfile(RerankerModel):
    """A reranker profile file: the service host block and its caller block."""

    service: RerankerServiceSettings
    client: RerankerClientSettings

    @model_validator(mode="after")
    def agree(self) -> Self:
        if self.client.identity != self.service.identity:
            raise ValueError("the reranker client expects another score identity")
        for name in (
            "max_documents_per_request",
            "max_query_characters",
            "max_document_characters",
        ):
            if getattr(self.client, name) > getattr(self.service, name):
                raise ValueError(f"the reranker client {name} exceeds the service bound")
        if (
            self.client.provider == "managed_local"
            and urlsplit(self.client.base_url).port != self.service.api.port
        ):
            raise ValueError("a managed_local reranker client must use the service port")
        return self


def load_reranker_profile(root: Path, profile: Path) -> RerankerProfile:
    """The ``reranker`` block of a YAML profile under ``<root>/configs`` (duplicates refused)."""

    from image_correction.config import UniqueKeySafeLoader

    base = (root / "configs").resolve()
    path = (profile if profile.is_absolute() else root / profile).resolve()
    if not path.is_relative_to(base):
        raise ValueError("the reranker profile must lie under configs/")
    data = path.read_bytes()
    if not 0 < len(data) <= _MAX_PROFILE_BYTES:
        raise ValueError("the reranker profile is empty or too large")
    try:
        raw = yaml.load(data.decode("utf-8"), Loader=UniqueKeySafeLoader)
    except (UnicodeError, yaml.YAMLError) as error:
        raise ValueError("the reranker profile is not valid YAML") from error
    if not isinstance(raw, dict) or set(raw) != {"reranker"}:
        raise ValueError("the reranker profile holds exactly one 'reranker' block")
    return RerankerProfile.model_validate(raw["reranker"])


@dataclass(frozen=True, slots=True)
class RerankScore:
    index: int
    relevance_score: float


@dataclass(frozen=True, slots=True)
class RerankResult:
    """Scores sorted highest first, under the identity the service named."""

    identity_sha256: str
    scores: tuple[RerankScore, ...]
    prompt_tokens: int
    total_tokens: int


def rerank_bearer_authorization(value: str) -> bytes:
    """The exact ``Authorization`` value for a loaded service key (never echoed)."""

    if not isinstance(value, str) or _BEARER_TOKEN.fullmatch(value) is None:
        raise RerankerError("service_key_invalid")
    return b"Bearer " + value.encode("ascii")


def rerank_request_body(
    settings: RerankerClientSettings, query: str, documents: Sequence[str], top_n: int
) -> bytes:
    return json.dumps(
        {
            "model": settings.identity.model,
            "query": query,
            "documents": list(documents),
            "top_n": top_n,
            "instruction": settings.identity.instruction,
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


class RerankerClient:
    """One bounded ``/v1/rerank`` call per ``rerank``; the HTTP client lives only inside it."""

    def __init__(
        self,
        settings: RerankerClientSettings,
        *,
        authorization: bytes,
        ca_bundle: Path | None,
        transport: httpx.AsyncBaseTransport | None = None,
        monotonic: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        if not isinstance(settings, RerankerClientSettings):
            raise TypeError("reranker client settings are invalid")
        if type(authorization) is not bytes or not authorization.startswith(b"Bearer "):
            raise ValueError("reranker client authorization must be a Bearer value")
        self._settings = settings
        self._authorization = authorization
        self._ca_bundle = ca_bundle
        self._transport = transport
        self._monotonic = monotonic
        self._sleep = sleep
        self._expected_identity = settings.identity.digest()

    def __repr__(self) -> str:
        return "RerankerClient(base_url=<configured>, authorization=<redacted>)"

    @property
    def identity_sha256(self) -> str:
        return self._expected_identity

    async def rerank(
        self,
        query: str,
        documents: Sequence[str],
        *,
        top_n: int,
        deadline_monotonic: float | None = None,
    ) -> RerankResult:
        """Score ``documents`` against ``query``; keeps the ``top_n`` best, highest first."""

        settings = self._settings
        if (
            not isinstance(query, str)
            or not query.strip()
            or len(query) > settings.max_query_characters
            or isinstance(documents, (str, bytes))
            or not documents
            or len(documents) > settings.max_documents_per_request
            or any(
                not isinstance(item, str)
                or not item.strip()
                or len(item) > settings.max_document_characters
                for item in documents
            )
            or type(top_n) is not int
            or not 1 <= top_n <= len(documents)
        ):
            raise RerankerError("request_invalid")
        if deadline_monotonic is not None and (
            type(deadline_monotonic) not in (int, float) or not math.isfinite(deadline_monotonic)
        ):
            raise RerankerError("request_invalid")
        body = rerank_request_body(settings, query, documents, top_n)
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
                raise RerankerError("tls_configuration_invalid") from None
        async with httpx.AsyncClient(**client_kwargs) as client:
            raw = await self._exchange(client, body, deadline)
        return parse_rerank_response(
            raw,
            model=settings.identity.model,
            documents=len(documents),
            top_n=top_n,
            identity_sha256=self._expected_identity,
        )

    async def _exchange(self, client: httpx.AsyncClient, body: bytes, deadline: float) -> bytes:
        settings = self._settings
        headers = {
            "Authorization": self._authorization.decode("ascii"),
            "Accept": "application/json",
            "Content-Type": "application/json",
            # Identity encoding keeps the decoded byte count equal to the wire count.
            "Accept-Encoding": "identity",
            RERANK_PROTOCOL_HEADER: RERANK_PROTOCOL_VERSION,
        }
        last_code = "rerank_unavailable"
        for attempt in range(settings.max_attempts):
            remaining = deadline - self._monotonic()
            if remaining <= 0:
                raise RerankerError("deadline_exceeded")
            if attempt:
                pause = min(settings.retry_backoff_seconds, remaining)
                if pause > 0:
                    await self._sleep(pause)
                remaining = deadline - self._monotonic()
                if remaining <= 0:
                    raise RerankerError("deadline_exceeded")
            timeout = httpx.Timeout(
                min(settings.read_timeout_seconds, remaining),
                connect=min(settings.connect_timeout_seconds, remaining),
            )
            try:
                # httpx timeouts are per phase and per chunk; this bounds the whole attempt.
                async with asyncio.timeout(remaining) as scope:
                    async with client.stream(
                        "POST", RERANK_ROUTE, content=body, headers=headers, timeout=timeout
                    ) as response:
                        if response.status_code == 200:
                            return await self._read_success(response)
                        code = await _read_error_code(response)
                        if response.status_code not in _RETRYABLE_STATUSES:
                            raise RerankerError(code)
                        last_code = code
            except RerankerError:
                raise
            except TimeoutError:
                if scope.expired():
                    raise RerankerError("deadline_exceeded") from None
                last_code = "rerank_unavailable"
            except (httpx.TimeoutException, httpx.TransportError):
                last_code = "rerank_unavailable"
        raise RerankerError(last_code)

    async def _read_success(self, response: httpx.Response) -> bytes:
        limit = self._settings.max_response_bytes
        if response.headers.get(RERANK_PROTOCOL_HEADER) != RERANK_PROTOCOL_VERSION:
            raise RerankerError("protocol_mismatch")
        if response.headers.get(RERANK_IDENTITY_HEADER) != self._expected_identity:
            raise RerankerError("identity_mismatch")
        declared = response.headers.get("content-length")
        if declared is not None and (not declared.isdigit() or int(declared) > limit):
            raise RerankerError("response_too_large")
        return await _read_bounded(response, limit)


def reranker_client_from_profile(
    root: Path,
    settings: RerankerClientSettings,
    *,
    read_service_key: Callable[[str], str] | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> RerankerClient:
    """Build the client; the key goes from the strict project loader straight to it.

    A key or CA bundle that cannot be used is a fixed setup error, never a fallback to an
    unauthenticated call or to the default trust store. ``read_service_key`` and
    ``transport`` are injection points for tests.
    """

    paths = ProjectPaths(root)
    try:
        if read_service_key is None:
            key = SecretLoader(paths).load(settings.api_key_file).value
        else:
            key = read_service_key(settings.api_key_file)
    except SecretLoadError:
        raise RerankerError("service_key_unavailable") from None
    authorization = rerank_bearer_authorization(key)
    try:
        ca_bundle = resolve_ca_bundle(paths, settings.tls_ca_bundle_file)
    except (OutboundTlsError, ValueError):
        raise RerankerError("tls_ca_bundle_unavailable") from None
    return RerankerClient(
        settings, authorization=authorization, ca_bundle=ca_bundle, transport=transport
    )


async def _read_bounded(response: httpx.Response, limit: int) -> bytes:
    data = bytearray()
    async for chunk in response.aiter_raw():
        data.extend(chunk)
        if len(data) > limit:
            raise RerankerError("response_too_large")
    return bytes(data)


async def _read_error_code(response: httpx.Response) -> str:
    try:
        raw = await _read_bounded(response, _MAX_ERROR_BYTES)
        value = loads_bounded(raw.decode("utf-8"), max_depth=MAX_REQUEST_JSON_DEPTH)
        code = value["error"]["code"]
    except (RerankerError, ValueError, KeyError, TypeError, RecursionError):
        return "rerank_error"
    return code if isinstance(code, str) and _ERROR_CODE.fullmatch(code) else "rerank_error"


def _count(value: object) -> int:
    if type(value) is not int or value < 0:
        raise RerankerError("response_invalid")
    return value


def parse_rerank_response(
    raw: bytes, *, model: str, documents: int, top_n: int, identity_sha256: str
) -> RerankResult:
    """Validate a ``rerank-v1`` answer: exact keys, unique indices, sorted [0, 1] scores."""

    try:
        payload = loads_bounded(raw.decode("utf-8"), max_depth=MAX_REQUEST_JSON_DEPTH)
    except (ValueError, RecursionError):
        raise RerankerError("response_invalid") from None
    if (
        not isinstance(payload, Mapping)
        or set(payload) != {"id", "model", "usage", "results"}
        or not isinstance(payload["id"], str)
        or not payload["id"]
        or payload["model"] != model
        or not isinstance(payload["usage"], Mapping)
        or set(payload["usage"]) != {"prompt_tokens", "total_tokens"}
        or not isinstance(payload["results"], list)
        or len(payload["results"]) != top_n
    ):
        raise RerankerError("response_invalid")
    prompt_tokens = _count(payload["usage"]["prompt_tokens"])
    total_tokens = _count(payload["usage"]["total_tokens"])
    if total_tokens < prompt_tokens:
        raise RerankerError("response_invalid")
    scores: list[RerankScore] = []
    seen: set[int] = set()
    for entry in payload["results"]:
        if not isinstance(entry, Mapping) or set(entry) != {"index", "relevance_score"}:
            raise RerankerError("response_invalid")
        index, score = entry["index"], entry["relevance_score"]
        if (
            type(index) is not int
            or not 0 <= index < documents
            or index in seen
            or type(score) not in (int, float)
            or not math.isfinite(score)
            or not 0.0 <= score <= 1.0
        ):
            raise RerankerError("response_invalid")
        seen.add(index)
        scores.append(RerankScore(index=index, relevance_score=float(score)))
    if any(a.relevance_score < b.relevance_score for a, b in itertools.pairwise(scores)):
        raise RerankerError("response_invalid")
    return RerankResult(
        identity_sha256=identity_sha256,
        scores=tuple(scores),
        prompt_tokens=prompt_tokens,
        total_tokens=total_tokens,
    )


__all__ = [
    "RERANK_IDENTITY_HEADER",
    "RERANK_PROTOCOL_HEADER",
    "RERANK_PROTOCOL_VERSION",
    "RERANK_ROUTE",
    "RerankResult",
    "RerankScore",
    "RerankerClient",
    "RerankerClientSettings",
    "RerankerError",
    "RerankerIdentity",
    "RerankerProfile",
    "RerankerServiceSettings",
    "load_reranker_profile",
    "parse_rerank_response",
    "rerank_bearer_authorization",
    "rerank_request_body",
    "reranker_client_from_profile",
]
