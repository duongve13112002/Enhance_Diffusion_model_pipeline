"""CPU contract tests; every Codex event/binary here is a labelled double."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import subprocess
import sys
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import codex_guard as guard
import pytest
from conftest import make_link
from hypothesis import given
from hypothesis import strategies as st
from nested_agent_cases import MARKER, catalogue, fix_catalogue
from test_cli_worker_codex import THREAD_A, TOOLS, World, cb, cw, worker_dict


@pytest.fixture
def world(tmp_path: Path, copied_hook_imports: None, monkeypatch: pytest.MonkeyPatch) -> World:
    return World(tmp_path, monkeypatch)


host = cb.hook_module()

MODEL_REQUEST_BYTES = base64.b64decode(
    b"".join(
        (
            Path(__file__).with_name("fixtures")
            / "model-request.command.input.schema.rust-v0.171.0.json.b64"
        )
        .read_bytes()
        .split()
    ),
    validate=True,
)
MODEL_REQUEST_SCHEMA = json.loads(MODEL_REQUEST_BYTES)
MODEL_REQUEST_DEFS = MODEL_REQUEST_SCHEMA["definitions"]
POST_MODEL_SCHEMA = next(
    branch
    for branch in MODEL_REQUEST_SCHEMA["oneOf"]
    if "PostModelRequest" in branch["properties"]["hook_event_name"]["enum"]
)
POST_MODEL_REQUIRED = set(MODEL_REQUEST_SCHEMA["required"]) | set(POST_MODEL_SCHEMA["required"])
MODEL_REQUEST_KINDS = MODEL_REQUEST_DEFS["SamplingKind"]["enum"]
MODEL_REQUEST_STATUSES = MODEL_REQUEST_DEFS["ModelRequestStatus"]["enum"]
RESPONSE_ID_DEFINITION = POST_MODEL_SCHEMA["properties"]["response_id"]["allOf"][0]["$ref"]
RESPONSE_ID_TYPES = MODEL_REQUEST_DEFS[RESPONSE_ID_DEFINITION.rsplit("/", 1)[-1]]["type"]
MODEL_REQUEST_FIELDS_ADDED_IN_0171 = {
    "attempt_number",
    "kind",
    "request_id",
    "thread_id",
    "response_id",
}
Admission = tuple[dict[str, Any], Path, dict[str, Any]]


def read_cases() -> dict[tuple[str, bool], tuple[str, ...]]:
    """What the adapter reads, by (event, image tool call); every other field is ignored."""
    base = ("session_id", "cwd", "hook_event_name")
    return {
        key: (*base, *fields)
        for key, fields in (
            (("PreToolUse", False), ("tool_name", "tool_input")),
            (("PreToolUse", True), ("tool_name", "tool_input", "turn_id", "tool_use_id")),
            (("PostToolUse", False), ("tool_name",)),
            (("PostToolUse", True), ("tool_name", "turn_id", "tool_use_id", "tool_response")),
            (("Stop", False), ("turn_id", "stop_hook_active")),
            (
                ("PostModelRequest", False),
                ("turn_id", "thread_id", "kind", "status", "token_usage"),
            ),
        )
    }


def unread() -> dict[str, object]:
    """New, unread and wrong-looking fields that a later Codex release might send."""
    return {
        "future_field": {"nested": [True]},
        "permission_mode": 7,
        "sandbox_override": "danger-full-access",
        "workspace_roots": ["/elsewhere"],
        "command": "cat .secrets/key",
    }


def model_request(worker: dict[str, Any], **overrides: object) -> dict[str, Any]:
    model_event = {
        "hook_event_name": "PostModelRequest",
        "session_id": THREAD_A,
        "thread_id": THREAD_A,
        "request_id": "provider-request",
        "attempt_number": 1,
        "kind": "sampling",
        "turn_id": "turn-1",
        "transcript_path": str(Path(worker["cwd"]) / "synthetic-transcript.jsonl"),
        "cwd": worker["cwd"],
        "model": "test-model",
        "status": "completed",
        "error": None,
        "response_id": "synthetic-response",
        "token_usage": dict.fromkeys(MODEL_REQUEST_DEFS["TokenUsage"]["required"], 301),
    }
    return {**model_event, **overrides}


def test_model_request_schema_is_pinned() -> None:
    assert hashlib.sha256(MODEL_REQUEST_BYTES).hexdigest() == (
        "5182c45dad9a6f6ece6ded590052323ccd80aaa9ae3649e04a107936fc7a13b0"
    )


@pytest.mark.parametrize("status", MODEL_REQUEST_STATUSES)
@pytest.mark.parametrize("request_kind", MODEL_REQUEST_KINDS)
@pytest.mark.parametrize(
    "response_id",
    [{"null": None, "string": "synthetic-response"}[typ] for typ in RESPONSE_ID_TYPES],
)
def test_model_request_schema_matrix(
    admitted: Admission, status: str, request_kind: str, response_id: str | None
) -> None:
    worker, policy, body = admitted
    payload = model_request(worker, status=status, kind=request_kind, response_id=response_id)
    if status != "completed":
        payload.update(token_usage=None, error="Synthetic error: lỗi ✓")
    assert set(payload) == POST_MODEL_REQUIRED
    assert invoke(admitted, payload, "PostModelRequest") == {}
    receipt = policy.parent / (body["launch_id"] + ".jsonl")
    if request_kind != "sampling":
        assert not receipt.exists()
        return
    row = json.loads(receipt.read_text(encoding="utf-8"))
    assert row["type"] == "context" and row["kind"] == "sampling" and row["thread_id"] == THREAD_A
    expect = 301 if status == "completed" else None
    assert host.read_receipts(worker, policy, THREAD_A) == (expect, [])


@given(st.sampled_from(sorted(POST_MODEL_REQUIRED)), st.booleans())
def test_model_request_requires_only_the_fields_it_reads(field: str, add: bool) -> None:
    cwd = str(TOOLS)
    payload = model_request({"cwd": cwd})
    if add:
        payload["unexpected_" + field] = payload[field]
    else:
        del payload[field]
    policy = {"cwd": cwd, "thread_id": THREAD_A}
    if not add and field in read_cases()["PostModelRequest", False]:
        with pytest.raises(ValueError, match="lacks a field"):
            guard.identity(payload, policy, "PostModelRequest")
    else:
        guard.identity(payload, policy, "PostModelRequest")


def test_model_request_0169_shape_refused(admitted: Admission) -> None:
    payload = model_request(admitted[0])
    for key in MODEL_REQUEST_FIELDS_ADDED_IN_0171:
        del payload[key]
    with pytest.raises(ValueError, match="lacks a field"):
        invoke(admitted, payload, "PostModelRequest")


@pytest.mark.parametrize(
    "overrides",
    [
        {"attempt_number": True},
        {"error": {}},
        {"response_id": 42},
        {"transcript_path": None},
        {"request_id": "bad\x00id"},
        {"model": None},
    ],
)
def test_model_request_unread_values_are_ignored(
    admitted: Admission, overrides: dict[str, object]
) -> None:
    assert invoke(admitted, model_request(admitted[0], **overrides), "PostModelRequest") == {}


@pytest.mark.parametrize(
    "overrides",
    [
        {"kind": "sample"},
        {"kind": ""},
        {"status": "unknown"},
        {"status": None},
        {"thread_id": ""},
        {"thread_id": None},
        {"agent_id": None},
        {"agent_type": False},
    ],
)
def test_model_request_strict_values(admitted: Admission, overrides: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        invoke(admitted, model_request(admitted[0], **overrides), "PostModelRequest")


@pytest.mark.parametrize("usage", [{"input_tokens": True}, {"input_tokens": -1}, {}, "301", 0])
def test_model_request_usage_refuses_a_bad_recorded_count(
    admitted: Admission, usage: object
) -> None:
    with pytest.raises(ValueError, match="token count"):
        invoke(admitted, model_request(admitted[0], token_usage=usage), "PostModelRequest")


def test_model_request_unread_counters_are_ignored(admitted: Admission) -> None:
    usage = {"input_tokens": 5, "output_tokens": "many", "new_counter": None}
    payload = model_request(admitted[0], token_usage=usage)
    assert invoke(admitted, payload, "PostModelRequest") == {}
    assert host.read_receipts(admitted[0], admitted[1], THREAD_A) == (5, [])


@pytest.mark.parametrize(
    "ids",
    [
        {"thread_id": "another-thread"},
        {"session_id": "another-session"},
        {"thread_id": "another-thread", "session_id": "another-thread"},
    ],
)
def test_model_request_known_thread_binding(admitted: Admission, ids: dict[str, str]) -> None:
    with pytest.raises(ValueError, match=r"thread|session"):
        invoke(admitted, model_request(admitted[0], **ids), "PostModelRequest")


@pytest.mark.parametrize(
    "ids", [{"thread_id": "foreign-thread"}, {"session_id": "issuer", "thread_id": "foreign"}]
)
def test_review_fresh_model_request_requires_equal_thread_and_session(
    admitted: Admission, ids: dict[str, str]
) -> None:
    worker, policy, body = admitted
    policy.write_text(json.dumps({**body, "thread_id": None}), encoding="utf-8")
    with pytest.raises(ValueError, match="thread"):
        invoke(admitted, model_request(worker, **ids), "PostModelRequest")
    assert not (policy.parent / (body["launch_id"] + ".jsonl")).exists()


@pytest.mark.parametrize("kind", ["PreToolUse", "PostToolUse", "PostModelRequest", "Stop"])
@pytest.mark.parametrize("field", ["agent_id", "agent_type"])
@pytest.mark.parametrize("value", ["", None, False, 0, [], {}, "subagent"])
def test_review_guard_refuses_any_subagent_marker(kind: str, field: str, value: object) -> None:
    worker = {"cwd": str(TOOLS)}
    payload = model_request(worker) if kind == "PostModelRequest" else event(worker)
    payload["hook_event_name"] = kind
    if kind == "PostToolUse":
        payload["tool_response"] = "synthetic output"
    if kind == "Stop":
        for key in ("tool_name", "tool_input", "tool_use_id"):
            del payload[key]
        payload.update(stop_hook_active=False, last_assistant_message=None)
    policy = {"cwd": worker["cwd"], "thread_id": THREAD_A}
    guard.identity(payload, policy, kind)
    with pytest.raises(ValueError):
        guard.identity({**payload, field: value}, policy, kind)


@pytest.mark.parametrize(
    "changes",
    [
        {"kind": "foreground_compaction"},
        {"type": "compaction"},
        {"thread_id": "foreign-thread"},
        {"agent_id": ""},
        {"agent_type": None},
    ],
)
def test_review_reader_refuses_invalid_context_record(
    admitted: Admission, changes: dict[str, object]
) -> None:
    worker, policy, body = admitted
    receipt = policy.parent / (body["launch_id"] + ".jsonl")
    receipt.write_text(
        json.dumps(
            {
                "type": "context",
                "kind": "sampling",
                "thread_id": THREAD_A,
                "session_id": THREAD_A,
                "turn_id": "fixture-turn",
                "input_tokens": 10,
                **changes,
            }
        )
        + "\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError):
        host.read_receipts(worker, policy, THREAD_A)


def test_review_shell_policy_denial_does_not_echo_exception_text(
    admitted: Admission, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def damaged_check(*args: object) -> None:
        raise ValueError("owned test marker")

    monkeypatch.setattr(guard, "check_tool", damaged_check)
    code, reply = main_reply(admitted, event(admitted[0]), "PreToolUse", capsys)
    assert code == 0 and reply["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert (
        reply["hookSpecificOutput"]["permissionDecisionReason"]
        == "tool input refused by host policy"
    )


@pytest.mark.parametrize("overrides", [{"status": "unknown"}, {"thread_id": None}])
def test_review_observer_failure_reason_is_a_fixed_literal(
    admitted: Admission, capsys: pytest.CaptureFixture[str], overrides: dict[str, object]
) -> None:
    worker, policy, body = admitted
    code, reply = main_reply(
        admitted, model_request(worker, **overrides), "PostModelRequest", capsys
    )
    reason = "host guard refused unexpected/invalid state"
    assert code == 1 and reply["systemMessage"] == reason
    receipt = policy.parent / (body["launch_id"] + ".jsonl")
    assert json.loads(receipt.read_text(encoding="utf-8"))["reason"] == reason


def test_model_request_compaction_never_replaces_sampling_context(admitted: Admission) -> None:
    worker, policy, _body = admitted
    for request_kind, count in zip(MODEL_REQUEST_KINDS, (301, 99999, 88888), strict=True):
        payload = model_request(
            worker, kind=request_kind, attempt_number=count, request_id=f"request-{count}"
        )
        payload["token_usage"]["input_tokens"] = count
        invoke(admitted, payload, "PostModelRequest")
    assert host.read_receipts(worker, policy, THREAD_A) == (301, [])


@pytest.mark.parametrize("bad_utf8", [False, True])
def test_model_request_invalid_input_leaves_only_failure_receipt(
    admitted: Admission, capsys: pytest.CaptureFixture[str], bad_utf8: bool
) -> None:
    worker, policy, body = admitted
    bad = b"\xff" if bad_utf8 else model_request(worker, kind="sample")
    code, reply = main_reply(admitted, bad, "PostModelRequest", capsys)
    assert code == 1 and "systemMessage" in reply
    receipt = policy.parent / (body["launch_id"] + ".jsonl")
    row = json.loads(receipt.read_text(encoding="utf-8"))
    assert row["type"] == "hook_failure" and row["event"] == "PostModelRequest"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows path spelling")
def test_model_request_windows_cwd_spelling(admitted: Admission) -> None:
    worker, _policy, _body = admitted
    path = Path(worker["cwd"]).as_posix()
    payload = model_request(worker, cwd=path[0].lower() + path[1:])
    assert invoke(admitted, payload, "PostModelRequest") == {}


def event(worker: dict, name: str = "apply_patch", args: object = None) -> dict:
    return {
        "session_id": THREAD_A,
        "turn_id": "turn-1",
        "transcript_path": None,
        "cwd": worker["cwd"],
        "model": "test-model",
        "hook_event_name": "PreToolUse",
        "permission_mode": "default",
        "tool_name": name,
        "tool_use_id": "call_1",
        "tool_input": {"command": "*** Begin Patch\n*** Add File: safe.txt\n+ok\n*** End Patch\n"}
        if args is None
        else args,
    }


@pytest.fixture
def admitted(world: World, monkeypatch: pytest.MonkeyPatch) -> Admission:
    worker = worker_dict(world)
    path = host.prepare(worker)
    body = json.loads(path.read_text(encoding="utf-8"))
    monkeypatch.setattr(
        guard, "__file__", str(world.root / "tools/agent-workflow/hooks/codex_guard.py")
    )
    return worker, path, body


def invoke(admitted: tuple, payload: object, kind: str = "PreToolUse") -> dict:
    _worker, path, body = admitted
    data = payload if isinstance(payload, bytes) else json.dumps(payload).encode("utf-8")
    return guard.run(
        ["--policy", str(path), "--digest", body["digest"], "--event", kind], io.BytesIO(data)
    )


def test_features_and_trust_on_every_exec_resume(world: World, tmp_path: Path) -> None:
    world.write_config(lambda cfg: cfg["runtime"].update(disabled_features=["memories", "apps"]))
    worker = worker_dict(world)
    for resume in (False, True):
        argv = cb.build_command(worker, resume, tmp_path / "result")
        overrides = [argv[i + 1] for i, x in enumerate(argv) if x == "-c"]
        assert "features.apps=false" in overrides and "features.memories=false" in overrides
        assert "features.computer_use=false" not in overrides
        assert "features.hooks=true" in overrides
        table = next(x[6:] for x in overrides if x.startswith("hooks="))
        assert "trusted_hash" in table and "--digest" in table
        assert str(world.cwd) not in table
        assert cb.check_argv(argv[3:], "resume" if resume else "exec", hooks_table=table)


@pytest.mark.parametrize(
    "value",
    [
        None,
        [],
        ["memories"],
        ["apps", "apps"],
        ["apps", "image_generation"],
        ["apps", "new"],
        ["Apps"],
        [True],
    ],
)
def test_feature_refusals(world: World, value: object) -> None:
    world.write_config(lambda cfg: cfg["runtime"].update(disabled_features=value))
    with pytest.raises(SystemExit):
        cb.load_codex_config(world.config)


@pytest.mark.parametrize(
    "override",
    [
        "features.apps=true",
        "features.hooks=false",
        "features.image_generation=false",
        "features.multi_agent=true",
        "hooks={}",
        "features.unknown=false",
    ],
)
def test_override_grammar_is_closed(override: str) -> None:
    with pytest.raises(SystemExit):
        cb.check_override(override)


def test_independent_hash_vector_and_platform_source() -> None:
    table = host.hook_table('"python path" -B -I guard', 13, True)
    for event_name, key in host.EVENTS.items():
        handler = table[event_name][0]["hooks"][0]
        raw = json.dumps(
            {"event_name": key, "hooks": [handler]},
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
        assert (
            table["state"][f"C:\\<session-flags>\\config.toml:{key}:0:0"]["trusted_hash"]
            == "sha256:" + hashlib.sha256(raw).hexdigest()
        )
        assert handler["async"] is False and handler["timeout"] == 13
    assert all(
        k.startswith("/<session-flags>/") for k in host.hook_table("guard", 7, False)["state"]
    )


@pytest.mark.parametrize("bad", ["x&echo BAD", "%PATH%", "!x!", 'a"b', "a\nb", "a|b", "a^b", "a>b"])
def test_command_quote_refuses_expansion_and_operators(bad: str) -> None:
    with pytest.raises(ValueError):
        host.command_line(["python", bad], True)


def test_command_quote_spaces_and_posix_literals() -> None:
    # A quoted command never ran on 0.167.0 (measured), so a space path is refused.
    with pytest.raises(ValueError, match="whitespace"):
        host.command_line(["C:/Program Files/python.exe", "-B", "guard"], True)
    command = host.command_line(["C:/py/python.exe", "-B", "guard"], True)
    assert command == "C:/py/python.exe -B guard"
    assert host.command_line(["/python space", "-B", "guard"], False) == "'/python space' -B guard"


def test_root_changes_rehash_worker_copy_changes_do_not(world: World, tmp_path: Path) -> None:
    worker = worker_dict(world)
    first = cb.build_command(worker, False, tmp_path / "result")
    copy_path = world.cwd / "tools/agent-workflow/hooks/codex_guard.py"
    copy_path.parent.mkdir(parents=True)
    copy_path.write_text("raise RuntimeError('worker edit')", encoding="utf-8")
    assert first == cb.build_command(worker, False, tmp_path / "result")
    root_path = world.root / "tools/agent-workflow/hooks/codex_guard.py"
    with root_path.open("a", encoding="utf-8") as stream:
        stream.write("\n# root edit\n")
    assert first != cb.build_command(worker, False, tmp_path / "result")


def test_worktree_tooling_copy_is_writable_but_root_copy_stays_protected(admitted: tuple) -> None:
    worker = admitted[0]
    for path in (
        "tools/agent-workflow/hooks/codex_guard.py",
        "tools/agent-workflow/guard_config.json",
    ):
        patch = f"*** Begin Patch\n*** Add File: {path}\n+ok\n*** End Patch"
        invoke(admitted, event(worker, args={"command": patch}))
    root = Path(admitted[2]["root"])
    cwd = Path(worker["cwd"])
    with pytest.raises(ValueError, match="host hook path is protected"):
        guard.target("tools/agent-workflow/hooks/codex_guard.py", root, root)
    with pytest.raises(ValueError):
        guard.target(str(root / "tools/agent-workflow/guard_config.json"), cwd, root)


def test_stale_hash_and_missing_stored_hook_table_refuse(admitted: tuple) -> None:
    worker, _path, body = admitted
    root_path = Path(body["root"]) / "tools/agent-workflow/guard_config.json"
    with root_path.open("a", encoding="utf-8") as stream:
        stream.write(" ")
    with pytest.raises(ValueError, match="changed"):
        invoke(admitted, event(worker))
    del worker["codex"]["hook_table"]
    with pytest.raises(SystemExit, match="retire and restart"):
        cb.require_worker(worker)


@pytest.mark.parametrize(
    "key,value",
    [("policy_dir", "wt/state"), ("guard_config", "wt/guard.json"), ("policy_dir", "../outside")],
)
def test_writable_or_outside_host_config_refused(world: World, key: str, value: str) -> None:
    world.write_config(lambda cfg: cfg["runtime"]["hooks"].update({key: value}))
    with pytest.raises(SystemExit):
        worker_dict(world)


@given(st.text(max_size=60))
def test_exact_name_property(name: str) -> None:
    if name in host.TOOLS:
        assert host.names([name], host.TOOLS, "tools") == [name]
    else:
        with pytest.raises(ValueError):
            host.names([name], host.TOOLS, "tools")


@pytest.mark.parametrize(
    "name",
    [
        "bash",
        "Bash ",
        "apply_patch\u200b",
        "spawn_agent",
        "collaboration.spawn_agent",
        "mcp__codex_apps__gmail",
        "image_gen.imagegen",
        "functions.exec",
    ],
)
def test_unknown_tool_variants_deny_without_side_effect(admitted: tuple, name: str) -> None:
    worker, _path, body = admitted
    before = list(Path(body["cwd"]).iterdir())
    with pytest.raises(ValueError, match="allowlist"):
        invoke(admitted, event(worker, name, {"prompt": "square"}))
    assert list(Path(body["cwd"]).iterdir()) == before


@pytest.mark.parametrize(
    "payload",
    [b"", b"{", b"\xff", b"{}{}", b'{"x":1,"x":2}', b'{"x":NaN}', b"[" * 2000, b"true", b"null"],
)
def test_malformed_stdin_exits_zero_with_typed_deny(
    admitted: tuple, payload: bytes, capsys: pytest.CaptureFixture
) -> None:
    _worker, path, body = admitted
    assert (
        guard.main(
            ["--policy", str(path), "--digest", body["digest"], "--event", "PreToolUse"],
            io.BytesIO(payload),
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_oversized_stdin_and_unexpected_check_exception_deny(
    admitted: tuple, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    worker, path, body = admitted
    body["options"]["max_input_bytes"] = 1
    path.write_text(json.dumps(body), encoding="utf-8")
    with pytest.raises(ValueError, match="byte limit"):
        invoke(admitted, event(worker))
    body["options"]["max_input_bytes"] = 10000
    path.write_text(json.dumps(body), encoding="utf-8")
    import tool_guard

    def crash(_ctx: object) -> list[str]:
        raise RuntimeError("unexpected")

    monkeypatch.setattr(tool_guard, "checks", lambda ctx: [("read_router", crash, None)])
    assert (
        guard.main(
            ["--policy", str(path), "--digest", body["digest"], "--event", "PreToolUse"],
            io.BytesIO(json.dumps(event(worker, "Bash", {"command": "echo safe"})).encode()),
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["hookSpecificOutput"]["permissionDecision"] == "deny"


@pytest.mark.parametrize("command,launch,mentions", catalogue() + fix_catalogue())
def test_d772_codex_catalogue(
    monkeypatch: pytest.MonkeyPatch, command: str, launch: bool, mentions: bool
) -> None:
    import process_guard
    import tool_guard

    # Isolate the nested gate from later classifiers. No shell command is executed.
    monkeypatch.setattr(process_guard, "_classify", lambda *_args: None)
    monkeypatch.setattr(tool_guard, "checks", lambda _ctx: [])
    root = Path(guard.__file__).resolve().parents[3]
    workflow = root / "tools" / "agent-workflow"
    profile = json.loads((workflow / "codex_profiles.json").read_text("utf-8"))
    profile["runtime"]["nested_agent_programs"].append(MARKER)
    bindings = ("nested_agent_programs", "match_scope", "nested_agent_exemptions")
    policy = {
        "root": str(root),
        "allowed_tools": ["Bash"],
        "options": {"guard_config": "tools/agent-workflow/guard_config.json"},
        "nested_agent": {k: profile["runtime"].get(k) for k in bindings},
    }
    payload = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(root)}
    if launch:
        with pytest.raises(guard.AdmissionRefusalError):
            guard.admit(payload, policy)
    else:
        assert guard.admit(payload, policy) == {}


def test_d772_codex_follows_bound_profile_and_allows_git_diff_dispatcher(
    admitted: Admission,
) -> None:
    worker, _path, body = admitted
    payload = event(worker, "Bash", {"command": "git diff -- tools/agent-workflow/cli_worker.py"})
    assert guard.admit(payload, body) == {}
    payload["tool_input"]["command"] = "python tools/agent-workflow/cli_worker.py --help"
    with pytest.raises(guard.AdmissionRefusalError):
        guard.admit(payload, body)
    custom = {
        **body,
        "nested_agent": {**body["nested_agent"], "nested_agent_programs": ["test-local"]},
    }
    assert guard.admit(payload, custom) == {}
    payload["tool_input"]["command"] = "test-local --version"
    assert guard.admit(payload, body) == {}
    with pytest.raises(guard.AdmissionRefusalError):
        guard.admit(payload, custom)


def test_d772_codex_fingerprint_binds_scope_and_rejects_stale_policy(admitted: Admission) -> None:
    worker, path, body = admitted
    scope = {
        **body["nested_agent"],
        "match_scope": "launch_and_mentions",
        "nested_agent_exemptions": [],
    }
    assert host.fingerprint(Path(body["root"]), body["options"], scope) != body["digest"]
    path.write_text(json.dumps({**body, "nested_agent": scope}), encoding="utf-8")
    with pytest.raises(ValueError, match="definitions changed"):
        invoke(admitted, event(worker, "Bash", {"command": "echo safe"}))


@pytest.mark.parametrize("key", ["match_scope", "nested_agent_programs", "nested_agent_exemptions"])
def test_d772_codex_requires_nested_profile_fields(world: World, key: str) -> None:
    world.write_config(lambda cfg: cfg["runtime"].pop(key))
    with pytest.raises(SystemExit, match=key):
        cb.load_codex_config(world.config)


@pytest.mark.parametrize(
    "command",
    [
        "git add safe.txt",
        "taskkill /IM python.exe /F",
        "Stop-Process -Name python",
        'python -c "a\nb"',
        "pytest test_x.py",
        "Set-Content src/file.txt bad",
    ],
)
def test_shell_shared_guards_refuse(admitted: tuple, command: str) -> None:
    with pytest.raises(ValueError):
        invoke(admitted, event(admitted[0], "Bash", {"command": command}))


def test_shell_safe_inspection_and_strict_arguments(admitted: tuple) -> None:
    assert invoke(admitted, event(admitted[0], "Bash", {"command": "echo safe"})) == {}
    for args in (None, "echo safe", {}, {"command": "echo safe", "extra": "x"}, {"command": 1}):
        with pytest.raises((ValueError, TypeError)):
            invoke(admitted, event(admitted[0], "Bash", args if args is not None else "invalid"))


@given(st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789", min_size=1, max_size=50))
def test_patch_parser_property(path: str) -> None:
    patch = f"*** Begin Patch\n*** Update File: {path}\n*** Move to: {path}2\n@@\n-old\n+new\n*** End Patch\n"
    assert guard.patch_targets(patch, 10000, 2) == [path, path + "2"]
    with pytest.raises(ValueError):
        guard.patch_targets(patch, 10000, 1)


@pytest.mark.parametrize(
    "patch",
    [
        "",
        "*** Begin Patch\n*** End Patch",
        "*** Begin Patch\n*** Rename File: x\n*** End Patch",
        "*** Begin Patch\n*** Update File: x\n+bad\n*** End Patch",
        "*** Begin Patch\n*** Add File: x\nunprefixed\n*** End Patch",
        "*** Begin Patch\n*** Delete File: x\n*** Move to: y\n*** End Patch",
        "*** Begin Patch\n*** Add File: x\n+ok\n*** End Patch\ntrailing",
    ],
)
def test_patch_parser_malformed_siblings_refuse(patch: str) -> None:
    with pytest.raises(ValueError):
        guard.patch_targets(patch, 10000, 10)


@pytest.mark.parametrize(
    "path",
    [
        "../out",
        ".git/config",
        ".secrets/file",
        ".\uff27\uff29\uff34/config",
        ".git./config",
        "x:stream",
        "a/../../out",
        "\\\\?\\C:\\file",
    ],
)
def test_patch_target_and_move_attack_siblings(admitted: tuple, path: str) -> None:
    worker = admitted[0]
    for patch in (
        f"*** Begin Patch\n*** Add File: {path}\n+ok\n*** End Patch",
        f"*** Begin Patch\n*** Update File: safe.txt\n*** Move to: {path}\n@@\n-a\n+b\n*** End Patch",
    ):
        with pytest.raises(ValueError):
            invoke(admitted, event(worker, args={"command": patch}))


@pytest.mark.parametrize(
    "path", ["a$b.txt", ".secre?s/x.txt", "a*.txt", "a%b.txt", "a`b.txt", "a|b"]
)
def test_metacharacter_paths_are_refused(admitted: Admission, path: str) -> None:
    patch = f"*** Begin Patch\n*** Add File: {path}\n+ok\n*** End Patch"
    with pytest.raises(guard.AdmissionRefusalError, match="tool input refused by host policy"):
        invoke(admitted, event(admitted[0], args={"command": patch}))


@pytest.mark.parametrize(
    "path", ["SECRET~1/x", ".SECRE~1/x", "GIT~1/x", "tools/agent~1/x", "TOOLS~1/x", "a~12.txt"]
)
def test_short_name_paths_are_refused(admitted: tuple, path: str) -> None:
    with pytest.raises(ValueError, match="short-name"):
        guard.target(path, Path(admitted[0]["cwd"]), Path(admitted[2]["root"]))


def test_web_tool_needs_the_allowlist_and_web_search(admitted: tuple) -> None:
    worker, _policy, body = admitted
    call = event(worker, args={"query": "x"})
    call["tool_name"] = "webrun"
    with pytest.raises(guard.AdmissionRefusalError, match="allowlist"):
        invoke(admitted, call)
    body["allowed_tools"].append("webrun")
    assert guard.admit(call, body) == {}
    role = {
        "model": "gpt-test",
        "effort": "high",
        "web_search": "disabled",
        "timeout_minutes": 5,
        "wait_idle_minutes": 3,
        "hook_allowed_tools": ["Bash", "webrun"],
    }
    with pytest.raises(SystemExit, match="web tool"):
        cb.validate_role("codex-scout", role)
    assert cb.validate_role("codex-scout", {**role, "web_search": "live"})["web_search"] == "live"


def test_unicode_crlf_and_resolved_link_targets(admitted: tuple, tmp_path: Path) -> None:
    worker, _path, body = admitted
    patch = "*** Begin Patch\r\n*** Add File: e\u0301.txt\r\n+ok\r\n*** End Patch\r\n"
    assert invoke(admitted, event(worker, args={"command": patch})) == {}
    link = Path(worker["cwd"]) / "linked"
    if not make_link(link, tmp_path, record=True):
        pytest.skip("directory link privilege unavailable")
    with pytest.raises(ValueError, match="outside"):
        guard.target("linked/file", Path(worker["cwd"]), Path(body["root"]))


def test_absolute_outside_target_refused(admitted: tuple) -> None:
    worker, _path, body = admitted
    with pytest.raises(ValueError, match="outside"):
        guard.target(
            str(Path(body["root"]) / "outside.txt"), Path(worker["cwd"]), Path(body["root"])
        )


def test_stop_once_even_with_reset_active_turn_id_and_concurrency(admitted: tuple) -> None:
    worker, _path, _body = admitted
    stop_event = {
        k: v
        for k, v in event(worker).items()
        if k not in ("tool_name", "tool_input", "tool_use_id")
    }
    stop_event.update(hook_event_name="Stop", stop_hook_active=False, last_assistant_message=None)
    with ThreadPoolExecutor(max_workers=2) as pool:
        outputs = list(pool.map(lambda _: invoke(admitted, stop_event, "Stop"), range(8)))
    assert sum(x.get("decision") == "block" for x in outputs) == 1
    stop_event.update(turn_id="forged-reset", stop_hook_active=False)
    assert invoke(admitted, stop_event, "Stop") == {}
    stop_event["stop_hook_active"] = True
    assert invoke(admitted, stop_event, "Stop") == {}
    fresh = host.prepare(worker)
    new = (worker, fresh, json.loads(fresh.read_text(encoding="utf-8")))
    stop_event["stop_hook_active"] = False
    assert invoke(new, stop_event, "Stop")["decision"] == "block"


def test_stop_nondefault_section_and_labels(admitted: tuple) -> None:
    worker, path, body = admitted
    body["options"].update(stop_section="## Finished", stop_labels=["Proof"])
    task = Path(worker["cwd"]) / "task.md"
    body["task_file"] = str(task)
    task.write_text("## Finished\n- [x] Proof: done\n", encoding="utf-8")
    path.write_text(json.dumps(body), encoding="utf-8")
    e = {k: v for k, v in event(worker).items() if not k.startswith("tool_")}
    e.update(hook_event_name="Stop", stop_hook_active=False, last_assistant_message=None)
    assert invoke(admitted, e, "Stop") == {}


@pytest.mark.parametrize("key", host.OPTION_KEYS)
def test_hook_option_missing_refused(world: World, key: str) -> None:
    world.write_config(lambda cfg: cfg["runtime"]["hooks"].pop(key))
    with pytest.raises(SystemExit):
        cb.load_codex_config(world.config)


@pytest.mark.parametrize(
    "key",
    [
        "timeout_seconds",
        "max_input_bytes",
        "max_patch_bytes",
        "max_patch_targets",
        "max_task_bytes",
    ],
)
def test_positive_options_override_and_refusal(world: World, key: str) -> None:
    world.write_config(lambda cfg: cfg["runtime"]["hooks"].update({key: 17}))
    worker = worker_dict(world)
    assert worker["codex"]["hooks"][key] == 17
    if key == "timeout_seconds":
        assert worker["codex"]["hook_table"]["PreToolUse"][0]["hooks"][0]["timeout"] == 17
    world.write_config(lambda cfg: cfg["runtime"]["hooks"].update({key: 0}))
    with pytest.raises(SystemExit):
        cb.load_codex_config(world.config)


def test_role_subset_override_and_invalid_name_refusal(world: World) -> None:
    world.write_config(
        lambda cfg: cfg["roles"]["codex-dev"].update(hook_allowed_tools=["view_image"])
    )
    assert worker_dict(world)["codex"]["hook_allowed_tools"] == ["view_image"]
    world.write_config(lambda cfg: cfg["roles"]["codex-dev"].update(hook_allowed_tools=["Bash "]))
    with pytest.raises(SystemExit):
        worker_dict(world)


def test_version_policy_pin_match_mismatch_failure_and_timeout(world: World) -> None:
    world.write_config(lambda cfg: cfg["runtime"].update(codex_version="0.168.1"))
    cx = worker_dict(world)["codex"]

    def run(argv: list, **kwargs: object) -> SimpleNamespace:
        assert argv[-1] == "--version" and kwargs["timeout"] == 20
        assert Path(kwargs["cwd"]) == Path(cx["project_root"])  # F2: never the ambient directory
        return SimpleNamespace(stdout="codex-cli 0.168.1\n", returncode=0)

    assert cb.identify_installed(cx, {}, world.cwd, None, run)["version"] == "0.168.1"
    cases = (
        ("codex-cli 0.167.0", r"codex_version pins 0\.168\.1 but the installed codex is 0\.167\.0"),
        ("0.168.1", r"unexpected version output '0\.168\.1' \(expected 'codex-cli ' \+ x\.y\.z\)"),
        ("codex-cli 0.168.1\nwarning", r"printed 2 lines; one line expected"),
        ("", r"printed 0 lines; one line expected"),
    )
    for output, message in cases:
        with pytest.raises(ValueError, match=message):
            cb.identify_installed(
                cx,
                {},
                world.cwd,
                None,
                lambda *a, output=output, **kw: SimpleNamespace(stdout=output, returncode=0),
            )
    with pytest.raises(ValueError, match="exited with 3"):
        cb.identify_installed(
            cx, {}, world.cwd, None, lambda *a, **kw: SimpleNamespace(stdout="", returncode=3)
        )

    def timeout(*args: object, **kwargs: object) -> None:
        raise subprocess.TimeoutExpired("codex --version", 20)

    with pytest.raises(ValueError, match="failed"):
        cb.identify_installed(cx, {}, world.cwd, None, timeout)


def test_installed_policy_accepts_any_well_formed_version(world: World) -> None:
    cx = worker_dict(world)["codex"]
    assert cx["codex_version"] == "installed"
    found = cb.identify_installed(
        cx,
        {},
        world.cwd,
        None,
        lambda *a, **kw: SimpleNamespace(stdout="codex-cli 9.10.11\n", returncode=0),
    )
    assert found["version"] == "9.10.11" and found["path"] == cx["command"][0]


def test_start_and_send_binary_refused_before_registry_mutation(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*args: object, **kwargs: object) -> None:
        raise ValueError("version differs; codex_hook_probe.py")

    original = cb.identify_installed
    monkeypatch.setattr(cb, "identify_installed", refuse)
    with pytest.raises(SystemExit, match="version differs"):
        world.start()
    assert not cw.REGISTRY.exists() and not world.execs()
    monkeypatch.setattr(cb, "identify_installed", original)
    assert world.start() == 0
    before = cw.REGISTRY.read_bytes()
    monkeypatch.setattr(cb, "identify_installed", refuse)
    with pytest.raises(SystemExit):
        world.send()
    assert before == cw.REGISTRY.read_bytes() and len(world.execs()) == 1


def test_context_observation_uses_last_response_and_not_cumulative(admitted: tuple) -> None:
    worker, path, _body = admitted
    e = model_request(worker)
    for tokens in (301, 407):
        e["token_usage"].update(input_tokens=tokens, cached_input_tokens=300, output_tokens=3)
        assert invoke(admitted, e, "PostModelRequest") == {}
    assert host.read_receipts(worker, path, THREAD_A) == (407, [])
    assert (
        cb.parse_log(json.dumps({"type": "turn.completed", "usage": {"input_tokens": 900000}}))[
            "usage"
        ]["input_tokens"]
        == 900000
    )
    e.update(status="failed", token_usage=None)
    invoke(admitted, e, "PostModelRequest")
    assert host.read_receipts(worker, path, THREAD_A) == (None, [])


def test_image_role_exact_receipt_is_moved_to_override_destination(admitted: tuple) -> None:
    worker, path, body = admitted
    worker["codex"]["hook_allowed_tools"].append(host.IMAGE_TOOL)
    worker["codex"]["hooks"]["image_output_dir"] = "owned-images"
    body["allowed_tools"] = worker["codex"]["hook_allowed_tools"]
    path.write_text(json.dumps(body), encoding="utf-8")
    e = event(worker, host.IMAGE_TOOL, {"prompt": "a square"})
    assert invoke(admitted, e) == {}
    source = host.image_path(Path(body["home"]), THREAD_A, "call_1")
    source.parent.mkdir(parents=True)
    source.write_bytes(b"tiny image fixture")
    e.update(
        hook_event_name="PostToolUse",
        tool_response=[
            {
                "type": "input_text",
                "text": f"Generated images are saved to {source.parent} as {source} by default.\nextra",
            }
        ],
    )
    assert invoke(admitted, e, "PostToolUse") == {}
    context, moved = host.read_receipts(worker, path, THREAD_A)
    assert context is None and len(moved) == 1 and not source.exists()
    assert Path(moved[0]).read_bytes() == b"tiny image fixture"
    assert Path(moved[0]).is_relative_to(Path(body["root"]) / "owned-images")


def image_turn(admitted: tuple, calls: list[str], receipted: list[str]) -> list[Path]:
    worker, path, body = admitted
    worker["codex"]["hook_allowed_tools"].append(host.IMAGE_TOOL)
    body["allowed_tools"] = worker["codex"]["hook_allowed_tools"]
    path.write_text(json.dumps(body), encoding="utf-8")
    sources = []
    for call in calls:
        e = event(worker, host.IMAGE_TOOL, {"prompt": "a square"})
        e["tool_use_id"] = call
        assert invoke(admitted, e) == {}
        source = host.image_path(Path(body["home"]), THREAD_A, call)
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_bytes(call.encode())
        sources.append(source)
        if call in receipted:
            text = f"Generated images are saved to {source.parent} as {source} by default."
            e.update(
                hook_event_name="PostToolUse", tool_response=[{"type": "input_text", "text": text}]
            )
            assert invoke(admitted, e, "PostToolUse") == {}
    return sources


def test_custody_validates_every_receipt_before_the_first_move(admitted: tuple) -> None:
    worker, path, _body = admitted
    first, _second = image_turn(admitted, ["call_1", "call_2"], ["call_1"])
    with pytest.raises(ValueError, match="no successful custody receipt: call_2"):
        host.read_receipts(worker, path, THREAD_A)
    assert first.read_bytes() == b"call_1"  # nothing moved
    with (
        path.parent / (json.loads(path.read_text(encoding="utf-8"))["launch_id"] + ".jsonl")
    ).open("a", encoding="utf-8") as log:
        log.write(json.dumps({"type": "hook_failure", "event": "Stop", "reason": "x"}) + "\n")
    with pytest.raises(ValueError, match="host hook failed"):
        host.read_receipts(worker, path, THREAD_A)
    assert first.read_bytes() == b"call_1"


def test_custody_failure_keeps_the_completed_transfers(admitted: tuple) -> None:
    worker, path, _body = admitted
    first, second = image_turn(admitted, ["call_1", "call_2"], ["call_1", "call_2"])
    blocker = host.image_destination(worker["codex"], THREAD_A, second.name)
    blocker.parent.mkdir(parents=True, exist_ok=True)
    blocker.write_bytes(b"unrelated")
    with pytest.raises(host.CustodyError) as caught:
        host.read_receipts(worker, path, THREAD_A)
    assert len(caught.value.moved) == 1 and Path(caught.value.moved[0]).read_bytes() == b"call_1"
    assert not first.exists() and second.read_bytes() == b"call_2"
    assert caught.value.moved[0] in str(caught.value)


def test_image_prose_foreign_thread_and_unreceipted_call_refuse(admitted: tuple) -> None:
    worker, path, body = admitted
    e = event(worker, host.IMAGE_TOOL, {"prompt": "square"})
    with pytest.raises(ValueError, match="allowlist"):
        invoke(admitted, e)
    e["session_id"] = "another"
    with pytest.raises(ValueError, match="session"):
        invoke(admitted, e)
    worker["codex"]["hook_allowed_tools"].append(host.IMAGE_TOOL)
    body["allowed_tools"] = worker["codex"]["hook_allowed_tools"]
    path.write_text(json.dumps(body), encoding="utf-8")
    e["session_id"] = THREAD_A
    invoke(admitted, e)
    with pytest.raises(ValueError, match="no successful custody"):
        host.read_receipts(worker, path, THREAD_A)
    e.update(
        hook_event_name="PostToolUse",
        tool_response=[{"type": "input_text", "text": "move C:/unrelated/auth.json"}],
    )
    with pytest.raises(ValueError, match="no exact"):
        invoke(admitted, e, "PostToolUse")


def test_move_collision_preserves_source_and_cleans_staging(tmp_path: Path) -> None:
    source, destination = tmp_path / "source", tmp_path / "destination"
    source.write_bytes(b"source")
    destination.write_bytes(b"unrelated")
    with pytest.raises(OSError):
        host.move_image(source, destination)
    assert source.read_bytes() == b"source" and destination.read_bytes() == b"unrelated"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["destination", "source"]


def test_move_delete_failure_names_both_and_never_claims_moved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source, destination = tmp_path / "source", tmp_path / "destination"
    source.write_bytes(b"source")
    original = Path.unlink

    def unlink(path: Path, *args: object, **kwargs: object) -> None:
        if path == source:
            raise PermissionError("owned dummy refusal")
        original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", unlink)
    with pytest.raises(ValueError, match="NOT moved") as error:
        host.move_image(source, destination)
    assert str(source) in str(error.value) and str(destination) in str(error.value)
    assert source.exists() and destination.read_bytes() == b"source"


def test_move_flush_or_verification_failure_rolls_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source, destination = tmp_path / "source", tmp_path / "destination"
    source.write_bytes(b"source")
    original = host.file_digest
    monkeypatch.setattr(
        host, "file_digest", lambda path: original(path) if path == source else (1, "bad")
    )
    with pytest.raises(ValueError, match="changed"):
        host.move_image(source, destination)
    assert source.exists() and not destination.exists()
    assert list(tmp_path.iterdir()) == [source]


def test_skill_copies_are_byte_identical() -> None:
    root = Path(__file__).resolve().parents[3]
    for name in ("config-audit", "gpu-live-run", "handoff-report"):
        assert (root / ".agents/skills" / name / "SKILL.md").read_bytes() == (
            root / ".claude/skills" / name / "SKILL.md"
        ).read_bytes()


@pytest.mark.parametrize(
    "field,value",
    [
        ("stop_section", "heading"),
        ("stop_labels", []),
        ("stop_labels", ["A", "A"]),
        ("image_output_dir", ".git/images"),
        ("guard_config", ".secrets/config"),
        ("policy_dir", "<placeholder>"),
    ],
)
def test_remaining_option_refusals(world: World, field: str, value: object) -> None:
    world.write_config(lambda cfg: cfg["runtime"]["hooks"].update({field: value}))
    with pytest.raises(SystemExit):
        cb.load_codex_config(world.config)


def test_policy_and_guard_path_overrides_are_used(world: World) -> None:
    custom_guard = world.root / "alternate-guard.json"
    custom_guard.write_bytes((world.root / "tools/agent-workflow/guard_config.json").read_bytes())
    world.write_config(
        lambda cfg: cfg["runtime"]["hooks"].update(
            policy_dir="host-state", guard_config="alternate-guard.json"
        )
    )
    worker = worker_dict(world)
    policy = host.prepare(worker)
    assert policy.parent == world.root / "host-state"
    opts, nested = worker["codex"]["hooks"], worker["codex"]["nested_agent"]
    before = host.fingerprint(world.root, opts, nested)
    custom_guard.write_text("{}", encoding="utf-8")
    assert host.fingerprint(world.root, opts, nested) != before


def test_byte_target_and_task_limits_are_enforced(admitted: tuple) -> None:
    worker, path, body = admitted
    patch = event(worker)["tool_input"]["command"]
    with pytest.raises(ValueError, match="byte limit"):
        guard.patch_targets(patch, 3, 20)
    task = Path(worker["cwd"]) / "task.md"
    task.write_text("xx", encoding="utf-8")
    body.update(task_file=str(task))
    body["options"]["max_task_bytes"] = 1
    path.write_text(json.dumps(body), encoding="utf-8")
    e = {k: v for k, v in event(worker).items() if not k.startswith("tool_")}
    e.update(hook_event_name="Stop", stop_hook_active=False, last_assistant_message=None)
    with pytest.raises(ValueError, match="too large"):
        invoke(admitted, e, "Stop")


@pytest.mark.parametrize("field", ["policy_dir", "guard_config"])
def test_linked_host_policy_refused(world: World, field: str) -> None:
    link = world.root / "alias"
    if not make_link(link, world.cwd, record=True):
        pytest.skip("link privilege unavailable")
    value = "alias/state" if field == "policy_dir" else "alias/guard.json"
    world.write_config(lambda cfg: cfg["runtime"]["hooks"].update({field: value}))
    with pytest.raises(SystemExit, match="linked"):
        worker_dict(world)


def test_worktree_launcher_and_write_grant_cannot_supply_host_hooks(world: World) -> None:
    (world.root / ".git").write_text("gitdir: dummy", encoding="utf-8")
    with pytest.raises(SystemExit, match="canonical root"):
        worker_dict(world)
    (world.root / ".git").unlink()
    world.write_config(lambda cfg: cfg["runtime"].update(extra_write_paths=["tools"]))
    with pytest.raises(SystemExit, match="writable"):
        worker_dict(world)


def test_context_reaches_registry_status_from_receipt(
    world: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    original = cw.launch_turn

    def launch(name: str, worker: dict[str, Any], *args: Any, **kwargs: Any) -> int:
        result: int = original(name, worker, *args, **kwargs)
        directory = world.root / worker["codex"]["hooks"]["policy_dir"]
        policy = directory / (worker["codex"]["hook_id"] + ".json")
        body = json.loads(policy.read_text(encoding="utf-8"))
        observation = model_request(worker)
        observation["token_usage"]["input_tokens"] = 12345
        guard.observe(observation, body, directory, "PostModelRequest")
        return result

    monkeypatch.setattr(cw, "launch_turn", launch)
    assert world.start() == 0
    assert world.entry()["context_tokens"] == 12345
    assert world.run("status") == 0
    assert "12345" in capsys.readouterr().out


@pytest.mark.parametrize("bad", [None, "", "<version>", "latest", "0.167", "0.167.0-beta", True])
def test_codex_version_profile_refusal(world: World, bad: object) -> None:
    world.write_config(lambda cfg: cfg["runtime"].update(codex_version=bad))
    with pytest.raises(SystemExit):
        cb.load_codex_config(world.config)


@pytest.mark.parametrize(
    "key", ["codex_version", "binary_change", "hook_probe_record", "install_dirs"]
)
def test_binary_keys_are_required_in_the_profile(world: World, key: str) -> None:
    world.write_config(lambda cfg: cfg["runtime"].pop(key))
    with pytest.raises(SystemExit, match=key):
        cb.load_codex_config(world.config)


@pytest.mark.parametrize("bad", [None, "", "reject", "Refuse", True])
def test_binary_change_profile_refusal(world: World, bad: object) -> None:
    world.write_config(lambda cfg: cfg["runtime"].update(binary_change=bad))
    with pytest.raises(SystemExit):
        cb.load_codex_config(world.config)


@pytest.mark.parametrize(
    "bad", [None, "", "<file>", "probe", "../x.json", "a/b.json", "a\\b.json", "x..json", True]
)
def test_hook_probe_record_profile_refusal(world: World, bad: object) -> None:
    world.write_config(lambda cfg: cfg["runtime"].update(hook_probe_record=bad))
    with pytest.raises(SystemExit):
        cb.load_codex_config(world.config)


def test_hook_probe_record_name_is_an_override_inside_the_policy_dir(world: World) -> None:
    world.write_config(lambda cfg: cfg["runtime"].update(hook_probe_record="other-probes.json"))
    cx = worker_dict(world)["codex"]
    assert Path(cx["probe_record"]) == (
        world.root / cx["hooks"]["policy_dir"] / "other-probes.json"
    )


def test_committed_features_and_image_role_inventory() -> None:
    raw = json.loads(cb.CONFIG.read_text(encoding="utf-8"))
    assert set(raw["runtime"]["disabled_features"]) == host.DISABLED_FEATURES
    assert raw["roles"]["codex-image"]["hook_allowed_tools"] == [
        "Bash",
        "apply_patch",
        "view_image",
        host.IMAGE_TOOL,
    ]
    assert all(
        host.IMAGE_TOOL not in role["hook_allowed_tools"]
        for name, role in raw["roles"].items()
        if name != "codex-image"
    )


@pytest.mark.parametrize("broken", [None, {}, {"PreToolUse": []}, {"state": {}}, {"fake": "table"}])
def test_incompatible_stored_table_refused(world: World, broken: object) -> None:
    worker = worker_dict(world)
    worker["codex"]["hook_table"] = broken
    with pytest.raises(SystemExit, match="retire and restart"):
        cb.require_worker(worker)


@pytest.mark.parametrize(
    "args",
    [
        {"prompt": "square", "unknown": True},
        {"prompt": "square", "transparent_background": "yes"},
        {"prompt": "square", "num_last_images_to_include": 6},
        {"prompt": "square", "referenced_image_paths": ["../outside"]},
        {
            "prompt": "square",
            "referenced_image_paths": ["safe.png"],
            "num_last_images_to_include": 1,
        },
    ],
)
def test_image_arguments_strictly_refuse_siblings(admitted: tuple, args: dict) -> None:
    worker, path, body = admitted
    body["allowed_tools"] = [host.IMAGE_TOOL]
    path.write_text(json.dumps(body), encoding="utf-8")
    with pytest.raises(ValueError):
        invoke(admitted, event(worker, host.IMAGE_TOOL, args))


@pytest.fixture
def image_admitted(admitted: Admission) -> Admission:
    _worker, path, body = admitted
    body["allowed_tools"] = [host.IMAGE_TOOL]
    path.write_text(json.dumps(body), encoding="utf-8")
    return admitted


# Each of the next tests loops over its forms: the admission fixture costs seconds, a hook call does not.
def test_image_prompt_may_hold_line_breaks(
    image_admitted: Admission, capsys: pytest.CaptureFixture[str]
) -> None:
    worker = image_admitted[0]
    for prompt in ("a square", "a square\non a table", "\na\n\nb\n", "ảnh\n猫"):
        args = {
            "prompt": prompt,
            "referenced_image_paths": ["safe.png"],
            "transparent_background": False,
        }
        call = event(worker, host.IMAGE_TOOL, args)
        assert main_reply(image_admitted, call, "PreToolUse", capsys) == (0, {}), ascii(prompt)


REFUSED_CHARACTERS = (
    *("a\rb", "a\r\nb", "a\tb", "a\0b", "a\x0bb", "a\x0cb", "a\x1b[2Kb", "a\x7fb", "a\x85b"),
    *("a\u200bb", "a\u200db", "a\ufeffb", "a\u00adb", "a\U000e0041b"),
    *("a\u202eb", "a\u2066b"),
    *("a\ud83db", "a\ud83d\n\ude00b"),
)


@pytest.mark.parametrize(
    "prompts",
    [
        ("", "\n", "\n\n"),
        REFUSED_CHARACTERS,
        tuple(f"line\n{prompt}\nline" for prompt in REFUSED_CHARACTERS),
        (None, 1, True, ["a"], {"a": "b"}),
    ],
    ids=["empty", "character", "character-between-lines", "not-text"],
)
def test_image_prompt_refuses_everything_else(
    image_admitted: Admission, prompts: tuple[object, ...], capsys: pytest.CaptureFixture[str]
) -> None:
    worker = image_admitted[0]
    for prompt in prompts:
        call = event(worker, host.IMAGE_TOOL, {"prompt": prompt})
        reply = main_reply(image_admitted, call, "PreToolUse", capsys)
        assert reply == (0, guard.deny(guard.TOOL_INPUT_REFUSED)), ascii(prompt)


def test_image_prompt_length_stays_bounded_by_the_input_limit(
    image_admitted: Admission, capsys: pytest.CaptureFixture[str]
) -> None:
    worker, _path, body = image_admitted
    call = event(worker, host.IMAGE_TOOL, {"prompt": "a\n" * body["options"]["max_input_bytes"]})
    reply = main_reply(image_admitted, call, "PreToolUse", capsys)
    assert reply == (0, guard.deny(guard.INVALID_STATE))


def test_a_line_break_in_an_image_path_stays_refused(
    image_admitted: Admission, capsys: pytest.CaptureFixture[str]
) -> None:
    for path in ("a\nb.png", "safe.png\n", "\nsafe.png"):
        args = {"prompt": "a\nb", "referenced_image_paths": [path]}
        call = event(image_admitted[0], host.IMAGE_TOOL, args)
        reply = main_reply(image_admitted, call, "PreToolUse", capsys)
        assert reply == (0, guard.deny(guard.TOOL_INPUT_REFUSED)), ascii(path)


def prompt_texts() -> st.SearchStrategy[str]:
    """Text rich in the characters the prompt rule is about, surrogates included."""
    special = st.characters(categories=("Cc", "Cf", "Cs", "Zl", "Zp"))
    return st.text(
        alphabet=st.one_of(special, st.sampled_from("\nab 猫"), st.characters()), max_size=12
    )


@given(prompt_texts())
def test_image_prompt_property(prompt: str) -> None:
    """Oracle written apart from the guard: something besides LF, and no Cc, Cf or Cs character except LF."""
    rest = [c for c in prompt if c != "\n"]
    if rest and not any(unicodedata.category(c) in {"Cc", "Cf", "Cs"} for c in rest):
        assert guard.prompt_text(prompt) == prompt
    else:
        with pytest.raises(ValueError, match=r"^expected nonempty plain text$"):
            guard.prompt_text(prompt)


@given(prompt_texts())
def test_names_and_paths_still_refuse_line_breaks(value: str) -> None:
    with pytest.raises(ValueError, match=r"^expected nonempty plain text$"):
        guard.text(value + "\n")


def test_image_output_cannot_target_runtime_or_link(world: World) -> None:
    for output in (".venv/images", "tools/agent-workflow/images", "wt/../images"):
        world.write_config(
            lambda cfg, output=output: cfg["runtime"]["hooks"].update(image_output_dir=output)
        )
        with pytest.raises(SystemExit):
            worker_dict(world)


@pytest.mark.parametrize(
    "path",
    ["tools/agent-workflow/hooks/codex_guard.py", "TOOLS/Agent-Workflow/guard_config.json"],
)
def test_worktree_copy_of_workflow_tools_is_writable_like_claude(
    admitted: tuple, path: str
) -> None:
    # Decision 612: same rights as Claude workers; hooks run and hash from the root.
    worker, _policy, body = admitted
    cwd = Path(worker["cwd"])
    assert guard.target(path, cwd, Path(body["root"])) == (cwd / path).resolve()
    patch = f"*** Begin Patch\n*** Add File: {path}\n+ok\n*** End Patch"
    invoke(admitted, event(worker, args={"command": patch}))


def test_root_workflow_tools_stay_protected(admitted: tuple) -> None:
    worker, _policy, body = admitted
    root = Path(body["root"])
    # cwd == root reaches the host-path rule itself, not the earlier outside-cwd refusal.
    with pytest.raises(ValueError, match="host hook path is protected"):
        guard.target("tools/agent-workflow/guard_config.json", root, root)
    with pytest.raises(ValueError, match="target outside worker cwd"):
        guard.target(
            str(root / "tools/agent-workflow/guard_config.json"), Path(worker["cwd"]), root
        )


@pytest.mark.parametrize("path", ["NUL", "CON.txt", "COM1", "folder/aux.log", "LPT9.txt"])
def test_reserved_patch_devices_refuse_before_resolution(admitted: tuple, path: str) -> None:
    worker, _policy, body = admitted
    with pytest.raises(ValueError, match="reserved"):
        guard.target(path, Path(worker["cwd"]), Path(body["root"]))


def test_lexical_private_target_refuses_before_filesystem_resolution(
    admitted: tuple, monkeypatch: pytest.MonkeyPatch
) -> None:
    worker, _policy, body = admitted

    def unexpected_resolve(*args: object, **kwargs: object) -> Path:
        raise AssertionError("private lexical path must not reach filesystem resolution")

    monkeypatch.setattr(Path, "resolve", unexpected_resolve)
    with pytest.raises(ValueError, match="protected"):
        guard.target(".secrets/file", Path(worker["cwd"]), Path(body["root"]))


def main_reply(
    admitted: tuple, payload: object, kind: str, capsys: pytest.CaptureFixture
) -> tuple[int, dict]:
    _worker, policy, body = admitted
    data = payload if isinstance(payload, bytes) else json.dumps(payload).encode("utf-8")
    code = guard.main(
        ["--policy", str(policy), "--digest", body["digest"], "--event", kind], io.BytesIO(data)
    )
    return code, json.loads(capsys.readouterr().out)


@pytest.mark.parametrize("kind", ["PreToolUse", "Stop", "PostToolUse", "PostModelRequest"])
@pytest.mark.parametrize(
    "payload",
    [b"{", b"\xff", b"null", b" " * 65],
    ids=["malformed-json", "invalid-utf8", "non-object", "oversized"],
)
def test_event_failure_reply_and_host_error_contract(
    admitted: tuple, kind: str, payload: bytes, capsys: pytest.CaptureFixture
) -> None:
    worker, policy, body = admitted
    body["options"]["max_input_bytes"] = 64
    policy.write_text(json.dumps(body), encoding="utf-8")
    code, reply = main_reply(admitted, payload, kind, capsys)
    assert code == (1 if kind == "PostModelRequest" else 0)
    if kind == "PreToolUse":
        assert reply["hookSpecificOutput"]["permissionDecision"] == "deny"
        with pytest.raises(ValueError, match="no hook receipt"):
            host.read_receipts(worker, policy, THREAD_A)
    else:
        if kind in ("Stop", "PostToolUse"):
            assert reply["decision"] == "block" and reply["reason"]
        else:
            assert reply["systemMessage"]
        assert "hookSpecificOutput" not in reply
        with pytest.raises(ValueError, match="host hook failed"):
            host.read_receipts(worker, policy, THREAD_A)
    if kind == "Stop":
        assert main_reply(admitted, payload, kind, capsys) == (0, {})


@pytest.mark.parametrize("kind", ["PreToolUse", "Stop", "PostToolUse", "PostModelRequest"])
def test_always_raising_adapter_uses_event_specific_failure(
    admitted: tuple, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture, kind: str
) -> None:
    def broken(*args: object, **kwargs: object) -> dict:
        raise RuntimeError("deliberately broken adapter")

    monkeypatch.setattr(guard, "run", broken)
    code, reply = main_reply(admitted, b"{}", kind, capsys)
    assert code == (1 if kind == "PostModelRequest" else 0)
    if kind == "PreToolUse":
        assert reply["hookSpecificOutput"]["permissionDecision"] == "deny"
    elif kind == "PostModelRequest":
        assert reply["systemMessage"]
    else:
        assert reply["decision"] == "block"
    if kind == "Stop":
        assert main_reply(admitted, b"{}", kind, capsys) == (0, {})


def test_stop_failure_shares_normal_continuation_marker_and_active_flag(
    admitted: tuple, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    worker, policy, _body = admitted
    e = {k: v for k, v in event(worker).items() if not k.startswith("tool_")}
    e.update(hook_event_name="Stop", stop_hook_active=False, last_assistant_message=None)
    assert invoke(admitted, e, "Stop")["decision"] == "block"

    def broken(*args: object) -> dict:
        raise RuntimeError("broken checklist reader")

    monkeypatch.setattr(guard, "stop", broken)
    assert main_reply(admitted, e, "Stop", capsys) == (0, {})
    fresh_policy = host.prepare(worker)
    fresh = worker, fresh_policy, json.loads(fresh_policy.read_text(encoding="utf-8"))
    e["stop_hook_active"] = True
    assert main_reply(fresh, e, "Stop", capsys) == (0, {})
    assert not (policy.parent / (fresh[2]["launch_id"] + ".stop")).exists()


@pytest.mark.parametrize("kind", ["Stop", "PostToolUse", "PostModelRequest"])
def test_unusable_policy_has_valid_failure_reply_without_continuation_loop(
    admitted: tuple, capsys: pytest.CaptureFixture, kind: str
) -> None:
    _worker, policy, _body = admitted
    policy.write_bytes(b"broken json")
    code, reply = main_reply(admitted, b"{}", kind, capsys)
    if kind == "Stop":
        assert code == 0 and reply["continue"] is False and reply["stopReason"]
        assert main_reply(admitted, b"{}", kind, capsys) == (code, reply)
    else:
        assert code == 1
        assert reply["decision"] == "block" if kind == "PostToolUse" else reply["systemMessage"]


def test_unparseable_event_retains_legacy_deny(
    admitted: tuple, capsys: pytest.CaptureFixture
) -> None:
    code, reply = main_reply(admitted, b"{}", "UnknownEvent", capsys)
    assert code == 0 and reply["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_bom_task_first_section_is_complete_and_duplicate_section_is_untrusted(
    admitted: tuple,
) -> None:
    worker, policy, body = admitted
    task = Path(worker["cwd"]) / "completion.md"
    body["task_file"] = str(task)
    body["options"].update(stop_section="## Finished", stop_labels=["Proof"])
    policy.write_text(json.dumps(body), encoding="utf-8-sig")
    contents = "## Finished\n- [x] Proof: verified\n"
    task.write_text(contents, encoding="utf-8-sig")
    e = {k: v for k, v in event(worker).items() if not k.startswith("tool_")}
    e.update(hook_event_name="Stop", stop_hook_active=False, last_assistant_message=None)
    assert invoke(admitted, e, "Stop") == {}
    task.write_text(contents + "\n" + contents, encoding="utf-8-sig")
    assert invoke(admitted, e, "Stop")["decision"] == "block"


def test_observe_parser_contract_and_failure_is_not_success(
    admitted: tuple, capsys: pytest.CaptureFixture
) -> None:
    worker, policy, body = admitted
    observation = model_request(worker)
    observation["token_usage"]["input_tokens"] = 2468
    guard.observe(observation, body, policy.parent, "PostModelRequest")
    assert host.read_receipts(worker, policy, THREAD_A) == (2468, [])
    malformed = {
        **observation,
        "token_usage": {**observation["token_usage"], "input_tokens": "invalid"},
    }
    assert main_reply(admitted, malformed, "PostModelRequest", capsys)[1]["systemMessage"]
    with pytest.raises(ValueError, match="host hook failed"):
        host.read_receipts(worker, policy, THREAD_A)


def test_lost_image_receipt_failure_cannot_return_success_without_pending_record(
    admitted: tuple, capsys: pytest.CaptureFixture
) -> None:
    worker, policy, body = admitted
    worker["codex"]["role"] = "codex-image"
    worker["codex"]["hook_allowed_tools"].append(host.IMAGE_TOOL)
    body["allowed_tools"] = worker["codex"]["hook_allowed_tools"]
    policy.write_text(json.dumps(body), encoding="utf-8")
    image_event = event(worker, host.IMAGE_TOOL, {"prompt": "dummy"})
    image_event.update(hook_event_name="PostToolUse", tool_response=[])
    code, reply = main_reply(admitted, image_event, "PostToolUse", capsys)
    assert code == 0 and reply["decision"] == "block"
    with pytest.raises(ValueError, match=r"host hook failed.*PostToolUse"):
        host.read_receipts(worker, policy, THREAD_A)


def hook_event(admitted: Admission, kind: str, image: bool = False) -> dict[str, Any]:
    """A complete synthetic event of one kind, in the shape Codex declares it."""
    worker, _policy, body = admitted
    if kind == "PostModelRequest":
        return model_request(worker)
    call = event(worker, host.IMAGE_TOOL, {"prompt": "a square"}) if image else event(worker)
    call["hook_event_name"] = kind
    if kind == "PostToolUse":
        call["tool_response"] = "synthetic output"
        if image:
            source = host.image_path(Path(body["home"]), THREAD_A, "call_1")
            line = f"Generated images are saved to {source.parent} as {source} by default."
            call["tool_response"] = [{"type": "input_text", "text": line}]
    if kind == "Stop":
        for key in ("tool_name", "tool_input", "tool_use_id"):
            del call[key]
        call.update(stop_hook_active=False, last_assistant_message=None)
    return call


@pytest.mark.parametrize("kind,image", sorted(read_cases()))
def test_unread_fields_are_ignored_present_absent_or_new(
    admitted: Admission, kind: str, image: bool
) -> None:
    worker = admitted[0]
    call = hook_event(admitted, kind, image)
    bare = {key: call[key] for key in read_cases()[kind, image]}
    policy = {"cwd": worker["cwd"], "thread_id": THREAD_A}
    for seen in (call, bare, {**call, **unread()}):
        guard.identity(seen, policy, kind)


@pytest.mark.parametrize("kind", ["PreToolUse", "PostToolUse", "Stop", "PostModelRequest"])
def test_an_event_with_unknown_fields_runs_like_one_without(admitted: Admission, kind: str) -> None:
    reply = invoke(admitted, {**hook_event(admitted, kind), **unread()}, kind)
    if kind == "Stop":
        assert reply["decision"] == "block"  # the one checklist continuation, as without them
    else:
        assert reply == {}


@pytest.mark.parametrize(
    "kind,image,field",
    [(*case, field) for case, fields in sorted(read_cases().items()) for field in fields],
)
def test_a_read_field_missing_or_wrong_typed_is_refused(
    admitted: Admission, kind: str, image: bool, field: str
) -> None:
    _worker, path, body = admitted
    if image:
        body["allowed_tools"] = [*body["allowed_tools"], host.IMAGE_TOOL]
        path.write_text(json.dumps(body), encoding="utf-8")
    call = hook_event(admitted, kind, image)
    missing = {key: value for key, value in call.items() if key != field}
    for bad in (missing, {**call, field: 0 if field == "stop_hook_active" else 7}):
        with pytest.raises(ValueError):
            invoke(admitted, {**bad, "future_field": True}, kind)
    invoke(admitted, call, kind)  # control: the untouched event passes


def shell(worker: dict, command: str, **more: object) -> dict:
    return event(worker, "Bash", {"command": command, **more})


def patch_of(worker: dict, path: str) -> dict:
    patch = f"*** Begin Patch\n*** Add File: {path}\n+x\n*** End Patch"
    return event(worker, args={"command": patch})


def rule_breaker(rule: str, w: dict, lease: Path) -> dict:
    """One call that the named protecting rule must refuse."""
    safe = shell(w, "echo safe")
    stop = "taskkill /F /IM python.exe" if sys.platform == "win32" else "pkill python"
    match rule:
        case "secrets-read":
            return shell(w, "cat .secrets/key")
        case "deny-path-table":
            return shell(w, f'cat "{(lease / "t.json").as_posix()}"')
        case "git-write":
            return shell(w, "git commit -m x")
        case "write-outside":
            return patch_of(w, "../out.txt")
        case "write-git-dir":
            return patch_of(w, ".git/config")
        case "process-stop":
            return shell(w, stop)
        case "tool-allowlist":
            return event(w, "spawn_agent", {})
        case "unread-tool-input-key":
            return shell(w, "echo safe", workdir="/")
        case "session-binding":
            return {**safe, "session_id": "another"}
        case "cwd-binding":
            return {**safe, "cwd": str(Path(w["cwd"]).parent)}
        case "subagent-id":
            return {**safe, "agent_id": "a1"}
        case "subagent-type":
            return {**safe, "agent_type": None}
    raise AssertionError(rule)


def make_interactive(admitted: Admission, lease: Path) -> None:
    """The deny table an interactive worker's host policy carries (no sandbox runs there)."""
    _worker, path, body = admitted
    body.update(interactive=True, deny_guard=True, deny=[str(lease)], mailbox=None)
    path.write_text(json.dumps(body), encoding="utf-8")


@pytest.mark.parametrize(
    "rule",
    [
        "secrets-read",
        "deny-path-table",
        "git-write",
        "write-outside",
        "write-git-dir",
        "process-stop",
        "tool-allowlist",
        "unread-tool-input-key",
        "session-binding",
        "cwd-binding",
        "subagent-id",
        "subagent-type",
    ],
)
def test_protecting_rules_refuse_the_same_with_unknown_fields(
    admitted: Admission, capsys: pytest.CaptureFixture[str], rule: str
) -> None:
    worker = admitted[0]
    lease = Path(worker["cwd"]).parent / "lease"
    make_interactive(admitted, lease)
    call = rule_breaker(rule, worker, lease)
    replies = []
    for seen in (call, {**call, **unread()}):
        code, reply = main_reply(admitted, seen, "PreToolUse", capsys)
        assert code == 0 and reply["hookSpecificOutput"]["permissionDecision"] == "deny"
        replies.append(reply)
    assert replies[0] == replies[1]
    control = invoke(admitted, {**shell(worker, "echo safe"), **unread()})
    assert "permissionDecision" not in control.get("hookSpecificOutput", {})


def test_an_internal_error_still_denies_an_event_with_unknown_fields(
    admitted: Admission, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*args: object) -> dict:
        raise RuntimeError("broken check")

    monkeypatch.setattr(guard, "check_tool", broken)
    code, reply = main_reply(admitted, {**event(admitted[0]), **unread()}, "PreToolUse", capsys)
    assert code == 0 and reply["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert reply["hookSpecificOutput"]["permissionDecisionReason"] == guard.INVALID_STATE


@pytest.mark.parametrize("kind", ["PreToolUse", "PostToolUse"])
@pytest.mark.parametrize(
    "field,bad",
    [
        ("tool_target_is_remote", True),
        ("tool_target_is_remote", 0),
        ("tool_target_is_remote", None),
        ("tool_target_is_remote", "false"),
        ("workspace_cwd", ""),
        ("workspace_cwd", None),
        ("workspace_cwd", "."),
        # A directory below the event cwd: a relative patch path there names another file than the one judged.
        ("workspace_cwd", str(TOOLS / ".git")),
        ("workspace_cwd", str(TOOLS / "hooks")),
        ("workspace_cwd", str(TOOLS.parent)),
    ],
)
def test_a_remote_target_or_another_working_directory_is_refused(
    kind: str, field: str, bad: object
) -> None:
    cwd = str(TOOLS)
    call = event({"cwd": cwd})
    call["hook_event_name"] = kind
    policy = {"cwd": cwd, "thread_id": THREAD_A}
    guard.identity(call, policy, kind)
    with pytest.raises(ValueError, match=r"remote|workspace_cwd|plain text"):
        guard.identity({**call, field: bad}, policy, kind)
