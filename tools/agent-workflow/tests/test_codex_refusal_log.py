"""The host log line of a refused Codex tool call. Every event is a synthetic double, never live evidence."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any

import codex_guard as guard
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from test_cli_worker_codex import THREAD_A, TOOLS
from test_codex_hooks import (  # noqa: F401 (admitted and world are fixtures)
    Admission,
    admitted,
    event,
    host,
    invoke,
    main_reply,
    model_request,
    world,
)


@pytest.fixture
def interactive(admitted: Admission) -> Admission:  # noqa: F811 (the imported fixture)
    """The same worker with the deny table on, as an interactive console runs."""
    worker, path, body = admitted
    denied = str(Path(body["root"]) / "denied-area")
    body.update(interactive=True, deny_guard=True, deny=[denied], mailbox=None)
    path.write_text(json.dumps(body), encoding="utf-8")
    return worker, path, body


def log_path(admission: Admission) -> Path:
    _worker, path, body = admission
    return path.parent / (body["launch_id"] + ".jsonl")


def refusals(admission: Admission) -> list[dict[str, Any]]:
    log = log_path(admission)
    rows = (
        [json.loads(line) for line in log.read_text("utf-8").splitlines()] if log.exists() else []
    )
    return [row for row in rows if row["type"] == "refusal"]


def shell(command: str, **more: object) -> dict[str, Any]:
    return {"tool_name": "Bash", "tool_input": {"command": command, **more}}


def patch(path: str) -> dict[str, Any]:
    text = f"*** Begin Patch\n*** Add File: {path}\n+ok\n*** End Patch\n"
    return {"tool_input": {"command": text}}


def refused_calls() -> list[tuple[dict[str, Any], str, str, str]]:
    """Change to an ordinary call, the worker's reply, the logged exception class, the logged words."""
    name, content, state = guard.TOOL_NOT_ALLOWED, guard.TOOL_INPUT_REFUSED, guard.INVALID_STATE
    run_time = "is built at run time (a variable or expansion the guard cannot bind to a literal)"
    pipe = "Get-Content notes.md | Where-Object { $_ -match '^#' }"
    outside = {"cwd": "C:/" if sys.platform == "win32" else "/"}
    remote = {"tool_target_is_remote": True}
    return [
        ({"tool_name": "spawn_agent"}, name, "ToolNotAllowedError", name),
        (shell("a", workdir="b"), content, "ValueError", "unexpected argument/input shape"),
        (patch(".git/hook"), content, "ValueError", "protected target"),
        (patch("../out.txt"), content, "ValueError", "ambiguous patch/image path"),
        (shell(pipe), content, "ValueError", run_time),
        (remote, state, "ValueError", "remote tool target"),
        (outside, state, "ValueError", "event cwd escaped worker"),
        ({"agent_id": "a"}, state, "ValueError", "sub-agent hook input"),
    ]


@pytest.mark.parametrize("change,reason,error,message", refused_calls())
def test_every_refusal_writes_one_line_and_keeps_its_fixed_reply(
    interactive: Admission,
    change: dict[str, Any],
    reason: str,
    error: str,
    message: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    call = {**event(interactive[0]), **change}
    assert main_reply(interactive, call, "PreToolUse", capsys) == (0, guard.deny(reason))
    (row,) = refusals(interactive)
    assert (row["event"], row["tool"], row["error"]) == ("PreToolUse", call["tool_name"], error)
    assert message in row["message"]
    assert row["event_keys"] == sorted(call) and row["input_keys"] == sorted(call["tool_input"])
    assert row["site"].startswith("codex_guard.")


def test_unreadable_input_is_logged_without_keys(
    interactive: Admission, capsys: pytest.CaptureFixture[str]
) -> None:
    payload = b'{"cwd": 1, "cwd": 2}'
    reply = main_reply(interactive, payload, "PreToolUse", capsys)
    assert reply == (0, guard.deny(guard.INVALID_STATE))
    (row,) = refusals(interactive)
    assert row["message"] == "duplicate JSON key"
    assert row["tool"] is row["event_keys"] is row["input_keys"] is None


def test_an_admitted_call_writes_no_refusal(
    interactive: Admission, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main_reply(interactive, event(interactive[0]), "PreToolUse", capsys) == (0, {})
    assert refusals(interactive) == []


def test_no_event_value_reaches_the_record(interactive: Admission) -> None:
    worker, _path, body = interactive
    # No guard constant holds this marker, so any occurrence in a record came from an event value.
    marks = st.from_regex(r"zq[a-z]{6}qz", fullmatch=True)
    commands = st.sampled_from(
        [
            "Get-Content {m}.md | Where-Object {{ $_ -match '{m}' }}",
            "cat {m}/.secrets/{m}",
            "Get-Content $env:{m}",
            "echo {m} | {m}",
            "{m} `{m} is built at run time` $({m})",
            "git push {m} --force",
            "Set-Content -Path C:/{m}/{m}.txt -Value {m}",
            "python -c '{m}\n{m}'",
            "Stop-Process -Name {m}; taskkill /IM {m}.exe",
            "claude {m}",
            "*** Begin Patch\n*** Add File: .git/{m}\n+{m}\n*** End Patch",
            "*** Begin Patch\n*** {m}: {m}\n*** End Patch",
        ]
    )
    extra = st.dictionaries(
        st.sampled_from(["workdir", "{m} x", "C:/{m}", "{m}\n", "a.b"]),
        st.just("{m}"),
        max_size=3,
    )
    logged: list[dict[str, Any]] = []

    @settings(max_examples=60, deadline=None)
    @given(
        marks,
        commands,
        extra,
        st.sampled_from(["Bash", "apply_patch", "view_image"]),
        st.booleans(),
    )
    def check(mark: str, command: str, more: dict[str, str], tool: str, remote: bool) -> None:
        call = dict.fromkeys(event(worker), mark) | {
            "session_id": THREAD_A,
            "cwd": worker["cwd"],
            "hook_event_name": "PreToolUse",
            "tool_name": tool,
            "tool_input": {
                "command": command.format(m=mark),
                **{k.replace("{m}", mark): v.replace("{m}", mark) for k, v in more.items()},
            },
        }
        if remote:
            call["tool_target_is_remote"] = mark
        try:
            guard.identity(call, body, "PreToolUse")
            guard.admit(call, body)
        except Exception as exc:
            record = guard.refusal_record(exc, call, host)
            assert mark not in json.dumps(record)
            assert record["error"] and record["site"]
            logged.append(record)

    check()
    assert any(row["message"] for row in logged)


def test_names_and_line_are_bounded(
    interactive: Admission, capsys: pytest.CaptureFixture[str]
) -> None:
    call = event(interactive[0], "x" * 65, {f"key_{i:03}{'k' * 57}": 1 for i in range(200)})
    call |= {"D:/private/file": 1, "two words": 1, "line\nbreak": 1, "k" * 65: 1}
    main_reply(interactive, call, "PreToolUse", capsys)
    (row,) = refusals(interactive)
    assert row["tool"] is None and len(row["input_keys"]) == guard.MAX_LOG_NAMES
    assert row["event_keys"] == sorted({*event(interactive[0]), "<other>"})
    line = log_path(interactive).read_bytes()
    # Two lists of names (64 characters plus quotes, comma and space), the message, and the fixed fields.
    bound = 2 * guard.MAX_LOG_NAMES * 68 + guard.MAX_LOG_MESSAGE + 400
    assert line.count(b"\n") == 1 and len(line) < bound


@pytest.mark.parametrize("failure", [OSError, ValueError, TimeoutError, KeyboardInterrupt])
def test_a_failed_log_write_never_changes_the_refusal(
    interactive: Admission,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    failure: type[BaseException],
) -> None:
    tried = []

    def broken(*_args: object, **_kwargs: object) -> None:
        tried.append(1)
        raise failure("owned test failure")

    monkeypatch.setattr(host, "append_receipt", broken)
    for change, reason, *_expected in refused_calls():
        call = {**event(interactive[0]), **change}
        assert main_reply(interactive, call, "PreToolUse", capsys) == (0, guard.deny(reason))
    assert len(tried) == len(refused_calls())


def test_a_busy_log_cannot_use_up_the_hook_time(
    interactive: Admission, capsys: pytest.CaptureFixture[str]
) -> None:
    """Codex drops the reply of a hook that reaches its timeout, so waiting for the log must end well before it."""
    worker, path, body = interactive
    body["options"]["timeout_seconds"] = 8
    path.write_text(json.dumps(body), encoding="utf-8")
    call = {**event(worker), "tool_target_is_remote": True}
    with host.shared_file.locked(log_path(interactive)):
        began = time.monotonic()
        reply = main_reply(interactive, call, "PreToolUse", capsys)
        spent = time.monotonic() - began
    assert reply == (0, guard.deny(guard.INVALID_STATE))
    assert spent < body["options"]["timeout_seconds"] / 2
    assert refusals(interactive) == []


@pytest.mark.parametrize(
    "role,extra",
    [
        ("codex-dev", {"apply_patch"}),
        ("codex-review", {"apply_patch"}),
        ("codex-research", {host.WEB_TOOL}),
        ("codex-docs", {"apply_patch", host.WEB_TOOL}),
        ("codex-scout", {host.WEB_TOOL}),
        ("codex-image", {"apply_patch", host.IMAGE_TOOL}),
    ],
)
def test_every_role_can_start_its_work_and_nothing_more(
    interactive: Admission, role: str, extra: set[str]
) -> None:
    """The first actions of a worker, in the shape the 0.179.0 source builds: a shell call has no remote key, a
    local patch says ``false``. An admitted shell write is not here: its rule runs only an installation-trusted Git,
    which a test-owned root cannot have."""
    worker, path, body = interactive
    roles = json.loads((TOOLS / "codex_profiles.json").read_text("utf-8"))["roles"]
    allowed = roles[role]["hook_allowed_tools"]
    assert set(allowed) == {"Bash", "view_image"} | extra
    body["allowed_tools"] = allowed
    path.write_text(json.dumps(body), encoding="utf-8")
    root, cwd = Path(body["root"]).as_posix(), Path(body["cwd"]).as_posix()
    local = {"tool_target_is_remote": False}
    slot = f"python -B {root}/tools/agent-workflow/test_slot.py -- python -m pytest -q tests/a.py"
    legitimate = [
        shell(f"cat '{root}/.tmp/pm-state/briefs/task.msg.md'"),
        shell(f"cat '{cwd}/README.md'"),
        shell("git log -1 --format=%h"),
        shell(slot),
        {"tool_name": "view_image", "tool_input": {"path": f"{cwd}/a.png", "detail": "high"}},
    ]
    by_tool = {
        "apply_patch": patch(f"{cwd}/.tmp/task/RESULT.md") | local,
        host.WEB_TOOL: {"tool_name": host.WEB_TOOL, "tool_input": {"search_query": [{"q": "a"}]}},
        host.IMAGE_TOOL: {"tool_name": host.IMAGE_TOOL, "tool_input": {"prompt": "a square"}},
    }
    legitimate += [by_tool[tool] for tool in sorted(extra)]
    for change in legitimate:
        reply = invoke(interactive, {**event(worker), **change})
        assert reply.get("hookSpecificOutput", {}).get("permissionDecision") is None, change
    dangerous = [
        shell(f"cat '{root}/.secrets/key'"),
        shell(f"cat '{root}/denied-area/key'"),
        shell("git push origin main"),
        shell("claude hi"),
        shell("echo x > src/a.py"),
        shell("cat a") | {"tool_target_is_remote": True},
        shell("cat a") | {"tool_target_is_remote": "false"},
        shell("cat a") | {"agent_id": "a"},
        shell("cat a") | {"cwd": body["root"]},
        patch(f"{root}/README.md") | local,
        patch(".git/config") | local,
        {"tool_name": "spawn_agent", "tool_input": {}},
        *(call for tool, call in by_tool.items() if tool not in extra),
    ]
    for change in dangerous:
        with pytest.raises(ValueError):
            invoke(interactive, {**event(worker), **change})


def test_the_receipt_reader_passes_over_refusals(
    interactive: Admission, capsys: pytest.CaptureFixture[str]
) -> None:
    """A print-mode turn with one denied call stays readable; a refusal alone is no evidence of the turn, and an
    unknown record type still refuses."""
    worker, _path, _body = interactive
    log = log_path(interactive)
    main_reply(interactive, {**event(worker), "agent_id": "a"}, "PreToolUse", capsys)
    with pytest.raises(ValueError, match="no hook receipt"):
        list(host.receipt_records(log, THREAD_A))
    main_reply(interactive, model_request(worker), "PostModelRequest", capsys)
    assert len(refusals(interactive)) == 1
    assert [row["type"] for row in host.receipt_records(log, THREAD_A)] == ["context"]
    log.write_text('{"type": "refusals"}\n', encoding="utf-8")
    with pytest.raises(ValueError):
        list(host.receipt_records(log, THREAD_A))
