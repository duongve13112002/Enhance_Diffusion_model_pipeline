"""Per-role effort/thinking and stored thinking summaries (decision 540), CPU doubles only."""

from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from image_correction.claude_settings import (
    CLAUDE_CALL_ROLES,
    CLAUDE_EDIT_PLANNING_ROLES,
    CLAUDE_MARK_INVENTORY_ROLE,
    ClaudeCallRole,
    ClaudeSettings,
)
from image_correction.requirement_planner import PlannerProviderError
from tests.unit.claude_fixtures import (
    DUMMY_KEY,
    FakeClient,
    client,
    every_role_row,
    message,
    profile,
    request,
    settings,
)

EVIDENCE = "runs/claude-provider/evidence"


def table(**rows: dict[str, Any]) -> dict[str, Any]:
    """The profile's ``role_inference`` with the given rows' fields changed."""

    value = every_role_row()
    for role, fields in rows.items():
        value[role] = {**value[role], **fields}
    return value


def summarized(**extra: Any) -> ClaudeSettings:
    """Settings whose planner row asks for summarized thinking, with the store on."""

    return settings(
        role_inference=table(planner={"thinking_display": "summarized"}),
        thinking_evidence={"enabled": True, "max_bytes_per_call": 32768},
        **extra,
    )


def thinking(text: str) -> SimpleNamespace:
    return SimpleNamespace(type="thinking", thinking=text, signature="sig")


def answer(text: str = '{"answer": "ok"}') -> SimpleNamespace:
    return SimpleNamespace(type="text", text=text)


def evidence_files(root: Path, pattern: str) -> list[Path]:
    return sorted((root / EVIDENCE).glob(pattern))


def test_the_profile_table_has_exactly_one_row_per_call_role() -> None:
    table: Any = ClaudeSettings.model_fields["role_inference"].annotation
    assert set(table.model_fields) == set(CLAUDE_CALL_ROLES)


@pytest.mark.parametrize("role", CLAUDE_CALL_ROLES)
def test_for_role_returns_that_roles_own_row(role: ClaudeCallRole) -> None:
    # A distinct effort per role would not fit three levels; a distinct budget per role does.
    rows = {
        name: {"thinking_mode": "enabled", "thinking_budget_tokens": 1024 + index}
        for index, name in enumerate(CLAUDE_CALL_ROLES)
    }
    configured = settings(role_inference=table(**rows))
    expected = 1024 + CLAUDE_CALL_ROLES.index(role)
    assert configured.role_inference.for_role(role).thinking_budget_tokens == expected


def test_an_unknown_role_has_no_row() -> None:
    with pytest.raises(ValueError, match="unknown Claude role"):
        settings().role_inference.for_role("invented")  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "role",
    [
        role
        for role in CLAUDE_CALL_ROLES
        if role not in (*CLAUDE_EDIT_PLANNING_ROLES, CLAUDE_MARK_INVENTORY_ROLE)
    ],
)
def test_a_missing_role_row_is_refused(role: str) -> None:
    raw = profile()
    del raw["role_inference"][role]
    with pytest.raises(ValueError, match="declare every setting"):
        ClaudeSettings.model_validate(raw)


def test_a_role_without_a_row_has_no_default_and_leaves_the_profile_bytes_alone() -> None:
    # The grant of a role without its row is refused (``test_cloud_mark_inventory``).
    table = settings().role_inference
    assert CLAUDE_MARK_INVENTORY_ROLE not in table.declared_roles
    assert CLAUDE_MARK_INVENTORY_ROLE not in table.model_dump()
    with pytest.raises(ValueError, match="no row for mark_inventory"):
        table.for_role(CLAUDE_MARK_INVENTORY_ROLE)


@pytest.mark.parametrize("key", ["role_inference", "thinking_evidence"])
def test_the_new_blocks_are_required(key: str) -> None:
    raw = profile()
    del raw[key]
    with pytest.raises(ValueError, match="declare every setting"):
        ClaudeSettings.model_validate(raw)


@pytest.mark.parametrize(
    "key", ["thinking_mode", "thinking_budget_tokens", "thinking_display", "effort"]
)
def test_the_old_global_keys_are_gone(key: str) -> None:
    raw = profile()
    raw[key] = None
    with pytest.raises(ValueError, match="Extra inputs"):
        ClaudeSettings.model_validate(raw)


def test_the_request_takes_each_roles_own_row(tmp_path: Path) -> None:
    configured = settings(
        role_inference=table(
            planner={"effort": "low"},
            verification={"thinking_mode": "disabled", "thinking_display": None},
        )
    )
    transport, _, _ = client(tmp_path, configured=configured)
    planner, _ = transport.prepare(request(role="planner"))
    verification, _ = transport.prepare(request(role="verification"))
    assert planner["output_config"]["effort"] == "low"
    assert planner["thinking"] == {"type": "adaptive", "display": "omitted"}
    assert verification["thinking"] == {"type": "disabled"}
    assert "effort" not in verification["output_config"]


def test_a_default_row_sends_no_thinking_object(tmp_path: Path) -> None:
    configured = settings(
        role_inference=table(planner={"thinking_mode": "default", "thinking_display": None})
    )
    transport, _, _ = client(tmp_path, configured=configured)
    kwargs, _ = transport.prepare(request(role="planner"))
    assert "thinking" not in kwargs


def test_the_committed_wire_is_unchanged_by_the_table(tmp_path: Path) -> None:
    # Today's values written explicitly: adaptive thinking, text omitted, the default effort.
    transport, _, _ = client(tmp_path)
    kwargs, _ = transport.prepare(request(role="planner"))
    assert kwargs["thinking"] == {"type": "adaptive", "display": "omitted"}
    assert "effort" not in kwargs["output_config"]
    assert kwargs["max_tokens"] == 16384


def test_the_request_hash_binds_the_rows_effort(tmp_path: Path) -> None:
    plain, _, _ = client(tmp_path / "a")
    low, _, _ = client(
        tmp_path / "b", configured=settings(role_inference=table(planner={"effort": "low"}))
    )
    first, _ = plain.prepare(request())
    second, _ = low.prepare(request())
    assert json.dumps(first, sort_keys=True) != json.dumps(second, sort_keys=True)


@pytest.mark.asyncio
async def test_a_summary_is_stored_bound_to_the_request_and_the_answer(tmp_path: Path) -> None:
    fake = FakeClient(message(blocks=[thinking("first idea"), thinking("second"), answer()]))
    transport, _, factory = client(tmp_path, configured=summarized(), fake=fake)
    result = await transport.complete(request(), dict)
    assert factory.client.calls[0]["thinking"] == {"type": "adaptive", "display": "summarized"}
    (main,) = [
        path
        for path in evidence_files(tmp_path, "claude-*.json")
        if not path.name.endswith(".thinking.json")
    ]
    (stored,) = evidence_files(tmp_path, "claude-*.thinking.json")
    record = json.loads(stored.read_text(encoding="utf-8"))
    evidence = json.loads(main.read_text(encoding="utf-8"))
    text = "first idea\n\nsecond"
    assert record["schema_version"] == "claude-thinking-summary-v1"
    assert stored.name == main.name.replace(".json", ".thinking.json")
    assert record["response_sha256"] == result.sha256 == evidence["receipt"]["response_sha256"]
    assert record["request_sha256"] == evidence["request_sha256"]
    assert (record["call_id"], record["role"], record["state"]) == (
        "test-call",
        "planner",
        "succeeded",
    )
    assert record["summary_text"] == text
    assert record["summary_sha256"] == hashlib.sha256(text.encode()).hexdigest()
    assert (record["summary_bytes"], record["block_count"], record["redacted_block_count"]) == (
        len(text),
        2,
        0,
    )
    assert record["truncated"] is False and record["withheld_credential"] is False
    # The content-free call record is unchanged: no summary text in it.
    assert "first idea" not in main.read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_the_stored_summary_is_capped_on_a_character_boundary(tmp_path: Path) -> None:
    text = "Phở bò Hà Nội " * 20
    configured = settings(
        role_inference=table(planner={"thinking_display": "summarized"}),
        thinking_evidence={"enabled": True, "max_bytes_per_call": 25},
    )
    fake = FakeClient(message(blocks=[thinking(text), answer()]))
    transport, _, _ = client(tmp_path, configured=configured, fake=fake)
    await transport.complete(request(), dict)
    (stored,) = evidence_files(tmp_path, "claude-*.thinking.json")
    record = json.loads(stored.read_text(encoding="utf-8"))
    kept = record["summary_text"]
    assert text.startswith(kept) and 0 < len(kept.encode()) <= 25
    assert record["truncated"] is True and record["summary_bytes"] == len(text.encode())
    assert record["summary_sha256"] == hashlib.sha256(text.encode()).hexdigest()


@pytest.mark.asyncio
async def test_a_reply_without_a_summary_is_recorded_as_none(tmp_path: Path) -> None:
    fake = FakeClient(
        message(blocks=[SimpleNamespace(type="redacted_thinking", data="x"), answer()])
    )
    transport, _, _ = client(tmp_path, configured=summarized(), fake=fake)
    await transport.complete(request(), dict)
    (stored,) = evidence_files(tmp_path, "claude-*.thinking.json")
    record = json.loads(stored.read_text(encoding="utf-8"))
    assert (record["summary_text"], record["summary_bytes"]) == ("", 0)
    assert (record["block_count"], record["redacted_block_count"]) == (0, 1)


@pytest.mark.asyncio
async def test_a_summary_naming_the_credential_is_withheld(tmp_path: Path) -> None:
    fake = FakeClient(message(blocks=[thinking(f"the key is {DUMMY_KEY}"), answer()]))
    transport, _, _ = client(tmp_path, configured=summarized(), fake=fake)
    await transport.complete(request(), dict)
    (stored,) = evidence_files(tmp_path, "claude-*.thinking.json")
    record = json.loads(stored.read_text(encoding="utf-8"))
    assert record["summary_text"] == "" and record["withheld_credential"] is True
    assert record["truncated"] is False
    assert DUMMY_KEY not in stored.read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_a_rejected_answer_still_keeps_its_summary(tmp_path: Path) -> None:
    fake = FakeClient(message(blocks=[thinking("why"), answer("not JSON")]))
    transport, ledger, _ = client(tmp_path, configured=summarized(), fake=fake)
    with pytest.raises(PlannerProviderError):
        await transport.complete(request(), dict)
    (stored,) = evidence_files(tmp_path, "claude-*.thinking.json")
    record = json.loads(stored.read_text(encoding="utf-8"))
    assert record["response_sha256"] == hashlib.sha256(b"not JSON").hexdigest()
    assert record["summary_text"] == "why" and ledger.counts()["successful"] == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("stop", ["max_tokens", "refusal", "pause_turn"])
async def test_a_stop_that_is_not_an_answer_stores_no_summary_and_is_never_trusted(
    tmp_path: Path, stop: str
) -> None:
    fake = FakeClient(message(stop=stop, blocks=[thinking("half a thought")]))
    transport, ledger, _ = client(tmp_path, configured=summarized(), fake=fake)
    with pytest.raises(PlannerProviderError) as raised:
        await transport.complete(request(), dict)
    assert not raised.value.retry_safe
    if stop == "max_tokens":
        assert raised.value.escalation_failure_code is not None
        assert raised.value.escalation_failure_code.value == "output_truncated"
    assert evidence_files(tmp_path, "claude-*.thinking.json") == []
    assert len(evidence_files(tmp_path, "claude-*.json")) == 1  # the content-free call record
    assert ledger.counts()["successful"] == 1


@pytest.mark.asyncio
async def test_a_role_that_does_not_ask_for_a_summary_stores_none(tmp_path: Path) -> None:
    # The store is on and the planner row asks; the verification row says omitted.
    fake = FakeClient(message(blocks=[thinking("not wanted"), answer()]))
    transport, _, _ = client(tmp_path, configured=summarized(), fake=fake)
    await transport.complete(request(role="verification"), dict)
    assert evidence_files(tmp_path, "claude-*.thinking.json") == []
    assert len(evidence_files(tmp_path, "claude-*.json")) == 1


@pytest.mark.asyncio
async def test_the_committed_profile_stores_no_summary(tmp_path: Path) -> None:
    fake = FakeClient(message(blocks=[thinking("not wanted"), answer()]))
    transport, _, _ = client(tmp_path, fake=fake)
    await transport.complete(request(), dict)
    assert evidence_files(tmp_path, "claude-*.thinking.json") == []


@pytest.mark.asyncio
async def test_the_summary_text_never_reaches_a_log(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    fake = FakeClient(message(blocks=[thinking("private reasoning"), answer()]))
    transport, _, _ = client(tmp_path, configured=summarized(), fake=fake)
    await transport.complete(request(), dict)
    assert "private reasoning" not in caplog.text
    assert "private reasoning" not in repr(transport)


def test_summarized_thinking_without_the_store_is_refused() -> None:
    raw = profile()
    raw["role_inference"]["planner"]["thinking_display"] = "summarized"
    with pytest.raises(ValueError, match=r"thinking_evidence\.enabled must be on"):
        ClaudeSettings.model_validate(raw)


def test_the_store_without_a_summarized_row_is_refused() -> None:
    raw = profile()
    raw["thinking_evidence"]["enabled"] = True
    with pytest.raises(ValueError, match=r"thinking_evidence\.enabled must be on"):
        ClaudeSettings.model_validate(raw)
