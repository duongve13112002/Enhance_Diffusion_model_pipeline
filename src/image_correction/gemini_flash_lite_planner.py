"""Bounded Gemini Flash-Lite requirement-planner transport.

The durable Gemini call ceiling is deliberately outside this module.  Callers
must wrap this provider with ``GeminiLedgerPlannerProvider`` before admitting
it to the requirement-planning service.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import re
from contextlib import suppress
from typing import Any, Literal, Protocol, cast

from google.genai import errors as genai_errors
from google.genai import types
from google.genai._gaos.lib import compat_errors as nextgen_errors
from httpx import NetworkError, TimeoutException
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    field_validator,
)

from image_correction.gemini_client_pin import gemini_retry_at, pinned_gemini_client_from_options
from image_correction.gemini_models import (
    GEMINI_REVIEWED_MODELS,
    GeminiModelKind,
    require_reviewed_gemini_model,
)
from image_correction.image_transfer import (
    ImageTransferError,
    ImageTransferSettings,
    fit_encoded_image,
)
from image_correction.planner_wire_schema import (
    project_planner_requirement_item_schema,
    project_source_selectors_schema,
)
from image_correction.requirement_ledger import (
    PLANNER_PAYLOAD_CONTRACT_VERSION,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    PlannerEscalationFailureCode,
    PlannerSourceSelector,
    RequirementPlannerPayload,
)
from image_correction.requirement_planner import (
    PlannerDeploymentMode,
    PlannerImage,
    PlannerProviderCompletion,
    PlannerProviderDescriptor,
    PlannerProviderError,
    PlannerProviderKind,
    RenderedPlannerPrompt,
    RequirementPlanningInvocation,
    provider_failure_detail,
    require_prompt_source_image,
)
from image_correction.resources import run_non_abandonable_thread
from image_correction.secrets import SecretLoader
from image_correction.vlm_providers import image_label_text
from image_correction.wait_limits import bounded_wait

# Artifact-bound: the installed ``google-genai`` SDK pin. The planner model is never pinned in
# source: it is the profile's ``model_id`` checked against ``GEMINI_REVIEWED_MODELS``.
GEMINI_PLANNER_RUNTIME_REVISION: Literal["google-genai-2.23.0"] = "google-genai-2.23.0"
_ALLOWED_SOURCE_MEDIA_TYPES = frozenset({"image/png", "image/jpeg", "image/webp"})
_LOGGER = logging.getLogger(__name__)
_BAD_REQUEST_TYPE = "type.googleapis.com/google.rpc.BadRequest"
_SCHEMA_FIELD_PATH = re.compile(
    r"(?:generation_config|generationConfig)\."
    r"(?:response_schema|responseSchema|response_json_schema|responseJsonSchema)"
    r"(?:\.(?:properties\[[0-9]{1,2}\]|any_of\[[0-9]{1,2}\]|required\[[0-9]{1,2}\]|"
    r"value|items|type|enum|minimum|maximum|pattern|min_length|max_length|"
    r"max_items|min_items|additional_properties|property_ordering|nullable|default|"
    r"contract_version|stage|requirements|coverage_complete|unresolved_reasons|"
    r"kind|text|source_excerpt|source_start|source_end|source_locator|"
    r"depends_on_indices|depends_on|segment|excerpt|non_visual))*"
)


class GeminiFlashLitePlannerSettings(BaseModel):
    """Validated cloud transport settings with no credential value."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    # Artifact-bound: a reviewed text model (``GEMINI_REVIEWED_MODELS``); the profile's
    # ``gemini.approved_models`` is enforced on the runtime settings before this is built.
    model_id: StrictStr
    secret_path: str = Field(min_length=1, max_length=512)
    timeout_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    max_response_bytes: StrictInt = Field(ge=1)
    sampling_temperature: StrictFloat | None = Field(ge=0.0, le=2.0)
    response_format_mode: Literal["provider_json_schema", "prompt_only"]
    max_output_tokens: StrictInt = Field(ge=1)
    image_transfer: ImageTransferSettings
    # Decision 479: the profile's ``trust_env`` (proxy and CA environment variables), no default.
    trust_env: StrictBool

    @field_validator("model_id")
    @classmethod
    def require_reviewed_text_model(cls, value: str) -> str:
        require_reviewed_gemini_model(
            value,
            approved=GEMINI_REVIEWED_MODELS,
            kind=GeminiModelKind.TEXT,
            what="Gemini planner model_id",
        )
        return value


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


# Protocol-bound: the Gemini planner is the one backend of its role (decision 1011); the retired
# fallback position (decision 319(4)) no longer exists.
GeminiPlannerPosition = Literal["primary"]
# The attempts the planner may issue: a normal call and, when the profile allows it, one repair.
GEMINI_POSITION_ATTEMPTS: dict[GeminiPlannerPosition, frozenset[PlannerAttemptKind]] = {
    "primary": frozenset({PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR}),
}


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
        position: GeminiPlannerPosition,
        client_factory: GeminiClientFactory | None = None,
    ) -> None:
        if position not in GEMINI_POSITION_ATTEMPTS:
            raise ValueError("Gemini planner position must be primary")
        if not isinstance(settings, GeminiFlashLitePlannerSettings):
            raise TypeError("settings must be GeminiFlashLitePlannerSettings")
        if not isinstance(descriptor, PlannerProviderDescriptor):
            raise TypeError("descriptor must be PlannerProviderDescriptor")
        _validate_descriptor(descriptor, settings)
        self._settings = settings
        self._position = position
        self._secret_loader = secret_loader
        self.descriptor = descriptor
        self._client_factory = client_factory or cast(
            GeminiClientFactory, pinned_gemini_client_from_options
        )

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

        source = _validate_request(invocation, prompt, attempt, self._position)
        picture: list[types.Part] = []
        if source is not None:
            try:
                sent = await run_non_abandonable_thread(
                    fit_encoded_image, source.data, source.media_type, self._settings.image_transfer
                )
            except ImageTransferError as error:
                raise PlannerProviderError(
                    PlannerAttemptOutcome.PROVIDER_FAILURE,
                    provider_detail=provider_failure_detail(error),
                    request_sent=False,
                ) from None
            picture = [
                types.Part.from_text(text=image_label_text(source.label)),
                types.Part.from_bytes(data=sent.data, mime_type=sent.media_type),
            ]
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
            http_options = _http_options(effective_timeout, trust_env=self._settings.trust_env)
            client = self._client_factory(api_key=loaded.value, http_options=http_options)
            response = await asyncio.wait_for(
                client.aio.models.generate_content(
                    model=self._settings.model_id,
                    contents=types.Content(
                        role="user",
                        parts=[
                            types.Part.from_text(text=prompt.user_text),
                            *picture,
                        ],
                    ),
                    config=types.GenerateContentConfig(
                        system_instruction=prompt.system_text,
                        response_mime_type=(
                            "application/json"
                            if self._settings.response_format_mode == "provider_json_schema"
                            else None
                        ),
                        # The Developer API accepts a documented JSON Schema
                        # subset. Keep the complete Pydantic contract for local
                        # validation after generation.
                        response_json_schema=(
                            (
                                _project_provider_json_schema(prompt.response_schema, {})
                                if prompt.wire_revision == "v16"
                                or prompt.inventories
                                or prompt.anchor_roles
                                else _provider_response_json_schema()
                            )
                            if self._settings.response_format_mode == "provider_json_schema"
                            else None
                        ),
                        temperature=self._settings.sampling_temperature,
                        max_output_tokens=self._settings.max_output_tokens,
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
            retry_at = gemini_retry_at(error) if code == 429 else None
            _LOGGER.warning(
                "gemini_planner_http_failure http_status=%s schema_field=%s rejection_kind=%s",
                code,
                _safe_schema_field_violation(error) if code == 400 else "unavailable",
                _safe_api_rejection_kind(error) if code == 400 else "unavailable",
            )
            raise PlannerProviderError(
                _api_error_outcome(error),
                # Provider 5xx responses may occur after dispatch; absent an
                # idempotency contract they are ambiguous and cannot retry.
                retry_safe=code == 429,
                retry_at=retry_at,
            ) from None
        except NetworkError:
            _LOGGER.warning("gemini_planner_network_failure")
            raise PlannerProviderError(PlannerAttemptOutcome.PROVIDER_FAILURE) from None
        except asyncio.CancelledError:
            raise
        except Exception:
            _LOGGER.warning("gemini_planner_local_failure")
            raise PlannerProviderError(PlannerAttemptOutcome.PROVIDER_FAILURE) from None
        finally:
            if client is not None:
                if deadline is None:
                    await _close_client(client)
                else:
                    # An exhausted budget still starts the close and cancels it at its first
                    # suspension (asyncio.timeout(0)); skipping it leaves the client open and
                    # asyncio.wait_for with a timeout <= 0 cancels the close before it starts.
                    cleanup_remaining = max(deadline - asyncio.get_running_loop().time(), 0.0)
                    try:
                        async with asyncio.timeout(cleanup_remaining):
                            await _close_client(client)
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
    if descriptor.provider_kind is not PlannerProviderKind.GEMINI:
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
    position: GeminiPlannerPosition,
) -> PlannerImage | None:
    """Validate the request and return the SOURCE image to send, or ``None`` if text-only."""

    if not isinstance(invocation, RequirementPlanningInvocation):
        raise TypeError("invocation must be RequirementPlanningInvocation")
    if not isinstance(prompt, RenderedPlannerPrompt):
        raise TypeError("prompt must be RenderedPlannerPrompt")
    if attempt not in GEMINI_POSITION_ATTEMPTS[position]:
        raise ValueError(f"Gemini Flash-Lite planner does not accept {attempt.value} as {position}")
    if prompt.stage != "requirement_planning" or not isinstance(prompt.response_schema, dict):
        raise ValueError("Gemini Flash-Lite planner prompt binding is invalid")
    source = require_prompt_source_image(invocation, prompt)
    if source is not None and source.media_type not in _ALLOWED_SOURCE_MEDIA_TYPES:
        raise ValueError("Gemini Flash-Lite planner source media type is unsupported")
    return source


_CURRENT_PROVIDER_JSON_SCHEMA_KEYWORDS = frozenset(
    {
        "$defs",
        "$ref",
        "type",
        "title",
        "description",
        "enum",
        "items",
        # Documented in the responseJsonSchema subset (tuples); the full audit plan's boxes use it
        # (decision 555), and no schema that was accepted before carries it.
        "prefixItems",
        "maxItems",
        "minimum",
        "maximum",
        "anyOf",
        "properties",
        "additionalProperties",
        "required",
    }
)
# ``minItems`` is local-only too: the merged reply schema fixes the array length with it, and the
# stage's strict parser re-enforces the exact id set (``maxItems`` stays on the wire).
_LOCAL_ONLY_SCHEMA_KEYWORDS = frozenset(
    {"default", "minLength", "maxLength", "pattern", "minItems"}
)


def _provider_response_json_schema() -> dict[str, Any]:
    """Project the local contract into the documented JSON Schema subset."""

    schema = RequirementPlannerPayload.model_json_schema()
    # Replays can read historical payloads. Active schemas use the current contract.
    schema["properties"]["contract_version"] = {
        "type": "string",
        "const": PLANNER_PAYLOAD_CONTRACT_VERSION,
    }
    schema["required"] = [
        "contract_version",
        "stage",
        "requirements",
        "non_visual",
        "coverage_complete",
        "source_selectors",
    ]
    # R-260 (wire v7): an optional property, not a nullable one, so the projection carries no
    # null alternative; absent means the prompt is clear.
    schema["properties"]["clarification"] = {"$ref": "#/$defs/PlannerClarification"}
    definitions = schema.get("$defs", {})
    if not isinstance(definitions, dict):
        raise ValueError("Gemini planner schema definitions must be an object")
    non_visual = definitions["PlannerNonVisualItem"]["properties"]
    for name in ("left_context", "right_context"):
        del non_visual[name]
    item = definitions["PlannerRequirementItem"]["properties"]
    schema["properties"]["source_selectors"] = project_source_selectors_schema(
        item["segment"], item["excerpt"]
    )
    del definitions[PlannerSourceSelector.__name__]
    definitions["PlannerRequirementItem"] = project_planner_requirement_item_schema(
        item["segment"], item["excerpt"]
    )
    return _project_provider_json_schema(schema, definitions)


def _project_provider_json_schema(
    schema: object,
    definitions: dict[str, Any],
) -> dict[str, Any]:
    if not isinstance(schema, dict):
        raise ValueError("Gemini planner schema node must be an object")
    if "$ref" in schema:
        reference = schema["$ref"]
        if set(schema) != {"$ref"}:
            raise ValueError("Gemini planner schema reference has siblings")
        if (
            not isinstance(reference, str)
            or not reference.startswith("#/$defs/")
            or reference.removeprefix("#/$defs/") not in definitions
        ):
            raise ValueError("Gemini planner schema reference is invalid")
        return {"$ref": reference}
    projected: dict[str, Any] = {}
    for keyword, value in schema.items():
        if keyword == "const":
            if type(value) is int and not {"enum", "minimum", "maximum"} & set(schema):
                # An integer constant (the audit placement reply's ``required_total``) becomes a
                # one-value range: ``enum`` is documented for strings, the bounds for integers.
                projected["minimum"] = value
                projected["maximum"] = value
            elif not isinstance(value, str) or "enum" in schema:
                raise ValueError("Gemini planner schema constant must be a string")
            else:
                projected["enum"] = [value]
        elif keyword in _LOCAL_ONLY_SCHEMA_KEYWORDS:
            # These constraints remain enforced by RequirementPlannerPayload.
            continue
        elif keyword not in _CURRENT_PROVIDER_JSON_SCHEMA_KEYWORDS:
            raise ValueError("Gemini planner schema contains an unsupported keyword")
        elif keyword in {"properties", "$defs"}:
            if not isinstance(value, dict):
                raise ValueError("Gemini planner schema map must be an object")
            projected[keyword] = {
                name: _project_provider_json_schema(child, definitions)
                for name, child in value.items()
            }
        elif keyword == "items":
            projected[keyword] = _project_provider_json_schema(value, definitions)
        elif keyword in {"anyOf", "prefixItems"}:
            if not isinstance(value, list):
                raise ValueError("Gemini planner schema alternatives must be an array")
            projected[keyword] = [
                _project_provider_json_schema(child, definitions) for child in value
            ]
        elif keyword == "additionalProperties":
            if value is not False:
                raise ValueError("Gemini planner schema must forbid additional properties")
            projected[keyword] = False
        else:
            projected[keyword] = value
    return projected


def _http_options(timeout_seconds: float, *, trust_env: bool) -> types.HttpOptions:
    """Return the inspected SDK's explicit single-attempt transport policy; ``trust_env`` is the
    profile value (decision 479) the pinned client reads back from both argument dicts."""

    return types.HttpOptions(
        timeout=int(bounded_wait(timeout_seconds) * 1000),
        # In google-genai 2.23.0, retry_args() maps attempts=1 to
        # tenacity.stop_after_attempt(1), including for retryable statuses.
        retry_options=types.HttpRetryOptions(attempts=1),
        client_args={"follow_redirects": False, "trust_env": trust_env},
        async_client_args={"follow_redirects": False, "trust_env": trust_env},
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
    if finish_reason == "MAX_TOKENS":
        raise PlannerProviderError(
            PlannerAttemptOutcome.RESPONSE_FAILURE,
            escalation_failure_code=PlannerEscalationFailureCode.OUTPUT_TRUNCATED,
        )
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


def _safe_schema_field_violation(error: object) -> str:
    """Extract only a fixed-vocabulary schema path, never provider message text."""

    payload = getattr(error, "details", None)
    if payload is None:
        payload = getattr(error, "body", None)
    if not isinstance(payload, dict):
        return "unavailable"
    status = payload.get("error", payload)
    if not isinstance(status, dict):
        return "unavailable"
    details = status.get("details")
    if not isinstance(details, list):
        return "unavailable"
    for detail in details[:8]:
        if not isinstance(detail, dict) or detail.get("@type") != _BAD_REQUEST_TYPE:
            continue
        violations = detail.get("fieldViolations")
        if not isinstance(violations, list):
            continue
        for violation in violations[:8]:
            if not isinstance(violation, dict):
                continue
            field = violation.get("field")
            if (
                isinstance(field, str)
                and len(field) <= 192
                and _SCHEMA_FIELD_PATH.fullmatch(field) is not None
            ):
                return field
    return "unavailable"


def _safe_api_rejection_kind(error: object) -> str:
    """Use structured field violations only; never interpret provider error prose."""

    return (
        "schema_field_violation"
        if _safe_schema_field_violation(error) != "unavailable"
        else "unavailable"
    )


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
