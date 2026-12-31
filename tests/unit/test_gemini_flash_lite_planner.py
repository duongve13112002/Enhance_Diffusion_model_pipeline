"""Strict no-network tests for the Gemini Flash-Lite planner transport."""

from __future__ import annotations

import asyncio
import base64
import copy
import hashlib
import inspect
import io
import json
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any, Literal

import httpx
import pytest
from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from PIL import Image

from image_correction.gemini_flash_lite_planner import (
    GEMINI_PLANNER_RUNTIME_REVISION,
    GeminiFlashLitePlannerProvider,
    GeminiFlashLitePlannerSettings,
    _project_provider_json_schema,
    _provider_response_json_schema,
    _safe_api_rejection_kind,
    _safe_schema_field_violation,
)
from image_correction.gemini_requirement_provider import GeminiLedgerPlannerProvider
from image_correction.requirement_ledger import (
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    PlannerEscalationFailureCode,
    RequirementPlannerPayload,
)
from image_correction.requirement_planner import (
    PlannerDeploymentMode,
    PlannerProviderDescriptor,
    PlannerProviderError,
    PlannerProviderKind,
    PlannerServiceDecision,
    render_requirement_planner_prompt,
)
from image_correction.secrets import LoadedSecret
from tests.config_factories import (
    GEMINI_FLASH_LITE_PLANNER_MODEL,
    make_gemini_planner_settings,
    make_requirement_planner_service,
)
from tests.sqlite_support import TEST_SQLITE_POLICY
from tests.unit.test_requirement_planner import invocation, valid_payload

DUMMY_KEY = "unit-test-planner-key-never-sent"

# Google responseJsonSchema subset, https://ai.google.dev/api/generate-content#GenerationConfig.
_JSON_SCHEMA_FIELDS = frozenset(
    {
        "$id",
        "$defs",
        "$ref",
        "$anchor",
        "type",
        "format",
        "title",
        "description",
        "enum",
        "items",
        "prefixItems",
        "minItems",
        "maxItems",
        "minimum",
        "maximum",
        "anyOf",
        "oneOf",
        "properties",
        "additionalProperties",
        "required",
        "propertyOrdering",
    }
)


def _schema_wire_field_names(schema: dict[str, Any]) -> set[str]:
    fields = set(schema)
    for name, value in schema.items():
        if name in {"properties", "$defs"}:
            assert isinstance(value, dict)
            for child in value.values():
                fields.update(_schema_wire_field_names(child))
        elif name == "items":
            assert isinstance(value, dict)
            fields.update(_schema_wire_field_names(value))
        elif name in {"anyOf", "oneOf", "prefixItems"}:
            assert isinstance(value, list)
            for child in value:
                fields.update(_schema_wire_field_names(child))
    return fields


def descriptor(*, model_id: str = GEMINI_FLASH_LITE_PLANNER_MODEL) -> PlannerProviderDescriptor:
    return PlannerProviderDescriptor(
        provider_id="gemini-flash-lite-planner",
        provider_kind=PlannerProviderKind.GEMINI,
        model_id=model_id,
        deployment_mode=PlannerDeploymentMode.CLOUD_HOSTED,
        production_eligible=True,
        structured_repair=True,
        cloud_first=True,
        local_runtime=False,
        credential_ref="gemini-service-key",
    )


class FakeSecretLoader:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.calls = 0

    def load(self, path: str) -> LoadedSecret:
        self.calls += 1
        assert path == ".secrets/gemini.api-key"
        if self.fail:
            raise RuntimeError(DUMMY_KEY)
        return LoadedSecret(DUMMY_KEY)


@dataclass
class FakePart:
    text: str | None = None


@dataclass
class FakeContent:
    parts: list[FakePart] | None = None


@dataclass
class FakeCandidate:
    content: FakeContent | None = None
    finish_reason: object | None = "STOP"


@dataclass
class FakeFeedback:
    block_reason: object | None = None


@dataclass
class FakeResponse:
    candidates: list[FakeCandidate] | None = None
    prompt_feedback: FakeFeedback | None = None


def response(text: str = '{"contract_version":"1"}') -> FakeResponse:
    return FakeResponse(
        candidates=[FakeCandidate(content=FakeContent(parts=[FakePart(text=text)]))]
    )


class FakeModels:
    def __init__(self, result: object, *, failure: BaseException | None = None) -> None:
        self.result = result
        self.failure = failure
        self.calls: list[dict[str, Any]] = []

    async def generate_content(self, **kwargs: Any) -> object:
        self.calls.append(kwargs)
        if self.failure is not None:
            raise self.failure
        return self.result


class FakeAsyncClient:
    def __init__(self, models: FakeModels) -> None:
        self.models = models
        self.closed = False

    async def aclose(self) -> None:
        self.closed = True


class FakeClient:
    def __init__(self, models: FakeModels) -> None:
        self.aio = FakeAsyncClient(models)
        self.closed = False

    def close(self) -> None:
        self.closed = True


class FakeClientFactory:
    def __init__(self, models: FakeModels) -> None:
        self.models = models
        self.keys: list[str] = []
        self.http_options: list[types.HttpOptions] = []
        self.clients: list[FakeClient] = []

    def __call__(self, *, api_key: str, http_options: types.HttpOptions) -> FakeClient:
        self.keys.append(api_key)
        self.http_options.append(http_options)
        client = FakeClient(self.models)
        self.clients.append(client)
        return client


def provider(
    models: FakeModels,
    *,
    loader: FakeSecretLoader | None = None,
    settings: GeminiFlashLitePlannerSettings | None = None,
    provider_descriptor: PlannerProviderDescriptor | None = None,
) -> tuple[GeminiFlashLitePlannerProvider, FakeClientFactory, FakeSecretLoader]:
    actual_loader = loader or FakeSecretLoader()
    factory = FakeClientFactory(models)
    return (
        GeminiFlashLitePlannerProvider(
            settings
            or make_gemini_planner_settings(
                response_format_mode="provider_json_schema", max_output_tokens=8192
            ),
            actual_loader,  # type: ignore[arg-type]
            provider_descriptor or descriptor(),
            client_factory=factory,
            position="primary",
        ),
        factory,
        actual_loader,
    )


def planner_prompt() -> tuple[Any, Any]:
    work = invocation("flash-lite-transport")
    return work, render_requirement_planner_prompt(
        work,
        attempt=PlannerAttemptKind.NORMAL,
        previous_content=None,
        include_source_image=True,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(("position", "refused"), [("primary", PlannerAttemptKind.FALLBACK)])
async def test_the_adapter_refuses_an_attempt_its_position_does_not_issue(
    position: str, refused: PlannerAttemptKind
) -> None:
    loader = FakeSecretLoader()
    factory = FakeClientFactory(FakeModels([]))
    transport = GeminiFlashLitePlannerProvider(
        make_gemini_planner_settings(
            response_format_mode="provider_json_schema", max_output_tokens=8192
        ),
        loader,  # type: ignore[arg-type]
        descriptor(),
        client_factory=factory,
        position=position,  # type: ignore[arg-type]
    )
    work, prompt = planner_prompt()
    with pytest.raises(ValueError, match=f"does not accept {refused.value} as {position}"):
        await transport.complete(invocation=work, prompt=prompt, attempt=refused)
    assert loader.calls == 0 and factory.clients == []


def test_installed_sdk_surface_and_single_attempt_policy_match_transport() -> None:
    assert genai.__version__ == "2.23.0"
    assert GEMINI_PLANNER_RUNTIME_REVISION == "google-genai-2.23.0"
    assert "model" in inspect.signature(genai.models.AsyncModels.generate_content).parameters
    assert "contents" in inspect.signature(genai.models.AsyncModels.generate_content).parameters
    assert types.HttpRetryOptions(attempts=1).attempts == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("value", [False, True])
async def test_the_profile_trust_env_reaches_both_transport_argument_dictionaries(
    value: bool,
) -> None:
    work, prompt = planner_prompt()
    transport, factory, _ = provider(
        FakeModels(response()),
        settings=make_gemini_planner_settings(
            response_format_mode="provider_json_schema", max_output_tokens=8192, trust_env=value
        ),
    )

    await transport.complete(invocation=work, prompt=prompt, attempt=PlannerAttemptKind.NORMAL)

    (options,) = factory.http_options
    assert options.client_args == {"follow_redirects": False, "trust_env": value}
    assert options.async_client_args == {"follow_redirects": False, "trust_env": value}


@pytest.mark.asyncio
async def test_async_generate_content_uses_inline_source_schema_system_text_and_cleanup() -> None:
    work, prompt = planner_prompt()
    transport, factory, loader = provider(FakeModels(response()))

    completion = await transport.complete(
        invocation=work,
        prompt=prompt,
        attempt=PlannerAttemptKind.NORMAL,
    )

    assert completion.content == '{"contract_version":"1"}'
    assert completion.provider_id == transport.descriptor.provider_id
    assert completion.model_id == GEMINI_FLASH_LITE_PLANNER_MODEL
    assert loader.calls == 1 and factory.keys == [DUMMY_KEY]
    assert all(client.closed and client.aio.closed for client in factory.clients)
    call = factory.models.calls[0]
    assert call["model"] == GEMINI_FLASH_LITE_PLANNER_MODEL
    content = call["contents"]
    assert content.parts is not None and len(content.parts) == 3
    assert content.parts[0].text == prompt.user_text
    assert content.parts[1].text == "IMAGE_LABEL: SOURCE"
    assert content.parts[2].inline_data is not None
    assert content.parts[2].inline_data.data == work.source_image.data
    assert content.parts[2].inline_data.mime_type == work.source_image.media_type
    config = call["config"]
    assert config.system_instruction == prompt.system_text
    assert config.response_mime_type == "application/json"
    assert config.response_schema is None
    assert config.response_json_schema == _provider_response_json_schema()
    assert config.automatic_function_calling is not None
    assert config.automatic_function_calling.disable is True
    assert config.candidate_count is None and config.temperature is None
    assert config.max_output_tokens == 8192
    assert config.tools is None and config.cached_content is None
    assert config.http_options is not None
    assert config.http_options.retry_options is not None
    assert config.http_options.retry_options.attempts == 1
    assert config.http_options.timeout == 120_000


@pytest.mark.asyncio
async def test_configured_max_output_tokens_reaches_generate_content_config() -> None:
    work, prompt = planner_prompt()
    models = FakeModels(response())
    transport, _, _ = provider(
        models,
        settings=make_gemini_planner_settings(
            response_format_mode="provider_json_schema", max_output_tokens=3072
        ),
    )

    await transport.complete(invocation=work, prompt=prompt, attempt=PlannerAttemptKind.NORMAL)

    assert models.calls[0]["config"].max_output_tokens == 3072


def test_max_output_tokens_has_no_source_ceiling() -> None:
    """Decision 315: the output budget is a profile value; the provider enforces its own limit."""

    settings = make_gemini_planner_settings(
        response_format_mode="provider_json_schema", max_output_tokens=65_537
    )
    assert settings.max_output_tokens == 65_537


@pytest.mark.parametrize("bad", [0, -1, True, 8192.0, "8192", None])
def test_max_output_tokens_is_a_positive_strict_integer(bad: object) -> None:
    with pytest.raises(ValueError):
        make_gemini_planner_settings(
            response_format_mode="provider_json_schema",
            max_output_tokens=bad,  # type: ignore[arg-type]
        )
    with pytest.raises(ValueError):
        make_gemini_planner_settings(  # type: ignore[call-arg]
            response_format_mode="provider_json_schema"
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["provider_json_schema", "prompt_only"])
async def test_gemini_modes_keep_local_wire_prompt_and_separate_provider_projection(
    mode: Literal["provider_json_schema", "prompt_only"],
) -> None:
    work, prompt = planner_prompt()
    models = FakeModels(response())
    transport, _, _ = provider(
        models,
        settings=make_gemini_planner_settings(response_format_mode=mode, max_output_tokens=8192),
    )

    await transport.complete(invocation=work, prompt=prompt, attempt=PlannerAttemptKind.NORMAL)

    user_payload = json.loads(prompt.user_text)
    assert user_payload["output_schema"] == prompt.response_schema
    assert user_payload["output_schema"]["properties"]["contract_version"]["const"] == "5"
    config = models.calls[0]["config"]
    if mode == "provider_json_schema":
        assert config.response_json_schema == _provider_response_json_schema()
        assert "pattern" not in json.dumps(config.response_json_schema)
    else:
        assert config.response_json_schema is None
        assert config.response_mime_type is None


@pytest.mark.asyncio
@pytest.mark.parametrize("response_format_mode", ["provider_json_schema", "prompt_only"])
async def test_cleanup_is_cancelled_at_absolute_planner_deadline(
    response_format_mode: Literal["provider_json_schema", "prompt_only"],
) -> None:
    work, prompt = planner_prompt()
    models = FakeModels(response())
    cleanup_cancelled = asyncio.Event()

    class SlowAsyncClient(FakeAsyncClient):
        async def aclose(self) -> None:
            try:
                await asyncio.Event().wait()
            finally:
                self.closed = True
                cleanup_cancelled.set()

    class SlowClient(FakeClient):
        def __init__(self) -> None:
            self.aio = SlowAsyncClient(models)
            self.closed = False

    client = SlowClient()

    def factory(**_kwargs: Any) -> SlowClient:
        return client

    transport = GeminiFlashLitePlannerProvider(
        make_gemini_planner_settings(
            response_format_mode=response_format_mode, max_output_tokens=8192
        ),
        FakeSecretLoader(),  # type: ignore[arg-type]
        descriptor(),
        client_factory=factory,
        position="primary",
    )
    loop = asyncio.get_running_loop()
    # The work window also holds the picture fit, which runs in a thread.
    deadline = loop.time() + 1.0

    with pytest.raises(PlannerProviderError) as caught:
        await transport.complete(
            invocation=work,
            prompt=prompt,
            attempt=PlannerAttemptKind.NORMAL,
            deadline=deadline,
            work_deadline=loop.time() + 0.7,
        )

    assert caught.value.outcome is PlannerAttemptOutcome.DEADLINE_EXCEEDED
    assert cleanup_cancelled.is_set()
    assert client.closed and client.aio.closed


class _SuspendingClient(FakeClient):
    """Client whose async close suspends until cancelled, recording that it started."""

    def __init__(self, models: FakeModels) -> None:
        super().__init__(models)
        self.close_started = asyncio.Event()
        outer = self

        class Aio(FakeAsyncClient):
            async def aclose(self) -> None:
                outer.close_started.set()
                try:
                    await asyncio.Event().wait()
                finally:
                    self.closed = True

        self.aio = Aio(models)


def _closing_transport(
    client: FakeClient,
) -> GeminiFlashLitePlannerProvider:
    def factory(**_kwargs: Any) -> FakeClient:
        return client

    return GeminiFlashLitePlannerProvider(
        make_gemini_planner_settings(
            response_format_mode="provider_json_schema", max_output_tokens=8192
        ),
        FakeSecretLoader(),  # type: ignore[arg-type]
        descriptor(),
        client_factory=factory,
        position="primary",
    )


@pytest.mark.asyncio
async def test_client_close_still_runs_when_the_cleanup_budget_is_already_spent() -> None:
    work, prompt = planner_prompt()
    client = _SuspendingClient(FakeModels(response()))
    transport = _closing_transport(client)
    loop = asyncio.get_running_loop()

    with pytest.raises(PlannerProviderError) as caught:
        await asyncio.wait_for(
            transport.complete(
                invocation=work,
                prompt=prompt,
                attempt=PlannerAttemptKind.NORMAL,
                deadline=loop.time() - 1.0,
                work_deadline=loop.time() + 5.0,
            ),
            timeout=10.0,
        )

    assert caught.value.outcome is PlannerAttemptOutcome.DEADLINE_EXCEEDED
    assert client.close_started.is_set()
    assert client.aio.closed and client.closed


@pytest.mark.asyncio
async def test_outer_cancellation_during_client_close_is_not_swallowed() -> None:
    work, prompt = planner_prompt()
    client = _SuspendingClient(FakeModels(response()))
    transport = _closing_transport(client)
    loop = asyncio.get_running_loop()
    task = asyncio.ensure_future(
        transport.complete(
            invocation=work,
            prompt=prompt,
            attempt=PlannerAttemptKind.NORMAL,
            deadline=loop.time() + 30.0,
            work_deadline=loop.time() + 5.0,
        )
    )
    await asyncio.wait_for(client.close_started.wait(), timeout=10.0)

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, timeout=10.0)

    assert task.cancelled()
    assert client.aio.closed and client.closed


@pytest.mark.asyncio
async def test_real_sdk_mock_transport_observes_one_attempt_for_retryable_status() -> None:
    attempts: list[httpx.Request] = []

    async def failing_transport(request: httpx.Request) -> httpx.Response:
        attempts.append(request)
        return httpx.Response(500, json={"error": {"message": DUMMY_KEY}}, request=request)

    client = genai.Client(
        api_key=DUMMY_KEY,
        http_options=types.HttpOptions(
            retry_options=types.HttpRetryOptions(attempts=1),
            async_client_args={"transport": httpx.MockTransport(failing_transport)},
        ),
    )
    try:
        with pytest.raises(genai_errors.APIError):
            await client.aio.models.generate_content(
                model=GEMINI_FLASH_LITE_PLANNER_MODEL,
                contents="unit-test",
                config=types.GenerateContentConfig(
                    http_options=types.HttpOptions(
                        retry_options=types.HttpRetryOptions(attempts=1),
                    )
                ),
            )
    finally:
        await client.aio.aclose()
        client.close()
    assert len(attempts) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("sampling_temperature", [None, 0.8])
@pytest.mark.parametrize("response_format_mode", ["provider_json_schema", "prompt_only"])
async def test_real_sdk_sends_audited_json_schema_before_transport(
    sampling_temperature: float | None,
    response_format_mode: Literal["provider_json_schema", "prompt_only"],
) -> None:
    requests: list[httpx.Request] = []

    async def transport(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "role": "model",
                            "parts": [
                                {
                                    "text": (
                                        '{"contract_version":"1",'
                                        '"stage":"requirement_planning",'
                                        '"requirements":[],"coverage_complete":false,'
                                        '"unresolved_reasons":["fixture"]}'
                                    )
                                }
                            ],
                        },
                        "finishReason": "STOP",
                    }
                ]
            },
            request=request,
        )

    def factory(*, api_key: str, http_options: types.HttpOptions) -> genai.Client:
        assert api_key == DUMMY_KEY
        return genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(
                timeout=http_options.timeout,
                retry_options=http_options.retry_options,
                async_client_args={"transport": httpx.MockTransport(transport)},
            ),
        )

    work, prompt = planner_prompt()
    planner = GeminiFlashLitePlannerProvider(
        make_gemini_planner_settings(
            sampling_temperature=sampling_temperature,
            response_format_mode=response_format_mode,
            max_output_tokens=8192,
        ),
        FakeSecretLoader(),  # type: ignore[arg-type]
        descriptor(),
        client_factory=factory,  # type: ignore[arg-type],
        position="primary",
    )

    completion = await planner.complete(
        invocation=work,
        prompt=prompt,
        attempt=PlannerAttemptKind.NORMAL,
    )

    assert completion.content
    assert len(requests) == 1
    body = json.loads(requests[0].content)
    assert set(body) == {"contents", "systemInstruction", "generationConfig"}
    assert body["systemInstruction"]["parts"] == [{"text": prompt.system_text}]
    assert body["contents"][0]["parts"][0] == {"text": prompt.user_text}
    assert body["contents"][0]["parts"][1] == {"text": "IMAGE_LABEL: SOURCE"}
    assert body["contents"][0]["parts"][2]["inlineData"]["mimeType"] == "image/png"
    assert (
        base64.b64decode(body["contents"][0]["parts"][2]["inlineData"]["data"])
        == work.source_image.data
    )
    if response_format_mode == "prompt_only":
        if sampling_temperature is None:
            assert body["generationConfig"] == {"maxOutputTokens": 8192}
        else:
            assert body["generationConfig"] == {
                "maxOutputTokens": 8192,
                "temperature": sampling_temperature,
            }
        return
    schema = body["generationConfig"]["responseJsonSchema"]
    assert schema["properties"]["contract_version"]["enum"] == ["5"]
    assert schema["properties"]["stage"]["enum"] == ["requirement_planning"]
    assert schema["additionalProperties"] is False
    branches = schema["$defs"]["PlannerRequirementItem"]["anyOf"]
    assert all(branch["additionalProperties"] is False for branch in branches)
    assert schema["properties"]["requirements"]["items"] == {
        "$ref": "#/$defs/PlannerRequirementItem"
    }
    assert _schema_wire_field_names(schema) <= _JSON_SCHEMA_FIELDS
    assert set(schema["required"]) == {
        "contract_version",
        "stage",
        "requirements",
        "non_visual",
        "coverage_complete",
        "source_selectors",
    }
    assert set(branches[0]["required"]) == {"segment", "excerpt", "kind", "change_kind", "atomic"}
    assert set(branches[1]["required"]) == {
        "segment",
        "excerpt",
        "kind",
        "change_kind",
        "atomic",
        "depends_on",
        "negative_target",
    }
    assert branches[0]["properties"]["kind"]["enum"] == ["entity", "global"]
    assert "depends_on" not in branches[0]["properties"]
    assert "depends_on" in branches[1]["properties"]
    assert "responseSchema" not in body["generationConfig"]
    assert "candidateCount" not in body["generationConfig"]
    assert body["generationConfig"]["maxOutputTokens"] == 8192
    if sampling_temperature is None:
        assert "temperature" not in body["generationConfig"]
    else:
        assert body["generationConfig"]["temperature"] == sampling_temperature


@pytest.mark.parametrize("keyword", ["const", "default", "maxLength", "minLength", "pattern"])
def test_provider_projection_accounts_for_local_only_keywords(keyword: str) -> None:
    schema: dict[str, object] = {"type": "string", keyword: "x"}
    if keyword == "const":
        assert _project_provider_json_schema(schema, {}) == {"type": "string", "enum": ["x"]}
    else:
        assert _project_provider_json_schema(schema, {}) == {"type": "string"}


def test_provider_projection_rejects_unknown_keyword_and_invalid_reference() -> None:
    with pytest.raises(ValueError, match="unsupported keyword"):
        _project_provider_json_schema({"type": "object", "newKeyword": True}, {})
    with pytest.raises(ValueError, match="unsupported keyword"):
        _project_provider_json_schema({"type": "string", "format": "date"}, {})
    with pytest.raises(ValueError, match="unsupported keyword"):
        _project_provider_json_schema(
            {"$defs": {"Nested": {"type": "object", "newKeyword": True}}},
            {"Nested": {"type": "object", "newKeyword": True}},
        )
    with pytest.raises(ValueError, match="siblings"):
        _project_provider_json_schema(
            {"$ref": "#/$defs/RequirementDraft", "title": "extra"},
            {"RequirementDraft": {"type": "object"}},
        )
    with pytest.raises(ValueError, match="siblings"):
        _project_provider_json_schema(
            {"items": {"$ref": "#/$defs/RequirementDraft", "title": "extra"}},
            {"RequirementDraft": {"type": "object"}},
        )
    with pytest.raises(ValueError, match="invalid"):
        _project_provider_json_schema({"$ref": "#/$defs/Missing"}, {})
    # Decision 555: an integer constant is projected to minimum == maximum (the audit placement
    # schema carries one); every other non-string constant stays refused.
    for refused in (1.5, True, None, [1], {"a": 1}):
        with pytest.raises(ValueError, match="constant"):
            _project_provider_json_schema({"type": "number", "const": refused}, {})
    with pytest.raises(ValueError, match="constant"):
        _project_provider_json_schema({"type": "integer", "const": 1, "minimum": 0}, {})
    projected = _project_provider_json_schema({"type": "integer", "const": 3}, {})
    assert (projected["minimum"], projected["maximum"]) == (3, 3) and "const" not in projected


@pytest.mark.parametrize("value", [True, None, {}, {"type": "string"}])
def test_provider_projection_rejects_non_strict_additional_properties(value: object) -> None:
    with pytest.raises(ValueError, match="forbid additional properties"):
        _project_provider_json_schema({"type": "object", "additionalProperties": value}, {})


@pytest.mark.parametrize(
    "change",
    [
        {"injected_extra": "reject"},
        {"contract_version": "1"},
        {"stage": "wrong_stage"},
        {"requirements": [{}]},
        {"requirements": [{"segment": -1, "kind": "entity", "excerpt": "X"}]},
        {"requirements": [{"segment": 0, "kind": "entity", "excerpt": " "}]},
        {"requirements": [{"segment": 0, "kind": "entity", "excerpt": "X", "extra": "reject"}]},
    ],
)
def test_provider_projection_does_not_relax_local_response_validation(
    change: dict[str, object],
) -> None:
    valid = {
        "contract_version": "2",
        "stage": "requirement_planning",
        "requirements": [{"segment": 0, "kind": "entity", "excerpt": "X"}],
        "non_visual": [],
    }
    RequirementPlannerPayload.model_validate(valid)
    with pytest.raises(ValueError):
        RequirementPlannerPayload.model_validate({**valid, **change})


def test_provider_projection_keeps_strict_objects_and_required_identity() -> None:
    original = copy.deepcopy(RequirementPlannerPayload.model_json_schema())
    projected = _provider_response_json_schema()
    assert original["additionalProperties"] is False
    assert projected["additionalProperties"] is False
    branches = projected["$defs"]["PlannerRequirementItem"]["anyOf"]
    assert all(branch["additionalProperties"] is False for branch in branches)
    assert projected["properties"]["contract_version"]["enum"] == ["5"]
    assert "depends_on" not in branches[0]["properties"]
    assert "depends_on" in branches[1]["properties"]
    assert "negative_target" not in branches[0]["properties"]
    assert "negative_target" in branches[1]["required"]
    assert projected["properties"]["stage"]["enum"] == ["requirement_planning"]
    assert "default" not in json.dumps(projected)
    assert "pattern" not in json.dumps(projected)
    assert _schema_wire_field_names(projected) <= _JSON_SCHEMA_FIELDS


@pytest.mark.asyncio
@pytest.mark.parametrize("response_format_mode", ["provider_json_schema", "prompt_only"])
@pytest.mark.parametrize(
    ("status_code", "outcome"),
    [
        (400, PlannerAttemptOutcome.PROVIDER_FAILURE),
        (401, PlannerAttemptOutcome.PROVIDER_FAILURE),
        (403, PlannerAttemptOutcome.PROVIDER_FAILURE),
        (404, PlannerAttemptOutcome.PROVIDER_FAILURE),
        (408, PlannerAttemptOutcome.DEADLINE_EXCEEDED),
        (409, PlannerAttemptOutcome.PROVIDER_FAILURE),
        (422, PlannerAttemptOutcome.PROVIDER_FAILURE),
        (429, PlannerAttemptOutcome.RATE_LIMITED),
        (500, PlannerAttemptOutcome.PROVIDER_FAILURE),
        (503, PlannerAttemptOutcome.PROVIDER_FAILURE),
    ],
)
async def test_http_failures_are_bounded_and_redacted(
    status_code: int,
    outcome: PlannerAttemptOutcome,
    caplog: pytest.LogCaptureFixture,
    response_format_mode: Literal["provider_json_schema", "prompt_only"],
) -> None:
    work, prompt = planner_prompt()
    error = genai_errors.APIError(status_code, {"message": DUMMY_KEY, "status": "SECRET"})
    transport, factory, _ = provider(
        FakeModels(response(), failure=error),
        settings=make_gemini_planner_settings(
            response_format_mode=response_format_mode, max_output_tokens=8192
        ),
    )

    with pytest.raises(PlannerProviderError) as captured:
        await transport.complete(invocation=work, prompt=prompt, attempt=PlannerAttemptKind.NORMAL)

    assert captured.value.outcome is outcome
    assert captured.value.retry_safe is (status_code == 429)
    assert DUMMY_KEY not in repr(captured.value)
    assert captured.value.__cause__ is None
    assert f"gemini_planner_http_failure http_status={status_code}" in caplog.text
    assert DUMMY_KEY not in caplog.text
    assert len(factory.models.calls) == 1
    assert all(client.closed and client.aio.closed for client in factory.clients)


@pytest.mark.asyncio
async def test_structured_schema_field_is_logged_without_raw_provider_body(
    caplog: pytest.LogCaptureFixture,
) -> None:
    safe_path = "generation_config.response_schema.properties[0].value.items"
    body = {
        "error": {
            "message": DUMMY_KEY,
            "details": [
                {
                    "@type": "type.googleapis.com/google.rpc.BadRequest",
                    "fieldViolations": [
                        {"field": safe_path, "description": DUMMY_KEY},
                    ],
                }
            ],
        }
    }
    work, prompt = planner_prompt()
    error = genai_errors.APIError(400, body)
    transport, _, _ = provider(FakeModels(response(), failure=error))
    with pytest.raises(PlannerProviderError):
        await transport.complete(invocation=work, prompt=prompt, attempt=PlannerAttemptKind.NORMAL)
    assert f"http_status=400 schema_field={safe_path}" in caplog.text
    assert DUMMY_KEY not in caplog.text


def test_structured_json_schema_field_path_is_bounded() -> None:
    safe_path = "generation_config.response_json_schema.properties[0].value.items"
    payload = {
        "error": {
            "details": [
                {
                    "@type": "type.googleapis.com/google.rpc.BadRequest",
                    "fieldViolations": [{"field": safe_path, "description": DUMMY_KEY}],
                }
            ]
        }
    }
    assert _safe_schema_field_violation(SimpleNamespace(body=payload)) == safe_path


def test_binding_field_path_is_in_the_fixed_schema_vocabulary() -> None:
    safe_path = (
        "generation_config.response_json_schema.properties[1].value.items"
        ".properties[3].value.depends_on"
    )
    payload = {
        "error": {
            "details": [
                {
                    "@type": "type.googleapis.com/google.rpc.BadRequest",
                    "fieldViolations": [{"field": safe_path, "description": DUMMY_KEY}],
                }
            ]
        }
    }
    assert _safe_schema_field_violation(SimpleNamespace(body=payload)) == safe_path
    message = f"Unknown name \"new_private_field\" at '{safe_path}'"
    assert _safe_api_rejection_kind(SimpleNamespace(message=message)) == "unavailable"


@pytest.mark.parametrize(
    "field",
    [
        "generation_config.response_schema.secret_prompt_fragment",
        "generation_config.response_schema.properties[999].value",
        "generation_config.response_schema.properties[0].value;" + DUMMY_KEY,
        DUMMY_KEY,
    ],
)
def test_structured_rejection_field_rejects_unlisted_or_malicious_paths(field: str) -> None:
    payload = {
        "error": {
            "details": [
                {
                    "@type": "type.googleapis.com/google.rpc.BadRequest",
                    "fieldViolations": [{"field": field, "description": DUMMY_KEY}],
                }
            ]
        }
    }
    assert _safe_schema_field_violation(SimpleNamespace(body=payload)) == "unavailable"


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        (
            'Invalid JSON payload received. Unknown name "additional_properties" at '
            "'generation_config.response_schema': Cannot find field.",
            "unknown_schema_field_additional_properties",
        ),
        (
            'Unknown name "new_private_field" at '
            "'generation_config.response_schema.properties[0].value'",
            "unknown_schema_field_unlisted",
        ),
        (
            'Unknown name "additional_properties" at '
            "'generation_config.response_schema.private_prompt'",
            "unknown_field_untrusted_path",
        ),
        (DUMMY_KEY, "unavailable"),
        (DUMMY_KEY * 700, "unavailable"),
    ],
)
def test_error_message_classifier_emits_only_fixed_labels(
    message: str,
    expected: str,
) -> None:
    result = _safe_api_rejection_kind(SimpleNamespace(message=message))
    assert result == "unavailable"  # Free-form provider prose is never parsed as a protocol.
    assert DUMMY_KEY not in result


@pytest.mark.asyncio
async def test_http_400_unknown_field_message_is_classified_without_raw_text(
    caplog: pytest.LogCaptureFixture,
) -> None:
    raw_message = (
        DUMMY_KEY
        + ' Invalid JSON payload received. Unknown name "additional_properties" at '
        + "'generation_config.response_schema': Cannot find field."
    )
    error = genai_errors.APIError(400, {"message": raw_message, "status": "INVALID_ARGUMENT"})
    work, prompt = planner_prompt()
    transport, _, _ = provider(FakeModels(response(), failure=error))
    with pytest.raises(PlannerProviderError):
        await transport.complete(invocation=work, prompt=prompt, attempt=PlannerAttemptKind.NORMAL)
    assert "rejection_kind=unavailable" in caplog.text
    assert DUMMY_KEY not in caplog.text


@pytest.mark.asyncio
@pytest.mark.parametrize("response_format_mode", ["provider_json_schema", "prompt_only"])
@pytest.mark.parametrize(
    ("failure", "outcome"),
    [
        (TimeoutError(DUMMY_KEY), PlannerAttemptOutcome.DEADLINE_EXCEEDED),
        (httpx.ReadTimeout(DUMMY_KEY), PlannerAttemptOutcome.DEADLINE_EXCEEDED),
        (httpx.ConnectError(DUMMY_KEY), PlannerAttemptOutcome.PROVIDER_FAILURE),
    ],
)
async def test_timeout_and_connection_failures_are_redacted(
    failure: BaseException,
    outcome: PlannerAttemptOutcome,
    caplog: pytest.LogCaptureFixture,
    response_format_mode: Literal["provider_json_schema", "prompt_only"],
) -> None:
    work, prompt = planner_prompt()
    transport, factory, _ = provider(
        FakeModels(response(), failure=failure),
        settings=make_gemini_planner_settings(
            response_format_mode=response_format_mode, max_output_tokens=8192
        ),
    )

    with pytest.raises(PlannerProviderError) as captured:
        await transport.complete(invocation=work, prompt=prompt, attempt=PlannerAttemptKind.NORMAL)

    assert captured.value.outcome is outcome
    assert DUMMY_KEY not in repr(captured.value)
    assert captured.value.__cause__ is None
    if isinstance(failure, httpx.ConnectError):
        assert "gemini_planner_network_failure" in caplog.text
    assert DUMMY_KEY not in caplog.text
    assert all(client.closed and client.aio.closed for client in factory.clients)


@pytest.mark.asyncio
@pytest.mark.parametrize("response_format_mode", ["provider_json_schema", "prompt_only"])
@pytest.mark.parametrize(
    "bad_response",
    [
        FakeResponse(candidates=[]),
        FakeResponse(candidates=[FakeCandidate(content=FakeContent(parts=[]))]),
        FakeResponse(candidates=[FakeCandidate(content=FakeContent(parts=[FakePart(text="")]))]),
        FakeResponse(
            candidates=[
                FakeCandidate(
                    content=FakeContent(parts=[FakePart(text="{}")]), finish_reason="MAX_TOKENS"
                )
            ]
        ),
    ],
)
async def test_invalid_response_is_provider_failure_and_client_is_closed(
    bad_response: FakeResponse,
    response_format_mode: Literal["provider_json_schema", "prompt_only"],
) -> None:
    work, prompt = planner_prompt()
    transport, factory, _ = provider(
        FakeModels(bad_response),
        settings=make_gemini_planner_settings(
            response_format_mode=response_format_mode, max_output_tokens=8192
        ),
    )

    with pytest.raises(PlannerProviderError) as captured:
        await transport.complete(invocation=work, prompt=prompt, attempt=PlannerAttemptKind.NORMAL)

    assert captured.value.outcome is PlannerAttemptOutcome.RESPONSE_FAILURE
    assert all(client.closed and client.aio.closed for client in factory.clients)


@pytest.mark.asyncio
async def test_a_cut_reply_names_the_truncation_as_the_other_lanes_do() -> None:
    work, prompt = planner_prompt()
    cut = FakeCandidate(
        content=FakeContent(parts=[FakePart(text="{}")]), finish_reason="MAX_TOKENS"
    )
    transport, _, _ = provider(FakeModels(FakeResponse(candidates=[cut])))
    with pytest.raises(PlannerProviderError) as captured:
        await transport.complete(invocation=work, prompt=prompt, attempt=PlannerAttemptKind.NORMAL)
    code = captured.value.escalation_failure_code
    assert code is PlannerEscalationFailureCode.OUTPUT_TRUNCATED


def with_source(work: Any, width: int, height: int) -> Any:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), (10, 120, 200)).save(buffer, format="PNG")
    data = buffer.getvalue()
    source = work.source_image.model_copy(
        update={
            "data": data,
            "sha256": hashlib.sha256(data).hexdigest(),
            "width": width,
            "height": height,
        }
    )
    return work.model_copy(update={"source_image": source})


@pytest.mark.asyncio
@pytest.mark.parametrize(("edge", "size"), [(1024, (1024, 512)), (400, (400, 200))])
async def test_a_large_source_is_scaled_to_the_profile_bound(
    edge: int, size: tuple[int, int]
) -> None:
    work = with_source(invocation("flash-lite-large"), 2048, 1024)
    prompt = render_requirement_planner_prompt(
        work, attempt=PlannerAttemptKind.NORMAL, previous_content=None, include_source_image=True
    )
    settings = make_gemini_planner_settings(
        response_format_mode="prompt_only", max_output_tokens=8192, image_transfer=transfer(edge)
    )
    transport, factory, _ = provider(FakeModels(response()), settings=settings)
    await transport.complete(invocation=work, prompt=prompt, attempt=PlannerAttemptKind.NORMAL)
    sent = factory.models.calls[0]["contents"].parts[2].inline_data
    with Image.open(io.BytesIO(sent.data)) as picture:
        assert picture.size == size


def transfer(edge: int, minimum: int = 64) -> dict[str, Any]:
    return {
        "max_transfer_bytes": 4_194_304,
        "max_edge_px": edge,
        "min_edge_px": minimum,
        "max_aspect_error": 0.01,
    }


@pytest.mark.asyncio
async def test_a_source_that_cannot_be_fitted_is_refused_before_the_key_is_read() -> None:
    work = with_source(invocation("flash-lite-unfit"), 2048, 1024)
    prompt = render_requirement_planner_prompt(
        work, attempt=PlannerAttemptKind.NORMAL, previous_content=None, include_source_image=True
    )
    bound = transfer(1024, 1024) | {"max_transfer_bytes": 16}
    settings = make_gemini_planner_settings(
        response_format_mode="prompt_only", max_output_tokens=8192, image_transfer=bound
    )
    transport, factory, loader = provider(FakeModels(response()), settings=settings)
    with pytest.raises(PlannerProviderError) as captured:
        await transport.complete(invocation=work, prompt=prompt, attempt=PlannerAttemptKind.NORMAL)
    assert captured.value.outcome is PlannerAttemptOutcome.PROVIDER_FAILURE
    assert captured.value.request_sent is False
    assert captured.value.provider_detail == "ImageTransferError"
    assert loader.calls == 0 and factory.clients == []


@pytest.mark.asyncio
async def test_safety_block_never_promotes_a_completion() -> None:
    work, prompt = planner_prompt()
    blocked = FakeResponse(candidates=[], prompt_feedback=FakeFeedback(block_reason="SAFETY"))
    transport, _, _ = provider(FakeModels(blocked))

    with pytest.raises(PlannerProviderError) as captured:
        await transport.complete(invocation=work, prompt=prompt, attempt=PlannerAttemptKind.NORMAL)

    assert captured.value.outcome is PlannerAttemptOutcome.SAFETY_BLOCKED


@pytest.mark.asyncio
async def test_invalid_source_media_or_secret_error_stops_before_transport(
    caplog: pytest.LogCaptureFixture,
) -> None:
    work, prompt = planner_prompt()
    invalid_media = work.model_copy(
        update={"source_image": work.source_image.model_copy(update={"media_type": "image/gif"})}
    )
    transport, factory, loader = provider(FakeModels(response()))

    with pytest.raises(ValueError, match="media type"):
        await transport.complete(
            invocation=invalid_media,
            prompt=prompt,
            attempt=PlannerAttemptKind.NORMAL,
        )
    assert loader.calls == 0 and factory.models.calls == []

    failing_loader = FakeSecretLoader(fail=True)
    transport, factory, _ = provider(FakeModels(response()), loader=failing_loader)
    with pytest.raises(PlannerProviderError) as captured:
        await transport.complete(
            invocation=work,
            prompt=prompt,
            attempt=PlannerAttemptKind.NORMAL,
        )
    assert captured.value.outcome is PlannerAttemptOutcome.PROVIDER_FAILURE
    assert DUMMY_KEY not in repr(captured.value)
    assert captured.value.__cause__ is None
    assert "gemini_planner_local_failure" in caplog.text
    assert DUMMY_KEY not in caplog.text
    assert factory.clients == []


def test_provider_model_and_fallback_binding_are_strict() -> None:
    with pytest.raises(ValueError):
        make_gemini_planner_settings()  # type: ignore[call-arg]  # Required-field refusal.
    with pytest.raises(ValueError):
        make_gemini_planner_settings(
            response_format_mode="unrecognized",  # type: ignore[arg-type]
            max_output_tokens=8192,
        )
    with pytest.raises(ValueError, match="model binding"):
        GeminiFlashLitePlannerProvider(
            make_gemini_planner_settings(
                response_format_mode="provider_json_schema", max_output_tokens=8192
            ),
            FakeSecretLoader(),  # type: ignore[arg-type]
            descriptor(model_id="other-model"),
            position="primary",
        )
    wrong_descriptor = descriptor().model_copy(update={"provider_kind": PlannerProviderKind.LOCAL})
    with pytest.raises(ValueError, match="provider kind"):
        GeminiFlashLitePlannerProvider(
            make_gemini_planner_settings(
                response_format_mode="provider_json_schema", max_output_tokens=8192
            ),
            FakeSecretLoader(),  # type: ignore[arg-type]
            wrong_descriptor,
            position="primary",
        )


@pytest.mark.asyncio
async def test_raw_transport_only_accepts_fallback_and_is_ledger_wrappable(
    project_tmp: Any,
) -> None:
    work, prompt = planner_prompt()
    raw, factory, loader = provider(FakeModels(response()))
    from image_correction.gemini_call_ledger import GeminiCallLedger, GeminiCallRole

    ledger = GeminiCallLedger(
        project_tmp,
        ".tmp/gemini-planner.sqlite3",
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )
    wrapped = GeminiLedgerPlannerProvider(
        provider=raw,
        call_ledger=ledger,
        position="primary",
    )
    completion = await wrapped.complete(
        invocation=work,
        prompt=prompt,
        attempt=PlannerAttemptKind.NORMAL,
    )
    assert completion.provider_id == raw.descriptor.provider_id
    assert await ledger.used(GeminiCallRole.PLANNER) == 1
    assert loader.calls == 1 and len(factory.models.calls) == 1

    with pytest.raises(ValueError, match="does not accept fallback"):
        await raw.complete(invocation=work, prompt=prompt, attempt=PlannerAttemptKind.FALLBACK)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bad_content",
    [
        "not-json",
        '{"contract_version":"1","stage":"requirement_planning",'
        '"requirements":[],"coverage_complete":false,'
        '"unresolved_reasons":["invalid reason"]}',
        valid_payload(bad_source=True),
    ],
)
async def test_prompt_only_response_keeps_strict_planner_review_gate(
    project_tmp: Any,
    bad_content: str,
) -> None:
    from image_correction.gemini_call_ledger import GeminiCallLedger, GeminiCallRole

    raw, factory, _ = provider(
        FakeModels(response(bad_content)),
        settings=make_gemini_planner_settings(
            response_format_mode="prompt_only", max_output_tokens=8192
        ),
    )
    ledger = GeminiCallLedger(
        project_tmp,
        ".tmp/gemini-prompt-only-review.sqlite3",
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )
    service = make_requirement_planner_service(
        include_source_image=False,
        primary=GeminiLedgerPlannerProvider(provider=raw, call_ledger=ledger, position="primary"),
        primary_repair_attempts=0,
        max_attempts=4,
    )

    result = await service.plan(invocation("prompt-only-review", allow_cloud=True))

    # Decision 1011: the one backend answers once; a bad reply ends in review, never another call.
    assert result.decision is PlannerServiceDecision.NEEDS_REVIEW
    assert not result.fallback_used
    assert len(factory.models.calls) == 1
    assert await ledger.used(GeminiCallRole.PLANNER) == 1
    assert all(client.closed and client.aio.closed for client in factory.clients)


@pytest.mark.asyncio
async def test_prompt_only_extraction_sends_no_source_image_part() -> None:
    work = invocation("flash-lite-text-only")
    prompt = render_requirement_planner_prompt(
        work,
        attempt=PlannerAttemptKind.NORMAL,
        previous_content=None,
        include_source_image=False,
    )
    transport, factory, _loader = provider(FakeModels(response()))

    await transport.complete(invocation=work, prompt=prompt, attempt=PlannerAttemptKind.NORMAL)

    content = factory.models.calls[0]["contents"]
    assert content.parts is not None and len(content.parts) == 1
    assert content.parts[0].text == prompt.user_text
