"""CPU tests for the evaluation-only Gemini VLM diagnostic arm (R2 WP9).

Every provider here is a labelled test double: the real google-genai SDK runs over an
``httpx.MockTransport`` with a dummy key, and Qwen runs over a scripted transport. No
network, credential file, GPU or paid call is used.
"""

from __future__ import annotations

import asyncio
import base64
import copy
import hashlib
import io
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from google import genai
from google.genai import types
from PIL import Image

import image_correction.vlm_diagnostic as diagnostic_module
from image_correction.audit_plan import RequirementKind
from image_correction.config import (
    GEMINI_INLINE_REQUEST_BYTE_LIMIT,
    VlmDiagnosticSettings,
)
from image_correction.gemini_call_ledger import (
    GEMINI_CALL_LIMIT_STORAGE_BOUND,
    GeminiBudgetExhaustedError,
    GeminiCallLedger,
    GeminiCallLedgerError,
    GeminiCallRole,
)
from image_correction.observation_audit import (
    OBSERVATION_AUDIT_OBSERVE_REVISION,
    OBSERVATION_AUDIT_REVISION,
    observation_schema,
)
from image_correction.observation_verify import (
    COUNT_SYSTEM_TEXT,
    SOURCE_COUNT_SYSTEM_TEXT,
    verification_schema,
)
from image_correction.qwen_client import InlineImageAttachment, QwenClient
from image_correction.requirement_ledger import (
    LanguageCountRecord,
    LanguageFieldsRecord,
    LanguageItemRecord,
    LedgerStatus,
)
from image_correction.secrets import LoadedSecret
from image_correction.vlm_diagnostic import (
    MAX_PROVIDER_ERROR_CHARACTERS,
    DiagnosticEvidenceWriter,
    DiagnosticOutcome,
    DiagnosticRoutingError,
    DiagnosticSchemaError,
    GeminiDiagnosticStageClient,
    SchemaConstraintError,
    VlmDiagnosticError,
    VlmStageRequest,
    audit_stage,
    case_planning_invocation,
    check_schema_constraints,
    check_structural_constraints,
    diagnostic_logical_call_id,
    estimated_inline_request_bytes,
    evaluate_reply,
    gemini_contents,
    load_case_image,
    load_diagnostic_cases,
    plan_diagnostic,
    planner_stage,
    project_gemini_response_schema,
    provider_error_evidence,
    run_qwen_stage,
    structured_case_ledger,
    verification_stage,
)
from tests.config_factories import TestQwenClientConfig as QwenConfig
from tests.sqlite_support import TEST_SQLITE_POLICY
from tests.support.audit_kinds import COMMITTED_AUDIT_NA_KINDS
from tests.support.count_wire import typed_count_fields
from tests.support.module_view import ModuleView
from tests.support.planner_payload import current_planner_reply
from tests.unit.test_requirement_planner import invocation
from tests.unit.test_requirement_planner import valid_payload as incomplete_coverage_payload
from tests.unit.test_sqlite_driver import policy

ROOT = Path(__file__).resolve().parents[2]
DUMMY_KEY = "unit-test-diagnostic-key-never-sent"
ALL_GEMINI = {
    "planner": "gemini_diagnostic",
    "audit": "gemini_diagnostic",
    "verification": "gemini_diagnostic",
}


def png_bytes(color: tuple[int, int, int], size: tuple[int, int] = (8, 6)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, format="PNG")
    return buffer.getvalue()


def attachment(label: str, image_id: str, color: tuple[int, int, int]) -> InlineImageAttachment:
    data = png_bytes(color)
    return InlineImageAttachment(
        label=label,
        image_id=image_id,
        sha256=hashlib.sha256(data).hexdigest(),
        media_type="image/png",
        width=8,
        height=6,
        data=data,
    )


def settings(**overrides: Any) -> VlmDiagnosticSettings:
    block = copy.deepcopy(
        yaml.safe_load((ROOT / "configs/dev.yaml").read_text("utf-8"))["vlm_diagnostic"]
    )
    block.update(enabled=True, stage_routes=dict(ALL_GEMINI), max_paid_calls=3)
    block.update(overrides)
    return VlmDiagnosticSettings.model_validate(block)


class FakeSecretLoader:
    """Test double for the project secret loader; never reads a file."""

    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.calls = 0

    def load(self, configured_path: str | Path) -> LoadedSecret:
        self.calls += 1
        assert str(configured_path) == "./.secrets/gemini.api-key"
        if self.fail:
            raise RuntimeError("credential unavailable")
        return LoadedSecret(DUMMY_KEY)


def gemini_body(text: str | None, **extra: Any) -> dict[str, Any]:
    candidate: dict[str, Any] = {"finishReason": extra.pop("finish", "STOP")}
    if text is not None:
        candidate["content"] = {"role": "model", "parts": [{"text": text}]}
    return {
        "candidates": [candidate],
        "usageMetadata": {
            "promptTokenCount": 120,
            "candidatesTokenCount": 40,
            "thoughtsTokenCount": 7,
            "totalTokenCount": 167,
        },
        **extra,
    }


class MockGemini:
    """Real SDK over a scripted HTTP transport (labelled test double)."""

    def __init__(self, respond: Callable[[httpx.Request], httpx.Response]) -> None:
        self.requests: list[httpx.Request] = []
        self._respond = respond

    def factory(self, *, api_key: str, http_options: types.HttpOptions) -> genai.Client:
        assert api_key == DUMMY_KEY
        assert http_options.retry_options is not None
        assert http_options.retry_options.attempts == 1

        async def transport(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            return self._respond(request)

        return genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(
                timeout=http_options.timeout,
                retry_options=http_options.retry_options,
                async_client_args={"transport": httpx.MockTransport(transport)},
            ),
        )

    def body(self, index: int = 0) -> dict[str, Any]:
        return json.loads(self.requests[index].content)


def reply(body: dict[str, Any], status: int = 200) -> Callable[[httpx.Request], httpx.Response]:
    return lambda request: httpx.Response(status, json=body, request=request)


def valid_payload(*, complete: bool = True, bad_source: bool = False) -> str:
    """Explicit model coverage and atomicity for the downstream audit fixture."""
    raw = json.loads(incomplete_coverage_payload(complete=complete, bad_source=bad_source))
    raw["coverage_complete"] = complete
    # Wire v5 (R-259) requires a change kind on every item.
    change_kinds = {"entity": "object_add", "count": "count"}
    for item in raw["requirements"]:
        item["atomic"] = complete
        item["change_kind"] = change_kinds.get(item["kind"], "attribute")
    if complete and not bad_source:
        raw["requirements"][1]["excerpt"] = "A red fox"
        raw["requirements"][2]["excerpt"] = "with exactly two tails"
        raw["requirements"][3]["excerpt"] = "and no hat"
    return json.dumps(current_planner_reply(raw))


def planner_request() -> tuple[VlmStageRequest, Callable[[str], Any]]:
    work = invocation("diag-fox")
    return planner_stage(
        work,
        include_source_image=True,
    )


def make_client(
    tmp_path: Path,
    mock: MockGemini,
    *,
    diagnostic: VlmDiagnosticSettings | None = None,
    secret_loader: FakeSecretLoader | None = None,
    run_id: str = "run1",
    provider_schema_omissions: frozenset[str] = frozenset(),
) -> tuple[GeminiDiagnosticStageClient, GeminiCallLedger, DiagnosticEvidenceWriter]:
    diagnostic = diagnostic or settings()
    ledger = GeminiCallLedger(
        tmp_path,
        tmp_path / ".tmp" / "diagnostic.sqlite3",
        diagnostic_limit=diagnostic.max_paid_calls,
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )
    writer = DiagnosticEvidenceWriter(tmp_path, "runs/diagnostic", run_id=run_id)
    client = GeminiDiagnosticStageClient(
        diagnostic,
        ledger=ledger,
        secret_loader=secret_loader or FakeSecretLoader(),
        evidence=writer,
        client_factory=mock.factory,
        provider_schema_omissions=provider_schema_omissions,
    )
    return client, ledger, writer


def read_record(path: Path | None) -> dict[str, Any]:
    assert path is not None
    return json.loads(path.read_text("utf-8"))


async def test_diagnostic_role_is_refused_without_a_configured_limit(tmp_path: Path) -> None:
    ledger = GeminiCallLedger(
        tmp_path,
        tmp_path / ".tmp" / "plain.sqlite3",
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )
    with pytest.raises(GeminiCallLedgerError, match="no configured limit"):
        await ledger.reserve(GeminiCallRole.DIAGNOSTIC, "call")
    with pytest.raises(GeminiCallLedgerError, match="no configured limit"):
        ledger.limit_for(GeminiCallRole.DIAGNOSTIC)
    for value in (0, GEMINI_CALL_LIMIT_STORAGE_BOUND + 1, True):
        with pytest.raises(ValueError, match="diagnostic limit"):
            GeminiCallLedger(
                tmp_path,
                tmp_path / ".tmp" / "bad.sqlite3",
                diagnostic_limit=value,
                sqlite_policy=TEST_SQLITE_POLICY,
                image_edit_limit=5,
                planner_limit=6,
                busy_timeout_ms=5_000,
            )


async def test_diagnostic_cap_holds_under_concurrency_and_across_stages(tmp_path: Path) -> None:
    path = tmp_path / ".tmp" / "cap.sqlite3"
    ledger = GeminiCallLedger(
        tmp_path,
        path,
        diagnostic_limit=5,
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )
    call_ids = [
        diagnostic_logical_call_id("run1", f"case{index // 3}", stage)
        for index, stage in enumerate(["planner", "audit", "verification"] * 3)
    ]
    outcomes = await asyncio.gather(
        *(
            ledger.reserve(GeminiCallRole.DIAGNOSTIC, call_id)
            for call_id in dict.fromkeys(call_ids)
        ),
        return_exceptions=True,
    )
    reserved = [item for item in outcomes if not isinstance(item, BaseException)]
    exhausted = [item for item in outcomes if isinstance(item, GeminiBudgetExhaustedError)]
    assert len(reserved) == 5 and len(exhausted) == len(outcomes) - 5
    assert sorted(item.sequence_number for item in reserved) == [1, 2, 3, 4, 5]
    assert await ledger.used(GeminiCallRole.DIAGNOSTIC) == 5
    # Other roles keep their own ceilings in the same file.
    assert await ledger.used(GeminiCallRole.PLANNER) == 0
    # A process reopening the file with a lower cap fails closed instead of resetting.
    with pytest.raises(GeminiCallLedgerError, match="exceeds configured limit"):
        GeminiCallLedger(
            tmp_path,
            path,
            diagnostic_limit=4,
            sqlite_policy=TEST_SQLITE_POLICY,
            image_edit_limit=5,
            planner_limit=6,
            busy_timeout_ms=5_000,
        )
    reopened = GeminiCallLedger(
        tmp_path,
        path,
        diagnostic_limit=5,
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )
    with pytest.raises(GeminiBudgetExhaustedError):
        await reopened.reserve(GeminiCallRole.DIAGNOSTIC, "another-call")


def test_real_stage_schemas_project_into_the_documented_subset() -> None:
    request, _ = planner_request()
    projected = project_gemini_response_schema(request.response_schema())
    assert "pattern" in projected.dropped_keywords
    assert "const" in projected.converted_keywords
    text = json.dumps(projected.schema)
    assert '"pattern"' not in text and '"const"' not in text
    verify = project_gemini_response_schema(
        verification_schema((("red mug", True, RequirementKind.ENTITY),), ("table",))
    )
    item = verify.schema["properties"]["r0"]["properties"]["requirement"]
    assert item == {"type": "string", "enum": ["red mug"]}
    assert verify.schema["additionalProperties"] is False


@pytest.mark.parametrize(
    ("schema", "message"),
    [
        ({"type": "object", "oneOf": []}, "not documented"),
        ({"type": "object", "additionalProperties": True}, "forbid additional"),
        ({"$ref": "#/$defs/missing"}, "reference"),
        ({"$ref": "#/$defs/a", "type": "object", "$defs": {"a": {}}}, "reference"),
        ({"type": "string", "const": True}, "constant"),
        ({"type": "string", "const": "a", "enum": ["a"]}, "constant"),
        ({"properties": []}, "map must be an object"),
        ({"anyOf": {}}, "alternatives"),
        ({"$defs": []}, "definitions"),
    ],
)
def test_projection_refuses_what_gemini_does_not_document(
    schema: dict[str, Any], message: str
) -> None:
    with pytest.raises(DiagnosticSchemaError, match=message):
        project_gemini_response_schema(schema)


def test_projection_bounds_nesting_and_keeps_references() -> None:
    node: dict[str, Any] = {"type": "string"}
    for _ in range(40):
        node = {"type": "array", "items": node}
    with pytest.raises(DiagnosticSchemaError, match="nesting"):
        project_gemini_response_schema(node)
    projected = project_gemini_response_schema(
        {
            "$defs": {"item": {"type": "integer", "minimum": 1, "maximum": 3}},
            "type": "object",
            "properties": {"a": {"$ref": "#/$defs/item"}, "b": {"anyOf": [{"type": "null"}]}},
            "required": ["a"],
            "additionalProperties": False,
        }
    )
    assert projected.schema["properties"]["a"] == {"$ref": "#/$defs/item"}
    assert projected.dropped_keywords == ()


async def test_gemini_receives_the_qwen_prompt_images_and_schema(tmp_path: Path) -> None:
    request, validator_for = planner_request()
    assert [image.label for image in request.images] == ["SOURCE"]
    mock = MockGemini(reply(gemini_body(valid_payload())))
    client, ledger, _writer = make_client(
        tmp_path, mock, diagnostic=settings(thinking_level="high")
    )
    result = await client.complete(
        request, case_id="fox", validator=validator_for("gemini_diagnostic")
    )
    assert result.outcome is DiagnosticOutcome.VALID
    assert len(mock.requests) == 1
    body = mock.body()
    parts = body["contents"][0]["parts"]
    assert parts[0] == {"text": "IMAGE_LABEL: SOURCE"}
    assert base64.b64decode(parts[1]["inlineData"]["data"]) == request.images[0].data
    assert parts[1]["inlineData"]["mimeType"] == "image/png"
    assert parts[2] == {"text": request.user_text}
    assert body["systemInstruction"]["parts"][0]["text"] == request.system_text
    config = body["generationConfig"]
    assert config["responseMimeType"] == "application/json"
    assert (
        config["responseJsonSchema"]
        == project_gemini_response_schema(request.response_schema()).schema
    )
    # google-genai 2.23.0 forwards the thinking config with proto field names.
    assert config["thinkingConfig"] == {"include_thoughts": False, "thinking_level": "HIGH"}
    assert config["maxOutputTokens"] == 8192
    assert "temperature" not in config
    assert "/models/gemini-3.1-flash-lite:generateContent" in str(mock.requests[0].url)

    # The Qwen arm receives the identical system text, user text and image bytes.
    seen: dict[str, Any] = {}

    class QwenTransport:
        def create_completion(self, **kwargs: Any) -> dict[str, Any]:
            seen.update(kwargs)
            return {
                "model": "qwen-test",
                "choices": [{"finish_reason": "stop", "message": {"content": valid_payload()}}],
                "usage": {"prompt_tokens": 50, "completion_tokens": 20},
            }

        def close(self) -> None:
            return None

    qwen = QwenClient(
        project_root=tmp_path,
        config=QwenConfig(base_url="http://127.0.0.1:8081/v1", expected_model="qwen-test"),
        transport=QwenTransport(),
    )
    writer = DiagnosticEvidenceWriter(tmp_path, "runs/diagnostic", run_id="run1")
    qwen_result = run_qwen_stage(
        qwen,
        request,
        case_id="fox",
        arm="qwen_thinking_off",
        owner_run_id="wp9-run1-fox-off",
        validator=validator_for("qwen_thinking_off"),
        max_response_bytes=1_048_576,
        request_settings={"thinking": False},
        evidence=writer,
    )
    messages = seen["messages"]
    assert messages[0] == {"role": "system", "content": request.system_text}
    user = messages[1]["content"]
    assert user[0] == {"type": "text", "text": "IMAGE_LABEL: SOURCE"}
    encoded = user[1]["image_url"]["url"].split(",", 1)[1]
    assert base64.b64decode(encoded) == request.images[0].data
    assert user[2] == {"type": "text", "text": request.user_text}
    assert seen["response_schema"] == request.response_schema()
    assert qwen_result.outcome is DiagnosticOutcome.VALID
    assert qwen_result.value.complete == result.value.complete is True
    qwen_record = read_record(qwen_result.evidence_path)
    gemini_record = read_record(result.evidence_path)
    for key in ("prompt_revision", "prompt_sha256", "response_schema_sha256", "images"):
        assert qwen_record[key] == gemini_record[key]
    assert qwen_record["data_boundary"] == "local" and qwen_record["evidence_class"] == "gpu_live"
    assert qwen_record["usage"] == {
        "prompt_tokens": 50,
        "output_tokens": 20,
        "reasoning_tokens": None,
        "total_tokens": 70,
    }
    assert gemini_record["data_boundary"] == "third_party"
    assert gemini_record["evidence_class"] == "cloud_live"
    assert gemini_record["purpose"] == "evaluation_only"
    assert gemini_record["provider"] == "gemini" and gemini_record["model"] == (
        "gemini-3.1-flash-lite"
    )
    assert gemini_record["usage"] == {
        "prompt_tokens": 120,
        "output_tokens": 40,
        "reasoning_tokens": 7,
        "total_tokens": 167,
    }
    assert gemini_record["validation"] == {"passed": True, "error": None}
    assert gemini_record["parsed"] == json.loads(valid_payload())
    assert gemini_record["ledger"]["sequence"] == 1
    assert gemini_record["request_settings"]["thinking_level"] == "high"
    reply_file = result.evidence_path.parent / gemini_record["reply"]["file"]
    assert reply_file.read_text("utf-8") == valid_payload()
    assert await ledger.used(GeminiCallRole.DIAGNOSTIC) == 1


async def test_schema_mismatch_is_recorded_as_a_failure_without_repair(tmp_path: Path) -> None:
    request, validator_for = planner_request()
    mismatched = json.dumps({"contract_version": "2", "stage": "requirement_planning"})
    mock = MockGemini(reply(gemini_body(mismatched)))
    client, ledger, _ = make_client(tmp_path, mock)
    result = await client.complete(
        request, case_id="fox", validator=validator_for("gemini_diagnostic")
    )
    assert result.outcome is DiagnosticOutcome.SCHEMA_INVALID
    assert result.failure_code == "validation_failed"
    assert len(mock.requests) == 1
    record = read_record(result.evidence_path)
    assert record["validation"]["passed"] is False
    assert record["validation"]["error"].startswith("ValidationError")
    assert record["parsed"] == json.loads(mismatched)
    assert record["paid_call_dispatched"] is True
    assert await ledger.used(GeminiCallRole.DIAGNOSTIC) == 1


async def test_prose_reply_is_recorded_unparsed(tmp_path: Path) -> None:
    request, validator_for = planner_request()
    mock = MockGemini(reply(gemini_body("Sure! Here is the JSON: {}")))
    client, _, _ = make_client(tmp_path, mock)
    result = await client.complete(
        request, case_id="fox", validator=validator_for("gemini_diagnostic")
    )
    assert result.outcome is DiagnosticOutcome.SCHEMA_INVALID
    assert result.parsed is None
    assert read_record(result.evidence_path)["reply"]["utf8_bytes"] == 26


@pytest.mark.parametrize(
    ("body", "outcome", "code"),
    [
        (
            {"promptFeedback": {"blockReason": "SAFETY"}},
            DiagnosticOutcome.REFUSED,
            "prompt_blocked:SAFETY",
        ),
        (gemini_body("{}", finish="SAFETY"), DiagnosticOutcome.REFUSED, "finish_blocked"),
        (
            gemini_body('{"a":', finish="MAX_TOKENS"),
            DiagnosticOutcome.RESPONSE_FAILURE,
            "truncated",
        ),
        (gemini_body("{}", finish="OTHER"), DiagnosticOutcome.RESPONSE_FAILURE, "finish_state"),
        (gemini_body(None), DiagnosticOutcome.RESPONSE_FAILURE, "no_text"),
        ({"candidates": []}, DiagnosticOutcome.RESPONSE_FAILURE, "candidate_count"),
    ],
)
async def test_refusals_and_bad_finishes_are_failures_never_repaired(
    tmp_path: Path, body: dict[str, Any], outcome: DiagnosticOutcome, code: str
) -> None:
    request, validator_for = planner_request()
    mock = MockGemini(reply(body))
    client, ledger, _ = make_client(tmp_path, mock)
    result = await client.complete(
        request, case_id="fox", validator=validator_for("gemini_diagnostic")
    )
    assert (result.outcome, result.failure_code) == (outcome, code)
    assert result.value is None and len(mock.requests) == 1
    record = read_record(result.evidence_path)
    assert record["outcome"] == outcome.value and record["validation"]["passed"] is False
    assert await ledger.used(GeminiCallRole.DIAGNOSTIC) == 1


async def test_oversized_reply_is_not_kept(tmp_path: Path) -> None:
    request, validator_for = planner_request()
    mock = MockGemini(reply(gemini_body("x" * 300)))
    client, _, _ = make_client(tmp_path, mock, diagnostic=settings(max_response_bytes=100))
    result = await client.complete(
        request, case_id="fox", validator=validator_for("gemini_diagnostic")
    )
    assert (result.outcome, result.failure_code, result.raw_text) == (
        DiagnosticOutcome.RESPONSE_FAILURE,
        "too_large",
        None,
    )


@pytest.mark.parametrize(
    ("status", "outcome", "state"),
    [
        (500, DiagnosticOutcome.PROVIDER_FAILURE, "failed"),
        (429, DiagnosticOutcome.RATE_LIMITED, "failed"),
        (504, DiagnosticOutcome.TIMEOUT, "failed"),
    ],
)
async def test_http_failures_make_exactly_one_attempt(
    tmp_path: Path, status: int, outcome: DiagnosticOutcome, state: str
) -> None:
    request, validator_for = planner_request()
    mock = MockGemini(reply({"error": {"code": status, "message": DUMMY_KEY}}, status))
    client, ledger, _ = make_client(tmp_path, mock)
    result = await client.complete(
        request, case_id="fox", validator=validator_for("gemini_diagnostic")
    )
    assert result.outcome is outcome and result.failure_code == f"http_{status}"
    assert len(mock.requests) == 1
    assert DUMMY_KEY not in result.evidence_path.read_text("utf-8")
    replay = await ledger.reserve(
        GeminiCallRole.DIAGNOSTIC, diagnostic_logical_call_id("run1", "fox", "planner")
    )
    assert replay.created is False and replay.state == state


async def test_a_provider_rejection_keeps_googles_status_and_redacted_message(
    tmp_path: Path,
) -> None:
    request, validator_for = planner_request()
    message = f"Invalid JSON payload received for key {DUMMY_KEY}: unknown schema field"
    mock = MockGemini(
        reply({"error": {"code": 400, "message": message, "status": "INVALID_ARGUMENT"}}, 400)
    )
    client, _, _ = make_client(tmp_path, mock)
    result = await client.complete(
        request, case_id="fox", validator=validator_for("gemini_diagnostic")
    )
    assert (result.outcome, result.failure_code) == (DiagnosticOutcome.PROVIDER_FAILURE, "http_400")
    record = read_record(result.evidence_path)
    assert record["schema"] == "r2-wp9-vlm-diagnostic-call-v2"
    assert record["provider_error"] == {
        "status": "INVALID_ARGUMENT",
        "message": message.replace(DUMMY_KEY, "<redacted>"),
    }
    # The exact schema sent to the provider is kept so a rejection can be reproduced offline.
    assert record["provider_schema"]["schema"] == (
        project_gemini_response_schema(request.response_schema()).schema
    )
    assert DUMMY_KEY not in result.evidence_path.read_text("utf-8")


SAMPLE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["n", "kind", "items"],
    "properties": {
        "n": {"type": "integer", "enum": [0, 1]},
        "version": {"type": "integer", "const": 2},
        "kind": {"type": "string", "enum": ["a", "b"]},
        "items": {"type": "array", "minItems": 1, "maxItems": 2, "items": {"type": "string"}},
    },
}


@pytest.mark.parametrize(
    ("omit", "absent", "dropped"),
    [
        (frozenset(), set(), set()),
        (frozenset({"integer_enum"}), {"n.enum", "version.enum"}, {"enum", "const"}),
        (
            frozenset({"array_bounds"}),
            {"items.minItems", "items.maxItems"},
            {"minItems", "maxItems"},
        ),
        (frozenset({"additional_properties"}), {"additionalProperties"}, {"additionalProperties"}),
    ],
)
def test_schema_omissions_leave_out_only_their_keyword_group(
    omit: frozenset[str], absent: set[str], dropped: set[str]
) -> None:
    projected = project_gemini_response_schema(SAMPLE_SCHEMA, omit=omit)
    schema = projected.schema
    # Array bounds are always local-only: Gemini rejected them in the WP9 probes.
    absent = absent | {"items.minItems", "items.maxItems"}
    dropped = dropped | {"minItems", "maxItems"}

    def present(path: str) -> bool:
        node: Any = schema
        parts = path.split(".")
        for part in parts[:-1]:
            node = node["properties"][part]
        return parts[-1] in node

    every = {
        "n.enum",
        "version.enum",
        "items.minItems",
        "items.maxItems",
        "additionalProperties",
    }
    assert {path for path in every if not present(path)} == absent
    assert schema["properties"]["kind"]["enum"] == ["a", "b"]  # string enums are kept
    assert set(projected.dropped_keywords) == dropped
    with pytest.raises(DiagnosticSchemaError, match="unknown provider schema omission"):
        project_gemini_response_schema(SAMPLE_SCHEMA, omit=frozenset({"pattern"}))


@pytest.mark.parametrize(
    ("instance", "message"),
    [
        ({"n": 2, "kind": "a", "items": ["x"]}, "enum"),
        ({"n": True, "kind": "a", "items": ["x"]}, "type"),
        ({"n": 0, "version": 3, "kind": "a", "items": ["x"]}, "const"),
        ({"n": 0, "kind": "a"}, "required property 'items'"),
        ({"n": 0, "kind": "a", "items": ["x"], "extra": 1}, "additional property 'extra'"),
        ({"n": 0, "kind": "a", "items": []}, "minItems"),
        ({"n": 0, "kind": "a", "items": ["x", "y", "z"]}, "maxItems"),
    ],
)
def test_omittable_constraints_are_always_checked_locally(
    instance: dict[str, Any], message: str
) -> None:
    check_structural_constraints({"n": 1, "version": 2, "kind": "b", "items": ["x"]}, SAMPLE_SCHEMA)
    check_structural_constraints({"n": 0, "kind": "a", "items": ["x", "y"]}, SAMPLE_SCHEMA)
    with pytest.raises(SchemaConstraintError, match=message):
        check_structural_constraints(instance, SAMPLE_SCHEMA)


def test_structural_constraints_are_checked_after_the_stage_validator() -> None:
    reply_text = json.dumps({"n": 5, "kind": "a", "items": ["x"]})
    accepted = evaluate_reply(
        reply_text, lambda parsed: parsed, max_response_bytes=10_000, response_schema=SAMPLE_SCHEMA
    )
    assert accepted[0] is DiagnosticOutcome.SCHEMA_INVALID
    assert accepted[3] == "SchemaConstraintError: $.n: value is not one of the schema enum"

    def refuse(parsed: object) -> object:
        raise ValueError("stage validator")

    refused = evaluate_reply(
        reply_text, refuse, max_response_bytes=10_000, response_schema=SAMPLE_SCHEMA
    )
    assert refused[3] == "ValueError: stage validator"
    valid = evaluate_reply(
        json.dumps({"n": 1, "kind": "a", "items": ["x"]}),
        lambda parsed: parsed,
        max_response_bytes=10_000,
        response_schema=SAMPLE_SCHEMA,
    )
    assert valid[0] is DiagnosticOutcome.VALID


def test_the_client_refuses_an_unknown_or_prompt_only_omission(tmp_path: Path) -> None:
    mock = MockGemini(reply(gemini_body(valid_payload())))
    with pytest.raises(VlmDiagnosticError, match="unknown provider schema omission"):
        make_client(tmp_path, mock, provider_schema_omissions=frozenset({"pattern"}))
    with pytest.raises(VlmDiagnosticError, match="provider_json_schema"):
        make_client(
            tmp_path,
            mock,
            diagnostic=settings(response_format_mode="prompt_only"),
            provider_schema_omissions=frozenset({"integer_enum"}),
        )


def test_provider_error_evidence_is_bounded_and_printable() -> None:
    class Error:
        status = None
        message = "k3y\x00\x1b" + "m" * (2 * MAX_PROVIDER_ERROR_CHARACTERS)

    kept = provider_error_evidence(Error(), "k3y")
    assert kept["status"] is None
    assert kept["message"] is not None
    assert kept["message"].startswith("<redacted>  m")
    assert len(kept["message"]) == MAX_PROVIDER_ERROR_CHARACTERS

    class PlainError(Exception):
        pass

    assert provider_error_evidence(PlainError("plain text"), "") == {
        "status": None,
        "message": "plain text",
    }


async def test_a_successful_call_records_no_provider_error(tmp_path: Path) -> None:
    request, validator_for = planner_request()
    mock = MockGemini(reply(gemini_body(valid_payload())))
    client, _, _ = make_client(tmp_path, mock)
    result = await client.complete(
        request, case_id="fox", validator=validator_for("gemini_diagnostic")
    )
    assert result.valid and read_record(result.evidence_path)["provider_error"] is None


async def test_timeout_and_network_failures_settle_the_single_attempt(tmp_path: Path) -> None:
    request, validator_for = planner_request()

    def timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    mock = MockGemini(timeout)
    client, ledger, _ = make_client(tmp_path, mock)
    result = await client.complete(
        request, case_id="fox", validator=validator_for("gemini_diagnostic")
    )
    assert result.outcome is DiagnosticOutcome.TIMEOUT and len(mock.requests) == 1
    replay = await ledger.reserve(
        GeminiCallRole.DIAGNOSTIC, diagnostic_logical_call_id("run1", "fox", "planner")
    )
    assert replay.state == "timed_out"

    def disconnect(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    mock = MockGemini(disconnect)
    client, _, _ = make_client(tmp_path, mock, run_id="run2")
    result = await client.complete(
        request, case_id="fox", validator=validator_for("gemini_diagnostic")
    )
    assert (result.outcome, result.failure_code) == (DiagnosticOutcome.PROVIDER_FAILURE, "network")


async def test_a_call_at_the_cap_is_refused_before_network(tmp_path: Path) -> None:
    request, validator_for = planner_request()
    mock = MockGemini(reply(gemini_body(valid_payload())))
    client, ledger, _ = make_client(tmp_path, mock, diagnostic=settings(max_paid_calls=1))
    for index in range(1):
        await ledger.reserve(GeminiCallRole.DIAGNOSTIC, f"earlier-{index}")
    result = await client.complete(
        request, case_id="fox", validator=validator_for("gemini_diagnostic")
    )
    assert (result.outcome, result.failure_code) == (
        DiagnosticOutcome.BUDGET_EXHAUSTED,
        "cap_reached",
    )
    assert mock.requests == [] and result.paid_call_dispatched is False
    assert read_record(result.evidence_path)["paid_call_dispatched"] is False
    assert await ledger.used(GeminiCallRole.DIAGNOSTIC) == 1


async def test_missing_credential_spends_no_budget(tmp_path: Path) -> None:
    request, validator_for = planner_request()
    mock = MockGemini(reply(gemini_body(valid_payload())))
    loader = FakeSecretLoader(fail=True)
    client, ledger, _ = make_client(tmp_path, mock, secret_loader=loader)
    result = await client.complete(
        request, case_id="fox", validator=validator_for("gemini_diagnostic")
    )
    assert result.outcome is DiagnosticOutcome.CREDENTIAL_FAILURE and loader.calls == 1
    assert mock.requests == []
    assert await ledger.used(GeminiCallRole.DIAGNOSTIC) == 0


async def test_unprojectable_schema_and_image_budget_are_rejected_locally(tmp_path: Path) -> None:
    source = attachment("SOURCE", "img-1", (10, 20, 30))
    request = VlmStageRequest.build(
        stage_role="audit",
        stage_name="audit_plan",
        prompt_revision="TEST_V1",
        system_text="system",
        user_text="user",
        images=(source,),
        response_schema={"type": "object", "oneOf": []},
    )
    mock = MockGemini(reply(gemini_body("{}")))
    client, ledger, _ = make_client(tmp_path, mock)
    result = await client.complete(request, case_id="c1", validator=dict)
    assert (result.outcome, result.failure_code) == (
        DiagnosticOutcome.REQUEST_REJECTED_LOCALLY,
        "schema_projection_failed",
    )
    small = settings(max_total_image_bytes=len(source.data) - 1)
    client, ledger, _ = make_client(tmp_path, mock, diagnostic=small, run_id="run2")
    request = VlmStageRequest.build(
        stage_role="audit",
        stage_name="audit_plan",
        prompt_revision="TEST_V1",
        system_text="system",
        user_text="user",
        images=(source,),
        response_schema={"type": "object"},
    )
    result = await client.complete(request, case_id="c1", validator=dict)
    assert result.failure_code == "image_budget_exceeded"
    assert mock.requests == [] and await ledger.used(GeminiCallRole.DIAGNOSTIC) == 0


async def test_prompt_only_mode_sends_no_provider_schema(tmp_path: Path) -> None:
    request, validator_for = planner_request()
    mock = MockGemini(reply(gemini_body(valid_payload())))
    diagnostic = settings(response_format_mode="prompt_only", sampling_temperature=0.3)
    client, _, _ = make_client(tmp_path, mock, diagnostic=diagnostic)
    result = await client.complete(
        request, case_id="fox", validator=validator_for("gemini_diagnostic")
    )
    config = mock.body()["generationConfig"]
    assert "responseJsonSchema" not in config and "responseMimeType" not in config
    assert config["temperature"] == 0.3
    assert result.valid and read_record(result.evidence_path)["provider_schema"] is None


async def test_routing_is_explicit_per_stage(tmp_path: Path) -> None:
    request, validator_for = planner_request()
    mock = MockGemini(reply(gemini_body(valid_payload())))
    only_audit = settings(
        stage_routes={
            "planner": "configured_vision",
            "audit": "gemini_diagnostic",
            "verification": "configured_vision",
        }
    )
    client, ledger, _ = make_client(tmp_path, mock, diagnostic=only_audit)
    with pytest.raises(DiagnosticRoutingError, match="planner is not routed"):
        await client.complete(request, case_id="fox", validator=validator_for("gemini_diagnostic"))
    assert mock.requests == [] and await ledger.used(GeminiCallRole.DIAGNOSTIC) == 0
    writer = DiagnosticEvidenceWriter(tmp_path, "runs/diagnostic", run_id="run1")
    with pytest.raises(DiagnosticRoutingError):
        run_qwen_stage(
            object(),  # type: ignore[arg-type]
            request,
            case_id="fox",
            arm="gemini_diagnostic",
            owner_run_id="x",
            validator=dict,
            max_response_bytes=10,
            request_settings={},
            evidence=writer,
        )


def test_client_requires_an_enabled_profile_and_a_matching_ledger(tmp_path: Path) -> None:
    ledger = GeminiCallLedger(
        tmp_path,
        tmp_path / ".tmp" / "l.sqlite3",
        diagnostic_limit=2,
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )
    writer = DiagnosticEvidenceWriter(tmp_path, "runs/diagnostic", run_id="run1")
    disabled = settings(
        enabled=False,
        stage_routes={
            "planner": "configured_vision",
            "audit": "configured_vision",
            "verification": "configured_vision",
        },
    )
    with pytest.raises(VlmDiagnosticError, match="enabled profile"):
        GeminiDiagnosticStageClient(
            disabled, ledger=ledger, secret_loader=FakeSecretLoader(), evidence=writer
        )
    with pytest.raises(VlmDiagnosticError, match="differs"):
        GeminiDiagnosticStageClient(
            settings(max_paid_calls=3),
            ledger=ledger,
            secret_loader=FakeSecretLoader(),
            evidence=writer,
        )
    plain = GeminiCallLedger(
        tmp_path,
        tmp_path / ".tmp" / "p.sqlite3",
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )
    with pytest.raises(VlmDiagnosticError, match="no diagnostic role"):
        GeminiDiagnosticStageClient(
            settings(), ledger=plain, secret_loader=FakeSecretLoader(), evidence=writer
        )
    assert "redacted" in repr(
        GeminiDiagnosticStageClient(
            settings(max_paid_calls=2),
            ledger=ledger,
            secret_loader=FakeSecretLoader(),
            evidence=writer,
        )
    )


async def test_ledger_failures_fail_closed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    request, validator_for = planner_request()
    mock = MockGemini(reply(gemini_body(valid_payload())))
    client, ledger, _ = make_client(tmp_path, mock)

    def broken(*_: Any) -> Any:
        raise GeminiCallLedgerError("disk full")

    monkeypatch.setattr(ledger, "_reserve_sync", broken)
    with pytest.raises(VlmDiagnosticError, match="failed closed"):
        await client.complete(request, case_id="fox", validator=validator_for("gemini_diagnostic"))
    assert mock.requests == []
    monkeypatch.undo()

    monkeypatch.setattr(ledger, "_claim_transport_attempt_sync", broken)
    with pytest.raises(VlmDiagnosticError, match="failed closed"):
        await client.complete(request, case_id="fox", validator=validator_for("gemini_diagnostic"))
    assert mock.requests == []
    monkeypatch.undo()

    monkeypatch.setattr(ledger, "_claim_transport_attempt_sync", lambda *_: False)
    with pytest.raises(VlmDiagnosticError, match="could not be claimed"):
        await client.complete(request, case_id="fox2", validator=validator_for("gemini_diagnostic"))
    monkeypatch.undo()

    monkeypatch.setattr(ledger, "_settle_sync", broken)
    with pytest.raises(VlmDiagnosticError, match="failed closed"):
        await client.complete(request, case_id="fox3", validator=validator_for("gemini_diagnostic"))
    assert len(mock.requests) == 1


async def test_a_repeated_logical_call_is_refused(tmp_path: Path) -> None:
    request, validator_for = planner_request()
    mock = MockGemini(reply(gemini_body(valid_payload())))
    client, _, _ = make_client(tmp_path, mock)
    await client.complete(request, case_id="fox", validator=validator_for("gemini_diagnostic"))
    with pytest.raises(VlmDiagnosticError, match="already recorded"):
        await client.complete(request, case_id="fox", validator=validator_for("gemini_diagnostic"))
    assert len(mock.requests) == 1


async def test_evidence_write_failure_fails_closed(tmp_path: Path) -> None:
    request, validator_for = planner_request()
    mock = MockGemini(reply(gemini_body(valid_payload())))
    client, _, writer = make_client(tmp_path, mock)
    blocked = writer.directory / "fox" / "gemini_diagnostic" / "planner.json"
    blocked.parent.mkdir(parents=True)
    blocked.write_text("existing", encoding="utf-8")
    with pytest.raises(VlmDiagnosticError, match="could not be written"):
        await client.complete(request, case_id="fox", validator=validator_for("gemini_diagnostic"))
    with pytest.raises(VlmDiagnosticError, match="under runs/"):
        DiagnosticEvidenceWriter(tmp_path, ".tmp/evidence", run_id="run1")
    with pytest.raises(ValueError, match="run_id"):
        DiagnosticEvidenceWriter(tmp_path, "runs/x", run_id="../escape")


async def test_cancellation_settles_the_reservation(tmp_path: Path) -> None:
    request, validator_for = planner_request()
    started = asyncio.Event()

    class Hanging:
        def __init__(self) -> None:
            self.closed = False

        @property
        def aio(self) -> Any:
            outer = self

            class Models:
                async def generate_content(self, **_: Any) -> Any:
                    started.set()
                    await asyncio.sleep(3600)

            class Aio:
                models = Models()

                async def aclose(self) -> None:
                    outer.closed = True

            return Aio()

        def close(self) -> None:
            return None

    hanging = Hanging()
    diagnostic = settings()
    ledger = GeminiCallLedger(
        tmp_path,
        tmp_path / ".tmp" / "c.sqlite3",
        diagnostic_limit=3,
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )
    client = GeminiDiagnosticStageClient(
        diagnostic,
        ledger=ledger,
        secret_loader=FakeSecretLoader(),
        evidence=DiagnosticEvidenceWriter(tmp_path, "runs/diagnostic", run_id="run1"),
        client_factory=lambda **_: hanging,  # type: ignore[arg-type,return-value]
    )
    task = asyncio.create_task(
        client.complete(request, case_id="fox", validator=validator_for("gemini_diagnostic"))
    )
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert hanging.closed
    replay = await ledger.reserve(
        GeminiCallRole.DIAGNOSTIC, diagnostic_logical_call_id("run1", "fox", "planner")
    )
    assert replay.state == "cancelled"


def test_qwen_arm_records_failures_and_validation(tmp_path: Path) -> None:
    request, validator_for = planner_request()
    writer = DiagnosticEvidenceWriter(tmp_path, "runs/diagnostic", run_id="run1")

    def qwen(content: str, *, finish: str = "stop", model: str = "qwen-test") -> QwenClient:
        class Transport:
            def create_completion(self, **_: Any) -> dict[str, Any]:
                return {
                    "model": model,
                    "choices": [{"finish_reason": finish, "message": {"content": content}}],
                }

            def close(self) -> None:
                return None

        return QwenClient(
            project_root=tmp_path,
            config=QwenConfig(base_url="http://127.0.0.1:8081/v1", expected_model="qwen-test"),
            transport=Transport(),
        )

    common = {
        "validator": validator_for("qwen_thinking_on"),
        "max_response_bytes": 1_048_576,
        "request_settings": {"thinking": True, "thinking_budget_tokens": 1024},
        "evidence": writer,
        "owner_run_id": "wp9-run1",
    }
    invalid = run_qwen_stage(
        qwen('{"stage":"x"}'), request, case_id="a", arm="qwen_thinking_on", **common
    )
    assert invalid.outcome is DiagnosticOutcome.SCHEMA_INVALID
    truncated = run_qwen_stage(
        qwen('{"a":', finish="length"), request, case_id="b", arm="qwen_thinking_on", **common
    )
    assert (truncated.outcome, truncated.failure_code) == (
        DiagnosticOutcome.RESPONSE_FAILURE,
        "truncated_response",
    )
    assert truncated.raw_text == '{"a":'
    record = read_record(truncated.evidence_path)
    assert record["request_settings"]["thinking_budget_tokens"] == 1024
    assert record["provider"] == "local" and record["paid_call_dispatched"] is False
    mismatch = run_qwen_stage(
        qwen(valid_payload(), model="other"), request, case_id="c", arm="qwen_thinking_on", **common
    )
    assert mismatch.failure_code == "model_mismatch" and mismatch.value is None

    class Timeout:
        def create_completion(self, **_: Any) -> Any:
            raise TimeoutError

        def close(self) -> None:
            return None

    slow = QwenClient(
        project_root=tmp_path,
        config=QwenConfig(base_url="http://127.0.0.1:8081/v1", expected_model="qwen-test"),
        transport=Timeout(),
    )
    timed_out = run_qwen_stage(slow, request, case_id="d", arm="qwen_thinking_on", **common)
    assert timed_out.outcome is DiagnosticOutcome.TIMEOUT and timed_out.raw_text is None


def accepting_verify_reply(schema: dict[str, Any]) -> dict[str, Any]:
    """A reply passing every item; "with exactly two tails" is read as exactly 2, counted 2."""

    reply_payload: dict[str, Any] = {}
    for key, item in schema["properties"].items():
        answer = item["properties"]["answer"]["enum"][0]
        entry = {"evidence": "Looks right.", "answer": answer}
        if "requirement" in item["properties"]:
            entry["requirement"] = item["properties"]["requirement"]["const"]
        if "counted" in item["properties"]:
            entry.update(
                typed_count_fields(
                    {"requested_form": "exactly", "requested_number": 2, "counted": 2}
                )
            )
        reply_payload[key] = entry
    reply_payload["other"]["answer"] = "no other damage"
    return reply_payload


def with_model_count(ledger, *, item_index: int, basis: str, value: int, noun: str):
    """An explicit labelled model reading, independently of the fixture's prose."""
    count = next(item for item in ledger.requirements if item.kind is RequirementKind.COUNT)
    reading = LanguageCountRecord(
        basis=basis,
        value=value,
        unit="single",
        digit_bound=False,
        noun_quote=noun,
        start=count.source.start,
        end=count.source.end,
    )
    return ledger.model_copy(
        update={
            "language_fields": LanguageFieldsRecord(
                max_quote_characters=64,
                shapes=(),
                items=(
                    LanguageItemRecord(
                        item=item_index,
                        segment=0,
                        status="ok",
                        count=reading,
                        start=count.source.start,
                        end=count.source.end,
                        polarity="affirmative",
                    ),
                ),
            )
        }
    )


def test_planner_audit_and_verification_validators_share_one_contract() -> None:
    _request, validator_for = planner_request()
    parsed = json.loads(valid_payload())
    value = validator_for("qwen_thinking_off")(parsed)
    assert value.complete and value.ledger.status is LedgerStatus.COMPLETE
    assert {item.source.provider_id for item in value.ledger.requirements} <= {
        "qwen-diagnostic-thinking-off",
        None,
    }
    assert any(item.source.provider_id for item in value.ledger.requirements)
    gemini_value = validator_for("gemini_diagnostic")(parsed)
    assert {
        item.source.extraction_method.value
        for item in gemini_value.ledger.requirements
        if item.source.provider_id is not None
    } == {"gemini"}
    incomplete = validator_for("gemini_diagnostic")(json.loads(valid_payload(complete=False)))
    assert incomplete.complete is False and incomplete.blocking_issue_codes

    source = attachment("SOURCE", "fox-source", (200, 10, 10))
    audit, audit_validator = audit_stage(
        value.ledger,
        original_prompt=invocation().original_prompt.raw_content,
        source=source,
        not_applicable_kinds=COMMITTED_AUDIT_NA_KINDS,
    )
    assert audit.stage_role == "audit" and audit.images == (source,)
    # The diagnostic records the verdict call under its own revision (V02), not the edit call's V01.
    assert audit.prompt_revision == OBSERVATION_AUDIT_OBSERVE_REVISION
    assert audit.prompt_revision != OBSERVATION_AUDIT_REVISION
    assert audit.response_schema() == observation_schema(
        value.ledger, not_applicable_kinds=COMMITTED_AUDIT_NA_KINDS
    )
    answers = {
        key: {
            "requirement": item["properties"]["requirement"]["const"],
            "evidence": "The image shows it.",
            "answer": item["properties"]["answer"]["enum"][0],
        }
        for key, item in audit.response_schema()["properties"].items()
    }
    verdicts = audit_validator(answers)
    assert len(verdicts) == len(value.ledger.requirements)
    outcome, _, _, error = evaluate_reply(
        json.dumps({**answers, "extra": 1}),
        audit_validator,
        max_response_bytes=100_000,
        response_schema=audit.response_schema(),
    )
    assert outcome is DiagnosticOutcome.SCHEMA_INVALID and "ObservationAuditError" in error

    candidate = attachment("CANDIDATE", "fox-candidate", (10, 200, 10))
    verify, verify_validator = verification_stage(
        value.ledger,
        original_prompt="A red fox",
        source=source,
        candidate=candidate,
        preservation_goals=("background",),
        change_scope={"scope": "fox"},
    )
    assert verify.images == (source, candidate)
    schema = verify.response_schema()
    # "with exactly two tails" names no ENTITY item by id, so its count is never typed (I3).
    report = verify_validator(accepting_verify_reply(schema))
    assert report.recommendation.value == "review"
    assert [check.count.typed for check in report.checks if check.count is not None] == [False]
    # Bound by id to an ENTITY item "tails", the same reply passes; the claim must be the
    # whole text, so "with" moves to non_visual.
    bound = json.loads(valid_payload())
    tails_index = len(bound["requirements"])
    bound["requirements"].append(
        {"segment": 0, "kind": "entity", "excerpt": "tails", "atomic": True}
    )
    bound["requirements"][2].update(excerpt="exactly two tails", depends_on=[tails_index])
    bound_verify, bound_validator = verification_stage(
        with_model_count(
            validator_for("qwen_thinking_off")(bound).ledger,
            item_index=2,
            basis="total",
            value=2,
            noun="tails",
        ),
        original_prompt="A red fox",
        source=source,
        candidate=candidate,
        preservation_goals=("background",),
        change_scope={"scope": "fox"},
    )
    bound_report = bound_validator(accepting_verify_reply(bound_verify.response_schema()))
    assert bound_report.recommendation.value == "accept"
    # The ledger has a COUNT item, so the diagnostic call reads counts (decision 295 F1).
    assert verify.prompt_revision == "OBSERVATION_VERIFY_V08"
    assert verify.system_text.endswith(COUNT_SYSTEM_TEXT)
    assert any(
        "Excluded entity:" in text and "(hat)" in text for text in json.dumps(schema).split('"')
    )
    with pytest.raises(ValueError, match="SOURCE and CANDIDATE"):
        verification_stage(
            value.ledger,
            original_prompt="x",
            source=candidate,
            candidate=source,
            preservation_goals=(),
            change_scope={},
        )


@pytest.mark.parametrize("counted", [5, 4])
def test_a_relative_diagnostic_count_reads_the_source_but_never_accepts(counted: int) -> None:
    _request, validator_for = planner_stage(
        invocation("diag-apples", raw="Add two more apples."),
        include_source_image=True,
    )
    plan = {
        "stage": "requirement_planning",
        "coverage_complete": True,
        "requirements": [
            {"segment": 0, "kind": "entity", "excerpt": "apples", "atomic": True},
            {
                "segment": 0,
                "kind": "count",
                "excerpt": "Add two more apples",
                "depends_on": [0],
                "atomic": True,
            },
        ],
        "non_visual": [],
    }
    verify, validator = verification_stage(
        with_model_count(
            validator_for("qwen_thinking_off")(current_planner_reply(plan)).ledger,
            item_index=1,
            basis="added",
            value=2,
            noun="apples",
        ),
        original_prompt="Add two more apples.",
        source=attachment("SOURCE", "apples-source", (200, 10, 10)),
        candidate=attachment("CANDIDATE", "apples-candidate", (10, 200, 10)),
        preservation_goals=(),
        change_scope={},
    )
    # The change binds to "apples" by id, so the call also reads the SOURCE count (302c).
    assert verify.prompt_revision == "OBSERVATION_VERIFY_V10"
    assert verify.system_text.endswith(SOURCE_COUNT_SYSTEM_TEXT)
    reply = accepting_verify_reply(verify.response_schema())
    (count_key,) = [key for key, entry in reply.items() if "counted" in entry]
    reply[count_key].update(
        typed_count_fields(
            {
                "requested_form": "more or fewer than in SOURCE",
                "requested_number": 2,
                "source_counted": 3,
                "counted": counted,
            }
        )
    )
    # F-A4-1: no stored SOURCE count backs the reply's own M, so even 3 + 2 is reviewed.
    assert validator(reply).recommendation.value == "review"


def test_stage_request_is_immutable_and_validated() -> None:
    source = attachment("SOURCE", "img-1", (1, 2, 3))
    request = VlmStageRequest.build(
        stage_role="verification",
        stage_name="verify",
        prompt_revision="TEST_V1",
        system_text="system",
        user_text="user",
        images=(source,),
        response_schema={"type": "object"},
    )
    copy_ = request.response_schema()
    copy_["type"] = "array"
    assert request.response_schema() == {"type": "object"}
    assert "prompt=<redacted>" in repr(request)
    assert request.image_manifest()[0]["bytes"] == len(source.data)
    assert gemini_contents(request).parts[0].text == "IMAGE_LABEL: SOURCE"
    invalid: list[dict[str, Any]] = [
        {"stage_role": "base"},
        {"stage_name": "bad name"},
        {"system_text": " "},
        {"images": (source, source)},
        {"response_schema_json": '{"b":1, "a":2}'},
        {"response_schema_json": "[]"},
    ]
    base = {
        "stage_role": "verification",
        "stage_name": "verify",
        "prompt_revision": "TEST_V1",
        "system_text": "system",
        "user_text": "user",
        "images": (source,),
        "response_schema_json": '{"type":"object"}',
    }
    for change in invalid:
        with pytest.raises(ValueError):
            VlmStageRequest(**{**base, **change})
    with pytest.raises(TypeError):
        VlmStageRequest(**{**base, "images": (b"raw",)})


def test_tracked_cases_and_plan_are_bounded(tmp_path: Path) -> None:
    cases = load_diagnostic_cases(ROOT, "configs/evaluation/wp9-diagnostic-cases.yaml")
    assert [case.case_id for case in cases] == [
        "vi-mug",
        "json-lake",
        "zh-mug",
        "xml-umbrella",
        "tags-mug",
    ]
    assert {case.role for case in cases} == {"finding", "control"}
    plan = plan_diagnostic(
        cases,
        settings=settings(max_paid_calls=15),
        structured_complete={case.case_id: case.case_id == "xml-umbrella" for case in cases},
    )
    statuses = {(stage.case_id, stage.stage_role): stage.status for stage in plan.stages}
    assert statuses[("xml-umbrella", "planner")] == "not_applicable"
    assert statuses[("vi-mug", "verification")] == "not_run"
    assert plan.gemini_calls == 9 and plan.qwen_calls == 18
    with_candidate = cases[0].model_copy(
        update={
            "verification": cases[0]
            .model_validate(
                {
                    **cases[0].model_dump(),
                    "verification": {
                        "candidate": "./runs/x.png",
                        "preservation_goals": [],
                        "change_scope": {},
                    },
                }
            )
            .verification
        }
    )
    audit_only = settings(
        stage_routes={
            "planner": "configured_vision",
            "audit": "gemini_diagnostic",
            "verification": "configured_vision",
        }
    )
    plan = plan_diagnostic(
        [with_candidate], settings=audit_only, structured_complete={"vi-mug": False}
    )
    assert [stage.status for stage in plan.stages] == ["planned", "planned", "planned"]
    assert plan.gemini_calls == 1 and plan.qwen_calls == 6


@pytest.mark.parametrize(
    "content",
    [
        "schema: r2-wp9-diagnostic-cases-v1\ncases: []\n",
        "schema: other\ncases: [{case_id: a, role: control, source: x, prompt: p, "
        "verification: null}]\n",
        "schema: r2-wp9-diagnostic-cases-v1\ncases: [{case_id: a, role: control, source: x, "
        "prompt: p, verification: null, extra: 1}]\n",
        "schema: r2-wp9-diagnostic-cases-v1\ncases: [{case_id: a b, role: control, source: x, "
        "prompt: p, verification: null}]\n",
        ": [\n",
    ],
)
def test_case_file_is_strict(tmp_path: Path, content: str) -> None:
    (tmp_path / "configs").mkdir()
    (tmp_path / "configs" / "cases.yaml").write_text(content, encoding="utf-8")
    with pytest.raises(VlmDiagnosticError, match="case file is invalid"):
        load_diagnostic_cases(tmp_path, "configs/cases.yaml")


def test_case_ids_must_be_unique_and_images_local(tmp_path: Path) -> None:
    (tmp_path / "configs").mkdir()
    entry = "{case_id: a, role: control, source: ./runs/a.png, prompt: p, verification: null}"
    (tmp_path / "configs" / "cases.yaml").write_text(
        f"schema: r2-wp9-diagnostic-cases-v1\ncases: [{entry}, {entry}]\n", encoding="utf-8"
    )
    with pytest.raises(VlmDiagnosticError, match="unique"):
        load_diagnostic_cases(tmp_path, "configs/cases.yaml")
    with pytest.raises(VlmDiagnosticError, match="case file is invalid"):
        load_diagnostic_cases(tmp_path, "data/cases.yaml")
    (tmp_path / "runs").mkdir()
    (tmp_path / "runs" / "a.png").write_bytes(png_bytes((5, 5, 5)))
    image = load_case_image(tmp_path, "./runs/a.png", label="SOURCE", image_id="a-source")
    assert (image.width, image.height, image.media_type) == (8, 6, "image/png")
    (tmp_path / "configs" / "a.png").write_bytes(png_bytes((5, 5, 5)))
    with pytest.raises(VlmDiagnosticError, match="a-source"):
        load_case_image(tmp_path, "./configs/a.png", label="SOURCE", image_id="a-source")
    (tmp_path / "runs" / "bad.png").write_bytes(b"not an image")
    with pytest.raises(VlmDiagnosticError):
        load_case_image(tmp_path, "./runs/bad.png", label="SOURCE", image_id="bad")


def test_case_invocation_uses_the_production_format_detector(tmp_path: Path) -> None:
    cases = load_diagnostic_cases(ROOT, "configs/evaluation/wp9-diagnostic-cases.yaml")
    source = attachment("SOURCE", "c-source", (1, 1, 1))
    formats = {}
    for case in cases:
        work = case_planning_invocation(case, source)
        assert work.original_prompt.raw_content == case.prompt
        formats[case.case_id] = work.original_prompt.declared_format.value
        ledger = structured_case_ledger(work)
        assert ledger.status in {LedgerStatus.COMPLETE, LedgerStatus.NEEDS_REVIEW}
    assert formats["json-lake"] == "json" and formats["xml-umbrella"] == "xml"


# QA probe values: each breaks the audit EVIDENCE_PATTERN, which the Gemini projection drops.
QA_PROBE_VALUES = ('The fox is "red".', "first line\nsecond line", "back\\slash")


def audit_fixture() -> tuple[VlmStageRequest, Callable[[Any], Any], dict[str, Any]]:
    _request, validator_for = planner_request()
    ledger = validator_for("qwen_thinking_off")(json.loads(valid_payload())).ledger
    source = attachment("SOURCE", "fox-source", (200, 10, 10))
    audit, audit_validator = audit_stage(
        ledger,
        original_prompt=invocation().original_prompt.raw_content,
        source=source,
        not_applicable_kinds=COMMITTED_AUDIT_NA_KINDS,
    )
    answers = {
        key: {
            "requirement": item["properties"]["requirement"]["const"],
            "evidence": "The image shows it.",
            "answer": item["properties"]["answer"]["enum"][0],
        }
        for key, item in audit.response_schema()["properties"].items()
    }
    return audit, audit_validator, answers


@pytest.mark.parametrize("evidence", QA_PROBE_VALUES)
def test_dropped_schema_constraints_are_enforced_on_every_reply(evidence: str) -> None:
    audit, audit_validator, answers = audit_fixture()
    first = next(iter(answers))
    answers[first]["evidence"] = evidence
    # The stage validator alone accepts the value; only the full schema catches it.
    audit_validator(answers)
    outcome, parsed, value, error = evaluate_reply(
        json.dumps(answers),
        audit_validator,
        max_response_bytes=100_000,
        response_schema=audit.response_schema(),
    )
    assert outcome is DiagnosticOutcome.SCHEMA_INVALID and value is None
    assert parsed == answers
    assert error is not None and error.startswith("SchemaConstraintError")
    assert f"$.{first}.evidence" in error


async def test_gemini_and_qwen_are_judged_by_the_same_full_contract(tmp_path: Path) -> None:
    audit, audit_validator, answers = audit_fixture()
    answers[next(iter(answers))]["evidence"] = QA_PROBE_VALUES[0]
    reply_text = json.dumps(answers)
    mock = MockGemini(reply(gemini_body(reply_text)))
    only_audit = settings(
        stage_routes={
            "planner": "configured_vision",
            "audit": "gemini_diagnostic",
            "verification": "configured_vision",
        }
    )
    client, _, writer = make_client(tmp_path, mock, diagnostic=only_audit)
    gemini = await client.complete(audit, case_id="fox", validator=audit_validator)
    assert "pattern" not in json.dumps(mock.body()["generationConfig"]["responseJsonSchema"])

    class Transport:
        def create_completion(self, **_: Any) -> dict[str, Any]:
            return {
                "model": "qwen-test",
                "choices": [{"finish_reason": "stop", "message": {"content": reply_text}}],
            }

        def close(self) -> None:
            return None

    qwen = QwenClient(
        project_root=tmp_path,
        config=QwenConfig(base_url="http://127.0.0.1:8081/v1", expected_model="qwen-test"),
        transport=Transport(),
    )
    local = run_qwen_stage(
        qwen,
        audit,
        case_id="fox",
        arm="qwen_thinking_off",
        owner_run_id="wp9-run1-fox",
        validator=audit_validator,
        max_response_bytes=100_000,
        request_settings={},
        evidence=writer,
    )
    for result in (gemini, local):
        assert result.outcome is DiagnosticOutcome.SCHEMA_INVALID
        assert result.validation_error is not None
        assert result.validation_error.startswith("SchemaConstraintError")


@pytest.mark.parametrize(
    ("schema", "good", "bad"),
    [
        ({"type": "string", "minLength": 2}, "ab", "a"),
        ({"type": "string", "maxLength": 2}, "ab", "abc"),
        ({"type": "string", "pattern": "^[a-z]+$"}, "abc", "abc\n"),
        ({"type": "string", "pattern": "[$]x"}, "a$x", "ax"),
        ({"type": "string", "pattern": "^a\\$b"}, "a$b", "ab"),
        ({"type": "string", "pattern": "("}, None, "x"),
        ({"type": "integer", "exclusiveMinimum": 1}, 2, 1),
        ({"type": "number", "exclusiveMaximum": 1}, 0.5, 1),
        ({"type": "integer", "multipleOf": 3}, 6, 7),
        ({"type": "array", "uniqueItems": True}, [1, 2], [1, 1]),
        ({"anyOf": [{"type": "null"}, {"type": "string", "maxLength": 1}]}, None, "ab"),
        (
            {"type": "array", "prefixItems": [{"type": "string", "maxLength": 1}]},
            ["a", 5],
            ["ab"],
        ),
        (
            {
                "$defs": {"short": {"type": "string", "maxLength": 1}},
                "type": "object",
                "properties": {"a": {"$ref": "#/$defs/short"}},
            },
            {"a": "x", "other": "long"},
            {"a": "xy"},
        ),
        ({"properties": {"a": {"$ref": "#/$defs/missing"}}}, {"b": 1}, {"a": 1}),
        ({"type": ["string", "null"]}, None, 1),
        ({"type": "boolean"}, True, 1),
    ],
)
def test_schema_constraint_check_covers_the_dropped_keywords(
    schema: dict[str, Any], good: object, bad: object
) -> None:
    if good is not None or "anyOf" in schema or ("type" in schema and "null" in schema["type"]):
        check_schema_constraints(good, schema)
    with pytest.raises(SchemaConstraintError):
        check_schema_constraints(bad, schema)


def test_schema_constraint_check_is_depth_bounded() -> None:
    schema: dict[str, Any] = {"type": "string"}
    instance: object = "x"
    for _ in range(40):
        schema = {"type": "array", "items": schema}
        instance = [instance]
    with pytest.raises(SchemaConstraintError, match="nesting"):
        check_schema_constraints(instance, schema)


async def test_non_default_deadline_and_output_cap_reach_the_wire(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    request, validator_for = planner_request()
    mock = MockGemini(reply(gemini_body(valid_payload())))
    seen: dict[str, Any] = {}

    def factory(*, api_key: str, http_options: types.HttpOptions) -> genai.Client:
        seen["http_timeout_ms"] = http_options.timeout
        seen["client_args"] = http_options.client_args
        seen["async_client_args"] = http_options.async_client_args
        return mock.factory(api_key=api_key, http_options=http_options)

    real_timeout = asyncio.timeout

    def timeout(delay: float | None) -> asyncio.Timeout:
        seen["deadline_seconds"] = delay
        return real_timeout(delay)

    monkeypatch.setattr(
        diagnostic_module, "asyncio", ModuleView(diagnostic_module.asyncio, timeout=timeout)
    )
    diagnostic = settings(request_timeout_seconds=45.0, max_output_tokens=2048, trust_env=True)
    ledger = GeminiCallLedger(
        tmp_path,
        tmp_path / ".tmp" / "w.sqlite3",
        diagnostic_limit=3,
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )
    client = GeminiDiagnosticStageClient(
        diagnostic,
        ledger=ledger,
        secret_loader=FakeSecretLoader(),
        evidence=DiagnosticEvidenceWriter(tmp_path, "runs/diagnostic", run_id="run1"),
        client_factory=factory,
    )
    result = await client.complete(
        request, case_id="fox", validator=validator_for("gemini_diagnostic")
    )
    assert result.valid
    wire_args = {"follow_redirects": False, "trust_env": True}
    assert 0 < seen["http_timeout_ms"] <= 45_000
    assert 0 < seen["deadline_seconds"] <= 45.0
    assert seen["client_args"] == seen["async_client_args"] == wire_args
    assert mock.body()["generationConfig"]["maxOutputTokens"] == 2048
    record = read_record(result.evidence_path)
    assert record["request_settings"]["request_timeout_seconds"] == 45.0
    assert record["request_settings"]["max_output_tokens"] == 2048


async def test_inline_request_size_is_bounded_after_base64_inflation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    request, validator_for = planner_request()
    projected = project_gemini_response_schema(request.response_schema())
    estimate = estimated_inline_request_bytes(request, projected)
    image = request.images[0]
    schema_bytes = len(
        json.dumps(
            projected.schema, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode()
    )
    assert estimate == (
        4 * -(-len(image.data) // 3)
        + len(b"IMAGE_LABEL: SOURCE")
        + len(request.system_text.encode())
        + len(request.user_text.encode())
        + schema_bytes
    )
    assert estimated_inline_request_bytes(request, None) < estimate
    assert GEMINI_INLINE_REQUEST_BYTE_LIMIT == 20_000_000
    # A 16 MiB raw image passes the raw 20,000,000-byte budget but not the inflated request limit.
    assert GEMINI_INLINE_REQUEST_BYTE_LIMIT < 4 * ((16 * 1024 * 1024 + 2) // 3)
    monkeypatch.setattr(diagnostic_module, "GEMINI_INLINE_REQUEST_BYTE_LIMIT", estimate - 1)
    mock = MockGemini(reply(gemini_body(valid_payload())))
    client, ledger, _ = make_client(tmp_path, mock)
    result = await client.complete(
        request, case_id="fox", validator=validator_for("gemini_diagnostic")
    )
    assert (result.outcome, result.failure_code) == (
        DiagnosticOutcome.REQUEST_REJECTED_LOCALLY,
        "inline_request_too_large",
    )
    assert mock.requests == [] and await ledger.used(GeminiCallRole.DIAGNOSTIC) == 0
    monkeypatch.setattr(diagnostic_module, "GEMINI_INLINE_REQUEST_BYTE_LIMIT", estimate)
    client, _, _ = make_client(tmp_path, mock, run_id="run2")
    ok = await client.complete(request, case_id="fox", validator=validator_for("gemini_diagnostic"))
    assert ok.valid and len(mock.requests) == 1


async def test_dispatch_flag_is_false_when_nothing_reached_the_network(tmp_path: Path) -> None:
    request, validator_for = planner_request()

    def broken_factory(**_: Any) -> Any:
        raise RuntimeError("client construction failed")

    ledger = GeminiCallLedger(
        tmp_path,
        tmp_path / ".tmp" / "d.sqlite3",
        diagnostic_limit=3,
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )
    client = GeminiDiagnosticStageClient(
        settings(),
        ledger=ledger,
        secret_loader=FakeSecretLoader(),
        evidence=DiagnosticEvidenceWriter(tmp_path, "runs/diagnostic", run_id="run1"),
        client_factory=broken_factory,
    )
    result = await client.complete(
        request, case_id="fox", validator=validator_for("gemini_diagnostic")
    )
    assert (result.outcome, result.failure_code) == (
        DiagnosticOutcome.PROVIDER_FAILURE,
        "local_request_error",
    )
    assert result.paid_call_dispatched is False
    assert read_record(result.evidence_path)["paid_call_dispatched"] is False
    # The reserved slot is still counted.
    assert await ledger.used(GeminiCallRole.DIAGNOSTIC) == 1
    replay = await ledger.reserve(
        GeminiCallRole.DIAGNOSTIC, diagnostic_logical_call_id("run1", "fox", "planner")
    )
    assert replay.state == "failed"

    def sdk_breaks(request: httpx.Request) -> httpx.Response:
        raise ValueError("unexpected SDK state")

    mock = MockGemini(sdk_breaks)
    client, _, _ = make_client(tmp_path, mock, run_id="run2")
    result = await client.complete(
        request, case_id="fox", validator=validator_for("gemini_diagnostic")
    )
    assert (result.failure_code, result.paid_call_dispatched) == ("local_transport_error", True)


def test_deployed_diagnostic_coverage_requires_the_model_declaration() -> None:
    from image_correction.observation_audit import ObservationAuditError
    from image_correction.requirement_ledger import CoverageVerdict

    _, validator_for = planner_request()
    validator = validator_for("qwen_thinking_off")
    missing = json.loads(valid_payload())
    missing.pop("coverage_complete")
    omitted = validator(missing).ledger
    covered = validator(json.loads(valid_payload())).ledger
    assert omitted.coverage_verdict is CoverageVerdict.NEEDS_REVIEW
    assert covered.coverage_verdict is CoverageVerdict.TRUSTED
    with pytest.raises(ObservationAuditError):
        observation_schema(omitted, not_applicable_kinds=COMMITTED_AUDIT_NA_KINDS)
    observation_schema(covered, not_applicable_kinds=COMMITTED_AUDIT_NA_KINDS)


@pytest.mark.parametrize("driver_name", ["stdlib", "pysqlite3"])
@pytest.mark.parametrize("after_paid", [False, True])
async def test_sqlite_provenance_contention_leaves_loop_available(
    project_tmp,
    monkeypatch,
    driver_name,
    after_paid,
):
    """Replay SOL-1 with an exclusive native lock and a heartbeat releasing it."""
    import threading
    from contextlib import closing

    diagnostic = settings()
    ledger = GeminiCallLedger(
        project_tmp,
        ".tmp/heartbeat.sqlite3",
        sqlite_policy=policy(driver_name),
        diagnostic_limit=diagnostic.max_paid_calls,
        busy_timeout_ms=1000,
        image_edit_limit=5,
        planner_limit=6,
    )
    with closing(ledger._sqlite.connect(str(ledger.path), isolation_level=None)) as conn:
        conn.execute("pragma journal_mode=delete")
    mock = MockGemini(reply(gemini_body(valid_payload())))
    client = GeminiDiagnosticStageClient(
        diagnostic,
        ledger=ledger,
        secret_loader=FakeSecretLoader(fail=not after_paid),
        evidence=DiagnosticEvidenceWriter(project_tmp, "runs/probe", run_id="heartbeat"),
        client_factory=mock.factory,
    )
    monkeypatch.setattr(client, "_record", lambda _request, result: result)
    held = threading.Event()
    heartbeat = threading.Event()
    observed = []
    failures = []

    def holder():
        try:
            with closing(ledger._sqlite.connect(str(ledger.path), isolation_level=None)) as conn:
                conn.execute("begin exclusive")
                held.set()
                observed.append(heartbeat.wait(0.35))
                conn.execute("rollback")
        except BaseException as error:
            failures.append(error)
            held.set()

    thread = threading.Thread(target=holder)

    async def begin_lock():
        thread.start()
        assert await asyncio.to_thread(held.wait, 2)
        assert not failures

    original_settle = ledger.settle
    settlements = []

    async def settle(reservation, state):
        settlements.append(state)
        await original_settle(reservation, state)
        await begin_lock()

    if after_paid:
        monkeypatch.setattr(ledger, "settle", settle)
    else:
        await begin_lock()

    async def pulse():
        if after_paid:
            while not held.is_set():
                await asyncio.sleep(0.001)
        await asyncio.sleep(0.02)
        heartbeat.set()

    pulse_task = asyncio.create_task(pulse())
    request, validator_for = planner_request()
    try:
        result = await client.complete(
            request, case_id="fox", validator=validator_for("gemini_diagnostic")
        )
        await pulse_task
    finally:
        heartbeat.set()
        await asyncio.to_thread(thread.join, 2)
    assert not thread.is_alive() and not failures
    assert observed == [True], "SQLite provenance blocked the event-loop heartbeat"
    assert result.paid_call_dispatched is after_paid
    assert result.request_settings["sqlite_identity"] == ledger._sqlite.identity.as_dict()
    assert len(mock.requests) == int(after_paid)
    assert settlements == (["completed"] if after_paid else [])


@pytest.mark.parametrize("after_paid", [False, True])
async def test_provenance_cancellation_waits_without_double_settlement(
    project_tmp,
    monkeypatch,
    after_paid,
):
    import threading

    mock = MockGemini(reply(gemini_body(valid_payload())))
    client, ledger, _ = make_client(
        project_tmp, mock, secret_loader=FakeSecretLoader(fail=not after_paid)
    )
    entered = threading.Event()
    release = threading.Event()
    ended = threading.Event()
    original_identity = GeminiCallLedger.sqlite_identity.fget

    def identity(owner):
        entered.set()
        try:
            assert release.wait(2)
            return original_identity(owner)
        finally:
            ended.set()

    monkeypatch.setattr(GeminiCallLedger, "sqlite_identity", property(identity))
    original_settle = ledger.settle
    settlements = []

    async def settle(reservation, state):
        settlements.append(state)
        await original_settle(reservation, state)

    monkeypatch.setattr(ledger, "settle", settle)
    request, validator_for = planner_request()
    task = asyncio.create_task(
        client.complete(
            request,
            case_id="fox",
            validator=validator_for("gemini_diagnostic"),
        )
    )
    try:
        assert await asyncio.to_thread(entered.wait, 2)
        task.cancel()
        await asyncio.sleep(0.02)
        assert not task.done() and not ended.is_set()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
    finally:
        release.set()
        await asyncio.gather(task, return_exceptions=True)
    assert ended.is_set()
    assert settlements == (["completed"] if after_paid else [])
    assert len(mock.requests) == int(after_paid)


@pytest.mark.parametrize("after_paid", [False, True])
async def test_provenance_failure_translates_without_resettlement(
    project_tmp,
    monkeypatch,
    after_paid,
):
    mock = MockGemini(reply(gemini_body(valid_payload())))
    client, ledger, _ = make_client(
        project_tmp, mock, secret_loader=FakeSecretLoader(fail=not after_paid)
    )

    def broken(_):
        raise GeminiCallLedgerError("test provenance read failure")

    monkeypatch.setattr(GeminiCallLedger, "sqlite_identity", property(broken))
    original_settle = ledger.settle
    settlements = []

    async def settle(reservation, state):
        settlements.append(state)
        await original_settle(reservation, state)

    monkeypatch.setattr(ledger, "settle", settle)
    request, validator_for = planner_request()
    with pytest.raises(VlmDiagnosticError, match="failed closed"):
        await client.complete(request, case_id="fox", validator=validator_for("gemini_diagnostic"))
    assert settlements == (["completed"] if after_paid else [])
    assert len(mock.requests) == int(after_paid)


def rate_limited_then(
    ok: Callable[[httpx.Request], httpx.Response], *, limited: int = 1, advice: str | None = "0"
) -> Callable[[httpx.Request], httpx.Response]:
    """Answer the first ``limited`` requests with 429, then delegate to ``ok``."""

    seen = {"count": 0}

    def respond(request: httpx.Request) -> httpx.Response:
        seen["count"] += 1
        if seen["count"] <= limited:
            return httpx.Response(
                429,
                json={"error": {"code": 429, "message": "slow down"}},
                headers={} if advice is None else {"Retry-After": advice},
                request=request,
            )
        return ok(request)

    return respond


@pytest.mark.parametrize(("advice", "calls"), [("0", 2), (None, 1), ("86400", 1)])
async def test_a_recorded_429_is_retried_as_a_counted_paid_attempt(
    tmp_path: Path, advice: str | None, calls: int
) -> None:
    request, validator_for = planner_request()
    mock = MockGemini(
        rate_limited_then(reply(gemini_body(valid_payload())), advice=advice),
    )
    client, ledger, _ = make_client(
        tmp_path, mock, diagnostic=settings(transport_retries=1, max_attempts_per_call=2)
    )
    result = await client.complete(
        request, case_id="fox", validator=validator_for("gemini_diagnostic")
    )
    assert result.valid if calls == 2 else result.outcome is DiagnosticOutcome.RATE_LIMITED
    assert len(mock.requests) == await ledger.used(GeminiCallRole.DIAGNOSTIC) == calls


async def test_rate_limit_retries_stop_at_the_configured_bound(tmp_path: Path) -> None:
    request, validator_for = planner_request()
    mock = MockGemini(
        rate_limited_then(reply(gemini_body(valid_payload())), limited=5),
    )
    client, ledger, _ = make_client(
        tmp_path,
        mock,
        diagnostic=settings(transport_retries=2, max_attempts_per_call=3, max_paid_calls=5),
    )
    result = await client.complete(
        request, case_id="fox", validator=validator_for("gemini_diagnostic")
    )
    assert result.outcome is DiagnosticOutcome.RATE_LIMITED and len(mock.requests) == 3
    assert await ledger.used(GeminiCallRole.DIAGNOSTIC) == 3


async def test_zero_retries_never_repeat_a_rate_limited_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    request, validator_for = planner_request()
    mock = MockGemini(rate_limited_then(reply(gemini_body(valid_payload())), advice="3"))
    client, ledger, _ = make_client(tmp_path, mock)
    waits = []

    async def wait(retry_at: float | None, deadline: float) -> bool:
        waits.append((retry_at, deadline))
        return True

    monkeypatch.setattr(diagnostic_module, "wait_for_gemini_retry", wait)
    result = await client.complete(
        request, case_id="fox", validator=validator_for("gemini_diagnostic")
    )
    assert result.outcome is DiagnosticOutcome.RATE_LIMITED and len(mock.requests) == 1
    assert await ledger.used(GeminiCallRole.DIAGNOSTIC) == 1
    assert waits == []


@pytest.mark.parametrize("status", [500, 504])
async def test_other_failures_are_never_retried(tmp_path: Path, status: int) -> None:
    request, validator_for = planner_request()
    mock = MockGemini(reply({"error": {"code": status, "message": "x"}}, status))
    client, ledger, _ = make_client(
        tmp_path, mock, diagnostic=settings(transport_retries=2, max_attempts_per_call=3)
    )
    await client.complete(request, case_id="fox", validator=validator_for("gemini_diagnostic"))
    assert len(mock.requests) == 1
    assert await ledger.used(GeminiCallRole.DIAGNOSTIC) == 1


async def test_a_timeout_is_never_retried_even_with_retries_configured(tmp_path: Path) -> None:
    request, validator_for = planner_request()

    def timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    mock = MockGemini(timeout)
    client, ledger, _ = make_client(
        tmp_path, mock, diagnostic=settings(transport_retries=2, max_attempts_per_call=3)
    )
    result = await client.complete(
        request, case_id="fox", validator=validator_for("gemini_diagnostic")
    )
    assert result.outcome is DiagnosticOutcome.TIMEOUT and len(mock.requests) == 1
    assert await ledger.used(GeminiCallRole.DIAGNOSTIC) == 1


async def test_the_paid_cap_blocks_a_retry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    request, validator_for = planner_request()
    mock = MockGemini(rate_limited_then(reply(gemini_body(valid_payload())), advice="3"))
    client, ledger, _ = make_client(
        tmp_path,
        mock,
        diagnostic=settings(transport_retries=1, max_attempts_per_call=2, max_paid_calls=2),
    )
    # One earlier logical call leaves exactly one unit: the reservation, with no room to retry.
    await ledger.reserve(GeminiCallRole.DIAGNOSTIC, "earlier")
    waits = []

    async def wait(retry_at: float | None, deadline: float) -> bool:
        waits.append((retry_at, deadline))
        return True

    monkeypatch.setattr(diagnostic_module, "wait_for_gemini_retry", wait)
    result = await client.complete(
        request, case_id="fox", validator=validator_for("gemini_diagnostic")
    )
    assert result.outcome is DiagnosticOutcome.RATE_LIMITED and len(mock.requests) == 1
    assert await ledger.used(GeminiCallRole.DIAGNOSTIC) == 2
    assert waits == []


@pytest.mark.parametrize("competing_spend", [False, True])
async def test_retry_wait_precedes_the_counted_claim(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, competing_spend: bool
) -> None:
    request, validator_for = planner_request()
    mock = MockGemini(rate_limited_then(reply(gemini_body(valid_payload())), advice="3"))
    role = GeminiCallRole.DIAGNOSTIC
    client, ledger, _ = make_client(
        tmp_path,
        mock,
        diagnostic=settings(transport_retries=1, max_attempts_per_call=2, max_paid_calls=2),
    )
    steps = []
    mark_retryable = ledger.mark_retryable_failure

    async def wait(retry_at: float | None, deadline: float) -> bool:
        assert retry_at is not None and asyncio.get_running_loop().time() < retry_at < deadline
        assert len(mock.requests) == await ledger.used(role) == 1
        steps.append("wait")
        if competing_spend:
            await ledger.reserve(role, "competing")
        return True

    async def mark(*args):
        steps.append("mark")
        return await mark_retryable(*args)

    monkeypatch.setattr(diagnostic_module, "wait_for_gemini_retry", wait)
    monkeypatch.setattr(ledger, "mark_retryable_failure", mark)
    result = await client.complete(
        request, case_id="fox", validator=validator_for("gemini_diagnostic")
    )
    assert steps == ["wait", "mark"]
    assert await ledger.used(role) == 2
    if competing_spend:
        assert result.outcome is DiagnosticOutcome.RATE_LIMITED
        assert len(mock.requests) == 1
    else:
        assert result.valid
        assert len(mock.requests) == 2
