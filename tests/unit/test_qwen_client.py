from __future__ import annotations

import base64
import hashlib
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import openai
import pytest
from pydantic import BaseModel, ConfigDict

import image_correction.qwen_client as client_module
from image_correction.paths import ProjectPaths
from image_correction.qwen_client import (
    LocalImageAttachment,
    ManagedQwenClientPool,
    ProjectSecretCredentialProvider,
    QwenClient,
    QwenClientConfig,
    QwenClientError,
    parse_single_json_object,
    qwen_client_config_from_settings,
    qwen_client_from_settings,
    validate_base_url,
    validate_loopback_base_url,
)
from image_correction.secrets import SecretLoader
from image_correction.vlm_prompts import ImageManifestEntry, VlmPromptRenderer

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
    config = qwen_client_config_from_settings(managed)
    assert config.base_url == "http://127.0.0.1:8080/v1"
    assert config.max_output_tokens == managed.settings.vision.max_output_tokens

    external = load_runtime_settings("configs/external-qwen.example.yaml", project_root)
    client = qwen_client_from_settings(external)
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
    with clients.session() as session:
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
        ),
        None,
    )
    response = transport.create_completion(
        messages=(),
        model="qwen-local",
        timeout_seconds=5,
        max_output_tokens=10,
        response_schema={"type": "object"},
    )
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
    assert calls[1]["response_format"] == {"type": "json_object"}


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


def test_disables_transport_retries_and_requires_finite_budgets() -> None:
    with pytest.raises(ValueError, match="retries are disabled"):
        QwenClientConfig(
            base_url="http://127.0.0.1:8080/v1",
            expected_model="qwen-local",
            transport_retries=1,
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
    assert call["max_output_tokens"] == 4096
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


def test_does_not_repair_semantic_validation_or_truncation(project_root, project_tmp) -> None:
    client_root, attachment = _project_and_image(project_tmp)
    transport = FakeTransport([_response('{"ok":true}')])
    client = QwenClient(
        project_root=client_root,
        config=QwenClientConfig(base_url="http://127.0.0.1:8080/v1", expected_model="qwen-local"),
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
