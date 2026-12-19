"""Bounded OpenAI-compatible transport for an explicitly configured Qwen VLM."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import ipaddress
import json
import logging
import math
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator, Mapping, Sequence
from contextlib import (
    AbstractAsyncContextManager,
    AbstractContextManager,
    asynccontextmanager,
    contextmanager,
    suppress,
)
from dataclasses import dataclass, replace
from pathlib import Path, PureWindowsPath
from threading import Event
from typing import TYPE_CHECKING, Any, Final, Literal, Protocol, cast
from urllib.parse import urlsplit, urlunsplit

from pydantic import ValidationError

from image_correction.admitted_threads import OperationGroup
from image_correction.auto_reference_access import (
    AutomaticReferenceImage,
    ReferenceWireValue,
    is_release_refusal,
    refuse_direct_read,
    release_to_transport,
    release_to_transport_async,
)
from image_correction.client_dispatch import EndpointPool
from image_correction.endpoint_identity import vlm_identity_of
from image_correction.endpoint_settings import DispatchSettings
from image_correction.image_transfer import (
    IMAGE_TRANSFER_CODES,
    IMAGE_TRANSFER_UNFITTABLE,
    MAX_SOURCE_READ_BYTES,
    ImageTransferError,
    ImageTransferRecord,
    ImageTransferSettings,
    TransferredImage,
    fit_encoded_image,
    fit_total,
)
from image_correction.immutables import deep_thaw
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded
from image_correction.outbound_tls import (
    client_verify,
    require_https_for_bundle,
    resolve_ca_bundle,
)
from image_correction.paths import ProjectPathError, resolve_project_path, resolve_project_root
from image_correction.resources import run_non_abandonable_thread
from image_correction.sdk_dispatch import AsyncSdkDispatcher, SyncSdkDispatcher, build_sdk_pool
from image_correction.secrets import SecretLoader
from image_correction.vlm_evidence import (
    CompletionUsageRecord,
    VlmCompletionEvidenceSink,
    VlmEvidenceError,
)
from image_correction.vlm_prompts import (
    ImageManifestEntry,
    RenderedVlmPrompt,
    VlmPromptRenderer,
)
from image_correction.vlm_runtime import (
    VLM_STAGE_ROLES,
    RuntimeRequestFields,
    VlmRequestParameters,
    VlmRuntime,
    VlmRuntimeAdapter,
    VlmStageRole,
    runtime_adapter,
)
from image_correction.vlm_selection import (
    VERIFICATION_STAGE,
    role_call_identity,
    role_settings,
    validate_role_call_identity,
)
from image_correction.vlm_served_identity import served_text_matches
from image_correction.wait_limits import bounded_wait

if TYPE_CHECKING:
    from image_correction.config import ResolvedRuntimeSettings
    from image_correction.qwen_service import QwenServerSupervisor, QwenSupervisorPool


_LOGGER = logging.getLogger(__name__)
# Protocol-bound: the (vision.provider, vision.protocol) wire this transport implements.
VISION_WIRE = ("openai_compatible", "openai_chat_completions")
_OWNER_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,255}$")
_KNOWN_SCHEMA_LOCATION_PARTS = frozenset(
    {
        "schema_version",
        "stage",
        "requirements",
        "entities",
        "knowledge_decisions",
        "regions",
        "edits",
        "retrieval_requests",
        "recommendation",
        "open_questions",
        "coverage_notes",
        "id",
        "kind",
        "text",
        "source",
        "depends_on",
        "status",
        "evidence",
        "observation_type",
        "ref",
        "span",
        "description",
        "visibility",
        "box_xyxy_norm",
        "record_id",
        "applicability",
        "reason",
        "target_entity_ids",
        "sam_text",
        "selection",
        "selector_box_xyxy_norm",
        "parent_region_id",
        "purpose",
        "requirement_ids",
        "operation",
        "region_ids",
        "reference_ids",
        "change_instruction",
        "preserve_content",
        "query",
    }
)


# Protocol-bound: the closed vocabulary of ``QwenClientError.code`` this module raises. It is the
# one export consumers read (the prompt enhancer records a code from it and never copies it);
# ``tests/unit/test_client_failure_codes.py`` binds it to the raise sites of this file. A refused
# image fit passes its ``image_transfer`` code through, so those codes are members too. The cloud
# audit and concept clients raise ``QwenClientError`` with their own codes and are not members.
QWEN_CLIENT_FAILURE_CODES: Final = frozenset(
    {
        "deadline_exceeded",
        "evidence_write_failed",
        "image_budget_exceeded",
        "image_hash_mismatch",
        "image_manifest_mismatch",
        "image_read_failed",
        "invalid_completion",
        "invalid_image_path",
        "invalid_json_structure",
        "invalid_repair_response",
        "model_mismatch",
        "repair_prompt_failed",
        "repair_validation_failed",
        "request_budget_mismatch",
        "response_schema_required",
        "response_too_large",
        "response_validation_failed",
        "runtime_response_mismatch",
        "service_unavailable",
        "truncated_response",
        "unexpected_reasoning_output",
        "unrepairable_response",
        "unsupported_finish_state",
        "unsupported_image",
    }
    | IMAGE_TRANSFER_CODES
)


class QwenClientError(RuntimeError):
    """A fixed, redacted transport or response failure."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        retryable: bool = False,
        raw_responses: Sequence[Any] = (),
        validation: Any = None,
        extra_calls_attempted: int = 0,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.retryable = retryable
        self.extra_calls_attempted = extra_calls_attempted
        self._raw_responses = tuple(raw_responses)
        # Decision 555: the fixed-label diagnosis (``AuditReplyClassification``) of a reply the
        # validator refused; None for a failure that is not about the reply's content.
        self.validation = validation

    @property
    def raw_responses(self) -> tuple[Any, ...]:
        """Return private responses so the owning run can persist failures."""

        return self._raw_responses


class JsonStructureError(QwenClientError):
    """A response structure error eligible for one bounded repair attempt."""

    def __init__(self, code: str = "invalid_json_structure") -> None:
        super().__init__(code, "Qwen returned invalid JSON structure.")


class CompletionTransport(Protocol):
    """Injectable seam implemented by the official OpenAI client in production."""

    def create_completion(
        self,
        *,
        messages: Sequence[Mapping[str, Any]],
        model: str,
        timeout_seconds: float,
        max_output_tokens: int,
        response_schema: Mapping[str, Any] | None,
    ) -> Any: ...

    def close(self) -> None: ...


class AsyncCompletionTransport(Protocol):
    """Cancellation-aware transport seam for planner-owned Qwen calls."""

    async def create_completion(
        self,
        *,
        messages: Sequence[Mapping[str, Any]],
        model: str,
        timeout_seconds: float,
        max_output_tokens: int,
        response_schema: Mapping[str, Any] | None,
    ) -> Any: ...

    async def close(self) -> None: ...


class CredentialProvider(Protocol):
    """Return an opaque API key only for direct handoff to the SDK."""

    def __call__(self) -> str: ...


@dataclass(frozen=True, slots=True, repr=False)
class ProjectSecretCredentialProvider:
    """Load one project-local secret only when the SDK requests a credential."""

    loader: SecretLoader
    configured_path: str | Path
    resolved_context: ResolvedRuntimeSettings | None = None

    def __call__(self) -> str:
        if self.resolved_context is not None:
            from image_correction.config import project_service_secret_loader

            return (
                project_service_secret_loader(self.resolved_context)
                .load(self.configured_path)
                .value
            )
        return self.loader.load(self.configured_path).value

    def __repr__(self) -> str:
        return "ProjectSecretCredentialProvider(<redacted>)"


@dataclass(frozen=True, slots=True)
class QwenClientConfig:
    """Finite request and payload bounds for one explicit endpoint and stage."""

    base_url: str
    expected_model: str
    structured_output: Literal["json_schema", "json_object"]
    runtime: VlmRuntime
    stage_role: VlmStageRole
    request: VlmRequestParameters
    timeout_seconds: float
    max_response_bytes: int
    max_image_bytes: int
    max_total_image_bytes: int
    # The bound every wire image is fitted to (run 439); the profile's ``vision.image_transfer``.
    image_transfer: ImageTransferSettings
    transport_retries: int
    allow_remote_endpoint: bool
    # Resolved, preflighted CA bundle (``vision.tls_ca_bundle_file``); None keeps the
    # default trust store.
    tls_ca_bundle: Path | None = None
    call_identity_json: str | None = None
    # The profile's ``vision.endpoints`` and ``vision.dispatch``; empty/None is the single
    # endpoint ``base_url`` with the SDK's own retries and no dispatch.
    endpoints: tuple[str, ...] = ()
    dispatch: DispatchSettings | None = None

    def __post_init__(self) -> None:
        normalized = validate_base_url(
            self.base_url,
            allow_remote_endpoint=self.allow_remote_endpoint,
        )
        require_https_for_bundle(self.tls_ca_bundle, normalized, "Qwen")
        object.__setattr__(self, "base_url", normalized)
        if (self.dispatch is None) != (not self.endpoints):
            raise ValueError("endpoints and dispatch must be set together")
        if self.endpoints:
            urls = tuple(
                validate_base_url(url, allow_remote_endpoint=self.allow_remote_endpoint)
                for url in self.endpoints
            )
            for url in urls:
                require_https_for_bundle(self.tls_ca_bundle, url, "Qwen")
            if urls[0] != normalized:
                raise ValueError("base_url must be the first configured endpoint")
            object.__setattr__(self, "endpoints", urls)
        if self.call_identity_json is not None:
            validate_role_call_identity(
                loads_bounded(self.call_identity_json, max_depth=MAX_STORED_JSON_DEPTH),
                model=self.expected_model,
                runtime=self.runtime,
            )

        if not self.expected_model or len(self.expected_model) > 256:
            raise ValueError("expected_model must be an explicit bounded model identifier")
        if any(character in self.expected_model for character in "\r\n\x00"):
            raise ValueError("expected_model contains an invalid character")
        if type(self.structured_output) is not str or self.structured_output not in {
            "json_schema",
            "json_object",
        }:
            raise ValueError("structured_output must be json_schema or json_object")
        if (
            isinstance(self.timeout_seconds, bool)
            or not isinstance(self.timeout_seconds, (int, float))
            or not math.isfinite(self.timeout_seconds)
            or self.timeout_seconds <= 0
        ):
            raise ValueError("timeout_seconds must be finite and positive")
        if not isinstance(self.request, VlmRequestParameters):
            raise ValueError("request must be validated VLM request parameters")
        if self.stage_role not in VLM_STAGE_ROLES:
            raise ValueError("stage_role is not a supported VLM stage")
        # Refuses an unknown runtime and any setting the runtime does not document.
        runtime_adapter(self.runtime).validate(self.request)
        integer_floors = {
            "max_response_bytes": self.max_response_bytes,
            "max_image_bytes": self.max_image_bytes,
            "max_total_image_bytes": self.max_total_image_bytes,
        }
        for name, value in integer_floors.items():
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"{name} must be a positive integer")
        if self.max_total_image_bytes < self.max_image_bytes:
            raise ValueError("total image budget cannot be smaller than the per-image budget")
        # The profile's ``vision.transport_retries``: the SDK's ``max_retries`` (decision 369).
        if type(self.transport_retries) is not int or self.transport_retries < 0:
            raise ValueError("transport_retries must be a non-negative integer")
        if not isinstance(self.allow_remote_endpoint, bool):
            raise ValueError("allow_remote_endpoint must be a boolean")

    @property
    def max_output_tokens(self) -> int:
        """Return this stage's completion budget, which includes reasoning tokens."""

        return self.request.max_output_tokens

    @property
    def adapter(self) -> VlmRuntimeAdapter:
        return runtime_adapter(self.runtime)

    def request_fields(self) -> RuntimeRequestFields:
        """Return this stage's exact documented request fields for the runtime."""

        return self.adapter.request_fields(self.request)


_SCHEMA_REPAIR_ENVELOPE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "repair_status": {"enum": ["repaired", "unrepairable"]},
        "repaired": {
            "anyOf": [
                {"type": "object", "additionalProperties": True},
                {"type": "null"},
            ]
        },
        "reason": {"type": "string", "minLength": 1, "maxLength": 512},
    },
    "required": ["repair_status", "repaired", "reason"],
    "additionalProperties": False,
}


def _configured_response_format(
    config: QwenClientConfig, response_schema: Mapping[str, Any] | None
) -> dict[str, Any]:
    if config.structured_output == "json_object":
        return {"type": "json_object"}
    if response_schema is None:
        raise QwenClientError(
            "response_schema_required", "Configured JSON-schema mode requires a response schema."
        )
    return {
        "type": "json_schema",
        "json_schema": {
            "name": "validated_response",
            "strict": True,
            "schema": dict(response_schema),
        },
    }


def _stage_request_fields(config: QwenClientConfig, max_output_tokens: int) -> RuntimeRequestFields:
    """Return the configured stage fields; a mismatched budget is a caller defect."""

    if max_output_tokens != config.request.max_output_tokens:
        raise QwenClientError(
            "request_budget_mismatch", "Qwen request budget differs from its stage settings."
        )
    return config.request_fields()


@dataclass(frozen=True, slots=True)
class LocalImageAttachment:
    """One validated registry image and its project-local canonical file."""

    manifest: ImageManifestEntry
    path: str | Path


@dataclass(frozen=True, slots=True, repr=False, init=False)
class InlineImageAttachment:
    """Reviewed in-memory image bytes for consumers that already own validated pixels."""

    label: str
    image_id: str
    sha256: str
    media_type: str
    width: int
    height: int
    content: bytes | AutomaticReferenceImage

    def __init__(
        self,
        label: str,
        image_id: str,
        sha256: str,
        media_type: str,
        width: int,
        height: int,
        data: bytes | AutomaticReferenceImage,
    ) -> None:
        object.__setattr__(self, "label", label)
        object.__setattr__(self, "image_id", image_id)
        object.__setattr__(self, "sha256", sha256)
        object.__setattr__(self, "media_type", media_type)
        object.__setattr__(self, "width", width)
        object.__setattr__(self, "height", height)
        object.__setattr__(self, "content", data)
        self.__post_init__()

    @property
    def data(self) -> bytes:
        if isinstance(self.content, AutomaticReferenceImage):
            refuse_direct_read()
        return self.content

    @property
    def byte_count(self) -> int:
        if isinstance(self.content, AutomaticReferenceImage):
            return self.content.descriptor.byte_count
        return len(self.content)

    def __post_init__(self) -> None:
        if (
            not isinstance(self.label, str)
            or not 1 <= len(self.label) <= 256
            or any(character in self.label for character in "\r\n\x00")
            or not isinstance(self.image_id, str)
            or not _OWNER_ID_PATTERN.fullmatch(self.image_id)
            or self.media_type not in {"image/png", "image/jpeg", "image/webp"}
            or type(self.width) is not int
            or type(self.height) is not int
            or self.width < 1
            or self.height < 1
        ):
            raise ValueError("inline Qwen image attachment is invalid")
        if isinstance(self.content, AutomaticReferenceImage):
            # A carrier is validated against its descriptor only; the release gate
            # verifies the bytes against that same descriptor before any transport.
            descriptor = self.content.descriptor
            if (
                descriptor.sha256 != self.sha256
                or descriptor.media_type.value != self.media_type
                or (descriptor.size.width, descriptor.size.height) != (self.width, self.height)
            ):
                raise ValueError("inline Qwen image attachment is invalid")
            return
        if (
            not isinstance(self.content, bytes)
            or not self.content
            or hashlib.sha256(self.content).hexdigest() != self.sha256
            or _detect_image_media_type(self.content) != self.media_type
        ):
            raise ValueError("inline Qwen image attachment is invalid")

    def __repr__(self) -> str:
        return (
            "InlineImageAttachment("
            f"label={self.label!r}, image_id={self.image_id!r}, sha256={self.sha256!r}, "
            f"media_type={self.media_type!r}, width={self.width}, height={self.height}, "
            "data=<redacted>)"
        )


@dataclass(frozen=True, slots=True)
class OwnedRawResponse:
    """Private raw completion content retained by the owning run."""

    owner_run_id: str
    stage: str
    content: str
    sha256: str
    utf8_bytes: int
    response_id: str | None
    model: str
    finish_reason: str
    # Token counts and reasoning hashes only; reasoning text never enters this object.
    usage: CompletionUsageRecord | None = None
    # True only under ``on_write_failure: warn_and_continue`` when the evidence record
    # could not be written; the completion itself was kept.
    evidence_write_failed: bool = False
    # Qualified application identity; model remains the observed wire alias.
    # None retains low-level/legacy response semantics, never inferred from an alias.
    model_identity: str | None = None
    # One closed record per image sent (original and transfer size and sha256); empty when
    # the call carried no fitted image.
    image_transfers: tuple[Mapping[str, Any], ...] = ()
    # Decision 555: set only by a cloud audit adapter (Claude, Gemini); the receipt binds them.
    # ``request_sha256`` digests the provider-neutral request (prompt, schema, image identities),
    # ``call_id_sha256`` the ledger call id, ``prompt_revision`` the prompt identity.
    provider_id: str | None = None
    request_sha256: str | None = None
    call_id_sha256: str | None = None
    prompt_revision: str | None = None
    identity_verified: bool | None = None

    def __repr__(self) -> str:
        return (
            "OwnedRawResponse(owner_run_id=<redacted>, stage="
            f"{self.stage!r}, content=<redacted>, sha256={self.sha256!r}, "
            f"utf8_bytes={self.utf8_bytes}, response_id=<redacted>, "
            "model=<redacted>, finish_reason=<redacted>)"
        )


@dataclass(frozen=True, slots=True)
class QwenValidatedResult[T]:
    """Validated application data plus private raw-response ownership evidence."""

    value: T
    raw_responses: tuple[OwnedRawResponse, ...]
    repaired: bool


class _OfficialOpenAITransport:
    def __init__(
        self,
        config: QwenClientConfig,
        credential_provider: CredentialProvider | None,
    ) -> None:
        from openai import DefaultHttpxClient, OpenAI

        if _is_remote_base_url(config.base_url) and credential_provider is None:
            raise ValueError("remote Qwen endpoint requires an opaque credential provider")
        # llama.cpp intentionally exposes an OpenAI-shaped extension boundary whose
        # accepted multimodal mappings are wider than the hosted SDK's static union.
        self._config = config
        self._client: Any = OpenAI(
            api_key=credential_provider or (lambda: "local-service-no-credential"),
            base_url=config.base_url,
            timeout=bounded_wait(config.timeout_seconds),
            max_retries=config.transport_retries,
            http_client=DefaultHttpxClient(
                follow_redirects=False,
                trust_env=False,
                verify=client_verify(config.tls_ca_bundle),
            ),
        )

    def create_completion(
        self,
        *,
        messages: Sequence[Mapping[str, Any]],
        model: str,
        timeout_seconds: float,
        max_output_tokens: int,
        response_schema: Mapping[str, Any] | None,
    ) -> Any:
        response_format = _configured_response_format(self._config, response_schema)
        fields = _stage_request_fields(self._config, max_output_tokens)
        return self._client.chat.completions.create(
            messages=messages,
            model=model,
            timeout=bounded_wait(timeout_seconds),
            n=1,
            stream=False,
            response_format=response_format,
            **fields.sdk_arguments,
            extra_body=dict(fields.extra_body),
        )

    def close(self) -> None:
        self._client.close()


class _OfficialAsyncOpenAITransport:
    """Official async SDK transport whose in-flight HTTP request is cancellable."""

    def __init__(
        self,
        config: QwenClientConfig,
        credential_provider: CredentialProvider | None,
    ) -> None:
        from openai import AsyncOpenAI, DefaultAsyncHttpxClient

        if _is_remote_base_url(config.base_url) and credential_provider is None:
            raise ValueError("remote Qwen endpoint requires an opaque credential provider")

        async def api_key() -> str:
            if credential_provider is None:
                return "local-service-no-credential"
            return credential_provider()

        # llama.cpp intentionally exposes an OpenAI-shaped extension boundary whose
        # accepted multimodal mappings are wider than the hosted SDK's static union.
        self._config = config
        self._client: Any = AsyncOpenAI(
            api_key=api_key,
            base_url=config.base_url,
            timeout=bounded_wait(config.timeout_seconds),
            max_retries=config.transport_retries,
            http_client=DefaultAsyncHttpxClient(
                follow_redirects=False,
                trust_env=False,
                verify=client_verify(config.tls_ca_bundle),
            ),
        )

    async def create_completion(
        self,
        *,
        messages: Sequence[Mapping[str, Any]],
        model: str,
        timeout_seconds: float,
        max_output_tokens: int,
        response_schema: Mapping[str, Any] | None,
    ) -> Any:
        from openai import APITimeoutError

        response_format = _configured_response_format(self._config, response_schema)
        fields = _stage_request_fields(self._config, max_output_tokens)
        try:
            return await self._client.chat.completions.create(
                messages=messages,
                model=model,
                timeout=bounded_wait(timeout_seconds),
                n=1,
                stream=False,
                response_format=response_format,
                **fields.sdk_arguments,
                extra_body=dict(fields.extra_body),
            )
        except APITimeoutError as error:
            raise TimeoutError from error

    async def close(self) -> None:
        await self._client.close()


def _endpoint_config(config: QwenClientConfig, url: str) -> QwenClientConfig:
    return replace(config, base_url=url, endpoints=(), dispatch=None)


def _probe_headers(credential_provider: CredentialProvider | None) -> Callable[[], dict[str, str]]:
    def headers() -> dict[str, str]:
        result = {"Accept": "application/json", "Accept-Encoding": "identity"}
        if credential_provider is not None:
            result["Authorization"] = f"Bearer {credential_provider()}"
        return result

    return headers


def _qwen_pool(config: QwenClientConfig, clock: Callable[[], float]) -> EndpointPool:
    assert config.dispatch is not None
    return build_sdk_pool(
        config.endpoints or (config.base_url,),
        config.dispatch,
        vlm_identity_of,
        clock,
        service="qwen-vlm-gateway",
    )


class _DispatchingTransport:
    """Chooses an endpoint per completion; the SDK clients below it never see each other.

    The VLM chat call is pure compute (sampled, so not ``idempotent`` unless the profile says
    so): it moves to another endpoint after a refusal before start, and after a lost reply
    only when the profile marks it idempotent.
    """

    def __init__(
        self,
        config: QwenClientConfig,
        credential_provider: CredentialProvider | None,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        pool = _qwen_pool(config, clock)
        self._inner = {
            url: _OfficialOpenAITransport(_endpoint_config(config, url), credential_provider)
            for url in pool.urls
        }
        self._dispatcher = SyncSdkDispatcher(
            pool,
            ca_bundle=config.tls_ca_bundle,
            auth_headers=_probe_headers(credential_provider),
            clock=clock,
            sleep=sleep,
        )

    def create_completion(
        self,
        *,
        messages: Sequence[Mapping[str, Any]],
        model: str,
        timeout_seconds: float,
        max_output_tokens: int,
        response_schema: Mapping[str, Any] | None,
    ) -> Any:
        return self._dispatcher.call(
            lambda url, remaining: self._inner[url].create_completion(
                messages=messages,
                model=model,
                timeout_seconds=remaining,
                max_output_tokens=max_output_tokens,
                response_schema=response_schema,
            ),
            timeout_seconds,
        )

    def close(self) -> None:
        for transport in self._inner.values():
            transport.close()
        self._dispatcher.close()


class _AsyncDispatchingTransport:
    """The cancellable counterpart of :class:`_DispatchingTransport`."""

    def __init__(
        self,
        config: QwenClientConfig,
        credential_provider: CredentialProvider | None,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        pool = _qwen_pool(config, clock)
        self._inner = {
            url: _OfficialAsyncOpenAITransport(_endpoint_config(config, url), credential_provider)
            for url in pool.urls
        }
        self._dispatcher = AsyncSdkDispatcher(
            pool,
            ca_bundle=config.tls_ca_bundle,
            auth_headers=_probe_headers(credential_provider),
            clock=clock,
            sleep=sleep,
        )

    async def create_completion(
        self,
        *,
        messages: Sequence[Mapping[str, Any]],
        model: str,
        timeout_seconds: float,
        max_output_tokens: int,
        response_schema: Mapping[str, Any] | None,
    ) -> Any:
        return await self._dispatcher.call(
            lambda url, remaining: self._inner[url].create_completion(
                messages=messages,
                model=model,
                timeout_seconds=remaining,
                max_output_tokens=max_output_tokens,
                response_schema=response_schema,
            ),
            timeout_seconds,
        )

    async def close(self) -> None:
        for transport in self._inner.values():
            await transport.close()
        await self._dispatcher.close()


class QwenClient:
    """Send deterministic multimodal prompts to one explicitly bound Qwen model."""

    def __init__(
        self,
        *,
        project_root: str | Path,
        config: QwenClientConfig,
        transport: CompletionTransport | None = None,
        credential_provider: CredentialProvider | None = None,
        evidence_sink: VlmCompletionEvidenceSink | None = None,
    ) -> None:
        self._root = resolve_project_root(project_root)
        self._config = config
        self._evidence_sink = evidence_sink
        self._transport: CompletionTransport = transport or (
            _DispatchingTransport(config, credential_provider)
            if config.dispatch is not None
            else _OfficialOpenAITransport(config, credential_provider)
        )
        self._operations = OperationGroup()

    def close(self) -> None:
        # Revoke release admission for every in-flight completion before closing.
        self._operations.begin_close()
        self._transport.close()

    def __enter__(self) -> QwenClient:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def request_validated[T](
        self,
        *,
        prompt: RenderedVlmPrompt,
        images: Sequence[LocalImageAttachment],
        owner_run_id: str,
        validator: Callable[[Mapping[str, Any]], T],
        repair_renderer: VlmPromptRenderer | None = None,
        expected_schema: Mapping[str, Any] | None = None,
        extra_call_budget: int = 0,
        timeout_seconds: float | None = None,
    ) -> QwenValidatedResult[T]:
        """Run a stage and optionally spend one shared call on structural repair.

        ``timeout_seconds`` caps each call of this stage, including its repair, below
        the client timeout; it can never extend the configured client timeout.
        """

        if not isinstance(owner_run_id, str) or not _OWNER_ID_PATTERN.fullmatch(owner_run_id):
            raise ValueError("owner_run_id must be a bounded non-empty identifier")
        if isinstance(extra_call_budget, bool) or not isinstance(extra_call_budget, int):
            raise ValueError("extra_call_budget must be an integer")
        if extra_call_budget < 0:
            raise ValueError("extra_call_budget cannot be negative")
        call_timeout = self._config.timeout_seconds
        if timeout_seconds is not None:
            if (
                isinstance(timeout_seconds, bool)
                or not isinstance(timeout_seconds, (int, float))
                or not math.isfinite(timeout_seconds)
                or timeout_seconds <= 0
            ):
                raise ValueError("timeout_seconds must be finite and positive")
            call_timeout = min(float(timeout_seconds), call_timeout)
        raw = self._request(
            prompt=prompt,
            images=images,
            owner_run_id=owner_run_id,
            response_schema=expected_schema,
            timeout_seconds=call_timeout,
        )
        try:
            value = validator(
                parse_single_json_object(raw.content, self._config.max_response_bytes)
            )
        except Exception as error:
            if not _is_repairable_structure_error(error):
                if isinstance(error, QwenClientError):
                    raise QwenClientError(
                        error.code,
                        str(error),
                        retryable=error.retryable,
                        raw_responses=(raw,),
                        validation=_classify_reply_failure(error),
                    ) from error
                diagnosis = _classify_reply_failure(error)
                raise QwenClientError(
                    "response_validation_failed",
                    _validation_message("Qwen response validation failed", diagnosis),
                    raw_responses=(raw,),
                    validation=diagnosis,
                ) from error
            if extra_call_budget < 1 or repair_renderer is None or expected_schema is None:
                diagnosis = _classify_reply_failure(error)
                raise QwenClientError(
                    "response_validation_failed",
                    _validation_message("Qwen response validation failed", diagnosis),
                    raw_responses=(raw,),
                    validation=diagnosis,
                ) from error
            try:
                repair_prompt = repair_renderer.render_schema_repair(
                    stage_name=prompt.stage,
                    expected_schema=expected_schema,
                    validation_errors=_redacted_validation_errors(error),
                    previous_output=raw.content,
                )
            except Exception as render_error:
                raise QwenClientError(
                    "repair_prompt_failed",
                    "Qwen structural repair prompt could not be rendered.",
                    raw_responses=(raw,),
                ) from render_error
            try:
                repaired_raw = self._request(
                    prompt=repair_prompt,
                    images=(),
                    owner_run_id=owner_run_id,
                    response_schema=_SCHEMA_REPAIR_ENVELOPE_SCHEMA,
                    timeout_seconds=call_timeout,
                )
            except QwenClientError as repair_request_error:
                raise QwenClientError(
                    repair_request_error.code,
                    str(repair_request_error),
                    retryable=repair_request_error.retryable,
                    raw_responses=(raw, *repair_request_error.raw_responses),
                    extra_calls_attempted=1,
                ) from repair_request_error
            try:
                envelope = parse_single_json_object(
                    repaired_raw.content, self._config.max_response_bytes
                )
                repaired = _parse_repair_envelope(envelope)
                value = validator(repaired)
            except Exception as repair_error:
                diagnosis = _classify_reply_failure(repair_error)
                raise QwenClientError(
                    "repair_validation_failed",
                    _validation_message("Qwen structural repair did not validate", diagnosis),
                    raw_responses=(raw, repaired_raw),
                    validation=diagnosis,
                ) from repair_error
            return QwenValidatedResult(
                value=value,
                raw_responses=(raw, repaired_raw),
                repaired=True,
            )
        return QwenValidatedResult(value=value, raw_responses=(raw,), repaired=False)

    def request_inline_completion(
        self,
        *,
        system_text: str,
        user_text: str,
        images: Sequence[InlineImageAttachment],
        owner_run_id: str,
        stage: str,
        response_schema: Mapping[str, Any],
        timeout_seconds: float | None = None,
    ) -> OwnedRawResponse:
        """Run one no-retry completion over reviewed inline bytes in exact supplied order."""

        # One admission covers the completion; close() revokes it before draining.
        with self._operations.operation():
            return self._admitted_inline_completion(
                system_text=system_text,
                user_text=user_text,
                images=images,
                owner_run_id=owner_run_id,
                stage=stage,
                response_schema=response_schema,
                timeout_seconds=timeout_seconds,
            )

    def _admitted_inline_completion(
        self,
        *,
        system_text: str,
        user_text: str,
        images: Sequence[InlineImageAttachment],
        owner_run_id: str,
        stage: str,
        response_schema: Mapping[str, Any],
        timeout_seconds: float | None = None,
    ) -> OwnedRawResponse:
        if timeout_seconds is not None and (
            isinstance(timeout_seconds, bool)
            or not isinstance(timeout_seconds, (int, float))
            or not math.isfinite(timeout_seconds)
            or timeout_seconds <= 0
        ):
            raise ValueError("inline completion timeout must be finite and positive")
        timeout = (
            self._config.timeout_seconds
            if timeout_seconds is None
            else min(self._config.timeout_seconds, timeout_seconds)
        )
        if not isinstance(owner_run_id, str) or not _OWNER_ID_PATTERN.fullmatch(owner_run_id):
            raise ValueError("owner_run_id must be a bounded non-empty identifier")
        if (
            not isinstance(stage, str)
            or not _OWNER_ID_PATTERN.fullmatch(stage)
            or not isinstance(system_text, str)
            or not system_text.strip()
            or not isinstance(user_text, str)
            or not user_text.strip()
        ):
            raise ValueError("inline Qwen prompt identity is invalid")
        # The image count is bounded by ``max_total_image_bytes`` and by the service profile's
        # ``max_images_per_request`` (checked by the gateway), not by a source constant.
        attachments = tuple(images)
        image_ids = [item.image_id for item in attachments]
        if len(image_ids) != len(set(image_ids)):
            raise QwenClientError(
                "image_manifest_mismatch", "Inline image identities are duplicated."
            )
        transfers: list[Mapping[str, Any]] = []
        messages = self._inline_messages(system_text, user_text, attachments, transfers)
        try:
            response = release_to_transport(
                messages,
                lambda wire_messages: self._transport.create_completion(
                    messages=wire_messages,
                    model=self._config.expected_model,
                    timeout_seconds=timeout,
                    max_output_tokens=self._config.max_output_tokens,
                    response_schema=deep_thaw(response_schema),
                ),
            )
        except (TimeoutError, CancelledError) as error:
            raise QwenClientError(
                "deadline_exceeded", "Qwen endpoint request timed out."
            ) from error
        except QwenClientError:
            raise
        except Exception as error:
            if is_release_refusal(error):
                raise
            raise QwenClientError("service_unavailable", "Qwen endpoint is unavailable.") from error
        return replace(
            self._normalize_response(response, owner_run_id=owner_run_id, stage=stage),
            image_transfers=tuple(transfers),
        )

    def _request(
        self,
        *,
        prompt: RenderedVlmPrompt,
        images: Sequence[LocalImageAttachment],
        owner_run_id: str,
        response_schema: Mapping[str, Any] | None,
        timeout_seconds: float,
    ) -> OwnedRawResponse:
        transfers: list[Mapping[str, Any]] = []
        messages = self._messages(prompt, images, transfers)
        try:
            response = self._transport.create_completion(
                messages=messages,
                model=self._config.expected_model,
                timeout_seconds=timeout_seconds,
                max_output_tokens=self._config.max_output_tokens,
                response_schema=response_schema,
            )
        except (TimeoutError, CancelledError) as error:
            raise QwenClientError(
                "deadline_exceeded", "Qwen endpoint request timed out."
            ) from error
        except QwenClientError:
            raise
        except Exception as error:
            raise QwenClientError("service_unavailable", "Qwen endpoint is unavailable.") from error
        return replace(
            self._normalize_response(response, owner_run_id=owner_run_id, stage=prompt.stage),
            image_transfers=tuple(transfers),
        )

    def _messages(
        self,
        prompt: RenderedVlmPrompt,
        images: Sequence[LocalImageAttachment],
        transfers: list[Mapping[str, Any]],
    ) -> list[dict[str, Any]]:
        attachments = tuple(images)
        expected = prompt.images
        if tuple(item.manifest for item in attachments) != expected:
            raise QwenClientError(
                "image_manifest_mismatch", "Image attachments do not match the rendered manifest."
            )
        content: list[dict[str, Any]] = []
        sources = [self._read_image(attachment) for attachment in attachments]
        # The budgets bound what goes on the wire: the set is fitted, then checked, never refused
        # for the size of its originals.
        sent_set = _fit_wire_set(self._config, sources)
        for attachment, sent in zip(attachments, sent_set, strict=True):
            transfers.append(sent.record.as_dict() | {"image_id": attachment.manifest.image_id})
            encoded = base64.b64encode(sent.data).decode("ascii")
            content.append({"type": "text", "text": f"IMAGE_LABEL: {attachment.manifest.label}"})
            content.append(
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:{sent.media_type};base64,{encoded}"},
                }
            )
        content.append({"type": "text", "text": prompt.user_text})
        return [
            {"role": "system", "content": prompt.system_text},
            {"role": "user", "content": content},
        ]

    def _inline_messages(
        self,
        system_text: str,
        user_text: str,
        images: tuple[InlineImageAttachment, ...],
        transfers: list[Mapping[str, Any]],
    ) -> list[dict[str, Any]]:
        return _build_inline_messages(self._config, system_text, user_text, images, transfers)

    def _read_image(self, attachment: LocalImageAttachment) -> tuple[bytes, str]:
        windows_path = PureWindowsPath(str(attachment.path))
        root_windows_path = PureWindowsPath(str(self._root))
        if windows_path.drive and not root_windows_path.drive:
            raise QwenClientError(
                "invalid_image_path", "Image path is outside the authorized project run area."
            )
        try:
            path = resolve_project_path(
                self._root,
                attachment.path,
                approved_directories={"runs"},
                require_exists=True,
            )
        except ProjectPathError as error:
            raise QwenClientError(
                "invalid_image_path", "Image path is outside the authorized project run area."
            ) from error
        try:
            size = path.stat().st_size
            # Memory guard of a file read; the transfer bound applies to the fitted bytes.
            if size <= 0 or size > MAX_SOURCE_READ_BYTES:
                raise QwenClientError("image_budget_exceeded", "Image payload exceeds its budget.")
            data = path.read_bytes()
        except QwenClientError:
            raise
        except OSError as error:
            raise QwenClientError(
                "image_read_failed", "Image payload could not be read."
            ) from error
        if len(data) != size:
            raise QwenClientError("image_read_failed", "Image payload changed while being read.")
        if hashlib.sha256(data).hexdigest() != attachment.manifest.sha256:
            raise QwenClientError("image_hash_mismatch", "Image payload hash does not match.")
        return data, _detect_image_media_type(data)

    def _normalize_response(
        self, response: Any, *, owner_run_id: str, stage: str
    ) -> OwnedRawResponse:
        return _normalize_completion_response(
            self._config,
            response,
            owner_run_id=owner_run_id,
            stage=stage,
            evidence_sink=self._evidence_sink,
        )


class AsyncQwenClient:
    """Async inline Qwen client used where caller cancellation is authoritative."""

    def __init__(
        self,
        *,
        project_root: str | Path,
        config: QwenClientConfig,
        transport: AsyncCompletionTransport | None = None,
        credential_provider: CredentialProvider | None = None,
        evidence_sink: VlmCompletionEvidenceSink | None = None,
    ) -> None:
        self._root = resolve_project_root(project_root)
        self._config = config
        self._evidence_sink = evidence_sink
        self._async_transport: AsyncCompletionTransport = transport or (
            _AsyncDispatchingTransport(config, credential_provider)
            if config.dispatch is not None
            else _OfficialAsyncOpenAITransport(config, credential_provider)
        )
        self._operations = OperationGroup()

    async def close(self) -> None:
        # Revoke release admission for every in-flight completion before closing.
        self._operations.begin_close()
        await self._async_transport.close()

    async def __aenter__(self) -> AsyncQwenClient:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.close()

    async def request_inline_completion(
        self,
        *,
        system_text: str,
        user_text: str,
        images: Sequence[InlineImageAttachment],
        owner_run_id: str,
        stage: str,
        response_schema: Mapping[str, Any],
        timeout_seconds: float,
        max_output_tokens: int | None = None,
    ) -> OwnedRawResponse:
        """Run one cancellable no-retry completion with an explicit remaining budget.

        ``max_output_tokens`` (decision 755, D4) lowers this call's completion bound below the
        stage budget (the rewrite bound); ``None`` keeps the stage budget. The evidence record
        carries the bound actually sent.
        """

        # One admission covers the completion; cancellation or close() revokes it.
        with self._operations.operation():
            return await self._admitted_inline_completion(
                system_text=system_text,
                user_text=user_text,
                images=images,
                owner_run_id=owner_run_id,
                stage=stage,
                response_schema=response_schema,
                timeout_seconds=timeout_seconds,
                max_output_tokens=max_output_tokens,
            )

    async def _admitted_inline_completion(
        self,
        *,
        system_text: str,
        user_text: str,
        images: Sequence[InlineImageAttachment],
        owner_run_id: str,
        stage: str,
        response_schema: Mapping[str, Any],
        timeout_seconds: float,
        max_output_tokens: int | None = None,
    ) -> OwnedRawResponse:
        config = self._config
        if max_output_tokens is not None:
            if (
                type(max_output_tokens) is not int
                or not 1 <= max_output_tokens <= config.max_output_tokens
            ):
                raise ValueError("a call bound must be a positive integer within the stage budget")
            config = replace(
                config, request=replace(config.request, max_output_tokens=max_output_tokens)
            )
        if not isinstance(owner_run_id, str) or not _OWNER_ID_PATTERN.fullmatch(owner_run_id):
            raise ValueError("owner_run_id must be a bounded non-empty identifier")
        if (
            not isinstance(stage, str)
            or not _OWNER_ID_PATTERN.fullmatch(stage)
            or not isinstance(system_text, str)
            or not system_text.strip()
            or not isinstance(user_text, str)
            or not user_text.strip()
        ):
            raise ValueError("inline Qwen prompt identity is invalid")
        if (
            isinstance(timeout_seconds, bool)
            or not isinstance(timeout_seconds, (int, float))
            or not math.isfinite(timeout_seconds)
            or timeout_seconds <= 0
        ):
            raise ValueError("async Qwen timeout must be finite and positive")
        attachments = tuple(images)
        image_ids = [item.image_id for item in attachments]
        if len(image_ids) != len(set(image_ids)):
            raise QwenClientError(
                "image_manifest_mismatch", "Inline image identities are duplicated."
            )
        transfers: list[Mapping[str, Any]] = []
        messages = _build_inline_messages(
            config,
            system_text,
            user_text,
            attachments,
            transfers,
        )
        try:
            response = await release_to_transport_async(
                messages,
                lambda wire_messages: self._async_transport.create_completion(
                    messages=wire_messages,
                    model=config.expected_model,
                    timeout_seconds=min(float(timeout_seconds), config.timeout_seconds),
                    max_output_tokens=config.max_output_tokens,
                    response_schema=deep_thaw(response_schema),
                ),
            )
        except asyncio.CancelledError:
            raise
        except TimeoutError as error:
            raise QwenClientError(
                "deadline_exceeded", "Qwen endpoint request timed out."
            ) from error
        except QwenClientError:
            raise
        except Exception as error:
            if is_release_refusal(error):
                raise
            raise QwenClientError("service_unavailable", "Qwen endpoint is unavailable.") from error
        if self._evidence_sink is None:
            normalized = _normalize_completion_response(
                config,
                response,
                owner_run_id=owner_run_id,
                stage=stage,
                evidence_sink=None,
            )
        else:
            # The evidence record takes a lock, writes, fsyncs and prunes; run it off the
            # event loop and let cancellation wait for the write instead of abandoning it.
            normalized = await run_non_abandonable_thread(
                _normalize_completion_response,
                config,
                response,
                owner_run_id=owner_run_id,
                stage=stage,
                evidence_sink=self._evidence_sink,
            )
        return replace(normalized, image_transfers=tuple(transfers))


def _fit_wire_set(
    config: QwenClientConfig, sources: Sequence[tuple[bytes, str]], fixed_bytes: int = 0
) -> list[TransferredImage]:
    """The images as they go on the wire: each unchanged when it fits the transfer bound.

    A set over ``max_total_image_bytes`` is scaled down image by image (``fit_total``) or refused
    with ``image_transfer_total_unfittable``; nothing is dropped. ``fixed_bytes`` is the room of
    images that go on the wire as stored (guarded automatic references).
    """

    def refit(index: int, share: int) -> TransferredImage:
        data, media_type = sources[index]
        narrowed = config.image_transfer.model_copy(update={"max_transfer_bytes": share})
        return fit_encoded_image(data, media_type, narrowed)

    try:
        fitted = fit_total(
            [
                fit_encoded_image(data, media_type, config.image_transfer)
                for data, media_type in sources
            ],
            size_of=lambda item: len(item.data),
            refit=refit,
            budget=config.max_total_image_bytes,
            fixed_bytes=fixed_bytes,
        )
    except ImageTransferError as error:
        cause = str(error)
        raise QwenClientError(error.code, f"{cause[:1].upper()}{cause[1:]}.") from None
    if any(len(item.data) > config.max_image_bytes for item in fitted):
        raise QwenClientError("image_budget_exceeded", "Image payload exceeds its budget.")
    return fitted


def _build_inline_messages(
    config: QwenClientConfig,
    system_text: str,
    user_text: str,
    images: tuple[InlineImageAttachment, ...],
    transfers: list[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    content: list[dict[str, Any]] = []
    # Guarded bytes are released to the transport only; they are never re-encoded, so their
    # stored size is their transfer size and must already satisfy the transfer bound.
    guarded = [item for item in images if isinstance(item.content, AutomaticReferenceImage)]
    for item in guarded:
        if (
            item.byte_count > config.image_transfer.max_transfer_bytes
            or max(item.width, item.height) > config.image_transfer.max_edge_px
        ):
            raise QwenClientError(
                IMAGE_TRANSFER_UNFITTABLE,
                "Image exceeds the per-image transfer bound and cannot be fitted.",
            )
    plain = [item for item in images if not isinstance(item.content, AutomaticReferenceImage)]
    sent_plain = iter(
        _fit_wire_set(
            config,
            [(cast(bytes, item.content), item.media_type) for item in plain],
            fixed_bytes=sum(item.byte_count for item in guarded),
        )
    )
    for attachment in images:
        url: str | ReferenceWireValue
        if isinstance(attachment.content, AutomaticReferenceImage):
            size = (attachment.width, attachment.height)
            stored = ImageTransferRecord(
                attachment.sha256,
                attachment.byte_count,
                *size,
                attachment.sha256,
                attachment.byte_count,
                *size,
            )
            transfers.append(stored.as_dict() | {"image_id": attachment.image_id})
            url = ReferenceWireValue(attachment.content, "url")
        else:
            sent = next(sent_plain)
            transfers.append(sent.record.as_dict() | {"image_id": attachment.image_id})
            encoded = base64.b64encode(sent.data).decode("ascii")
            url = f"data:{sent.media_type};base64,{encoded}"
        content.append({"type": "text", "text": f"IMAGE_LABEL: {attachment.label}"})
        content.append(
            {
                "type": "image_url",
                "image_url": {"url": url},
            }
        )
    content.append({"type": "text", "text": user_text})
    return [
        {"role": "system", "content": system_text},
        {"role": "user", "content": content},
    ]


def _normalize_completion_response(
    config: QwenClientConfig,
    response: Any,
    *,
    owner_run_id: str,
    stage: str,
    evidence_sink: VlmCompletionEvidenceSink | None,
) -> OwnedRawResponse:
    adapter = config.adapter
    response_model = _field(response, "model")
    choices = _field(response, "choices")
    if not isinstance(choices, (list, tuple)) or len(choices) != 1:
        raise QwenClientError("invalid_completion", "Qwen endpoint returned invalid choices.")
    choice = choices[0]
    finish_reason = _field(choice, "finish_reason")
    message = _field(choice, "message")
    # Only ``content`` can ever be parsed as the answer. Reasoning is read from the
    # runtime's own documented field and kept apart, so it can never replace an empty
    # or invalid answer.
    content = _field(message, "content")
    reasoning = _field(message, adapter.reasoning_output_field)
    foreign_reasoning = any(
        _field(message, name) not in (None, "") for name in adapter.foreign_reasoning_output_fields
    )
    if not isinstance(response_model, str) or not 1 <= len(response_model) <= 256:
        raise QwenClientError("invalid_completion", "Qwen endpoint returned invalid model data.")
    if not isinstance(finish_reason, str) or not 1 <= len(finish_reason) <= 64:
        raise QwenClientError("invalid_completion", "Qwen endpoint returned invalid finish data.")
    if content is not None and not isinstance(content, str):
        raise QwenClientError("invalid_completion", "Qwen endpoint returned invalid text content.")
    if reasoning is not None and not isinstance(reasoning, str):
        raise QwenClientError("invalid_completion", "Qwen endpoint returned invalid reasoning.")
    answer = content or ""
    reasoning_text = reasoning or None
    byte_count = len(answer.encode("utf-8"))
    if byte_count > config.max_response_bytes:
        raise QwenClientError("response_too_large", "Qwen response exceeded its budget.")
    reasoning_bytes = b"" if reasoning_text is None else reasoning_text.encode("utf-8")
    if len(reasoning_bytes) > config.max_response_bytes:
        raise QwenClientError("response_too_large", "Qwen reasoning exceeded its budget.")
    usage = _usage_record(adapter, _field(response, "usage"), reasoning_bytes)
    answer_sha256 = hashlib.sha256(answer.encode("utf-8")).hexdigest()
    evidence_write_failed = False
    call_identity = (
        loads_bounded(config.call_identity_json, max_depth=MAX_STORED_JSON_DEPTH)
        if config.call_identity_json is not None
        else None
    )
    if evidence_sink is not None:
        # Recorded before any answer check, so a thinking stage that spent its whole
        # budget on reasoning still leaves its token counts behind.
        try:
            evidence_sink.record(
                owner_run_id=owner_run_id,
                stage=stage,
                stage_role=config.stage_role,
                runtime=config.runtime,
                request=config.request,
                model=response_model,
                finish_reason=finish_reason,
                content_sha256=answer_sha256,
                content_utf8_bytes=byte_count,
                usage=usage,
                reasoning_text=reasoning_text,
                call_identity=call_identity,
            )
        except VlmEvidenceError as error:
            if evidence_sink.on_write_failure == "fail":
                raise QwenClientError(
                    "evidence_write_failed",
                    "Qwen completion evidence could not be recorded.",
                ) from error
            evidence_write_failed = True
            # Counts only; never owner identifiers, content or reasoning text.
            _LOGGER.warning(
                "vlm_evidence_write_failed stage_role=%s runtime=%s completion_tokens=%s "
                "reasoning_present=%s",
                config.stage_role,
                config.runtime,
                usage.completion_tokens,
                usage.reasoning_present,
            )
    if not answer:
        # Reasoning text is never promoted to the answer, even when it holds JSON.
        if finish_reason == "length":
            raise QwenClientError(
                "truncated_response", "Qwen endpoint response was truncated before an answer."
            )
        raise QwenClientError("invalid_completion", "Qwen endpoint returned no text content.")
    response_id = _field(response, "id")
    if response_id is not None and not isinstance(response_id, str):
        response_id = None
    owned = OwnedRawResponse(
        owner_run_id=owner_run_id,
        stage=stage,
        content=answer,
        sha256=answer_sha256,
        utf8_bytes=byte_count,
        response_id=response_id,
        model=response_model,
        finish_reason=finish_reason,
        usage=usage,
        evidence_write_failed=evidence_write_failed,
        model_identity=(
            call_identity["descriptor"]["model_id"]
            if call_identity is not None
            and served_text_matches(config.expected_model, response_model)
            else None
        ),
    )
    if foreign_reasoning:
        raise QwenClientError(
            "runtime_response_mismatch",
            "Qwen endpoint returned a reasoning field of a different runtime.",
            raw_responses=(owned,),
        )
    if reasoning_text is not None and not config.request.thinking:
        raise QwenClientError(
            "unexpected_reasoning_output",
            "Qwen endpoint returned reasoning although thinking was disabled.",
            raw_responses=(owned,),
        )
    if not served_text_matches(config.expected_model, response_model):
        raise QwenClientError(
            "model_mismatch",
            "Qwen endpoint returned an unexpected model.",
            raw_responses=(owned,),
        )
    if finish_reason == "length":
        raise QwenClientError(
            "truncated_response",
            "Qwen endpoint response was truncated.",
            raw_responses=(owned,),
        )
    if finish_reason != "stop":
        raise QwenClientError(
            "unsupported_finish_state",
            "Qwen endpoint returned an unsupported finish state.",
            raw_responses=(owned,),
        )
    return owned


def _usage_record(
    adapter: VlmRuntimeAdapter,
    usage: Any,
    reasoning_bytes: bytes,
) -> CompletionUsageRecord:
    """Read bounded token counts; an invalid documented counter is a response error."""

    def count(name: str) -> int | None:
        value = None if usage is None else _field(usage, name)
        if value is None:
            return None
        if type(value) is not int or value < 0:
            raise QwenClientError("invalid_completion", "Qwen endpoint returned invalid usage.")
        return value

    prompt_tokens = count("prompt_tokens")
    completion_tokens = count("completion_tokens")
    try:
        reasoning_tokens, source = adapter.reasoning_tokens(usage)
    except ValueError as error:
        raise QwenClientError(
            "invalid_completion", "Qwen endpoint returned invalid usage."
        ) from error
    if reasoning_bytes and reasoning_tokens == 0:
        # A zero counter next to non-empty reasoning is not a measurement (R2 WP10 QA
        # P3-2); keep it out of token statistics instead of recording 0.
        reasoning_tokens, source = None, "runtime_usage_inconsistent"
    return CompletionUsageRecord(
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        reasoning_tokens=reasoning_tokens,
        reasoning_tokens_source=source,
        reasoning_present=bool(reasoning_bytes),
        reasoning_utf8_bytes=len(reasoning_bytes),
        reasoning_sha256=hashlib.sha256(reasoning_bytes).hexdigest() if reasoning_bytes else None,
    )


def qwen_client_config_from_settings(
    resolved: ResolvedRuntimeSettings,
    *,
    stage: VlmStageRole,
    base_url: str | None = None,
    timeout_seconds: float | None = None,
    backend_role: str | None = None,
    member_index: int | None = None,
) -> QwenClientConfig:
    """Build one stage's transport contract for managed and external deployments.

    ``timeout_seconds`` is the explicit client deadline of the verification stage when the caller
    is not the verdict (the count block's local VLM, decision 659); it replaces
    ``verification.timeout_seconds`` and is refused for any other stage.
    """

    from image_correction.config import project_service_secret_loader

    if timeout_seconds is not None and stage != VERIFICATION_STAGE:
        raise ValueError("an explicit client deadline belongs to the verification stage only")

    resolved = role_settings(resolved, stage, backend_role=backend_role, member_index=member_index)
    if resolved.settings.loopback_test_security is not None:
        project_service_secret_loader(resolved)
    vision = resolved.settings.require_vision()
    if (vision.provider, vision.protocol) != VISION_WIRE:
        # Protocol-bound wire markers: this transport speaks only the OpenAI-compatible Chat
        # Completions API, so a connection written for another wire is refused.
        raise ValueError("vision connection names a wire protocol this transport does not speak")
    # The CA bundle belongs to ``vision.base_url``. An explicit override is a managed
    # loopback replica URL (plain HTTP), so it never inherits the bundle.
    ca_bundle = (
        resolve_ca_bundle(
            resolved.project_paths,
            vision.tls_ca_bundle_file,
            forbidden_secret_root=getattr(resolved, "service_credential_root", None),
        )
        if base_url is None and vision.tls_ca_bundle_file is not None
        else None
    )
    return QwenClientConfig(
        # The verification stage has no role descriptor, so it records no role identity.
        call_identity_json=(
            None
            if stage == VERIFICATION_STAGE
            else json.dumps(
                role_call_identity(
                    resolved, stage, backend_role=backend_role, member_index=member_index
                ),
                sort_keys=True,
            )
        ),
        tls_ca_bundle=ca_bundle,
        base_url=vision.endpoints[0].url if base_url is None else base_url,
        # A managed replica URL override is one loopback endpoint outside the pool.
        endpoints=(tuple(entry.url for entry in vision.endpoints) if base_url is None else ()),
        dispatch=vision.dispatch if base_url is None else None,
        # Wire name the endpoint serves (transport detail); stage identity is not derived
        # from it. The verifier's identity is ``verification.model_id``.
        expected_model=vision.model_alias,
        structured_output=vision.structured_output,
        runtime=vision.runtime,
        stage_role=stage,
        request=(
            replace(
                vision.request_parameters(stage),
                max_output_tokens=resolved.settings.vlm.enhancement.max_output_tokens,
            )
            if stage == "prompt_enhancer" and resolved.settings.vlm is not None
            else vision.request_parameters(stage)
        ),
        # Each stage owns its deadline: the verifier's comes from ``verification.*``, never
        # from the shared vision connection (R3-VERIFIER-SELECT).
        timeout_seconds=(
            (
                (
                    resolved.settings.generation_verification.timeout_seconds
                    if backend_role == "generation_verifier"
                    else resolved.settings.verification.timeout_seconds
                )
                if timeout_seconds is None
                else timeout_seconds
            )
            if stage == VERIFICATION_STAGE
            else resolved.settings.vlm.enhancement.call_timeout_seconds
            if stage == "prompt_enhancer" and resolved.settings.vlm is not None
            else vision.request_timeout_seconds
        ),
        max_response_bytes=vision.max_response_bytes,
        max_image_bytes=vision.max_image_bytes,
        max_total_image_bytes=vision.max_total_image_bytes,
        image_transfer=vision.image_transfer,
        transport_retries=vision.transport_retries,
        allow_remote_endpoint=vision.allow_remote_endpoint,
    )


def vlm_evidence_sink_from_settings(
    resolved: ResolvedRuntimeSettings,
) -> VlmCompletionEvidenceSink:
    """Build the usage recorder with its configured text, failure and retention policy."""

    vision = resolved.settings.require_vision()
    directory = resolved.component_paths.get("vision_reasoning_evidence")
    if not isinstance(directory, Path):
        raise ValueError("VLM reasoning evidence directory is not resolved")
    evidence = vision.reasoning_evidence
    return VlmCompletionEvidenceSink(
        directory,
        persist_reasoning_text=evidence.persist_reasoning_text,
        on_write_failure=evidence.on_write_failure,
        retention_seconds=evidence.retention_seconds,
        max_records=evidence.max_records,
    )


def qwen_client_from_settings(
    resolved: ResolvedRuntimeSettings,
    *,
    stage: VlmStageRole,
    timeout_seconds: float | None = None,
    backend_role: str | None = None,
    member_index: int | None = None,
) -> QwenClient:
    """Create one client without reading an external credential before SDK use.

    ``timeout_seconds``: see ``qwen_client_config_from_settings`` (verification stage only).
    """

    from image_correction.config import project_service_secret_loader

    resolved = role_settings(resolved, stage, backend_role=backend_role, member_index=member_index)
    credential_provider: CredentialProvider | None = None
    vision = resolved.settings.require_vision()
    if vision.deployment_mode == "external":
        configured_path = vision.service_api_key_file
        if configured_path is None:
            raise ValueError("external Qwen endpoint is missing its credential path")
        credential_provider = ProjectSecretCredentialProvider(
            project_service_secret_loader(resolved),
            configured_path,
            resolved,
        )
    return QwenClient(
        project_root=resolved.project_paths.root,
        config=qwen_client_config_from_settings(
            resolved,
            stage=stage,
            timeout_seconds=timeout_seconds,
            backend_role=backend_role,
            member_index=member_index,
        ),
        credential_provider=credential_provider,
        evidence_sink=vlm_evidence_sink_from_settings(resolved),
    )


ManagedClientContextBuilder = Callable[
    [QwenClientConfig],
    AbstractContextManager[QwenClient],
]
AsyncManagedClientContextBuilder = Callable[
    [QwenClientConfig],
    AbstractAsyncContextManager[AsyncQwenClient],
]


@dataclass(frozen=True, slots=True)
class ManagedQwenClientSession:
    """One client bound to the exact managed supervisor leased for its endpoint."""

    supervisor: QwenServerSupervisor
    client: QwenClient

    @property
    def base_url(self) -> str:
        return self.supervisor.base_url


class ManagedQwenClientPool:
    """Couple replica selection, owned service lifetime and client endpoint."""

    def __init__(
        self,
        resolved: ResolvedRuntimeSettings,
        *,
        pool: QwenSupervisorPool | None = None,
        client_context_builder: ManagedClientContextBuilder | None = None,
        verification_timeout_seconds: float | None = None,
    ) -> None:
        if resolved.settings.require_vision().deployment_mode != "managed_local":
            raise ValueError("managed Qwen clients require managed-local deployment")
        if pool is None:
            from image_correction.qwen_service import managed_qwen_supervisor_pool

            pool = managed_qwen_supervisor_pool(resolved)
        # The explicit deadline of every verification-stage lease of THIS pool (decision 659);
        # config is rebuilt per lease, so no other pool or stage can inherit it.
        self._verification_timeout = verification_timeout_seconds
        self._resolved = resolved
        self._pool = pool
        self._evidence_sink = vlm_evidence_sink_from_settings(resolved)
        self._client_context_builder = client_context_builder or self._default_client_context

    @property
    def connection_digest(self) -> str:
        from .vlm_selection import connection_payload, identity_digest

        return identity_digest(connection_payload(self._resolved.settings.require_vision()))

    @property
    def pool(self) -> QwenSupervisorPool:
        return self._pool

    def _default_client_context(
        self,
        config: QwenClientConfig,
    ) -> AbstractContextManager[QwenClient]:
        return QwenClient(
            project_root=self._resolved.project_paths.root,
            config=config,
            evidence_sink=self._evidence_sink,
        )

    @contextmanager
    def session(
        self,
        *,
        stage: VlmStageRole,
        backend_role: str | None = None,
        member_index: int | None = None,
    ) -> Iterator[ManagedQwenClientSession]:
        """Yield a stage client whose URL is derived only from its selected replica."""

        from .vlm_selection import connection_payload, identity_digest

        selected = role_settings(
            self._resolved, stage, backend_role=backend_role, member_index=member_index
        )
        if self.connection_digest != identity_digest(
            connection_payload(selected.settings.require_vision())
        ):
            raise ValueError("managed pool serves another VLM backend connection")
        with self._pool.lease() as supervisor:
            config = qwen_client_config_from_settings(
                self._resolved,
                stage=stage,
                base_url=supervisor.base_url,
                timeout_seconds=self._verification_timeout if stage == VERIFICATION_STAGE else None,
                backend_role=backend_role,
                member_index=member_index,
            )
            with self._client_context_builder(config) as client:
                yield ManagedQwenClientSession(supervisor=supervisor, client=client)

    @contextmanager
    def lease(
        self,
        *,
        stage: VlmStageRole,
        backend_role: str | None = None,
        member_index: int | None = None,
    ) -> Iterator[QwenClient]:
        """Expose the coupled client context expected by Qwen consumers."""

        with self.session(
            stage=stage, backend_role=backend_role, member_index=member_index
        ) as session:
            yield session.client

    def lease_factory(
        self,
        stage: VlmStageRole,
        *,
        backend_role: str | None = None,
        member_index: int | None = None,
    ) -> Callable[[], AbstractContextManager[QwenClient]]:
        """Return a zero-argument lease context bound to one stage's request settings."""

        if stage not in VLM_STAGE_ROLES:
            raise ValueError("stage is not a supported VLM stage")

        def factory() -> AbstractContextManager[QwenClient]:
            return self.lease(stage=stage, backend_role=backend_role, member_index=member_index)

        return factory

    def stop(self) -> None:
        """Close the pool after proving that it has no active leases."""

        self._pool.stop()


class AsyncManagedQwenClientPool:
    """Bind cancellation-aware planner clients to exact managed Qwen leases."""

    def __init__(
        self,
        resolved: ResolvedRuntimeSettings,
        *,
        pool: QwenSupervisorPool,
        stage: VlmStageRole,
        client_context_builder: AsyncManagedClientContextBuilder | None = None,
        backend_role: str | None = None,
    ) -> None:
        vision = resolved.settings.require_vision()
        if vision.deployment_mode != "managed_local":
            raise ValueError("managed Qwen clients require managed-local deployment")
        if stage not in VLM_STAGE_ROLES:
            raise ValueError("stage is not a supported VLM stage")
        # Resolve and validate the immutable stage identity before any deadline or lease starts.
        self._client_config = qwen_client_config_from_settings(
            resolved, stage=stage, base_url=vision.endpoints[0].url, backend_role=backend_role
        )
        self._resolved = resolved
        self._pool = pool
        self._evidence_sink = vlm_evidence_sink_from_settings(resolved)
        self._client_context_builder = client_context_builder or self._default_client_context
        self._cleanup_tasks: set[asyncio.Task[None]] = set()

    @property
    def cleanup_reserve_seconds(self) -> float:
        """Return the configured worst-case terminate/kill wait allowance."""

        return self._pool.maximum_stop_seconds

    def _default_client_context(
        self,
        config: QwenClientConfig,
    ) -> AbstractAsyncContextManager[AsyncQwenClient]:
        return AsyncQwenClient(
            project_root=self._resolved.project_paths.root,
            config=config,
            evidence_sink=self._evidence_sink,
        )

    def _track_cleanup(self, task: asyncio.Task[None]) -> None:
        self._cleanup_tasks.add(task)

        def finished(cleanup: asyncio.Task[None]) -> None:
            self._cleanup_tasks.discard(cleanup)
            if not cleanup.cancelled():
                cleanup.exception()

        task.add_done_callback(finished)

    async def _release(
        self,
        context: AbstractContextManager[QwenServerSupervisor],
    ) -> None:
        await asyncio.to_thread(context.__exit__, None, None, None)

    async def _finish_cancelled_startup(
        self,
        enter_task: asyncio.Task[QwenServerSupervisor],
        context: AbstractContextManager[QwenServerSupervisor],
    ) -> None:
        try:
            await enter_task
        except BaseException:
            # A failed enter owns its rollback; observe its terminal exception.
            return
        await self._release(context)

    @asynccontextmanager
    async def lease(
        self,
        deadline: float,
        work_deadline: float,
    ) -> AsyncIterator[AsyncQwenClient]:
        """Lease one server while reserving its configured teardown budget."""

        loop = asyncio.get_running_loop()
        for name, value in (("absolute", deadline), ("work", work_deadline)):
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
            ):
                raise ValueError(f"managed Qwen {name} deadline must be finite")
        if work_deadline >= deadline:
            raise ValueError("managed Qwen work deadline must precede its absolute deadline")
        if deadline - work_deadline <= self.cleanup_reserve_seconds:
            raise ValueError("managed Qwen cleanup budget must exceed process-stop allowance")
        if work_deadline <= loop.time():
            raise QwenClientError(
                "deadline_exceeded", "No planner deadline remains for managed Qwen startup."
            )
        cancel_event = Event()
        context = self._pool.lease(
            deadline=work_deadline,
            shutdown_deadline=deadline,
            cancel_event=cancel_event,
        )
        enter_task = asyncio.create_task(asyncio.to_thread(context.__enter__))
        try:
            supervisor = await asyncio.shield(enter_task)
        except asyncio.CancelledError:
            cancel_event.set()
            # Transfer ownership before the next await. Repeated cancellation can
            # interrupt this waiter, but drain_cleanup still owns startup and exit.
            cleanup = asyncio.create_task(self._finish_cancelled_startup(enter_task, context))
            self._track_cleanup(cleanup)
            # Preserve the acquisition's original cancellation outcome.
            with suppress(BaseException):
                await asyncio.shield(cleanup)
            raise
        client_context: AbstractAsyncContextManager[AsyncQwenClient] | None = None
        client_cleanup_timed_out = False
        client_cleanup_error: BaseException | None = None
        try:
            config = replace(self._client_config, base_url=supervisor.base_url)
            pending_context = self._client_context_builder(config)
            client = await pending_context.__aenter__()
            client_context = pending_context
            yield client
        finally:
            if client_context is not None:
                client_cleanup_deadline = deadline - self.cleanup_reserve_seconds
                # An exhausted budget still runs the close until its first suspension, then
                # cancels it (asyncio.timeout(0)); skipping it would leave the client open and
                # a suspended close generator for loop teardown to finalize. asyncio.wait_for
                # with a timeout <= 0 cancels the close before it starts, so it is not used.
                client_cleanup_remaining = max(client_cleanup_deadline - loop.time(), 0.0)
                try:
                    async with asyncio.timeout(client_cleanup_remaining):
                        await client_context.__aexit__(None, None, None)
                except TimeoutError:
                    client_cleanup_timed_out = True
                except BaseException as error:
                    client_cleanup_error = error
            release_task = asyncio.create_task(self._release(context))
            try:
                await asyncio.shield(release_task)
            except asyncio.CancelledError:
                self._track_cleanup(release_task)
                raise
            if client_cleanup_timed_out:
                current_task = asyncio.current_task()
                if current_task is None or not current_task.cancelling():
                    raise QwenClientError(
                        "deadline_exceeded",
                        "Managed Qwen client cleanup exceeded its reserved deadline.",
                    )
            if client_cleanup_error is not None:
                raise client_cleanup_error

    async def drain_cleanup(self) -> None:
        """Wait for cancellation-triggered lease release before final pool stop."""

        # Only unfinished owners are awaited: ``gather`` over finished tasks (and ``shield`` of
        # a finished task) completes without yielding, and a finished owner leaves the set
        # through a callback that needs a loop iteration, so looping on the set spun the loop
        # thread. ``asyncio.wait`` never cancels the owners when the drain waiter is cancelled.
        while True:
            snapshot = tuple(self._cleanup_tasks)
            # A finished owner whose removal callback has not run yet is retrieved here, so
            # its failure is never logged as "never retrieved" if the loop ends first.
            for task in snapshot:
                if task.done() and not task.cancelled():
                    task.exception()
            pending = [task for task in snapshot if not task.done()]
            if not pending:
                return
            await asyncio.wait(pending)


def managed_qwen_client_pool_from_settings(
    resolved: ResolvedRuntimeSettings,
    *,
    pool: QwenSupervisorPool | None = None,
    client_context_builder: ManagedClientContextBuilder | None = None,
    stage: VlmStageRole = "planner",
    verification_timeout_seconds: float | None = None,
    backend_role: str | None = None,
    member_index: int | None = None,
) -> ManagedQwenClientPool:
    """Build a reusable managed client pool without starting a model process.

    The pool is bound to the connection that ``stage`` selects, so the verification
    stage never leases a planner-only connection. ``verification_timeout_seconds`` is the
    explicit deadline of its verification-stage leases (the count block's local VLM).
    """

    if verification_timeout_seconds is not None and stage != VERIFICATION_STAGE:
        raise ValueError("an explicit client deadline belongs to the verification stage only")
    resolved = role_settings(resolved, stage, backend_role=backend_role, member_index=member_index)
    return ManagedQwenClientPool(
        resolved,
        pool=pool,
        client_context_builder=client_context_builder,
        verification_timeout_seconds=verification_timeout_seconds,
    )


def async_managed_qwen_client_pool_from_settings(
    resolved: ResolvedRuntimeSettings,
    *,
    pool: QwenSupervisorPool,
    stage: VlmStageRole,
    client_context_builder: AsyncManagedClientContextBuilder | None = None,
    backend_role: str | None = None,
) -> AsyncManagedQwenClientPool:
    """Build the cancellation-aware stage view over one shared managed pool."""

    resolved = role_settings(resolved, stage, backend_role=backend_role)
    return AsyncManagedQwenClientPool(
        resolved,
        pool=pool,
        stage=stage,
        client_context_builder=client_context_builder,
        backend_role=backend_role,
    )


def async_qwen_client_from_settings(
    resolved: ResolvedRuntimeSettings,
    *,
    stage: VlmStageRole,
    backend_role: str | None = None,
) -> AsyncQwenClient:
    """Create one async external stage client without eagerly reading its credential."""

    from image_correction.config import project_service_secret_loader

    resolved = role_settings(resolved, stage, backend_role=backend_role)
    credential_provider: CredentialProvider | None = None
    vision = resolved.settings.require_vision()
    if vision.deployment_mode == "external":
        configured_path = vision.service_api_key_file
        if configured_path is None:
            raise ValueError("external Qwen endpoint is missing its credential path")
        credential_provider = ProjectSecretCredentialProvider(
            project_service_secret_loader(resolved),
            configured_path,
            resolved,
        )
    return AsyncQwenClient(
        project_root=resolved.project_paths.root,
        config=qwen_client_config_from_settings(resolved, stage=stage, backend_role=backend_role),
        credential_provider=credential_provider,
        evidence_sink=vlm_evidence_sink_from_settings(resolved),
    )


class CancelledError(Exception):
    """Transport-neutral cancellation marker for injected transports."""


def endpoint_is_loopback(base_url: str) -> bool:
    """True only when the URL host is a literal loopback IP address.

    This judges the host alone; it is not URL validation (scheme, userinfo, query, port and
    path are ``validate_base_url``'s job, and every admission gate calls both).
    A DNS name (``localhost`` included), ``0.0.0.0``, an IPv4-mapped IPv6 address and a
    scoped IPv6 address are never loopback here: a name can be re-pointed and a mapped or
    scoped spelling is not the canonical loopback literal. Python 3.12 reports
    ``::ffff:127.0.0.1`` as loopback, so the mapped form is refused explicitly.
    """

    try:
        hostname = urlsplit(base_url).hostname
        address = ipaddress.ip_address(hostname) if hostname is not None else None
    except ValueError:
        return False
    if address is None:
        return False
    if isinstance(address, ipaddress.IPv6Address) and (
        address.ipv4_mapped is not None or address.scope_id is not None
    ):
        return False
    return address.is_loopback


def validate_base_url(base_url: str, *, allow_remote_endpoint: bool = False) -> str:
    """Validate an explicit endpoint, defaulting to loopback-only authority."""

    if not isinstance(base_url, str) or not base_url:
        raise ValueError("base_url is required")
    if any(ord(character) < 32 or ord(character) == 127 for character in base_url):
        raise ValueError("base_url contains a control character")
    parsed = urlsplit(base_url)
    if parsed.scheme not in {"http", "https"}:
        raise ValueError("base_url must use HTTP or HTTPS")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("base_url must not contain credentials")
    if parsed.query or parsed.fragment:
        raise ValueError("base_url must not contain query or fragment data")
    try:
        port = parsed.port
    except ValueError as error:
        raise ValueError("base_url port is invalid") from error
    if parsed.hostname is None or port is None:
        raise ValueError("base_url must include an explicit host and port")
    if port == 0:
        # Port 0 is not a connectable destination.
        raise ValueError("base_url port must be between 1 and 65535")
    try:
        address = ipaddress.ip_address(parsed.hostname)
    except ValueError:
        address = None
    is_loopback = endpoint_is_loopback(base_url)
    if not is_loopback and not allow_remote_endpoint:
        raise ValueError("non-loopback base_url requires explicit authorization")
    if not is_loopback and parsed.scheme != "https":
        raise ValueError("non-loopback base_url must use HTTPS")
    path = parsed.path.rstrip("/")
    if path != "/v1":
        raise ValueError("base_url path must be exactly /v1")
    if address is not None:
        from image_correction.config import canonical_ip_host

        literal = canonical_ip_host(address)
        host = f"[{literal}]" if address.version == 6 else literal
    else:
        host = parsed.hostname.casefold()
    return urlunsplit((parsed.scheme, f"{host}:{port}", "/v1", "", ""))


def validate_loopback_base_url(base_url: str) -> str:
    """Backward-compatible strict helper for callers that require loopback."""

    return validate_base_url(base_url, allow_remote_endpoint=False)


def _is_remote_base_url(base_url: str) -> bool:
    return not endpoint_is_loopback(base_url)


def parse_single_json_object(content: str, max_response_bytes: int) -> dict[str, Any]:
    """Parse exactly one finite JSON object, rejecting prose, fences and duplicates."""

    if not isinstance(content, str):
        raise JsonStructureError()
    if len(content.encode("utf-8")) > max_response_bytes:
        raise QwenClientError("response_too_large", "Qwen response exceeded its budget.")

    def reject_constant(_: str) -> None:
        raise ValueError("non-finite constant")

    def unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate object key")
            result[key] = value
        return result

    try:
        value = loads_bounded(
            content,
            parse_constant=reject_constant,
            object_pairs_hook=unique_object,
            max_depth=MAX_STORED_JSON_DEPTH,
        )
    except (json.JSONDecodeError, UnicodeError, ValueError, RecursionError) as error:
        raise JsonStructureError() from error
    if not isinstance(value, dict):
        raise JsonStructureError()
    return value


def _parse_repair_envelope(value: Mapping[str, Any]) -> Mapping[str, Any]:
    if set(value) != {"repair_status", "repaired", "reason"}:
        raise QwenClientError("invalid_repair_response", "Qwen returned invalid repair metadata.")
    status = value.get("repair_status")
    repaired = value.get("repaired")
    reason = value.get("reason")
    if not isinstance(reason, str) or not 1 <= len(reason) <= 512:
        raise QwenClientError("invalid_repair_response", "Qwen returned invalid repair metadata.")
    if status == "unrepairable" and repaired is None:
        raise QwenClientError("unrepairable_response", "Qwen could not repair the response.")
    if status != "repaired" or not isinstance(repaired, Mapping):
        raise QwenClientError("invalid_repair_response", "Qwen returned invalid repair metadata.")
    return repaired


def _is_repairable_structure_error(error: Exception) -> bool:
    if isinstance(error, JsonStructureError):
        return True
    if not isinstance(error, ValidationError):
        return False
    structural_types = {
        "missing",
        "extra_forbidden",
        "literal_error",
        "string_type",
        "bool_type",
        "int_type",
        "float_type",
        "list_type",
        "tuple_type",
        "dict_type",
        "model_type",
    }
    errors = error.errors(include_url=False, include_context=False, include_input=False)
    return bool(errors) and all(item.get("type") in structural_types for item in errors)


def _classify_reply_failure(error: BaseException) -> Any:
    """The fixed-label diagnosis of a reply the validator refused (decision 555)."""

    from image_correction.audit_reply_failure import classify_audit_reply_error

    return classify_audit_reply_error(error)


def _validation_message(text: str, diagnosis: Any) -> str:
    """The fixed sentence plus the closed ``category:code`` summary; never a value or a message."""

    return f"{text} ({diagnosis.summary()})."


def _redacted_validation_errors(error: Exception) -> list[dict[str, Any]]:
    if isinstance(error, ValidationError):
        redacted: list[dict[str, Any]] = []
        errors = error.errors(include_url=False, include_context=False, include_input=False)
        for item in errors[:32]:
            redacted.append(
                {
                    "type": str(item.get("type", "validation_error"))[:64],
                    "location": [
                        (
                            part
                            if isinstance(part, str) and part in _KNOWN_SCHEMA_LOCATION_PARTS
                            else "<index>"
                            if isinstance(part, int)
                            else "<field>"
                        )
                        for part in item.get("loc", ())[:16]
                    ],
                }
            )
        return redacted
    return [{"type": "invalid_json_structure", "location": []}]


def _field(value: Any, name: str) -> Any:
    if isinstance(value, Mapping):
        return value.get(name)
    return getattr(value, name, None)


def _detect_image_media_type(data: bytes) -> str:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    raise QwenClientError("unsupported_image", "Image payload format is unsupported.")
