from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import time
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from threading import Event, get_ident
from typing import Any, cast

import httpx
import openai
import pytest
from pydantic import BaseModel, ConfigDict

import image_correction.qwen_client as client_module
from image_correction.paths import ProjectPaths
from image_correction.qwen_client import (
    AsyncManagedQwenClientPool,
    AsyncQwenClient,
    InlineImageAttachment,
    LocalImageAttachment,
    ManagedQwenClientPool,
    ProjectSecretCredentialProvider,
    QwenClient,
    QwenClientError,
    async_managed_qwen_client_pool_from_settings,
    async_qwen_client_from_settings,
    parse_single_json_object,
    qwen_client_config_from_settings,
    qwen_client_from_settings,
    validate_base_url,
    validate_loopback_base_url,
)
from image_correction.qwen_client import (
    QwenClientConfig as RuntimeQwenClientConfig,
)
from image_correction.secrets import SecretLoader
from image_correction.vlm_prompts import ImageManifestEntry, VlmPromptRenderer
from image_correction.vlm_runtime import UnsupportedRuntimeSettingError
from tests.config_factories import TestQwenClientConfig as QwenClientConfig
from tests.config_factories import vlm_request_parameters

PNG = b"\x89PNG\r\n\x1a\n" + b"test-image"


class FakeTransport:
    def __init__(self, responses: list[Any] | None = None, error: Exception | None = None) -> None:
        self.responses = list(responses or [])
        self.error = error
        self.calls: list[dict[str, Any]] = []
        self.closed = False

    def create_completion(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        return self.responses.pop(0)

    def close(self) -> None:
        self.closed = True


class AsyncFakeTransport:
    def __init__(self, responses: list[Any] | None = None) -> None:
        self.responses = list(responses or [])
        self.calls: list[dict[str, Any]] = []
        self.closed = False

    async def create_completion(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        return self.responses.pop(0)

    async def close(self) -> None:
        self.closed = True


def _response(content: str, *, finish: str = "stop", model: str = "qwen-local") -> dict[str, Any]:
    return {
        "id": "completion-1",
        "model": model,
        "choices": [{"finish_reason": finish, "message": {"content": content}}],
    }


def _project_and_image(project_tmp: Path) -> tuple[Path, LocalImageAttachment]:
    root = project_tmp / "client-project"
    image_path = root / "runs" / "run-1" / "source.png"
    image_path.parent.mkdir(parents=True, exist_ok=True)
    image_path.write_bytes(PNG)
    manifest = ImageManifestEntry(
        label="SOURCE",
        image_id="source-1",
        sha256=hashlib.sha256(PNG).hexdigest(),
        width=1,
        height=1,
    )
    return root, LocalImageAttachment(manifest=manifest, path=image_path)


def _prompt(project_root: Path, manifest: ImageManifestEntry):
    return VlmPromptRenderer(project_root).render_audit(
        original_prompt="one fox",
        source_metadata={"source_image_id": "source-1"},
        user_selections={},
        knowledge_candidates=[],
        images=(manifest,),
        policy_summary={},
        audit_plan_json_schema={"type": "object"},
    )


@pytest.mark.parametrize(
    "url",
    [
        "",
        "https://api.openai.com/v1",
        "http://localhost:8080/v1",
        "http://127.0.0.1/v1",
        "http://127.0.0.1:8080/other",
        "http://user:secret@127.0.0.1:8080/v1",
        "file:///v1",
    ],
)
def test_requires_explicit_numeric_loopback_endpoint(url: str) -> None:
    with pytest.raises(ValueError):
        validate_loopback_base_url(url)


def test_normalizes_ipv4_and_ipv6_loopback_urls() -> None:
    assert validate_loopback_base_url("http://127.0.0.1:8080/v1/") == "http://127.0.0.1:8080/v1"
    assert validate_loopback_base_url("http://[::1]:8080/v1") == "http://[::1]:8080/v1"


def test_remote_endpoint_requires_explicit_authorization_and_https() -> None:
    with pytest.raises(ValueError, match="explicit authorization"):
        validate_base_url("https://qwen.internal.example:8443/v1")
    with pytest.raises(ValueError, match="must use HTTPS"):
        validate_base_url("http://qwen.internal.example:8080/v1", allow_remote_endpoint=True)
    assert (
        validate_base_url("https://QWEN.internal.example:8443/v1/", allow_remote_endpoint=True)
        == "https://qwen.internal.example:8443/v1"
    )


def test_production_remote_endpoint_requires_opaque_credential_provider(
    project_tmp: Path,
) -> None:
    root = project_tmp / "remote-client"
    root.mkdir(exist_ok=True)
    config = QwenClientConfig(
        base_url="https://qwen.internal.example:8443/v1",
        expected_model="qwen-local",
        allow_remote_endpoint=True,
    )
    with pytest.raises(ValueError, match="credential provider"):
        QwenClient(project_root=root, config=config)
    with pytest.raises(ValueError, match="credential provider"):
        AsyncQwenClient(project_root=root, config=config)

    client = QwenClient(
        project_root=root,
        config=config,
        credential_provider=lambda: "dummy-test-credential",
    )
    client.close()


def test_client_factories_cover_managed_and_external_profiles_without_eager_secret_read(
    project_root: Path,
) -> None:
    from image_correction.config import load_runtime_settings

    managed = load_runtime_settings("configs/dev.yaml", project_root)
    config = qwen_client_config_from_settings(managed, stage="base")
    assert config.base_url == "http://127.0.0.1:8080/v1"
    assert config.max_output_tokens == managed.settings.vision.max_output_tokens
    assert config.structured_output == "json_schema"
    assert config.runtime == "llama_cpp"
    assert config.stage_role == "base"
    assert config.request == vlm_request_parameters()

    external = load_runtime_settings("configs/external-qwen.example.yaml", project_root)
    external_config = qwen_client_config_from_settings(external, stage="audit")
    assert external_config.structured_output == "json_schema"
    assert external_config.stage_role == "audit"
    assert external_config.request.top_k is None
    assert external_config.request.min_p is None
    client = qwen_client_from_settings(external, stage="verification")
    client.close()


def test_managed_client_session_uses_exact_leased_replica_endpoint(project_root: Path) -> None:
    from image_correction.config import load_runtime_settings

    resolved = load_runtime_settings("configs/dev.yaml", project_root)
    seen_urls: list[str] = []
    transport = FakeTransport()

    class Supervisor:
        base_url = "http://127.0.0.1:8083/v1"

    class Pool:
        @contextmanager
        def lease(self):
            yield Supervisor()

        def stop(self) -> None:
            return None

    @contextmanager
    def build_client(config: QwenClientConfig):
        seen_urls.append(config.base_url)
        with QwenClient(
            project_root=project_root,
            config=config,
            transport=transport,
        ) as client:
            yield client

    clients = ManagedQwenClientPool(
        resolved,
        pool=Pool(),  # type: ignore[arg-type]
        client_context_builder=build_client,
    )
    with clients.session(stage="base") as session:
        assert session.base_url == Supervisor.base_url
        assert session.client is not None

    assert seen_urls == [Supervisor.base_url]
    assert transport.closed


def test_official_transport_sends_json_schema_and_closes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict[str, Any]] = []

    class Completions:
        def create(self, **kwargs: Any) -> dict[str, Any]:
            calls.append(kwargs)
            return _response('{"ok":true}', model="qwen-local")

    class FakeOpenAI:
        def __init__(self, **kwargs: Any) -> None:
            self.arguments = kwargs
            self.chat = SimpleNamespace(completions=Completions())
            self.closed = False

        def close(self) -> None:
            self.closed = True

    from types import SimpleNamespace

    monkeypatch.setattr(openai, "OpenAI", FakeOpenAI)
    monkeypatch.setattr(
        openai,
        "DefaultHttpxClient",
        lambda **kwargs: SimpleNamespace(arguments=kwargs),
    )
    transport = client_module._OfficialOpenAITransport(
        QwenClientConfig(
            base_url="http://127.0.0.1:8080/v1",
            expected_model="qwen-local",
            sampling_temperature=0.35,
            sampling_top_p=0.72,
            sampling_top_k=23,
            sampling_min_p=0.11,
            sampling_presence_penalty=0.4,
            max_output_tokens=10,
            transport_retries=2,
        ),
        None,
    )
    # The configured retry count reaches the SDK's documented ``max_retries``.
    assert transport._client.arguments["max_retries"] == 2
    response = transport.create_completion(
        messages=(),
        model="qwen-local",
        timeout_seconds=5,
        max_output_tokens=10,
        response_schema={"type": "object"},
    )
    with pytest.raises(QwenClientError, match="requires a response schema"):
        transport.create_completion(
            messages=(),
            model="qwen-local",
            timeout_seconds=5,
            max_output_tokens=10,
            response_schema=None,
        )
    transport.close()

    assert response["model"] == "qwen-local"
    assert calls[0]["response_format"]["type"] == "json_schema"
    assert len(calls) == 1
    assert all(call["temperature"] == 0.35 for call in calls)
    assert all(call["top_p"] == 0.72 for call in calls)
    assert all(call["presence_penalty"] == 0.4 for call in calls)
    assert all(call["frequency_penalty"] == 0.0 for call in calls)
    assert all(
        call["extra_body"]
        == {
            "chat_template_kwargs": {"enable_thinking": False},
            "top_k": 23,
            "min_p": 0.11,
            "repeat_penalty": 1.0,
        }
        for call in calls
    )
    assert all(call["max_tokens"] == 10 for call in calls)
    assert all("seed" not in call and "stop" not in call for call in calls)


@pytest.mark.parametrize("mode", ["json_schema", "json_object"])
def test_installed_sync_sdk_serializes_selected_response_format_without_network(
    monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    seen: list[dict[str, Any]] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        assert request.url.path == "/v1/chat/completions"
        return httpx.Response(
            200,
            json={
                "id": "synthetic-response",
                "object": "chat.completion",
                "created": 0,
                "model": "qwen-local",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": '{"ok":true}'},
                        "finish_reason": "stop",
                    }
                ],
            },
        )

    monkeypatch.setattr(
        openai,
        "DefaultHttpxClient",
        lambda **_kwargs: httpx.Client(transport=httpx.MockTransport(handle), trust_env=False),
    )
    transport = client_module._OfficialOpenAITransport(
        QwenClientConfig(
            base_url="http://127.0.0.1:8080/v1",
            expected_model="qwen-local",
            structured_output=mode,
            max_output_tokens=10,
        ),
        None,
    )
    image_url = "data:image/png;base64," + base64.b64encode(PNG).decode("ascii")
    messages = [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "synthetic"},
                {"type": "image_url", "image_url": {"url": image_url}},
                {"type": "text", "text": "return JSON"},
            ],
        }
    ]
    if mode == "json_schema":
        with pytest.raises(QwenClientError, match="requires a response schema"):
            transport.create_completion(
                messages=messages,
                model="qwen-local",
                timeout_seconds=5.0,
                max_output_tokens=10,
                response_schema=None,
            )
        assert seen == []
    response = transport.create_completion(
        messages=messages,
        model="qwen-local",
        timeout_seconds=5.0,
        max_output_tokens=10,
        response_schema={"type": "object", "properties": {"ok": {"type": "boolean"}}},
    )
    transport.close()

    assert response.choices[0].message.content == '{"ok":true}'
    assert seen[0]["messages"] == messages
    assert seen[0]["max_tokens"] == 10
    assert seen[0]["chat_template_kwargs"] == {"enable_thinking": False}
    assert seen[0]["repeat_penalty"] == 1.0
    assert seen[0]["frequency_penalty"] == 0.0
    assert seen[0]["response_format"]["type"] == mode
    if mode == "json_schema":
        assert seen[0]["response_format"]["json_schema"]["schema"]["properties"] == {
            "ok": {"type": "boolean"}
        }
    else:
        assert seen[0]["response_format"] == {"type": "json_object"}


@pytest.mark.asyncio
async def test_official_async_transport_uses_lazy_credential_and_closes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import SimpleNamespace

    calls: list[dict[str, Any]] = []
    credential_reads = 0
    instances: list[Any] = []

    class Completions:
        def __init__(self, client: Any) -> None:
            self._client = client

        async def create(self, **kwargs: Any) -> dict[str, Any]:
            calls.append(kwargs)
            assert await self._client.arguments["api_key"]() == "opaque-test-key"
            return _response('{"ok":true}', model="qwen-local")

    class FakeAsyncOpenAI:
        def __init__(self, **kwargs: Any) -> None:
            self.arguments = kwargs
            self.chat = SimpleNamespace(completions=Completions(self))
            self.closed = False
            instances.append(self)

        async def close(self) -> None:
            self.closed = True

    def credential() -> str:
        nonlocal credential_reads
        credential_reads += 1
        return "opaque-test-key"

    monkeypatch.setattr(openai, "AsyncOpenAI", FakeAsyncOpenAI)
    monkeypatch.setattr(
        openai,
        "DefaultAsyncHttpxClient",
        lambda **kwargs: SimpleNamespace(arguments=kwargs),
    )
    transport = client_module._OfficialAsyncOpenAITransport(
        QwenClientConfig(
            base_url="https://qwen.internal.example:8443/v1",
            expected_model="qwen-local",
            allow_remote_endpoint=True,
            sampling_temperature=0.25,
            sampling_top_p=0.82,
            sampling_presence_penalty=-0.3,
            max_output_tokens=10,
            transport_retries=3,
        ),
        credential,
    )

    assert credential_reads == 0
    response = await transport.create_completion(
        messages=(),
        model="qwen-local",
        timeout_seconds=0.25,
        max_output_tokens=10,
        response_schema={"type": "object"},
    )
    await transport.close()

    assert response["model"] == "qwen-local"
    assert credential_reads == 1
    assert calls[0]["timeout"] == 0.25
    # The configured retry count reaches the SDK's documented ``max_retries``.
    assert instances[0].arguments["max_retries"] == 3
    assert instances[0].closed
    assert calls[0]["temperature"] == 0.25
    assert calls[0]["top_p"] == 0.82
    assert calls[0]["presence_penalty"] == -0.3
    assert calls[0]["max_tokens"] == 10
    assert calls[0]["extra_body"] == {
        "chat_template_kwargs": {"enable_thinking": False},
        "repeat_penalty": 1.0,
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["json_schema", "json_object"])
async def test_installed_async_sdk_serializes_selected_response_format_without_network(
    monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    seen: list[dict[str, Any]] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        assert request.url.path == "/v1/chat/completions"
        return httpx.Response(
            200,
            json={
                "id": "synthetic-response",
                "object": "chat.completion",
                "created": 0,
                "model": "qwen-local",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": '{"ok":true}'},
                        "finish_reason": "stop",
                    }
                ],
            },
        )

    monkeypatch.setattr(
        openai,
        "DefaultAsyncHttpxClient",
        lambda **_kwargs: httpx.AsyncClient(transport=httpx.MockTransport(handle), trust_env=False),
    )
    transport = client_module._OfficialAsyncOpenAITransport(
        QwenClientConfig(
            base_url="http://127.0.0.1:8080/v1",
            expected_model="qwen-local",
            structured_output=mode,
            max_output_tokens=10,
        ),
        None,
    )
    if mode == "json_schema":
        with pytest.raises(QwenClientError, match="requires a response schema"):
            await transport.create_completion(
                messages=[{"role": "user", "content": "synthetic"}],
                model="qwen-local",
                timeout_seconds=5.0,
                max_output_tokens=10,
                response_schema=None,
            )
        assert seen == []
    response = await transport.create_completion(
        messages=[{"role": "user", "content": "synthetic"}],
        model="qwen-local",
        timeout_seconds=5.0,
        max_output_tokens=10,
        response_schema={"type": "object", "properties": {"ok": {"type": "boolean"}}},
    )
    await transport.close()

    assert response.choices[0].message.content == '{"ok":true}'
    assert seen[0]["response_format"]["type"] == mode
    if mode == "json_schema":
        assert seen[0]["response_format"]["json_schema"]["schema"]["properties"] == {
            "ok": {"type": "boolean"}
        }
    else:
        assert seen[0]["response_format"] == {"type": "json_object"}


@pytest.mark.asyncio
async def test_official_async_managed_transport_forwards_sampler_extensions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import SimpleNamespace

    calls: list[dict[str, Any]] = []

    class Completions:
        async def create(self, **kwargs: Any) -> dict[str, Any]:
            calls.append(kwargs)
            return _response('{"ok":true}', model="qwen-local")

    class FakeAsyncOpenAI:
        def __init__(self, **_kwargs: Any) -> None:
            self.chat = SimpleNamespace(completions=Completions())

        async def close(self) -> None:
            return None

    monkeypatch.setattr(openai, "AsyncOpenAI", FakeAsyncOpenAI)
    monkeypatch.setattr(openai, "DefaultAsyncHttpxClient", lambda **_kwargs: SimpleNamespace())
    transport = client_module._OfficialAsyncOpenAITransport(
        QwenClientConfig(
            base_url="http://127.0.0.1:8080/v1",
            expected_model="qwen-local",
            sampling_temperature=0.6,
            sampling_top_p=0.7,
            sampling_top_k=13,
            sampling_min_p=0.2,
            sampling_presence_penalty=0.5,
            max_output_tokens=17,
        ),
        None,
    )

    await transport.create_completion(
        messages=(),
        model="qwen-local",
        timeout_seconds=1.0,
        max_output_tokens=17,
        response_schema={"type": "object"},
    )
    await transport.close()

    assert calls[0]["temperature"] == 0.6
    assert calls[0]["top_p"] == 0.7
    assert calls[0]["presence_penalty"] == 0.5
    assert calls[0]["extra_body"] == {
        "chat_template_kwargs": {"enable_thinking": False},
        "top_k": 13,
        "min_p": 0.2,
        "repeat_penalty": 1.0,
    }
    assert calls[0]["max_tokens"] == 17


def test_direct_qwen_client_config_requires_explicit_request_settings() -> None:
    with pytest.raises(TypeError):
        RuntimeQwenClientConfig(  # type: ignore[call-arg]
            base_url="http://127.0.0.1:8080/v1", expected_model="qwen-local"
        )
    with pytest.raises(TypeError):
        RuntimeQwenClientConfig(  # type: ignore[call-arg]
            base_url="http://127.0.0.1:8080/v1",
            expected_model="qwen-local",
            structured_output="json_schema",
            runtime="llama_cpp",
            stage_role="base",
        )
    for override in (
        {"structured_output": "capability_checked"},
        {"structured_output": None},
        {"structured_output": []},
        {"runtime": "ollama"},
        {"stage_role": "judge"},
        {"request": {"temperature": 0.0}},
        {"sampling_temperature": True},
        {"sampling_top_p": 0.0},
        {"sampling_top_k": -1},
        {"sampling_min_p": float("nan")},
        {"sampling_presence_penalty": 3.0},
    ):
        with pytest.raises(ValueError):
            QwenClientConfig(
                base_url="http://127.0.0.1:8080/v1",
                expected_model="qwen-local",
                **override,
            )
    disabled_top_k = QwenClientConfig(
        base_url="http://127.0.0.1:8080/v1",
        expected_model="qwen-local",
        sampling_top_k=0,
    )
    assert disabled_top_k.request_fields().extra_body["top_k"] == 0
    with pytest.raises(UnsupportedRuntimeSettingError, match="top_k"):
        QwenClientConfig(
            base_url="https://qwen.internal.example:8443/v1",
            expected_model="qwen-local",
            allow_remote_endpoint=True,
            runtime="sglang",
            sampling_top_k=0,
        )


def test_project_secret_credential_provider_has_redacted_representation(project_tmp) -> None:
    root = project_tmp / "credential-project"
    root.mkdir(exist_ok=True)
    provider = ProjectSecretCredentialProvider(
        SecretLoader(ProjectPaths(root)), ".secrets/qwen.api-key"
    )

    assert repr(provider) == "ProjectSecretCredentialProvider(<redacted>)"
    assert "qwen.api-key" not in repr(provider)


def test_project_secret_credential_provider_loads_only_on_call() -> None:
    loaded: list[str] = []

    class Loader:
        def load(self, path: str) -> Any:
            loaded.append(path)
            return SimpleNamespace(value="opaque-test-value")

    from types import SimpleNamespace

    provider = ProjectSecretCredentialProvider(  # type: ignore[arg-type]
        Loader(), ".secrets/qwen.api-key"
    )
    assert loaded == []
    assert provider() == "opaque-test-value"
    assert loaded == [".secrets/qwen.api-key"]


@pytest.mark.parametrize("retries", [-1, True, 1.0, "1"])
def test_transport_retries_must_be_a_non_negative_integer(retries: object) -> None:
    with pytest.raises(ValueError, match="transport_retries must be a non-negative integer"):
        QwenClientConfig(
            base_url="http://127.0.0.1:8080/v1",
            expected_model="qwen-local",
            transport_retries=retries,
        )
    assert (
        QwenClientConfig(
            base_url="http://127.0.0.1:8080/v1",
            expected_model="qwen-local",
            transport_retries=2,
        ).transport_retries
        == 2
    )


def test_request_rejects_invalid_extra_call_budget(project_root, project_tmp) -> None:
    client_root, attachment = _project_and_image(project_tmp)
    client = QwenClient(
        project_root=client_root,
        config=QwenClientConfig(base_url="http://127.0.0.1:8080/v1", expected_model="qwen-local"),
        transport=FakeTransport([_response("{}")]),
    )
    for budget in (True, -1):
        with pytest.raises(ValueError, match="extra_call_budget"):
            client.request_validated(
                prompt=_prompt(project_root, attachment.manifest),
                images=(attachment,),
                owner_run_id="run-1",
                validator=dict,
                extra_call_budget=budget,  # type: ignore[arg-type]
            )
    with pytest.raises(ValueError, match="timeout_seconds"):
        QwenClientConfig(
            base_url="http://127.0.0.1:8080/v1",
            expected_model="qwen-local",
            timeout_seconds=float("inf"),
        )


@pytest.mark.parametrize("path_style", ["native", "forward_slash", "relative_forward_slash"])
def test_sends_ordered_project_local_images_as_data_urls(
    project_root, project_tmp, path_style: str
) -> None:
    client_root, attachment = _project_and_image(project_tmp)
    declared_path = str(attachment.path)
    if path_style == "forward_slash":
        declared_path = attachment.path.as_posix()
    elif path_style == "relative_forward_slash":
        declared_path = attachment.path.relative_to(client_root).as_posix()
    attachment = LocalImageAttachment(attachment.manifest, declared_path)
    transport = FakeTransport([_response('{"ok":true}')])
    prompt = _prompt(project_root, attachment.manifest)
    client = QwenClient(
        project_root=client_root,
        config=QwenClientConfig(base_url="http://127.0.0.1:8080/v1", expected_model="qwen-local"),
        transport=transport,
    )

    result = client.request_validated(
        prompt=prompt,
        images=(attachment,),
        owner_run_id="run-1",
        validator=dict,
    )

    call = transport.calls[0]
    assert call["model"] == "qwen-local"
    assert call["timeout_seconds"] == 60.0
    assert call["max_output_tokens"] == 8192
    user_content = call["messages"][1]["content"]
    assert user_content[0] == {"type": "text", "text": "IMAGE_LABEL: SOURCE"}
    url = user_content[1]["image_url"]["url"]
    assert url == "data:image/png;base64," + base64.b64encode(PNG).decode("ascii")
    assert user_content[2]["type"] == "text"
    assert declared_path not in repr(call)
    assert result.value == {"ok": True}
    assert result.raw_responses[0].owner_run_id == "run-1"
    assert "test-image" not in repr(result.raw_responses[0])


def test_rejects_outside_path_hash_mismatch_and_remote_url_shape(project_root, project_tmp) -> None:
    client_root, attachment = _project_and_image(project_tmp)
    prompt = _prompt(project_root, attachment.manifest)
    client = QwenClient(
        project_root=client_root,
        config=QwenClientConfig(base_url="http://127.0.0.1:8080/v1", expected_model="qwen-local"),
        transport=FakeTransport([_response("{}")]),
    )
    outside = LocalImageAttachment(manifest=attachment.manifest, path=project_tmp / "outside.png")
    with pytest.raises(QwenClientError, match="authorized project run area") as captured:
        client.request_validated(
            prompt=prompt, images=(outside,), owner_run_id="run-1", validator=dict
        )
    assert str(outside.path) not in str(captured.value)

    foreign_windows_path = LocalImageAttachment(
        manifest=attachment.manifest, path="Z:\\foreign-project\\runs\\run-1\\source.png"
    )
    with pytest.raises(QwenClientError, match="authorized project run area"):
        client.request_validated(
            prompt=prompt,
            images=(foreign_windows_path,),
            owner_run_id="run-1",
            validator=dict,
        )

    bad_manifest = ImageManifestEntry(
        label="SOURCE", image_id="source-1", sha256="0" * 64, width=1, height=1
    )
    bad_prompt = _prompt(project_root, bad_manifest)
    with pytest.raises(QwenClientError, match="hash does not match"):
        client.request_validated(
            prompt=bad_prompt,
            images=(LocalImageAttachment(bad_manifest, attachment.path),),
            owner_run_id="run-1",
            validator=dict,
        )


@pytest.mark.parametrize(
    ("response", "code"),
    [
        (_response("{}", model="other-model"), "model_mismatch"),
        (_response("{}", finish="length"), "truncated_response"),
        (_response("{}", finish="tool_calls"), "unsupported_finish_state"),
        ({"model": "qwen-local", "choices": []}, "invalid_completion"),
    ],
)
def test_rejects_model_and_finish_state_failures(
    project_root, project_tmp, response: dict[str, Any], code: str
) -> None:
    client_root, attachment = _project_and_image(project_tmp)
    client = QwenClient(
        project_root=client_root,
        config=QwenClientConfig(base_url="http://127.0.0.1:8080/v1", expected_model="qwen-local"),
        transport=FakeTransport([response]),
    )
    with pytest.raises(QwenClientError) as captured:
        client.request_validated(
            prompt=_prompt(project_root, attachment.manifest),
            images=(attachment,),
            owner_run_id="run-1",
            validator=dict,
        )
    assert captured.value.code == code


@pytest.mark.parametrize(
    "content",
    [
        'prose {"ok":true}',
        '```json\n{"ok":true}\n```',
        '{"a":1}{"b":2}',
        "[1,2]",
        '{"x":NaN}',
        '{"x":1,"x":2}',
    ],
)
def test_strict_json_parser_rejects_non_single_objects(content: str) -> None:
    with pytest.raises(QwenClientError):
        parse_single_json_object(content, 1024)


class RequiredObject(BaseModel):
    model_config = ConfigDict(extra="forbid")
    required: bool


def test_spends_at_most_one_shared_call_on_structural_repair(project_root, project_tmp) -> None:
    client_root, attachment = _project_and_image(project_tmp)
    transport = FakeTransport(
        [
            _response('{"wrong":true}'),
            _response(
                '{"repair_status":"repaired","repaired":{"required":true},'
                '"reason":"renamed unambiguous field"}'
            ),
        ]
    )
    client = QwenClient(
        project_root=client_root,
        config=QwenClientConfig(base_url="http://127.0.0.1:8080/v1", expected_model="qwen-local"),
        transport=transport,
    )
    renderer = VlmPromptRenderer(project_root)

    result = client.request_validated(
        prompt=_prompt(project_root, attachment.manifest),
        images=(attachment,),
        owner_run_id="run-1",
        validator=RequiredObject.model_validate,
        repair_renderer=renderer,
        expected_schema=RequiredObject.model_json_schema(),
        extra_call_budget=5,
    )

    assert result.value.required is True
    assert result.repaired is True
    assert len(result.raw_responses) == 2
    assert len(transport.calls) == 2
    assert transport.calls[1]["messages"][1]["content"][0]["type"] == "text"
    repair_schema = transport.calls[1]["response_schema"]
    assert repair_schema["properties"]["repair_status"]["enum"] == [
        "repaired",
        "unrepairable",
    ]
    assert repair_schema["properties"]["repaired"]["anyOf"] == [
        {"type": "object", "additionalProperties": True},
        {"type": "null"},
    ]


def test_repair_diagnostics_do_not_reflect_attacker_field_names(
    project_root: Path,
    project_tmp: Path,
) -> None:
    marker = "private-attacker-controlled-field"
    client_root, attachment = _project_and_image(project_tmp)
    transport = FakeTransport(
        [
            _response('{"' + marker + '":true}'),
            _response(
                '{"repair_status":"repaired","repaired":{"required":true},'
                '"reason":"fixed structure"}'
            ),
        ]
    )
    client = QwenClient(
        project_root=client_root,
        config=QwenClientConfig(base_url="http://127.0.0.1:8080/v1", expected_model="qwen-local"),
        transport=transport,
    )
    result = client.request_validated(
        prompt=_prompt(project_root, attachment.manifest),
        images=(attachment,),
        owner_run_id="run-1",
        validator=RequiredObject.model_validate,
        repair_renderer=VlmPromptRenderer(project_root),
        expected_schema=RequiredObject.model_json_schema(),
        extra_call_budget=1,
    )

    assert result.value.required is True
    repair_text = transport.calls[1]["messages"][1]["content"][0]["text"]
    diagnostics = repair_text.split("VALIDATION_ERRORS_JSON: ", 1)[1].splitlines()[0]
    assert marker not in diagnostics


def test_owner_run_id_and_response_metadata_are_strictly_bounded(
    project_root: Path,
    project_tmp: Path,
) -> None:
    client_root, attachment = _project_and_image(project_tmp)
    client = QwenClient(
        project_root=client_root,
        config=QwenClientConfig(base_url="http://127.0.0.1:8080/v1", expected_model="qwen-local"),
        transport=FakeTransport([_response("{}")]),
    )
    with pytest.raises(ValueError):
        client.request_validated(
            prompt=_prompt(project_root, attachment.manifest),
            images=(attachment,),
            owner_run_id="bad/run",
            validator=dict,
        )

    invalid = FakeTransport(
        [{"model": 7, "choices": [{"finish_reason": "stop", "message": {"content": "{}"}}]}]
    )
    client = QwenClient(
        project_root=client_root,
        config=QwenClientConfig(base_url="http://127.0.0.1:8080/v1", expected_model="qwen-local"),
        transport=invalid,
    )
    with pytest.raises(QwenClientError) as captured:
        client.request_validated(
            prompt=_prompt(project_root, attachment.manifest),
            images=(attachment,),
            owner_run_id="run-1",
            validator=dict,
        )
    assert captured.value.code == "invalid_completion"


@pytest.mark.parametrize("mode", ["json_schema", "json_object"])
def test_does_not_repair_semantic_validation_or_truncation(
    project_root, project_tmp, mode: str
) -> None:
    client_root, attachment = _project_and_image(project_tmp)
    transport = FakeTransport([_response('{"ok":true}')])
    client = QwenClient(
        project_root=client_root,
        config=QwenClientConfig(
            base_url="http://127.0.0.1:8080/v1",
            expected_model="qwen-local",
            structured_output=mode,
        ),
        transport=transport,
    )

    def semantic_failure(_: Any) -> Any:
        raise ValueError("unsupported semantic meaning with private payload")

    with pytest.raises(QwenClientError) as captured:
        client.request_validated(
            prompt=_prompt(project_root, attachment.manifest),
            images=(attachment,),
            owner_run_id="run-1",
            validator=semantic_failure,
            repair_renderer=VlmPromptRenderer(project_root),
            expected_schema={"type": "object"},
            extra_call_budget=1,
        )
    assert captured.value.code == "response_validation_failed"
    assert len(transport.calls) == 1
    assert "private payload" not in str(captured.value)
    assert len(captured.value.raw_responses) == 1
    assert "private payload" not in repr(captured.value.raw_responses[0])


def test_transport_errors_are_redacted_and_client_closes(project_root, project_tmp) -> None:
    client_root, attachment = _project_and_image(project_tmp)
    private_detail = str(attachment.path)
    transport = FakeTransport(error=TimeoutError(private_detail))
    client = QwenClient(
        project_root=client_root,
        config=QwenClientConfig(base_url="http://127.0.0.1:8080/v1", expected_model="qwen-local"),
        transport=transport,
    )
    with pytest.raises(QwenClientError) as captured:
        client.request_validated(
            prompt=_prompt(project_root, attachment.manifest),
            images=(attachment,),
            owner_run_id="run-1",
            validator=dict,
        )
    assert captured.value.code == "deadline_exceeded"
    assert private_detail not in str(captured.value)
    client.close()
    assert transport.closed is True


@pytest.mark.asyncio
async def test_async_qwen_client_forwards_remaining_timeout_and_closes(
    project_tmp: Path,
) -> None:
    root = project_tmp / "async-client"
    root.mkdir(exist_ok=True)
    transport = AsyncFakeTransport([_response('{"ok":true}', model="qwen-local")])
    image = InlineImageAttachment(
        label="SOURCE",
        image_id="source-1",
        sha256=hashlib.sha256(PNG).hexdigest(),
        media_type="image/png",
        width=1,
        height=1,
        data=PNG,
    )
    async with AsyncQwenClient(
        project_root=root,
        config=QwenClientConfig(
            base_url="http://127.0.0.1:8080/v1",
            expected_model="qwen-local",
            timeout_seconds=5.0,
        ),
        transport=transport,
    ) as client:
        response = await client.request_inline_completion(
            system_text="Return JSON.",
            user_text="Inspect SOURCE.",
            images=(image,),
            owner_run_id="async-run",
            stage="requirement_normal",
            response_schema={"type": "object"},
            timeout_seconds=0.25,
        )

    assert response.content == '{"ok":true}'
    assert transport.calls[0]["timeout_seconds"] == 0.25
    assert transport.closed


@pytest.mark.asyncio
async def test_async_qwen_client_cancellation_closes_transport(project_tmp: Path) -> None:
    root = project_tmp / "async-cancel"
    root.mkdir(exist_ok=True)
    entered = asyncio.Event()

    class BlockingTransport(AsyncFakeTransport):
        async def create_completion(self, **kwargs: Any) -> Any:
            self.calls.append(kwargs)
            entered.set()
            await asyncio.Event().wait()
            raise AssertionError("cancelled HTTP request must not complete")

    transport = BlockingTransport()
    image = InlineImageAttachment(
        label="SOURCE",
        image_id="source-1",
        sha256=hashlib.sha256(PNG).hexdigest(),
        media_type="image/png",
        width=1,
        height=1,
        data=PNG,
    )

    async def run() -> None:
        async with AsyncQwenClient(
            project_root=root,
            config=QwenClientConfig(
                base_url="http://127.0.0.1:8080/v1",
                expected_model="qwen-local",
            ),
            transport=transport,
        ) as client:
            await client.request_inline_completion(
                system_text="Return JSON.",
                user_text="Inspect SOURCE.",
                images=(image,),
                owner_run_id="cancel-run",
                stage="requirement_normal",
                response_schema={"type": "object"},
                timeout_seconds=1.0,
            )

    task = asyncio.create_task(run())
    await asyncio.wait_for(entered.wait(), timeout=1.0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, timeout=0.1)

    assert transport.closed


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("transport_error", "expected_code"),
    [
        (TimeoutError("private timeout"), "deadline_exceeded"),
        (RuntimeError("private endpoint detail"), "service_unavailable"),
    ],
)
async def test_async_qwen_client_maps_transport_errors_without_private_details(
    project_tmp: Path,
    transport_error: Exception,
    expected_code: str,
) -> None:
    root = project_tmp / f"async-error-{expected_code}"
    root.mkdir(exist_ok=True)

    class FailingTransport(AsyncFakeTransport):
        async def create_completion(self, **kwargs: Any) -> Any:
            self.calls.append(kwargs)
            raise transport_error

    transport = FailingTransport()
    client = AsyncQwenClient(
        project_root=root,
        config=QwenClientConfig(
            base_url="http://127.0.0.1:8080/v1",
            expected_model="qwen-local",
        ),
        transport=transport,
    )
    image = InlineImageAttachment(
        label="SOURCE",
        image_id="source-1",
        sha256=hashlib.sha256(PNG).hexdigest(),
        media_type="image/png",
        width=1,
        height=1,
        data=PNG,
    )

    with pytest.raises(QwenClientError) as caught:
        await client.request_inline_completion(
            system_text="Return JSON.",
            user_text="Inspect SOURCE.",
            images=(image,),
            owner_run_id="error-run",
            stage="requirement_normal",
            response_schema={"type": "object"},
            timeout_seconds=1.0,
        )
    await client.close()

    assert caught.value.code == expected_code
    assert str(transport_error) not in str(caught.value)
    assert transport.closed


@pytest.mark.asyncio
@pytest.mark.parametrize("valid_endpoint", [True, False])
async def test_async_managed_pool_reserves_cleanup_and_releases_lease(
    project_root: Path,
    valid_endpoint: bool,
) -> None:
    from image_correction.config import load_runtime_settings

    resolved = load_runtime_settings("configs/dev.yaml", project_root)
    entered_deadlines: list[float] = []
    released = Event()
    loop_thread = get_ident()
    release_threads: list[int] = []
    transport = AsyncFakeTransport()
    endpoint = "http://127.0.0.1:18083/v1"

    class Supervisor:
        base_url = endpoint if valid_endpoint else "invalid"

    class Pool:
        maximum_stop_seconds = 0.05

        @contextmanager
        def lease(
            self,
            *,
            deadline: float,
            shutdown_deadline: float,
            cancel_event: Event,
        ):
            assert not cancel_event.is_set()
            assert deadline < shutdown_deadline
            entered_deadlines.append(deadline)
            try:
                yield Supervisor()
            finally:
                release_threads.append(get_ident())
                released.set()

    @asynccontextmanager
    async def build(config: QwenClientConfig):
        assert config.base_url == endpoint
        async with AsyncQwenClient(
            project_root=project_root,
            config=config,
            transport=transport,
        ) as client:
            yield client

    clients = AsyncManagedQwenClientPool(
        resolved,
        pool=Pool(),  # type: ignore[arg-type]
        stage="planner",
        client_context_builder=build,
    )
    deadline = asyncio.get_running_loop().time() + 1.0
    work_deadline = deadline - 0.1

    if valid_endpoint:
        async with clients.lease(deadline, work_deadline):
            pass
    else:
        with pytest.raises(ValueError, match="base_url"):
            async with clients.lease(deadline, work_deadline):
                pytest.fail("invalid supervisor endpoint yielded a client")

    assert entered_deadlines[0] == pytest.approx(work_deadline)
    assert released.is_set()
    assert release_threads[0] != loop_thread, "lease release must stay off the event loop"
    assert transport.closed is valid_endpoint


@pytest.mark.asyncio
async def test_async_managed_pool_cancels_startup_and_waits_for_cleanup(
    project_root: Path,
) -> None:
    from image_correction.config import load_runtime_settings

    resolved = load_runtime_settings("configs/dev.yaml", project_root)
    entered = Event()
    cleaned = Event()

    class Pool:
        maximum_stop_seconds = 0.05

        @contextmanager
        def lease(
            self,
            *,
            deadline: float,
            shutdown_deadline: float,
            cancel_event: Event,
        ):
            assert deadline < shutdown_deadline
            entered.set()
            assert cancel_event.wait(30)
            cleaned.set()
            raise RuntimeError("startup cancelled")
            yield  # pragma: no cover

    clients = AsyncManagedQwenClientPool(
        resolved,
        pool=Pool(),  # type: ignore[arg-type]
        stage="planner",
    )

    async def acquire() -> None:
        deadline = asyncio.get_running_loop().time() + 1.0
        async with clients.lease(deadline, deadline - 0.1):
            raise AssertionError("cancelled startup must not yield a client")

    task = asyncio.create_task(acquire())
    assert await asyncio.to_thread(entered.wait, 1.0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, timeout=30)

    assert cleaned.is_set()
    assert not clients._cleanup_tasks


@pytest.mark.asyncio
@pytest.mark.parametrize("outcome", ["success", "failure", "exit_failure"])
@pytest.mark.parametrize("cancel_drain", [False, True])
async def test_async_managed_pool_repeated_cancel_owns_late_startup(
    project_root: Path, monkeypatch, outcome: str, cancel_drain: bool
) -> None:
    """Labelled startup double; events force both cancellation ownership windows."""
    from image_correction.config import load_runtime_settings

    loop = asyncio.get_running_loop()
    entered, cancel_seen, cleanup_started = (asyncio.Event() for _ in range(3))
    resume = Event()
    exits = []
    startups = []

    class Supervisor:
        base_url = "http://127.0.0.1:8083/v1"

    class Pool:
        maximum_stop_seconds = 0.05

        @contextmanager
        def lease(self, *, deadline, shutdown_deadline, cancel_event):
            assert deadline < shutdown_deadline
            loop.call_soon_threadsafe(entered.set)
            assert cancel_event.wait(30)
            loop.call_soon_threadsafe(cancel_seen.set)
            assert resume.wait(30)
            if outcome == "failure":
                raise RuntimeError("labelled late startup failure")
            try:
                yield Supervisor()
            finally:
                exits.append("exit")
                if outcome == "exit_failure":
                    raise RuntimeError("labelled late exit failure")

    clients = AsyncManagedQwenClientPool(
        load_runtime_settings("configs/dev.yaml", project_root),
        pool=Pool(),  # type: ignore[arg-type]
        stage="planner",
    )
    finish = clients._finish_cancelled_startup

    async def observed_finish(startup, context):
        startups.append(startup)
        cleanup_started.set()
        await finish(startup, context)

    monkeypatch.setattr(clients, "_finish_cancelled_startup", observed_finish)

    async def acquire():
        deadline = loop.time() + 30
        async with clients.lease(deadline, deadline - 1):
            pytest.fail("cancelled acquisition yielded a client")

    drain = None
    task = asyncio.create_task(acquire())
    try:
        async with asyncio.timeout(30):
            await entered.wait()
            task.cancel("original cancellation")
            await cancel_seen.wait()
            await cleanup_started.wait()
            task.cancel("second cancellation")
            with pytest.raises(asyncio.CancelledError) as caught:
                await task
            assert caught.value.args == ("original cancellation",)
            assert len(clients._cleanup_tasks) == 1
            owner = next(iter(clients._cleanup_tasks))
            assert not startups[0].done()
            drain_started = asyncio.Event()

            async def drain_cleanup():
                drain_started.set()
                await clients.drain_cleanup()

            drain = asyncio.create_task(drain_cleanup())
            await drain_started.wait()
            assert not drain.done(), "drain returned before startup terminated"
            if cancel_drain:
                drain.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await drain
                assert not owner.done() and not startups[0].done()
                assert clients._cleanup_tasks == {owner}
    finally:
        resume.set()
        async with asyncio.timeout(30):
            if not task.done():
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
            if drain is not None and not drain.cancelled():
                await drain
            await clients.drain_cleanup()
    assert exits == ([] if outcome == "failure" else ["exit"])
    assert not clients._cleanup_tasks
    assert startups[0].done() and not startups[0]._log_traceback
    assert owner.done() and not owner._log_traceback


@pytest.mark.asyncio
async def test_async_managed_pool_bounds_client_close_before_lease_release(
    project_root: Path,
) -> None:
    from image_correction.config import load_runtime_settings

    resolved = load_runtime_settings("configs/dev.yaml", project_root)
    client_close_cancelled = asyncio.Event()
    lease_released = Event()
    close_unblocked = asyncio.Event()

    class Supervisor:
        base_url = "http://127.0.0.1:8083/v1"

    class Pool:
        maximum_stop_seconds = 0.1

        @contextmanager
        def lease(self, **_kwargs: Any):
            try:
                yield Supervisor()
            finally:
                lease_released.set()

    @asynccontextmanager
    async def build(_config: QwenClientConfig):
        try:
            yield cast(AsyncQwenClient, object())
        finally:
            try:
                # Only the pool's cancellation may end this wait; the test's finally also
                # unblocks it so a regression fails an assertion instead of hanging loop teardown.
                await close_unblocked.wait()
            finally:
                client_close_cancelled.set()

    clients = AsyncManagedQwenClientPool(
        resolved,
        pool=Pool(),  # type: ignore[arg-type]
        stage="planner",
        client_context_builder=build,
    )
    # The first config build in a process is slow (cold imports and validators); it must not
    # spend the 0.3 s client-close budget this test measures.
    qwen_client_config_from_settings(resolved, stage="planner", base_url=Supervisor.base_url)
    started = asyncio.get_running_loop().time()

    try:
        async with asyncio.timeout(10):
            with pytest.raises(QwenClientError) as caught:
                async with clients.lease(started + 0.4, started + 0.15):
                    pass
        elapsed = asyncio.get_running_loop().time() - started
    finally:
        close_unblocked.set()

    assert caught.value.code == "deadline_exceeded"
    assert elapsed < 0.4
    assert client_close_cancelled.is_set()
    assert lease_released.is_set()


@pytest.mark.asyncio
async def test_async_managed_pool_closes_client_when_its_cleanup_budget_is_already_spent(
    project_root: Path,
) -> None:
    """A slow lease start that spends the client-close budget must still close the client.

    Skipping the close left the client open and its close generator suspended; the event loop's
    teardown then awaited that generator forever, after the test had already failed.
    """

    from image_correction.config import load_runtime_settings

    resolved = load_runtime_settings("configs/dev.yaml", project_root)
    close_started = asyncio.Event()
    close_cancelled = asyncio.Event()
    close_unblocked = asyncio.Event()
    lease_released = Event()

    class Supervisor:
        base_url = "http://127.0.0.1:8083/v1"

    class Pool:
        maximum_stop_seconds = 0.03

        @contextmanager
        def lease(self, **_kwargs: Any):
            # Labelled slow start: the client-close budget (absolute deadline minus the stop
            # allowance, 0.05 s after `started`) is spent before the client is even built.
            time.sleep(0.15)
            try:
                yield Supervisor()
            finally:
                lease_released.set()

    @asynccontextmanager
    async def build(_config: QwenClientConfig):
        try:
            yield cast(AsyncQwenClient, object())
        finally:
            close_started.set()
            try:
                await close_unblocked.wait()
            except asyncio.CancelledError:
                close_cancelled.set()
                raise

    clients = AsyncManagedQwenClientPool(
        resolved,
        pool=Pool(),  # type: ignore[arg-type]
        stage="planner",
        client_context_builder=build,
    )
    started = asyncio.get_running_loop().time()

    try:
        async with asyncio.timeout(10):
            with pytest.raises(QwenClientError) as caught:
                async with clients.lease(started + 0.08, started + 0.03):
                    pass
    finally:
        close_unblocked.set()

    assert caught.value.code == "deadline_exceeded"
    assert close_started.is_set(), "the exhausted budget skipped the client close"
    assert close_cancelled.is_set(), "the close was not cancelled at the exhausted budget"
    assert lease_released.is_set()


@pytest.mark.asyncio
async def test_async_managed_pool_rejects_invalid_deadline_contracts_before_lease(
    project_root: Path,
) -> None:
    from image_correction.config import load_runtime_settings

    resolved = load_runtime_settings("configs/dev.yaml", project_root)

    class Pool:
        maximum_stop_seconds = 0.05

        @contextmanager
        def lease(self, **_kwargs: Any):
            raise AssertionError("invalid deadline must fail before pool lease")
            yield  # pragma: no cover

    clients = AsyncManagedQwenClientPool(
        resolved,
        pool=Pool(),  # type: ignore[arg-type]
        stage="planner",
    )
    now = asyncio.get_running_loop().time()
    cases = (
        (True, now + 0.2, "finite"),
        (float("inf"), now + 0.2, "finite"),
        (now + 0.2, now + 0.2, "precede"),
        (now + 0.2, now + 0.16, "process-stop"),
        (now + 0.2, now - 0.1, "No planner deadline"),
    )

    for deadline, work_deadline, message in cases:
        with pytest.raises((ValueError, QwenClientError), match=message):
            async with clients.lease(deadline, work_deadline):
                raise AssertionError("invalid deadline must not yield")


@pytest.mark.asyncio
async def test_async_settings_factories_keep_credentials_lazy_and_build_managed_pool(
    project_root: Path,
) -> None:
    from image_correction.config import load_runtime_settings

    external = load_runtime_settings("configs/external-qwen.example.yaml", project_root)
    client = async_qwen_client_from_settings(external, stage="planner")
    try:
        assert isinstance(client, AsyncQwenClient)
    finally:
        await client.close()

    managed = load_runtime_settings("configs/dev.yaml", project_root)

    class Pool:
        maximum_stop_seconds = 0.05

    pool = Pool()
    clients = async_managed_qwen_client_pool_from_settings(
        managed,
        pool=pool,  # type: ignore[arg-type]
        stage="planner",
    )

    assert clients.cleanup_reserve_seconds == 0.05
