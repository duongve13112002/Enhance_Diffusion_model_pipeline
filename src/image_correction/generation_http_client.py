"""HTTP client of the generation-jobs routes of ``correction-serve`` (R3-CORRECT-HTTP).

:class:`HttpGenerationService` implements the slice of ``GenerationPipelineService`` that the
R3-E2E driver calls (submit, get, cancel, raw candidate download) plus the corrected
deliverable download, over the versioned HTTP contract only: no shared filesystem path exists
in this module. It follows the knowledge client's conventions: one validated settings model
with no source defaults, a Bearer key read from a direct ``.secrets`` child, an optional
project-local CA bundle, retries only for transport errors and 429/502/503/504 (a submit
repeats its idempotency key, so a retry after a lost reply returns the stored job), byte
bounds enforced while streaming, fixed error codes that never carry the key or a body, and
no redirect, proxy or environment trust.

Every refusal that reaches a caller is a :class:`GenerationPipelineError` with a fixed code
(the driver already records those); a server reply that is not exactly the documented shape
is ``generation_reply_malformed``, never a partial job. A non-loopback endpoint needs HTTPS,
the explicit remote approval and a key (decision 265); HTTP mode has no in-process fallback.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import re
import secrets
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, ClassVar, Final, Literal, Self, cast

import httpx
import yaml
from pydantic import Field, StrictBool, StrictFloat, StrictInt, TypeAdapter, model_validator

from image_correction.audit_plan import RequirementKind
from image_correction.config import (
    MAX_CONFIG_BYTES,
    ConfigurationError,
    FrozenConfigModel,
    ResolvedRuntimeSettings,
    UniqueKeySafeLoader,
    _require_direct_secret_child,
    outbound_ca_forbidden_secret_root,
    project_service_secret_loader,
    validate_knowledge_client_url,
)
from image_correction.contracts import RegistryId
from image_correction.deliverable_label import (
    HEADER_REASON_CODES,
    HEADER_SHA256,
    HEADER_STATUS,
    HEADER_UNMET_REQUIREMENTS,
    HEADER_UNMET_TRUNCATED,
    LABEL_NOT_MET,
    MAX_HEADER_VALUE_BYTES,
    MAX_UNMET_REQUIREMENTS,
    REASON_UNMET_LIST_TRUNCATED,
    SHA256_HEX,
    DeliverableLabel,
    header_unmet_ids,
)
from image_correction.endpoint_settings import (
    DispatchSettings,
    EndpointEntry,
    build_pool,
    check_dispatch_block,
    endpoint_alias_input,
    endpoint_urls,
    refuse_removed_max_attempts,
    single_endpoint_url,
)
from image_correction.generation_jobs import GenerationJobState
from image_correction.generation_pipeline import (
    REQUEST_IMAGE_MEDIA_TYPES,
    GenerationPipelineError,
    GenerationSubmission,
)
from image_correction.job_queue import receipt_agrees
from image_correction.json_depth import MAX_REQUEST_JSON_DEPTH, loads_bounded
from image_correction.outbound_tls import (
    client_verify,
    resolve_ca_bundle,
    validate_ca_bundle_setting,
)
from image_correction.paths import ProjectPathError, ProjectPaths
from image_correction.qwen_client import endpoint_is_loopback
from image_correction.requirement_ledger import MAX_LEDGER_REQUIREMENTS
from image_correction.secrets import LoadedSecret, SecretLoadError
from image_correction.service_dispatch import AttemptOutcome
from image_correction.wait_limits import bounded_wait

# Protocol-bound: the contract version a client of this build speaks; the service-info reply
# must name it (``generation_entry.GENERATION_CONTRACT``).
CONTRACT: Final = "generation-jobs/2"
_ROUTE_PREFIX: Final = "/v1/generation/jobs"
_SERVICE_INFO_PATH: Final = "/v1/generation/service-info"
# Protocol-bound: the server's identifier grammars (``generation_jobs_api``).
_JOB_ID: Final = re.compile(r"^gen-[0-9a-f]{24}$")
_ERROR_CODE: Final = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_SHA256: Final = re.compile(r"^[0-9a-f]{64}$")
_BEARER_TOKEN: Final = re.compile(r"^[A-Za-z0-9\-._~+/]+=*$")
_RETRYABLE_STATUSES: Final = frozenset({429, 502, 503, 504})
_IMAGE_MEDIA_TYPES: Final = frozenset({"image/png", "image/jpeg", "image/webp"})
# Safety-bound: an error or identity body is read only to this size; its code is all that
# is kept of an error.
_MAX_SMALL_BODY_BYTES: Final = 65_536
_RECEIPT_KEYS: Final = frozenset(
    {
        "job_id",
        "state",
        "reason_code",
        "version",
        "request_sha256",
        "config_sha256",
        "cancel_requested",
        "created_at",
        "updated_at",
        "deadline_at",
        "terminal_at",
        "queue",
        "record",
    }
)
_IDENTITY_KEYS: Final = frozenset(
    {
        "contract",
        "service_id",
        "config_sha256",
        "correction_mode",
        "correction_provider_profile_id",
        "unsupported_fields",
    }
)
# Protocol-bound: the grammar of a request field name in ``unsupported_fields``.
_FIELD_NAME: Final = re.compile(r"[a-z][a-z0-9_]{0,63}", re.ASCII)
_TERMINAL_STATES: Final = frozenset(
    {
        GenerationJobState.COMPLETED,
        GenerationJobState.COMPLETED_UNVERIFIED,
        GenerationJobState.NEEDS_REVIEW,
        GenerationJobState.NOT_COMPLETED,
        GenerationJobState.FAILED,
        GenerationJobState.CANCELLED,
        GenerationJobState.TIMED_OUT,
    }
)
# Protocol-bound: how a job of the waiting queue ends without a start.
_UNSTARTED_ENDS: Final = frozenset(
    {GenerationJobState.CANCELLED, GenerationJobState.TIMED_OUT, GenerationJobState.FAILED}
)
_JSON: Final = frozenset({"application/json"})
_LABEL_HEADERS: Final = tuple(
    name.lower()
    for name in (
        HEADER_STATUS,
        HEADER_SHA256,
        HEADER_REASON_CODES,
        HEADER_UNMET_REQUIREMENTS,
        HEADER_UNMET_TRUNCATED,
    )
)
# Protocol-bound: the decimal count of the truncated-header, no sign, no leading zero.
_TRUNCATED_COUNT: Final = re.compile(r"^[1-9][0-9]{0,5}$")
Sleep = Callable[[float], Awaitable[None]]
Monotonic = Callable[[], float]


class GenerationHttpClientError(RuntimeError):
    """A setup refusal of the client (configuration, key, CA, identity) with a fixed code."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class GenerationRefusedError(GenerationPipelineError):
    """A call the service provably refused: a 4xx whose body carried the service's own error
    code, on an exchange where no earlier attempt left the outcome unknown.

    Every other failure of a call (timeout, transport error, 5xx, a reply that cannot be
    parsed, a refusal that follows a lost attempt) leaves it unknown whether the service acted,
    so a caller that must not guess (the R3 driver after a submit) stops on those."""


class GenerationHttpClientSettings(FrozenConfigModel):
    """Outbound client of one ``correction-serve`` generation listener.

    Every field is required: endpoint, credential, TLS, timeouts, retries, byte bounds and the
    service identity the endpoint must report are deployment choices, not source defaults.
    ``api_key_file`` may be ``null`` only for a loopback endpoint (the listener then runs in
    development-actor mode). ``request_deadline_seconds`` bounds one call including its retries
    and backoff, so a submit, a poll or a download can never wait longer than that; the job
    deadline and the polling cadence belong to the run plan.
    """

    _label: ClassVar[str] = "generation service client"

    contract: Literal["generation-jobs/2"]
    expected_service_id: str = Field(min_length=1, max_length=128)
    # The service accepting a job keeps it in its own store, so this client takes exactly one
    # endpoint until an evidence re-binding task (PM answer Q1); ``base_url`` is an input alias.
    endpoints: tuple[EndpointEntry, ...] = Field(min_length=1)
    dispatch: DispatchSettings
    allow_remote_endpoint: StrictBool
    api_key_file: str | None = Field(min_length=1, max_length=4_096)
    tls_ca_bundle_file: str | None
    connect_timeout_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    read_timeout_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    request_deadline_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    retry_backoff_seconds: StrictFloat = Field(ge=0.0, allow_inf_nan=False)
    max_receipt_bytes: StrictInt = Field(ge=4_096)
    max_image_bytes: StrictInt = Field(ge=1_024)

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        value = refuse_removed_max_attempts(value, label=cls._label)
        value = endpoint_alias_input(value, label=cls._label)
        if not isinstance(value, Mapping):
            return value
        if set(cls.model_fields) - set(value):
            raise ValueError(f"{cls._label} must declare every setting explicitly")
        return value

    @property
    def base_url(self) -> str:
        url = single_endpoint_url(self.endpoints, label=self._label)
        assert url is not None
        return url

    @model_validator(mode="after")
    def validate_client(self) -> Self:
        label = self._label
        for url in endpoint_urls(self.endpoints):
            normalized = validate_knowledge_client_url(
                url, allow_remote_endpoint=self.allow_remote_endpoint, label=label
            )
            if normalized != url:
                raise ValueError(f"{label} endpoint URL must be in canonical form")
            validate_ca_bundle_setting(self.tls_ca_bundle_file, base_url=url, label=label)
            if self.api_key_file is None and not loopback_endpoint(url):
                raise ValueError(f"a non-loopback {label} endpoint requires an API key")
        check_dispatch_block(
            self.endpoints,
            self.dispatch,
            label=label,
            retry_class="job_submission",
            max_endpoints=1,
            transport_retries=None,
            canonical=lambda url: url,
        )
        if self.api_key_file is not None:
            _require_direct_secret_child(self.api_key_file, f"{label} API key file")
        values = (
            self.connect_timeout_seconds,
            self.read_timeout_seconds,
            self.request_deadline_seconds,
            self.retry_backoff_seconds,
        )
        if any(not math.isfinite(value) for value in values):
            raise ValueError(f"{label} timeouts must be finite")
        if self.request_deadline_seconds <= self.retry_backoff_seconds * (
            self.dispatch.max_endpoint_attempts - 1
        ):
            raise ValueError(f"{label} deadline cannot cover its retries")
        return self


def loopback_endpoint(base_url: str) -> bool:
    """Whether the origin is a canonical loopback IP literal (the only one that may skip a key).

    The project-wide judge is ``qwen_client.endpoint_is_loopback``: mapped and scoped IPv6
    spellings and DNS names, ``localhost`` included, are not loopback.
    """

    return endpoint_is_loopback(base_url)


def load_generation_http_client_settings(
    paths: ProjectPaths, config_path: str | Path
) -> GenerationHttpClientSettings:
    """Load one client configuration file under ``configs/`` (no credential is read)."""

    try:
        resolved = paths.resolve(config_path, approved_directories={"configs"}, require_exists=True)
        with resolved.open("rb") as handle:
            encoded = handle.read(MAX_CONFIG_BYTES + 1)
        if len(encoded) > MAX_CONFIG_BYTES:
            raise ConfigurationError("generation service client configuration is too large")
        raw = yaml.load(encoded.decode("utf-8"), Loader=UniqueKeySafeLoader)
    except (OSError, ProjectPathError, UnicodeError, yaml.YAMLError) as error:
        raise ConfigurationError("generation service client configuration is unreadable") from error
    if not isinstance(raw, dict):
        raise ConfigurationError("generation service client configuration must be a mapping")
    try:
        return GenerationHttpClientSettings.model_validate(raw)
    except ValueError as error:
        # The validation text names fields, never values of a credential.
        raise ConfigurationError(f"generation service client configuration: {error}") from error


def bearer_authorization(secret: LoadedSecret) -> str:
    """The exact ``Authorization`` value for a loaded service key (RFC 6750 b64token)."""

    if not isinstance(secret, LoadedSecret) or _BEARER_TOKEN.fullmatch(secret.value) is None:
        raise GenerationHttpClientError("service_key_invalid")
    return "Bearer " + secret.value


@dataclass(frozen=True, slots=True)
class ServiceIdentity:
    """What the endpoint reports about itself (``GET /v1/generation/service-info``)."""

    contract: str
    service_id: str | None
    config_sha256: str
    correction_mode: str | None
    correction_provider_profile_id: str | None
    # The optional request fields the service refuses by name (``<field>_unsupported``).
    unsupported_fields: tuple[str, ...]

    def document(self) -> dict[str, Any]:
        return {
            "contract": self.contract,
            "service_id": self.service_id,
            "config_sha256": self.config_sha256,
            "correction_mode": self.correction_mode,
            "correction_provider_profile_id": self.correction_provider_profile_id,
            "unsupported_fields": list(self.unsupported_fields),
        }


@dataclass(frozen=True, slots=True)
class RemoteGenerationJob:
    """A job as the service reports it. The server never echoes the actor id, so none is
    invented here; the request and runtime-profile digests are the server's own."""

    job_id: str
    state: GenerationJobState
    version: int
    request_sha256: str
    config_sha256: str
    created_at: datetime
    updated_at: datetime
    # None until the job leaves the waiting queue, and for one that ended without starting.
    deadline_at: datetime | None
    terminal_at: datetime | None
    cancel_requested: bool
    reason_code: str | None
    record: Mapping[str, Any]

    @property
    def terminal(self) -> bool:
        return self.state in _TERMINAL_STATES


@dataclass(frozen=True, slots=True)
class _Reply:
    body: bytes
    status: int
    media_type: str
    # The ``X-Image-*`` headers of the reply (lower-case names), kept for the label binding.
    headers: Mapping[str, str]


@dataclass(frozen=True, slots=True)
class RemoteDeliverable:
    """A downloaded deliverable with the label the service sent for exactly these bytes."""

    data: bytes
    media_type: str
    sha256: str
    label: DeliverableLabel


@dataclass(frozen=True, slots=True)
class RemotePromptView:
    """The details document of one job: its state and the held rewritten prompt text, if any."""

    job_id: str
    state: str
    generator_prompt: str | None
    enhanced_prompt: str | None
    requirements: tuple[RemoteRequirement, ...] | None = None
    requirements_omitted: str | None = None

    @property
    def available(self) -> bool:
        return self.generator_prompt is not None


@dataclass(frozen=True, slots=True)
class RemoteRequirement:
    requirement_id: str
    kind: str
    text: str
    folded_carrier: bool

    def document(self) -> dict[str, str | bool]:
        return {
            "id": self.requirement_id,
            "kind": self.kind,
            "text": self.text,
            "folded_carrier": self.folded_carrier,
        }


# Protocol-bound: the schema id and omission code of the details document.
DETAILS_SCHEMA: Final = "generation-job-details/2"
DETAILS_RESPONSE_LIMIT: Final = "response_limit"
_REQUIREMENT_KINDS: Final = frozenset(kind.value for kind in RequirementKind)
_DETAILS_STATES: Final = frozenset(state.value for state in GenerationJobState)
_REQUIREMENT_ID: Final = TypeAdapter(RegistryId)


def parse_requirement_items(items: object) -> tuple[RemoteRequirement, ...]:
    """Validate the projection shared by the details reply and the UI sidecar."""

    if not isinstance(items, list) or len(items) > MAX_LEDGER_REQUIREMENTS:
        raise ValueError("invalid requirement items")
    parsed: list[RemoteRequirement] = []
    seen: set[str] = set()
    for row in items:
        if not isinstance(row, dict) or set(row) != {"id", "kind", "text", "folded_carrier"}:
            raise ValueError("invalid requirement row")
        identifier = _REQUIREMENT_ID.validate_python(row["id"], strict=True)
        kind, text, carrier = row["kind"], row["text"], row["folded_carrier"]
        if (
            identifier in seen
            or not isinstance(kind, str)
            or kind not in _REQUIREMENT_KINDS
            or not isinstance(text, str)
            or not text
            or "\x00" in text
            or type(carrier) is not bool
        ):
            raise ValueError("invalid requirement row")
        seen.add(identifier)
        parsed.append(RemoteRequirement(identifier, kind, text, carrier))
    return tuple(parsed)


def _parse_requirements(
    value: object,
) -> tuple[tuple[RemoteRequirement, ...] | None, str | None]:
    if not isinstance(value, dict):
        raise _malformed()
    keys = set(value)
    if value.get("available") is False:
        if keys == {"available"}:
            return None, None
        if keys == {"available", "omitted"} and value["omitted"] == DETAILS_RESPONSE_LIMIT:
            return None, DETAILS_RESPONSE_LIMIT
    elif keys == {"available", "items"} and value["available"] is True:
        try:
            return parse_requirement_items(value["items"]), None
        except ValueError:
            raise _malformed() from None
    raise _malformed()


def parse_prompt_view(data: bytes, *, expected_job_id: str) -> RemotePromptView:
    """Parse a details reply exactly: schema, job id, state and one of the two text shapes."""

    document = _json_object(data)
    if set(document) != {"schema", "job_id", "state", "rewritten_prompt", "requirements"}:
        raise _malformed()
    state, rewritten = document["state"], document["rewritten_prompt"]
    if (
        document["schema"] != DETAILS_SCHEMA
        or document["job_id"] != expected_job_id
        or not isinstance(state, str)
        or state not in _DETAILS_STATES
        or not isinstance(rewritten, dict)
    ):
        raise _malformed()
    requirements, omitted = _parse_requirements(document["requirements"])
    if set(rewritten) == {"available"} and rewritten["available"] is False:
        if requirements is not None or omitted is not None:
            raise _malformed()
        return RemotePromptView(expected_job_id, state, None, None)
    if set(rewritten) != {"available", "generator_prompt", "enhanced_prompt"}:
        raise _malformed()
    generator, enhanced = rewritten["generator_prompt"], rewritten["enhanced_prompt"]
    if (
        rewritten["available"] is not True
        or not isinstance(generator, str)
        or not generator
        or (enhanced is not None and (not isinstance(enhanced, str) or not enhanced))
        or "\x00" in generator
        or (enhanced is not None and "\x00" in enhanced)
    ):
        raise _malformed()
    return RemotePromptView(expected_job_id, state, generator, enhanced, requirements, omitted)


def _malformed() -> GenerationPipelineError:
    return GenerationPipelineError("generation_reply_malformed", 502)


def _json_object(data: bytes) -> dict[str, Any]:
    def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        value: dict[str, Any] = {}
        for key, item in pairs:
            if key in value:
                raise ValueError("duplicate JSON key")
            value[key] = item
        return value

    def reject_constant(_: str) -> None:
        raise ValueError("non-finite JSON value")

    try:
        payload = loads_bounded(
            data,
            parse_constant=reject_constant,
            object_pairs_hook=unique,
            max_depth=MAX_REQUEST_JSON_DEPTH,
        )
    except (ValueError, UnicodeError, RecursionError):
        raise _malformed() from None
    if not isinstance(payload, dict):
        raise _malformed()
    return cast("dict[str, Any]", payload)


def _timestamp(value: object) -> datetime:
    if not isinstance(value, str):
        raise _malformed()
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        raise _malformed() from None
    if parsed.tzinfo is None:
        raise _malformed()
    return parsed


def parse_receipt(data: bytes, *, expected_job_id: str | None) -> RemoteGenerationJob:
    """Parse one job receipt; anything but the exact documented shape is refused."""

    payload = _json_object(data)
    # A server without the waiting queue sends no ``queue`` key.
    if set(payload) | {"queue"} != _RECEIPT_KEYS:
        raise _malformed()
    job_id, state_text = payload["job_id"], payload["state"]
    if not isinstance(job_id, str) or _JOB_ID.fullmatch(job_id) is None:
        raise _malformed()
    if expected_job_id is not None and job_id != expected_job_id:
        raise _malformed()
    try:
        state = GenerationJobState(state_text)
    except ValueError:
        raise _malformed() from None
    version, cancel_requested = payload["version"], payload["cancel_requested"]
    reason_code, record = payload["reason_code"], payload["record"]
    if type(version) is not int or version < 0 or type(cancel_requested) is not bool:
        raise _malformed()
    if reason_code is not None and (
        not isinstance(reason_code, str) or _ERROR_CODE.fullmatch(reason_code) is None
    ):
        raise _malformed()
    queue = payload.get("queue")
    if queue is not None and not receipt_agrees(
        queue,
        version=version,
        waiting=state is GenerationJobState.ACCEPTED,
        unstarted_end=state in _UNSTARTED_ENDS,
        terminal=state in _TERMINAL_STATES,
    ):
        raise _malformed()
    # A job that never started has no working time, so no deadline.
    if payload["deadline_at"] is None and (queue is None or queue["started_at"] is not None):
        raise _malformed()
    if not isinstance(record, dict):
        raise _malformed()
    for name in ("request_sha256", "config_sha256"):
        digest = payload[name]
        if not isinstance(digest, str) or _SHA256.fullmatch(digest) is None:
            raise _malformed()
    terminal_at = None if payload["terminal_at"] is None else _timestamp(payload["terminal_at"])
    job = RemoteGenerationJob(
        job_id=job_id,
        state=state,
        version=version,
        request_sha256=payload["request_sha256"],
        config_sha256=payload["config_sha256"],
        created_at=_timestamp(payload["created_at"]),
        updated_at=_timestamp(payload["updated_at"]),
        deadline_at=(
            None if payload["deadline_at"] is None else _timestamp(payload["deadline_at"])
        ),
        terminal_at=terminal_at,
        cancel_requested=cancel_requested,
        reason_code=reason_code,
        record=record,
    )
    # A terminal state without its end time (or the reverse) is a reply no job produces.
    if job.terminal != (terminal_at is not None):
        raise _malformed()
    return job


def parse_service_identity(data: bytes) -> ServiceIdentity:
    """Parse the service-info reply; the exact documented keys and types only."""

    payload = _json_object(data)
    if set(payload) != _IDENTITY_KEYS:
        raise _malformed()
    digest = payload["config_sha256"]
    if not isinstance(digest, str) or _SHA256.fullmatch(digest) is None:
        raise _malformed()
    for name in ("contract",):
        if not isinstance(payload[name], str):
            raise _malformed()
    for name in ("service_id", "correction_mode", "correction_provider_profile_id"):
        if payload[name] is not None and not isinstance(payload[name], str):
            raise _malformed()
    unsupported = payload["unsupported_fields"]
    if (
        not isinstance(unsupported, list)
        or not all(isinstance(name, str) and _FIELD_NAME.fullmatch(name) for name in unsupported)
        or len(set(unsupported)) != len(unsupported)
    ):
        raise _malformed()
    return ServiceIdentity(
        contract=payload["contract"],
        service_id=payload["service_id"],
        config_sha256=digest,
        correction_mode=payload["correction_mode"],
        correction_provider_profile_id=payload["correction_provider_profile_id"],
        unsupported_fields=tuple(unsupported),
    )


class HttpGenerationService:
    """The driver's ``GenerationServiceLike`` over HTTP, plus the deliverable download.

    ``start`` opens one pooled ``httpx.AsyncClient`` and verifies the endpoint's identity;
    ``aclose`` closes it (idempotent, also after a failed start). ``actor_id`` arguments are
    accepted for protocol compatibility and ignored: the server derives the actor from the
    credential (or its development actor) and the key alone scopes the jobs.
    """

    def __init__(
        self,
        settings: GenerationHttpClientSettings,
        *,
        authorization: str | None,
        ca_bundle: Path | None,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Sleep = asyncio.sleep,
        monotonic: Monotonic = time.monotonic,
    ) -> None:
        if not isinstance(settings, GenerationHttpClientSettings):
            raise TypeError("generation service client settings are invalid")
        if (authorization is None) != (settings.api_key_file is None):
            raise GenerationHttpClientError("service_key_mismatch")
        if authorization is not None and not authorization.startswith("Bearer "):
            raise GenerationHttpClientError("service_key_invalid")
        self._settings = settings
        self._authorization = authorization
        self._ca_bundle = ca_bundle
        self._transport = transport
        self._sleep = sleep
        self._monotonic = monotonic
        self._client: httpx.AsyncClient | None = None
        self._identity: ServiceIdentity | None = None
        # One endpoint (settings refuse more): the pool applies the job-submission retry class,
        # ``Retry-After`` and the attempt cap; a re-send always goes back to the same endpoint.
        self._pool = build_pool(
            settings.endpoints,
            settings.dispatch,
            retry_class="job_submission",
            clock=monotonic,
            service="correction",
        )

    @classmethod
    def from_resolved(
        cls,
        settings: GenerationHttpClientSettings,
        resolved: ResolvedRuntimeSettings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> Self:
        """Load the key and CA bundle through the project's strict loaders."""

        authorization: str | None = None
        if settings.api_key_file is not None:
            try:
                secret = project_service_secret_loader(resolved).load(settings.api_key_file)
            except SecretLoadError:
                raise GenerationHttpClientError("service_key_unavailable") from None
            authorization = bearer_authorization(secret)
        ca_bundle = resolve_ca_bundle(
            resolved.project_paths,
            settings.tls_ca_bundle_file,
            forbidden_secret_root=outbound_ca_forbidden_secret_root(resolved),
        )
        return cls(settings, authorization=authorization, ca_bundle=ca_bundle, transport=transport)

    def __repr__(self) -> str:
        return "HttpGenerationService(base_url=<configured>, authorization=<redacted>)"

    @property
    def identity(self) -> ServiceIdentity:
        if self._identity is None:
            raise GenerationHttpClientError("service_not_started")
        return self._identity

    async def start(self) -> ServiceIdentity:
        """Open the client and refuse an endpoint that is not the configured service."""

        if self._client is not None:
            raise GenerationHttpClientError("service_already_started")
        settings = self._settings
        kwargs: dict[str, Any] = {
            "base_url": settings.base_url,
            "follow_redirects": False,
            "trust_env": False,
            "timeout": httpx.Timeout(
                bounded_wait(settings.read_timeout_seconds),
                connect=bounded_wait(settings.connect_timeout_seconds),
            ),
            "verify": client_verify(self._ca_bundle),
        }
        if self._transport is not None:
            kwargs["transport"] = self._transport
        self._client = httpx.AsyncClient(**kwargs)
        try:
            reply = await self._exchange(
                "GET",
                _SERVICE_INFO_PATH,
                expected=(200,),
                limit=_MAX_SMALL_BODY_BYTES,
                media_types=_JSON,
            )
            identity = parse_service_identity(reply.body)
            if identity.contract != settings.contract:
                raise GenerationHttpClientError("service_contract_mismatch")
            if identity.service_id != settings.expected_service_id:
                raise GenerationHttpClientError("service_identity_mismatch")
        except BaseException:
            await self.aclose()
            raise
        self._identity = identity
        return identity

    async def aclose(self) -> None:
        client, self._client = self._client, None
        if client is not None:
            await client.aclose()

    # --- GenerationServiceLike --------------------------------------------------------

    async def submit(
        self,
        *,
        actor_id: str,
        idempotency_key: str,
        submission: GenerationSubmission,
        images: Sequence[bytes] = (),
    ) -> tuple[RemoteGenerationJob, bool]:
        """Submit source, ordered references and optional mask unchanged as multipart parts."""

        del actor_id
        body = _encode_submission(submission)
        content_type = "application/json"
        if images:
            body, content_type = _encode_multipart(submission, body, images)
        reply = await self._exchange(
            "POST",
            _ROUTE_PREFIX,
            expected=(200, 202),
            limit=self._settings.max_receipt_bytes,
            media_types=_JSON,
            content=body,
            headers={"Content-Type": content_type, "Idempotency-Key": idempotency_key},
        )
        return parse_receipt(reply.body, expected_job_id=None), reply.status == 202

    async def get(self, actor_id: str, job_id: str) -> RemoteGenerationJob:
        del actor_id
        reply = await self._exchange(
            "GET",
            f"{_ROUTE_PREFIX}/{_checked(job_id)}",
            expected=(200,),
            limit=self._settings.max_receipt_bytes,
            media_types=_JSON,
        )
        return parse_receipt(reply.body, expected_job_id=job_id)

    async def details(self, actor_id: str, job_id: str) -> RemotePromptView:
        """The job's rewritten prompt text while the service still holds it (decision 567).

        ``available`` False is the service's own answer after eviction, expiry or a restart; the
        reply is checked field by field and nothing is filled in for a missing text.
        """

        del actor_id
        reply = await self._exchange(
            "GET",
            f"{_ROUTE_PREFIX}/{_checked(job_id)}/details",
            expected=(200,),
            limit=self._settings.max_receipt_bytes,
            media_types=_JSON,
        )
        return parse_prompt_view(reply.body, expected_job_id=job_id)

    async def cancel(self, actor_id: str, job_id: str) -> RemoteGenerationJob:
        del actor_id
        reply = await self._exchange(
            "POST",
            f"{_ROUTE_PREFIX}/{_checked(job_id)}/cancel",
            expected=(200, 202),
            limit=self._settings.max_receipt_bytes,
            media_types=_JSON,
        )
        return parse_receipt(reply.body, expected_job_id=job_id)

    async def candidate_bytes(self, actor_id: str, job_id: str, index: int) -> tuple[bytes, str]:
        del actor_id
        if type(index) is not int or not 0 <= index <= 9_999:
            raise GenerationPipelineError("candidate_index_invalid", 400)
        return await self._image(f"{_ROUTE_PREFIX}/{_checked(job_id)}/candidates/{index}")

    async def deliverable_bytes(self, actor_id: str, job_id: str) -> tuple[bytes, str]:
        """The deliverable bytes and media type; the label is checked against the bytes only
        (see :meth:`deliverable_image` for the binding to a job record)."""

        image = await self.deliverable_image(actor_id, job_id)
        return image.data, image.media_type

    async def deliverable_image(
        self, actor_id: str, job_id: str, *, declared: Mapping[str, Any] | None = None
    ) -> RemoteDeliverable:
        """Download the deliverable and bind it to what the service says about it.

        Always checked: the ``X-Image-*`` headers form one valid label (``passed`` has no
        reason, ``not_met`` names its unmet requirements, and so on) and
        ``X-Image-Sha256`` equals the digest of the received bytes. With ``declared`` (the
        ``deliverable`` object of a receipt the caller already holds, so this adds no request)
        the digest and the label must also equal the record's. A response that disagrees is
        refused, never returned as an image with a different label than the record's.
        """

        del actor_id
        reply = await self._exchange(
            "GET",
            f"{_ROUTE_PREFIX}/{_checked(job_id)}/deliverable",
            expected=(200,),
            limit=self._settings.max_image_bytes,
            media_types=_IMAGE_MEDIA_TYPES,
        )
        digest = hashlib.sha256(reply.body).hexdigest()
        label = require_deliverable_headers(reply.headers, digest, declared=declared)
        return RemoteDeliverable(reply.body, reply.media_type, digest, label)

    # --- transport --------------------------------------------------------------------

    async def _accept(
        self,
        response: httpx.Response,
        limit: int,
        media_types: frozenset[str],
        deadline: float,
    ) -> _Reply:
        media = response.headers.get("content-type", "").split(";", 1)[0].strip().casefold()
        if media not in media_types:
            raise GenerationPipelineError("generation_media_type_mismatch", 502)
        if response.headers.get("content-encoding", "identity") != "identity":
            raise GenerationPipelineError("generation_encoding_refused", 502)
        data = await _read_bounded(response, limit, deadline, self._monotonic)
        if not data:
            raise GenerationPipelineError("generation_reply_empty", 502)
        labelled = {
            name: response.headers[name] for name in _LABEL_HEADERS if name in response.headers
        }
        return _Reply(data, response.status_code, media, labelled)

    async def _image(self, path: str) -> tuple[bytes, str]:
        reply = await self._exchange(
            "GET",
            path,
            expected=(200,),
            limit=self._settings.max_image_bytes,
            media_types=_IMAGE_MEDIA_TYPES,
        )
        return reply.body, reply.media_type

    async def _exchange(
        self,
        method: str,
        path: str,
        *,
        expected: tuple[int, ...],
        limit: int,
        media_types: frozenset[str],
        content: bytes | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> _Reply:
        """One bounded exchange with bounded retries; returns the accepted reply."""

        client = self._client
        if client is None:
            raise GenerationHttpClientError("service_not_started")
        settings = self._settings
        sent: dict[str, str] = {
            "Accept": ", ".join(sorted(media_types)),
            # Identity encoding keeps the decoded byte count equal to the wire count.
            "Accept-Encoding": "identity",
            **(headers or {}),
        }
        if self._authorization is not None:
            sent["Authorization"] = self._authorization
        deadline = self._monotonic() + settings.request_deadline_seconds
        run = self._pool.run(deadline)
        last_code = "generation_unavailable"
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
            if step.kind == "stop":
                if self._monotonic() >= deadline:
                    raise GenerationPipelineError("generation_deadline_exceeded", 504)
                raise GenerationPipelineError(last_code, 503)
            assert step.kind == "send" and step.url is not None
            if failed_at is not None:
                # The profile's backoff counts from the failed attempt; a longer cooldown or
                # ``Retry-After`` wait already elapsed inside the run.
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
                raise GenerationPipelineError("generation_deadline_exceeded", 504)
            timeout = httpx.Timeout(
                bounded_wait(min(settings.read_timeout_seconds, remaining)),
                connect=bounded_wait(min(settings.connect_timeout_seconds, remaining)),
            )
            # Anything that is not a definite answer leaves the outcome unknown (a lost reply).
            outcome: AttemptOutcome = "ambiguous"
            retry_after: str | None = None
            try:
                async with client.stream(
                    method, path, content=content, headers=sent, timeout=timeout
                ) as response:
                    status = response.status_code
                    if status in expected:
                        reply = await self._accept(response, limit, media_types, deadline)
                        outcome = "completed"
                        return reply
                    if status in _RETRYABLE_STATUSES:
                        last_code = f"generation_http_{status}"
                        # Only a 429 proves the service did nothing (rate limit before dispatch).
                        if status == 429:
                            outcome = "refused_before_start"
                        retry_after = response.headers.get("retry-after")
                        failed_at = self._monotonic()
                        continue
                    outcome = "completed"
                    if 300 <= status < 400:
                        raise GenerationPipelineError("generation_redirect_refused", 502)
                    served = await _error_code(response, deadline, self._monotonic)
                    if (
                        served is not None
                        and 400 <= status < 500
                        and status != 408
                        and not run.had_ambiguous
                    ):
                        raise GenerationRefusedError(served, status)
                    raise GenerationPipelineError(
                        served or f"generation_http_{status}",
                        status if 400 <= status < 600 else 502,
                    )
            except GenerationPipelineError:
                raise
            except httpx.TimeoutException:
                last_code = "generation_timeout"
                failed_at = self._monotonic()
            except httpx.HTTPError:
                last_code = "generation_transport_failed"
                failed_at = self._monotonic()
            finally:
                run.finish(step.url, outcome, retry_after)


def require_deliverable_headers(
    headers: Mapping[str, str], digest: str, *, declared: Mapping[str, Any] | None
) -> DeliverableLabel:
    """Bind one image response to its bytes and, when supplied, the full receipt label."""
    label, truncated = _label_from_headers(headers)
    if headers.get(HEADER_SHA256.lower()) != digest:
        raise GenerationPipelineError("deliverable_digest_mismatch", 502)
    if declared is not None:
        _require_declared(declared, digest, label, truncated)
    return label


def _label_from_headers(headers: Mapping[str, str]) -> tuple[DeliverableLabel, int | None]:
    """The label the ``X-Image-*`` headers state and the full unmet count a cut list states
    (``None`` when the list is whole), or a refusal when they are not exactly one valid label
    (missing, malformed or inconsistent headers are never guessed at)."""

    status = headers.get(HEADER_STATUS.lower())
    reasons = headers.get(HEADER_REASON_CODES.lower())
    unmet = headers.get(HEADER_UNMET_REQUIREMENTS.lower())
    truncated = headers.get(HEADER_UNMET_TRUNCATED.lower())
    if (
        status is None
        or reasons is None
        or SHA256_HEX.fullmatch(headers.get(HEADER_SHA256.lower(), "")) is None
    ):
        raise GenerationPipelineError("deliverable_label_invalid", 502)
    if (unmet is not None) != (status == LABEL_NOT_MET):
        raise GenerationPipelineError("deliverable_label_invalid", 502)
    if unmet is not None and len(unmet.encode("utf-8")) > MAX_HEADER_VALUE_BYTES:
        raise GenerationPipelineError("deliverable_label_invalid", 502)
    kept = tuple(unmet.split(",")) if unmet else ()
    full: int | None = None
    if truncated is not None:
        # A cut list says so in three places that must agree: the header with the full count,
        # a count above what the header carries, and the record's reason token.
        if (
            unmet is None
            or _TRUNCATED_COUNT.fullmatch(truncated) is None
            or not len(kept) < int(truncated) <= MAX_UNMET_REQUIREMENTS
            or REASON_UNMET_LIST_TRUNCATED not in (reasons.split(",") if reasons else ())
        ):
            raise GenerationPipelineError("deliverable_label_invalid", 502)
        full = int(truncated)
    try:
        label = DeliverableLabel(status, tuple(reasons.split(",")) if reasons else (), kept)
    except ValueError:
        raise GenerationPipelineError("deliverable_label_invalid", 502) from None
    return label, full


def _require_declared(
    declared: Mapping[str, Any],
    digest: str,
    label: DeliverableLabel,
    truncated: int | None = None,
) -> None:
    """The response must carry the digest and label the receipt's ``deliverable`` states.

    The unmet header must be exactly the whole-id prefix the server rule cuts from the record
    list (``header_unmet_ids``), with ``X-Image-Unmet-Truncated`` equal to the record's full
    count when the list was cut and absent when it was not."""

    if declared.get("sha256") != digest:
        raise GenerationPipelineError("deliverable_digest_mismatch", 502)
    try:
        recorded = DeliverableLabel.from_record(declared)
    except ValueError:
        raise GenerationPipelineError("deliverable_label_mismatch", 502) from None
    full = recorded.unmet_requirement_ids
    kept = header_unmet_ids(full)
    if (
        recorded.label != label.label
        or recorded.reason_codes != label.reason_codes
        or kept != label.unmet_requirement_ids
        or truncated != (len(full) if len(kept) < len(full) else None)
    ):
        raise GenerationPipelineError("deliverable_label_mismatch", 502)


def _checked(job_id: str) -> str:
    if not isinstance(job_id, str) or _JOB_ID.fullmatch(job_id) is None:
        raise GenerationPipelineError("generation_job_not_found", 404)
    return job_id


def _encode_submission(submission: GenerationSubmission) -> bytes:
    image = submission.input_image
    references = submission.user_references
    if image is not None and image.allow_cloud_comparison is not False:
        raise GenerationPipelineError("input_image_invalid", 400)
    return json.dumps(
        {
            "schema_version": CONTRACT,
            "prompt": submission.prompt,
            "enhanced_prompt": submission.enhanced_prompt,
            "n": submission.n,
            "generator_id": submission.generator_id,
            "seed": submission.seed,
            "allow_cloud": submission.allow_cloud,
            "aspect_ratio": submission.aspect_ratio,
            "size": submission.size,
            "text_check": submission.text_check,
            **(
                {}
                if submission.expected_text is None
                else {"expected_text": list(submission.expected_text)}
            ),
            **(
                {}
                if submission.edit_scope is None
                else {"edit_scope": {"kind": submission.edit_scope}}
            ),
            **(
                {}
                if submission.keep_unchanged is None
                else {"keep_unchanged": submission.keep_unchanged}
            ),
            "input_image": (
                None if image is None else {"sha256": image.sha256, "media_type": image.media_type}
            ),
            "user_references": (
                None if references is None else [item.document() for item in references]
            ),
            **(
                {}
                if submission.user_mask is None
                else {"user_mask": submission.user_mask.document()}
            ),
        },
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
    ).encode("utf-8")


def _encode_multipart(
    submission: GenerationSubmission, metadata: bytes, images: Sequence[bytes]
) -> tuple[bytes, str]:
    """The multipart submit body and its content type: the request JSON as part
    ``metadata``, then each declared image as ``input_image`` / ``user_reference-<i>`` with
    its declared media type (the server checks names, types and digests). A declared media type
    outside the listed ones is refused by the server's field code before it reaches a header."""

    declared: list[tuple[str, str]] = []
    if submission.input_image is not None:
        declared.append(("input_image", submission.input_image.media_type))
    for index, item in enumerate(submission.user_references or ()):
        declared.append((f"user_reference-{index}", item.media_type))
    if submission.user_mask is not None:
        if submission.user_mask.media_type != "image/png":
            raise GenerationPipelineError("user_mask_invalid", 400)
        declared.append(("mask", submission.user_mask.media_type))
    for name, media_type in declared:
        if type(media_type) is not str or media_type not in REQUEST_IMAGE_MEDIA_TYPES:
            code = "input_image_invalid" if name == "input_image" else "user_references_invalid"
            raise GenerationPipelineError(code, 400)
    if len(images) != len(declared) or any(type(data) is not bytes for data in images):
        raise GenerationPipelineError("request_image_parts_mismatch", 400)
    parts = [("metadata", "metadata.json", "application/json", metadata)]
    parts += [
        (name, name, media_type, data)
        for (name, media_type), data in zip(declared, images, strict=True)
    ]
    boundary = secrets.token_hex(24)
    while any(boundary.encode("ascii") in data for *_, data in parts):
        boundary = secrets.token_hex(24)
    body = bytearray()
    for name, filename, media_type, data in parts:
        body += (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{name}"; filename="{filename}"\r\n'
            f"Content-Type: {media_type}\r\n\r\n"
        ).encode("ascii")
        body += data + b"\r\n"
    body += f"--{boundary}--\r\n".encode("ascii")
    return bytes(body), f"multipart/form-data; boundary={boundary}"


async def _read_bounded(
    response: httpx.Response, limit: int, deadline: float, monotonic: Monotonic
) -> bytes:
    declared = response.headers.get("content-length")
    if declared is not None:
        try:
            length = int(declared)
        except ValueError:
            raise GenerationPipelineError("generation_reply_length_invalid", 502) from None
        if length < 0:
            raise GenerationPipelineError("generation_reply_length_invalid", 502)
        if length > limit:
            raise GenerationPipelineError("generation_reply_too_large", 502)
    body = bytearray()
    async for chunk in response.aiter_bytes():
        if monotonic() >= deadline:
            raise GenerationPipelineError("generation_deadline_exceeded", 504)
        if len(body) + len(chunk) > limit:
            raise GenerationPipelineError("generation_reply_too_large", 502)
        body.extend(chunk)
    return bytes(body)


async def _error_code(
    response: httpx.Response, deadline: float, monotonic: Monotonic
) -> str | None:
    """The server's fixed ``error`` code, read within the exchange's deadline; ``None`` when
    the body is missing, late, oversized or not the service's error document. Never body text."""

    try:
        data = await _read_bounded(response, _MAX_SMALL_BODY_BYTES, deadline, monotonic)
        payload = _json_object(data)
    except (GenerationPipelineError, httpx.HTTPError):
        return None
    code = payload.get("error")
    return code if isinstance(code, str) and _ERROR_CODE.fullmatch(code) else None


__all__ = [
    "CONTRACT",
    "GenerationHttpClientError",
    "GenerationHttpClientSettings",
    "GenerationRefusedError",
    "HttpGenerationService",
    "RemoteGenerationJob",
    "RemotePromptView",
    "ServiceIdentity",
    "bearer_authorization",
    "load_generation_http_client_settings",
    "loopback_endpoint",
    "parse_prompt_view",
    "parse_receipt",
    "parse_service_identity",
]
