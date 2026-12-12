"""No-network accounting and wire tests for the opt-in Gemini diagnostic."""

from __future__ import annotations

import asyncio
import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx
import pytest
from google import genai
from google.genai import types

from image_correction.config import load_runtime_settings
from image_correction.contracts import CloudLogicalCallCapabilityError
from image_correction.gemini_call_ledger import (
    GeminiCallLedger,
    GeminiCallLedgerError,
    GeminiCallRole,
)
from image_correction.gemini_planner_protocol_probe import run_probe
from image_correction.secrets import LoadedSecret
from tests.sqlite_support import TEST_SQLITE_POLICY

_DUMMY_KEY = "unit-test-secret-must-not-appear"


class _FakeSecretLoader:
    def __init__(self) -> None:
        self.paths: list[str] = []

    def load(self, path: str) -> LoadedSecret:
        self.paths.append(path)
        return LoadedSecret(_DUMMY_KEY)


def _fixture(
    project_root: Path, project_tmp: Path
) -> tuple[Any, GeminiCallLedger, _FakeSecretLoader]:
    resolved = load_runtime_settings("configs/r1-gemini-planner-e2e.example.yaml", project_root)
    # Recreate the historical slot-eight profile without downgrading today's
    # authorized eleven-call runtime profile or reopening the real ledger.
    planner = resolved.settings.requirement_planner
    assert planner is not None
    settings = resolved.settings.model_copy(
        update={
            "requirement_planner": planner.model_copy(
                update={"gemini_planner_logical_call_limit": 9}
            )
        }
    )
    resolved = replace(resolved, settings=settings)
    ledger = GeminiCallLedger(
        project_root,
        project_tmp / "probe-ledger.sqlite3",
        planner_limit=9,
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        busy_timeout_ms=5_000,
    )
    return resolved, ledger, _FakeSecretLoader()


async def _seed_seven(ledger: GeminiCallLedger) -> None:
    for index in range(7):
        prior = await ledger.reserve(GeminiCallRole.PLANNER, f"prior-{index}")
        assert await ledger.claim_transport_attempt(prior)
        await ledger.settle(prior, "failed")


def _factory(
    requests: list[httpx.Request],
    *,
    status: int = 200,
    response_text: str | None = "OK",
    expected_timeout_ms: int = 180_000,
    expected_trust_env: bool = False,
) -> Any:
    async def transport(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if status != 200:
            return httpx.Response(
                status,
                json={"error": {"code": status, "message": _DUMMY_KEY}},
                request=request,
            )
        candidates: list[dict[str, Any]] = []
        if response_text is not None:
            candidates = [
                {
                    "content": {"role": "model", "parts": [{"text": response_text}]},
                    "finishReason": "STOP",
                }
            ]
        return httpx.Response(200, json={"candidates": candidates}, request=request)

    def create(*, api_key: str, http_options: types.HttpOptions) -> genai.Client:
        assert api_key == _DUMMY_KEY
        assert http_options.timeout == expected_timeout_ms
        assert http_options.retry_options is not None
        assert http_options.retry_options.attempts == 1
        # Decision 479: the fallback block's profile value, in both transport argument dictionaries.
        assert http_options.client_args is not None and http_options.async_client_args is not None
        assert http_options.client_args["trust_env"] is expected_trust_env
        assert http_options.async_client_args["trust_env"] is expected_trust_env
        return genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(
                timeout=http_options.timeout,
                retry_options=http_options.retry_options,
                async_client_args={"transport": httpx.MockTransport(transport)},
            ),
        )

    return create


@pytest.mark.asyncio
async def test_minimal_probe_one_text_only_call_and_idempotent_replay(
    project_root: Path, project_tmp: Path
) -> None:
    resolved, ledger, loader = _fixture(project_root, project_tmp)
    await _seed_seven(ledger)
    requests: list[httpx.Request] = []
    factory = _factory(requests)
    result = await run_probe(
        resolved,
        "different-probe-id",
        secret_loader=loader,  # type: ignore[arg-type]
        client_factory=factory,
        call_ledger=ledger,
    )
    assert result.status == "generated"
    assert result.planner_sequence == 8
    assert result.physical_attempts == 1
    assert await ledger.used(GeminiCallRole.PLANNER) == 8
    assert await ledger.used(GeminiCallRole.IMAGE_EDIT) == 0
    assert len(requests) == 1
    assert ":generateContent" in str(requests[0].url)
    body = json.loads(requests[0].content)
    assert body["contents"] == [{"parts": [{"text": "Reply with OK."}], "role": "user"}]
    assert "generationConfig" not in body
    assert "systemInstruction" not in body
    assert "responseSchema" not in json.dumps(body)
    assert "inlineData" not in json.dumps(body)
    assert _DUMMY_KEY not in repr(result)
    with pytest.raises(ValueError, match="already exists"):
        await run_probe(
            resolved,
            "different-probe-id",
            secret_loader=loader,  # type: ignore[arg-type]
            client_factory=factory,
            call_ledger=ledger,
        )
    assert len(requests) == 1


@pytest.mark.asyncio
async def test_minimal_probe_uses_the_fallback_blocks_trust_env(
    project_root: Path, project_tmp: Path
) -> None:
    resolved, ledger, loader = _fixture(project_root, project_tmp)
    planner = resolved.settings.requirement_planner
    assert planner is not None and planner.gemini_fallback.trust_env is False
    fallback = planner.gemini_fallback.model_copy(update={"trust_env": True})
    resolved = replace(
        resolved,
        settings=resolved.settings.model_copy(
            update={"requirement_planner": planner.model_copy(update={"gemini_fallback": fallback})}
        ),
    )
    await _seed_seven(ledger)
    result = await run_probe(
        resolved,
        "trust-env-probe",
        secret_loader=loader,  # type: ignore[arg-type]
        client_factory=_factory([], expected_trust_env=True),
        call_ledger=ledger,
    )
    assert result.status == "generated"


@pytest.mark.asyncio
async def test_minimal_probe_sends_the_profile_model_and_refuses_an_unusable_one(
    project_root: Path, project_tmp: Path
) -> None:
    """Item 18: the probe names no model of its own; the profile's model decides."""

    resolved, ledger, loader = _fixture(project_root, project_tmp)
    await _seed_seven(ledger)
    requests: list[httpx.Request] = []
    result = await run_probe(
        resolved,
        "model-probe",
        secret_loader=loader,  # type: ignore[arg-type]
        client_factory=_factory(requests),
        call_ledger=ledger,
    )
    planner = resolved.settings.requirement_planner
    assert result.status == "generated" and planner is not None
    assert f"/models/{planner.gemini_fallback.model}:generateContent" in str(requests[0].url)
    gemini = resolved.settings.gemini
    assert gemini is not None
    for update, message in (
        ({"model": "gemini-9-unreviewed"}, "not a reviewed Gemini model"),
        ({"model": "gemini-3.1-flash-lite-image"}, "is a image model, not a text model"),
    ):
        bad_fallback = planner.gemini_fallback.model_copy(update=update)
        bad = replace(
            resolved,
            settings=resolved.settings.model_copy(
                update={
                    "requirement_planner": planner.model_copy(
                        update={"gemini_fallback": bad_fallback}
                    )
                }
            ),
        )
        with pytest.raises(ValueError, match=message):
            await run_probe(
                bad,
                "bad-model-probe",
                secret_loader=loader,  # type: ignore[arg-type]
                client_factory=_factory([]),
                call_ledger=ledger,
            )
    unapproved = replace(
        resolved,
        settings=resolved.settings.model_copy(
            update={
                "gemini": gemini.model_copy(
                    update={"approved_models": ("gemini-3.1-flash-lite-image",)}
                )
            }
        ),
    )
    with pytest.raises(ValueError, match=r"not in gemini\.approved_models"):
        await run_probe(
            unapproved,
            "unapproved-model-probe",
            secret_loader=loader,  # type: ignore[arg-type]
            client_factory=_factory([]),
            call_ledger=ledger,
        )
    assert await ledger.used(GeminiCallRole.PLANNER) == 8


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [400, 429])
async def test_minimal_probe_provider_rejection_has_one_attempt_and_no_leak(
    project_root: Path, project_tmp: Path, status: int
) -> None:
    resolved, ledger, loader = _fixture(project_root, project_tmp)
    await _seed_seven(ledger)
    requests: list[httpx.Request] = []
    result = await run_probe(
        resolved,
        f"http-{status}",
        secret_loader=loader,  # type: ignore[arg-type]
        client_factory=_factory(requests, status=status),
        call_ledger=ledger,
    )
    assert result.status == "provider_rejected"
    assert result.http_status == status
    assert result.physical_attempts == 1
    assert _DUMMY_KEY not in repr(result)
    assert len(requests) == 1
    assert await ledger.used(GeminiCallRole.PLANNER) == 8


@pytest.mark.asyncio
async def test_minimal_probe_invalid_response_is_not_success(
    project_root: Path, project_tmp: Path
) -> None:
    resolved, ledger, loader = _fixture(project_root, project_tmp)
    await _seed_seven(ledger)
    result = await run_probe(
        resolved,
        "empty-response",
        secret_loader=loader,  # type: ignore[arg-type]
        client_factory=_factory([], response_text=None),
        call_ledger=ledger,
    )
    assert result.status == "response_invalid"
    assert await ledger.used(GeminiCallRole.PLANNER) == 8


@pytest.mark.asyncio
async def test_minimal_probe_invalid_identifier_stops_before_loader(
    project_root: Path, project_tmp: Path
) -> None:
    resolved, ledger, loader = _fixture(project_root, project_tmp)
    with pytest.raises(ValueError, match="probe_id"):
        await run_probe(
            resolved,
            "BAD/identifier",
            secret_loader=loader,  # type: ignore[arg-type]
            client_factory=_factory([]),
            call_ledger=ledger,
        )
    assert loader.paths == []
    assert await ledger.used(GeminiCallRole.PLANNER) == 0


@pytest.mark.asyncio
async def test_minimal_probe_nondefault_deadline_uses_eighth_slot(
    project_root: Path, project_tmp: Path
) -> None:
    resolved, ledger, loader = _fixture(project_root, project_tmp)
    await _seed_seven(ledger)
    planner = resolved.settings.requirement_planner
    assert planner is not None
    settings = replace(
        resolved,
        settings=resolved.settings.model_copy(
            update={
                "requirement_planner": planner.model_copy(update={"request_timeout_seconds": 42.0})
            }
        ),
    )
    requests: list[httpx.Request] = []
    result = await run_probe(
        settings,
        "eighth-slot",
        secret_loader=loader,  # type: ignore[arg-type]
        client_factory=_factory(requests, expected_timeout_ms=42_000),
        call_ledger=ledger,
    )
    assert result.status == "generated"
    assert result.planner_sequence == 8
    assert await ledger.used(GeminiCallRole.PLANNER) == 8
    assert await ledger.used(GeminiCallRole.IMAGE_EDIT) == 0
    assert len(requests) == 1


@pytest.mark.asyncio
async def test_minimal_probe_cannot_spend_pipeline_reserved_ninth_slot(
    project_root: Path, project_tmp: Path
) -> None:
    resolved, ledger, loader = _fixture(project_root, project_tmp)
    await _seed_seven(ledger)
    other = await ledger.reserve(GeminiCallRole.PLANNER, "competing-eighth-call")
    assert other.sequence_number == 8
    requests: list[httpx.Request] = []
    with pytest.raises(GeminiCallLedgerError, match="expected slot"):
        await run_probe(
            resolved,
            "must-not-spend-nine",
            secret_loader=loader,  # type: ignore[arg-type]
            client_factory=_factory(requests),
            call_ledger=ledger,
        )
    assert requests == []
    assert await ledger.used(GeminiCallRole.PLANNER) == 8
    assert await ledger.used(GeminiCallRole.IMAGE_EDIT) == 0


@pytest.mark.asyncio
async def test_minimal_probe_cancel_is_accounted_and_closes(
    project_root: Path, project_tmp: Path
) -> None:
    resolved, ledger, loader = _fixture(project_root, project_tmp)
    await _seed_seven(ledger)
    entered = asyncio.Event()

    class SlowModels:
        async def generate_content(self, **kwargs: Any) -> Any:
            entered.set()
            await asyncio.Future[None]()
            raise AssertionError("unreachable")

    class SlowAsyncClient:
        def __init__(self) -> None:
            self.models = SlowModels()
            self.closed = False

        async def aclose(self) -> None:
            self.closed = True

    class SlowClient:
        def __init__(self) -> None:
            self.aio = SlowAsyncClient()
            self.closed = False

        def close(self) -> None:
            self.closed = True

    client = SlowClient()

    def factory(*, api_key: str, http_options: types.HttpOptions) -> SlowClient:
        return client

    task = asyncio.create_task(
        run_probe(
            resolved,
            "cancelled-probe",
            secret_loader=loader,  # type: ignore[arg-type]
            client_factory=factory,
            call_ledger=ledger,
        )
    )
    await asyncio.wait_for(entered.wait(), timeout=5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert await ledger.used(GeminiCallRole.PLANNER) == 8
    replay = await ledger.reserve(
        GeminiCallRole.PLANNER,
        "minimal-generate-probe:cancelled-probe",
        expected_sequence=8,
    )
    assert replay.state == "cancelled"
    assert await ledger.attempts_used(replay) == 1
    assert client.closed and client.aio.closed


@pytest.mark.asyncio
async def test_minimal_probe_refuses_unsupported_logical_calls_before_loader(
    project_root: Path, project_tmp: Path
) -> None:
    resolved, ledger, loader = _fixture(project_root, project_tmp)
    correction = resolved.settings.correction
    assert correction is not None
    budget = correction.cloud_budget.model_copy(update={"max_planner_logical_calls": 2})
    resolved = replace(
        resolved,
        settings=resolved.settings.model_copy(
            update={"correction": correction.model_copy(update={"cloud_budget": budget})}
        ),
    )
    with pytest.raises(CloudLogicalCallCapabilityError, match="fallback planner"):
        await run_probe(
            resolved,
            "unsupported-count",
            secret_loader=loader,  # type: ignore[arg-type]
            client_factory=_factory([]),
            call_ledger=ledger,
        )
    assert loader.paths == []
    assert await ledger.used(GeminiCallRole.PLANNER) == 0
