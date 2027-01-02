"""Offline OpenAI concept selection. SDK transport and SecretLoader are labelled doubles."""

from __future__ import annotations

import asyncio
import base64
import copy
import hashlib
import json
import logging
import ntpath
import os
import shutil
import threading
import time
from collections.abc import Mapping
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
    CallsExhaustedError,
    DollarsExhaustedError,
    JobLimitError,
    LedgerError,
    OpenAILedger,
    Usage,
    image_tokens,
    maximum_cost,
    quote,
)
from image_correction.openai_vlm_provider import (
    OpenAIVlmProvider,
    _encoded,
    _reply,
    _usage,
    openai_client,
    retry_at,
    transfer_receipt,
    wire_input,
)
from image_correction.openai_vlm_settings import (
    ACTIVE_ROLES,
    ATTESTING_ROLES,
    ROLE_CONTRACTS,
    AttemptIdentity,
    CallAdmission,
    JobGrant,
    OpenAIVlmSettings,
    RoleTransfer,
    StageIdentity,
    strict_format,
)
from image_correction.paths import ProjectPaths
from image_correction.requirement_planner import PlannerProviderError
from image_correction.route_a_provider import route_a_provider_from_registry
from image_correction.route_a_reply_capture import ReplyCapture
from image_correction.test_ui.paid_surfaces import runtime_paid_providers
from image_correction.vlm_providers import (
    JobIdentity,
    ProviderImage,
    ProviderRequest,
    ProviderSetupError,
    StageBinding,
)
from image_correction.wait_limits import WAIT_PLATFORM_MAX_SECONDS
from tests.support.network_guard import no_network  # noqa: F401
from tests.support.vlm_backend_profiles import bind_used_roles
from tests.unit.test_claude_escalation import merged
from tests.unit.test_route_a_config import stack

pytestmark = pytest.mark.usefixtures("no_network")


OVERLAY = Path(__file__).parents[2] / "configs/overlays/openai-vlm.example.yaml"
ORIGINAL = "0" * 64
DUMMY = "offline-double-key-private"


def _selector_only_fixture() -> dict[str, Any]:
    """Exercise the selector in isolation with test-only limits and a synthetic job."""
    combined = yaml.safe_load(OVERLAY.read_text(encoding="utf-8"))
    bindings = combined["vlm_role_backends"]
    del bindings["edit_planner"]
    block = combined["openai_vlm"]
    del block["planner"]
    block["max_output_tokens"] = 2048
    block["window"].update(
        role_limits={"concept_select": 3},
        max_calls_per_job=6,
        max_window_usd=116.02,
        job_manifest_path="configs/openai-selector-fixture.json",
    )
    return {
        "policy": combined["policy"],
        "vlm_backends": combined["vlm_backends"],
        "vlm_role_backends": bindings,
        "generation_pipeline": {
            "retrieval": {
                "concept_selection": combined["generation_pipeline"]["retrieval"][
                    "concept_selection"
                ],
            },
        },
        "openai_vlm": block,
    }


EXAMPLE = _selector_only_fixture()


def profile() -> dict[str, Any]:
    raw = stack(("merged-concepts", "route-a-generation"))
    return bind_used_roles(merged(raw, copy.deepcopy(EXAMPLE)))


def _selector_manifest(block: OpenAIVlmSettings) -> dict[str, Any]:
    return {
        "schema": "openai-vlm-jobs-v2",
        "authorizing_decision": block.window.authorizing_decision,
        "limits": {
            "variants": [block.grant_sha256],
            "grants": [
                {
                    "mode": "generate",
                    "original_sha256": ORIGINAL,
                    "roles": ["concept_select"],
                    "parent": None,
                    "transfers": [],
                }
            ],
        },
        "jobs": [{"mode": "generate", "original_sha256": ORIGINAL}],
    }


def test_selector_window_worst_case_cost() -> None:
    block = OpenAIVlmSettings.model_validate(EXAMPLE["openai_vlm"])
    assert block.window.max_window_calls == 500
    assert maximum_cost(block, block.max_output_tokens) == Fraction("0.232036")
    assert maximum_cost(block, block.max_output_tokens) * 500 < block.window.max_window_usd


def test_selector_only_job_cap_covers_its_attempts() -> None:
    raw = profile()
    window = raw["openai_vlm"]["window"]
    assert window["role_limits"] == {"concept_select": 3}
    configured = RuntimeSettings.model_validate(raw)
    assert configured.openai_vlm is not None
    assert configured.openai_vlm.window.max_calls_per_job == 6

    window["max_calls_per_job"] = 5
    with pytest.raises(ValidationError, match="combined role allowances"):
        RuntimeSettings.model_validate(raw)


@pytest.mark.parametrize("cloud", [False, True])
def test_paid_surface_includes_openai(cloud: bool) -> None:
    settings = RuntimeSettings.model_validate(profile())
    expected = {"gemini", "openai"} if cloud else {"openai"}
    assert runtime_paid_providers(settings, cloud_requested=cloud) == expected


@pytest.fixture
def provider(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> OpenAIVlmProvider:
    return build_provider(tmp_path, monkeypatch)


def build_provider(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    selection_updates: dict[str, Any] | None = None,
    **overrides: Any,
) -> OpenAIVlmProvider:
    raw = profile()
    if selection_updates is not None:
        raw["generation_pipeline"]["retrieval"]["concept_selection"].update(selection_updates)
    raw["openai_vlm"].update(overrides)
    settings = RuntimeSettings.model_validate(raw)
    paths = ProjectPaths(tmp_path)
    block = settings.openai_vlm
    assert block is not None
    manifest = paths.root / block.window.job_manifest_path
    manifest.parent.mkdir(parents=True)
    doc = _selector_manifest(block)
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
    assert selection is not None
    prompt, _ = resolve_prompt(
        selection.prompt_id, selection.prompt_sha256, selection.pick_relations
    )
    return ProviderRequest(
        "offline-req",
        prompt.prompt_id,
        prompt.system,
        "test",
        prompt.schema(wire_ids(1), selection.max_reason_characters),
        identity=JobIdentity(StageBinding("concept_select", "generate"), ORIGINAL),
    )


def mock_sdk(
    monkeypatch: pytest.MonkeyPatch,
    replies: list[Any],
    *,
    chat: bool = False,
    advice: str | None = "0",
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
        if callable(sample):
            sample = sample(body)
        if isinstance(sample, int):
            return httpx2.Response(
                sample, headers={} if advice is None else {"Retry-After": advice}, request=request
            )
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
    "tls_ca_bundle_file": "configs/private.pem",
    "max_retry_after_seconds": 2.5,
    "window.role_limits": {"concept_select": 2},
    "capability.vision": {
        "detail": "high",
        "mime_types": ["image/png"],
        "max_images": 2,
        "max_image_bytes": 24000,
        "max_total_bytes": 48000,
        "patch_edge_pixels": 32,
        "max_patches": 1024,
        "max_text_bytes": 32000,
        "image_transfer": {
            "max_transfer_bytes": 24000,
            "max_edge_px": 1024,
            "min_edge_px": 16,
            "max_aspect_error": 0.01,
        },
    },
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
    if path == "capability.vision":
        assert block.capability.vision is not None
        assert block.capability.vision.model_dump(mode="json") == OTHER[path]
        return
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
    doc["limits"]["variants"][0] = block.grant_sha256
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
    for index in range(3):
        ledger.dispatch(str(index), "job", ORIGINAL, "1" * 64, None, 24, str(index))
        identity = AttemptIdentity(
            admission=CallAdmission(
                role="concept_select", mode="generate", original_sha256=ORIGINAL
            ),
            logical_id=str(index),
            ordinal=1,
            deadline=time.monotonic() + 100,
        )
        ledger.dispatch(f"retry-{index}", "job", ORIGINAL, "1" * 64, None, 24, str(index), identity)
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
    return _reply(data, settings, "offline-binding", role="concept_select"), _usage(
        data, settings, 2048
    )


@pytest.mark.parametrize("chat", [False, True])
@pytest.mark.parametrize("role", sorted(ATTESTING_ROLES))
@given(extra_key=st.text(max_size=16).filter(lambda key: key != "binding"))
def test_attestation_requires_a_matching_echo_even_with_metadata_optional(
    chat: bool, role: str, extra_key: str
) -> None:
    settings = parser_settings(chat)
    data = wire_reply(chat)
    assert _reply(data, settings, "offline-binding", role=role)
    for metadata in (
        None,
        {},
        {"binding": "another-attempt"},
        {"binding": "offline-binding", extra_key: "extra"},
    ):
        with pytest.raises(ValueError, match="unverified OpenAI echo"):
            _reply(data | {"metadata": metadata}, settings, "offline-binding", role=role)
    del data["metadata"]
    with pytest.raises(ValueError, match="unverified OpenAI echo"):
        _reply(data, settings, "offline-binding", role=role)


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


@pytest.mark.parametrize(
    "bad", [None, "", "-1", "2.1", "9e4", "31", "0" * 200, "Fri, 99 Jan 2027 00:00:00 GMT"]
)
def test_retry_after_refuses_bad_advice(bad: str | None) -> None:
    async def check() -> None:
        headers = {} if bad is None else {"Retry-After": bad}
        assert retry_at(httpx2.Response(429, headers=headers), 30.0) is None

    asyncio.run(check())


def test_server_delay_and_retry_deadline() -> None:
    async def check() -> None:
        before = asyncio.get_running_loop().time()
        for name, value in (("Retry-After", "2"), ("retry-after-ms", "2000")):
            reply = httpx2.Response(429, headers={name: value})
            target = retry_at(reply, 2.0)
            assert target is not None and target >= before + 2.0
            assert retry_at(reply, 1.0) is None
        assert (
            retry_at(
                httpx2.Response(429, headers=[("Retry-After", "0"), ("Retry-After", "1")]), 5.0
            )
            is None
        )
        assert retry_at(httpx2.Response(503, headers={"Retry-After": "1"}), 5.0) is None
        from email.utils import formatdate

        date = formatdate(time.time() + 3, usegmt=True)
        target = retry_at(httpx2.Response(429, headers={"Retry-After": date}), 5.0)
        assert target is not None and target > before + 1

    asyncio.run(check())


@pytest.mark.parametrize("value", [None, "1", "999", "oops"])
def test_rate_limit_retains_hold(
    provider: OpenAIVlmProvider, monkeypatch: pytest.MonkeyPatch, value: str | None
) -> None:
    # No server and no real sleep. Observe the hold while the next send is pending.
    calls = mock_sdk(monkeypatch, [429, {}], advice=value)
    marker = provider._ledger.capacity()
    waited = []

    async def pause(delay: float) -> None:
        waited.append(delay)
        assert len(calls) == 1
        assert provider._ledger.capacity().remaining_usd == marker.remaining_usd - maximum_cost(
            provider._settings, provider._settings.max_output_tokens
        )
        raise asyncio.CancelledError()

    monkeypatch.setattr(asyncio, "sleep", pause)
    with (
        pytest.raises((asyncio.CancelledError,))
        if value == "1"
        else pytest.raises(PlannerProviderError)
    ):
        asyncio.run(ask(provider, ReplyCapture()))
    assert len(calls) == 1 and provider._ledger.capacity().remaining_calls == 499
    assert bool(waited) == (value == "1")


def test_selector_identity_refusal(
    provider: OpenAIVlmProvider, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = mock_sdk(monkeypatch, [])
    request = request_for(provider)

    async def issue(identity: JobIdentity | None) -> None:
        await provider.complete(
            replace(request, identity=identity),
            lambda x: x,
            job_id="job",
            deadline=asyncio.get_running_loop().time() + 10,
            role_cap=3,
            seen=ReplyCapture(),
        )

    for identity in [
        None,
        JobIdentity(StageBinding("concept_select", "edit"), ORIGINAL),
        JobIdentity(StageBinding("audit", "edit"), ORIGINAL),
        JobIdentity(StageBinding("concept_select", "generate"), "f" * 64),
    ]:
        with pytest.raises(ProviderSetupError):
            asyncio.run(issue(identity))
    assert not calls and provider._ledger.capacity().remaining_calls == 500


@pytest.mark.parametrize("api", ["responses", "chat_completions"])
def test_ordered_images(api: str) -> None:
    from io import BytesIO

    from PIL import Image

    settings = copy.deepcopy(EXAMPLE["openai_vlm"])
    settings["wire_api"] = api
    settings["capability"]["vision"] = OTHER["capability.vision"] | {
        "mime_types": ["image/png", "image/jpeg"]
    }
    settings["window"]["role_limits"]["edit_verifier"] = 1
    settings["edit_verifier"] = {"reference_media": "source_candidate_only"}
    block = OpenAIVlmSettings.model_validate(settings)
    with Image.new("RGB", (10, 11), "blue") as photo, BytesIO() as png, BytesIO() as jpeg:
        photo.save(png, format="PNG")
        photo.save(jpeg, format="JPEG")
        images = (
            ProviderImage("source", "image/png", png.getvalue()),
            ProviderImage("candidate", "image/jpeg", jpeg.getvalue()),
        )
    receipts = tuple(transfer_receipt(i, item) for i, item in enumerate(images))
    admission = CallAdmission(
        role="edit_verifier", mode="edit", original_sha256=ORIGINAL, source_receipts=receipts
    )
    scope = JobGrant(
        mode="edit",
        original_sha256=ORIGINAL,
        roles=("edit_verifier",),
        transfers=(RoleTransfer(role="edit_verifier", receipts=receipts),),
        parent=None,
    )
    request = ProviderRequest("offline", "r1", "sys", "user", {}, images=images)
    content = wire_input(request, block, admission, scope)
    assert isinstance(content, list)
    parts = content
    if api == "responses":
        (message,) = content
        assert message == {"role": "user", "content": message["content"]}
        parts = message["content"]
        vision = block.capability.vision
        assert vision is not None
        payload_bytes = sum(4 * ((len(image.data) + 2) // 3) for image in images)
        text_bytes = len(_encoded([request.system_text, content, request.schema])) - payload_bytes

        def with_text_budget(limit: int) -> OpenAIVlmSettings:
            changed_vision = vision.model_copy(update={"max_text_bytes": limit})
            return block.model_copy(
                update={
                    "capability": block.capability.model_copy(update={"vision": changed_vision})
                }
            )

        size = len(_encoded(content))
        at_limit = with_text_budget(text_bytes).model_copy(update={"max_request_bytes": size})
        assert wire_input(request, at_limit, admission, scope) == content
        with pytest.raises(ValueError, match="image wire size exceeded"):
            wire_input(
                request,
                at_limit.model_copy(update={"max_request_bytes": size - 1}),
                admission,
                scope,
            )
        with pytest.raises(ValueError, match="image context exhausted"):
            wire_input(request, with_text_budget(text_bytes - 1), admission, scope)
        # Both fixture images fit one patch each.
        input_tokens = len(images) * image_tokens(block.capability, 1) + text_bytes

        def with_input_budget(limit: int) -> OpenAIVlmSettings:
            capacity = block.capability.model_copy(update={"max_input_tokens": limit})
            return block.model_copy(update={"capability": capacity})

        assert wire_input(request, with_input_budget(input_tokens), admission, scope) == content
        with pytest.raises(ValueError, match="image context exhausted"):
            wire_input(request, with_input_budget(input_tokens - 1), admission, scope)
    assert isinstance(parts, list)
    assert [parts[i]["text"] for i in (1, 3)] == ["source", "candidate"]
    for part, original in zip((parts[2], parts[4]), images, strict=True):
        assert part["type"] == ("input_image" if api == "responses" else "image_url")
        image = part if api == "responses" else part["image_url"]
        assert image["detail"] == "high"
        url = image["image_url" if api == "responses" else "url"]
        assert url == f"data:{original.mime_type};base64,{base64.b64encode(original.data).decode()}"
    for wrong in (
        images[::-1],
        images[:1],
        images + images,
        (replace(images[0], data=b"x"), images[1]),
    ):
        with pytest.raises(ValueError):
            wire_input(replace(request, images=wrong), block, admission, scope)
    with pytest.raises(ValueError):
        wire_input(
            request, OpenAIVlmSettings.model_validate(EXAMPLE["openai_vlm"]), admission, scope
        )


@pytest.mark.parametrize("field", list(OTHER["capability.vision"]))
def test_explicit_image_policy(field: str) -> None:
    raw = copy.deepcopy(EXAMPLE["openai_vlm"])
    row = copy.deepcopy(OTHER["capability.vision"])
    raw["capability"]["vision"] = row
    row.pop(field)
    with pytest.raises(ValidationError):
        OpenAIVlmSettings.model_validate(raw)
    row[field] = False
    with pytest.raises(ValidationError):
        OpenAIVlmSettings.model_validate(raw)


def test_shared_variants_and_relocated_path(tmp_path: Path) -> None:
    raw = copy.deepcopy(EXAMPLE["openai_vlm"])
    base = OpenAIVlmSettings.model_validate(raw)
    alt = OpenAIVlmSettings.model_validate(raw | {"timeout_seconds": 10.0})
    assert base.grant_sha256 != alt.grant_sha256
    root = ProjectPaths(tmp_path)
    target = root.root / base.window.job_manifest_path
    target.parent.mkdir(parents=True)
    manifest = _selector_manifest(base)
    manifest["limits"]["variants"].append(alt.grant_sha256)
    data = json.dumps(manifest).encode()
    target.write_bytes(data)

    def settings(block: OpenAIVlmSettings) -> OpenAIVlmSettings:
        return block.model_copy(
            update={
                "window": block.window.model_copy(
                    update={"job_manifest_sha256": hashlib.sha256(data).hexdigest()}
                )
            }
        )

    one = OpenAILedger(root, settings(base))
    two = OpenAILedger(root, settings(alt))
    one.dispatch("one", "job", ORIGINAL, "4" * 64, 3, 500)
    two.dispatch("two", "job", ORIGINAL, "5" * 64, 3, 500)
    assert one.capacity() == two.capacity()
    assert one.capacity().remaining_usd == Fraction("116.02") - 2 * maximum_cost(base, 500)
    assert two.capacity().remaining_calls == 498
    changed = base.model_copy(
        update={"ledger": base.ledger.model_copy(update={"path": "runs/other/fresh.db"})}
    )
    manifest["limits"]["variants"].append(changed.grant_sha256)
    data = json.dumps(manifest).encode()
    target.write_bytes(data)
    with pytest.raises(LedgerError):
        OpenAILedger(root, settings(changed))


def test_private_ca_binding(tmp_path: Path) -> None:
    import ssl

    from image_correction.outbound_tls import resolve_ca_bundle

    raw = copy.deepcopy(EXAMPLE["openai_vlm"])
    raw["tls_ca_bundle_file"] = "configs/trust.pem"
    block = OpenAIVlmSettings.model_validate(raw)
    paths = ProjectPaths(tmp_path)
    path = tmp_path / "configs/trust.pem"
    path.parent.mkdir()
    with pytest.raises(ValueError):
        block.registered(paths)
    path.write_bytes(b"invalid public fixture")
    with pytest.raises(ValueError):
        block.registered(paths)
    roots = ssl.create_default_context().get_ca_certs(binary_form=True)
    assert roots
    path.write_bytes(ssl.DER_cert_to_PEM_cert(roots[0]).encode())
    assert resolve_ca_bundle(paths, block.tls_ca_bundle_file) == path.resolve()
    verify, approved = block.reviewed_transport(paths)
    assert isinstance(verify, ssl.SSLContext)
    assert verify.verify_mode == ssl.CERT_REQUIRED and verify.check_hostname
    assert approved != block.grant_sha256
    assert len(roots) > 1
    path.write_bytes(ssl.DER_cert_to_PEM_cert(roots[1]).encode())
    assert block.reviewed_transport(paths)[1] != approved
    assert verify.get_ca_certs(binary_form=True) == [roots[0]]
    with pytest.raises(ValidationError):
        OpenAIVlmSettings.model_validate(raw | {"base_url": "http://127.0.0.1:8080/v1"})
    with pytest.raises(ValidationError):
        OpenAIVlmSettings.model_validate(raw | {"tls_ca_bundle_file": "../outside.pem"})


def test_linked_edit_scope_is_checked_without_enabling_dispatch(tmp_path: Path) -> None:
    # A complete grant can be staged for review before an adapter ships.
    raw = copy.deepcopy(EXAMPLE["openai_vlm"])
    raw["capability"]["vision"] = OTHER["capability.vision"]
    raw["window"]["role_limits"]["edit_verifier"] = 1
    raw["edit_verifier"] = {"reference_media": "source_candidate_only"}
    block = OpenAIVlmSettings.model_validate(raw)
    paths = ProjectPaths(tmp_path)
    target = paths.root / block.window.job_manifest_path
    target.parent.mkdir(parents=True)
    doc = _selector_manifest(block)
    job = {"mode": "edit", "original_sha256": ORIGINAL}
    doc["jobs"].append(job)
    receipts = ["1" * 64, "2" * 64]
    grant = dict(
        job,
        roles=["edit_verifier"],
        parent=doc["jobs"][0],
        transfers=[{"role": "edit_verifier", "receipts": receipts}],
    )
    doc["limits"]["grants"].append(grant)

    def pinned() -> OpenAIVlmSettings:
        data = json.dumps(doc).encode()
        target.write_bytes(data)
        raw["window"]["job_manifest_sha256"] = hashlib.sha256(data).hexdigest()
        return OpenAIVlmSettings.model_validate(raw)

    ledger = OpenAILedger(paths, pinned())
    assert set(ledger.jobs) == {("edit", ORIGINAL), ("generate", ORIGINAL)}
    assert ledger.jobs["edit", ORIGINAL].parent is not None
    edit = CallAdmission(
        role="edit_verifier",
        mode="edit",
        original_sha256=ORIGINAL,
        source_receipts=tuple(receipts),
    )
    with pytest.raises(LedgerError):
        ledger.dispatch(
            "edit",
            "job",
            ORIGINAL,
            "3" * 64,
            1,
            500,
            "read",
            AttemptIdentity(
                admission=edit, logical_id="read", ordinal=0, deadline=time.monotonic() + 100
            ),
        )
    assert ledger.capacity().remaining_calls == 500
    corruptions: list[dict[str, Any]] = [
        {"parent": dict(doc["jobs"][0], original_sha256="f" * 64)},
        {"transfers": []},
        {"mode": "generate"},
        {"roles": ["concept_select"]},
    ]
    for change in corruptions:
        doc["limits"]["grants"][1] = grant | change
        with pytest.raises(ValueError):
            pinned().registered(paths)


def test_role_scope_and_unknown_modes() -> None:
    assert len(ROLE_CONTRACTS) == 21
    assert set(ROLE_CONTRACTS) == ACTIVE_ROLES
    assert {
        "concept_select",
        "edit_concept_select",
        "reference_judge",
        "edit_planner",
        "merged_vlm",
        "reviewed_second_reader",
        "model_text_reader",
        "image_reader",
        "audit",
        "prompt_enhancement",
        "reference_verifier",
        "identity_judge",
        "edit_verifier",
        "generation_verifier",
        "count",
        "count_source",
        "generation_count",
        "sam_concept",
        "model_memory",
        "store_description",
        "mark_inventory",
    } == ACTIVE_ROLES
    for role, spec in ROLE_CONTRACTS.items():
        for mode in ("edit", "generate"):
            if mode in spec.modes:
                assert StageIdentity.model_validate({"mode": mode, "role": role}).role == role
            else:
                with pytest.raises(ValidationError):
                    StageIdentity.model_validate({"mode": mode, "role": role})
    with pytest.raises(ValidationError):
        StageIdentity.model_validate({"mode": "generate", "role": "concept_select\\u200b"})


# Fix round 1: allowances per reviewed variant inside one shared window.
def pinned_variants(
    root: Path, raws: list[dict[str, Any]], originals: tuple[str, ...] = (ORIGINAL,)
) -> list[OpenAIVlmSettings]:
    """Settings of every variant, all approved by one manifest over ``originals``."""
    blocks = [OpenAIVlmSettings.model_validate(raw) for raw in raws]
    jobs = [{"mode": "generate", "original_sha256": original} for original in originals]
    grants = [dict(job, roles=["concept_select"], parent=None, transfers=[]) for job in jobs]
    doc = {
        "schema": "openai-vlm-jobs-v2",
        "authorizing_decision": blocks[0].window.authorizing_decision,
        "limits": {"variants": [block.grant_sha256 for block in blocks], "grants": grants},
        "jobs": jobs,
    }
    data = json.dumps(doc).encode()
    target = root / blocks[0].window.job_manifest_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    pin = {"job_manifest_sha256": hashlib.sha256(data).hexdigest()}
    return [OpenAIVlmSettings.model_validate(raw | {"window": raw["window"] | pin}) for raw in raws]


def variant_raws(**window: Any) -> list[dict[str, Any]]:
    raws = [copy.deepcopy(EXAMPLE["openai_vlm"]) for _ in range(2)]
    raws[1]["reasoning_effort"] = "high"
    for raw in raws:
        raw["window"].update(window)
    return raws


def reserve(
    ledger: OpenAILedger, word: str, ordinal: int = 0, original: str = ORIGINAL, job: str = "job"
) -> str:
    """One wire attempt with the ids the provider builds, equal for every variant."""
    identity = AttemptIdentity(
        admission=CallAdmission(role="concept_select", mode="generate", original_sha256=original),
        logical_id=word,
        ordinal=ordinal,
        deadline=time.monotonic() + 100,
    )
    return ledger.dispatch(
        f"{job}-{word}-{ordinal}", job, original, "1" * 64, 3, 500, word, identity
    )


def test_each_variant_has_the_full_allowance_of_one_job(tmp_path: Path) -> None:
    blocks = pinned_variants(tmp_path, variant_raws())
    ledgers = [OpenAILedger(ProjectPaths(tmp_path), block) for block in blocks]
    for used, ledger in enumerate(ledgers):
        assert ledger.reservations("job") == 0
        for word in ("a", "b", "c"):
            reserve(ledger, word)
            with pytest.raises(LedgerError):  # the ordinal follows this variant's own attempts
                reserve(ledger, word, 2)
            reserve(ledger, word, 1)
        with pytest.raises(JobLimitError):
            reserve(ledger, "d")
        assert ledger.reservations("job") == 6
        assert ledger.capacity().remaining_calls == 500 - 6 * (used + 1)
    assert ledgers[0].reservations("job") == 6
    assert ledgers[0].capacity() == ledgers[1].capacity()
    hold = maximum_cost(blocks[0], 500)
    assert ledgers[0].capacity().remaining_usd == Fraction("116.02") - 12 * hold


def test_pick_limit_counts_within_the_variant(tmp_path: Path) -> None:
    first, second = (
        OpenAILedger(ProjectPaths(tmp_path), block)
        for block in pinned_variants(tmp_path, variant_raws())
    )
    for word in ("a", "b", "c"):
        reserve(first, word)
    with pytest.raises(JobLimitError):  # three picks, although three attempts are left
        reserve(first, "d")
    reserve(second, "a")
    with pytest.raises(JobLimitError):  # another job id names the same prompt
        reserve(first, "d", job="alias")
    with pytest.raises(LedgerError):  # one job id never names two prompts
        reserve(second, "a", original="f" * 64)


@pytest.mark.parametrize("last", [0, 1])
@pytest.mark.parametrize("bound", ["calls", "usd"])
def test_window_total_is_shared_whichever_variant_asks(
    tmp_path: Path, bound: str, last: int
) -> None:
    raws = variant_raws()
    hold = float(maximum_cost(OpenAIVlmSettings.model_validate(raws[0]), 500))
    limit = {"max_window_calls": 7} if bound == "calls" else {"max_window_usd": hold * 7.5}
    originals = tuple(str(index) * 64 for index in range(4))
    blocks = pinned_variants(tmp_path, variant_raws(**limit), originals)
    ledgers = [OpenAILedger(ProjectPaths(tmp_path), block) for block in blocks]
    for index in range(7):
        # Few attempts per prompt, so only the shared window can refuse.
        reserve(ledgers[index % 2], "a", original=originals[index // 2], job=f"job-{index // 2}")
    with pytest.raises(CallsExhaustedError if bound == "calls" else DollarsExhaustedError) as full:
        reserve(ledgers[last], "b", original=originals[0], job="job-0")
    assert not isinstance(full.value, JobLimitError)
    assert ledgers[last].capacity().remaining_calls == (0 if bound == "calls" else 493)


def test_second_variant_repeats_job_and_keyword_through_the_provider(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    adapter = build_provider(tmp_path, monkeypatch)
    root = tmp_path / "comparison"
    root.mkdir()
    # Response ids come from one server and stay unique over all variants.
    calls = mock_sdk(monkeypatch, [{"id": "reply-low"}, {"id": "reply-high"}, {"id": "reply-high"}])
    for block in pinned_variants(root, variant_raws()):
        adapter._settings = block
        adapter._ledger = OpenAILedger(ProjectPaths(root), block)
        # The selector reads a held job as a resumed one and would skip every keyword.
        assert asyncio.run(adapter.reservations("job")) == 0
        assert asyncio.run(ask(adapter, ReplyCapture()))
        assert asyncio.run(adapter.reservations("job")) == 1
    assert [call["reasoning"]["effort"] for call in calls] == ["low", "high"]
    with pytest.raises(PlannerProviderError):
        asyncio.run(ask(adapter, ReplyCapture(), "replayed-response"))
    assert adapter._ledger.capacity().remaining_calls == 497


def test_resume_count_is_scoped_to_the_stage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A second role is a labelled test double. The manifest, grants and ledger are real."""
    from image_correction import openai_vlm_settings as registry
    from image_correction.openai_vlm_settings import Registration, StageContract

    class ReaderDouble:
        schemas: tuple[dict[str, Any], ...] = ()

        def __call__(self, request: ProviderRequest, admission: CallAdmission) -> StageContract:
            raise AssertionError("the ledger never loads or calls a codec")

    reader = "reviewed_second_reader"
    monkeypatch.setattr(
        registry,
        "REGISTRY",
        dict(registry.REGISTRY)
        | {reader: Registration("reviewed_second_reader", lambda _: ReaderDouble())},
    )
    raw = copy.deepcopy(EXAMPLE["openai_vlm"])
    raw["window"].update(role_limits={"concept_select": 3, reader: 3}, max_calls_per_job=4)
    block = OpenAIVlmSettings.model_validate(raw)
    generation = {"mode": "generate", "original_sha256": ORIGINAL}
    edit = {"mode": "edit", "original_sha256": "a" * 64}
    document = {
        "schema": "openai-vlm-jobs-v2",
        "authorizing_decision": block.window.authorizing_decision,
        "limits": {
            "variants": [block.grant_sha256],
            "grants": [
                dict(generation, roles=["concept_select", reader], parent=None, transfers=[]),
                dict(edit, roles=[reader], parent=generation, transfers=[]),
            ],
        },
        "jobs": [generation, edit],
    }
    target = tmp_path / block.window.job_manifest_path
    target.parent.mkdir(parents=True)
    target.write_bytes(json.dumps(document).encode())
    raw["window"]["job_manifest_sha256"] = hashlib.sha256(target.read_bytes()).hexdigest()
    block = OpenAIVlmSettings.model_validate(raw)

    def opened(role: str, job: dict[str, str]) -> OpenAILedger:
        stage = StageIdentity.model_validate({"role": role, "mode": job["mode"]})
        return OpenAILedger(ProjectPaths(tmp_path), block, stage=stage)

    selector = opened("concept_select", generation)
    reads = opened(reader, generation)
    edit_reads = opened(reader, edit)

    def send(ledger: OpenAILedger, job: dict[str, str], word: str) -> None:
        admission = CallAdmission(
            role=ledger.stage.role, mode=ledger.stage.mode, original_sha256=job["original_sha256"]
        )
        attempt = AttemptIdentity(
            admission=admission, logical_id=word, ordinal=0, deadline=time.monotonic() + 100
        )
        ledger.dispatch(word, "job", job["original_sha256"], "1" * 64, None, 500, word, attempt)

    def seen() -> list[int]:
        return [ledger.reservations("job") for ledger in (selector, reads, edit_reads)]

    send(reads, generation, "read-1")
    send(reads, generation, "read-2")
    assert seen() == [0, 2, 0]  # an earlier stage is no resumed selector run
    send(selector, generation, "pick")
    send(edit_reads, edit, "edit-read")  # the same role in the linked edit is another stage
    assert seen() == [1, 2, 1]

    # The job cap, the call pool and the dollars still count every stage.
    with pytest.raises(JobLimitError):
        send(selector, generation, "second-pick")
    hold = maximum_cost(block, 500)
    assert selector.capacity() == reads.capacity() == edit_reads.capacity()
    assert selector.capacity().remaining_calls == 496
    assert selector.capacity().remaining_usd == Fraction("116.02") - 4 * hold


def test_ledger_from_before_variant_counting_is_refused(tmp_path: Path) -> None:
    (block, _) = pinned_variants(tmp_path, variant_raws())
    paths = ProjectPaths(tmp_path)
    ledger = OpenAILedger(paths, block)
    reserve(ledger, "a")
    with ledger._transaction() as db:
        # Rebuild the former table: no variant in the key and no layout number.
        sql = db.execute("SELECT sql FROM sqlite_master WHERE name='openai_attempts'").fetchone()[0]
        assert "UNIQUE(variant, mode" in sql
        rows = db.execute("SELECT * FROM openai_attempts").fetchall()
        db.execute("DROP TABLE openai_attempts")
        db.execute(sql.replace("UNIQUE(variant, mode", "UNIQUE(mode"))
        marks = ",".join("?" * len(rows[0]))
        db.execute(f"INSERT INTO openai_attempts VALUES ({marks})", rows[0])
        db.execute("PRAGMA user_version=0")
    before = ledger.path.read_bytes()
    with pytest.raises(LedgerError, match="predates per-variant counting"):
        OpenAILedger(paths, block)
    assert ledger.path.read_bytes() == before


def advice_target(*rows: tuple[str, str], ceiling: float = 30.0) -> tuple[float, float] | None:
    """The loop time just before the call and the target that ``retry_at`` derives."""

    async def check() -> tuple[float, float] | None:
        before = asyncio.get_running_loop().time()
        target = retry_at(httpx2.Response(429, headers=list(rows)), ceiling)
        return None if target is None else (before, target)

    return asyncio.run(check())


def advice(*rows: tuple[str, str], ceiling: float = 30.0) -> float | None:
    """The wait that ``retry_at`` derives, measured from just before the call."""

    window = advice_target(*rows, ceiling=ceiling)
    return None if window is None else window[1] - window[0]


@pytest.mark.parametrize(
    "seconds,millis,wait",
    [
        ("2", "1840", 2.0),
        ("2", "2000", 2.0),
        ("2", "2999", 2.999),
        ("0", "0", 0.0),
        ("30", "29001", 30.0),
        ("2", "3000", None),
        ("2", "1000", None),
        ("0", "20000", None),
        ("30", "30001", None),  # they agree, but the longer one is above the ceiling
        ("31", "30500", None),
        ("2", "oops", None),
        ("oops", "2000", None),
    ],
)
def test_retry_hints_must_agree(seconds: str, millis: str, wait: float | None) -> None:
    for rows in (
        (("Retry-After", seconds), ("retry-after-ms", millis)),
        (("retry-after-ms", millis), ("Retry-After", seconds)),
    ):
        window = advice_target(*rows)
        if wait is None:
            assert window is None
        else:
            # Compare targets, not waits: float addition is monotonic, so a later clock reading
            # plus the same wait is never below ``before + wait``. Subtracting would round.
            assert window is not None
            before, target = window
            assert before + wait <= target < before + wait + 0.5


def test_repeated_hint_is_refused_beside_an_agreeing_one() -> None:
    pair = (("Retry-After", "2"), ("retry-after-ms", "1840"))
    assert advice(*pair) is not None
    assert advice(*pair, pair[0]) is None and advice(*pair, pair[1]) is None


@given(seconds=st.integers(0, 40), millis=st.integers(0, 40_000), ceiling=st.floats(0.001, 40.0))
def test_property_two_hints_use_the_longer_within_the_ceiling(
    seconds: int, millis: int, ceiling: float
) -> None:
    got = advice(("Retry-After", str(seconds)), ("retry-after-ms", str(millis)), ceiling=ceiling)
    longer = max(seconds, millis / 1000)
    if abs(seconds - millis / 1000) < 1 and longer <= ceiling:
        assert got is not None and got >= longer - 1e-6
    else:
        assert got is None


@pytest.mark.parametrize("ordinal", [0, 1])
def test_agreeing_hints_never_wait_past_the_deadline(
    provider: OpenAIVlmProvider, monkeypatch: pytest.MonkeyPatch, ordinal: int
) -> None:
    calls = mock_sdk(monkeypatch, [429, {}])
    send = httpx2.AsyncHTTPTransport.handle_async_request
    waits: list[float] = []

    async def both(transport: Any, request: httpx2.Request) -> httpx2.Response:
        response = await send(transport, request)
        if response.status_code == 429:
            response.headers.update({"Retry-After": "20", "retry-after-ms": "19500"})
        return response

    async def pause(delay: float) -> None:
        waits.append(delay)
        raise asyncio.CancelledError()

    monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", both)
    monkeypatch.setattr(asyncio, "sleep", pause)

    async def run() -> None:
        await provider.complete(
            request_for(provider),
            lambda value: value,
            job_id="job",
            deadline=asyncio.get_running_loop().time() + (10 if ordinal == 0 else 200),
            role_cap=3,
            seen=ReplyCapture(),
        )

    with pytest.raises(PlannerProviderError if ordinal == 0 else asyncio.CancelledError):
        asyncio.run(run())
    assert len(calls) == 1 and len(waits) == ordinal
    assert all(19 < delay <= 20 for delay in waits)


def edit_grant(roles: tuple[str, ...], *transfers: tuple[str, tuple[str, ...]]) -> JobGrant:
    return JobGrant.model_validate(
        {
            "mode": "edit",
            "original_sha256": ORIGINAL,
            "roles": roles,
            "parent": None,
            "transfers": [{"role": role, "receipts": receipts} for role, receipts in transfers],
        }
    )


def test_text_role_in_a_mixed_grant_sends_no_image() -> None:
    pair = ("1" * 64, "2" * 64)
    mixed = edit_grant(("reviewed_second_reader", "edit_verifier"), ("edit_verifier", pair))
    alone = edit_grant(("reviewed_second_reader",))
    block = OpenAIVlmSettings.model_validate(EXAMPLE["openai_vlm"])
    request = ProviderRequest("offline", "r1", "sys", "user", {})

    def scope(role: str, receipts: tuple[str, ...]) -> CallAdmission:
        return CallAdmission.model_validate(
            {
                "role": role,
                "mode": "edit",
                "original_sha256": ORIGINAL,
                "source_receipts": receipts,
            }
        )

    for grant in (mixed, alone):
        assert grant.receipts("reviewed_second_reader") == ()
        assert wire_input(request, block, scope("reviewed_second_reader", ()), grant) == "user"
        with pytest.raises(ValueError):  # another role's receipts are no consent for this one
            wire_input(request, block, scope("reviewed_second_reader", pair), grant)
    assert mixed.receipts("edit_verifier") == pair
    with pytest.raises(ValueError):
        wire_input(request, block, scope("edit_verifier", ()), mixed)


@pytest.mark.parametrize(
    "roles,transfers",
    [
        (("reviewed_second_reader",), [("reviewed_second_reader", ("1" * 64,))]),
        (("reviewed_second_reader",), [("edit_verifier", ("1" * 64, "2" * 64))]),
        (("edit_verifier",), []),
        (("edit_verifier",), [("edit_verifier", ("1" * 64,))]),
        (("audit", "edit_verifier"), [("edit_verifier", ("1" * 64, "2" * 64))]),
        (("audit",), [("audit", ("1" * 64,)), ("audit", ("1" * 64,))]),
        (("edit_planner",), [("edit_planner", ())]),
    ],
)
def test_role_transfers_match_the_role_contract(
    roles: tuple[str, ...], transfers: list[tuple[str, tuple[str, ...]]]
) -> None:
    with pytest.raises(ValidationError):
        edit_grant(roles, *transfers)


def test_refused_open_leaves_the_right_ledger_usable(tmp_path: Path) -> None:
    (block, _) = pinned_variants(tmp_path, variant_raws())
    paths = ProjectPaths(tmp_path)
    ledger = OpenAILedger(paths, block)
    reserve(ledger, "a")
    keep = tmp_path / "keep"
    shutil.copyfile(ledger.path, keep)
    ledger.path.unlink()
    ledger._anchor.unlink()
    with pytest.raises(LedgerError):  # the window witness refuses a fresh counter
        OpenAILedger(paths, block)
    assert not ledger._anchor.exists()
    shutil.copyfile(keep, ledger.path)
    restored = OpenAILedger(paths, block)
    assert restored.capacity().remaining_calls == 499
    assert restored._anchor.read_bytes() == restored._pin


@pytest.mark.skipif(os.name != "nt", reason="only Windows resolution keeps an extended prefix")
def test_folder_created_during_resolution_is_no_redirect(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (block, _) = pinned_variants(tmp_path, variant_raws())
    paths = ProjectPaths(tmp_path)
    folder = (paths.root / block.ledger.path).parent
    real = ntpath._getfinalpathname  # type: ignore[attr-defined]

    def lookup(path: str) -> Any:
        try:
            return real(path)
        except OSError:
            # The other process creates the folder between the two system calls of one resolve.
            folder.mkdir(exist_ok=True)
            raise

    monkeypatch.setattr(ntpath, "_getfinalpathname", lookup)
    assert str(paths.resolve(block.ledger.path)).startswith("\\\\?\\")
    folder.rmdir()
    ledger = OpenAILedger(paths, block)
    assert ledger.path == paths.root / block.ledger.path
    assert ledger.capacity().remaining_calls == 500


def test_concurrent_first_open_of_a_missing_folder(tmp_path: Path) -> None:
    from concurrent.futures import ThreadPoolExecutor

    raws = variant_raws()
    for raw in raws:
        raw["ledger"]["busy_timeout_ms"] = 60_000
    blocks = pinned_variants(tmp_path, raws)
    paths = ProjectPaths(tmp_path)
    assert not (tmp_path / "runs").exists()
    gate = threading.Barrier(4)

    def start(index: int) -> OpenAILedger:
        gate.wait()
        return OpenAILedger(paths, blocks[index % 2])

    with ThreadPoolExecutor(max_workers=4) as pool:
        ledgers = list(pool.map(start, range(4)))
    assert len({ledger._instance for ledger in ledgers}) == 1
    reserve(ledgers[0], "a")
    assert [ledger.capacity().remaining_calls for ledger in ledgers] == [499] * 4


def test_busy_ledger_says_try_again(tmp_path: Path) -> None:
    raws = variant_raws()
    raws[0]["ledger"]["busy_timeout_ms"] = 20
    (block, _) = pinned_variants(tmp_path, raws)
    paths = ProjectPaths(tmp_path)
    with (
        OpenAILedger(paths, block)._transaction(),
        pytest.raises(LedgerError, match="busy, try again"),
    ):
        OpenAILedger(paths, block)
    assert OpenAILedger(paths, block).capacity().remaining_calls == 500


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "[::1]"])
def test_loopback_https_needs_an_explicit_bundle(host: str) -> None:
    raw = EXAMPLE["openai_vlm"] | {"base_url": f"https://{host}:8443/v1"}
    with pytest.raises(ValidationError, match="requires tls_ca_bundle_file"):
        OpenAIVlmSettings.model_validate(raw)
    assert OpenAIVlmSettings.model_validate(raw | {"tls_ca_bundle_file": "configs/ca.pem"})


@pytest.mark.parametrize("case", ["refused", "busy", "committed"])
def test_deadline_passed_at_the_ledger_is_a_deadline(
    provider: OpenAIVlmProvider, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    calls = mock_sdk(monkeypatch, [])
    dispatch, unlimited = provider._ledger.dispatch, asyncio.timeout

    def late(*args: Any, **kwargs: Any) -> str:
        """Outlast the deadline before, during or after the reservation."""
        owner = dispatch(*args, **kwargs) if case == "committed" else ""
        time.sleep(max(0.0, args[-1].deadline - time.monotonic()) + 0.02)
        if case == "busy":
            raise LedgerError("ledger is busy, try again")
        return owner or dispatch(*args, **kwargs)

    monkeypatch.setattr(provider._ledger, "dispatch", late)
    # The ledger answers before the loop's own timer fires.
    monkeypatch.setattr(asyncio, "timeout", lambda _: unlimited(None))

    async def run() -> None:
        await provider.complete(
            request_for(provider),
            lambda value: value,
            job_id="job",
            deadline=asyncio.get_running_loop().time() + 3,
            role_cap=3,
            seen=ReplyCapture(),
        )

    with pytest.raises(PlannerProviderError) as caught:
        asyncio.run(run())
    assert str(caught.value.outcome) == "deadline_exceeded" and not caught.value.request_sent
    assert not calls
    assert provider._ledger.capacity().remaining_calls == (499 if case == "committed" else 500)


def test_ledger_refusal_before_the_deadline_stays_a_setup_error(
    provider: OpenAIVlmProvider, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = mock_sdk(monkeypatch, [])

    def refuse(*_: Any, **__: Any) -> str:
        raise LedgerError()

    monkeypatch.setattr(provider._ledger, "dispatch", refuse)
    with pytest.raises(ProviderSetupError):
        asyncio.run(ask(provider, ReplyCapture()))
    assert not calls


@pytest.mark.parametrize(
    "api,digest",
    [
        ("responses", "1785b8cb64a2045d4c7ed2fb39096cd2273c44b92ff4a00929b499f2db1d0cd7"),
        ("chat_completions", "ef7381abec12e16d416f84b24251610115d7076dde80ec5533bbe7bce3587102"),
    ],
)
def test_selector_wire_digest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, api: str, digest: str
) -> None:
    adapter = build_provider(tmp_path, monkeypatch, wire_api=api)
    calls = mock_sdk(monkeypatch, [{}], chat=api == "chat_completions")
    asyncio.run(ask(adapter, ReplyCapture()))
    raw = json.dumps(calls[0], sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    assert hashlib.sha256(raw.encode()).hexdigest() == digest


def test_closed_flow_matrix() -> None:
    from image_correction.openai_vlm_settings import registered_stage

    for role, spec in ROLE_CONTRACTS.items():
        modes = {"generate", "edit"}
        if role in (
            "concept_select",
            "generation_verifier",
            "reference_verifier",
            "identity_judge",
            "store_description",
            "generation_count",
            "model_memory",
        ):
            modes = {"generate"}
        if role in (
            "audit",
            "edit_verifier",
            "count",
            "count_source",
            "edit_concept_select",
            "reference_judge",
            "sam_concept",
            "mark_inventory",
        ):
            modes = {"edit"}
        assert spec.modes == modes
        for mode in ("generate", "edit"):
            if role in ACTIVE_ROLES and mode in spec.modes:
                stage = registered_stage(role, mode)
                assert stage.role == role and stage.mode == mode
            else:
                with pytest.raises(ValueError):
                    registered_stage(role, mode)


@given(st.text(), st.sampled_from(["generate", "edit", "Generate", "generate "]))
def test_activation_intersection(suffix: str, mode: str) -> None:
    from image_correction.openai_vlm_settings import registered_stage

    role = "concept_select" + suffix
    if suffix == "" and mode == "generate":
        assert registered_stage(role, mode).role == role
    else:
        with pytest.raises(ValueError):
            registered_stage(role, mode)


def test_reader_schema_projection() -> None:
    from image_correction.model_text_contract import ReadingReply
    from image_correction.reader_judges import _validate_reader_payload

    schema = ReadingReply.model_json_schema()
    original = copy.deepcopy(schema)
    fmt = strict_format(schema, "model_text_reader")
    assert schema == original and fmt["name"] == "model_text_reader"
    text = json.dumps(fmt["schema"])
    assert all(word not in text for word in ("$ref", "$defs", "title", "maxItems", "minLength"))
    row = fmt["schema"]["properties"]["fields"]["items"]
    assert row["required"] == list(row["properties"])
    assert row["properties"]["outside_roster"] == {"anyOf": [{"type": "boolean"}, {"type": "null"}]}
    assert row["properties"]["indexes"]["items"]["properties"]["index"]["minimum"] == 1
    reply = {
        "request_sha256": ORIGINAL,
        "binding_sha256": ORIGINAL,
        "fields": [{"field_id": "", "presence": "unknown", "outside_roster": None, "indexes": []}],
    }
    with pytest.raises(ValueError):
        _validate_reader_payload(reply, schema)


@given(st.text(min_size=1), st.integers(min_value=0), st.booleans())
def test_projection_is_closed(field: str, minimum: int, bound: bool) -> None:
    item = {"type": "string", "minLength": minimum, "description": "annotation"}
    node: dict[str, Any] = {"type": "array", "items": item}
    if bound:
        node["maxItems"] = minimum
    original = {
        "type": "object",
        "required": [field],
        "additionalProperties": False,
        "properties": {field: node},
    }
    wire = strict_format(original, "reviewed_second_reader")["schema"]
    assert wire["properties"][field]["items"] == {"type": "string"}
    assert ("maxItems" in wire["properties"][field]) == bound
    assert strict_format(wire, "reviewed_second_reader")["schema"] == wire
    assert item["minLength"] == minimum
    with pytest.raises(ValueError):
        strict_format(original | {"oneOf": [node]})
    with pytest.raises(ValueError):
        strict_format(original | {"required": []})


def test_codec_load_refuses_unsupported_schema() -> None:
    from types import SimpleNamespace

    from image_correction.openai_vlm_settings import Registration

    nodes: tuple[dict[str, Any], ...] = (
        {"type": "string", "minLength": True},
        {"type": "array", "items": {}, "uniqueItems": True},
        {"type": "object", "additionalProperties": True},
        {"$ref": "#/$defs/A"},
        {"$ref": "https://invalid.invalid"},
        {"type": "string", "enum": [False]},
        {"anyOf": []},
        {"type": "string", "pattern": False},
        {"not": {}},
    )
    for node in nodes:
        root = {
            "type": "object",
            "required": ["a"],
            "properties": {"a": node},
            "additionalProperties": False,
        }
        bad = Registration("model_text_reader", lambda settings: settings)
        with pytest.raises(ValueError):
            bad.checked(SimpleNamespace(schemas=(root,)))
    with pytest.raises(ValueError):
        strict_format(
            root
            | {"$defs": {"A": {"$ref": "#/$defs/A"}}, "properties": {"a": {"$ref": "#/$defs/A"}}}
        )


def test_denied_stage_never_loads_key(
    provider: OpenAIVlmProvider, monkeypatch: pytest.MonkeyPatch
) -> None:
    reads: list[bool] = []
    monkeypatch.setattr(type(provider._loader), "load", lambda *_: reads.append(True))
    calls = mock_sdk(monkeypatch, [])
    req = request_for(provider)
    identity = req.identity
    assert identity is not None

    async def run() -> None:
        for changes in (
            {"stage": StageBinding("concept_select ", "generate")},
            {"stage": StageBinding("concept_select", "edit")},
            {"stage": StageBinding("audit", "edit")},
            {"original_sha256": "f" * 64},
            {"source_receipts": ("0" * 64,)},
        ):
            forged = replace(identity, **changes)
            with pytest.raises(ProviderSetupError):
                await provider.complete(
                    replace(req, identity=forged),
                    dict,
                    job_id="job",
                    deadline=time.monotonic() + 100,
                    role_cap=None,
                    seen=ReplyCapture(),
                )

    asyncio.run(run())
    assert not reads and not calls
    assert provider._ledger.capacity().remaining_calls == 500


@pytest.mark.parametrize("api", ["responses", "chat_completions"])
@pytest.mark.parametrize("invalid", [False, True])
def test_offline_reader_codec(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, api: str, invalid: bool
) -> None:
    """Exercise the real path with a test-only registration and synthetic reviewed grant."""
    from image_correction import openai_vlm_settings as registry
    from image_correction.openai_vlm_provider import openai_provider_from_settings
    from image_correction.openai_vlm_settings import Registration, StageContract
    from image_correction.vlm_providers import ProviderBuild

    role = "reviewed_second_reader"
    schema = {
        "type": "object",
        "additionalProperties": False,
        "required": ["relations", "reason"],
        "properties": {
            "relations": {
                "type": "object",
                "additionalProperties": False,
                "required": ["C1"],
                "properties": {"C1": {"type": "string", "enum": ["same"]}},
            },
            "reason": {"type": "string", "minLength": 1},
        },
    }
    checks: list[str] = []

    class ReaderDouble:
        schemas = (schema,)

        def __call__(self, request: ProviderRequest, admission: CallAdmission) -> StageContract:
            def semantic(reply: Any) -> None:
                if invalid or reply["reason"] != "ok":
                    raise ValueError("wrong evidence")
                checks.append(admission.role)

            return StageContract("r1", "sys", schema, (), semantic)

    registration = Registration("reviewed_second_reader", lambda _: ReaderDouble())
    monkeypatch.setattr(registry, "REGISTRY", dict(registry.REGISTRY) | {role: registration})
    raw = profile()
    raw["openai_vlm"]["wire_api"] = api
    settings = RuntimeSettings.model_validate(raw)
    block = settings.openai_vlm
    assert block is not None
    build = ProviderBuild(
        model_id=block.model,
        call_prefix="fixture",
        arm_role=role,
        window_key=block.window.authorizing_decision,
        backend_role=role,
        stage_identity=StageBinding(role, "generate"),
    )
    resolved = SimpleNamespace(settings=settings, project_paths=ProjectPaths(tmp_path))
    with pytest.raises(ProviderSetupError):
        openai_provider_from_settings(resolved, build)
    # Labelled profile double for a role whose production leaf is still closed.
    window = block.window.model_copy(update={"role_limits": {role: 1}})
    block = block.model_copy(update={"window": window})
    document = _selector_manifest(block)
    document["limits"]["grants"][0]["roles"] = [role]
    manifest = tmp_path / window.job_manifest_path
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_bytes(json.dumps(document).encode())
    pin = hashlib.sha256(manifest.read_bytes()).hexdigest()
    block = block.model_copy(
        update={"window": window.model_copy(update={"job_manifest_sha256": pin})}
    )
    assert block.registered(ProjectPaths(tmp_path))[("generate", ORIGINAL)].roles == (role,)
    bindings = settings.vlm_role_backends
    assert bindings is not None
    selector = bindings.concept_select
    resolved.settings = settings.model_copy(
        update={
            "openai_vlm": block,
            "vlm_role_backends": bindings.model_copy(
                update={role: selector, "concept_select": None}
            ),
        }
    )
    for wrong in (
        replace(build, backend_role="concept_select"),
        replace(build, arm_role="concept_select"),
        replace(build, model_id="alias"),
        replace(build, stage_identity=StageBinding(role, "edit")),
    ):
        if wrong.stage_identity == StageBinding(role, "edit"):
            denied = openai_provider_from_settings(resolved, wrong)
            assert (
                denied.admission_refusal(allow_cloud=True, original_prompt_sha256=ORIGINAL)
                is not None
            )
        else:
            with pytest.raises(ProviderSetupError):
                openai_provider_from_settings(resolved, wrong)
    adapter = openai_provider_from_settings(resolved, build)
    assert adapter.admission_refusal(allow_cloud=True, original_prompt_sha256=ORIGINAL) is None
    monkeypatch.setattr(type(adapter._loader), "load", lambda *_: SimpleNamespace(value=DUMMY))
    calls = mock_sdk(monkeypatch, [{}], chat=api == "chat_completions")
    identity = adapter.bind_transfers(job_id="job", produced={})
    request = ProviderRequest("offline", "r1", "sys", "text", schema, identity=identity)
    admission = adapter._original.get()
    assert admission is not None

    async def send() -> None:
        await adapter.complete(
            request,
            dict,
            job_id="job",
            deadline=time.monotonic() + 100,
            role_cap=1,
            seen=ReplyCapture(),
        )

    if invalid:
        with pytest.raises(PlannerProviderError):
            asyncio.run(send())
        assert checks == []
    else:
        asyncio.run(send())
        assert checks == [role]
    fmt = (
        calls[0]["text"]["format"]
        if api == "responses"
        else calls[0]["response_format"]["json_schema"]
    )
    assert fmt["name"] == role and fmt["strict"]
    assert adapter._ledger.capacity().remaining_calls == 499
    if invalid:
        window_usd = Fraction(str(block.window.max_window_usd))
        assert adapter._ledger.capacity().remaining_usd == (
            window_usd - maximum_cost(block, block.max_output_tokens)
        )


@pytest.mark.parametrize("api", ["responses", "chat_completions"])
def test_runtime_source_scope(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, api: str) -> None:
    """The stage and composition are doubles. The manifest, grant, transport and ledger are real."""
    from contextlib import nullcontext
    from io import BytesIO

    from PIL import Image

    from image_correction import openai_vlm_settings as registry
    from image_correction.audit_receipt import (
        GeneratedSourceDispatch,
        GeneratedSourceProof,
        LiveGeneratedSource,
    )
    from image_correction.openai_vlm_provider import StageImage
    from image_correction.openai_vlm_settings import JobKey, Registration, StageContract

    role = "edit_verifier"
    stream = BytesIO()
    Image.new("RGB", (10, 11), "green").save(stream, format="PNG")
    source = ProviderImage("source", "image/png", stream.getvalue())
    candidate = replace(source, label="candidate")
    parent = JobKey(mode="generate", original_sha256=ORIGINAL)
    child = JobKey(mode="edit", original_sha256="a" * 64)
    parent_data = parent.model_dump()
    child_data = child.model_dump()
    raw = copy.deepcopy(EXAMPLE["openai_vlm"])
    raw["wire_api"] = api
    raw["capability"]["vision"] = OTHER["capability.vision"]
    raw["window"]["role_limits"][role] = 1
    raw[role] = {"reference_media": "source_candidate_only"}
    block = OpenAIVlmSettings.model_validate(raw)
    scope = dict(
        child_data,
        roles=[role],
        parent=parent_data,
        transfers=[{"role": role, "receipts": [{"runtime": "source"}, {"runtime": "candidate"}]}],
    )
    for bad in (
        {"parent": None},
        {
            "transfers": [
                {"role": role, "receipts": [{"runtime": "candidate"}, {"runtime": "source"}]}
            ]
        },
        {
            "transfers": [
                {"role": role, "receipts": [{"runtime": "source"}, {"runtime": "unknown"}]}
            ]
        },
        {
            "transfers": [
                {"role": role, "receipts": [{"runtime": "source"}, {"runtime": "reference"}]}
            ]
        },
    ):
        with pytest.raises(ValidationError):
            JobGrant.model_validate(scope | bad)

    document = _selector_manifest(block)
    document["limits"]["grants"].append(scope)
    document["jobs"].append(child_data)
    target = tmp_path / block.window.job_manifest_path
    target.parent.mkdir(parents=True)
    target.write_bytes(json.dumps(document).encode())
    raw["window"]["job_manifest_sha256"] = hashlib.sha256(target.read_bytes()).hexdigest()
    block = OpenAIVlmSettings.model_validate(raw)
    paths = ProjectPaths(tmp_path)
    stage = StageIdentity.model_validate({"mode": "edit", "role": role})
    without_role = {name: item for name, item in registry.REGISTRY.items() if name != role}
    with monkeypatch.context() as unregistered:
        unregistered.setattr(registry, "REGISTRY", without_role)
        with pytest.raises(ValueError):
            OpenAILedger(paths, block, stage=stage)

    schema = {
        "type": "object",
        "required": ["ok"],
        "additionalProperties": False,
        "properties": {"ok": {"type": "boolean"}},
    }

    class VerifierDouble:
        schemas: tuple[dict[str, Any], ...] = (schema,)

        def __call__(self, request: ProviderRequest, admission: CallAdmission) -> StageContract:
            def semantic(reply: Mapping[str, Any]) -> None:
                dict(reply)

            images = ("source", "candidate")
            return StageContract("fixture", "sys", request.schema, images, semantic)

    monkeypatch.setattr(
        registry,
        "REGISTRY",
        dict(registry.REGISTRY) | {role: Registration("edit_verifier", lambda _: VerifierDouble())},
    )
    ledger = OpenAILedger(paths, block, stage=stage)
    from image_correction.secrets import SecretLoader

    adapter = OpenAIVlmProvider(ledger, SecretLoader(paths), VerifierDouble(), "offline")
    proof = GeneratedSourceProof(
        "job", hashlib.sha256(source.data).hexdigest(), "producer", parent.original_sha256
    )
    owner = LiveGeneratedSource(proof, lambda _: True, lambda *_: nullcontext(True))
    record = StageImage("job", parent, "source", 0, source, generated_source=owner)
    second = StageImage("job", child, "candidate", 1, candidate)

    def consent() -> None:
        assert (
            adapter.admission_refusal(
                allow_cloud=True, original_prompt_sha256=child.original_sha256
            )
            is None
        )

    for bad_pair in (
        {0: record},
        {0: record, 1: second, 2: second},
        {0: record, 1: replace(second, job_id="alien")},
        {0: replace(record, origin=child), 1: second},
        {0: record, 1: replace(second, origin=parent)},
        {0: second, 1: record},
        {0: record, 1: replace(second, index=0)},
        {0: record, 1: replace(second, kind="source")},
        # A parent's picture without a way to ask its producer again never binds.
        {0: replace(record, generated_source=None), 1: second},
        {0: replace(record, generated_source=replace(owner, guard=None)), 1: second},
        {
            0: replace(
                record,
                generated_source=replace(owner, proof=replace(proof, correction_job_id="alien")),
            ),
            1: second,
        },
        {0: record, 1: replace(second, generated_source=owner)},
    ):
        consent()
        with pytest.raises(ProviderSetupError):
            adapter.bind_transfers(job_id="job", produced=bad_pair)
        assert adapter._original.get() is None
    consent()
    identity = adapter.bind_transfers(job_id="job", produced={0: record, 1: second})
    admitted = adapter._original.get()
    assert admitted is not None
    assert identity.source_receipts == (transfer_receipt(0, source), transfer_receipt(1, candidate))
    assert ledger.authorize(admitted, "job")
    assert not ledger.authorize(admitted, "alien")
    with pytest.raises(LedgerError):
        attempt = AttemptIdentity(
            admission=admitted, logical_id="audit", ordinal=0, deadline=time.monotonic() + 100
        )
        ledger.dispatch(
            "unfenced", "job", child.original_sha256, "1" * 64, None, 10, "audit", attempt
        )
    for changes in (
        {"runtime_proof": None},
        {"runtime_job": "alien"},
        {"source_receipts": admitted.source_receipts[::-1]},
        {"source_receipts": ("0" * 64, "1" * 64)},
        {"role": "audit"},
    ):
        forged = admitted.model_copy(update=dict(changes))
        assert not ledger.authorize(forged, "job")
        attempt = AttemptIdentity(
            admission=forged, logical_id="audit", ordinal=0, deadline=time.monotonic() + 100
        )
        with pytest.raises(LedgerError):
            ledger.dispatch(
                "forged", "job", child.original_sha256, "1" * 64, None, 10, "audit", attempt
            )
    req = ProviderRequest(
        "id", "fixture", "sys", "x", schema, (source, candidate), identity=identity
    )
    calls = mock_sdk(monkeypatch, [])
    reviewed = ledger.jobs["edit", child.original_sha256]
    for images in ((candidate, source), (source, replace(candidate, data=b"other"))):
        with pytest.raises(ValueError):
            wire_input(replace(req, images=images), block, admitted, reviewed, ledger=ledger)
    with pytest.raises(ValueError):
        wire_input(
            req,
            block,
            admitted.model_copy(update={"runtime_proof": "0" * 64}),
            reviewed,
            ledger=ledger,
        )
    fmt, _, _ = adapter._prepare(req, admitted)
    assert ("messages" if api == "chat_completions" else "input") in fmt
    assert not calls and ledger.capacity().remaining_calls == 500
    attempt = AttemptIdentity(
        admission=admitted, logical_id="valid", ordinal=0, deadline=time.monotonic() + 100
    )
    dispatch = GeneratedSourceDispatch(
        ledger.path, attempt.deadline, len(source.data), lambda: False
    )
    for wrong in (
        None,
        replace(dispatch, ledger_path=tmp_path / "other"),
        replace(dispatch, deadline=0),
    ):
        with pytest.raises(LedgerError):
            ledger.dispatch(
                "valid",
                "job",
                child.original_sha256,
                "1" * 64,
                None,
                10,
                "valid",
                attempt,
                source_guard=nullcontext(wrong),
            )
    ledger.dispatch(
        "valid",
        "job",
        child.original_sha256,
        "1" * 64,
        None,
        10,
        "valid",
        attempt,
        source_guard=nullcontext(dispatch),
    )
    assert ledger.capacity().remaining_calls == 499


def test_grant_gate_before_hold(
    provider: OpenAIVlmProvider, monkeypatch: pytest.MonkeyPatch
) -> None:
    from image_correction import openai_vlm_settings as registry

    queue = provider._ledger
    initial = queue.capacity()
    grant = queue.jobs[("generate", ORIGINAL)]
    assert (
        provider.admission_refusal(allow_cloud=False, original_prompt_sha256=ORIGINAL) is not None
    )
    monkeypatch.setitem(
        queue.jobs,
        ("generate", ORIGINAL),
        grant.model_copy(update={"roles": ("reviewed_second_reader",)}),
    )
    assert provider.admission_refusal(allow_cloud=True, original_prompt_sha256=ORIGINAL) is not None
    with pytest.raises(LedgerError):
        reserve(queue, "foreign")
    monkeypatch.setitem(queue.jobs, ("generate", ORIGINAL), grant)
    monkeypatch.setattr(registry, "REGISTRY", {})
    with pytest.raises(ValueError):
        reserve(queue, "revoked")
    assert queue.capacity() == initial


@pytest.mark.parametrize(
    ("timeout", "connect"),
    [
        (10.0**12, WAIT_PLATFORM_MAX_SECONDS),
        (httpx2.Timeout(10.0**12, connect=2.0), 2.0),
        (httpx2.Timeout(10.0**12), WAIT_PLATFORM_MAX_SECONDS),
    ],
)
def test_the_client_caps_every_phase_it_hands_to_the_platform(
    timeout: float | httpx2.Timeout, connect: float
) -> None:
    async def built() -> tuple[object, object]:
        async with openai_client(
            key=DUMMY,
            credential_required=True,
            base_url="https://openai.invalid/v1",
            verify=True,
            timeout=timeout,
            authorize=lambda _request: None,
            check_response=lambda _response: None,
        ) as client:
            return client.timeout, client._client.timeout

    expected = httpx2.Timeout(WAIT_PLATFORM_MAX_SECONDS, connect=connect)
    assert asyncio.run(built()) == (expected, expected)


def test_task_local_consent_isolation(provider: OpenAIVlmProvider) -> None:
    async def check() -> None:
        async def job(allowed: bool) -> None:
            reason = provider.admission_refusal(
                allow_cloud=allowed, original_prompt_sha256=ORIGINAL
            )
            await asyncio.sleep(0)
            assert (reason is None) == allowed
            assert (provider._original.get() is not None) == allowed

        await asyncio.gather(job(True), job(False))

    asyncio.run(check())
