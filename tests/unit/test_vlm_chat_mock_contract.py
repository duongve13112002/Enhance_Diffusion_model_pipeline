"""Mock-contract tests: the real OpenAI SDK against test-only vLLM and SGLang chat mocks.

Evidence class: ``mock_contract``. The mocks emulate only N030-recorded behavior; this is
not live vLLM or SGLang evidence, which stays ``not_run`` until a user-approved endpoint
exists (R2 WP10).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from image_correction.qwen_client import InlineImageAttachment, QwenClient, QwenClientError
from image_correction.vlm_evidence import VlmCompletionEvidenceSink
from image_correction.vlm_runtime import runtime_adapter
from tests.config_factories import TestQwenClientConfig as StageQwenClientConfig
from tests.config_factories import vlm_evidence_sink, vlm_request_parameters
from tests.support.vlm_chat_mocks import (
    SGLANG_PROFILE,
    VLLM_PROFILE,
    ChatRuntimeProfile,
    running_chat_mock,
)

PNG = b"\x89PNG\r\n\x1a\n" + b"test-image"
MODEL = "qwen35-2b"
DUMMY_KEY = "test-owned-dummy-key"
TRANSPORT_FIELDS = {"messages", "model", "n", "stream", "response_format"}


def _image() -> InlineImageAttachment:
    return InlineImageAttachment(
        label="SOURCE",
        image_id="source-1",
        sha256=hashlib.sha256(PNG).hexdigest(),
        media_type="image/png",
        width=1,
        height=1,
        data=PNG,
    )


def _complete(
    project_tmp: Path,
    base_url: str,
    runtime: str,
    request: Any,
    sink: VlmCompletionEvidenceSink | None = None,
) -> Any:
    config = StageQwenClientConfig(
        base_url=base_url,
        expected_model=MODEL,
        runtime=runtime,
        stage_role="planner",
        request=request,
        timeout_seconds=5.0,
    )
    root = project_tmp / "mock-client"
    root.mkdir(exist_ok=True)
    with QwenClient(
        project_root=root,
        config=config,
        credential_provider=lambda: DUMMY_KEY,
        evidence_sink=sink,
    ) as client:
        return client.request_inline_completion(
            system_text="Return JSON.",
            user_text="Inspect SOURCE.",
            images=(_image(),),
            owner_run_id="wp10-mock",
            stage="planner_normal",
            response_schema={"type": "object", "properties": {"ok": {"type": "boolean"}}},
        )


@pytest.mark.parametrize(
    ("profile", "budget_field", "reasoning_field"),
    [
        (VLLM_PROFILE, "thinking_token_budget", "reasoning"),
        (SGLANG_PROFILE, None, "reasoning_content"),
    ],
)
def test_thinking_stage_sends_exact_fields_and_records_reasoning_tokens(
    project_tmp: Path,
    profile: ChatRuntimeProfile,
    budget_field: str | None,
    reasoning_field: str,
) -> None:
    request = vlm_request_parameters(
        thinking=True,
        thinking_budget_tokens=8 if budget_field else None,
        max_output_tokens=64,
        seed=17,
        stop=("</end>",),
    )
    sink = vlm_evidence_sink(project_tmp / "evidence", persist_reasoning_text=True)
    with running_chat_mock(profile, served_model=MODEL, api_key=DUMMY_KEY) as mock:
        mock.script.reasoning_words = 12
        raw = _complete(project_tmp, mock.base_url, profile.name, request, sink)
        recorded = mock.requests[0]

    body = {key: value for key, value in recorded.body.items() if key not in TRANSPORT_FIELDS}
    expected = runtime_adapter(profile.name).request_fields(request).wire_payload()
    assert body == expected
    assert recorded.ignored_fields == frozenset()
    assert recorded.body["model"] == MODEL
    assert recorded.body["response_format"]["type"] == "json_schema"
    assert body["max_completion_tokens"] == 64
    assert body["chat_template_kwargs"] == {"enable_thinking": True}
    assert "max_tokens" not in body and "repeat_penalty" not in body
    if budget_field is not None:
        assert body[budget_field] == 8

    expected_reasoning = 8 if budget_field else 12
    assert raw.content == '{"ok":true}'
    assert raw.usage is not None
    assert raw.usage.reasoning_tokens == expected_reasoning
    assert raw.usage.reasoning_tokens_source == "runtime_usage"
    assert raw.usage.reasoning_present is True
    record_path = next((project_tmp / "evidence").rglob("*.json"))
    record = json.loads(record_path.read_text(encoding="utf-8"))
    assert record["runtime"] == profile.name
    assert record["usage"]["reasoning_tokens"] == expected_reasoning
    text_file = record_path.parent / record["reasoning"]["text_file"]
    assert text_file.read_text(encoding="utf-8").split() == ["think"] * expected_reasoning
    assert reasoning_field == profile.reasoning_field


@pytest.mark.parametrize("profile", [VLLM_PROFILE, SGLANG_PROFILE])
def test_thinking_off_stage_returns_no_reasoning(
    project_tmp: Path, profile: ChatRuntimeProfile
) -> None:
    request = vlm_request_parameters(max_output_tokens=32)
    with running_chat_mock(profile, served_model=MODEL, api_key=DUMMY_KEY) as mock:
        raw = _complete(project_tmp, mock.base_url, profile.name, request)
        body = mock.requests[0].body
    assert body["chat_template_kwargs"] == {"enable_thinking": False}
    assert raw.usage is not None
    assert raw.usage.reasoning_present is False
    assert raw.usage.reasoning_tokens in (None, 0)


@pytest.mark.parametrize("profile", [VLLM_PROFILE, SGLANG_PROFILE])
def test_budget_spent_on_reasoning_is_truncation_not_an_answer(
    project_tmp: Path, profile: ChatRuntimeProfile
) -> None:
    request = vlm_request_parameters(
        thinking=True,
        thinking_budget_tokens=16 if profile.name == "vllm" else None,
        max_output_tokens=20,
    )
    sink = vlm_evidence_sink(project_tmp / "truncated", persist_reasoning_text=False)
    with running_chat_mock(profile, served_model=MODEL, api_key=DUMMY_KEY) as mock:
        mock.script.reasoning_words = 40
        mock.script.answer = " ".join(['{"ok":true}'] * 10)
        with pytest.raises(QwenClientError) as caught:
            _complete(project_tmp, mock.base_url, profile.name, request, sink)
    assert caught.value.code == "truncated_response"
    record = json.loads(next((project_tmp / "truncated").rglob("*.json")).read_text("utf-8"))
    assert record["finish_reason"] == "length"
    assert record["content_utf8_bytes"] == 0
    assert record["reasoning"]["text_persisted"] is False


def test_server_without_reasoning_parser_leaves_thinking_in_content_and_fails_json(
    project_tmp: Path,
) -> None:
    """Without a server reasoning parser the answer is not separated; it must not pass."""

    request = vlm_request_parameters(thinking=True, thinking_budget_tokens=8, max_output_tokens=64)
    with running_chat_mock(VLLM_PROFILE, served_model=MODEL, api_key=DUMMY_KEY) as mock:
        mock.script.reasoning_parser = False
        mock.script.answer = '<think>hmm</think> {"ok":true}'
        raw = _complete(project_tmp, mock.base_url, "vllm", request)
    assert raw.usage is not None and raw.usage.reasoning_present is False
    with pytest.raises(ValueError):
        json.loads(raw.content)


def test_foreign_reasoning_field_from_the_server_is_a_runtime_mismatch(project_tmp: Path) -> None:
    request = vlm_request_parameters(thinking=True, max_output_tokens=64)
    with running_chat_mock(SGLANG_PROFILE, served_model=MODEL, api_key=DUMMY_KEY) as mock:
        mock.script.extra_message_fields = {"reasoning": "vLLM-shaped field"}
        with pytest.raises(QwenClientError) as caught:
            _complete(project_tmp, mock.base_url, "sglang", request)
    assert caught.value.code == "runtime_response_mismatch"


def _raw_post(base_url: str, body: dict[str, Any]) -> httpx.Response:
    with httpx.Client(trust_env=False, timeout=5.0) as client:
        return client.post(
            f"{base_url}/chat/completions",
            json=body,
            headers={"Authorization": f"Bearer {DUMMY_KEY}"},
        )


def _minimal_body(**extra: Any) -> dict[str, Any]:
    return {
        "model": MODEL,
        "messages": [{"role": "user", "content": "hi"}],
        "chat_template_kwargs": {"enable_thinking": False},
        **extra,
    }


def test_runtimes_silently_ignore_foreign_fields_which_is_why_startup_refuses_them() -> None:
    with running_chat_mock(SGLANG_PROFILE, served_model=MODEL, api_key=DUMMY_KEY) as mock:
        response = _raw_post(mock.base_url, _minimal_body(thinking_token_budget=8))
        ignored = mock.requests[0].ignored_fields
    assert response.status_code == 200
    assert ignored == frozenset({"thinking_token_budget"})
    with running_chat_mock(VLLM_PROFILE, served_model=MODEL, api_key=DUMMY_KEY) as mock:
        response = _raw_post(mock.base_url, _minimal_body(repeat_penalty=1.1))
        ignored = mock.requests[0].ignored_fields
    assert response.status_code == 200
    assert ignored == frozenset({"repeat_penalty"})


@pytest.mark.parametrize(
    ("profile", "extra", "status"),
    [
        (SGLANG_PROFILE, {"top_k": 0}, 400),
        (SGLANG_PROFILE, {"repetition_penalty": 2.5}, 400),
        (
            SGLANG_PROFILE,
            {"response_format": {"type": "json_schema", "json_schema": {"strict": "yes"}}},
            422,
        ),
        (VLLM_PROFILE, {"thinking_token_budget": -2}, 400),
        (VLLM_PROFILE, {"thinking_token_budget": True}, 400),
        (VLLM_PROFILE, {"repetition_penalty": 0.0}, 400),
        (VLLM_PROFILE, {"frequency_penalty": 2.5}, 400),
    ],
)
def test_mock_rejects_values_the_pinned_runtime_rejects(
    profile: ChatRuntimeProfile, extra: dict[str, Any], status: int
) -> None:
    with running_chat_mock(profile, served_model=MODEL, api_key=DUMMY_KEY) as mock:
        response = _raw_post(mock.base_url, _minimal_body(**extra))
    assert response.status_code == status


def test_wrong_key_is_rejected_and_surfaces_as_a_client_error(project_tmp: Path) -> None:
    request = vlm_request_parameters(max_output_tokens=32)
    with running_chat_mock(VLLM_PROFILE, served_model=MODEL, api_key="another-dummy") as mock:
        with pytest.raises(QwenClientError):
            _complete(project_tmp, mock.base_url, "vllm", request)
        assert mock.requests[0].authorization == f"Bearer {DUMMY_KEY}"
