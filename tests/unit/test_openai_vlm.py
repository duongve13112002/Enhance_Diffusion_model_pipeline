"""Offline OpenAI concept selection. SDK transport and SecretLoader are labelled doubles."""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import logging
from dataclasses import replace
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx2
import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.concept_selection_prompts import resolve_prompt, wire_ids
from image_correction.config import RuntimeSettings
from image_correction.openai_vlm_ledger import (
    LedgerError,
    OpenAILedger,
    Usage,
    image_tokens,
    maximum_cost,
    quote,
)
from image_correction.openai_vlm_provider import OpenAIVlmProvider, _reply, _usage
from image_correction.openai_vlm_settings import OpenAIVlmSettings, strict_format
from image_correction.paths import ProjectPaths
from image_correction.requirement_planner import PlannerProviderError
from image_correction.route_a_provider import route_a_provider_from_registry
from image_correction.route_a_reply_capture import ReplyCapture
from image_correction.test_ui.paid_surfaces import runtime_paid_providers
from image_correction.vlm_providers import ProviderRequest, ProviderSetupError
from tests.support.network_guard import no_network  # noqa: F401
from tests.support.vlm_backend_profiles import bind_used_roles
from tests.unit.test_claude_escalation import merged
from tests.unit.test_route_a_config import stack

pytestmark = pytest.mark.usefixtures("no_network")


OVERLAY = Path(__file__).parents[2] / "configs/overlays/openai-vlm.example.yaml"
ORIGINAL = "0" * 64
DUMMY = "offline-double-key-private"
EXAMPLE = yaml.safe_load(OVERLAY.read_text(encoding="utf-8"))


def profile() -> dict[str, Any]:
    raw = stack(("merged-concepts", "route-a-generation"))
    return bind_used_roles(merged(raw, copy.deepcopy(EXAMPLE)))


def test_example_and_digest() -> None:
    settings = RuntimeSettings.model_validate(profile())
    block = settings.openai_vlm
    assert block is not None
    assert (
        profile()["vlm_role_backends"]
        == merged(stack(("merged-concepts", "route-a-generation")), EXAMPLE)["vlm_role_backends"]
    )
    manifest = {
        "schema": "openai-vlm-jobs-v1",
        "authorizing_decision": block.window.authorizing_decision,
        "limits": block.grant_sha256,
        "jobs": [{"mode": "generate", "original_sha256": ORIGINAL}],
    }
    assert (
        json.loads((OVERLAY.parents[2] / block.window.job_manifest_path).read_bytes()) == manifest
    )

    assert block.registered(ProjectPaths(OVERLAY.parents[2])) == {ORIGINAL}
    assert set(EXAMPLE["generation_pipeline"]) == {"retrieval"}
    assert set(EXAMPLE["generation_pipeline"]["retrieval"]) == {"concept_selection"}
    assert block.window.max_window_calls == 500
    assert maximum_cost(block, block.max_output_tokens) == Fraction("0.232036")
    assert maximum_cost(block, block.max_output_tokens) * 500 < block.window.max_window_usd


@pytest.mark.parametrize("cloud", [False, True])
def test_paid_surface_includes_openai(cloud: bool) -> None:
    settings = RuntimeSettings.model_validate(profile())
    expected = {"gemini", "openai"} if cloud else {"openai"}
    assert runtime_paid_providers(settings, cloud_requested=cloud) == expected


@pytest.fixture
def provider(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> OpenAIVlmProvider:
    return build_provider(tmp_path, monkeypatch)


def build_provider(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, **overrides: Any
) -> OpenAIVlmProvider:
    raw = profile()
    raw["openai_vlm"].update(overrides)
    settings = RuntimeSettings.model_validate(raw)
    paths = ProjectPaths(tmp_path)
    block = settings.openai_vlm
    assert block is not None
    manifest = paths.root / block.window.job_manifest_path
    manifest.parent.mkdir(parents=True)
    doc = json.loads((OVERLAY.parents[2] / block.window.job_manifest_path).read_bytes())
    doc["limits"] = block.grant_sha256
    manifest.write_bytes(json.dumps(doc).encode())
    raw["openai_vlm"]["window"]["job_manifest_sha256"] = hashlib.sha256(
        manifest.read_bytes()
    ).hexdigest()
    settings = RuntimeSettings.model_validate(raw)
    assert settings.generation_pipeline is not None
    selection = settings.generation_pipeline.retrieval.concept_selection
    assert selection is not None
    resolved = SimpleNamespace(settings=settings, project_paths=paths)
    adapter = route_a_provider_from_registry(resolved, selection)
    assert isinstance(adapter, OpenAIVlmProvider)
    monkeypatch.setattr(type(adapter._loader), "load", lambda *_: SimpleNamespace(value=DUMMY))
    assert adapter.admission_refusal(allow_cloud=True, original_prompt_sha256=ORIGINAL) is None
    return adapter


def test_ledger(provider: OpenAIVlmProvider) -> None:
    ledger = provider._ledger
    assert ledger.capacity().remaining_calls == 500
    owner = ledger.dispatch("first", "job", ORIGINAL, "1" * 64, 3, 500)
    assert ledger.capacity().remaining_calls == 499
    ledger.settle(owner, "resp1", "3" * 64, Usage(100, 50, 10, 5))
    assert ledger.capacity().remaining_usd == Fraction("116.02") - quote(
        ledger.settings.prices_usd_per_mtok, 100, 50, 10, 5
    )


def request_for(adapter: OpenAIVlmProvider) -> ProviderRequest:
    selection = adapter._selection
    prompt, _ = resolve_prompt(
        selection.prompt_id, selection.prompt_sha256, selection.pick_relations
    )
    return ProviderRequest(
        "offline-req",
        prompt.prompt_id,
        prompt.system,
        "test",
        prompt.schema(wire_ids(1), selection.max_reason_characters),
    )


def mock_sdk(
    monkeypatch: pytest.MonkeyPatch,
    replies: list[Any],
    *,
    chat: bool = False,
    keyless: bool = False,
    base: str | None = None,
) -> list[dict[str, Any]]:
    """Double only the HTTP transport. The pinned SDK builds both requests."""
    base = base or ("http://127.0.0.1:8080/v1" if keyless else "https://api.openai.com/v1")
    calls: list[dict[str, Any]] = []

    async def handle(_transport: Any, request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        calls.append(body)
        endpoint = "/chat/completions" if chat else "/responses"
        assert str(request.url) == base + endpoint
        if keyless:
            assert "Authorization" not in request.headers
        else:
            assert request.headers["Authorization"] == "Bearer " + DUMMY
        if chat:
            assert body["messages"][0]["role"] == "system"
            assert body["messages"][1]["role"] == "user"
            assert body["response_format"]["type"] == "json_schema"
            schema = body["response_format"]["json_schema"]
            assert schema["strict"] and schema["schema"]["additionalProperties"] is False
            assert body["max_completion_tokens"] == 2048
            assert body["reasoning_effort"] == "low"
            assert "input" not in body
        else:
            assert body["text"]["format"]["strict"] is True
        assert body["store"] is False
        sample = replies.pop(0)
        if isinstance(sample, int):
            return httpx2.Response(sample, request=request)
        if isinstance(sample, Exception):
            raise sample
        data = {
            "object": "response",
            "status": "completed",
            "id": f"offline-response-{len(calls)}",
            "model": body["model"],
            "metadata": body.get("metadata"),
            "service_tier": "default",
            "store": False,
            "output": [
                {
                    "type": "message",
                    "role": "assistant",
                    "status": "completed",
                    "content": [
                        {
                            "type": "output_text",
                            "text": json.dumps({"relations": {"C1": "same"}, "reason": "ok"}),
                        }
                    ],
                }
            ],
            "usage": {
                "input_tokens": 100,
                "output_tokens": 50,
                "total_tokens": 150,
                "input_tokens_details": {"cache_write_tokens": 5, "cached_tokens": 10},
                "output_tokens_details": {"reasoning_tokens": 15},
            },
        }
        if chat:
            text = data.pop("output")[0]["content"][0]["text"]
            data.pop("status")
            data["object"] = "chat.completion"
            data["choices"] = [
                {
                    "index": 0,
                    "finish_reason": sample.pop("finish", "stop"),
                    "message": {
                        "role": "assistant",
                        "content": text,
                        "refusal": None,
                        **sample.pop("answer", {}),
                    },
                }
            ]
            data["usage"] = {"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150}
        if keyless:
            for name in ("metadata", "store", "service_tier"):
                del data[name]
        if "omit" in sample:
            del data[sample.pop("omit")]
        data.update(sample)
        return httpx2.Response(200, request=request, json=data)

    monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", handle)
    return calls


async def ask(provider: OpenAIVlmProvider, seen: ReplyCapture, call: str = "offline-req") -> str:
    req = replace(request_for(provider), call_id=call, user_text=call)
    reply = await provider.complete(
        req,
        lambda value: value,
        job_id="job",
        deadline=asyncio.get_running_loop().time() + 300,
        role_cap=3,
        seen=seen,
    )
    assert (
        reply.identity_verified
        and reply.sha256 == hashlib.sha256(reply.content.encode()).hexdigest()
    )
    return reply.content


@pytest.mark.parametrize("retry", [False, True])
def test_offline_selection(
    provider: OpenAIVlmProvider, monkeypatch: pytest.MonkeyPatch, retry: bool
) -> None:
    calls = mock_sdk(monkeypatch, [429, {}] if retry else [{}])
    seen = ReplyCapture()
    result = asyncio.run(ask(provider, seen))
    assert len(calls) == 1 + int(retry)
    assert seen.sent and seen.text == result and json.loads(result)["relations"] == {"C1": "same"}
    assert provider._ledger.reservations("job") == len(calls)
    assert provider._ledger.capacity().remaining_calls == 500 - len(calls)


@pytest.mark.parametrize("api", ["responses", "chat_completions"])
def test_retry_preserves_three_picks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, api: str
) -> None:
    adapter = build_provider(tmp_path, monkeypatch, wire_api=api)
    calls = mock_sdk(monkeypatch, [429, {}, {}, {}], chat=api == "chat_completions")

    async def run() -> None:
        for index in range(3):
            assert await ask(adapter, ReplyCapture(), f"word-{index}")
        seen = ReplyCapture()
        with pytest.raises(PlannerProviderError) as refusal:
            await ask(adapter, seen, "fourth")
        assert not seen.sent
        assert str(refusal.value.escalation_failure_code) == "budget_exhausted"

    asyncio.run(run())
    assert len(calls) == adapter._ledger.reservations("job") == 4
    assert adapter._ledger.capacity().remaining_calls == 496
    with adapter._ledger._transaction() as db:
        rows = db.execute(
            "SELECT role,wire_api,logical_id FROM openai_attempts ORDER BY rowid"
        ).fetchall()
    assert rows == [("concept_select", api, f"word-{i}") for i in (0, 0, 1, 2)]


@pytest.mark.parametrize("api", ["responses", "chat_completions"])
def test_keyless_zero_price(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, api: str) -> None:
    prices = dict(EXAMPLE["openai_vlm"]["prices_usd_per_mtok"])
    prices.update(input=0, cached_input=0, output=0, cache_write=0)
    window = dict(EXAMPLE["openai_vlm"]["window"], max_window_usd=0)
    adapter = build_provider(
        tmp_path,
        monkeypatch,
        wire_api=api,
        base_url="http://127.0.0.1:8080/v1",
        credential_required=False,
        api_key_file=None,
        require_metadata=False,
        require_service_tier=False,
        require_store=False,
        prices_usd_per_mtok=prices,
        window=window,
    )
    reads: list[str] = []
    monkeypatch.setattr(type(adapter._loader), "load", lambda *_: reads.append("unexpected"))
    calls = mock_sdk(monkeypatch, [{}], chat=api == "chat_completions", keyless=True)
    result = asyncio.run(ask(adapter, ReplyCapture()))
    assert json.loads(result)["reason"] == "ok" and not reads
    assert len(calls) == 1 and "metadata" not in calls[0] and "service_tier" not in calls[0]
    assert adapter._ledger.capacity().remaining_usd == 0
    assert adapter._ledger.capacity().remaining_calls == 499


@pytest.mark.parametrize(
    "bad",
    [
        {"choices": []},
        {"choices": [None, None]},
        {"model": "wrong"},
        {"object": "response"},
        {"metadata": {"binding": "wrong"}},
        {"service_tier": "priority"},
        {"store": True},
        {"usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 3}},
        {"usage": {"prompt_tokens": 1, "completion_tokens": True, "total_tokens": 2}},
        {"usage": {"prompt_tokens": 1, "completion_tokens": 3000, "total_tokens": 3001}},
        {"finish": "length"},
        {"finish": "content_filter"},
        {"answer": {"refusal": "declined"}},
        {"answer": {"tool_calls": [{}]}},
        {"answer": {"role": "user"}},
        {"answer": {"content": "invalid"}},
    ],
)
def test_chat_refusal_keeps_hold(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, bad: dict[str, Any]
) -> None:
    adapter = build_provider(tmp_path, monkeypatch, wire_api="chat_completions")
    calls = mock_sdk(monkeypatch, [bad], chat=True)
    seen = ReplyCapture()
    with pytest.raises(PlannerProviderError):
        asyncio.run(ask(adapter, seen))
    assert seen.sent and seen.text is None and len(calls) == 1
    assert adapter._ledger.capacity().remaining_usd == Fraction("116.02") - maximum_cost(
        adapter._settings, 2048
    )


@pytest.mark.parametrize("field", ["metadata", "service_tier", "store"])
def test_echo_required_individually(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, field: str
) -> None:
    adapter = build_provider(tmp_path, monkeypatch, **{"require_" + field: True})
    calls = mock_sdk(monkeypatch, [{"omit": field}])
    with pytest.raises(PlannerProviderError):
        asyncio.run(ask(adapter, ReplyCapture()))
    assert len(calls) == 1


@pytest.mark.parametrize(
    "url",
    [
        "http://compatible.invalid/v1",
        "http://127.0.0.1.attacker.invalid/v1",
        "http://localhost@remote.invalid/v1",
        "https://user:pass@remote.invalid/v1",
        "https://remote.invalid/v1#x",
        "https://remote.invalid/v1?api_key=x",
        "https://remote.invalid/%2e%2e/v1",
        "https://remote.invalid:0/v1",
        "https://remote.invalid:65536/v1",
        "https://remote.invalid/../v1",
        "https://remote.invalid\\@localhost/v1",
        "ftp://127.0.0.1/v1",
    ],
)
def test_bad_endpoint(url: str) -> None:
    with pytest.raises(ValidationError):
        OpenAIVlmSettings.model_validate(dict(EXAMPLE["openai_vlm"], base_url=url))


@pytest.mark.parametrize("api", ["responses", "chat_completions"])
@pytest.mark.parametrize(
    "base", ["http://127.0.0.1:8080/v1", "http://[::1]:8080/v1", "http://localhost:8080/v1"]
)
def test_keyed_loopback_http(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    base: str,
    api: str,
) -> None:
    caplog.set_level(logging.INFO)
    adapter = build_provider(tmp_path, monkeypatch, wire_api=api, base_url=base)
    reads: list[str] = []

    def load(_self: Any, path: str) -> Any:
        reads.append(path)
        return SimpleNamespace(value=DUMMY)

    monkeypatch.setattr(type(adapter._loader), "load", load)
    calls = mock_sdk(monkeypatch, [{}], chat=api == "chat_completions", base=base)
    seen = ReplyCapture()
    assert asyncio.run(ask(adapter, seen))
    assert len(calls) == 1 and reads == [EXAMPLE["openai_vlm"]["api_key_file"]]
    shown = (caplog.text, repr(adapter._settings), str(adapter._settings.grant()), seen.text)
    assert not any(DUMMY in str(text) for text in shown)
    for stored in tmp_path.rglob("*"):
        assert stored.is_dir() or DUMMY.encode() not in stored.read_bytes()


@pytest.mark.parametrize("keyed", [False, True])
@pytest.mark.parametrize(
    "url",
    [
        "http://compatible.invalid/v1",
        "http://0.0.0.0:8080/v1",
        "http://10.0.0.5:8080/v1",
        "http://192.168.1.9:8080/v1",
        "http://169.254.1.1/v1",
        "http://[::ffff:127.0.0.1]:8080/v1",
        "http://[::]:8080/v1",
        "http://127.1:8080/v1",
        "http://2130706433:8080/v1",
        "http://localhost.:8080/v1",
        "http://LOCALHOST:8080/v1",
        "http://127.0.0.1.attacker.invalid/v1",
        "http://localhost.attacker.invalid/v1",
    ],
)
def test_non_loopback_http_is_refused_with_or_without_key(url: str, keyed: bool) -> None:
    switches: dict[str, Any] = {"base_url": url}
    if not keyed:
        switches |= {"credential_required": False, "api_key_file": None}
    with pytest.raises(ValidationError, match=r"requires loopback|canonical authority"):
        OpenAIVlmSettings.model_validate(EXAMPLE["openai_vlm"] | switches)


@given(host=st.from_regex(r"[a-z]{1,24}\.invalid", fullmatch=True))
def test_cleartext_never_trusts_a_remote_name(host: str) -> None:
    with pytest.raises(ValidationError):
        OpenAIVlmSettings.model_validate(
            dict(
                EXAMPLE["openai_vlm"],
                base_url=f"http://{host}",
                credential_required=False,
                api_key_file=None,
            )
        )


@pytest.mark.parametrize(
    "bad",
    [
        {"wire_api": "chat"},
        {"credential_required": False},
        {"credential_required": "false"},
        {"api_key_file": None},
        {"require_metadata": 0},
        {"require_store": "yes"},
        {"require_service_tier": None},
    ],
)
def test_required_switches_fail_closed(bad: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        OpenAIVlmSettings.model_validate(EXAMPLE["openai_vlm"] | bad)


# Each leaf is mandatory, including the credential path (null for keyless servers).
OTHER: dict[str, Any] = {
    "model": "alt-model",
    "capability.model_id": "alt-model",
    "capability.max_input_tokens": 800000,
    "capability.max_output_tokens": 90000,
    "capability.image_token_multiplier": 1.75,
    "base_url": "https://compatible.invalid/api/v2",
    "credential_required": False,
    "wire_api": "chat_completions",
    "require_metadata": False,
    "require_service_tier": False,
    "require_store": False,
    "api_key_file": ".secrets/offline.txt",
    "timeout_seconds": 19.25,
    "max_retries": 0,
    "max_request_bytes": 50000,
    "max_response_bytes": 56000,
    "max_output_tokens": 1000,
    "reasoning_effort": "medium",
    "prices_usd_per_mtok.input": 0.11,
    "prices_usd_per_mtok.cached_input": 0.009,
    "prices_usd_per_mtok.cache_write": 0.13,
    "prices_usd_per_mtok.output": 0.55,
    "prices_usd_per_mtok.long_context_threshold": 250000,
    "prices_usd_per_mtok.long_input_factor": 2.1,
    "prices_usd_per_mtok.long_output_factor": 1.55,
    "window.authorizing_decision": "4321",
    "window.arm_id": "another_123",
    "window.max_window_calls": 19,
    "window.max_calls_per_job": 7,
    "window.max_window_usd": 7.75,
    "window.job_manifest_path": "configs/other.json",
    "window.job_manifest_sha256": "1" * 64,
    "ledger.path": "runs/other.sqlite3",
    "ledger.sqlite_driver": "stdlib",
    "ledger.sqlite_minimum_version": "3.51.4",
    "ledger.sqlite_accepted_risk": "offline fixture",
    "ledger.busy_timeout_ms": 553,
}


@pytest.mark.parametrize("path", sorted(OTHER))
def test_each_key_is_required_and_explicit(path: str) -> None:
    raw = copy.deepcopy(EXAMPLE["openai_vlm"])
    parent, _, key = path.rpartition(".")
    node = raw[parent] if parent else raw
    before = node.pop(key)
    with pytest.raises(ValidationError):
        OpenAIVlmSettings.model_validate(raw)
    node[key] = []
    with pytest.raises(ValidationError):
        OpenAIVlmSettings.model_validate(raw)
    node[key] = OTHER[path]
    if path == "credential_required":
        raw["api_key_file"] = None
    if key in {"model", "model_id"}:
        raw["model"] = raw["capability"]["model_id"] = OTHER[path]
    block = OpenAIVlmSettings.model_validate(raw)
    assert before != OTHER[path]
    assert (
        block.model_dump()[parent][key] == OTHER[path]
        if parent
        else block.model_dump()[key] == OTHER[path]
    )


def test_leaf_inventory_and_unknown_key() -> None:
    raw = copy.deepcopy(EXAMPLE["openai_vlm"])
    assert {
        path
        for field, value in raw.items()
        for path in ([field + "." + key for key in value] if isinstance(value, dict) else [field])
    } == set(OTHER)
    raw["sdk_retry"] = 1
    with pytest.raises(ValidationError):
        OpenAIVlmSettings.model_validate(raw)


def test_refuse_every_other_role_and_missing_grant() -> None:
    from image_correction.vlm_backends import VlmRoleBackendsSettings

    raw = profile()
    for name in VlmRoleBackendsSettings.model_fields:
        if name == "concept_select":
            continue
        altered = copy.deepcopy(raw)
        altered["vlm_role_backends"][name] = ["luna"] if name == "model_memory" else "luna"
        with pytest.raises(ValidationError):
            RuntimeSettings.model_validate(altered)
    raw.pop("openai_vlm")
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(raw)


def test_failure_closed_schema(provider: OpenAIVlmProvider) -> None:
    schema = request_for(provider).schema
    assert strict_format(schema)["schema"] == schema
    mutation: dict[str, Any]
    for mutation in (
        {"required": []},
        {"additionalProperties": True},
        {"anyOf": []},
        {"$ref": "external"},
    ):
        with pytest.raises(ValueError):
            strict_format(dict(schema) | mutation)


@given(st.text(min_size=1).filter(lambda word: word not in {"type", "enum"}))
def test_unknown_nested_keyword_never_disappears(word: str) -> None:
    schema = {
        "type": "object",
        "required": ["choice"],
        "properties": {"choice": {"type": "string", "enum": ["one", "two"], word: False}},
        "additionalProperties": False,
    }
    with pytest.raises(ValueError):
        strict_format(schema)


def test_dollar_cap_and_manifest_rebinding(provider: OpenAIVlmProvider, tmp_path: Path) -> None:
    settings = provider._settings
    assert maximum_cost(settings, 2048) > 0
    rebuilt = settings.model_dump()
    rebuilt["window"]["max_window_usd"] = 0.01
    block = OpenAIVlmSettings.model_validate(rebuilt)
    path = tmp_path / block.window.job_manifest_path
    with pytest.raises(ValueError):
        block.registered(ProjectPaths(tmp_path))
    doc = json.loads(path.read_bytes())
    doc["limits"] = block.grant_sha256
    data = json.dumps(doc).encode()
    path.write_bytes(data)
    rebuilt["window"]["job_manifest_sha256"] = hashlib.sha256(data).hexdigest()
    block = OpenAIVlmSettings.model_validate(rebuilt)
    with pytest.raises(LedgerError):
        OpenAILedger(ProjectPaths(tmp_path), block)
    fresh = tmp_path / "separate"
    target = fresh / block.window.job_manifest_path
    target.parent.mkdir(parents=True)
    target.write_bytes(data)
    ledger = OpenAILedger(ProjectPaths(fresh), block)
    with pytest.raises(LedgerError):
        ledger.dispatch("one", "one", ORIGINAL, "3" * 64, None, 2048)
    assert ledger.capacity().remaining_calls == 500


def test_same_request_can_only_dispatch_once(provider: OpenAIVlmProvider) -> None:
    ledger = provider._ledger
    owner = ledger.dispatch("a", "job", ORIGINAL, "1" * 64, 3, 500)
    with pytest.raises(LedgerError):
        ledger.dispatch("a", "job", ORIGINAL, "1" * 64, 3, 500)
    ledger.settle(owner, "settled", "2" * 64, Usage(100, 50, 10, 5))
    with pytest.raises(LedgerError):
        ledger.settle(owner, "replay", "2" * 64, Usage(10, 5, 0, 0))
    assert ledger.capacity().remaining_calls == 499


def test_unsupported_schema_prevents_credential_handoff(
    provider: OpenAIVlmProvider, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = mock_sdk(monkeypatch, [])
    req = request_for(provider)

    async def invoke() -> None:
        await provider.complete(
            replace(req, schema=dict(req.schema) | {"if": {}}),
            lambda data: data,
            job_id="untrusted",
            deadline=asyncio.get_running_loop().time() + 10,
            role_cap=1,
            seen=ReplyCapture(),
        )

    seen_keys: list[str] = []
    monkeypatch.setattr(type(provider._loader), "load", lambda *_: seen_keys.append("loaded"))
    with pytest.raises(ProviderSetupError):
        asyncio.run(invoke())
    assert not calls and not seen_keys and provider._ledger.capacity().remaining_calls == 500


@pytest.mark.parametrize(
    "bad",
    [
        302,
        500,
        {"status": "incomplete"},
        {"model": "different"},
        {"metadata": {}},
        {"usage": {}},
        {"output": []},
        {"output": [{"type": "function_call"}]},
        {
            "output": [
                {
                    "type": "message",
                    "status": "completed",
                    "role": "assistant",
                    "content": [{"type": "refusal", "refusal": DUMMY}],
                }
            ]
        },
        {"usage": {"input_tokens": False}},
        httpx2.ReadTimeout(DUMMY),
    ],
)
def test_ambiguous_stays_reserved(
    provider: OpenAIVlmProvider, monkeypatch: pytest.MonkeyPatch, bad: Any
) -> None:
    calls = mock_sdk(monkeypatch, [bad])
    seen = ReplyCapture()
    with pytest.raises(PlannerProviderError) as caught:
        asyncio.run(ask(provider, seen))
    assert len(calls) == 1 and seen.sent and seen.text is None
    assert DUMMY not in str(caught.value)
    assert provider._ledger.capacity().remaining_usd == Fraction("116.02") - maximum_cost(
        provider._settings, 2048
    )


@pytest.mark.parametrize("cloud,original", [(False, ORIGINAL), (True, "1" * 64)])
def test_denial_clears_admission(
    provider: OpenAIVlmProvider, monkeypatch: pytest.MonkeyPatch, cloud: bool, original: str
) -> None:
    calls = mock_sdk(monkeypatch, [])
    assert provider.admission_refusal(allow_cloud=cloud, original_prompt_sha256=original)
    with pytest.raises(ProviderSetupError):
        asyncio.run(ask(provider, ReplyCapture()))
    assert not calls and provider._ledger.capacity().remaining_calls == 500


def test_concurrent_dispatch_cannot_reuse_a_slot(provider: OpenAIVlmProvider) -> None:
    from concurrent.futures import ThreadPoolExecutor

    ledger = provider._ledger

    def reserve(index: int) -> bool:
        try:
            ledger.dispatch(str(index), str(index), ORIGINAL, "5" * 64, 2, 200)
            return True
        except LedgerError:
            return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sum(pool.map(reserve, range(5))) == 2
    assert ledger.capacity().remaining_calls == 498
    with pytest.raises(LedgerError):
        ledger.dispatch("fresh", "other", "4" * 64, "5" * 64, None, 200)


def test_exact_charge_and_limits(provider: OpenAIVlmProvider) -> None:
    prices = provider._settings.prices_usd_per_mtok
    assert quote(prices, 100, 50, 10, 5) == Fraction("34.225") / 1_000_000
    assert quote(prices, 300000, 2, 0, 0) == Fraction("60001.5") / 1_000_000
    with pytest.raises(ValueError):
        quote(prices, 100, 5, 60, 50)
    assert image_tokens(provider._settings.capability, 20) == 20
    ledger = provider._ledger
    for index in range(6):
        ledger.dispatch(str(index), "job", ORIGINAL, "1" * 64, None, 24)
    with pytest.raises(LedgerError):
        ledger.dispatch("other", "alias", ORIGINAL, "1" * 64, None, 24)
    with pytest.raises(LedgerError):
        ledger.settle("invented", "x", "5" * 64, Usage(100, 20, 0, 0))
    assert ledger.capacity().remaining_calls == 494


# Reply field paths as this parser reads them, keyed by meaning. A compatible server
# may omit, null or leave empty every optional one.
FieldPath = tuple[Any, ...]
CONTENT = '{"ok": true}'


def optional_fields(chat: bool) -> dict[str, FieldPath]:
    first, second = ("prompt", "completion") if chat else ("input", "output")
    inputs = ("usage", f"{first}_tokens_details")
    outputs = ("usage", f"{second}_tokens_details")
    fields: dict[str, FieldPath] = {
        name: (name,) for name in ("error", "metadata", "service_tier", "store")
    }
    fields |= {
        "input_details": inputs,
        "output_details": outputs,
        "cached_tokens": (*inputs, "cached_tokens"),
        "cache_write_tokens": (*inputs, "cache_write_tokens"),
        "reasoning_tokens": (*outputs, "reasoning_tokens"),
    }
    if chat:
        message = ("choices", 0, "message")
        names = ("refusal", "tool_calls", "function_call", "audio")
        fields |= {name: (*message, name) for name in names}
    else:
        fields["incomplete_details"] = ("incomplete_details",)
        fields["refusal"] = ("output", 0, "content", 0, "refusal")
    return fields


def required_fields(chat: bool) -> dict[str, FieldPath]:
    first, second = ("prompt", "completion") if chat else ("input", "output")
    content = ("choices", 0, "message", "content")
    return {
        "text": content if chat else ("output", 0, "content", 0, "text"),
        "input": ("usage", f"{first}_tokens"),
        "output": ("usage", f"{second}_tokens"),
        "total": ("usage", "total_tokens"),
        "usage": ("usage",),
    }


def blank_values() -> tuple[Any, ...]:
    return ("missing", None, [], {})


def parser_settings(chat: bool, required: bool = False) -> OpenAIVlmSettings:
    return OpenAIVlmSettings.model_validate(
        EXAMPLE["openai_vlm"]
        | {
            "wire_api": "chat_completions" if chat else "responses",
            "require_metadata": required,
            "require_service_tier": required,
            "require_store": required,
        }
    )


def wire_reply(chat: bool) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": "offline-reply",
        "model": EXAMPLE["openai_vlm"]["model"],
        "error": None,
        "metadata": {"binding": "offline-binding"},
        "service_tier": "default",
        "store": False,
    }
    first, second = ("prompt", "completion") if chat else ("input", "output")
    data["usage"] = {
        f"{first}_tokens": 100,
        f"{second}_tokens": 50,
        "total_tokens": 150,
        f"{first}_tokens_details": {"cached_tokens": 10, "cache_write_tokens": 5},
        f"{second}_tokens_details": {"reasoning_tokens": 15},
    }
    if chat:
        message = {"role": "assistant", "content": CONTENT}
        data["object"] = "chat.completion"
        data["choices"] = [{"index": 0, "finish_reason": "stop", "message": message}]
    else:
        part = {"type": "output_text", "text": CONTENT}
        data["object"] = "response"
        data["status"] = "completed"
        data["output"] = [
            {"type": "message", "role": "assistant", "status": "completed", "content": [part]}
        ]
    return data


def put(data: dict[str, Any], path: FieldPath, value: Any) -> None:
    node: Any = data
    for step in path[:-1]:
        node = node[step]
    if value == "missing":
        node.pop(path[-1], None)
    else:
        node[path[-1]] = copy.copy(value)


def blank(data: dict[str, Any], chat: bool, variants: dict[str, Any]) -> None:
    fields = optional_fields(chat)
    edits = [(fields[name], value) for name, value in variants.items() if name in fields]
    # Leaves go first, so a blanked parent stays blank.
    for path, value in sorted(edits, key=lambda edit: -len(edit[0])):
        put(data, path, value)


def parsed(data: dict[str, Any], settings: OpenAIVlmSettings) -> tuple[str, Usage]:
    return _reply(data, settings, "offline-binding"), _usage(data, settings, 2048)


def charged_classes(variants: dict[str, Any]) -> Usage:
    """A missing cache detail is charged at the cache-write rate."""
    detailed = "input_details" not in variants
    cached = 10 if detailed and "cached_tokens" not in variants else 0
    writes = 5 if detailed and "cache_write_tokens" not in variants else 100 - cached
    return Usage(100, 50, cached, writes)


def check_empty_field(chat: bool, name: str, value: Any) -> None:
    data = wire_reply(chat)
    blank(data, chat, {name: value})
    assert parsed(data, parser_settings(chat)) == (CONTENT, charged_classes({name: value}))


@pytest.mark.parametrize("value", blank_values(), ids=repr)
@pytest.mark.parametrize("name", sorted(optional_fields(False)))
def test_responses_empty_optional_field(name: str, value: Any) -> None:
    check_empty_field(False, name, value)


@pytest.mark.parametrize("value", blank_values(), ids=repr)
@pytest.mark.parametrize("name", sorted(optional_fields(True)))
def test_chat_empty_optional_field(name: str, value: Any) -> None:
    check_empty_field(True, name, value)


blanks = st.dictionaries(
    st.sampled_from(sorted(optional_fields(False) | optional_fields(True))),
    st.sampled_from(blank_values()),
)


@given(variants=blanks)
def test_property_wire_forms_agree_on_empty_optional_fields(variants: dict[str, Any]) -> None:
    results = []
    for chat in (False, True):
        data = wire_reply(chat)
        blank(data, chat, variants)
        results.append(parsed(data, parser_settings(chat)))
    assert results[0] == results[1] == (CONTENT, charged_classes(variants))


@given(
    variants=blanks,
    name=st.sampled_from(sorted(required_fields(False))),
    value=st.sampled_from(blank_values()),
)
def test_property_blank_required_field_is_refused(
    variants: dict[str, Any], name: str, value: Any
) -> None:
    for chat in (False, True):
        data = wire_reply(chat)
        blank(data, chat, variants)
        put(data, required_fields(chat)[name], value)
        with pytest.raises((KeyError, TypeError, ValueError)):
            parsed(data, parser_settings(chat))


def wrong_values() -> tuple[tuple[str, Any], ...]:
    return (
        ("error", {"code": "failed"}),
        ("incomplete_details", {"reason": "max_output_tokens"}),
        ("refusal", "declined"),
        ("refusal", ""),
        ("tool_calls", [{}]),
        ("function_call", {"name": "run"}),
        ("audio", {"id": "clip"}),
        ("metadata", {"binding": "wrong"}),
        ("store", True),
        ("input_details", "none"),
        ("output_details", 0),
        ("cached_tokens", "10"),
        ("cache_write_tokens", True),
        ("reasoning_tokens", False),
    )


@pytest.mark.parametrize(
    "chat,name,value",
    [
        (chat, name, value)
        for chat in (False, True)
        for name, value in wrong_values()
        if name in optional_fields(chat)
    ],
)
def test_non_empty_optional_field_is_still_refused(chat: bool, name: str, value: Any) -> None:
    data = wire_reply(chat)
    blank(data, chat, {name: value})
    with pytest.raises((TypeError, ValueError)):
        parsed(data, parser_settings(chat))


@pytest.mark.parametrize("chat", [False, True])
@pytest.mark.parametrize("value", blank_values(), ids=repr)
@pytest.mark.parametrize("name", ["metadata", "service_tier", "store"])
def test_required_echo_refuses_every_blank(chat: bool, name: str, value: Any) -> None:
    data = wire_reply(chat)
    blank(data, chat, {name: value})
    with pytest.raises((KeyError, ValueError)):
        parsed(data, parser_settings(chat, required=True))


@pytest.mark.parametrize("chat", [False, True])
@pytest.mark.parametrize("tier", ["auto", "flex", "priority"])
def test_service_tier_echo_counts_only_when_required(chat: bool, tier: str) -> None:
    data = wire_reply(chat) | {"service_tier": tier}
    assert parsed(data, parser_settings(chat))[0] == CONTENT
    with pytest.raises(ValueError):
        parsed(data, parser_settings(chat, required=True))


def settled_usage(
    adapter: OpenAIVlmProvider, monkeypatch: pytest.MonkeyPatch, reply: dict[str, Any]
) -> list[Usage]:
    """Run one pick through the SDK double and record what reaches the ledger."""
    mock_sdk(monkeypatch, [reply], chat=adapter._settings.wire_api == "chat_completions")
    settled: list[Usage] = []
    settle = adapter._ledger.settle

    def record(owner: str, response: str, digest: str, usage: Usage) -> None:
        settled.append(usage)
        settle(owner, response, digest, usage)

    monkeypatch.setattr(adapter._ledger, "settle", record)
    asyncio.run(ask(adapter, ReplyCapture()))
    return settled


@pytest.mark.parametrize(
    "api,reply",
    [
        ("responses", {}),
        (
            "chat_completions",
            {
                "usage": {
                    "prompt_tokens": 100,
                    "completion_tokens": 50,
                    "total_tokens": 150,
                    "prompt_tokens_details": {"cached_tokens": 10, "cache_write_tokens": 5},
                    "completion_tokens_details": {"reasoning_tokens": 15},
                }
            },
        ),
    ],
)
def test_full_reply_settle_amount(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, api: str, reply: dict[str, Any]
) -> None:
    adapter = build_provider(tmp_path, monkeypatch, wire_api=api)
    assert settled_usage(adapter, monkeypatch, dict(reply)) == [Usage(100, 50, 10, 5)]
    assert (
        adapter._ledger.capacity().remaining_usd
        == Fraction("116.02") - Fraction("34.225") / 1_000_000
    )


@pytest.mark.parametrize(
    "details,charged",
    [
        (
            {
                "input_tokens_details": {"cached_tokens": 10},
                "output_tokens_details": {"reasoning_tokens": 15},
            },
            Usage(100, 50, 10, 90),
        ),
        (
            {"input_tokens_details": {"cached_tokens": 10, "cache_write_tokens": 5}},
            Usage(100, 50, 10, 5),
        ),
        ({}, Usage(100, 50, 0, 100)),
    ],
)
def test_responses_reduced_usage_settles(
    provider: OpenAIVlmProvider,
    monkeypatch: pytest.MonkeyPatch,
    details: dict[str, Any],
    charged: Usage,
) -> None:
    usage = {"input_tokens": 100, "output_tokens": 50, "total_tokens": 150, **details}
    assert settled_usage(provider, monkeypatch, {"usage": usage}) == [charged]


def test_chat_empty_tool_calls_settles(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    adapter = build_provider(tmp_path, monkeypatch, wire_api="chat_completions")
    reply: dict[str, Any] = {"answer": {"tool_calls": []}}
    assert settled_usage(adapter, monkeypatch, reply) == [Usage(100, 50, 0, 100)]
