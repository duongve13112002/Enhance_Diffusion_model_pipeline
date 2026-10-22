"""CPU contracts for provider-aware VLM request settings (R2 WP10).

These pin the exact chat-completions fields each runtime receives per stage, the startup
failures for settings a runtime does not document, stage-override semantics, reasoning
separation and the evidence sink. No model, GPU, network or credential is used.
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import logging
import os
import threading
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
import yaml

from image_correction.config import (
    RuntimeSettings,
    VisionSettings,
    load_runtime_settings,
)
from image_correction.qwen_client import (
    AsyncQwenClient,
    InlineImageAttachment,
    QwenClient,
    QwenClientError,
    qwen_client_config_from_settings,
    vlm_evidence_sink_from_settings,
)
from image_correction.vlm_evidence import (
    VLM_COMPLETION_EVIDENCE_SCHEMA,
    CompletionUsageRecord,
    VlmCompletionEvidenceSink,
    VlmEvidenceError,
)
from image_correction.vlm_runtime import (
    RUNTIME_ADAPTERS,
    SUPPORTED_RUNTIME_PINS,
    UnsupportedRuntimeSettingError,
    VlmRequestParameters,
    VlmStageRole,
    runtime_adapter,
)
from tests.config_factories import TestQwenClientConfig as StageQwenClientConfig
from tests.config_factories import vlm_evidence_sink, vlm_request_parameters

ROOT = Path(__file__).resolve().parents[2]
PNG = b"\x89PNG\r\n\x1a\n" + b"test-image"

BASE_COMMON = {
    "temperature": 0.0,
    "top_p": 0.95,
    "presence_penalty": 0.0,
    "frequency_penalty": 0.0,
    "top_k": 40,
    "min_p": 0.05,
}


def _payload(profile: str) -> dict[str, Any]:
    return yaml.safe_load((ROOT / "configs" / profile).read_text(encoding="utf-8"))


def _vision(profile: str, **overrides: Any) -> VisionSettings:
    payload = _payload(profile)
    payload["vision"].update(overrides)
    vision = RuntimeSettings.model_validate(payload).vision
    assert vision is not None
    return vision


def _wire(vision: VisionSettings, stage: VlmStageRole) -> dict[str, Any]:
    adapter = runtime_adapter(vision.runtime)
    return adapter.request_fields(vision.request_parameters(stage)).wire_payload()


def test_dev_profile_sends_thinking_off_with_llama_cpp_field_names_for_every_stage() -> None:
    vision = _vision("dev.yaml")
    expected = {
        "max_tokens": 8_192,
        **BASE_COMMON,
        "chat_template_kwargs": {"enable_thinking": False},
        "repeat_penalty": 1.0,
    }
    for stage in ("base", "planner", "audit", "verification"):
        assert _wire(vision, stage) == expected, stage


def test_llama_cpp_example_pins_exact_payload_per_stage() -> None:
    vision = _vision("vlm-llamacpp.example.yaml")
    base = {
        "max_tokens": 8_192,
        **BASE_COMMON,
        "seed": 1234,
        "chat_template_kwargs": {"enable_thinking": False},
        "repeat_penalty": 1.0,
    }
    assert _wire(vision, "base") == base
    assert _wire(vision, "audit") == base
    assert _wire(vision, "verification") == base | {"seed": 7}
    assert _wire(vision, "planner") == base | {
        "max_tokens": 8_192,
        "chat_template_kwargs": {"enable_thinking": True},
        "reasoning_budget_tokens": 1_024,
    }


def test_vllm_example_pins_exact_payload_per_stage() -> None:
    vision = _vision("vlm-vllm.example.yaml")
    base = {
        "max_completion_tokens": 8_192,
        **BASE_COMMON,
        "seed": 1234,
        "chat_template_kwargs": {"enable_thinking": False},
        "repetition_penalty": 1.0,
    }
    assert _wire(vision, "base") == base
    assert _wire(vision, "audit") == base
    assert _wire(vision, "verification") == base | {"seed": 7}
    assert _wire(vision, "planner") == base | {
        "max_completion_tokens": 8_192,
        "chat_template_kwargs": {"enable_thinking": True},
        "thinking_token_budget": 1_024,
    }


def test_sglang_example_pins_exact_payload_per_stage() -> None:
    vision = _vision("vlm-sglang.example.yaml")
    base = {
        "max_completion_tokens": 8_192,
        **BASE_COMMON,
        "seed": 1234,
        "chat_template_kwargs": {"enable_thinking": False},
        "repetition_penalty": 1.0,
    }
    assert _wire(vision, "base") == base
    assert _wire(vision, "audit") == base
    assert _wire(vision, "verification") == base | {"seed": 7}
    assert _wire(vision, "planner") == base | {
        "max_completion_tokens": 8_192,
        "chat_template_kwargs": {"enable_thinking": True},
    }


def test_sdk_arguments_and_extra_body_split_matches_the_openai_sdk_contract() -> None:
    fields = RUNTIME_ADAPTERS["vllm"].request_fields(
        vlm_request_parameters(
            thinking=True,
            thinking_budget_tokens=64,
            max_output_tokens=512,
            seed=3,
            stop=("</json>",),
        )
    )
    assert dict(fields.sdk_arguments) == {
        "max_completion_tokens": 512,
        "temperature": 0.0,
        "top_p": 0.95,
        "presence_penalty": 0.0,
        "frequency_penalty": 0.0,
        "seed": 3,
        "stop": ["</json>"],
    }
    assert dict(fields.extra_body) == {
        "chat_template_kwargs": {"enable_thinking": True},
        "top_k": 40,
        "min_p": 0.05,
        "repetition_penalty": 1.0,
        "thinking_token_budget": 64,
    }


def test_optional_fields_left_null_are_not_sent() -> None:
    parameters = vlm_request_parameters(top_k=None, min_p=None, repetition_penalty=None)
    for runtime in ("llama_cpp", "vllm", "sglang"):
        payload = RUNTIME_ADAPTERS[runtime].request_fields(parameters).wire_payload()
        assert not {"top_k", "min_p", "repeat_penalty", "repetition_penalty", "seed", "stop"} & (
            set(payload)
        )
        assert payload["chat_template_kwargs"] == {"enable_thinking": False}


def test_sglang_rejects_a_thinking_budget_and_zero_top_k_at_profile_load() -> None:
    payload = _payload("vlm-sglang.example.yaml")
    payload["vision"]["stage_overrides"]["planner"]["thinking_budget_tokens"] = 512
    with pytest.raises(ValueError, match=r"planner request settings.*thinking_budget_tokens"):
        RuntimeSettings.model_validate(payload)
    payload = _payload("vlm-sglang.example.yaml")
    payload["vision"]["sampling_top_k"] = 0
    with pytest.raises(ValueError, match="sglang does not support top_k"):
        RuntimeSettings.model_validate(payload)
    with pytest.raises(UnsupportedRuntimeSettingError) as caught:
        RUNTIME_ADAPTERS["sglang"].validate(
            vlm_request_parameters(thinking=True, thinking_budget_tokens=8)
        )
    assert caught.value.runtime == "sglang"
    assert caught.value.setting == "thinking_budget_tokens"


@pytest.mark.parametrize("profile", ["vlm-llamacpp.example.yaml", "vlm-vllm.example.yaml"])
def test_thinking_without_a_bounded_budget_fails_where_a_budget_exists(profile: str) -> None:
    payload = _payload(profile)
    del payload["vision"]["stage_overrides"]["planner"]["thinking_budget_tokens"]
    with pytest.raises(ValueError, match=r"planner request settings.*bounded budget"):
        RuntimeSettings.model_validate(payload)
    payload = _payload(profile)
    payload["vision"]["stage_overrides"]["planner"]["thinking_budget_tokens"] = 8_192
    with pytest.raises(ValueError, match="below max_output_tokens"):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize(
    ("runtime", "foreign"),
    [
        ("llama_cpp", "repetition_penalty"),
        ("llama_cpp", "thinking_token_budget"),
        ("llama_cpp", "max_completion_tokens"),
        ("vllm", "repeat_penalty"),
        ("vllm", "reasoning_budget_tokens"),
        ("vllm", "max_tokens"),
        ("sglang", "thinking_token_budget"),
        ("sglang", "reasoning_budget_tokens"),
        ("sglang", "repeat_penalty"),
        ("sglang", "reasoning_effort"),
    ],
)
def test_undocumented_wire_fields_are_refused_before_sending(runtime: str, foreign: str) -> None:
    adapter = runtime_adapter(runtime)
    payload = adapter.request_fields(vlm_request_parameters()).wire_payload()
    payload[foreign] = 1
    with pytest.raises(UnsupportedRuntimeSettingError, match=foreign):
        adapter.require_documented_fields(payload)


def test_chat_template_kwargs_carry_only_a_boolean_thinking_switch() -> None:
    adapter = runtime_adapter("vllm")
    for kwargs in ({"enable_thinking": "false"}, {"enable_thinking": False, "thinking": False}):
        with pytest.raises(UnsupportedRuntimeSettingError, match="chat_template_kwargs"):
            adapter.require_documented_fields({"chat_template_kwargs": kwargs})


@pytest.mark.parametrize(
    "profile", ["vlm-llamacpp.example.yaml", "vlm-vllm.example.yaml", "vlm-sglang.example.yaml"]
)
def test_only_the_researched_runtime_pin_is_accepted(profile: str) -> None:
    for field_name, value in (("runtime_release", "v0.0.1"), ("runtime_revision", "f" * 40)):
        payload = _payload(profile)
        payload["vision"][field_name] = value
        with pytest.raises(ValueError, match="not a researched pin"):
            RuntimeSettings.model_validate(payload)
    for field_name in ("runtime_release", "runtime_revision"):
        payload = _payload(profile)
        payload["vision"][field_name] = None
        with pytest.raises(ValueError, match="pinned release and revision"):
            RuntimeSettings.model_validate(payload)


def test_pins_are_cross_runtime_exclusive() -> None:
    llama_pin = SUPPORTED_RUNTIME_PINS["llama_cpp"][0]
    with pytest.raises(UnsupportedRuntimeSettingError):
        runtime_adapter("vllm").validate_pin(*llama_pin)
    with pytest.raises(ValueError, match="not supported"):
        runtime_adapter("ollama")


def test_managed_local_deployment_accepts_only_llama_cpp() -> None:
    for runtime in ("vllm", "sglang"):
        payload = _payload("dev.yaml")
        release, revision = SUPPORTED_RUNTIME_PINS[runtime][0]  # type: ignore[index]
        payload["vision"].update(
            runtime=runtime, runtime_release=release, runtime_revision=revision
        )
        # R2 WP12-A2 decision 31: the GGUF identity is refused for vLLM and SGLang first.
        with pytest.raises(ValueError, match="cannot serve the GGUF and mmproj identity"):
            RuntimeSettings.model_validate(payload)
        payload["vision"].update(
            required_weight_format="safetensors",
            required_quantization_bits=16,
            quantization_variant=None,
            weight_quantization="fp8",
            artifact_repository="Qwen/Qwen3.5-2B",
            artifact_revision="15852e8c16360a2fea060d615a32b45270f8a8fc",
        )
        with pytest.raises(ValueError, match=r"supports only llama\.cpp"):
            RuntimeSettings.model_validate(payload)


def test_stage_overrides_replace_only_the_keys_they_set() -> None:
    payload = _payload("dev.yaml")
    payload["vision"]["sampling_seed"] = 11
    payload["vision"]["stage_overrides"] = {
        "planner": {
            "thinking": True,
            "thinking_budget_tokens": 128,
            "max_output_tokens": 2_048,
            "sampling_temperature": 0.6,
            "sampling_top_p": 0.8,
            "sampling_top_k": 20,
            "sampling_min_p": 0.0,
            "sampling_presence_penalty": 1.5,
            "sampling_frequency_penalty": 0.5,
            "sampling_repetition_penalty": 1.05,
            "sampling_seed": 12,
            "sampling_stop": ["</plan>"],
        },
        "audit": {"sampling_seed": None},
        "verification": None,
    }
    vision = RuntimeSettings.model_validate(payload).vision
    assert vision is not None
    base = vision.request_parameters("base")
    assert vision.request_parameters("verification") == base
    assert vision.request_parameters("planner") == VlmRequestParameters(
        thinking=True,
        thinking_budget_tokens=128,
        max_output_tokens=2_048,
        temperature=0.6,
        top_p=0.8,
        top_k=20,
        min_p=0.0,
        presence_penalty=1.5,
        frequency_penalty=0.5,
        repetition_penalty=1.05,
        seed=12,
        stop=("</plan>",),
    )
    audit = vision.request_parameters("audit")
    assert audit.seed is None and base.seed == 11
    assert audit.top_k == base.top_k == 40
    assert audit.max_output_tokens == base.max_output_tokens
    assert "seed" not in _wire(vision, "audit")


def test_external_stage_override_may_clear_optional_sampler_fields() -> None:
    payload = _payload("vlm-vllm.example.yaml")
    payload["vision"]["stage_overrides"]["audit"] = {"sampling_top_k": None, "sampling_min_p": None}
    vision = RuntimeSettings.model_validate(payload).vision
    assert vision is not None
    assert vision.request_parameters("base").top_k == 40
    audit = _wire(vision, "audit")
    assert "top_k" not in audit and "min_p" not in audit


@pytest.mark.parametrize("field", ["sampling_top_k", "sampling_min_p"])
@pytest.mark.parametrize("stage", ["planner", "audit", "verification"])
def test_managed_stage_override_cannot_clear_top_k_or_min_p(field: str, stage: str) -> None:
    payload = _payload("dev.yaml")
    payload["vision"]["stage_overrides"][stage] = {field: None}
    with pytest.raises(ValueError, match=f"managed Qwen {stage} settings require explicit"):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize(
    "override",
    [
        {},
        {"thinking": None},
        {"max_output_tokens": None},
        {"sampling_temperature": None},
        {"sampling_stop": None},
        {"sampling_stop": [" x"]},
        {"sampling_top_k": -1},
        {"sampling_seed": 2**31},
        {"unknown_key": 1},
        {"runtime": "vllm"},
        {"thinking": False, "thinking_budget_tokens": 16},
    ],
)
def test_invalid_stage_overrides_fail_at_profile_load(override: dict[str, Any]) -> None:
    payload = _payload("dev.yaml")
    payload["vision"]["stage_overrides"]["verification"] = override
    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(payload)


def test_stage_override_slots_are_required_explicitly() -> None:
    payload = _payload("dev.yaml")
    del payload["vision"]["stage_overrides"]["audit"]
    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(payload)


def test_stage_output_budget_counts_toward_the_managed_slot_context() -> None:
    payload = _payload("dev.yaml")
    payload["vision"]["stage_overrides"]["planner"] = {"max_output_tokens": 13_312}
    with pytest.raises(ValueError, match="per-slot context"):
        RuntimeSettings.model_validate(payload)


def test_client_factory_binds_the_stage_parameters(project_root: Path) -> None:
    payload = _payload("dev.yaml")
    payload["vision"]["stage_overrides"]["verification"] = {"sampling_seed": 5}
    resolved = load_runtime_settings("configs/dev.yaml", project_root)
    settings = RuntimeSettings.model_validate(payload)
    changed = replace(resolved, settings=settings)
    verification = qwen_client_config_from_settings(changed, stage="verification")
    planner = qwen_client_config_from_settings(changed, stage="planner")
    assert verification.stage_role == "verification"
    assert verification.request.seed == 5
    assert planner.request.seed is None
    assert verification.request_fields().sdk_arguments["seed"] == 5


def test_evidence_directory_stays_below_runs(project_root: Path) -> None:
    for directory in ("./runs", "runs/../models/x", "/abs/runs/x", "./models/evidence", ""):
        payload = _payload("dev.yaml")
        payload["vision"]["reasoning_evidence"]["output_directory"] = directory
        with pytest.raises(ValueError):
            RuntimeSettings.model_validate(payload)
    resolved = load_runtime_settings("configs/dev.yaml", project_root)
    assert resolved.component_paths["vision_reasoning_evidence"] == (
        project_root / "runs" / "vlm-evidence"
    )
    sink = vlm_evidence_sink_from_settings(resolved)
    assert sink.persist_reasoning_text is False
    assert sink.on_write_failure == "fail"


def test_non_default_evidence_settings_reach_the_sink_from_a_profile_load(
    project_tmp: Path,
) -> None:
    payload = _payload("dev.yaml")
    payload["vision"]["reasoning_evidence"] = {
        "persist_reasoning_text": True,
        "output_directory": "./runs/custom-vlm-evidence",
        "on_write_failure": "warn_and_continue",
        "retention_seconds": 3_600,
        "max_records": 7,
    }
    project_root = project_tmp / "non-default-evidence-profile"
    (project_root / "configs").mkdir(parents=True)
    (project_root / "configs" / "evidence.yaml").write_bytes(
        yaml.safe_dump(payload, sort_keys=False).encode("utf-8")
    )
    resolved = load_runtime_settings("configs/evidence.yaml", project_root)
    assert resolved.component_paths["vision_reasoning_evidence"] == (
        project_root / "runs" / "custom-vlm-evidence"
    )
    sink = vlm_evidence_sink_from_settings(resolved)
    assert sink.persist_reasoning_text is True
    assert sink.on_write_failure == "warn_and_continue"
    assert sink.output_directory == project_root / "runs" / "custom-vlm-evidence"
    assert sink._retention_seconds == 3_600
    assert sink._max_records == 7


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("on_write_failure", "ignore"),
        ("on_write_failure", None),
        ("retention_seconds", 0),
        ("retention_seconds", -1),
        ("retention_seconds", None),
        ("retention_seconds", "3600"),
        ("max_records", 0),
        ("max_records", -1),
        ("max_records", None),
        ("max_records", 1.5),
    ],
)
def test_invalid_evidence_policy_values_fail_at_profile_load(field: str, value: Any) -> None:
    payload = _payload("dev.yaml")
    payload["vision"]["reasoning_evidence"][field] = value
    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(payload)


def test_evidence_retention_and_record_count_have_no_source_ceiling() -> None:
    # Decision 315: both are profile values; the sink bounds the age arithmetic itself.
    payload = _payload("dev.yaml")
    payload["vision"]["reasoning_evidence"]["retention_seconds"] = 31_536_001
    payload["vision"]["reasoning_evidence"]["max_records"] = 1_000_001
    evidence = RuntimeSettings.model_validate(payload).vision.reasoning_evidence
    assert (evidence.retention_seconds, evidence.max_records) == (31_536_001, 1_000_001)


@pytest.mark.parametrize("field", ["on_write_failure", "retention_seconds", "max_records"])
def test_evidence_policy_fields_have_no_hidden_default(field: str) -> None:
    payload = _payload("dev.yaml")
    del payload["vision"]["reasoning_evidence"][field]
    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(payload)


def _usage(reasoning: bytes = b"") -> CompletionUsageRecord:
    return CompletionUsageRecord(
        prompt_tokens=3,
        completion_tokens=9,
        reasoning_tokens=None,
        reasoning_tokens_source="not_reported_by_runtime",
        reasoning_present=bool(reasoning),
        reasoning_utf8_bytes=len(reasoning),
        reasoning_sha256=hashlib.sha256(reasoning).hexdigest() if reasoning else None,
    )


def _record(sink: VlmCompletionEvidenceSink, reasoning: str | None) -> Path:
    return sink.record(
        owner_run_id="run/../1",
        stage="planner normal",
        stage_role="planner",
        runtime="llama_cpp",
        request=vlm_request_parameters(thinking=True, thinking_budget_tokens=64),
        model="qwen-local",
        finish_reason="stop",
        content_sha256="a" * 64,
        content_utf8_bytes=11,
        usage=_usage((reasoning or "").encode("utf-8")),
        reasoning_text=reasoning,
    )


def test_evidence_sink_writes_counts_always_and_text_only_when_enabled(project_tmp: Path) -> None:
    metadata_only = vlm_evidence_sink(project_tmp / "off", persist_reasoning_text=False)
    path = _record(metadata_only, "secret chain of thought")
    record = json.loads(path.read_text(encoding="utf-8"))
    assert record["schema"] == VLM_COMPLETION_EVIDENCE_SCHEMA
    assert record["usage"]["completion_tokens"] == 9
    assert record["usage"]["reasoning_tokens_source"] == "not_reported_by_runtime"
    assert record["reasoning"]["present"] is True
    assert record["reasoning"]["text_persisted"] is False
    assert record["request"] == {
        "thinking": True,
        "thinking_budget_tokens": 64,
        "max_output_tokens": 8_192,
    }
    assert list(path.parent.glob("*.reasoning.txt")) == []
    assert "secret chain of thought" not in path.read_text(encoding="utf-8")
    # Owner and stage identifiers are sanitized into portable, collision-safe names.
    assert path.parent.parent == project_tmp / "off"
    assert ".." not in path.parent.name and "/" not in path.parent.name

    with_text = vlm_evidence_sink(project_tmp / "on", persist_reasoning_text=True)
    path = _record(with_text, "kept reasoning")
    record = json.loads(path.read_text(encoding="utf-8"))
    text_file = path.parent / record["reasoning"]["text_file"]
    assert record["reasoning"]["text_persisted"] is True
    assert text_file.read_text(encoding="utf-8") == "kept reasoning"
    no_reasoning = _record(with_text, None)
    assert json.loads(no_reasoning.read_text(encoding="utf-8"))["reasoning"]["text_file"] is None


def test_evidence_sink_reports_write_failures(project_tmp: Path) -> None:
    blocker = project_tmp / "blocked"
    blocker.write_text("not a directory", encoding="utf-8")
    sink = vlm_evidence_sink(blocker, persist_reasoning_text=False)
    with pytest.raises(VlmEvidenceError):
        _record(sink, None)
    with pytest.raises(ValueError):
        text_path: Any = str(blocker)
        vlm_evidence_sink(text_path, persist_reasoning_text=False)
    with pytest.raises(ValueError):
        vlm_evidence_sink(blocker, persist_reasoning_text=1)  # type: ignore[arg-type]


class _ScriptedTransport:
    def __init__(self, response: dict[str, Any]) -> None:
        self.response = response
        self.calls: list[dict[str, Any]] = []

    def create_completion(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(kwargs)
        return copy.deepcopy(self.response)

    def close(self) -> None:
        return None


def _completion(
    message: dict[str, Any], *, finish: str = "stop", usage: dict[str, Any] | None = None
) -> dict[str, Any]:
    return {
        "id": "completion-1",
        "model": "qwen-local",
        "choices": [{"finish_reason": finish, "message": message}],
        "usage": usage,
    }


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


def _run(
    project_tmp: Path,
    message: dict[str, Any],
    *,
    runtime: str = "llama_cpp",
    thinking: bool = False,
    finish: str = "stop",
    usage: dict[str, Any] | None = None,
    sink: VlmCompletionEvidenceSink | None = None,
    max_response_bytes: int = 1_048_576,
) -> Any:
    request = (
        vlm_request_parameters(
            thinking=True,
            thinking_budget_tokens=None if runtime == "sglang" else 64,
        )
        if thinking
        else vlm_request_parameters()
    )
    config = StageQwenClientConfig(
        base_url="http://127.0.0.1:8080/v1",
        expected_model="qwen-local",
        runtime=runtime,
        request=request,
        max_response_bytes=max_response_bytes,
    )
    root = project_tmp / "client"
    root.mkdir(exist_ok=True)
    client = QwenClient(
        project_root=root,
        config=config,
        transport=_ScriptedTransport(_completion(message, finish=finish, usage=usage)),
        evidence_sink=sink,
    )
    with client:
        return client.request_inline_completion(
            system_text="Return JSON.",
            user_text="Inspect SOURCE.",
            images=(_image(),),
            owner_run_id="wp10-run",
            stage="planner_normal",
            response_schema={"type": "object"},
        )


def test_reasoning_is_kept_apart_and_never_parsed_as_the_answer(project_tmp: Path) -> None:
    sink = vlm_evidence_sink(project_tmp / "evidence", persist_reasoning_text=False)
    raw = _run(
        project_tmp,
        {"content": '{"ok":true}', "reasoning_content": '{"ok":false} looks wrong'},
        thinking=True,
        usage={"prompt_tokens": 5, "completion_tokens": 30},
        sink=sink,
    )
    assert raw.content == '{"ok":true}'
    assert raw.usage is not None
    assert raw.usage.reasoning_present is True
    assert raw.usage.reasoning_tokens is None
    assert raw.usage.reasoning_tokens_source == "not_reported_by_runtime"
    assert raw.usage.completion_tokens == 30

    for finish, code in (("stop", "invalid_completion"), ("length", "truncated_response")):
        with pytest.raises(QwenClientError) as caught:
            _run(
                project_tmp,
                {"content": "", "reasoning_content": '{"ok":true}'},
                thinking=True,
                finish=finish,
                usage={"prompt_tokens": 5, "completion_tokens": 64},
                sink=sink,
            )
        assert caught.value.code == code
    records = [
        json.loads(path.read_text(encoding="utf-8"))
        for path in (project_tmp / "evidence").rglob("*.json")
    ]
    assert len(records) == 3
    assert sorted(record["finish_reason"] for record in records) == ["length", "stop", "stop"]
    assert all(record["reasoning"]["present"] for record in records)


def test_foreign_or_unexpected_reasoning_fails_closed(project_tmp: Path) -> None:
    with pytest.raises(QwenClientError) as caught:
        _run(project_tmp, {"content": '{"ok":true}', "reasoning": "vllm field"}, thinking=True)
    assert caught.value.code == "runtime_response_mismatch"
    with pytest.raises(QwenClientError) as caught:
        _run(
            project_tmp,
            {"content": '{"ok":true}', "reasoning_content": "sglang field"},
            runtime="vllm",
            thinking=True,
        )
    assert caught.value.code == "runtime_response_mismatch"
    with pytest.raises(QwenClientError) as caught:
        _run(project_tmp, {"content": '{"ok":true}', "reasoning_content": "thought"})
    assert caught.value.code == "unexpected_reasoning_output"
    assert caught.value.raw_responses[0].content == '{"ok":true}'
    with pytest.raises(QwenClientError) as caught:
        _run(
            project_tmp,
            {"content": '{"ok":true}', "reasoning_content": "x" * 64},
            thinking=True,
            max_response_bytes=32,
        )
    assert caught.value.code == "response_too_large"
    with pytest.raises(QwenClientError) as caught:
        _run(project_tmp, {"content": '{"ok":true}', "reasoning_content": 3}, thinking=True)
    assert caught.value.code == "invalid_completion"


@pytest.mark.parametrize(
    ("runtime", "usage", "expected"),
    [
        ("llama_cpp", {"completion_tokens": 9}, (None, "not_reported_by_runtime")),
        (
            "vllm",
            {"completion_tokens": 9, "completion_tokens_details": {"reasoning_tokens": 4}},
            (4, "runtime_usage"),
        ),
        (
            "vllm",
            {"completion_tokens": 9, "completion_tokens_details": None},
            (None, "not_reported_by_runtime"),
        ),
        ("sglang", {"completion_tokens": 9, "reasoning_tokens": 6}, (6, "runtime_usage")),
        ("sglang", None, (None, "not_reported_by_runtime")),
    ],
)
def test_reasoning_token_counts_follow_each_runtime_usage_shape(
    project_tmp: Path, runtime: str, usage: dict[str, Any] | None, expected: tuple[Any, str]
) -> None:
    raw = _run(project_tmp, {"content": '{"ok":true}'}, runtime=runtime, usage=usage)
    assert raw.usage is not None
    assert (raw.usage.reasoning_tokens, raw.usage.reasoning_tokens_source) == expected


@pytest.mark.parametrize(
    ("runtime", "usage"),
    [
        ("vllm", {"completion_tokens_details": {"reasoning_tokens": -1}}),
        ("sglang", {"reasoning_tokens": True}),
        ("llama_cpp", {"completion_tokens": "9"}),
        ("llama_cpp", {"prompt_tokens": -3}),
    ],
)
def test_invalid_usage_counters_are_response_errors(
    project_tmp: Path, runtime: str, usage: dict[str, Any]
) -> None:
    with pytest.raises(QwenClientError) as caught:
        _run(project_tmp, {"content": '{"ok":true}'}, runtime=runtime, usage=usage)
    assert caught.value.code == "invalid_completion"


def test_evidence_write_failure_rejects_the_completion_under_the_fail_policy(
    project_tmp: Path,
) -> None:
    blocker = project_tmp / "blocked-evidence"
    blocker.write_text("file", encoding="utf-8")
    sink = vlm_evidence_sink(blocker, on_write_failure="fail")
    with pytest.raises(QwenClientError) as caught:
        _run(project_tmp, {"content": '{"ok":true}'}, sink=sink)
    assert caught.value.code == "evidence_write_failed"


def test_evidence_write_failure_warns_and_continues_when_configured(
    project_tmp: Path, caplog: pytest.LogCaptureFixture
) -> None:
    blocker = project_tmp / "blocked-evidence-record"
    blocker.write_text("file", encoding="utf-8")
    sink = vlm_evidence_sink(
        blocker, persist_reasoning_text=True, on_write_failure="warn_and_continue"
    )
    with caplog.at_level(logging.WARNING, logger="image_correction.qwen_client"):
        raw = _run(
            project_tmp,
            {"content": '{"answer":"kept"}', "reasoning_content": "private reasoning words"},
            thinking=True,
            usage={"prompt_tokens": 5, "completion_tokens": 30},
            sink=sink,
        )
    assert raw.content == '{"answer":"kept"}'
    assert raw.evidence_write_failed is True
    assert raw.usage is not None and raw.usage.completion_tokens == 30
    messages = [record.getMessage() for record in caplog.records]
    assert any(message.startswith("vlm_evidence_write_failed ") for message in messages)
    assert "completion_tokens=30" in "\n".join(messages)
    assert "private reasoning words" not in caplog.text
    assert "kept" not in caplog.text
    ok = _run(project_tmp, {"content": '{"ok":true}'}, sink=vlm_evidence_sink(project_tmp / "ok"))
    assert ok.evidence_write_failed is False


def test_retired_record_in_result_policy_name_is_rejected() -> None:
    # WP10 QA P3-3: the old name promised a job-result field that never existed.
    payload = _payload("dev.yaml")
    payload["vision"]["reasoning_evidence"]["on_write_failure"] = "record_in_result"
    with pytest.raises(ValueError, match="on_write_failure"):
        RuntimeSettings.model_validate(payload)


def test_containment_treats_paths_without_a_common_root_as_outside(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # WP10 QA P3-2: ``os.path.commonpath`` raises ValueError for paths on different
    # Windows drives; pruning must treat such a path as outside, never crash.
    import image_correction.vlm_evidence as evidence_module

    inside = project_tmp / "owner" / "record.json"
    inside.parent.mkdir()
    inside.write_text("{}", encoding="utf-8")
    real_root = str(project_tmp.resolve())
    assert evidence_module._contained(real_root, inside)

    def different_drives(_paths: object) -> str:
        raise ValueError("Paths don't have the same drive")

    monkeypatch.setattr(evidence_module.os.path, "commonpath", different_drives)
    assert evidence_module._contained(real_root, inside) is False


def test_sink_rejects_invalid_policy_and_retention_values(project_tmp: Path) -> None:
    for overrides in (
        {"on_write_failure": "ignore"},
        {"retention_seconds": 0},
        {"retention_seconds": True},
        {"max_records": 0},
        {"max_records": -1},
        {"max_records": True},
        {"clock": 5},
    ):
        with pytest.raises(ValueError, match="sink settings are invalid"):
            vlm_evidence_sink(project_tmp / "invalid", **overrides)

    # Decision 315: no source ceiling on the record count.
    assert vlm_evidence_sink(project_tmp / "large", max_records=1_000_001) is not None


NOW = 2_000_000_000.0


def _age(path: Path, seconds_old: float) -> None:
    stamp = NOW - seconds_old
    os.utime(path, (stamp, stamp))


def _seed_records(root: Path, count: int) -> list[Path]:
    writer = vlm_evidence_sink(root, persist_reasoning_text=True, max_records=1_000)
    paths = [_record(writer, f"reasoning {index}") for index in range(count)]
    for index, path in enumerate(paths):
        # Older records first; companion text files share their record's age.
        _age(path, 1_000 - index)
        _age(path.with_name(path.name.removesuffix(".json") + ".reasoning.txt"), 1_000 - index)
    return paths


def _link_directory(target: Path, link: Path) -> None:
    try:
        os.symlink(target, link, target_is_directory=True)
    except OSError:
        if os.name != "nt":
            raise
        import _winapi

        _winapi.CreateJunction(str(target), str(link))


def test_pruning_keeps_the_newest_records_up_to_max_records(project_tmp: Path) -> None:
    root = project_tmp / "prune-count"
    paths = _seed_records(root, 5)
    pruner = vlm_evidence_sink(root, max_records=2, retention_seconds=3_600, clock=lambda: NOW)
    assert pruner.prune() == 3
    remaining = sorted(path.name for path in root.rglob("*.json"))
    assert remaining == sorted(path.name for path in paths[-2:])
    texts = sorted(path.name for path in root.rglob("*.reasoning.txt"))
    assert texts == sorted(
        path.name.removesuffix(".json") + ".reasoning.txt" for path in paths[-2:]
    )
    assert pruner.prune() == 0


def test_pruning_by_age_removes_records_orphans_and_idle_owner_directories(
    project_tmp: Path,
) -> None:
    root = project_tmp / "prune-age"
    paths = _seed_records(root, 2)
    owner = paths[0].parent
    _age(paths[1], 10)
    stem_old = paths[0].name.removesuffix(".json")
    orphan_name = stem_old[:-12] + "0" * 12 + ".reasoning.txt"
    orphan = owner / orphan_name
    orphan.write_text("orphan", encoding="utf-8")
    _age(orphan, 900)
    fresh_orphan = owner / (stem_old[:-12] + "1" * 12 + ".reasoning.txt")
    fresh_orphan.write_text("fresh orphan", encoding="utf-8")
    _age(fresh_orphan, 5)
    pruner = vlm_evidence_sink(root, max_records=100, retention_seconds=60, clock=lambda: NOW)
    assert pruner.prune() == 1
    assert not paths[0].exists()
    assert paths[1].exists()
    assert not orphan.exists()
    assert fresh_orphan.exists()
    assert owner.is_dir()  # Still holds a live record.

    for path in owner.iterdir():
        _age(path, 900)
    _age(owner, 900)
    assert pruner.prune() == 1
    assert not owner.exists()


def test_pruning_never_touches_foreign_files_or_follows_links(project_tmp: Path) -> None:
    root = project_tmp / "prune-foreign"
    paths = _seed_records(root, 1)
    owner = paths[0].parent
    record_name = paths[0].name
    foreign_root_file = root / "notes.json"
    foreign_root_file.write_text("{}", encoding="utf-8")
    foreign_in_owner = owner / "foreign.json"
    foreign_in_owner.write_text("{}", encoding="utf-8")
    unmanaged_directory = root / "not-an-owner"
    unmanaged_directory.mkdir()
    unmanaged_record = unmanaged_directory / record_name
    unmanaged_record.write_text("{}", encoding="utf-8")
    outside = project_tmp / "prune-outside"
    outside_owner = outside / owner.name
    outside_owner.mkdir(parents=True)
    outside_record = outside_owner / record_name
    outside_record.write_text("{}", encoding="utf-8")
    linked_owner = root / (owner.name[:-12] + "f" * 12)
    _link_directory(outside_owner, linked_owner)
    for path in (foreign_root_file, foreign_in_owner, unmanaged_record, outside_record):
        _age(path, 10_000)
    _age(paths[0], 10_000)

    pruner = vlm_evidence_sink(root, max_records=1, retention_seconds=60, clock=lambda: NOW)
    assert pruner.prune() == 1
    assert not paths[0].exists()
    for path in (foreign_root_file, foreign_in_owner, unmanaged_record, outside_record):
        assert path.exists(), path
    assert linked_owner.exists()

    linked_root = project_tmp / "prune-linked-root"
    _link_directory(outside, linked_root)
    assert vlm_evidence_sink(linked_root, retention_seconds=1, clock=lambda: NOW).prune() == 0
    assert outside_record.exists()


def test_record_prunes_after_each_write(project_tmp: Path) -> None:
    root = project_tmp / "prune-on-write"
    sink = vlm_evidence_sink(root, max_records=2)
    for index in range(4):
        _record(sink, f"r{index}")
    assert len(list(root.rglob("*.json"))) == 2


@pytest.mark.parametrize(
    ("runtime", "usage", "expected"),
    [
        ("sglang", {"completion_tokens": 9, "reasoning_tokens": 0}, "runtime_usage_inconsistent"),
        ("sglang", {"completion_tokens": 9}, "not_reported_by_runtime"),
        (
            "vllm",
            {"completion_tokens": 9, "completion_tokens_details": {"reasoning_tokens": 0}},
            "runtime_usage_inconsistent",
        ),
    ],
)
def test_zero_or_missing_reasoning_count_with_reasoning_is_never_recorded_as_zero(
    project_tmp: Path, runtime: str, usage: dict[str, Any], expected: str
) -> None:
    field = "reasoning" if runtime == "vllm" else "reasoning_content"
    sink = vlm_evidence_sink(project_tmp / f"zero-count-{runtime}-{expected}")
    raw = _run(
        project_tmp,
        {"content": '{"ok":true}', field: "some reasoning"},
        runtime=runtime,
        thinking=True,
        usage=usage,
        sink=sink,
    )
    assert raw.usage is not None
    assert raw.usage.reasoning_tokens is None
    assert raw.usage.reasoning_tokens_source == expected
    (record_path,) = sink.output_directory.rglob("*.json")
    record = json.loads(record_path.read_text(encoding="utf-8"))
    assert record["usage"]["reasoning_tokens"] is None
    assert record["usage"]["reasoning_tokens_source"] == expected


class _BlockingSink(VlmCompletionEvidenceSink):
    def __init__(self, root: Path, entered: threading.Event, release: threading.Event) -> None:
        super().__init__(
            root,
            persist_reasoning_text=False,
            on_write_failure="fail",
            retention_seconds=604_800,
            max_records=10_000,
        )
        self.entered = entered
        self.release = release
        self.released = False

    def record(self, **kwargs: Any) -> Path:
        self.entered.set()
        # Bounded: a record running on the event loop would time out here.
        self.released = self.release.wait(timeout=5)
        return super().record(**kwargs)


class _AsyncScriptedTransport:
    def __init__(self, response: dict[str, Any]) -> None:
        self.response = response

    async def create_completion(self, **_: Any) -> dict[str, Any]:
        return copy.deepcopy(self.response)

    async def close(self) -> None:
        return None


async def test_async_evidence_write_runs_off_the_event_loop(project_tmp: Path) -> None:
    entered = threading.Event()
    release = threading.Event()
    sink = _BlockingSink(project_tmp / "async-evidence", entered, release)
    root = project_tmp / "async-client"
    root.mkdir(exist_ok=True)
    client = AsyncQwenClient(
        project_root=root,
        config=StageQwenClientConfig(
            base_url="http://127.0.0.1:8080/v1",
            expected_model="qwen-local",
            request=vlm_request_parameters(),
        ),
        transport=_AsyncScriptedTransport(
            _completion({"content": '{"ok":true}'}, usage={"completion_tokens": 3})
        ),
        evidence_sink=sink,
    )
    async with client:
        task = asyncio.create_task(
            client.request_inline_completion(
                system_text="Return JSON.",
                user_text="Inspect SOURCE.",
                images=(_image(),),
                owner_run_id="wp10-async-run",
                stage="planner_normal",
                response_schema={"type": "object"},
                timeout_seconds=5,
            )
        )
        for _ in range(500):
            if entered.is_set():
                break
            await asyncio.sleep(0.01)
        assert entered.is_set()
        ticks = 0
        for _ in range(3):
            await asyncio.sleep(0.01)
            ticks += 1
        assert not task.done()
        release.set()
        raw = await asyncio.wait_for(task, timeout=5)
    assert ticks == 3
    assert sink.released is True
    assert raw.content == '{"ok":true}'
    assert len(list((project_tmp / "async-evidence").rglob("*.json"))) == 1


def test_client_refuses_a_mismatched_stage_budget(project_tmp: Path) -> None:
    from image_correction import qwen_client as client_module

    config = StageQwenClientConfig(
        base_url="http://127.0.0.1:8080/v1",
        expected_model="qwen-local",
        max_output_tokens=10,
    )
    with pytest.raises(QwenClientError) as caught:
        client_module._stage_request_fields(config, 11)
    assert caught.value.code == "request_budget_mismatch"
