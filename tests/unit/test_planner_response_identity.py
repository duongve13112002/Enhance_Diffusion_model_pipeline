"""CPU doubles for identity evidence on rejected provider replies."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import anthropic
import httpx2
import pytest
from hypothesis import example, given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.claude_call_ledger import (
    ClaudeCallState,
    ClaudeLedgerError,
    ClaudeReservation,
)
from image_correction.claude_client import (
    CLAUDE_API_ORIGIN,
    _OfficialClaudeClient,
    safe_claude_http_transport,
)
from image_correction.claude_requirement_provider import (
    ClaudeRequirementPlannerProvider,
    claude_planner_descriptor,
    planner_call_id_prefix,
)
from image_correction.claude_settings import ClaudeSettings
from image_correction.planner_schema_diagnostics import (
    PlannerSchemaCategory,
    PlannerSchemaClassification,
)
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.requirement_ledger import (
    PlannerAttemptEvidence,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
)
from image_correction.requirement_planner import (
    PlannerProviderDescriptor,
    PlannerProviderError,
    PlannerProviderKind,
    PlannerRejectedResponseIdentity,
    RequirementPlannerService,
    RequirementPlanningInvocation,
)
from tests.config_factories import make_requirement_planner_service
from tests.unit.claude_fixtures import FakeClient, client, message, with_price_row
from tests.unit.test_claude_ledger_window_roles import window_profile

MODEL = "claude-haiku-5-5"
REVISED_MODEL = "claude-sonnet-5-5"
PAYLOAD_REFUSED = json.dumps(
    {
        "contract_version": "5",
        "requirements": [{"segment": 0, "kind": "entity", "excerpt": "fox", "image_index": 0}],
    }
)
PAYLOAD_VALID = json.dumps(
    {
        "contract_version": "5",
        "stage": "requirement_planning",
        "coverage_complete": True,
        "source_selectors": [],
        "requirements": [{"segment": 0, "kind": "entity", "excerpt": "fox", "atomic": True}],
        "non_visual": [{"segment": 0, "excerpt": "A"}],
    }
)
REJECTED_DIGEST = hashlib.sha256(PAYLOAD_REFUSED.encode()).hexdigest()


def _envelope(text: str = PAYLOAD_REFUSED, **changes: Any) -> bytes:
    body = {
        "id": "msg_test",
        "type": "message",
        "role": "assistant",
        "model": MODEL,
        "stop_reason": "end_turn",
        "content": [{"type": "text", "text": text}],
        "usage": {"input_tokens": 12, "output_tokens": 4},
        **changes,
    }
    return json.dumps(body).encode()


class _SdkHTTPDouble:
    """The HTTP transport is a double. SDK, transport guards and decoders are real."""

    def __init__(self, *responses: bytes | Exception) -> None:
        self._responses = iter(responses)
        self.requests: list[httpx2.Request] = []
        self.clients: list[anthropic.AsyncAnthropic] = []

    def _respond(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        reply = next(self._responses)
        if isinstance(reply, Exception):
            raise reply
        return httpx2.Response(200, content=reply, headers={"request-id": "req_test"})

    def __call__(
        self,
        *,
        api_key: str,
        base_url: str,
        timeout: float,
        max_retries: int,
        max_response_bytes: int,
    ) -> _OfficialClaudeClient:
        guarded = safe_claude_http_transport(
            api_key, max_response_bytes, httpx2.MockTransport(self._respond)
        )
        sdk = anthropic.AsyncAnthropic(
            api_key=api_key,
            base_url=base_url,
            timeout=timeout,
            max_retries=max_retries,
            http_client=httpx2.AsyncClient(
                transport=guarded, follow_redirects=False, trust_env=False
            ),
        )
        self.clients.append(sdk)
        return _OfficialClaudeClient(sdk, max_response_bytes, guarded)


def _planner(
    provider: ClaudeRequirementPlannerProvider, repair_attempts: int = 0
) -> RequirementPlannerService:
    return make_requirement_planner_service(
        primary=provider,
        include_source_image=False,
        primary_repair_attempts=repair_attempts,
        max_attempts=1 + repair_attempts,
    )


def _invocation() -> RequirementPlanningInvocation:
    return RequirementPlanningInvocation(
        request_id="gen-response-identity",
        allow_cloud=True,
        edit_instruction=False,
        source_image=None,
        original_prompt=build_prompt_envelope(
            prompt_id="original_prompt",
            role=PromptRole.ORIGINAL,
            raw_content="A fox.",
            declared_format=PromptFormat.NATURAL_LANGUAGE,
        ),
    )


def _named_window_settings(repair_attempts: int = 0, **updates: Any) -> ClaudeSettings:
    raw = window_profile(on=("planner", "reader"), planner=2, reader=1, total=3)
    raw["roles"]["planner_primary"]["repair_attempts"] = repair_attempts
    raw.update(updates)
    return ClaudeSettings.model_validate(with_price_row(raw, raw["model_id"]))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("envelope", "origin", "category", "outcome", "verified"),
    [
        (_envelope(), None, "payload_validation", "response_failure", True),
        (
            _envelope(),
            "https://anthropic.example.invalid",
            "payload_validation",
            "response_failure",
            False,
        ),
        (_envelope(model=REVISED_MODEL), None, None, "response_failure", False),
        (_envelope(model=MODEL + "\u200b"), None, None, "response_failure", False),
        (_envelope(model=None), None, None, "response_failure", False),
        (
            _envelope().replace(f'"model": "{MODEL}", '.encode(), b""),
            None,
            None,
            "response_failure",
            False,
        ),
        (
            _envelope().replace(b'{"id":', b'{"model":"unproved","id":', 1),
            None,
            "payload_validation",
            "response_failure",
            False,
        ),
        (_envelope(stop_reason="refusal"), None, None, "safety_blocked", False),
        (_envelope(stop_reason="max_tokens"), None, None, "response_failure", False),
        (_envelope(text="{"), None, "json_structure", "response_failure", False),
        (b"{", None, None, "response_failure", False),
        (httpx2.ReadTimeout("CPU transport double"), None, None, "deadline_exceeded", False),
    ],
    ids=(
        "matching",
        "other-origin",
        "wrong-model",
        "lookalike-model",
        "null-model",
        "omitted-model",
        "duplicate-model",
        "refused",
        "truncated",
        "invalid-payload-json",
        "invalid-envelope",
        "transport-timeout",
    ),
)
async def test_named_primary_records_only_the_actual_rejected_response_identity(
    tmp_path: Path,
    envelope: bytes | Exception,
    origin: str | None,
    category: str | None,
    outcome: str,
    verified: bool,
) -> None:
    config = _named_window_settings(base_url=origin)
    stage, ledger, _ = client(tmp_path, configured=config)
    factory = _SdkHTTPDouble(envelope)
    stage._client_factory = factory
    invoked = _invocation()
    result = await _planner(ClaudeRequirementPlannerProvider(stage)).plan(invoked)

    (attempt,) = result.ledger.planner_attempts
    assert attempt.provider_id == "claude" and attempt.model_id == config.model_id
    assert attempt.attempt is PlannerAttemptKind.NORMAL
    assert attempt.outcome == outcome and attempt.schema_error_category == category
    assert attempt.response_identity_verified is verified
    assert ("response_identity_verified" in attempt.model_dump()) is verified
    assert len(factory.requests) == 1 and factory.clients[0].is_closed()
    assert factory.requests[0].url.host == httpx2.URL(origin or CLAUDE_API_ORIGIN).host
    assert json.loads(factory.requests[0].content)["model"] == config.model_id
    if category == "payload_validation":
        assert attempt.response_sha256 == REJECTED_DIGEST
        assert ledger.counts()["successful"] == 1
        (evidence_path,) = (tmp_path / config.evidence_directory).glob("claude-*.json")
        receipt = json.loads(evidence_path.read_bytes())
        assert receipt["state"] == "succeeded" and receipt["role"] == "planner"
        assert receipt["call_id"] == planner_call_id_prefix(invoked.request_id) + "normal"
        assert receipt["receipt"]["response_identity_verified"] is True
        assert receipt["receipt"]["response_sha256"] == attempt.response_sha256


@pytest.mark.asyncio
async def test_simple_message_double_does_not_supply_official_response_proof(
    tmp_path: Path,
) -> None:
    stage, _, _ = client(tmp_path, fake=FakeClient(message(PAYLOAD_REFUSED)))
    result = await _planner(ClaudeRequirementPlannerProvider(stage)).plan(_invocation())
    (attempt,) = result.ledger.planner_attempts
    assert attempt.schema_error_category == "payload_validation"
    assert attempt.response_sha256 == REJECTED_DIGEST
    assert not attempt.response_identity_verified


@pytest.mark.asyncio
async def test_planner_response_proof_tracks_the_configured_model(tmp_path: Path) -> None:
    config = _named_window_settings(model_id=REVISED_MODEL)
    stage, _, _ = client(tmp_path, configured=config)
    factory = _SdkHTTPDouble(_envelope(model=REVISED_MODEL))
    stage._client_factory = factory
    result = await _planner(ClaudeRequirementPlannerProvider(stage)).plan(_invocation())
    (attempt,) = result.ledger.planner_attempts
    assert attempt.response_identity_verified and attempt.model_id == REVISED_MODEL
    assert json.loads(factory.requests[0].content)["model"] == REVISED_MODEL
    raw = _named_window_settings().model_dump()
    del raw["model_id"]
    with pytest.raises(ValidationError, match="must declare every setting"):
        ClaudeSettings.model_validate(raw)
    with pytest.raises(ValidationError, match="must be an HTTPS origin"):
        _named_window_settings(base_url="http://api.anthropic.com")


@pytest.mark.asyncio
async def test_failed_settlement_cannot_supply_response_identity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stage, ledger, _ = client(tmp_path, configured=_named_window_settings())
    factory = _SdkHTTPDouble(_envelope())
    stage._client_factory = factory

    async def refuse_settlement(
        _reservation: ClaudeReservation,
        state: ClaudeCallState,
        receipt: Mapping[str, object],
    ) -> None:
        assert state == "succeeded"
        assert receipt["response_identity_verified"] is True
        assert receipt["response_sha256"] == REJECTED_DIGEST
        raise ClaudeLedgerError()

    monkeypatch.setattr(ledger, "asettle", refuse_settlement)
    result = await _planner(ClaudeRequirementPlannerProvider(stage)).plan(_invocation())
    (attempt,) = result.ledger.planner_attempts
    assert not attempt.response_identity_verified
    assert attempt.outcome is PlannerAttemptOutcome.PROVIDER_FAILURE
    assert attempt.schema_error_category is None and attempt.response_sha256 is None
    assert attempt.provider_failure_detail == "ClaudeLedgerError"
    assert len(factory.requests) == 1 and factory.clients[0].is_closed()
    assert ledger.counts()["successful"] == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("repair_text", "repair_model", "outcome", "verified"),
    [
        (PAYLOAD_VALID, MODEL, PlannerAttemptOutcome.SUCCEEDED, False),
        (
            PAYLOAD_REFUSED.replace('"image_index": 0', '"image_index": -1'),
            MODEL,
            PlannerAttemptOutcome.RESPONSE_FAILURE,
            True,
        ),
        (PAYLOAD_VALID, REVISED_MODEL, PlannerAttemptOutcome.RESPONSE_FAILURE, False),
    ],
    ids=("successful", "rejected-matching", "mismatched-model"),
)
async def test_each_repair_attempt_keeps_only_its_own_identity(
    tmp_path: Path,
    repair_text: str,
    repair_model: str,
    outcome: PlannerAttemptOutcome,
    verified: bool,
) -> None:
    stage, ledger, _ = client(tmp_path, configured=_named_window_settings(repair_attempts=1))
    factory = _SdkHTTPDouble(_envelope(), _envelope(repair_text, model=repair_model))
    stage._client_factory = factory
    result = await _planner(ClaudeRequirementPlannerProvider(stage), repair_attempts=1).plan(
        _invocation()
    )
    first, repair = result.ledger.planner_attempts
    assert first.attempt is PlannerAttemptKind.NORMAL and first.response_identity_verified
    assert first.response_sha256 == REJECTED_DIGEST
    assert repair.attempt is PlannerAttemptKind.REPAIR
    assert repair.response_identity_verified is verified
    assert repair.outcome is outcome
    if repair_model == MODEL:
        assert repair.response_sha256 == hashlib.sha256(repair_text.encode()).hexdigest()
        assert repair.response_sha256 != first.response_sha256
    else:
        assert repair.response_sha256 is None
    assert ledger.counts()["successful"] == 2 and all(item.is_closed() for item in factory.clients)


@given(
    response_provider=st.sampled_from(["claude", "gemini", "local", "CLAUDE"]),
    response_model=st.one_of(st.just(MODEL), st.text(max_size=72)),
    response_digest=st.sampled_from([REJECTED_DIGEST, "a" * 64, "bad-digest"]),
    descriptor_provider=st.sampled_from(["claude", "gemini", "local"]),
    kind=st.sampled_from(
        [PlannerProviderKind.CLAUDE, PlannerProviderKind.GEMINI, PlannerProviderKind.LOCAL]
    ),
    category=st.sampled_from(["payload_validation", "json_structure"]),
    request_sent=st.booleans(),
)
@example(
    response_provider="claude",
    response_model=MODEL,
    response_digest="a" * 64,
    descriptor_provider="claude",
    kind=PlannerProviderKind.CLAUDE,
    category="payload_validation",
    request_sent=True,
)
@example(
    response_provider="claude",
    response_model=REVISED_MODEL,
    response_digest=REJECTED_DIGEST,
    descriptor_provider="claude",
    kind=PlannerProviderKind.CLAUDE,
    category="payload_validation",
    request_sent=True,
)
def test_response_proof_is_bound_to_provider_model_class_and_digest(
    response_provider: str,
    response_model: str,
    response_digest: str,
    descriptor_provider: str,
    kind: PlannerProviderKind,
    category: PlannerSchemaCategory,
    request_sent: bool,
) -> None:
    descriptor = PlannerProviderDescriptor.model_validate(
        claude_planner_descriptor(MODEL).model_dump()
        | {"provider_id": descriptor_provider, "provider_kind": kind}
    )
    error = PlannerProviderError(
        PlannerAttemptOutcome.RESPONSE_FAILURE,
        response_sha256=REJECTED_DIGEST,
        schema_classification=PlannerSchemaClassification(category, ()),
        response_identity=PlannerRejectedResponseIdentity(
            response_provider, response_model, response_digest
        ),
        request_sent=request_sent,
    )
    assert error.verifies_response_identity(descriptor) is (
        descriptor_provider == response_provider == "claude"
        and kind is PlannerProviderKind.CLAUDE
        and response_model == MODEL
        and response_digest == REJECTED_DIGEST
        and category == "payload_validation"
        and request_sent
    )


@pytest.mark.parametrize(
    "change",
    [
        {"response_identity_verified": 1},
        {"response_identity_verified": "true"},
        {"response_sha256": None},
        {"response_sha256": "bad-digest"},
        {"provider_id": "gemini"},
        {"schema_error_category": "json_structure"},
        {"outcome": "schema_failure"},
        {"provider_failure_detail": "APIStatusError:200"},
    ],
)
def test_attempt_contract_refuses_inconsistent_positive_response_identity(
    change: dict[str, object],
) -> None:
    legacy = {
        "provider_id": "claude",
        "model_id": MODEL,
        "attempt": "normal",
        "outcome": "response_failure",
        "response_sha256": REJECTED_DIGEST,
        "schema_error_category": "payload_validation",
    }
    original = PlannerAttemptEvidence.model_validate(legacy)
    opt_out = PlannerAttemptEvidence.model_validate(legacy | {"response_identity_verified": False})
    assert original.response_identity_verified is False
    assert original.model_dump_json() == opt_out.model_dump_json()
    assert "response_identity_verified" not in original.model_dump()
    verified = PlannerAttemptEvidence.model_validate(legacy | {"response_identity_verified": True})
    assert verified.model_dump()["response_identity_verified"] is True
    with pytest.raises(ValidationError):
        PlannerAttemptEvidence.model_validate(
            legacy | {"response_identity_verified": True} | change
        )
