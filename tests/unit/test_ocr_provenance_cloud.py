"""Synthetic contracts for OCR upstream identity and approved provider selection."""

import asyncio
import hashlib
import json
from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import httpx2
import pytest
import yaml
from anthropic.types import Message, TextBlock
from google.genai import types
from pydantic import ValidationError

from image_correction import claude_client, ocr_cloud_reader
from image_correction.claude_call_ledger import ClaudeCallLedger
from image_correction.claude_usd_budget import ClaudeUsdCall
from image_correction.config import ConfigurationError, TextVerificationSettings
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


def active_settings(
    provider: str, *, minimum_request_timeout_seconds: float | None = None, **changes: object
) -> OcrSettings:
    raw = raw_profile(f"ocr-{provider}")
    if minimum_request_timeout_seconds is not None:
        raw["request_timeout_seconds"] = max(
            raw["request_timeout_seconds"], minimum_request_timeout_seconds
        )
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


def authorize(provider: str, root: Path, *, credit: float = 100.0, initialize_owner: bool = True):
    resolved = cloud_profile(provider)
    verification = resolved.settings.verification.model_copy(
        update={"attesting_providers": (provider,)}
    )
    paths = ProjectPaths(root)
    owner = resolved.ocr_claude_owner
    if owner is not None:
        source = owner.settings
        usd = source.escalation.budget.usd.model_copy(
            update={
                "monthly_credit_usd": {datetime.now(UTC).strftime("%Y-%m"): credit},
                "time_zone": "UTC",
                "pacing": "off",
            }
        )
        budget = source.escalation.budget.model_copy(update={"usd": usd})
        escalation = source.escalation.model_copy(update={"budget": budget})
        owner = replace(
            owner,
            profile=root / "configs/dev.yaml",
            settings=source.model_copy(update={"escalation": escalation}),
        )
        if initialize_owner:
            ClaudeCallLedger(paths, owner.settings.ledger)
    return replace(
        resolved,
        project_paths=paths,
        settings=resolved.settings.model_copy(update={"verification": verification}),
        ocr_claude_owner=owner,
    )


def claude_double(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []

    async def create(**kwargs: Any) -> Message:
        calls.append(kwargs)
        return Message.model_construct(
            model=kwargs["model"],
            content=[TextBlock(type="text", text=GROUNDED)],
            stop_reason="end_turn",
            usage=SimpleNamespace(input_tokens=2, output_tokens=3),
        )

    async def close() -> None:
        pass

    async def official(**kwargs: Any):
        assert kwargs["api_key"] == "TEST_ONLY_OCR"
        assert kwargs["base_url"] == "https://api.anthropic.com"
        assert kwargs["max_retries"] == 0 and kwargs["ocr"]
        return SimpleNamespace(messages=SimpleNamespace(create=create), close=close)

    monkeypatch.setattr(claude_client, "official_claude_client", official)
    return calls


def ledger_rows(resolved: Any, query: str) -> list[Any]:
    owner = resolved.ocr_claude_owner
    assert owner is not None
    ledger = owner.settings.ledger
    path = resolved.project_paths.root / ledger.path
    with closing(SqliteDriver(ledger.sqlite_policy()).connect(path)) as db:
        return db.execute(query).fetchall()


def cloud_backend(resolved: Any, settings: OcrSettings):
    return ocr_cloud_reader.cloud_backend_from_settings(
        resolved, settings, read_service_key=lambda _: "TEST_ONLY_OCR"
    )


async def read_one(backend: ocr_cloud_reader.CloudOcrBackend):
    (result,) = await backend._read_batch([prepared()], asyncio.get_running_loop().time() + 10)
    return result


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
@pytest.mark.parametrize(
    ("seconds", "busy_timeout_ms"),
    [(1.25, 1250), (1e300, (((2**31) - 1) // 1000) * 1000)],
)
def test_cloud_sqlite_override_selects_the_ledger_driver(
    provider: str,
    seconds: float,
    busy_timeout_ms: int,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    policy = SqlitePolicy("stdlib", "3.0.0", "Test-only SQLite engine override.")
    settings = active_settings(
        provider,
        sqlite_driver=policy.driver,
        sqlite_minimum_version=policy.minimum_version,
        sqlite_accepted_risk=policy.accepted_risk,
        call_timeout_seconds=seconds,
        minimum_request_timeout_seconds=seconds * 2,
    )
    grant = settings.cloud
    assert grant is not None
    selected: list[SqlitePolicy] = []
    opened: list[tuple[Path, int]] = []

    def capture_policy(selected_policy: SqlitePolicy) -> SqliteDriver:
        selected.append(selected_policy)
        driver = SqliteDriver(selected_policy)
        connect = driver.connect

        def capture_connection(path: Path, *, timeout: float) -> Any:
            connection = connect(path, timeout=timeout)
            opened.append((path, connection.execute("PRAGMA busy_timeout").fetchone()[0]))
            return connection

        monkeypatch.setattr(driver, "connect", capture_connection)
        return driver

    monkeypatch.setattr(ocr_cloud_reader, "SqliteDriver", capture_policy, raising=False)
    # This is the independent driver check for the standalone count DB (including
    # the historical Claude DB). Live Claude count writes now use the owner driver.
    ocr_cloud_reader.OcrCallWindow(tmp_path / grant.ledger_path, provider, grant).reserve(
        grant.call_timeout_seconds
    )
    assert selected == [policy]
    assert opened == [(tmp_path / grant.ledger_path, busy_timeout_ms)]


def test_cloud_sqlite_setup_failure_is_refused(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def unavailable(_: SqlitePolicy) -> SqliteDriver:
        raise SqliteSetupError("Test-only unavailable engine.")

    monkeypatch.setattr(ocr_cloud_reader, "SqliteDriver", unavailable, raising=False)
    with pytest.raises(OcrError, match="setup_refused"):
        ocr_cloud_reader.cloud_backend_from_settings(
            authorize("gemini", tmp_path),
            active_settings("gemini"),
            read_service_key=lambda _: "TEST_ONLY_OCR",
        )
    assert not (tmp_path / "runs").exists()


@pytest.mark.asyncio
@pytest.mark.parametrize("provider", ["gemini", "claude"])
async def test_cloud_factory_dispatches_verified_sdk_shape_and_persistent_budget(
    provider: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    resolved = authorize(provider, tmp_path)
    settings = (
        active_settings(provider, expected_upstream_model="observed-model")
        if provider == "gemini"
        else active_settings(provider)
    )
    grant = settings.cloud
    assert grant is not None
    calls: list[dict[str, Any]] = claude_double(monkeypatch) if provider == "claude" else []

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

    async def aclose() -> None:
        pass

    def gemini_client(**kwargs: Any):
        assert kwargs["api_key"] == "TEST_ONLY_OCR" and kwargs["trust_env"] is False
        assert kwargs["http_options"].retry_options.attempts == 1
        return SimpleNamespace(
            close=lambda: None,
            aio=SimpleNamespace(models=SimpleNamespace(generate_content=generate), aclose=aclose),
        )

    monkeypatch.setattr(ocr_cloud_reader, "pinned_gemini_client", gemini_client)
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
            assert observation.model == grant.expected_upstream_model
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


@pytest.mark.asyncio
async def test_claude_usd_refusal_does_not_spend_the_ocr_grant(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = claude_double(monkeypatch)
    resolved = authorize("claude", tmp_path, credit=0)
    settings = active_settings("claude", max_calls=1)
    refused = await read_one(cloud_backend(resolved, settings))
    assert isinstance(refused, OcrError) and refused.code == "reader_budget_exhausted"
    assert calls == []
    assert ledger_rows(resolved, "SELECT * FROM claude_call_reservations") == []
    assert ledger_rows(resolved, "SELECT name FROM sqlite_schema WHERE name='ocr_windows'") == []
    # The exact same grant is still available when the USD owner approves credit.
    topped_up = authorize("claude", tmp_path)
    assert isinstance(await read_one(cloud_backend(topped_up, settings)), dict)
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_claude_count_refusal_leaves_shared_usd_unchanged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = claude_double(monkeypatch)
    resolved = authorize("claude", tmp_path)
    settings = active_settings("claude", max_calls=1)
    clients = [cloud_backend(resolved, settings), cloud_backend(resolved, settings)]
    responses = await asyncio.gather(*(read_one(backend) for backend in clients))
    (refused,) = [response for response in responses if isinstance(response, OcrError)]
    assert refused.code == "reader_budget_exhausted"
    assert sum(isinstance(response, dict) for response in responses) == len(calls) == 1
    before = ledger_rows(resolved, "SELECT * FROM claude_escalation_spend")
    denied_again = await read_one(clients[0])
    assert isinstance(denied_again, OcrError) and denied_again.code == "reader_budget_exhausted"
    assert ledger_rows(resolved, "SELECT * FROM claude_escalation_spend") == before
    assert len(before) == len(calls) == 1
    assert ledger_rows(resolved, "SELECT used FROM ocr_windows") == [(1,)]


@pytest.mark.asyncio
async def test_claude_ocr_books_configured_role_and_ordinary_reader_can_reserve(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    claude_double(monkeypatch)
    resolved = authorize("claude", tmp_path)
    settings = active_settings("claude")
    assert isinstance(await read_one(cloud_backend(resolved, settings)), dict)
    (row,) = ledger_rows(
        resolved,
        "SELECT r.role,r.purpose,r.state,r.receipt_json,s.model_id,s.attempts,s.max_output_tokens "
        "FROM claude_call_reservations r JOIN claude_escalation_spend s USING(call_id)",
    )
    assert row[:3] == ("ocr_cloud", "ocr", "succeeded")
    assert row[4:] == (settings.model, 1, 71)
    assert json.loads(row[3]) == {"input_tokens": 2, "output_tokens": 3, "stop_reason": "end_turn"}
    owner = resolved.ocr_claude_owner
    assert owner is not None
    ledger = ClaudeCallLedger(resolved.project_paths, owner.settings.ledger)
    budget = owner.settings.escalation.budget
    assert all(value == 0 for value in ledger.counts().values())
    assert ledger.usd_status(budget).month_spend == Fraction(17, 10_000_000)
    assert (
        ledger.reserve(
            "existing-evaluation-reader",
            "0" * 64,
            "planner",
            budget.usd,
            ClaudeUsdCall.models_request(settings.model),
        ).role
        == "planner"
    )


def ocr_config_fixture(root: Path) -> tuple[Path, dict[str, Any], dict[str, Any]]:
    config = root / "configs"
    (config / "providers").mkdir(parents=True)
    approved = cloud_profile("claude").ocr_claude_owner
    assert approved is not None
    source = Path(approved.settings.capability_snapshot_path)
    (root / source).write_bytes((ROOT / source).read_bytes())
    owner = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    ocr_path = ROOT / "configs/services/ocr-claude.example.yaml"
    ocr = yaml.safe_load(ocr_path.read_text(encoding="utf-8"))
    return config, owner, ocr


@pytest.mark.parametrize("missing", ["role", "price"])
def test_claude_ocr_refuses_missing_role_or_price_at_profile_load(
    missing: str, tmp_path: Path
) -> None:
    config, owner, ocr = ocr_config_fixture(tmp_path)
    if missing == "role":
        del ocr["ocr"]["cloud"]["claude_usd"]["role"]
    else:
        owner["claude"]["escalation"]["budget"]["usd"]["prices_usd_per_mtok"].clear()
    (config / "dev.yaml").write_text(yaml.safe_dump(owner), encoding="utf-8")
    profile = config / "ocr.yaml"
    profile.write_text(yaml.safe_dump(ocr), encoding="utf-8")
    with pytest.raises(ConfigurationError):
        load_ocr_service_settings(profile, tmp_path)


def test_claude_ocr_refuses_used_historical_count_file_at_profile_load(tmp_path: Path) -> None:
    config, owner, ocr = ocr_config_fixture(tmp_path)
    (config / "dev.yaml").write_text(yaml.safe_dump(owner), encoding="utf-8")
    grant = active_settings("claude").cloud
    assert grant is not None
    ocr["ocr"]["cloud"].update(grant.model_dump())
    profile = config / "ocr.yaml"
    profile.write_text(yaml.safe_dump(ocr), encoding="utf-8")
    historical = tmp_path / grant.ledger_path
    load_ocr_service_settings(profile, tmp_path)
    assert not historical.exists()
    historical.parent.mkdir(parents=True)
    historical.touch()
    load_ocr_service_settings(profile, tmp_path)
    ocr_cloud_reader.OcrCallWindow(historical, "claude", grant).reserve(1)
    with pytest.raises(ConfigurationError, match="historical grant exists") as error:
        load_ocr_service_settings(profile, tmp_path)
    assert str(historical) in str(error.value)


def test_claude_ocr_does_not_create_a_new_owner_or_load_key(tmp_path: Path) -> None:
    resolved = authorize("claude", tmp_path, initialize_owner=False)
    with pytest.raises(OcrError, match="setup_refused"):
        ocr_cloud_reader.cloud_backend_from_settings(
            resolved,
            active_settings("claude"),
            read_service_key=lambda _: pytest.fail("missing owner reached credential loading"),
        )
    assert not (tmp_path / "runs").exists()


@pytest.mark.asyncio
async def test_claude_ocr_uses_overridden_owner_profile_credit_and_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, owner, ocr = ocr_config_fixture(tmp_path)
    usd = owner["claude"]["escalation"]["budget"]["usd"]
    usd.update(
        {"time_zone": "UTC", "monthly_credit_usd": {datetime.now(UTC).strftime("%Y-%m"): 0.0}}
    )
    owner["claude"]["ledger"]["path"] = "runs/other-owner/claude.sqlite"
    owner_path = config / "other-owner.yaml"
    owner_path.write_text(yaml.safe_dump(owner), encoding="utf-8")
    grant = active_settings("claude").cloud
    assert grant is not None
    ocr["ocr"]["cloud"].update(grant.model_dump())
    ocr["ocr"]["cloud"]["claude_usd"]["owner_profile"] = "configs/other-owner.yaml"
    ocr["verification"]["attesting_providers"] = ["local", "claude"]
    profile = config / "ocr.yaml"
    profile.write_text(yaml.safe_dump(ocr), encoding="utf-8")
    resolved = load_ocr_service_settings(profile, tmp_path)
    priced = resolved.ocr_claude_owner
    assert priced is not None and priced.profile == owner_path
    ClaudeCallLedger(resolved.project_paths, priced.settings.ledger)
    calls = claude_double(monkeypatch)
    refused = await read_one(cloud_backend(resolved, require_ocr_service_settings(resolved)))
    assert isinstance(refused, OcrError) and refused.code == "reader_budget_exhausted"
    assert calls == []
    assert (tmp_path / "runs/other-owner/claude.sqlite").is_file()
    assert not (tmp_path / "runs/claude-provider/call-ledger.sqlite3").exists()


@pytest.mark.asyncio
async def test_claude_ocr_cancellation_before_transport_releases_both_holds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolved = authorize("claude", tmp_path)
    settings = active_settings("claude", max_calls=1)
    entered = asyncio.Event()

    async def opening(**kwargs: Any) -> None:
        entered.set()
        await asyncio.Future()

    monkeypatch.setattr(claude_client, "official_claude_client", opening)
    task = asyncio.create_task(read_one(cloud_backend(resolved, settings)))
    try:
        await asyncio.wait_for(entered.wait(), timeout=5)
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert ledger_rows(resolved, "SELECT used FROM ocr_windows") == [(0,)]
    assert ledger_rows(resolved, "SELECT state FROM claude_call_reservations") == [("cancelled",)]
    owner = resolved.ocr_claude_owner
    assert owner is not None
    ledger = ClaudeCallLedger(resolved.project_paths, owner.settings.ledger)
    assert ledger.usd_status(owner.settings.escalation.budget).month_spend == 0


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
    provider: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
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
    safe_transport = claude_client.safe_claude_http_transport
    monkeypatch.setattr(
        claude_client,
        "safe_claude_http_transport",
        lambda key, limit, **kw: safe_transport(key, limit, claude_transport, **kw),
    )
    resolved = authorize(provider, tmp_path)

    async def invoke(current: OcrSettings):
        result = await read_one(cloud_backend(resolved, current))
        if isinstance(result, OcrError):
            raise result
        return result

    result = await invoke(settings)
    assert result == {"model": "reported-model", "finish_reason": "stop", "text": GROUNDED}
    small = grant.model_copy(update={"max_response_bytes": 9})
    with pytest.raises(OcrError, match="response_too_large"):
        await invoke(settings.model_copy(update={"cloud": small}))
    host = {"gemini": "generativelanguage.googleapis.com", "claude": "api.anthropic.com"}[provider]
    assert seen == [host, host]
