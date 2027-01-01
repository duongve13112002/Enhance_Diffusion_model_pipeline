"""CPU-only Claude pre-mortem: injected client and real SDK HTTP-layer doubles."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import json
import logging
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import anthropic
import httpx2
import pytest
from PIL import Image

from image_correction.claude_capabilities import ClaudeSetupError, load_capabilities
from image_correction.claude_client import (
    _OfficialClaudeClient,
    official_claude_client,
)
from image_correction.planner_schema_diagnostics import PlannerSchemaClassification
from image_correction.requirement_ledger import PlannerAttemptOutcome, RequirementPlannerPayload
from image_correction.requirement_planner import PlannerProviderError
from image_correction.secrets import SecretLoadError
from tests.unit.claude_fixtures import (
    DUMMY_KEY,
    DummySecretLoader,
    FakeClient,
    client,
    image,
    message,
    profile,
    request,
    settings,
)


@pytest.mark.parametrize(
    "name",
    [
        "ANTHROPIC_BASE_URL",
        "ANTHROPIC_CUSTOM_HEADERS",
        "ANTHROPIC_API_KEY",
        "ANTHROPIC_AUTH_TOKEN",
        "ANTHROPIC_WEBHOOK_SIGNING_KEY",
        "ANTHROPIC_PROFILE",
        "ANTHROPIC_CONFIG_DIR",
        "ANTHROPIC_IDENTITY_TOKEN",
        "ANTHROPIC_IDENTITY_TOKEN_FILE",
        "ANTHROPIC_FEDERATION_RULE_ID",
        "ANTHROPIC_ORGANIZATION_ID",
        "ANTHROPIC_WORKSPACE_ID",
        "ANTHROPIC_UNKNOWN",
    ],
)
def test_env_injection_refuses_before_client_or_credential(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    monkeypatch.setenv(name, "")
    with pytest.raises(ClaudeSetupError, match="environment"):
        client(tmp_path)


@pytest.mark.asyncio
async def test_environment_rechecked_at_dispatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    transport, ledger, factory = client(tmp_path)
    monkeypatch.setenv("ANTHROPIC_CUSTOM_HEADERS", "injected")
    with pytest.raises(ClaudeSetupError):
        await transport.complete(request(), dict)
    assert not factory.calls and ledger.counts()["consumed_or_held"] == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "stop,outcome",
    [
        ("refusal", "safety_blocked"),
        ("max_tokens", "response_failure"),
        ("pause_turn", "response_failure"),
        ("stop_sequence", "response_failure"),
        ("tool_use", "response_failure"),
        ("model_context_window_exceeded", "response_failure"),
        ("unknown", "response_failure"),
    ],
)
async def test_every_http_200_stop_failure_counts(tmp_path: Path, stop: str, outcome: str) -> None:
    fake = FakeClient(message("partial", stop=stop))
    transport, ledger, _ = client(tmp_path, fake=fake)
    with pytest.raises(PlannerProviderError) as raised:
        await transport.complete(request(), dict)
    assert raised.value.outcome == outcome and not raised.value.retry_safe
    assert ledger.counts()["successful"] == 1 and fake.closed


@pytest.mark.asyncio
@pytest.mark.parametrize("text", ["not JSON", "[]", "{", "", " "])
async def test_schema_invalid_http_200_is_spent(tmp_path: Path, text: str) -> None:
    transport, ledger, _ = client(tmp_path, fake=FakeClient(message(text)))
    with pytest.raises(PlannerProviderError):
        await transport.complete(request(), dict)
    assert ledger.counts()["successful"] == 1


@pytest.mark.asyncio
async def test_strict_local_validator_runs_after_projection_and_counts_failure(
    tmp_path: Path,
) -> None:
    from pydantic import BaseModel, Field

    class StrictAnswer(BaseModel):
        answer: int = Field(ge=0, le=2)

    transport, ledger, _ = client(tmp_path, fake=FakeClient(message('{"answer": 3}')))
    req = replace(request(), schema=StrictAnswer.model_json_schema())
    assert "maximum" not in json.dumps(transport.prepare(req)[0]["output_config"])
    with pytest.raises(PlannerProviderError) as raised:
        await transport.complete(req, StrictAnswer.model_validate)
    assert raised.value.outcome is PlannerAttemptOutcome.RESPONSE_FAILURE
    assert ledger.counts()["successful"] == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "blocks,accepted",
    [
        (
            [
                SimpleNamespace(type="thinking", thinking="private"),
                SimpleNamespace(type="text", text='{"answer":"ok"}'),
            ],
            True,
        ),
        (
            [
                SimpleNamespace(type="redacted_thinking", data="private"),
                SimpleNamespace(type="text", text='{"answer":"ok"}'),
            ],
            True,
        ),
        ([SimpleNamespace(type="thinking")], False),
        ([SimpleNamespace(type="text", text="{}"), SimpleNamespace(type="text", text="{}")], False),
        ([SimpleNamespace(type="tool_use")], False),
    ],
)
async def test_text_selected_by_type(tmp_path: Path, blocks: list[Any], accepted: bool) -> None:
    transport, ledger, _ = client(tmp_path, fake=FakeClient(message(blocks=blocks)))
    if accepted:
        result = await transport.complete(request(), dict)
        assert result.value["answer"] == "ok"
    else:
        with pytest.raises(PlannerProviderError):
            await transport.complete(request(), dict)
    assert ledger.counts()["successful"] == 1
    for file in (tmp_path / "runs").rglob("*.json"):
        assert "private" not in file.read_text(encoding="utf-8")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "model",
    ["claude-haiku-5-5-alias", "CLAUDE-HAIKU-5-5", "claude-sonnet-5-5", "claude-haiku-5-5 "],
)
async def test_model_identity_is_byte_exact(tmp_path: Path, model: str) -> None:
    transport, ledger, _ = client(tmp_path, fake=FakeClient(message(model=model)))
    with pytest.raises(PlannerProviderError):
        await transport.complete(request(), dict)
    assert ledger.counts()["successful"] == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "status,expected",
    [
        (400, "provider_failure"),
        (401, "provider_failure"),
        (402, "provider_failure"),
        (403, "provider_failure"),
        (404, "provider_failure"),
        (409, "provider_failure"),
        (413, "provider_failure"),
        (422, "provider_failure"),
        (429, "rate_limited"),
        (500, "provider_failure"),
        (503, "provider_failure"),
        (504, "deadline_exceeded"),
        (529, "provider_failure"),
    ],
)
async def test_typed_api_errors_are_free_but_stop_limited(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, status: int, expected: str
) -> None:
    response = httpx2.Response(
        status, request=httpx2.Request("POST", "https://example.invalid/v1/messages")
    )
    error = anthropic.APIStatusError(
        DUMMY_KEY, response=response, body={"error": {"message": DUMMY_KEY}}
    )
    fake = FakeClient(error=error)
    transport, ledger, factory = client(tmp_path, fake=fake)
    caplog.set_level(logging.DEBUG)
    with pytest.raises(PlannerProviderError) as raised:
        await transport.complete(request(), dict)
    assert raised.value.outcome == expected and not raised.value.retry_safe
    assert ledger.counts()["api_errors"] == 1 and ledger.counts()["consumed_or_held"] == 0
    assert len(fake.calls) == 1 and factory.calls[0]["max_retries"] == 0 and fake.closed
    assert DUMMY_KEY not in str(raised.value) + caplog.text + repr(transport) + repr(ledger)
    for file in (tmp_path / "runs").rglob("*.json"):
        assert DUMMY_KEY not in file.read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_spend_cap_429_is_permanent(tmp_path: Path) -> None:
    response = httpx2.Response(429, request=httpx2.Request("POST", "https://example.invalid"))
    error = anthropic.RateLimitError(
        "redacted",
        response=response,
        body={"error": {"details": {"error_code": "enforced_spend_limit_reached"}}},
    )
    transport, ledger, _ = client(tmp_path, fake=FakeClient(error=error))
    with pytest.raises(PlannerProviderError) as raised:
        await transport.complete(request(), dict)
    assert (
        raised.value.outcome is PlannerAttemptOutcome.PROVIDER_FAILURE
        and not raised.value.retry_safe
    )
    assert ledger.counts()["api_errors"] == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error,expected",
    [
        (TimeoutError(), "deadline_exceeded"),
        (
            anthropic.APITimeoutError(request=httpx2.Request("POST", "https://example.invalid")),
            "deadline_exceeded",
        ),
        (
            anthropic.APIConnectionError(request=httpx2.Request("POST", "https://example.invalid")),
            "provider_failure",
        ),
        (RuntimeError("unknown"), "provider_failure"),
    ],
)
async def test_unknown_dispatch_outcome_is_ambiguous(
    tmp_path: Path, error: Exception, expected: str
) -> None:
    fake = FakeClient(error=error)
    transport, ledger, _ = client(tmp_path, fake=fake)
    with pytest.raises(PlannerProviderError) as raised:
        await transport.complete(request(), dict)
    assert raised.value.outcome == expected
    assert ledger.counts()["ambiguous"] == 1 and fake.closed


@pytest.mark.asyncio
async def test_image_order_orientation_and_original_transfer_binding(tmp_path: Path) -> None:
    transport, ledger, factory = client(
        tmp_path,
        configured=settings(
            base_url="https://configured.invalid",
            request_timeout_seconds=77.0,
            max_output_tokens=1234,
            # Decision 540: effort is the planner row's, not a global.
            role_inference={
                **profile()["role_inference"],
                "planner": {**profile()["role_inference"]["planner"], "effort": "low"},
            },
            prompt_cache="system",
            prompt_cache_ttl="1h",
            inference_geo="us",
        ),
    )
    source = image(orientation=6)
    ref = image(label="REFERENCE:r1", image_id="r1")
    result = await transport.complete(request(images=(source, ref)), dict)
    kwargs = factory.client.calls[0]
    blocks = kwargs["messages"][0]["content"]
    assert [block["type"] for block in blocks] == ["text", "image", "text", "image", "text"]
    assert (
        blocks[0]["text"] == "IMAGE_LABEL: SOURCE"
        and blocks[2]["text"] == "IMAGE_LABEL: REFERENCE:r1"
    )
    encoded = base64.b64decode(blocks[1]["source"]["data"])
    with Image.open(io.BytesIO(encoded)) as opened:
        assert opened.size == (4, 8) and opened.mode == "RGB" and not opened.getexif()
    bound = result.receipt["images"][0]
    assert (
        bound["original_sha256"] == source.sha256
        and bound["transfer_sha256"] == hashlib.sha256(encoded).hexdigest()
    )
    assert kwargs["max_tokens"] == 1234 and kwargs["output_config"]["effort"] == "low"
    assert (
        kwargs["inference_geo"] == "us"
        and kwargs["system"][0]["cache_control"]["type"] == "ephemeral"
        and kwargs["system"][0]["cache_control"]["ttl"] == "1h"
    )
    assert kwargs["thinking"] == {"type": "adaptive", "display": "omitted"}
    assert not {"temperature", "top_p", "top_k", "tools"}.intersection(kwargs)
    assert (
        factory.calls[0]["base_url"] == "https://configured.invalid"
        and factory.calls[0]["timeout"] <= 77.0
    )
    assert (
        result.receipt["runtime_revision"] == "anthropic-1.12.1"
        and ledger.counts()["successful"] == 1
    )


@pytest.mark.asyncio
async def test_local_image_refusals_precede_reservation(tmp_path: Path) -> None:
    transport, ledger, factory = client(
        tmp_path, configured=settings(max_images=2, max_total_image_bytes=100)
    )
    with pytest.raises(ClaudeSetupError):
        await transport.complete(
            request(images=(image(), image(image_id="second"), image(image_id="third"))), dict
        )
    oversized = image(size=(40, 40))
    with pytest.raises(ClaudeSetupError):
        await transport.complete(request(images=(oversized,)), dict)
    corrupt = replace(image(), data=b"invalid", sha256=hashlib.sha256(b"invalid").hexdigest())
    with pytest.raises(ClaudeSetupError):
        await transport.complete(request(images=(corrupt,)), dict)
    assert not factory.calls and ledger.counts()["consumed_or_held"] == 0


@pytest.mark.asyncio
async def test_missing_key_deadline_and_payload_refuse_before_spend(tmp_path: Path) -> None:
    transport, ledger, factory = client(tmp_path, secret=DummySecretLoader(SecretLoadError()))
    with pytest.raises(SecretLoadError):
        await transport.complete(request(), dict)
    with pytest.raises(PlannerProviderError):
        await transport.complete(request(), dict, deadline=asyncio.get_running_loop().time() - 1)
    assert not factory.calls and ledger.counts()["consumed_or_held"] == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("encoded", [False, True])
async def test_reflected_secret_never_enters_evidence(tmp_path: Path, encoded: bool) -> None:
    text = json.dumps({"answer": DUMMY_KEY})
    if encoded:
        text = text.replace(DUMMY_KEY, "".join(f"\\u{ord(char):04x}" for char in DUMMY_KEY))
    transport, ledger, _ = client(tmp_path, fake=FakeClient(message(text)))
    with pytest.raises(PlannerProviderError):
        await transport.complete(request(), dict)
    assert ledger.counts()["successful"] == 1
    assert all(
        DUMMY_KEY not in file.read_text(encoding="utf-8")
        for file in (tmp_path / "runs").rglob("*.json")
    )


@pytest.mark.asyncio
async def test_cancellation_settles_ambiguous_and_closes(tmp_path: Path) -> None:
    started = asyncio.Event()

    class HangingClient(FakeClient):
        async def create(self, **kwargs: Any) -> Any:
            started.set()
            await asyncio.Event().wait()

    fake = HangingClient()
    transport, ledger, _ = client(tmp_path, fake=fake)
    task = asyncio.create_task(transport.complete(request(), dict))
    await asyncio.wait_for(started.wait(), 30)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert fake.closed and ledger.counts()["ambiguous"] == 1


@pytest.mark.asyncio
async def test_concurrent_requests_overlap_at_transport(tmp_path: Path) -> None:
    arrived = asyncio.Event()
    release = asyncio.Event()

    class OverlapClient(FakeClient):
        async def create(self, **kwargs: Any) -> Any:
            self.calls.append(kwargs)
            if len(self.calls) == 2:
                arrived.set()
            await release.wait()
            return message()

    fake = OverlapClient()
    transport, ledger, _ = client(tmp_path, fake=fake)
    first = asyncio.create_task(transport.complete(request(call_id="one"), dict))
    second = asyncio.create_task(transport.complete(request(call_id="two"), dict))
    try:
        await asyncio.wait_for(arrived.wait(), 30)
    finally:
        release.set()
    await asyncio.gather(first, second)
    assert ledger.counts()["successful"] == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("body", [b"not-json", b"{}", b"x" * 4097])
async def test_real_sdk_http_200_decode_failures_are_successful_calls(
    tmp_path: Path, body: bytes
) -> None:
    def handler(req: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, content=body)

    sdk = anthropic.AsyncAnthropic(
        api_key=DUMMY_KEY,
        base_url="https://test.invalid",
        max_retries=0,
        http_client=httpx2.AsyncClient(
            transport=httpx2.MockTransport(handler), follow_redirects=False, trust_env=False
        ),
    )
    transport, ledger, _ = client(tmp_path, configured=settings(max_response_bytes=4096))
    transport._client_factory = lambda **kwargs: _OfficialClaudeClient(
        sdk, 4096
    )  # Labelled SDK HTTP-layer double.
    with pytest.raises(PlannerProviderError) as raised:
        await transport.complete(request(), dict)
    assert raised.value.outcome is PlannerAttemptOutcome.RESPONSE_FAILURE
    assert ledger.counts()["successful"] == 1 and sdk.is_closed()


@pytest.mark.asyncio
@pytest.mark.parametrize("retries", [0, 1, 2])
async def test_official_client_disables_redirects_proxies_and_takes_the_profile_retries(
    retries: int,
) -> None:
    # Decision 321(2): the SDK retry count is the profile value; the ledger reserves for it.
    owned = await official_claude_client(
        api_key=DUMMY_KEY,
        base_url="https://test.invalid",
        timeout=12.0,
        max_retries=retries,
        max_response_bytes=4096,
    )
    try:
        assert owned._sdk.max_retries == retries
        assert not owned._sdk._client.follow_redirects and not owned._sdk._client.trust_env
    finally:
        await owned.close()


@pytest.mark.asyncio
async def test_real_sdk_http_boundary_redacts_debug_headers_and_error_body(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    from image_correction.claude_client import safe_claude_http_transport

    seen = []

    def handler(req):
        seen.append(req)
        return httpx2.Response(
            401,
            headers={"request-id": "req_" + DUMMY_KEY, "x-reflected-key": DUMMY_KEY},
            json={"error": {"message": DUMMY_KEY}},
        )

    caplog.set_level(logging.DEBUG)
    http = httpx2.AsyncClient(
        transport=safe_claude_http_transport(DUMMY_KEY, 4096, httpx2.MockTransport(handler)),
        follow_redirects=False,
        trust_env=False,
    )
    sdk = anthropic.AsyncAnthropic(
        api_key=DUMMY_KEY, base_url="https://test.invalid", max_retries=0, http_client=http
    )
    transport, ledger, _ = client(tmp_path)
    transport._client_factory = lambda **kwargs: _OfficialClaudeClient(sdk, 4096)
    with pytest.raises(PlannerProviderError):
        await transport.complete(request(), dict)
    assert len(seen) == 1 and ledger.counts()["api_errors"] == 1 and sdk.is_closed()
    assert DUMMY_KEY not in caplog.text


_GRAMMAR_TOO_LARGE = (
    "The compiled grammar is too large, which would cause performance issues. "
    "Simplify your tool schemas or reduce the number of strict tools."
)
_OPTIONAL_LIMIT_REFUSAL = (
    "Schemas contains too many optional parameters (50), which would make grammar compilation "
    "inefficient. Reduce the number of optional parameters in your tool schemas (limit: 24)."
)
_REFLECTED_USER_TEXT = "Private synthetic planner input."
_GRAMMAR_TIMEOUT = "output_config.format.schema: JSON schema compilation timed out."
_NEW_DIAGNOSTIC = "output_config.format.schema.properties: diagnostic outside the old templates"
_SECRET_PATTERN_TEXT = "Received sk-ant-synthetic-key and BEARER\n synthetic-bearer-token"


@pytest.mark.parametrize(
    ("status", "error_type", "error_message", "expected"),
    [
        (400, "invalid_request_error", _GRAMMAR_TOO_LARGE, _GRAMMAR_TOO_LARGE),
        (400, "invalid_request_error", _OPTIONAL_LIMIT_REFUSAL, _OPTIONAL_LIMIT_REFUSAL),
        (400, "invalid_request_error", _GRAMMAR_TIMEOUT, _GRAMMAR_TIMEOUT),
        (400, "invalid_request_error", _NEW_DIAGNOSTIC, _NEW_DIAGNOSTIC),
        (400, "invalid_request_error", "x" * 700, "x" * 600),
        (
            400,
            "invalid_request_error",
            "x" * 590 + _REFLECTED_USER_TEXT,
            "x" * 590 + "[redacted]",
        ),
        (400, "invalid_request_error", "x" * 590 + DUMMY_KEY, "x" * 590 + "[redacted]"),
        (400, "invalid_request_error", _SECRET_PATTERN_TEXT, "Received [redacted] and [redacted]"),
        (400, "invalid_request_error", "Bearer " + _REFLECTED_USER_TEXT, "[redacted]"),
        (400, "invalid_request_error", "bad\x00\u202e\nfield", "bad   field"),
        (400, "invalid_request_error", None, None),
        (400, DUMMY_KEY, _GRAMMAR_TOO_LARGE, None),
        (401, "invalid_request_error", _GRAMMAR_TOO_LARGE, None),
    ],
    ids=[
        "grammar-size",
        "optional-limit",
        "schema-timeout",
        "unrecognized-wording",
        "oversize",
        "reflected-prompt",
        "credential",
        "secret-patterns",
        "overlapping-redactions",
        "controls",
        "missing-message",
        "type",
        "non-400",
    ],
)
@pytest.mark.parametrize("role", ["planner", "verification"])
async def test_http_400_call_evidence_keeps_only_safe_provider_diagnostics(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    status: int,
    error_type: str,
    error_message: str | None,
    expected: str | None,
    role: str,
) -> None:
    from image_correction.claude_client import safe_claude_http_transport

    guarded = safe_claude_http_transport(
        DUMMY_KEY,
        4096,
        httpx2.MockTransport(
            lambda req: httpx2.Response(
                status,
                headers={"request-id": "req_test_400"},
                json={"error": {"type": error_type, "message": error_message}},
            )
        ),
    )
    http = httpx2.AsyncClient(transport=guarded, follow_redirects=False, trust_env=False)
    sdk = anthropic.AsyncAnthropic(
        api_key=DUMMY_KEY, base_url="https://test.invalid", max_retries=0, http_client=http
    )
    transport, ledger, _ = client(tmp_path)
    transport._client_factory = lambda **kwargs: _OfficialClaudeClient(sdk, 4096, guarded)
    caplog.set_level(logging.DEBUG)
    with pytest.raises(PlannerProviderError):
        await transport.complete(
            replace(request(role=role), system_text="Private", user_text=_REFLECTED_USER_TEXT), dict
        )
    (evidence_path,) = (tmp_path / transport.settings.evidence_directory).glob("claude-*.json")
    raw = evidence_path.read_text(encoding="utf-8")
    evidence = json.loads(raw)
    assert evidence["state"] == "api_error"
    assert evidence["role"] == role
    assert ledger.counts()["api_errors"] == 1 and sdk.is_closed()
    if status == 400 and error_type == "invalid_request_error":
        diagnostic = {"type": error_type, "request_id": "req_test_400"}
        if expected is not None:
            diagnostic["message"] = expected
        assert evidence["receipt"]["api_error"] == diagnostic
    else:
        assert "api_error" not in evidence["receipt"]
    assert DUMMY_KEY not in raw + caplog.text
    assert _REFLECTED_USER_TEXT not in raw
    assert _GRAMMAR_TOO_LARGE not in caplog.text
    assert _OPTIONAL_LIMIT_REFUSAL not in caplog.text
    assert _GRAMMAR_TIMEOUT not in caplog.text
    assert _NEW_DIAGNOSTIC not in caplog.text
    assert "sk-ant-synthetic-key" not in raw + caplog.text
    assert "synthetic-bearer-token" not in raw + caplog.text


@pytest.mark.parametrize("temperature", [None, 1.0, 0.5])
async def test_configured_temperature_survives_the_pinned_sdk(
    tmp_path: Path, temperature: float | None
) -> None:
    if temperature == 0.5:
        with pytest.raises(ClaudeSetupError, match="temperature"):
            client(tmp_path, configured=settings(sampling_temperature=temperature))
        return

    transport, _, _ = client(tmp_path, configured=settings(sampling_temperature=temperature))
    kwargs, _ = transport.prepare(request())
    sent: list[dict[str, Any]] = []

    def handler(req: httpx2.Request) -> httpx2.Response:
        sent.append(json.loads(req.content))
        return httpx2.Response(400, json={"error": {"type": "invalid_request_error"}})

    http = httpx2.AsyncClient(transport=httpx2.MockTransport(handler), trust_env=False)
    async with anthropic.AsyncAnthropic(
        api_key=DUMMY_KEY, base_url="https://test.invalid", max_retries=0, http_client=http
    ) as sdk:
        with pytest.raises(anthropic.BadRequestError):
            await _OfficialClaudeClient(sdk, 4096).create(**kwargs)
    assert sent == [kwargs]
    if temperature is not None:
        assert sent[0]["temperature"] == temperature
    else:
        assert "temperature" not in sent[0]


async def test_prompt_only_redacts_reply_schema_echoes_from_http_error(tmp_path: Path) -> None:
    from image_correction.claude_client import safe_claude_http_transport

    marker = "private requirement used as a schema const"

    def handler(req: httpx2.Request) -> httpx2.Response:
        body = json.loads(req.content)
        schema = body["messages"][0]["content"][-2]["text"].split("\n", 1)[1]
        assert marker in schema
        return httpx2.Response(
            400, json={"error": {"type": "invalid_request_error", "message": f"Rejected {schema}"}}
        )

    guarded = safe_claude_http_transport(DUMMY_KEY, 4096, httpx2.MockTransport(handler))
    http = httpx2.AsyncClient(transport=guarded, follow_redirects=False, trust_env=False)
    sdk = anthropic.AsyncAnthropic(
        api_key=DUMMY_KEY, base_url="https://test.invalid", max_retries=0, http_client=http
    )
    transport, _, _ = client(tmp_path, configured=settings(response_format_mode="prompt_only"))
    transport._client_factory = lambda **kwargs: _OfficialClaudeClient(sdk, 4096, guarded)
    stage = replace(request(role="verification"), schema={"type": "object", "const": {"v": marker}})
    with pytest.raises(PlannerProviderError):
        await transport.complete(stage, dict)
    (path,) = (tmp_path / transport.settings.evidence_directory).glob("claude-*.json")
    diagnostic = json.loads(path.read_bytes())["receipt"]["api_error"]
    assert diagnostic["message"] == "Rejected [redacted]"


async def test_enabled_thinking_compares_with_stage_output_override(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    transport, ledger, factory = client(tmp_path)
    model = load_capabilities(transport._paths, transport.settings)
    # The tracked models use adaptive thinking. Consider a capability snapshot that
    # explicitly admits enabled thinking, and set that mode on the planner role alone.
    raw = profile()
    raw["role_inference"]["planner"].update(thinking_mode="enabled", thinking_budget_tokens=1024)
    transport.settings = settings(**raw)
    monkeypatch.setattr("image_correction.claude_client.load_capabilities", lambda *_: model)
    accepted = replace(request(), max_output_tokens=1025)
    kwargs, _ = transport.prepare(accepted)
    assert kwargs["max_tokens"] == 1025 and kwargs["thinking"]["budget_tokens"] == 1024
    with pytest.raises(ClaudeSetupError, match="thinking budget"):
        await transport.complete(replace(accepted, max_output_tokens=1024), dict)
    assert not factory.calls and ledger.counts()["consumed_or_held"] == 0


@pytest.mark.asyncio
async def test_real_sdk_no_redirect_no_retry(tmp_path: Path) -> None:
    from image_correction.claude_client import safe_claude_http_transport

    seen = []

    def handler(req):
        seen.append(req)
        return httpx2.Response(302, headers={"location": "https://other.invalid"})

    http = httpx2.AsyncClient(
        transport=safe_claude_http_transport(DUMMY_KEY, 4096, httpx2.MockTransport(handler)),
        follow_redirects=False,
        trust_env=False,
    )
    sdk = anthropic.AsyncAnthropic(
        api_key=DUMMY_KEY, base_url="https://test.invalid", max_retries=0, http_client=http
    )
    transport, ledger, _ = client(tmp_path)
    transport._client_factory = lambda **kwargs: _OfficialClaudeClient(sdk, 4096)
    with pytest.raises(PlannerProviderError):
        await transport.complete(request(), dict)
    assert (
        len(seen) == 1 and seen[0].url.host == "test.invalid" and ledger.counts()["api_errors"] == 1
    )


def test_raw_http_core_debug_is_a_setup_refusal(caplog: pytest.LogCaptureFixture) -> None:
    from image_correction.claude_client import safe_claude_http_transport

    caplog.set_level(logging.DEBUG, logger="httpcore2.http11")
    with pytest.raises(ClaudeSetupError, match="DEBUG"):
        safe_claude_http_transport(DUMMY_KEY, 4096)


@pytest.mark.asyncio
async def test_cancellation_after_http_200_headers_is_successful_accounting(tmp_path: Path) -> None:
    from image_correction.claude_client import safe_claude_http_transport

    started = asyncio.Event()

    class HeldStream(httpx2.AsyncByteStream):
        async def __aiter__(self):
            started.set()
            await asyncio.Event().wait()
            yield b"{}"

        async def aclose(self):
            pass

    class RawTransport(httpx2.AsyncBaseTransport):
        async def handle_async_request(self, req):
            return httpx2.Response(200, stream=HeldStream(), request=req)

    guarded = safe_claude_http_transport(DUMMY_KEY, 4096, RawTransport())
    http = httpx2.AsyncClient(transport=guarded, follow_redirects=False, trust_env=False)
    sdk = anthropic.AsyncAnthropic(
        api_key=DUMMY_KEY, base_url="https://test.invalid", max_retries=0, http_client=http
    )
    transport, ledger, _ = client(tmp_path)
    transport._client_factory = lambda **kwargs: _OfficialClaudeClient(sdk, 4096, guarded)
    task = asyncio.create_task(transport.complete(request(), dict))
    await asyncio.wait_for(started.wait(), 30)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert ledger.counts()["successful"] == 1 and sdk.is_closed()


@pytest.mark.asyncio
async def test_client_close_error_is_redacted_but_http_200_stays_spent(tmp_path: Path) -> None:
    class CloseFailure(FakeClient):
        async def close(self):
            self.closed = True
            raise RuntimeError(DUMMY_KEY)

    fake = CloseFailure()
    transport, ledger, _ = client(tmp_path, fake=fake)
    with pytest.raises(PlannerProviderError) as raised:
        await transport.complete(request(), dict)
    assert DUMMY_KEY not in str(raised.value) and ledger.counts()["successful"] == 1
    assert fake.closed


@pytest.mark.asyncio
async def test_image_snapshot_edge_base64_and_many_image_limits(tmp_path: Path) -> None:
    transport, ledger, factory = client(tmp_path)
    with pytest.raises(ClaudeSetupError):
        await transport.complete(request(images=(image(size=(8001, 1)),)), dict)
    from image_correction.claude_capabilities import load_capabilities

    model = load_capabilities(transport._paths, transport.settings)
    from image_correction.claude_capabilities import ClaudeModelCapabilities
    from image_correction.claude_client import _normalise_image

    transfer = transport.settings.image_transfer
    raw = model.model_dump()
    raw["max_base64_image_bytes"] = 10
    with pytest.raises(ClaudeSetupError):
        _normalise_image(image(), ClaudeModelCapabilities.model_validate(raw), transfer, 1)
    # At the many-image threshold itself the image is not scaled.
    _, at_threshold = _normalise_image(image(size=(4000, 1000)), model, transfer, 20)
    assert at_threshold["transfer_scaled"] is False
    # Above the many-image threshold the image is scaled uniformly to that edge, not refused.
    _, manifest = _normalise_image(image(size=(4000, 1000)), model, transfer, 21)
    assert (manifest["width"], manifest["height"]) == (2000, 500)
    assert (manifest["original_width"], manifest["original_height"]) == (4000, 1000)
    assert manifest["transfer_scaled"] is True
    assert not factory.calls and ledger.counts()["consumed_or_held"] == 0


@pytest.mark.asyncio
async def test_prompt_and_response_nondefault_byte_limits_are_enforced(tmp_path: Path) -> None:
    transport, ledger, factory = client(tmp_path, configured=settings(max_prompt_bytes=2))
    with pytest.raises(ClaudeSetupError):
        await transport.complete(request(), dict)
    assert not factory.calls and ledger.counts()["consumed_or_held"] == 0
    other, spent, _ = client(tmp_path / "response", configured=settings(max_response_bytes=2))
    with pytest.raises(PlannerProviderError):
        await other.complete(request(), dict)
    assert spent.counts()["successful"] == 1


@pytest.mark.asyncio
async def test_icc_and_alpha_are_normalized_or_refused_before_spend(tmp_path: Path) -> None:
    from PIL import ImageCms

    from image_correction.claude_client import ClaudeImage

    transport, ledger, factory = client(tmp_path)
    for icc in (
        ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes(),
        b"invalid-profile",
    ):
        with Image.new("RGBA", (4, 4), (255, 0, 0, 128)) as original, io.BytesIO() as output:
            original.save(output, format="PNG", icc_profile=icc)
            data = output.getvalue()
        supplied = ClaudeImage(
            "SOURCE", "source", "image/png", 4, 4, hashlib.sha256(data).hexdigest(), data
        )
        if icc == b"invalid-profile":
            with pytest.raises(ClaudeSetupError):
                transport.prepare(request(images=(supplied,)))
        else:
            kwargs, receipt = transport.prepare(request(images=(supplied,)))
            encoded = base64.b64decode(kwargs["messages"][0]["content"][1]["source"]["data"])
            with Image.open(io.BytesIO(encoded)) as transferred:
                assert transferred.mode == "RGBA" and transferred.getpixel((0, 0)) == (
                    255,
                    0,
                    0,
                    128,
                )
            assert receipt["images"][0]["original_sha256"] == supplied.sha256
    assert not factory.calls and ledger.counts()["consumed_or_held"] == 0


@pytest.mark.parametrize("role", ["audit", "verification"])
@pytest.mark.parametrize("orientation", range(2, 9))
def test_spatial_roles_turn_every_rotated_image_upright(
    tmp_path: Path, role: str, orientation: int
) -> None:
    transport, _, _ = client(tmp_path)
    displayed = (4, 8) if orientation in (5, 6, 7, 8) else (8, 4)
    supplied = replace(image(orientation=orientation), width=displayed[0], height=displayed[1])
    kwargs, receipt = transport.prepare(request(role=role, images=(supplied,)))
    transferred = receipt["images"][0]
    assert transferred["exif_orientation"] == orientation
    assert (transferred["original_width"], transferred["original_height"]) == displayed
    decoded = base64.b64decode(kwargs["messages"][0]["content"][1]["source"]["data"])
    assert transferred["original_sha256"] == supplied.sha256
    assert transferred["transfer_sha256"] == hashlib.sha256(decoded).hexdigest()
    with Image.open(io.BytesIO(decoded)) as opened:
        assert opened.size == displayed


@pytest.mark.parametrize("role", ["audit", "verification"])
@pytest.mark.parametrize("orientation", [None, 1])
def test_spatial_roles_accept_canonical_or_absent_exif_without_rotation(
    tmp_path: Path, role: str, orientation: int | None
) -> None:
    transport, ledger, factory = client(tmp_path)
    kwargs, receipt = transport.prepare(
        request(role=role, images=(image(orientation=orientation),))
    )
    transferred = receipt["images"][0]
    assert transferred["width"] == transferred["original_width"] == 8
    assert transferred["height"] == transferred["original_height"] == 4
    assert transferred["exif_orientation"] == 1 and transferred["exif_present"] == (
        orientation is not None
    )
    decoded = base64.b64decode(kwargs["messages"][0]["content"][1]["source"]["data"])
    with Image.open(io.BytesIO(decoded)) as opened:
        assert opened.size == (8, 4)
    assert not factory.calls and ledger.counts()["consumed_or_held"] == 0


@pytest.mark.parametrize("orientation", range(2, 9))
def test_planner_context_records_every_exif_normalization(tmp_path: Path, orientation: int) -> None:
    transport, _, _ = client(tmp_path)
    _, receipt = transport.prepare(request(images=(image(orientation=orientation),)))
    transferred = receipt["images"][0]
    assert (
        transferred["exif_orientation"] == orientation
        and transferred["normalization_revision"] == "exif-srgb-png-v1"
    )
    assert (transferred["width"], transferred["height"]) == (
        (4, 8) if orientation in (5, 6, 7, 8) else (8, 4)
    )


@pytest.mark.asyncio
async def test_real_http_debug_rechecked_immediately_before_dispatch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import logging

    import httpx2

    from image_correction.claude_client import safe_claude_http_transport

    class LabelledNoNetworkDelegate:
        calls = 0

        async def handle_async_request(self, request):
            self.calls += 1
            raise AssertionError("labelled delegate must not be dispatched")

        async def aclose(self):
            pass

    delegate = LabelledNoNetworkDelegate()
    monkeypatch.setattr(httpx2, "AsyncHTTPTransport", lambda **kwargs: delegate)
    logger = logging.getLogger("httpcore2.http11")
    previous = logger.level
    logger.setLevel(logging.WARNING)
    transport = safe_claude_http_transport(DUMMY_KEY, 4096)
    try:
        logger.setLevel(logging.DEBUG)
        with pytest.raises(httpx2.RequestError, match="Claude HTTP transport failed"):
            await transport.handle_async_request(httpx2.Request("POST", "https://test.invalid"))
        assert delegate.calls == 0
    finally:
        logger.setLevel(previous)
        await transport.aclose()


@pytest.mark.asyncio
async def test_response_identity_verification_is_explicit_in_call_evidence(tmp_path: Path) -> None:
    import json

    transport, _, _ = client(tmp_path)
    result = await transport.complete(request(), dict)
    assert result.receipt["response_identity_verified"] is True
    refused, _, _ = client(tmp_path / "mismatch", fake=FakeClient(message(model="uncovered-model")))
    with pytest.raises(PlannerProviderError):
        await refused.complete(request(), dict)
    evidence = next((tmp_path / "mismatch/runs/claude-provider/evidence").glob("*.json"))
    record = json.loads(evidence.read_text(encoding="utf-8"))
    assert record["state"] == "succeeded"  # HTTP 200 accounting, not semantic acceptance.
    assert record["receipt"]["response_identity_verified"] is False


@pytest.mark.asyncio
async def test_request_cannot_reflect_key_into_sdk_debug_or_budget(tmp_path: Path) -> None:
    from dataclasses import replace

    transport, budget, factory = client(tmp_path)
    supplied = replace(request(), user_text=DUMMY_KEY)
    with pytest.raises(ClaudeSetupError, match="credential material"):
        await transport.complete(supplied, dict)
    assert not factory.calls and budget.counts()["consumed_or_held"] == 0


@pytest.mark.parametrize("orientation", range(2, 9))
def test_planner_context_accepts_displayed_exif_geometry_and_binds_both_conventions(
    tmp_path: Path, orientation: int
) -> None:
    from dataclasses import replace

    supplied = image(orientation=orientation)
    if orientation in (5, 6, 7, 8):
        supplied = replace(supplied, width=4, height=8)
    transport, budget, _ = client(tmp_path)
    _, receipt = transport.prepare(request(images=(supplied,)))
    record = receipt["images"][0]
    # The original is recorded in the oriented (displayed) frame; the stored size is kept apart.
    expected = (4, 8) if orientation in (5, 6, 7, 8) else (8, 4)
    assert (record["original_width"], record["original_height"]) == expected
    assert (record["encoded_width"], record["encoded_height"]) == (8, 4)
    assert (record["declared_width"], record["declared_height"]) == (
        supplied.width,
        supplied.height,
    )
    assert (record["width"], record["height"]) == (supplied.width, supplied.height)
    assert record["original_sha256"] == supplied.sha256
    assert budget.counts()["consumed_or_held"] == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("retries", [-1, True, 1.0, "1"])
async def test_official_factory_refuses_an_invalid_retry_count_before_creating_client(
    retries: Any,
) -> None:
    from image_correction.claude_client import official_claude_client

    with pytest.raises(ClaudeSetupError, match="retries must be a non-negative integer"):
        await official_claude_client(
            api_key=DUMMY_KEY,
            base_url="https://test.invalid",
            timeout=1.0,
            max_retries=retries,
            max_response_bytes=4096,
        )


def test_image_labels_are_included_in_the_context_bound_before_reservation(tmp_path: Path) -> None:
    import json
    from dataclasses import replace

    supplied = replace(image(), label="REFERENCE:" + "a" * 2000)
    transport, budget, factory = client(tmp_path, configured=settings(max_output_tokens=8))
    path = tmp_path / "configs/providers/claude-capabilities-20261008.json"
    raw = json.loads(path.read_text(encoding="utf-8"))
    raw["models"][0]["max_input_tokens"] = 1000
    path.write_bytes(json.dumps(raw).encode())
    transport.settings = settings(
        max_output_tokens=8,
        capability_snapshot_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
    )
    with pytest.raises(ClaudeSetupError, match="context bound"):
        transport.prepare(request(images=(supplied,)))
    assert not factory.calls and budget.counts()["consumed_or_held"] == 0


# Decision 547 (V20): a planner reply the payload model refuses keeps its fixed schema labels.

IDENTITY_TEXT_BOUND = json.dumps(
    {
        "contract_version": "3",
        "requirements": [
            {"segment": 0, "kind": "entity", "excerpt": "sign"},
            {"segment": 0, "kind": "identity", "excerpt": "BAKERY"},
            {"segment": 0, "kind": "count", "excerpt": "single word", "depends_on": [1]},
        ],
    }
)


@pytest.mark.asyncio
async def test_a_refused_planner_reply_records_the_fixed_schema_codes(tmp_path: Path) -> None:
    transport, ledger, _ = client(tmp_path, fake=FakeClient(message(IDENTITY_TEXT_BOUND)))
    with pytest.raises(PlannerProviderError) as raised:
        await transport.complete(request(role="planner"), RequirementPlannerPayload.model_validate)
    error = raised.value
    # The outcome stays a response failure, so routing and repair rules do not change.
    assert error.outcome is PlannerAttemptOutcome.RESPONSE_FAILURE
    assert error.response_sha256 == hashlib.sha256(IDENTITY_TEXT_BOUND.encode()).hexdigest()
    assert error.schema_classification is not None
    assert error.schema_classification.codes == ("binding_target_kind",)
    assert IDENTITY_TEXT_BOUND not in repr(error.schema_classification)
    assert ledger.counts()["successful"] == 1
    # ``34faa508`` (``planner_schema_diagnostics.py``: every deterministic binding rule, here
    # ``binding_target_kind``, is repairable): the reply is kept for the one repair (decision 580),
    # which is validated by the same payload model and held to the first reply.
    assert error.refused_content == IDENTITY_TEXT_BOUND


FIELD_REFUSED_TEXT = json.dumps(
    {
        "contract_version": "3",
        "requirements": [{"segment": 0, "kind": "entity", "excerpt": "sign", "image_index": 0}],
    }
)


@pytest.mark.asyncio
async def test_a_reply_refused_for_a_field_bound_is_kept_for_one_repair(tmp_path: Path) -> None:
    transport, ledger, _ = client(tmp_path, fake=FakeClient(message(FIELD_REFUSED_TEXT)))
    with pytest.raises(PlannerProviderError) as raised:
        await transport.complete(request(role="planner"), RequirementPlannerPayload.model_validate)
    error = raised.value
    assert error.outcome is PlannerAttemptOutcome.RESPONSE_FAILURE
    assert error.schema_classification is not None
    assert error.schema_classification.codes == ("field_invalid",)
    assert error.schema_classification.locations == ("requirements.item.image_index",)
    assert error.refused_content == FIELD_REFUSED_TEXT
    assert FIELD_REFUSED_TEXT not in str(error) and FIELD_REFUSED_TEXT not in repr(
        error.schema_classification
    )
    assert ledger.counts()["successful"] == 1


def _extra_key_reply(note: str) -> str:
    return json.dumps(
        {
            "contract_version": "3",
            "requirements": [{"segment": 0, "kind": "entity", "excerpt": "sign", "note": note}],
        }
    )


@pytest.mark.asyncio
async def test_an_extra_key_reply_is_kept_for_one_repair(tmp_path: Path) -> None:
    """Decision 988: ``field_extra`` is repairable, so the reply is kept for the one repair."""

    text = _extra_key_reply("plain")
    transport, _, _ = client(tmp_path, fake=FakeClient(message(text)))
    with pytest.raises(PlannerProviderError) as raised:
        await transport.complete(request(role="planner"), RequirementPlannerPayload.model_validate)
    assert raised.value.outcome is PlannerAttemptOutcome.RESPONSE_FAILURE
    assert raised.value.schema_classification is not None
    assert raised.value.schema_classification.codes == ("field_extra",)
    assert raised.value.refused_content == text


@pytest.mark.asyncio
async def test_a_kept_reply_is_withheld_when_an_escaped_credential_hides_in_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The withholding is its own guard on ``refused_content`` (the decode check is stubbed)."""

    monkeypatch.setattr(
        "image_correction.claude_client._contains_escaped_credential", lambda *_: True
    )
    transport, _, _ = client(tmp_path, fake=FakeClient(message(_extra_key_reply("plain"))))
    with pytest.raises(PlannerProviderError) as raised:
        await transport.complete(request(role="planner"), RequirementPlannerPayload.model_validate)
    assert raised.value.schema_classification is not None
    assert raised.value.schema_classification.codes == ("field_extra",)
    assert raised.value.refused_content is None


@pytest.mark.asyncio
@pytest.mark.parametrize("escaped", [False, True])
async def test_a_reply_that_reflects_the_credential_keeps_no_text_and_no_label(
    tmp_path: Path, escaped: bool
) -> None:
    text = _extra_key_reply(DUMMY_KEY)
    if escaped:
        text = text.replace(DUMMY_KEY, "".join(f"\\u{ord(char):04x}" for char in DUMMY_KEY))
    transport, _, _ = client(tmp_path, fake=FakeClient(message(text)))
    with pytest.raises(PlannerProviderError) as raised:
        await transport.complete(request(role="planner"), RequirementPlannerPayload.model_validate)
    assert raised.value.refused_content is None
    assert raised.value.schema_classification is None


@pytest.mark.asyncio
async def test_another_role_keeps_no_refused_text(tmp_path: Path) -> None:
    transport, _, _ = client(tmp_path, fake=FakeClient(message(FIELD_REFUSED_TEXT)))
    with pytest.raises(PlannerProviderError) as raised:
        await transport.complete(
            request(role="verification"), RequirementPlannerPayload.model_validate
        )
    assert raised.value.refused_content is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("text", "category"),
    [("not JSON", "json_structure"), ("[]", "json_structure"), ('{"answer": 3}', None)],
)
async def test_other_roles_record_structure_without_planner_codes(
    tmp_path: Path, text: str, category: str | None
) -> None:
    transport, _, _ = client(tmp_path, fake=FakeClient(message(text)))
    with pytest.raises(PlannerProviderError) as raised:
        await transport.complete(
            request(role="verification"), RequirementPlannerPayload.model_validate
        )
    assert raised.value.response_sha256 is not None
    expected = None if category is None else PlannerSchemaClassification("json_structure", ())
    assert raised.value.schema_classification == expected


def test_a_schema_classification_needs_a_received_response_failure() -> None:
    classification = PlannerSchemaClassification("payload_validation", ("requirements.item",), ())
    PlannerProviderError(
        PlannerAttemptOutcome.RESPONSE_FAILURE,
        response_sha256="a" * 64,
        schema_classification=classification,
    )
    for outcome, digest in (
        (PlannerAttemptOutcome.RESPONSE_FAILURE, None),
        (PlannerAttemptOutcome.RATE_LIMITED, "a" * 64),
    ):
        with pytest.raises(ValueError, match="needs a received response failure"):
            PlannerProviderError(
                outcome, response_sha256=digest, schema_classification=classification
            )
