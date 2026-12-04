"""Synthetic contracts for OCR upstream identity and approved provider selection."""

import asyncio
import hashlib
import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import httpx2
import pytest
from anthropic.types import Message, TextBlock
from google.genai import types
from pydantic import ValidationError

from image_correction import ocr_cloud_reader
from image_correction.config import TextVerificationSettings
from image_correction.ocr_client import OcrClientError, OcrTextReader, text_readers_from_settings
from image_correction.ocr_contracts import OcrError, OcrResponse, response_bytes
from image_correction.ocr_server import build_backend, create_ocr_app
from image_correction.ocr_service import OcrService
from image_correction.ocr_settings import (
    OcrSettings,
    load_ocr_service_settings,
    require_ocr_service_settings,
)
from image_correction.paths import ProjectPaths
from image_correction.reference_image_text import (
    ReferenceImageTextReader,
    ReferenceTextUnreadableError,
)
from image_correction.sqlite_driver import SqliteDriver, SqlitePolicy, SqliteSetupError
from image_correction.text_check import TextExpectation, verify_text
from tests.config_factories import text_reader_payload, text_verification_payload
from tests.unit.test_ocr_client import _client, _mock, _reply, _resp, png_bytes
from tests.unit.test_ocr_server import SIGNALS, client, payload, uri
from tests.unit.test_ocr_settings import ROOT, build, raw_profile
from tests.unit.test_ocr_vlm_reader import GROUNDED, backend, prepared, settings, streamed_response


@pytest.mark.parametrize("provider", ["gemini", "claude"])
def test_cloud_provider_discriminator_reaches_branch_validation(provider: str) -> None:
    with pytest.raises(ValidationError) as caught:
        build("ocr-vlm-8gb", reader=provider)
    assert not any(
        error["loc"] == ("reader",) and error["type"] == "literal_error"
        for error in caught.value.errors()
    ), caught.value.errors(include_input=False)


@pytest.mark.parametrize(
    ("observation", "status"),
    [
        ({"model": "qwen35-2b"}, "matched"),
        ({}, "missing"),
        ({"model": False}, "malformed"),
        ({"model": "different-model"}, "mismatch"),
    ],
)
@pytest.mark.asyncio
async def test_app_serves_distinct_model_evidence(
    observation: dict[str, object], status: str
) -> None:
    config = settings(vlm__model_alias="wire-route")

    def reply(request: httpx.Request) -> httpx.Response:
        assert json.loads(request.content)["model"] == "wire-route"
        document = observation | {
            "choices": [{"message": {"content": GROUNDED}, "finish_reason": "stop"}]
        }
        return streamed_response(json.dumps(document).encode())

    service = OcrService(config, backend(reply, vlm__model_alias="wire-route"))
    try:
        async with client(create_ocr_app(service, signals=SIGNALS)) as http:
            response = await http.post(
                "/v1/ocr", json=payload(config, uri()), headers={"X-Ocr-Evidence": "ocr-v2"}
            )
            legacy = await http.post("/v1/ocr", json=payload(config, uri()))
    finally:
        await service.close()
    assert response.status_code == 200
    assert response.headers["x-ocr-protocol"] == "ocr-v2"
    assert response.json()["results"][0]["observation"]["status"] == status
    assert legacy.headers["x-ocr-protocol"] == "ocr-v1"
    assert "observation" not in legacy.json()["results"][0]


def cloud_profile(provider: str):
    return load_ocr_service_settings(ROOT / f"configs/services/ocr-{provider}.example.yaml", ROOT)


def active_settings(provider: str, **changes: object) -> OcrSettings:
    raw = raw_profile(f"ocr-{provider}")
    now = datetime.now(UTC)
    raw["cloud"].update(
        {
            "authorize_ocr_verification": True,
            "window_start": now - timedelta(minutes=1),
            "window_end": now + timedelta(minutes=1),
            "max_calls": 2,
            "window_id": "test-window",
            "max_output_tokens": 71,
            "prompt": "Read the synthetic sign.",
        }
        | changes
    )
    return OcrSettings.model_validate(raw)


def authorize(provider: str, root: Path):
    resolved = cloud_profile(provider)
    verification = resolved.settings.verification.model_copy(
        update={"attesting_providers": (provider,)}
    )
    return replace(
        resolved,
        project_paths=ProjectPaths(root),
        settings=resolved.settings.model_copy(update={"verification": verification}),
    )


@pytest.mark.parametrize("provider", ["gemini", "claude"])
def test_committed_cloud_example_is_disabled_and_authority_checks_precede_key_read(
    provider: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    resolved = cloud_profile(provider)
    off = require_ocr_service_settings(resolved)
    assert off.cloud is not None and off.cloud.authorize_ocr_verification is False
    assert off.reader == provider and off.resources.device == "cpu" and off.weights_bytes() == 0

    def unexpected(_):
        pytest.fail("unauthorized branch attempted to load a credential")

    monkeypatch.setattr(ocr_cloud_reader, "project_service_secret_loader", unexpected)
    for caller, config in [
        (authorize(provider, tmp_path), off),
        (resolved, active_settings(provider)),
    ]:
        with pytest.raises(OcrError, match="setup_refused"):
            build_backend(caller, config)


@pytest.mark.parametrize("provider", ["gemini", "claude"])
@pytest.mark.parametrize(
    "field",
    [
        "api_key_file",
        "expected_upstream_model",
        "window_id",
        "window_end",
        "max_calls",
        "sqlite_driver",
        "sqlite_minimum_version",
        "sqlite_accepted_risk",
    ],
)
def test_cloud_required_profile_values_are_refused(provider: str, field: str) -> None:
    raw = raw_profile(f"ocr-{provider}")
    del raw["cloud"][field]
    with pytest.raises(ValidationError, match=field):
        OcrSettings.model_validate(raw)


@pytest.mark.parametrize(
    "changes",
    [
        {"max_calls": 0},
        {"expected_upstream_model": " reported-model"},
        {"ledger_path": "../outside.sqlite"},
        {"window_end": "2020-01-01T00:00:00Z"},
        {"call_timeout_seconds": 900.0},
        {"coordinate_scale": 0.0},
        {"max_response_bytes": 0},
        {"max_output_tokens": 0},
        {"authorize_ocr_verification": "true"},
        {"sqlite_driver": "default"},
        {"sqlite_minimum_version": "3.51"},
        {"sqlite_accepted_risk": " "},
    ],
)
def test_invalid_cloud_overrides_are_refused(changes: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        active_settings("gemini", **changes)


@pytest.mark.parametrize("provider", ["gemini", "claude"])
def test_cloud_sqlite_override_selects_the_ledger_driver(
    provider: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    policy = SqlitePolicy("stdlib", "3.0.0", "Test-only SQLite engine override.")
    settings = active_settings(
        provider,
        sqlite_driver=policy.driver,
        sqlite_minimum_version=policy.minimum_version,
        sqlite_accepted_risk=policy.accepted_risk,
    )
    grant = settings.cloud
    assert grant is not None
    selected: list[SqlitePolicy] = []
    opened: list[tuple[Path, float]] = []

    def capture_policy(selected_policy: SqlitePolicy) -> SqliteDriver:
        selected.append(selected_policy)
        driver = SqliteDriver(selected_policy)
        connect = driver.connect

        def capture_connection(path: Path, *, timeout: float) -> Any:
            opened.append((path, timeout))
            return connect(path, timeout=timeout)

        monkeypatch.setattr(driver, "connect", capture_connection)
        return driver

    monkeypatch.setattr(ocr_cloud_reader, "SqliteDriver", capture_policy, raising=False)
    backend = ocr_cloud_reader.cloud_backend_from_settings(
        authorize(provider, tmp_path), settings, read_service_key=lambda _: "TEST_ONLY_OCR"
    )
    backend._window.reserve(1.0)
    assert selected == [policy]
    assert opened == [(tmp_path / grant.ledger_path, 1.0)]


def test_cloud_sqlite_setup_failure_is_refused(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def unavailable(_: SqlitePolicy) -> SqliteDriver:
        raise SqliteSetupError("Test-only unavailable engine.")

    monkeypatch.setattr(ocr_cloud_reader, "SqliteDriver", unavailable, raising=False)
    with pytest.raises(OcrError, match="setup_refused"):
        ocr_cloud_reader.cloud_backend_from_settings(
            authorize("claude", tmp_path),
            active_settings("claude"),
            read_service_key=lambda _: "TEST_ONLY_OCR",
        )
    assert not (tmp_path / "runs").exists()


@pytest.mark.asyncio
@pytest.mark.parametrize("provider", ["gemini", "claude"])
async def test_cloud_factory_dispatches_verified_sdk_shape_and_persistent_budget(
    provider: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    resolved = authorize(provider, tmp_path)
    settings = active_settings(provider, expected_upstream_model="observed-model")
    grant = settings.cloud
    assert grant is not None
    calls: list[dict[str, Any]] = []

    async def generate(**kwargs: Any) -> types.GenerateContentResponse:
        calls.append(kwargs)
        return types.GenerateContentResponse(
            model_version="observed-model",
            candidates=[
                types.Candidate(
                    content=types.Content(parts=[types.Part(text=GROUNDED)]),
                    finish_reason=types.FinishReason.STOP,
                )
            ],
        )

    async def create(**kwargs: Any) -> Message:
        calls.append(kwargs)
        return Message.model_construct(
            model="observed-model",
            content=[TextBlock(type="text", text=GROUNDED)],
            stop_reason="end_turn",
        )

    async def aclose() -> None:
        pass

    def gemini_client(**kwargs: Any):
        assert kwargs["api_key"] == "TEST_ONLY_OCR" and kwargs["trust_env"] is False
        assert kwargs["http_options"].retry_options.attempts == 1
        return SimpleNamespace(
            close=lambda: None,
            aio=SimpleNamespace(models=SimpleNamespace(generate_content=generate), aclose=aclose),
        )

    class ClaudeClient:
        def __init__(self, **kwargs: Any) -> None:
            assert kwargs["api_key"] == "TEST_ONLY_OCR" and kwargs["max_retries"] == 0
            assert kwargs["base_url"] == "https://api.anthropic.com"
            self.messages = SimpleNamespace(create=create)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args: object) -> None:
            pass

    monkeypatch.setattr(ocr_cloud_reader, "pinned_gemini_client", gemini_client)
    monkeypatch.setattr(ocr_cloud_reader.anthropic, "AsyncAnthropic", ClaudeClient)
    monkeypatch.setattr(
        ocr_cloud_reader,
        "project_service_secret_loader",
        lambda _: SimpleNamespace(
            load=lambda name: SimpleNamespace(value="TEST_ONLY_OCR"),
        ),
    )
    source = png_bytes()
    for _ in range(2):
        service = OcrService(settings, build_backend(resolved, settings))
        try:
            app = create_ocr_app(service, signals=SIGNALS)
            reply = await _client(
                httpx.ASGITransport(app=app), reader=provider, model=settings.model
            ).read(source)
            observation = reply.results[0].observation
            assert observation is not None and observation.status == "matched"
            assert observation.model == "observed-model"
            assert observation.source_sha256 == hashlib.sha256(source).hexdigest()
            assert reply.results[0].lines[0].text == "SALE"
        finally:
            await service.close()

    service = OcrService(settings, build_backend(resolved, settings))
    try:
        async with client(create_ocr_app(service, signals=SIGNALS)) as http:
            no_evidence = await http.post("/v1/ocr", json=payload(settings, uri()))
            assert no_evidence.status_code == 400
            refused = await http.post(
                "/v1/ocr", json=payload(settings, uri()), headers={"X-Ocr-Evidence": "ocr-v2"}
            )
        assert (
            refused.status_code == 403
            and refused.json()["error"]["code"] == "reader_budget_exhausted"
        )
    finally:
        await service.close()
    assert len(calls) == grant.max_calls
    for call in calls:
        assert call["model"] == settings.model
        if provider == "gemini":
            assert call["config"].max_output_tokens == 71
            image, prompt = call["contents"].parts
            assert image.inline_data.mime_type == "image/png" and prompt.text == grant.prompt
        else:
            assert call["max_tokens"] == 71 and "temperature" not in call
            image, prompt = call["messages"][0]["content"]
            assert image["source"]["media_type"] == "image/png" and prompt["text"] == grant.prompt


def test_cloud_refuses_missing_loaded_key_and_overlapping_window(tmp_path: Path) -> None:
    resolved = authorize("claude", tmp_path)
    settings = active_settings("claude")
    with pytest.raises(OcrError, match="setup_refused"):
        ocr_cloud_reader.cloud_backend_from_settings(
            resolved, settings, read_service_key=lambda _: ""
        )
    grant = settings.cloud
    assert grant is not None
    path = tmp_path / "runs" / "ledger.sqlite"
    window = ocr_cloud_reader.OcrCallWindow(path, "claude", grant)
    window.reserve(1.0)
    with pytest.raises(OcrError, match="setup_refused"):
        ocr_cloud_reader.OcrCallWindow(
            path, "claude", grant.model_copy(update={"window_id": "overlap"})
        ).reserve(1.0)
    with pytest.raises(OcrError, match="setup_refused"):
        ocr_cloud_reader.OcrCallWindow(
            path, "claude", grant.model_copy(update={"max_calls": 3})
        ).reserve(1.0)


@pytest.mark.parametrize("offset", [-2, 2])
def test_cloud_window_refuses_readable_grant_outside_its_time_range(
    offset: int, tmp_path: Path
) -> None:
    start = datetime.now(UTC) + timedelta(days=offset)
    settings = active_settings("claude", window_start=start, window_end=start + timedelta(hours=1))
    grant = settings.cloud
    assert grant is not None
    window = ocr_cloud_reader.OcrCallWindow(tmp_path / "calls.sqlite", "claude", grant)
    with pytest.raises(OcrError, match="reader_budget_exhausted"):
        window.reserve(1.0)


@pytest.mark.asyncio
async def test_concurrent_replicas_share_the_same_provider_call_cap(tmp_path: Path) -> None:
    grant = active_settings("gemini", max_calls=1).cloud
    assert grant is not None
    path = tmp_path / "calls.sqlite"
    a = ocr_cloud_reader.OcrCallWindow(path, "gemini", grant)
    b = ocr_cloud_reader.OcrCallWindow(path, "gemini", grant)
    results = await asyncio.gather(
        asyncio.to_thread(a.reserve, 5.0), asyncio.to_thread(b.reserve, 5.0), return_exceptions=True
    )
    assert results.count(None) == 1
    (refusal,) = [value for value in results if value is not None]
    assert isinstance(refusal, OcrError) and refusal.code == "reader_budget_exhausted"
    ocr_cloud_reader.OcrCallWindow(path, "claude", grant).reserve(1.0)


@pytest.mark.parametrize(
    "status", ["legacy", "matched", "missing", "malformed", "mismatch", "stale"]
)
def test_quorum_and_reference_guard_require_current_observation(status: str) -> None:
    source = png_bytes()
    base = _reply("vlm", "served-ocr")
    bound = base
    if status != "legacy":
        document = base.model_dump(mode="json", by_alias=True)
        document["schema"] = "ocr-v2"
        document["results"][0]["observation"] = {
            "status": "matched" if status == "stale" else status,
            "model": "observed-model" if status in {"matched", "mismatch", "stale"} else None,
            "source_sha256": hashlib.sha256(source).hexdigest() if status != "stale" else "f" * 64,
        }
        bound = OcrResponse.model_validate_json(json.dumps(document))
    headers = {"x-ocr-protocol": bound.schema_, "x-ocr-identity": bound.identity_sha256}
    content = response_bytes(bound)

    def new_reader() -> OcrTextReader:
        return OcrTextReader(
            _client(
                _mock(lambda req: _resp(200, content=content, headers=headers)),
                reader="vlm",
                model="served-ocr",
            )
        )

    async def verify_reference() -> tuple[str, ...]:
        return await ReferenceImageTextReader([new_reader()]).texts(
            hashlib.sha256(source).hexdigest(),
            source,
            {},
        )

    read = verify_text(
        (TextExpectation("present", "SALE"),),
        source,
        mode="strict",
        min_agreeing_readers=1,
        readers=[new_reader()],
    )
    if status == "matched":
        assert read.verified
        assert asyncio.run(verify_reference()) == ("SALE",)
    else:
        assert read.status == "unverified"
        with pytest.raises(ReferenceTextUnreadableError):
            asyncio.run(verify_reference())
    if status == "stale":
        with pytest.raises(OcrClientError, match="response_invalid"):
            new_reader().read(source)


def test_consuming_profile_refuses_cloud_reader_before_resolving_its_key() -> None:
    resolved = cloud_profile("gemini")
    block = TextVerificationSettings.model_validate(
        text_verification_payload(
            readers=[text_reader_payload("gemini")],
            default_mode="strict",
            min_agreeing_readers=1,
        )
    )
    resolved = replace(
        resolved, settings=resolved.settings.model_copy(update={"text_verification": block})
    )

    def unexpected(_: str) -> str:
        pytest.fail("unauthorized cloud OCR reader reached key resolution")

    with pytest.raises(OcrClientError, match="reader_authorization_required"):
        text_readers_from_settings(resolved, read_service_key=unexpected)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("body", "limit", "code"),
    [
        (b'{"model":"a","model":"b"}', 100, "reader_output_invalid"),
        (b"[" * 33 + b"]" * 33, 100, "reader_output_invalid"),
        (b'{"model":"abc"}', 14, "response_too_large"),
    ],
)
async def test_provider_sdk_input_is_bounded_and_has_unique_keys(
    body: bytes, limit: int, code: str
) -> None:
    async def chunks():
        yield body[:8]
        yield body[8:]

    with pytest.raises(OcrError, match=code):
        async for _ in ocr_cloud_reader._bounded_chunks(chunks(), limit):
            pytest.fail("invalid response reached provider SDK")


@pytest.mark.asyncio
@pytest.mark.parametrize("provider", ["gemini", "claude"])
async def test_pinned_sdk_parses_mock_transport_and_applies_profile_response_cap(
    provider: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = active_settings(provider)
    grant = settings.cloud
    assert grant is not None
    seen = []

    def gemini(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.host)
        body = {
            "modelVersion": "reported-model",
            "candidates": [
                {
                    "finishReason": "STOP",
                    "content": {"parts": [{"text": GROUNDED}]},
                }
            ],
        }
        return httpx.Response(200, json=body)

    def claude(request: httpx2.Request) -> httpx2.Response:
        seen.append(request.url.host)
        body = {
            "model": "reported-model",
            "stop_reason": "end_turn",
            "type": "message",
            "role": "assistant",
            "id": "msg_test",
            "content": [{"type": "text", "text": GROUNDED}],
            "usage": {"input_tokens": 1, "output_tokens": 1},
        }
        return httpx2.Response(200, json=body)

    gemini_transport = httpx.MockTransport(gemini)
    claude_transport = httpx2.MockTransport(claude)
    monkeypatch.setattr(httpx.AsyncClient, "_transport_for_url", lambda *_: gemini_transport)
    monkeypatch.setattr(httpx2.AsyncClient, "_transport_for_url", lambda *_: claude_transport)
    adapter = (
        ocr_cloud_reader._gemini_read if provider == "gemini" else ocr_cloud_reader._claude_read
    )
    result = await adapter("TEST_ONLY_OCR", settings.model, grant, prepared())
    assert result == {"model": "reported-model", "finish_reason": "stop", "text": GROUNDED}
    small = grant.model_copy(update={"max_response_bytes": 9})
    with pytest.raises(OcrError, match="response_too_large"):
        await adapter("TEST_ONLY_OCR", settings.model, small, prepared())
    host = {"gemini": "generativelanguage.googleapis.com", "claude": "api.anthropic.com"}[provider]
    assert seen == [host, host]
