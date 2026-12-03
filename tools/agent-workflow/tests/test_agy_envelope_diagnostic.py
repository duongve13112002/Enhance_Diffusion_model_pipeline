"""Offline hook receipts and probe evidence for the guarded envelope (decision 822)."""

from __future__ import annotations

import argparse
import io
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import agy_guard as worker
import pytest
from agy_stream_double import INSTALL
from hypothesis import given
from hypothesis import strategies as st

import agy_probe_run as probe

tc = worker.tc
guard = tc.review_guard()
WORKSPACE = str(Path.cwd() / "workspace")
POLICY = {"workspace": WORKSPACE}
REASON = "protected:envelope"


def envelope(event=guard.PRE, **overrides):
    return {
        "conversationId": "conversation",
        "cwd": WORKSPACE,
        "hookEventName": event,
        "stepIdx": 1,
        "toolCall": {"id": "call", "name": "read_file", "args": {}},
        **overrides,
    }


@pytest.mark.parametrize(
    ("payload", "code"),
    [
        ([], "input_type"),
        ({"newKey": True}, "unexpected_keys"),
        ({}, "missing_keys"),
        (envelope(hookEventName="other"), "event"),
        (envelope(conversationId=" "), "conversation_id"),
        (envelope(stepIdx=True), "step_index"),
        (envelope(toolCall=None), "tool_call_keys"),
        (envelope(toolCall={"id": "", "name": "read_file", "args": {}}), "tool_call_identity"),
        (envelope(toolCall={"id": "call", "name": "read_file", "args": []}), "tool_call_args"),
        (envelope(cwd="elsewhere"), "cwd"),
        (envelope(workspacePaths=[]), "workspace_paths"),
    ],
)
def test_first_failure_code(payload, code):
    assert guard.envelope_problem(payload, guard.PRE, POLICY) == code


@pytest.mark.parametrize("event", [guard.PRE, guard.POST])
def test_root_conversation_id(event):
    strict_keys = event == guard.PRE
    legacy = envelope(event)
    assert guard.envelope_problem(legacy, event, POLICY, strict_keys) is None
    for value in ("separate-root-conversation", ""):
        payload = envelope(event, rootConversationId=value)
        assert guard.envelope_problem(payload, event, POLICY, strict_keys) is None
        assert guard.envelope_fields(payload) == guard.envelope_fields(legacy)
    for value in (None, 1, True, [], {}):
        payload = envelope(event, rootConversationId=value)
        code = guard.envelope_problem(payload, event, POLICY, strict_keys)
        assert code == "root_conversation_id"
        diagnostic = guard.envelope_diagnostic(payload, code)
        assert guard.receipt_problem(pre_receipt(diagnostic), guard.PRE) is None
    if strict_keys:
        payload = envelope(event, rootConversationId="root", unexpectedSibling=True)
        assert guard.envelope_problem(payload, event, POLICY) == "unexpected_keys"


@pytest.mark.parametrize(
    "key",
    ["RootConversationId", "rootConversationID", "root_conversation_id", "rootConversationId "],
)
def test_strict_envelope_refuses_near_miss_root_keys(key):
    payload = envelope(rootConversationId="root", **{key: "near-miss"})
    assert guard.envelope_problem(payload, guard.PRE, POLICY) == "unexpected_keys", (
        "strict envelope admitted a near-miss root key"
    )
    payload["toolCall"][key] = payload.pop(key)
    assert guard.envelope_problem(payload, guard.PRE, POLICY) == "tool_call_keys"


def previous_envelope_allows(payload, event, strict_keys):
    """Decision surface of the previous hook, including its PostToolUse outer-key exception."""
    if not isinstance(payload, dict):
        return False
    if strict_keys and set(payload) - guard.HOOK_KEYS:
        return False
    if guard.HOOK_REQUIRED - set(payload) or payload["hookEventName"] != event:
        return False
    conversation = payload["conversationId"]
    if not isinstance(conversation, str) or not conversation.strip():
        return False
    if not guard.is_index(payload["stepIdx"]):
        return False
    call = payload["toolCall"]
    if not isinstance(call, dict) or set(call) != guard.CALL_KEYS:
        return False
    if not isinstance(call["id"], str) or not call["id"].strip():
        return False
    if not isinstance(call["name"], str) or not isinstance(call["args"], dict):
        return False
    if not guard.same_path(payload["cwd"], WORKSPACE):
        return False
    spaces = payload.get("workspacePaths", [WORKSPACE])
    return (
        isinstance(spaces, list)
        and bool(spaces)
        and all(guard.same_path(space, WORKSPACE) for space in spaces)
    )


SCALAR = st.none() | st.booleans() | st.integers() | st.text()
JSON = st.recursive(
    SCALAR, lambda children: st.lists(children) | st.dictionaries(st.text(), children), max_leaves=8
)
CALL = st.fixed_dictionaries(
    {},
    optional={
        "id": st.just("call") | JSON,
        "name": st.just("read_file") | JSON,
        "args": st.just({}) | JSON,
    },
)
FIELDS = st.fixed_dictionaries(
    {},
    optional={
        "conversationId": st.just("conversation") | JSON,
        "cwd": st.just(WORKSPACE) | JSON,
        "hookEventName": st.sampled_from([guard.PRE, guard.POST]) | JSON,
        "stepIdx": st.just(1) | JSON,
        "toolCall": st.just(envelope()["toolCall"]) | CALL | JSON,
        "workspacePaths": st.just([WORKSPACE]) | JSON,
        "extra": JSON,
    },
)


@given(st.sampled_from([guard.PRE, guard.POST]), st.booleans(), FIELDS, st.booleans())
def test_diagnostic_preserves_envelope_admission(event, strict_keys, fields, complete):
    payload = envelope(event, **fields) if complete else fields
    problem = guard.envelope_problem(payload, event, POLICY, strict_keys)
    assert (problem is None) is previous_envelope_allows(payload, event, strict_keys)
    if problem is not None:
        assert (
            guard.receipt_problem(
                pre_receipt(guard.envelope_diagnostic(payload, problem)), guard.PRE
            )
            is None
        )


def pre_receipt(diagnostic, **overrides):
    return {
        "schema": guard.RECEIPT_SCHEMA,
        "event": guard.PRE,
        "install_id": INSTALL,
        **guard.envelope_fields(envelope()),
        "decision": "deny",
        "reason": REASON,
        "diagnostic": diagnostic,
        **overrides,
    }


def test_inventory_bounds_and_canonical_order():
    longest = "a" * 64
    keys = [longest, *(str(index) for index in range(31))]
    diagnostic = guard.envelope_diagnostic(dict.fromkeys(reversed(keys)), "unexpected_keys")
    assert diagnostic == {
        "code": "unexpected_keys",
        "hook_keys": sorted(keys),
        "tool_call_keys": None,
    }
    assert guard.receipt_problem(pre_receipt(diagnostic), guard.PRE) is None
    overflow = dict.fromkeys([*keys, "overflow"])
    assert guard.envelope_diagnostic(overflow, "unexpected_keys")["hook_keys"] is None
    for name in ("a" * 65, "", "has space", "a/b", "a\n", "a\u202e", "é", "a.b"):
        payload = {"toolCall": {name: "VALUE"}}
        assert guard.envelope_diagnostic(payload, "missing_keys")["tool_call_keys"] is None
    assert guard.envelope_diagnostic({}, "missing_keys")["hook_keys"] == []
    assert guard.envelope_diagnostic({"toolCall": {}}, "missing_keys")["tool_call_keys"] == []


@pytest.mark.parametrize(
    "changes",
    [
        {"code": "arbitrary"},
        {"code": []},
        {"hook_keys": ["A", "A"]},
        {"hook_keys": ["Z", "A"]},
        {"hook_keys": "ABC"},
        {"hook_keys": [True]},
        {"hook_keys": ["X" * 65]},
        {"hook_keys": [str(k) for k in range(33)]},
        {"tool_call_keys": ["A.B"]},
        {"extra": "value"},
    ],
)
def test_validator_refuses_malformed_shape(changes):
    diagnostic = {"code": "missing_keys", "hook_keys": [], "tool_call_keys": None} | changes
    assert guard.receipt_problem(pre_receipt(diagnostic), guard.PRE)


def test_envelope_diagnostic_is_reserved_to_current_denials():
    shape = {"code": "missing_keys", "hook_keys": [], "tool_call_keys": None}
    assert guard.receipt_problem(pre_receipt(shape, decision="allow"), guard.PRE)
    assert guard.receipt_problem(pre_receipt(shape, reason="protected:hook_error"), guard.PRE)
    missing = pre_receipt(shape)
    del missing["diagnostic"]
    assert guard.receipt_problem(missing, guard.PRE)
    for revision in ("agy-guard-receipt/2", "agy-guard-receipt/3"):
        previous = missing | {"schema": revision}
        assert guard.receipt_problem(previous, guard.PRE)
        assert guard.read_historical_receipt(previous, guard.PRE).body == previous
        with pytest.raises(guard.GuardError):
            guard.read_historical_receipt(previous | {"diagnostic": shape}, guard.PRE)


def test_both_hook_writers_and_protected_stop(monkeypatch, tmp_path):
    path = tmp_path / f"{INSTALL}.json"
    receipts = worker.receipts_dir(path)
    receipts.mkdir()
    ax = {
        "config": {"runtime": {"hooks": {"max_input_bytes": 4096, "max_depth": 16}}},
        "cwd": WORKSPACE,
    }
    monkeypatch.setattr(worker, "load_policy", lambda _: (path, {"launch": INSTALL}, ax))
    monkeypatch.setattr(guard, "load_policy", lambda _: POLICY | {"receipts": str(receipts)})
    monkeypatch.setattr(guard, "load_install", lambda _: {"install_id": INSTALL})
    payload = envelope(newKey="PRIVATE_VALUE", lastUserInput="PRIVATE_PROMPT")
    data = json.dumps(payload).encode()
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(buffer=io.BytesIO(data)))
    worker_reply, code = worker.run_pre(argparse.Namespace(deny_exit=9))
    assert (worker_reply, code) == ({"decision": "deny", "reason": "agy-guard: envelope"}, 9)
    watcher = tc.ProtectedWatcher(receipts, 0, 0)
    assert watcher.poll() == "protected denial envelope"
    assert guard.run_pre(path, data)["decision"] == "deny"
    post_data = json.dumps(envelope(hookEventName="PRIVATE_EVENT")).encode()
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(buffer=io.BytesIO(post_data)))
    worker.run_post(argparse.Namespace())
    guard.run_post(path, post_data)
    records, errors = guard.load_receipts(receipts)
    assert errors == []
    pre, post = ([r for r in records if r["event"] == event] for event in (guard.PRE, guard.POST))
    assert len(pre) == len(post) == 2
    diagnostic = {
        "code": "unexpected_keys",
        "hook_keys": sorted(payload),
        "tool_call_keys": ["args", "id", "name"],
    }
    assert all(r["reason"] == REASON and r["diagnostic"] == diagnostic for r in pre)
    assert all(r["check"] == "not verified: envelope:event" for r in post)
    assert "PRIVATE_" not in json.dumps(records)
    run = SimpleNamespace(receipts_dir=receipts, watcher_deny_sha256=watcher.protected_stop_sha256)
    obs = SimpleNamespace(records=records)
    assert probe.envelope_stop_diagnostic(run, obs) == diagnostic
    run.receipts_dir = tmp_path / "other.receipts"
    assert probe.envelope_stop_diagnostic(run, obs) is None
    run.receipts_dir = receipts
    run.watcher_deny_sha256 = "f" * 64
    assert probe.envelope_stop_diagnostic(run, obs) is None


def test_review_denial_reason_excludes_input_strings(monkeypatch, tmp_path):
    monkeypatch.setattr(
        guard,
        "load_policy",
        lambda _: POLICY | {"receipts": str(tmp_path), "allow_tools": ["read_file"]},
    )
    monkeypatch.setattr(guard, "load_install", lambda _: {"install_id": INSTALL})
    for call in (
        {"id": "call", "name": "PRIVATE_TOOL", "args": {}},
        {"id": "call", "name": "read_file", "args": {"Path": "file", "PRIVATE_ARG": "value"}},
    ):
        assert guard.run_pre(tmp_path, json.dumps(envelope(toolCall=call)))["decision"] == "deny"
    records, errors = guard.load_receipts(tmp_path)
    assert errors == []
    assert all("PRIVATE_" not in r["reason"] for r in records)
