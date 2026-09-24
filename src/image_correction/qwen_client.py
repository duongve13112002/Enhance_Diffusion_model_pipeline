"""Bounded OpenAI-compatible transport for an explicitly configured Qwen VLM."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import ipaddress
import json
import math
import re
from collections.abc import AsyncIterator, Callable, Iterator, Mapping, Sequence
from contextlib import (
    AbstractAsyncContextManager,
    AbstractContextManager,
    asynccontextmanager,
    contextmanager,
)
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from threading import Event
from typing import TYPE_CHECKING, Any, Literal, Protocol
from urllib.parse import urlsplit, urlunsplit

from pydantic import ValidationError

from image_correction.immutables import deep_thaw
from image_correction.paths import ProjectPathError, resolve_project_path, resolve_project_root
from image_correction.secrets import SecretLoader
from image_correction.vlm_prompts import (
    ImageManifestEntry,
    RenderedVlmPrompt,
    VlmPromptRenderer,
)

if TYPE_CHECKING:
    from image_correction.config import ResolvedRuntimeSettings
    from image_correction.qwen_service import QwenServerSupervisor, QwenSupervisorPool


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


class QwenClientError(RuntimeError):
    """A fixed, redacted transport or response failure."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        retryable: bool = False,
        raw_responses: Sequence[Any] = (),
    ) -> None:
        super().__init__(message)
        self.code = code
        self.retryable = retryable
        self._raw_responses = tuple(raw_responses)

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

    def __call__(self) -> str:
        return self.loader.load(self.configured_path).value

    def __repr__(self) -> str:
        return "ProjectSecretCredentialProvider(<redacted>)"


@dataclass(frozen=True, slots=True)
class QwenClientConfig:
    """Finite request and payload bounds for one explicit local endpoint."""

    base_url: str
    expected_model: str
    structured_output: Literal["json_schema", "json_object"]
    sampling_temperature: float
    sampling_top_p: float
    sampling_top_k: int | None
    sampling_min_p: float | None
    sampling_presence_penalty: float
    timeout_seconds: float = 60.0
    max_output_tokens: int = 4_096
    max_response_bytes: int = 1_048_576
    max_image_bytes: int = 16_777_216
    max_total_image_bytes: int = 67_108_864
    transport_retries: int = 0
    allow_remote_endpoint: bool = False

    def __post_init__(self) -> None:
        normalized = validate_base_url(
            self.base_url,
            allow_remote_endpoint=self.allow_remote_endpoint,
        )
        object.__setattr__(self, "base_url", normalized)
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
            or self.timeout_seconds > 3_600
        ):
            raise ValueError("timeout_seconds must be finite and in (0, 3600]")
        integer_bounds = {
            "max_output_tokens": (self.max_output_tokens, 1, 65_536),
            "max_response_bytes": (self.max_response_bytes, 1, 16_777_216),
            "max_image_bytes": (self.max_image_bytes, 1, 134_217_728),
            "max_total_image_bytes": (self.max_total_image_bytes, 1, 536_870_912),
        }
        for name, (value, lower, upper) in integer_bounds.items():
            if isinstance(value, bool) or not isinstance(value, int) or not lower <= value <= upper:
                raise ValueError(f"{name} is outside its finite supported range")
        if self.max_total_image_bytes < self.max_image_bytes:
            raise ValueError("total image budget cannot be smaller than the per-image budget")
        if self.transport_retries != 0:
            raise ValueError(
                "automatic transport retries are disabled for unknown-completion safety"
            )
        if not isinstance(self.allow_remote_endpoint, bool):
            raise ValueError("allow_remote_endpoint must be a boolean")
        for name, sample_value, minimum, maximum, minimum_inclusive in (
            ("sampling_temperature", self.sampling_temperature, 0.0, 2.0, True),
            ("sampling_top_p", self.sampling_top_p, 0.0, 1.0, False),
            ("sampling_presence_penalty", self.sampling_presence_penalty, -2.0, 2.0, True),
        ):
            if (
                type(sample_value) is not float
                or not math.isfinite(sample_value)
                or sample_value > maximum
                or (sample_value < minimum if minimum_inclusive else sample_value <= minimum)
            ):
                raise ValueError(f"{name} is outside its finite supported range")
        if self.sampling_top_k is not None and (
            type(self.sampling_top_k) is not int or not 0 <= self.sampling_top_k <= 65_536
        ):
            raise ValueError("sampling_top_k is outside its finite supported range")
        if self.sampling_min_p is not None and (
            type(self.sampling_min_p) is not float
            or not math.isfinite(self.sampling_min_p)
            or not 0.0 <= self.sampling_min_p <= 1.0
        ):
            raise ValueError("sampling_min_p is outside its finite supported range")
        if (self.sampling_top_k is None) != (self.sampling_min_p is None):
            raise ValueError("top-k and min-p sampler extensions must be paired")
        if self.allow_remote_endpoint and (
            self.sampling_top_k is not None or self.sampling_min_p is not None
        ):
            raise ValueError("external Qwen sampler extensions are unqualified")

    def sampler_extensions(self) -> dict[str, int | float] | None:
        """Return only locally qualified llama.cpp sampling extension fields."""

        if self.sampling_top_k is None and self.sampling_min_p is None:
            return None
        assert self.sampling_top_k is not None and self.sampling_min_p is not None
        return {"top_k": self.sampling_top_k, "min_p": self.sampling_min_p}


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


@dataclass(frozen=True, slots=True)
class LocalImageAttachment:
    """One validated registry image and its project-local canonical file."""

    manifest: ImageManifestEntry
    path: str | Path


@dataclass(frozen=True, slots=True, repr=False)
class InlineImageAttachment:
    """Reviewed in-memory image bytes for consumers that already own validated pixels."""

    label: str
    image_id: str
    sha256: str
    media_type: str
    width: int
    height: int
    data: bytes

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
            or not 1 <= self.width <= 32_768
            or not 1 <= self.height <= 32_768
            or not isinstance(self.data, bytes)
            or not self.data
            or hashlib.sha256(self.data).hexdigest() != self.sha256
            or _detect_image_media_type(self.data) != self.media_type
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
            timeout=config.timeout_seconds,
            max_retries=0,
            http_client=DefaultHttpxClient(follow_redirects=False, trust_env=False),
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
        return self._client.chat.completions.create(
            messages=messages,
            model=model,
            timeout=timeout_seconds,
            max_tokens=max_output_tokens,
            temperature=self._config.sampling_temperature,
            top_p=self._config.sampling_top_p,
            presence_penalty=self._config.sampling_presence_penalty,
            n=1,
            stream=False,
            response_format=response_format,
            extra_body=self._config.sampler_extensions(),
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
            timeout=config.timeout_seconds,
            max_retries=0,
            http_client=DefaultAsyncHttpxClient(follow_redirects=False, trust_env=False),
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
        try:
            return await self._client.chat.completions.create(
                messages=messages,
                model=model,
                timeout=timeout_seconds,
                max_tokens=max_output_tokens,
                temperature=self._config.sampling_temperature,
                top_p=self._config.sampling_top_p,
                presence_penalty=self._config.sampling_presence_penalty,
                n=1,
                stream=False,
                response_format=response_format,
                extra_body=self._config.sampler_extensions(),
            )
        except APITimeoutError as error:
            raise TimeoutError from error

    async def close(self) -> None:
        await self._client.close()


class QwenClient:
    """Send deterministic multimodal prompts to one explicitly bound Qwen model."""

    def __init__(
        self,
        *,
        project_root: str | Path,
        config: QwenClientConfig,
        transport: CompletionTransport | None = None,
        credential_provider: CredentialProvider | None = None,
    ) -> None:
        self._root = resolve_project_root(project_root)
        self._config = config
        self._transport = transport or _OfficialOpenAITransport(config, credential_provider)

    def close(self) -> None:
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
    ) -> QwenValidatedResult[T]:
        """Run a stage and optionally spend one shared call on structural repair."""

        if not isinstance(owner_run_id, str) or not _OWNER_ID_PATTERN.fullmatch(owner_run_id):
            raise ValueError("owner_run_id must be a bounded non-empty identifier")
        if isinstance(extra_call_budget, bool) or not isinstance(extra_call_budget, int):
            raise ValueError("extra_call_budget must be an integer")
        if extra_call_budget < 0:
            raise ValueError("extra_call_budget cannot be negative")
        raw = self._request(
            prompt=prompt,
            images=images,
            owner_run_id=owner_run_id,
            response_schema=expected_schema,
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
                    ) from error
                raise QwenClientError(
                    "response_validation_failed",
                    "Qwen response validation failed.",
                    raw_responses=(raw,),
                ) from error
            if extra_call_budget < 1 or repair_renderer is None or expected_schema is None:
                raise QwenClientError(
                    "response_validation_failed",
                    "Qwen response validation failed.",
                    raw_responses=(raw,),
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
                )
            except QwenClientError as repair_request_error:
                raise QwenClientError(
                    repair_request_error.code,
                    str(repair_request_error),
                    retryable=repair_request_error.retryable,
                    raw_responses=(raw, *repair_request_error.raw_responses),
                ) from repair_request_error
            try:
                envelope = parse_single_json_object(
                    repaired_raw.content, self._config.max_response_bytes
                )
                repaired = _parse_repair_envelope(envelope)
                value = validator(repaired)
            except Exception as repair_error:
                raise QwenClientError(
                    "repair_validation_failed",
                    "Qwen structural repair did not validate.",
                    raw_responses=(raw, repaired_raw),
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
    ) -> OwnedRawResponse:
        """Run one no-retry completion over reviewed inline bytes in exact supplied order."""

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
        prompt_bytes = len(system_text.encode("utf-8")) + len(user_text.encode("utf-8"))
        if prompt_bytes > 1_048_576:
            raise QwenClientError("prompt_too_large", "Qwen prompt exceeds its budget.")
        attachments = tuple(images)
        if len(attachments) > 66:
            raise QwenClientError("image_budget_exceeded", "Image payload exceeds its budget.")
        image_ids = [item.image_id for item in attachments]
        if len(image_ids) != len(set(image_ids)):
            raise QwenClientError(
                "image_manifest_mismatch", "Inline image identities are duplicated."
            )
        messages = self._inline_messages(system_text, user_text, attachments)
        try:
            response = self._transport.create_completion(
                messages=messages,
                model=self._config.expected_model,
                timeout_seconds=self._config.timeout_seconds,
                max_output_tokens=self._config.max_output_tokens,
                response_schema=deep_thaw(response_schema),
            )
        except (TimeoutError, CancelledError) as error:
            raise QwenClientError(
                "deadline_exceeded", "Qwen endpoint request timed out."
            ) from error
        except QwenClientError:
            raise
        except Exception as error:
            raise QwenClientError("service_unavailable", "Qwen endpoint is unavailable.") from error
        return self._normalize_response(response, owner_run_id=owner_run_id, stage=stage)

    def _request(
        self,
        *,
        prompt: RenderedVlmPrompt,
        images: Sequence[LocalImageAttachment],
        owner_run_id: str,
        response_schema: Mapping[str, Any] | None,
    ) -> OwnedRawResponse:
        messages = self._messages(prompt, images)
        try:
            response = self._transport.create_completion(
                messages=messages,
                model=self._config.expected_model,
                timeout_seconds=self._config.timeout_seconds,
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
        return self._normalize_response(response, owner_run_id=owner_run_id, stage=prompt.stage)

    def _messages(
        self,
        prompt: RenderedVlmPrompt,
        images: Sequence[LocalImageAttachment],
    ) -> list[dict[str, Any]]:
        attachments = tuple(images)
        expected = prompt.images
        if tuple(item.manifest for item in attachments) != expected:
            raise QwenClientError(
                "image_manifest_mismatch", "Image attachments do not match the rendered manifest."
            )
        content: list[dict[str, Any]] = []
        total_bytes = 0
        for attachment in attachments:
            data, media_type = self._read_image(attachment)
            total_bytes += len(data)
            if total_bytes > self._config.max_total_image_bytes:
                raise QwenClientError("image_budget_exceeded", "Image payload exceeds its budget.")
            encoded = base64.b64encode(data).decode("ascii")
            content.append({"type": "text", "text": f"IMAGE_LABEL: {attachment.manifest.label}"})
            content.append(
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:{media_type};base64,{encoded}"},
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
    ) -> list[dict[str, Any]]:
        return _build_inline_messages(self._config, system_text, user_text, images)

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
            if size <= 0 or size > self._config.max_image_bytes:
                raise QwenClientError("image_budget_exceeded", "Image payload exceeds its budget.")
            data = path.read_bytes()
        except QwenClientError:
            raise
        except OSError as error:
            raise QwenClientError(
                "image_read_failed", "Image payload could not be read."
            ) from error
        if len(data) != size or len(data) > self._config.max_image_bytes:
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
    ) -> None:
        self._root = resolve_project_root(project_root)
        self._config = config
        self._async_transport = transport or _OfficialAsyncOpenAITransport(
            config, credential_provider
        )

    async def close(self) -> None:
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
    ) -> OwnedRawResponse:
        """Run one cancellable no-retry completion with an explicit remaining budget."""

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
        prompt_bytes = len(system_text.encode("utf-8")) + len(user_text.encode("utf-8"))
        if prompt_bytes > 1_048_576:
            raise QwenClientError("prompt_too_large", "Qwen prompt exceeds its budget.")
        attachments = tuple(images)
        if len(attachments) > 66:
            raise QwenClientError("image_budget_exceeded", "Image payload exceeds its budget.")
        image_ids = [item.image_id for item in attachments]
        if len(image_ids) != len(set(image_ids)):
            raise QwenClientError(
                "image_manifest_mismatch", "Inline image identities are duplicated."
            )
        messages = _build_inline_messages(
            self._config,
            system_text,
            user_text,
            attachments,
        )
        try:
            response = await self._async_transport.create_completion(
                messages=messages,
                model=self._config.expected_model,
                timeout_seconds=min(float(timeout_seconds), self._config.timeout_seconds),
                max_output_tokens=self._config.max_output_tokens,
                response_schema=deep_thaw(response_schema),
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
            raise QwenClientError("service_unavailable", "Qwen endpoint is unavailable.") from error
        return _normalize_completion_response(
            self._config,
            response,
            owner_run_id=owner_run_id,
            stage=stage,
        )


def _build_inline_messages(
    config: QwenClientConfig,
    system_text: str,
    user_text: str,
    images: tuple[InlineImageAttachment, ...],
) -> list[dict[str, Any]]:
    content: list[dict[str, Any]] = []
    total_bytes = 0
    for attachment in images:
        if len(attachment.data) > config.max_image_bytes:
            raise QwenClientError("image_budget_exceeded", "Image payload exceeds its budget.")
        total_bytes += len(attachment.data)
        if total_bytes > config.max_total_image_bytes:
            raise QwenClientError("image_budget_exceeded", "Image payload exceeds its budget.")
        encoded = base64.b64encode(attachment.data).decode("ascii")
        content.append({"type": "text", "text": f"IMAGE_LABEL: {attachment.label}"})
        content.append(
            {
                "type": "image_url",
                "image_url": {"url": f"data:{attachment.media_type};base64,{encoded}"},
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
) -> OwnedRawResponse:
    response_model = _field(response, "model")
    choices = _field(response, "choices")
    if not isinstance(choices, (list, tuple)) or len(choices) != 1:
        raise QwenClientError("invalid_completion", "Qwen endpoint returned invalid choices.")
    choice = choices[0]
    finish_reason = _field(choice, "finish_reason")
    message = _field(choice, "message")
    content = _field(message, "content")
    if not isinstance(response_model, str) or not 1 <= len(response_model) <= 256:
        raise QwenClientError("invalid_completion", "Qwen endpoint returned invalid model data.")
    if not isinstance(finish_reason, str) or not 1 <= len(finish_reason) <= 64:
        raise QwenClientError("invalid_completion", "Qwen endpoint returned invalid finish data.")
    if not isinstance(content, str) or not content:
        raise QwenClientError("invalid_completion", "Qwen endpoint returned no text content.")
    byte_count = len(content.encode("utf-8"))
    if byte_count > config.max_response_bytes:
        raise QwenClientError("response_too_large", "Qwen response exceeded its budget.")
    response_id = _field(response, "id")
    if response_id is not None and not isinstance(response_id, str):
        response_id = None
    owned = OwnedRawResponse(
        owner_run_id=owner_run_id,
        stage=stage,
        content=content,
        sha256=hashlib.sha256(content.encode("utf-8")).hexdigest(),
        utf8_bytes=byte_count,
        response_id=response_id,
        model=response_model,
        finish_reason=finish_reason,
    )
    if response_model != config.expected_model:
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


def qwen_client_config_from_settings(
    resolved: ResolvedRuntimeSettings,
    *,
    base_url: str | None = None,
) -> QwenClientConfig:
    """Build the transport contract shared by managed and external deployments."""

    vision = resolved.settings.require_vision()
    return QwenClientConfig(
        base_url=vision.base_url if base_url is None else base_url,
        expected_model=vision.model_alias,
        structured_output=vision.structured_output,
        sampling_temperature=vision.sampling_temperature,
        sampling_top_p=vision.sampling_top_p,
        sampling_top_k=vision.sampling_top_k,
        sampling_min_p=vision.sampling_min_p,
        sampling_presence_penalty=vision.sampling_presence_penalty,
        timeout_seconds=vision.request_timeout_seconds,
        max_output_tokens=vision.max_output_tokens,
        max_response_bytes=vision.max_response_bytes,
        max_image_bytes=vision.max_image_bytes,
        max_total_image_bytes=vision.max_total_image_bytes,
        transport_retries=vision.transport_retries,
        allow_remote_endpoint=vision.allow_remote_endpoint,
    )


def qwen_client_from_settings(resolved: ResolvedRuntimeSettings) -> QwenClient:
    """Create one client without reading an external credential before SDK use."""

    credential_provider: CredentialProvider | None = None
    vision = resolved.settings.require_vision()
    if vision.deployment_mode == "external":
        configured_path = vision.service_api_key_file
        if configured_path is None:
            raise ValueError("external Qwen endpoint is missing its credential path")
        credential_provider = ProjectSecretCredentialProvider(
            SecretLoader(resolved.project_paths),
            configured_path,
        )
    return QwenClient(
        project_root=resolved.project_paths.root,
        config=qwen_client_config_from_settings(resolved),
        credential_provider=credential_provider,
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
    ) -> None:
        if resolved.settings.require_vision().deployment_mode != "managed_local":
            raise ValueError("managed Qwen clients require managed-local deployment")
        if pool is None:
            from image_correction.qwen_service import managed_qwen_supervisor_pool

            pool = managed_qwen_supervisor_pool(resolved)
        self._resolved = resolved
        self._pool = pool
        self._client_context_builder = client_context_builder or self._default_client_context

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
        )

    @contextmanager
    def session(self) -> Iterator[ManagedQwenClientSession]:
        """Yield a client whose URL is derived only from its selected replica."""

        with self._pool.lease() as supervisor:
            config = qwen_client_config_from_settings(
                self._resolved,
                base_url=supervisor.base_url,
            )
            with self._client_context_builder(config) as client:
                yield ManagedQwenClientSession(supervisor=supervisor, client=client)

    @contextmanager
    def lease(self) -> Iterator[QwenClient]:
        """Expose the coupled client context expected by Qwen consumers."""

        with self.session() as session:
            yield session.client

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
        client_context_builder: AsyncManagedClientContextBuilder | None = None,
    ) -> None:
        if resolved.settings.require_vision().deployment_mode != "managed_local":
            raise ValueError("managed Qwen clients require managed-local deployment")
        self._resolved = resolved
        self._pool = pool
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
        )

    def _track_cleanup(self, task: asyncio.Task[None]) -> None:
        self._cleanup_tasks.add(task)
        task.add_done_callback(self._cleanup_tasks.discard)

    async def _release(
        self,
        context: AbstractContextManager[QwenServerSupervisor],
    ) -> None:
        await asyncio.to_thread(context.__exit__, None, None, None)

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
            try:
                await asyncio.shield(enter_task)
            except BaseException:
                pass
            else:
                release_task = asyncio.create_task(self._release(context))
                try:
                    await asyncio.shield(release_task)
                except asyncio.CancelledError:
                    self._track_cleanup(release_task)
            raise
        config = qwen_client_config_from_settings(
            self._resolved,
            base_url=supervisor.base_url,
        )
        client_context = self._client_context_builder(config)
        client_entered = False
        client_cleanup_timed_out = False
        client_cleanup_error: BaseException | None = None
        try:
            client = await client_context.__aenter__()
            client_entered = True
            yield client
        finally:
            if client_entered:
                client_cleanup_deadline = deadline - self.cleanup_reserve_seconds
                client_cleanup_remaining = client_cleanup_deadline - loop.time()
                if client_cleanup_remaining > 0:
                    try:
                        await asyncio.wait_for(
                            client_context.__aexit__(None, None, None),
                            timeout=client_cleanup_remaining,
                        )
                    except TimeoutError:
                        client_cleanup_timed_out = True
                    except BaseException as error:
                        client_cleanup_error = error
                else:
                    client_cleanup_timed_out = True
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

        while self._cleanup_tasks:
            await asyncio.gather(*tuple(self._cleanup_tasks), return_exceptions=True)


def managed_qwen_client_pool_from_settings(
    resolved: ResolvedRuntimeSettings,
    *,
    pool: QwenSupervisorPool | None = None,
    client_context_builder: ManagedClientContextBuilder | None = None,
) -> ManagedQwenClientPool:
    """Build a reusable managed client pool without starting a model process."""

    return ManagedQwenClientPool(
        resolved,
        pool=pool,
        client_context_builder=client_context_builder,
    )


def async_managed_qwen_client_pool_from_settings(
    resolved: ResolvedRuntimeSettings,
    *,
    pool: QwenSupervisorPool,
    client_context_builder: AsyncManagedClientContextBuilder | None = None,
) -> AsyncManagedQwenClientPool:
    """Build the cancellation-aware planner view over one shared managed pool."""

    return AsyncManagedQwenClientPool(
        resolved,
        pool=pool,
        client_context_builder=client_context_builder,
    )


def async_qwen_client_from_settings(resolved: ResolvedRuntimeSettings) -> AsyncQwenClient:
    """Create one async external client without eagerly reading its credential."""

    credential_provider: CredentialProvider | None = None
    vision = resolved.settings.require_vision()
    if vision.deployment_mode == "external":
        configured_path = vision.service_api_key_file
        if configured_path is None:
            raise ValueError("external Qwen endpoint is missing its credential path")
        credential_provider = ProjectSecretCredentialProvider(
            SecretLoader(resolved.project_paths),
            configured_path,
        )
    return AsyncQwenClient(
        project_root=resolved.project_paths.root,
        config=qwen_client_config_from_settings(resolved),
        credential_provider=credential_provider,
    )


class CancelledError(Exception):
    """Transport-neutral cancellation marker for injected transports."""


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
    try:
        address = ipaddress.ip_address(parsed.hostname)
    except ValueError:
        address = None
    is_loopback = address is not None and address.is_loopback
    if not is_loopback and not allow_remote_endpoint:
        raise ValueError("non-loopback base_url requires explicit authorization")
    if not is_loopback and parsed.scheme != "https":
        raise ValueError("non-loopback base_url must use HTTPS")
    path = parsed.path.rstrip("/")
    if path != "/v1":
        raise ValueError("base_url path must be exactly /v1")
    if address is not None:
        host = f"[{address.compressed}]" if address.version == 6 else address.compressed
    else:
        host = parsed.hostname.casefold()
    return urlunsplit((parsed.scheme, f"{host}:{port}", "/v1", "", ""))


def validate_loopback_base_url(base_url: str) -> str:
    """Backward-compatible strict helper for callers that require loopback."""

    return validate_base_url(base_url, allow_remote_endpoint=False)


def _is_remote_base_url(base_url: str) -> bool:
    hostname = urlsplit(base_url).hostname
    if hostname is None:
        return True
    try:
        return not ipaddress.ip_address(hostname).is_loopback
    except ValueError:
        return True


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
        value = json.loads(
            content,
            parse_constant=reject_constant,
            object_pairs_hook=unique_object,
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
