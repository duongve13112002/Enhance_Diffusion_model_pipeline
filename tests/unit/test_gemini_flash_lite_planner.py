"""Strict no-network tests for the Gemini Flash-Lite planner transport."""

from __future__ import annotations

import asyncio
import inspect
import json
from dataclasses import dataclass
from typing import Any

import httpx
import pytest
from google import genai
from google.genai import errors as genai_errors
from google.genai import types

from image_correction.gemini_flash_lite_planner import (
    GEMINI_FLASH_LITE_PLANNER_MODEL,
    GEMINI_PLANNER_RUNTIME_REVISION,
    GeminiFlashLitePlannerProvider,
    GeminiFlashLitePlannerSettings,
)
from image_correction.gemini_requirement_provider import GeminiLedgerPlannerProvider
from image_correction.requirement_ledger import (
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    RequirementPlannerPayload,
)
from image_correction.requirement_planner import (
    PlannerDeploymentMode,
    PlannerProviderDescriptor,
    PlannerProviderError,
    PlannerProviderKind,
    render_requirement_planner_prompt,
)
from image_correction.secrets import LoadedSecret
from tests.unit.test_requirement_planner import invocation

DUMMY_KEY = "unit-test-planner-key-never-sent"


def descriptor(*, model_id: str = GEMINI_FLASH_LITE_PLANNER_MODEL) -> PlannerProviderDescriptor:
    return PlannerProviderDescriptor(
        provider_id="gemini-flash-lite-planner",
        provider_kind=PlannerProviderKind.GEMINI_FLASH_LITE,
        model_id=model_id,
        deployment_mode=PlannerDeploymentMode.CLOUD_HOSTED,
        production_eligible=True,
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
            settings or GeminiFlashLitePlannerSettings(),
            actual_loader,  # type: ignore[arg-type]
            provider_descriptor or descriptor(),
            client_factory=factory,
        ),
        factory,
        actual_loader,
    )


def fallback_prompt() -> tuple[Any, Any]:
    work = invocation("flash-lite-transport")
    return work, render_requirement_planner_prompt(
        work,
        attempt=PlannerAttemptKind.FALLBACK,
        previous_content=None,
    )


def test_installed_sdk_surface_and_single_attempt_policy_match_transport() -> None:
    assert genai.__version__ == "2.23.0"
    assert GEMINI_PLANNER_RUNTIME_REVISION == "google-genai-2.23.0"
    assert "model" in inspect.signature(genai.models.AsyncModels.generate_content).parameters
    assert "contents" in inspect.signature(genai.models.AsyncModels.generate_content).parameters
    assert types.HttpRetryOptions(attempts=1).attempts == 1


@pytest.mark.asyncio
async def test_async_generate_content_uses_inline_source_schema_system_text_and_cleanup() -> None:
    work, prompt = fallback_prompt()
    transport, factory, loader = provider(FakeModels(response()))

    completion = await transport.complete(
        invocation=work,
        prompt=prompt,
        attempt=PlannerAttemptKind.FALLBACK,
    )

    assert completion.content == '{"contract_version":"1"}'
    assert completion.provider_id == transport.descriptor.provider_id
    assert completion.model_id == GEMINI_FLASH_LITE_PLANNER_MODEL
    assert loader.calls == 1 and factory.keys == [DUMMY_KEY]
    assert all(client.closed and client.aio.closed for client in factory.clients)
    call = factory.models.calls[0]
    assert call["model"] == GEMINI_FLASH_LITE_PLANNER_MODEL
    content = call["contents"]
    assert content.parts is not None and len(content.parts) == 2
    assert content.parts[0].text == prompt.user_text
    assert content.parts[1].inline_data is not None
    assert content.parts[1].inline_data.data == work.source_image.data
    assert content.parts[1].inline_data.mime_type == work.source_image.media_type
    config = call["config"]
    assert config.system_instruction == prompt.system_text
    assert config.response_mime_type == "application/json"
    assert config.response_schema is RequirementPlannerPayload
    assert config.response_json_schema is None
    assert config.automatic_function_calling is not None
    assert config.automatic_function_calling.disable is True
    assert config.candidate_count == 1 and config.temperature == 0.0
    assert config.tools is None and config.cached_content is None
    assert config.http_options is not None
    assert config.http_options.retry_options is not None
    assert config.http_options.retry_options.attempts == 1
    assert config.http_options.timeout == 120_000


@pytest.mark.asyncio
async def test_cleanup_is_cancelled_at_absolute_planner_deadline() -> None:
    work, prompt = fallback_prompt()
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
        GeminiFlashLitePlannerSettings(),
        FakeSecretLoader(),  # type: ignore[arg-type]
        descriptor(),
        client_factory=factory,  # type: ignore[arg-type]
    )
    loop = asyncio.get_running_loop()
    deadline = loop.time() + 0.03

    with pytest.raises(PlannerProviderError) as caught:
        await transport.complete(
            invocation=work,
            prompt=prompt,
            attempt=PlannerAttemptKind.FALLBACK,
            deadline=deadline,
            work_deadline=loop.time() + 0.01,
        )

    assert caught.value.outcome is PlannerAttemptOutcome.DEADLINE_EXCEEDED
    assert cleanup_cancelled.is_set()
    assert client.closed and client.aio.closed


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
async def test_real_sdk_normalizes_pydantic_schema_before_transport() -> None:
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

    work, prompt = fallback_prompt()
    planner = GeminiFlashLitePlannerProvider(
        GeminiFlashLitePlannerSettings(),
        FakeSecretLoader(),  # type: ignore[arg-type]
        descriptor(),
        client_factory=factory,  # type: ignore[arg-type]
    )

    completion = await planner.complete(
        invocation=work,
        prompt=prompt,
        attempt=PlannerAttemptKind.FALLBACK,
    )

    assert completion.content
    assert len(requests) == 1
    body = json.loads(requests[0].content)
    schema = body["generationConfig"]["responseSchema"]
    assert schema["properties"]["contract_version"]["enum"] == ["1"]
    assert "$defs" not in schema and "const" not in json.dumps(schema)
    assert "responseJsonSchema" not in body["generationConfig"]


@pytest.mark.asyncio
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
) -> None:
    work, prompt = fallback_prompt()
    error = genai_errors.APIError(status_code, {"message": DUMMY_KEY, "status": "SECRET"})
    transport, factory, _ = provider(FakeModels(response(), failure=error))

    with pytest.raises(PlannerProviderError) as captured:
        await transport.complete(
            invocation=work, prompt=prompt, attempt=PlannerAttemptKind.FALLBACK
        )

    assert captured.value.outcome is outcome
    assert captured.value.retry_safe is (status_code == 429)
    assert DUMMY_KEY not in repr(captured.value)
    assert captured.value.__cause__ is None
    assert len(factory.models.calls) == 1
    assert all(client.closed and client.aio.closed for client in factory.clients)


@pytest.mark.asyncio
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
) -> None:
    work, prompt = fallback_prompt()
    transport, factory, _ = provider(FakeModels(response(), failure=failure))

    with pytest.raises(PlannerProviderError) as captured:
        await transport.complete(
            invocation=work, prompt=prompt, attempt=PlannerAttemptKind.FALLBACK
        )

    assert captured.value.outcome is outcome
    assert DUMMY_KEY not in repr(captured.value)
    assert captured.value.__cause__ is None
    assert all(client.closed and client.aio.closed for client in factory.clients)


@pytest.mark.asyncio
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
) -> None:
    work, prompt = fallback_prompt()
    transport, factory, _ = provider(FakeModels(bad_response))

    with pytest.raises(PlannerProviderError) as captured:
        await transport.complete(
            invocation=work, prompt=prompt, attempt=PlannerAttemptKind.FALLBACK
        )

    assert captured.value.outcome is PlannerAttemptOutcome.RESPONSE_FAILURE
    assert all(client.closed and client.aio.closed for client in factory.clients)


@pytest.mark.asyncio
async def test_safety_block_never_promotes_a_completion() -> None:
    work, prompt = fallback_prompt()
    blocked = FakeResponse(candidates=[], prompt_feedback=FakeFeedback(block_reason="SAFETY"))
    transport, _, _ = provider(FakeModels(blocked))

    with pytest.raises(PlannerProviderError) as captured:
        await transport.complete(
            invocation=work, prompt=prompt, attempt=PlannerAttemptKind.FALLBACK
        )

    assert captured.value.outcome is PlannerAttemptOutcome.SAFETY_BLOCKED


@pytest.mark.asyncio
async def test_invalid_source_media_or_secret_error_stops_before_transport() -> None:
    work, prompt = fallback_prompt()
    invalid_media = work.model_copy(
        update={"source_image": work.source_image.model_copy(update={"media_type": "image/gif"})}
    )
    transport, factory, loader = provider(FakeModels(response()))

    with pytest.raises(ValueError, match="media type"):
        await transport.complete(
            invocation=invalid_media,
            prompt=prompt,
            attempt=PlannerAttemptKind.FALLBACK,
        )
    assert loader.calls == 0 and factory.models.calls == []

    failing_loader = FakeSecretLoader(fail=True)
    transport, factory, _ = provider(FakeModels(response()), loader=failing_loader)
    with pytest.raises(PlannerProviderError) as captured:
        await transport.complete(
            invocation=work,
            prompt=prompt,
            attempt=PlannerAttemptKind.FALLBACK,
        )
    assert captured.value.outcome is PlannerAttemptOutcome.PROVIDER_FAILURE
    assert DUMMY_KEY not in repr(captured.value)
    assert captured.value.__cause__ is None
    assert factory.clients == []


def test_provider_model_and_fallback_binding_are_strict() -> None:
    with pytest.raises(ValueError, match="model binding"):
        GeminiFlashLitePlannerProvider(
            GeminiFlashLitePlannerSettings(),
            FakeSecretLoader(),  # type: ignore[arg-type]
            descriptor(model_id="other-model"),
        )
    wrong_descriptor = descriptor().model_copy(update={"provider_kind": PlannerProviderKind.QWEN})
    with pytest.raises(ValueError, match="provider kind"):
        GeminiFlashLitePlannerProvider(
            GeminiFlashLitePlannerSettings(),
            FakeSecretLoader(),  # type: ignore[arg-type]
            wrong_descriptor,
        )


@pytest.mark.asyncio
async def test_raw_transport_only_accepts_fallback_and_is_ledger_wrappable(
    project_tmp: Any,
) -> None:
    work, prompt = fallback_prompt()
    raw, factory, loader = provider(FakeModels(response()))
    from image_correction.gemini_call_ledger import GeminiCallLedger, GeminiCallRole

    ledger = GeminiCallLedger(project_tmp, ".tmp/gemini-planner.sqlite3")
    wrapped = GeminiLedgerPlannerProvider(
        provider=raw,
        call_ledger=ledger,
    )
    completion = await wrapped.complete(
        invocation=work,
        prompt=prompt,
        attempt=PlannerAttemptKind.FALLBACK,
    )
    assert completion.provider_id == raw.descriptor.provider_id
    assert await ledger.used(GeminiCallRole.PLANNER) == 1
    assert loader.calls == 1 and len(factory.models.calls) == 1

    with pytest.raises(ValueError, match="fallback"):
        await raw.complete(invocation=work, prompt=prompt, attempt=PlannerAttemptKind.NORMAL)
