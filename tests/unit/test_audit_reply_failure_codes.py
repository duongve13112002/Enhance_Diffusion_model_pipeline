"""A cloud audit names why a provider reply was refused (decision 555; R-261, R-236).

Labelled doubles only (see ``audit_provider_rig``). Claude and Gemini each have closed causes for a
reply the adapter refuses before any validator sees it: a truncated or unexpected stop, bad
content parts, a bad text block, a credential in the reply and an unreadable HTTP 200. Each ends the
audit as ``audit_reply_<cause>`` (never the catch-all ``audit_provider_failure``), with no receipt,
no kept reply text and exactly one billed call. An identity mismatch keeps its own code.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from image_correction.audit_provider_clients import _REPLY_FAILURE_CAUSES, _reply_failure_code
from image_correction.audit_service import AuditExecutionError
from image_correction.claude_client import ClaudeHttp200Error
from image_correction.concept_selection_schema import REPLY_PROVIDER_CODES
from tests.unit.audit_provider_rig import (
    audit_ledger_row_count,
    cloud_audit,
    cloud_invocation,
)
from tests.unit.claude_fixtures import DUMMY_KEY as CLAUDE_KEY
from tests.unit.claude_fixtures import message
from tests.unit.test_gemini_vlm_provider import response

GEMINI_KEY_SHAPE = "AIza" + "DummyKeyForTestsOnly0123456789_abcdefg"
TEXT = json.dumps({"r0": "x"})


def claude_cases() -> list[tuple[str, Any]]:
    return [
        ("truncated", message(TEXT, stop="max_tokens")),
        ("stop_reason_unexpected", message(TEXT, stop="pause_turn")),
        ("content_blocks_invalid", message(blocks=[SimpleNamespace(type="tool_use")])),
        ("text_block_invalid", message("   ")),
        ("credential_in_reply", message(json.dumps({"r0": CLAUDE_KEY}))),
        ("http200_unreadable", ClaudeHttp200Error()),
    ]


def gemini_cases() -> list[tuple[str, Any]]:
    return [
        ("truncated", response(TEXT, finish="MAX_TOKENS")),
        ("stop_reason_unexpected", response(TEXT, finish="OTHER")),
        ("content_blocks_invalid", response(None, candidates=[])),
        (
            "content_blocks_invalid",
            response(parts=[SimpleNamespace(text=TEXT), SimpleNamespace(text=TEXT)]),
        ),
        ("text_block_invalid", response("   ")),
        ("credential_in_reply", response(json.dumps({"r0": GEMINI_KEY_SHAPE}))),
    ]


def run_claude(root: Path, reply: Any) -> tuple[AuditExecutionError, Any]:
    invoked = cloud_invocation(root)
    audit = cloud_audit("claude", root, [TEXT], "observation_first_v1", invoked)

    async def create(**kwargs: Any) -> Any:
        audit.fake.calls.append(kwargs)
        if isinstance(reply, Exception):
            raise reply
        return reply

    audit.fake.create = create
    with pytest.raises(AuditExecutionError) as refused:
        audit.service.audit(invoked)
    return refused.value, audit


def run_gemini(root: Path, reply: Any) -> tuple[AuditExecutionError, Any]:
    invoked = cloud_invocation(root)
    audit = cloud_audit("gemini", root, [TEXT], "observation_first_v1", invoked)
    assert audit.rig is not None
    audit.rig.behaviour.fn = lambda _kwargs: reply
    with pytest.raises(AuditExecutionError) as refused:
        audit.service.audit(invoked)
    return refused.value, audit


@pytest.mark.parametrize(("cause", "reply"), claude_cases(), ids=[c for c, _ in claude_cases()])
def test_a_refused_claude_reply_names_its_cause(cause: str, reply: Any, tmp_path: Path) -> None:
    refused, audit = run_claude(tmp_path, reply)

    assert refused.code == f"audit_reply_{cause}"
    # One billed call, no repair and no second route; the reply text is never kept.
    assert len(audit.sdk_calls()) == 1 and audit_ledger_row_count(audit) == 1
    assert CLAUDE_KEY not in refused.code


@pytest.mark.parametrize(
    ("cause", "reply"),
    gemini_cases(),
    ids=[f"{cause}-{number}" for number, (cause, _) in enumerate(gemini_cases())],
)
def test_a_refused_gemini_reply_names_its_cause(cause: str, reply: Any, tmp_path: Path) -> None:
    refused, audit = run_gemini(tmp_path, reply)

    assert refused.code == f"audit_reply_{cause}"
    assert len(audit.sdk_calls()) == 1 and audit_ledger_row_count(audit) == 1


def test_the_audit_reply_codes_are_the_closed_provider_set_without_the_identity_code() -> None:
    assert set(REPLY_PROVIDER_CODES) - {"model_mismatch"} == _REPLY_FAILURE_CAUSES
    for cause in REPLY_PROVIDER_CODES:
        expected = None if cause == "model_mismatch" else f"audit_reply_{cause}"
        assert _reply_failure_code(cause) == expected
    # Anything outside the set (a parser code, no code, a forged one) is not named.
    for other in (None, "", "response_unclassified", "not_json", "audit_reply_truncated"):
        assert _reply_failure_code(other) is None


def test_a_model_that_is_not_the_configured_one_keeps_its_own_code(tmp_path: Path) -> None:
    refused, _ = run_claude(tmp_path, message(TEXT, model="claude-another-model"))

    assert refused.code == "model_mismatch"
