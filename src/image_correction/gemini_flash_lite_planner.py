"""Bounded Gemini Flash-Lite requirement-planner transport.

The durable Gemini call ceiling is deliberately outside this module.  Callers
must wrap this provider with ``GeminiLedgerPlannerProvider`` before admitting
it to the requirement-planning service.
"""

from __future__ import annotations

import asyncio
import hashlib
from contextlib import suppress
from typing import Any, Literal, Protocol, cast

from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from google.genai._gaos.lib import compat_errors as nextgen_errors
from httpx import NetworkError, TimeoutException
from pydantic import BaseModel, ConfigDict, Field, StrictFloat, StrictInt

from image_correction.requirement_ledger import (
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    RequirementPlannerPayload,
)
from image_correction.requirement_planner import (
    MAX_PLANNER_RESPONSE_BYTES,
    PlannerDeploymentMode,
    PlannerProviderCompletion,
    PlannerProviderDescriptor,
    PlannerProviderError,
    PlannerProviderKind,
    RenderedPlannerPrompt,
    RequirementPlanningInvocation,
)
from image_correction.resources import run_non_abandonable_thread
from image_correction.secrets import SecretLoader

GEMINI_FLASH_LITE_PLANNER_MODEL: Literal["gemini-3.1-flash-lite"] = "gemini-3.1-flash-lite"
GEMINI_PLANNER_RUNTIME_REVISION: Literal["google-genai-2.23.0"] = "google-genai-2.23.0"
_ALLOWED_SOURCE_MEDIA_TYPES = frozenset({"image/png", "image/jpeg", "image/webp"})


class GeminiFlashLitePlannerSettings(BaseModel):
    """Validated cloud transport settings with no credential value."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    model_id: Literal["gemini-3.1-flash-lite"] = GEMINI_FLASH_LITE_PLANNER_MODEL
    secret_path: str = Field(default=".secrets/gemini.api-key", min_length=1, max_length=512)
    timeout_seconds: StrictFloat = Field(default=120.0, gt=0.0, le=600.0)
    max_response_bytes: StrictInt = Field(
        default=MAX_PLANNER_RESPONSE_BYTES,
        ge=1,
        le=MAX_PLANNER_RESPONSE_BYTES,
    )


class _AsyncModels(Protocol):
    async def generate_content(self, **kwargs: Any) -> Any: ...


class _AsyncClient(Protocol):
    @property
    def models(self) -> _AsyncModels: ...

    async def aclose(self) -> None: ...


class _GeminiClient(Protocol):
    @property
    def aio(self) -> _AsyncClient: ...

    def close(self) -> None: ...


class GeminiClientFactory(Protocol):
    def __call__(
        self,
        *,
        api_key: str,
        http_options: types.HttpOptions,
    ) -> _GeminiClient: ...


class GeminiFlashLitePlannerProvider:
    """One no-retry Flash-Lite generation request behind ``PlannerProvider``."""

    def __init__(
        self,
        settings: GeminiFlashLitePlannerSettings,
        secret_loader: SecretLoader,
        descriptor: PlannerProviderDescriptor,
        *,
        client_factory: GeminiClientFactory | None = None,
    ) -> None:
        if not isinstance(settings, GeminiFlashLitePlannerSettings):
            raise TypeError("settings must be GeminiFlashLitePlannerSettings")
        if not isinstance(descriptor, PlannerProviderDescriptor):
            raise TypeError("descriptor must be PlannerProviderDescriptor")
        _validate_descriptor(descriptor, settings)
        self._settings = settings
        self._secret_loader = secret_loader
        self.descriptor = descriptor
        self._client_factory = client_factory or cast(GeminiClientFactory, genai.Client)

    def __repr__(self) -> str:
        return (
            "GeminiFlashLitePlannerProvider("
            f"provider_id={self.descriptor.provider_id!r}, "
            f"model_id={self._settings.model_id!r}, secret_loader=<redacted>)"
        )

    async def complete(
        self,
        *,
        invocation: RequirementPlanningInvocation,
        prompt: RenderedPlannerPrompt,
        attempt: PlannerAttemptKind,
        deadline: float | None = None,
        work_deadline: float | None = None,
    ) -> PlannerProviderCompletion:
        """Issue one bounded request and return only validated text content.

        This raw provider intentionally does not reserve a budget itself.  The
        ``GeminiLedgerPlannerProvider`` wrapper atomically claims the one
        permitted transport attempt before this method is reached.
        """

        _validate_request(invocation, prompt, attempt)
        remaining = (
            self._settings.timeout_seconds
            if work_deadline is None
            else work_deadline - asyncio.get_running_loop().time()
        )
        if remaining <= 0:
            raise PlannerProviderError(PlannerAttemptOutcome.DEADLINE_EXCEEDED)
        effective_timeout = min(self._settings.timeout_seconds, remaining)
        client: _GeminiClient | None = None
        try:
            loaded = self._secret_loader.load(self._settings.secret_path)
            http_options = _http_options(effective_timeout)
            client = self._client_factory(api_key=loaded.value, http_options=http_options)
            response = await asyncio.wait_for(
                client.aio.models.generate_content(
                    model=self._settings.model_id,
                    contents=types.Content(
                        role="user",
                        parts=[
                            types.Part.from_text(text=prompt.user_text),
                            types.Part.from_bytes(
                                data=invocation.source_image.data,
                                mime_type=invocation.source_image.media_type,
                            ),
                        ],
                    ),
                    config=types.GenerateContentConfig(
                        system_instruction=prompt.system_text,
                        response_mime_type="application/json",
                        # The pinned SDK normalizes Pydantic literals, nullable fields and
                        # local references into the provider's supported Schema dialect.
                        # Passing model_json_schema() through response_json_schema leaves
                        # JSON Schema keywords unconverted and the provider may reject it.
                        response_schema=RequirementPlannerPayload,
                        candidate_count=1,
                        temperature=0.0,
                        automatic_function_calling=types.AutomaticFunctionCallingConfig(
                            disable=True
                        ),
                        http_options=http_options,
                    ),
                ),
                timeout=effective_timeout,
            )
            content = _response_content(response, self._settings.max_response_bytes)
            return PlannerProviderCompletion(
                provider_id=self.descriptor.provider_id,
                model_id=self.descriptor.model_id,
                content=content,
                sha256=hashlib.sha256(content.encode("utf-8")).hexdigest(),
            )
        except PlannerProviderError:
            raise
        except (TimeoutError, TimeoutException):
            raise PlannerProviderError(PlannerAttemptOutcome.DEADLINE_EXCEEDED) from None
        except (genai_errors.APIError, nextgen_errors.APIError) as error:
            code = _api_error_status_code(error)
            raise PlannerProviderError(
                _api_error_outcome(error),
                # Provider 5xx responses may occur after dispatch; absent an
                # idempotency contract they are ambiguous and cannot retry.
                retry_safe=code == 429,
            ) from None
        except NetworkError:
            raise PlannerProviderError(PlannerAttemptOutcome.PROVIDER_FAILURE) from None
        except asyncio.CancelledError:
            raise
        except Exception:
            raise PlannerProviderError(PlannerAttemptOutcome.PROVIDER_FAILURE) from None
        finally:
            if client is not None:
                if deadline is None:
                    await _close_client(client)
                else:
                    cleanup_remaining = deadline - asyncio.get_running_loop().time()
                    if cleanup_remaining <= 0:
                        current_task = asyncio.current_task()
                        if current_task is None or not current_task.cancelling():
                            raise PlannerProviderError(PlannerAttemptOutcome.DEADLINE_EXCEEDED)
                    else:
                        try:
                            await asyncio.wait_for(
                                _close_client(client),
                                timeout=cleanup_remaining,
                            )
                        except TimeoutError:
                            current_task = asyncio.current_task()
                            if current_task is None or not current_task.cancelling():
                                raise PlannerProviderError(
                                    PlannerAttemptOutcome.DEADLINE_EXCEEDED
                                ) from None


def _validate_descriptor(
    descriptor: PlannerProviderDescriptor,
    settings: GeminiFlashLitePlannerSettings,
) -> None:
    if descriptor.provider_kind is not PlannerProviderKind.GEMINI_FLASH_LITE:
        raise ValueError("Gemini Flash-Lite planner provider kind is required")
    if descriptor.model_id != settings.model_id:
        raise ValueError("Gemini Flash-Lite planner model binding is invalid")
    if descriptor.deployment_mode is not PlannerDeploymentMode.CLOUD_HOSTED:
        raise ValueError("Gemini Flash-Lite planner must declare cloud-hosted deployment")
    if not descriptor.production_eligible:
        raise ValueError("Gemini Flash-Lite planner must be production eligible")


def _validate_request(
    invocation: RequirementPlanningInvocation,
    prompt: RenderedPlannerPrompt,
    attempt: PlannerAttemptKind,
) -> None:
    if not isinstance(invocation, RequirementPlanningInvocation):
        raise TypeError("invocation must be RequirementPlanningInvocation")
    if not isinstance(prompt, RenderedPlannerPrompt):
        raise TypeError("prompt must be RenderedPlannerPrompt")
    if attempt is not PlannerAttemptKind.FALLBACK:
        raise ValueError("Gemini Flash-Lite planner is permitted only for fallback")
    if (
        prompt.stage != "requirement_planning"
        or not prompt.include_source_image
        or not isinstance(prompt.response_schema, dict)
    ):
        raise ValueError("Gemini Flash-Lite planner prompt binding is invalid")
    if invocation.source_image.media_type not in _ALLOWED_SOURCE_MEDIA_TYPES:
        raise ValueError("Gemini Flash-Lite planner source media type is unsupported")


def _http_options(timeout_seconds: float) -> types.HttpOptions:
    """Return the inspected SDK's explicit single-attempt transport policy."""

    return types.HttpOptions(
        timeout=int(timeout_seconds * 1000),
        # In google-genai 2.23.0, retry_args() maps attempts=1 to
        # tenacity.stop_after_attempt(1), including for retryable statuses.
        retry_options=types.HttpRetryOptions(attempts=1),
        client_args={"follow_redirects": False},
        async_client_args={"follow_redirects": False},
    )


def _response_content(response: object, max_response_bytes: int) -> str:
    feedback = _field(response, "prompt_feedback")
    if _field(feedback, "block_reason") is not None:
        raise PlannerProviderError(PlannerAttemptOutcome.SAFETY_BLOCKED)
    candidates = _field(response, "candidates")
    if not isinstance(candidates, list) or len(candidates) != 1:
        raise PlannerProviderError(PlannerAttemptOutcome.RESPONSE_FAILURE)
    candidate = candidates[0]
    finish_reason = _enum_value(_field(candidate, "finish_reason"))
    if finish_reason in {"SAFETY", "RECITATION", "PROHIBITED_CONTENT"}:
        raise PlannerProviderError(PlannerAttemptOutcome.SAFETY_BLOCKED)
    if finish_reason not in {None, "STOP"}:
        raise PlannerProviderError(PlannerAttemptOutcome.RESPONSE_FAILURE)
    content = _field(candidate, "content")
    parts = _field(content, "parts")
    if not isinstance(parts, list) or len(parts) != 1:
        raise PlannerProviderError(PlannerAttemptOutcome.RESPONSE_FAILURE)
    text = _field(parts[0], "text")
    if not isinstance(text, str) or not text:
        raise PlannerProviderError(PlannerAttemptOutcome.RESPONSE_FAILURE)
    if len(text.encode("utf-8")) > max_response_bytes:
        raise PlannerProviderError(PlannerAttemptOutcome.RESPONSE_FAILURE)
    return text


def _api_error_outcome(error: object) -> PlannerAttemptOutcome:
    code = _api_error_status_code(error)
    if code in {408, 504}:
        return PlannerAttemptOutcome.DEADLINE_EXCEEDED
    if code == 429:
        return PlannerAttemptOutcome.RATE_LIMITED
    return PlannerAttemptOutcome.PROVIDER_FAILURE


def _api_error_status_code(error: object) -> int | None:
    for attribute in ("code", "status_code"):
        value = getattr(error, attribute, None)
        if type(value) is int and 100 <= value <= 599:
            return value
    response = getattr(error, "response", None)
    value = getattr(response, "status_code", None)
    if type(value) is int and 100 <= value <= 599:
        return value
    return None


def _field(value: object, name: str) -> Any:
    if isinstance(value, dict):
        return value.get(name)
    return getattr(value, name, None)


def _enum_value(value: object) -> str | None:
    raw = getattr(value, "value", value)
    return raw if isinstance(raw, str) else None


async def _close_client(client: _GeminiClient) -> None:
    try:
        await client.aio.aclose()
    except Exception:
        pass
    finally:
        with suppress(Exception):
            await run_non_abandonable_thread(client.close)
