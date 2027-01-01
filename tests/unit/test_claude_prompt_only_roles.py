"""Exercise the common Claude wire and reply boundary with CPU doubles for every role."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from pathlib import Path
from typing import Any, Literal
from unittest.mock import AsyncMock

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from image_correction import claude_client
from image_correction.claude_call_ledger import ClaudeReservation
from image_correction.claude_capabilities import ClaudeSetupError
from image_correction.claude_settings import (
    CLAUDE_CALL_ROLES,
    CLAUDE_EDIT_PLANNING_ROLES,
    ClaudeCallRole,
)
from image_correction.config import PlannerSchemaFailureCaptureSettings
from image_correction.immutables import deep_thaw
from image_correction.paths import ProjectPaths
from image_correction.planner_failure_capture import PlannerFailureCapture
from image_correction.requirement_ledger import PlannerAttemptOutcome
from image_correction.requirement_planner import PlannerProviderError
from image_correction.secrets import LoadedSecret
from tests.unit.claude_fixtures import (
    DUMMY_KEY,
    DummySecretLoader,
    FakeClient,
    client,
    message,
    profile,
    request,
    settings,
)


class Reply(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    answer: Literal["ok"]
    evidence: str = Field(min_length=2)


VALID = '{"answer":"ok","evidence":"café"}'
FORMS = {
    "bare": VALID,
    "fenced": f"```json\n{VALID}\n```",
    "prose": f"Here is the JSON: {VALID}",
    "two-objects": f"{VALID}\n{VALID}",
    "truncated": VALID[:-1],
    "duplicate": VALID.replace('"answer":', '"answer":"ok","answer":', 1),
    "wrong-contract": '{"answer":"other","evidence":"x"}',
}


@pytest.mark.parametrize("role", CLAUDE_CALL_ROLES)
@pytest.mark.parametrize("mode", ["prompt_only", "json_schema"])
@pytest.mark.parametrize("form", FORMS)
async def test_all_claude_roles_bind_and_validate_replies(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, role: ClaudeCallRole, mode: str, form: str
) -> None:
    # Admission is a double here so the same wire/parser assertions cover evaluation, named
    # and escalation roles. The regular role integration suites exercise real admissions.
    text = FORMS[form]
    fake = FakeClient(message(text))
    capture = PlannerSchemaFailureCaptureSettings(enabled=True, directory="runs/reply-refusals")
    # The profile leaves the two optional edit planning rows null (off): give them a row here.
    rows = profile()["role_inference"]
    rows.update({name: dict(rows["concept_select_primary"]) for name in CLAUDE_EDIT_PLANNING_ROLES})
    transport, ledger, _ = client(
        tmp_path,
        configured=settings(
            response_format_mode=mode, role_response_format_modes={}, role_inference=rows
        ),
        fake=fake,
        failure_capture=PlannerFailureCapture(ProjectPaths(tmp_path), capture.directory),
    )
    monkeypatch.setattr(claude_client, "CLAUDE_ROLES", CLAUDE_CALL_ROLES)
    monkeypatch.setattr(type(transport.settings.roles), "allows", lambda _, role: True)
    monkeypatch.setattr(
        ledger,
        "reserve",
        lambda call, sha, role, *_: ClaudeReservation(call, sha, role, "test-commit-token"),
    )
    monkeypatch.setattr(ledger, "adispatch", AsyncMock())
    monkeypatch.setattr(ledger, "asettle", AsyncMock())

    stage = replace(request(role=role), schema=Reply.model_json_schema())
    if form == "bare":
        completed = await transport.complete(stage, Reply.model_validate)
        assert completed.value == Reply(answer="ok", evidence="café")
    else:
        with pytest.raises(PlannerProviderError) as refused:
            await transport.complete(stage, Reply.model_validate)
        error = refused.value
        assert error.outcome is PlannerAttemptOutcome.RESPONSE_FAILURE
        if form != "wrong-contract":
            assert error.schema_classification is not None
            assert error.schema_classification.category == "json_structure"
            assert error.schema_capture == "written"
            assert error.refused_content is None
            digest = hashlib.sha256(text.encode()).hexdigest()
            saved = json.loads((tmp_path / capture.directory / f"{digest}.json").read_bytes())
            assert saved["call_id"] == stage.call_id
            assert saved["response_text"] == text
            assert saved["response_sha256"] == error.response_sha256 == digest

    (sent,) = fake.calls
    blocks = sent["messages"][0]["content"]
    assert blocks[-1]["text"] == stage.user_text
    # The actual call evidence records the augmented text's digest and the fixed refusal.
    evidence_path = (
        tmp_path / transport.settings.evidence_directory / "claude-test-commit-token.json"
    )
    evidence = json.loads(evidence_path.read_bytes())
    assert evidence["role"] == role
    assert evidence["request_sha256"] == _digest(sent)
    receipt = evidence["receipt"]
    assert receipt["prompt_sha256"] == _digest(
        [stage.prompt_revision, sent["system"], *(block["text"] for block in blocks)]
    )
    if mode == "prompt_only":
        assert "format" not in sent.get("output_config", {})
        assert "one bare JSON object" in sent["system"] and "nothing else" in sent["system"]
        label, body = blocks[-2]["text"].split("\n", 1)
        assert label == "REPLY_SCHEMA:"
        schema = json.loads(body)
        assert schema == deep_thaw(stage.schema)
        assert body not in sent["system"]
        assert receipt["schema_sha256"] == _digest(schema)
    else:
        assert sent["system"] == stage.system_text
        assert sent["output_config"]["format"]["type"] == "json_schema"
    if form not in {"bare", "wrong-contract"}:
        assert receipt["schema_failure_category"] == "json_structure"
        assert receipt["schema_failure_capture"] == "written"
        assert "response_text" not in receipt


def _digest(value: object) -> str:
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def test_prompt_only_schema_values_stay_in_bound_user_data(tmp_path: Path) -> None:
    transport, _, _ = client(tmp_path, configured=settings(response_format_mode="prompt_only"))
    stage = request(role="verification")
    initial, _ = transport.prepare(stage)

    @given(st.text(alphabet=st.characters(exclude_categories=("Cs",)), max_size=40))
    def check(value: str) -> None:
        schema = deep_thaw(stage.schema)
        schema["properties"]["answer"]["const"] = value
        sent, receipt = transport.prepare(replace(stage, user_text="input " + value, schema=schema))
        schema_block, input_block = sent["messages"][0]["content"]
        assert sent["system"] == initial["system"]
        assert json.loads(schema_block["text"].split("\n", 1)[1]) == schema
        assert input_block["text"] == "input " + value
        assert receipt["prompt_sha256"] == _digest(
            [stage.prompt_revision, sent["system"], schema_block["text"], input_block["text"]]
        )

    check()


@pytest.mark.parametrize("enabled", [False, True])
@pytest.mark.parametrize("encoding", ["raw", "escaped", "surrogate-pair"])
async def test_non_planner_capture_keeps_credential_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, enabled: bool, encoding: str
) -> None:
    credential = DUMMY_KEY + "🙂" if encoding == "surrogate-pair" else DUMMY_KEY
    echoed = {
        "raw": credential,
        "escaped": "".join(f"\\u{ord(ch):04x}" for ch in DUMMY_KEY),
        "surrogate-pair": json.dumps(credential)[1:-1],
    }[encoding]
    text = '{"evidence":"' + echoed
    secret = DummySecretLoader()
    monkeypatch.setattr(secret, "load", lambda _: LoadedSecret(credential))
    capture = "runs/reply-refusals"
    transport, ledger, _ = client(
        tmp_path,
        configured=settings(response_format_mode="prompt_only"),
        fake=FakeClient(message(text)),
        secret=secret,
        failure_capture=PlannerFailureCapture(ProjectPaths(tmp_path), capture) if enabled else None,
    )
    with pytest.raises(PlannerProviderError) as refused:
        await transport.complete(request(role="verification"), Reply.model_validate)
    assert refused.value.outcome is PlannerAttemptOutcome.RESPONSE_FAILURE
    assert refused.value.schema_capture is None
    assert refused.value.refused_content is None
    assert not (tmp_path / capture).exists()
    assert ledger.counts()["successful"] == 1


def test_prompt_only_cached_schema_is_bounded_and_counted_once(tmp_path: Path) -> None:
    stage = replace(request(role="verification"), schema=Reply.model_json_schema())
    transport, _, _ = client(
        tmp_path,
        configured=settings(
            response_format_mode="prompt_only", prompt_cache="system", prompt_cache_ttl="5m"
        ),
    )
    kwargs, receipt = transport.prepare(stage)
    system = kwargs["system"][0]["text"]
    assert "one bare JSON object" in system
    assert kwargs["system"][0]["cache_control"] == {"type": "ephemeral", "ttl": "5m"}
    schema = kwargs["messages"][0]["content"][-2]["text"]
    assert receipt["prompt_sha256"] == _digest(
        [stage.prompt_revision, system, schema, stage.user_text]
    )
    byte_count = sum(len(part.encode()) for part in (system, schema, stage.user_text))
    assert receipt["input_tokens_upper_bound"] == byte_count
    bounded, _, _ = client(
        tmp_path,
        configured=settings(response_format_mode="prompt_only", max_prompt_bytes=byte_count - 1),
    )
    with pytest.raises(ClaudeSetupError, match="prompt exceeds the configured byte budget"):
        bounded.prepare(stage)


@pytest.mark.parametrize(
    "text", [FORMS["fenced"], "é" * 512, "\ud800"], ids=["fenced", "too-large", "invalid-utf8"]
)
async def test_non_planner_capture_off_and_response_byte_bound(tmp_path: Path, text: str) -> None:
    transport, ledger, _ = client(
        tmp_path,
        configured=settings(response_format_mode="prompt_only", max_response_bytes=512),
        fake=FakeClient(message(text)),
    )
    with pytest.raises(PlannerProviderError) as refused:
        await transport.complete(request(role="verification"), Reply.model_validate)
    assert refused.value.outcome is PlannerAttemptOutcome.RESPONSE_FAILURE
    assert refused.value.schema_capture is None
    assert refused.value.refused_content is None
    assert ledger.counts()["successful"] == 1


@pytest.mark.parametrize(
    "raw",
    [
        {"directory": "runs/reply-refusals"},
        {"enabled": True},
        {"enabled": "true", "directory": "runs/reply-refusals"},
        {"enabled": True, "directory": "runs/../outside"},
    ],
)
def test_claude_failure_capture_refuses_invalid_configuration(raw: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        PlannerSchemaFailureCaptureSettings.model_validate(raw)


async def test_client_resolves_the_response_format_only_through_the_settings_helper(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeClient(message(VALID))
    configured = settings(
        response_format_mode="prompt_only",
        role_response_format_modes={"reader": "json_schema"},
    )
    transport, ledger, _ = client(tmp_path, configured=configured, fake=fake)
    monkeypatch.setattr(claude_client, "CLAUDE_ROLES", CLAUDE_CALL_ROLES)
    monkeypatch.setattr(type(transport.settings.roles), "allows", lambda _, role: True)
    monkeypatch.setattr(
        ledger,
        "reserve",
        lambda call, sha, role, *_: ClaudeReservation(call, sha, role, "test-commit-token"),
    )
    monkeypatch.setattr(ledger, "adispatch", AsyncMock())
    monkeypatch.setattr(ledger, "asettle", AsyncMock())
    asked: list[str] = []
    original = type(transport.settings).effective_response_format_mode

    def spy(self: Any, role: str) -> str:
        asked.append(role)
        return original(self, role)  # type: ignore[no-any-return]

    monkeypatch.setattr(type(transport.settings), "effective_response_format_mode", spy)
    reader_req = replace(request(role="reader"), schema=Reply.model_json_schema())
    transport.prepare(reader_req)
    # prepare asks once for the request's role (the capability check asks for every role)
    assert asked.count("reader") == 2
    asked.clear()
    await transport.complete(reader_req, Reply.model_validate)
    # complete runs prepare and so asks the helper too; no second source of the mode exists
    assert asked.count("reader") >= 2


async def test_per_role_response_format_mode_keeps_planner_prompt_only_and_reader_json_schema(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeClient(message(VALID))
    configured = settings(
        response_format_mode="prompt_only",
        role_response_format_modes={"reader": "json_schema"},
    )
    transport, ledger, _ = client(tmp_path, configured=configured, fake=fake)
    monkeypatch.setattr(claude_client, "CLAUDE_ROLES", CLAUDE_CALL_ROLES)
    monkeypatch.setattr(type(transport.settings.roles), "allows", lambda _, role: True)
    monkeypatch.setattr(
        ledger,
        "reserve",
        lambda call, sha, role, *_: ClaudeReservation(call, sha, role, "test-commit-token"),
    )
    monkeypatch.setattr(ledger, "adispatch", AsyncMock())
    monkeypatch.setattr(ledger, "asettle", AsyncMock())

    planner_req = replace(request(role="planner"), schema=Reply.model_json_schema())
    planner_kwargs, _ = transport.prepare(planner_req)
    assert "format" not in planner_kwargs.get("output_config", {})
    assert any(
        "REPLY_SCHEMA:" in block.get("text", "")
        for block in planner_kwargs["messages"][0]["content"]
    )

    reader_req = replace(request(role="reader"), schema=Reply.model_json_schema())
    reader_kwargs, _ = transport.prepare(reader_req)
    assert reader_kwargs["output_config"]["format"]["type"] == "json_schema"
    assert not any(
        "REPLY_SCHEMA:" in block.get("text", "")
        for block in reader_kwargs["messages"][0]["content"]
    )

    completed = await transport.complete(reader_req, Reply.model_validate)
    assert completed.value == Reply(answer="ok", evidence="café")

    # Over-budget reader schema is refused in json_schema mode rather than silently embedded.
    huge_schema = {
        "type": "object",
        "additionalProperties": False,
        "required": [],
        "properties": {f"k{i}": {"type": "string"} for i in range(600)},
    }
    with pytest.raises(ClaudeSetupError):
        transport.prepare(replace(request(role="reader"), schema=huge_schema))
