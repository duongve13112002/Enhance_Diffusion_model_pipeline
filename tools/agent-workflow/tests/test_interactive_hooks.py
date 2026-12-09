"""Interactive-worker hooks (task cliint): tool_guard --deny-guard, deny_guard.py, worker_chat.py, agy_interactive_guard.py
and the Codex interactive policy, guard and Stop delivery. Every event and CLI here is a labelled test double; no CLI
runs and no command executes."""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import agy_interactive_guard as aig
import deny_guard
import deny_paths
import guard_config as gc
import process_guard as pg
import pytest
import tool_guard as tg
import worker_chat
from hypothesis import given
from hypothesis import strategies as s

ROOT = gc.ROOT


@pytest.fixture
def fake_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "home"
    (home / ".codex").mkdir(parents=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    return home


def shell_event(
    monkeypatch: pytest.MonkeyPatch, command: str, cwd: Path, tool: str = "PowerShell"
) -> None:
    event = {"tool_name": tool, "tool_input": {"command": command}, "cwd": str(cwd)}
    monkeypatch.setattr(pg, "read_tool_event", lambda: event)


# --- tool_guard --deny-guard (Claude shells) -----------------------------------------------------------------------


def test_tool_guard_deny_is_opt_in(monkeypatch: pytest.MonkeyPatch, fake_home: Path) -> None:
    """Print mode (no flag) is unchanged; the interactive flag refuses the deny roots."""
    shell_event(monkeypatch, f"Get-Content {(fake_home / '.codex' / 'auth.json').as_posix()}", ROOT)
    assert tg.main(["--git-mode", "worker"]) == 0
    assert tg.main(["--git-mode", "worker", "--deny-guard"]) == 2


def test_tool_guard_deny_extra_and_runtime_paths(
    monkeypatch: pytest.MonkeyPatch, fake_home: Path, tmp_path: Path
) -> None:
    extra = tmp_path / "policy-dir"
    shell_event(monkeypatch, f"Set-Content -Path {extra.as_posix()}/p.json -Value x", ROOT)
    assert tg.main(["--git-mode", "worker", "--deny-guard"]) == 0
    assert tg.main(["--git-mode", "worker", "--deny-guard", "--deny-extra", str(extra)]) == 2
    shell_event(monkeypatch, "Get-Content $env:USERPROFILE/x", ROOT)
    assert tg.main(["--git-mode", "worker", "--deny-guard"]) == 2
    shell_event(monkeypatch, "git status --short", ROOT)
    assert tg.main(["--git-mode", "worker", "--deny-guard"]) == 0


@pytest.mark.parametrize(
    "args",
    [
        ["--git-mode", "pm", "--deny-guard"],
        ["--git-mode", "worker", "--nested-only", "--deny-guard"],
        ["--git-mode", "worker", "--deny-extra", "/abs"],
        ["--git-mode", "worker", "--deny-guard", "--deny-extra", "relative/path"],
    ],
)
def test_tool_guard_deny_flag_refusals(monkeypatch: pytest.MonkeyPatch, args: list[str]) -> None:
    shell_event(monkeypatch, "git status", ROOT)
    with pytest.raises((SystemExit, ValueError)):
        tg.parse_args(args)
    assert tg.main(args) == 2


def test_tool_guard_deny_check_crash_fails_closed(
    monkeypatch: pytest.MonkeyPatch, fake_home: Path
) -> None:
    """The deny section's trigger matches every command, so a crash of the check blocks instead of warning."""
    shell_event(monkeypatch, "git status", ROOT)

    def crash(*_a: Any, **_k: Any) -> list[str]:
        raise RuntimeError("synthetic classifier crash")

    monkeypatch.setattr(tg, "_crash_log", lambda *_a: None)
    monkeypatch.setattr(deny_paths, "check_shell", crash)
    assert tg.main(["--git-mode", "worker", "--deny-guard"]) == 2
    assert tg.main(["--git-mode", "worker"]) == 0  # print mode never runs the deny check


def test_tool_guard_deny_policy_error_blocks(
    monkeypatch: pytest.MonkeyPatch, fake_home: Path
) -> None:
    shell_event(monkeypatch, "git status", ROOT)

    def broken(*_a: Any, **_k: Any) -> Any:
        raise OSError("synthetic")

    monkeypatch.setattr(tg, "deny_policy", broken)
    assert tg.main(["--git-mode", "worker", "--deny-guard"]) == 2


# --- deny_guard.py (Claude non-shell tools) ------------------------------------------------------------------------


def file_event(
    monkeypatch: pytest.MonkeyPatch, tool: str, tool_input: object, cwd: object = None
) -> None:
    event = {"tool_name": tool, "tool_input": tool_input, "cwd": str(ROOT) if cwd is None else cwd}
    monkeypatch.setattr(pg, "read_tool_event", lambda: event)


def test_deny_guard_file_tools(monkeypatch: pytest.MonkeyPatch, fake_home: Path) -> None:
    file_event(monkeypatch, "Read", {"file_path": str(ROOT / "README.md")})
    assert deny_guard.main([]) == 0
    file_event(monkeypatch, "Read", {"file_path": str(ROOT / ".secrets" / "x")})
    assert deny_guard.main([]) == 2
    file_event(monkeypatch, "Glob", {"pattern": "**/*.py", "path": str(ROOT / "src")})
    assert deny_guard.main([]) == 0
    file_event(monkeypatch, "Grep", {"pattern": ".secrets", "path": str(ROOT / "src")})
    assert deny_guard.main([]) == 0  # Grep.pattern is content, not a path
    file_event(
        monkeypatch,
        "Edit",
        {"file_path": str(fake_home / ".codex" / "config.toml"), "old_string": "a"},
    )
    assert deny_guard.main([]) == 2
    file_event(monkeypatch, "SomeFutureTool", {"nested": [{"target": "~/.codex/auth.json"}]})
    assert deny_guard.main([]) == 2  # key-agnostic (decision 913)


def test_deny_guard_skips_shells_and_fails_closed(
    monkeypatch: pytest.MonkeyPatch, fake_home: Path
) -> None:
    file_event(monkeypatch, "Bash", {"command": "cat .secrets/x"})
    assert deny_guard.main([]) == 0  # tool_guard --deny-guard owns shells
    file_event(monkeypatch, "Read", {"file_path": "x"}, cwd="relative")
    assert deny_guard.main([]) == 2
    file_event(monkeypatch, "Read", {"file_path": "x"})
    assert deny_guard.main(["--deny-extra", "relative"]) == 2

    def broken() -> Any:
        raise ValueError("unreadable event")

    monkeypatch.setattr(pg, "read_tool_event", broken)
    assert deny_guard.main([]) == 2


def test_deny_guard_extra_path(
    monkeypatch: pytest.MonkeyPatch, fake_home: Path, tmp_path: Path
) -> None:
    target = tmp_path / "protected" / "state.json"
    file_event(monkeypatch, "Write", {"file_path": str(target), "content": "x"})
    assert deny_guard.main([]) == 0
    assert deny_guard.main(["--deny-extra", str(target.parent)]) == 2


def test_deny_guard_mode_override(
    monkeypatch: pytest.MonkeyPatch, fake_home: Path, tmp_path: Path
) -> None:
    """Non-default override: a config with `mode: warn` admits; `off` admits; a missing section refuses at load."""
    cfg = json.loads(
        (ROOT / "tools" / "agent-workflow" / "guard_config.json").read_text(encoding="utf-8")
    )
    file_event(monkeypatch, "Read", {"file_path": str(ROOT / ".secrets" / "x")})
    for mode in ("warn", "off"):
        cfg["deny_guard"]["mode"] = mode
        path = tmp_path / f"guard-{mode}.json"
        path.write_text(json.dumps(cfg), encoding="utf-8")
        assert deny_guard.main(["--config", str(path)]) == 0
    del cfg["deny_guard"]
    path = tmp_path / "guard-missing.json"
    path.write_text(json.dumps(cfg), encoding="utf-8")
    assert deny_guard.main(["--config", str(path)]) == 2


@pytest.mark.parametrize(
    "field,value",
    [
        ("mode", "maybe"),
        ("deny_names", []),
        ("deny_names", ["a/b"]),
        ("home_dirs", ["/abs"]),
        ("root_paths", ["../up"]),
        ("extra_deny_paths", [""]),
        ("extra_deny_paths", [3]),
        ("content_keys", ["bad key"]),
        ("max_tokens", 0),
        ("max_depth", -1),
        ("unknown", 1),
    ],
)
def test_deny_guard_config_refusals(field: str, value: object) -> None:
    cfg = json.loads(
        (ROOT / "tools" / "agent-workflow" / "guard_config.json").read_text(encoding="utf-8")
    )
    cfg["deny_guard"][field] = value
    with pytest.raises((ValueError, SystemExit)):
        gc.validate(cfg)


# --- worker_chat.py (Claude Stop / UserPromptSubmit) ---------------------------------------------------------------


def chat_args(tmp_path: Path, event: str = "Stop") -> list[str]:
    return [
        "--event",
        event,
        "--inbox-dir",
        str(tmp_path / "inbox"),
        "--state-file",
        str(tmp_path / "state.json"),
    ]


def test_worker_chat_stop_delivers_once_then_idle(tmp_path: Path) -> None:
    (tmp_path / "inbox").mkdir()
    (tmp_path / "inbox" / "sess-1.md").write_text("please also run ruff", encoding="utf-8")
    raw = json.dumps({"session_id": "sess-1", "stop_hook_active": False})
    out = worker_chat.run(chat_args(tmp_path), raw)
    assert out["decision"] == "block" and "please also run ruff" in out["reason"]
    assert json.loads((tmp_path / "state.json").read_text(encoding="utf-8"))["state"] == "busy"
    assert worker_chat.run(chat_args(tmp_path), raw) == {}
    assert json.loads((tmp_path / "state.json").read_text(encoding="utf-8"))["state"] == "idle"
    assert not list(
        (tmp_path / "inbox").glob("*.md")
    )  # claimed; only the shared mutex sidecar stays


def test_worker_chat_prompt_submit_marks_busy(tmp_path: Path) -> None:
    raw = json.dumps({"session_id": "sess-1"})
    assert worker_chat.run(chat_args(tmp_path, "UserPromptSubmit"), raw) == {}
    assert json.loads((tmp_path / "state.json").read_text(encoding="utf-8"))["state"] == "busy"


def test_worker_chat_never_blocks_on_its_own_error(tmp_path: Path) -> None:
    assert worker_chat.run(chat_args(tmp_path), "not json") == {}
    assert json.loads((tmp_path / "state.json").read_text(encoding="utf-8"))["state"] == "error"
    with pytest.raises(ValueError, match="absolute"):
        worker_chat.run(["--event", "Stop", "--inbox-dir", "rel", "--state-file", "rel"], "{}")


def test_worker_chat_session_sanitized(tmp_path: Path) -> None:
    (tmp_path / "inbox").mkdir()
    (tmp_path / "inbox" / "a_b.md").write_text("hello", encoding="utf-8")
    out = worker_chat.run(chat_args(tmp_path), json.dumps({"session_id": "a/b"}))
    assert "hello" in out["reason"]


def test_worker_chat_permission_prompt_is_recorded_beside_the_state(tmp_path: Path) -> None:
    """Fix round 4: the Notification hook (matcher permission_prompt) records the prompt; the turn state stays."""
    raw = json.dumps({"session_id": "s1", "hook_event_name": "Notification", "notification_type": "permission_prompt",
                      "message": "Claude needs your permission to use Bash" + "x" * 500,
                      "transcript_path": str(tmp_path / "t.jsonl")})  # fmt: skip
    assert worker_chat.run(chat_args(tmp_path, "Notification"), raw) == {}
    record = json.loads((tmp_path / "permission.json").read_text(encoding="utf-8"))
    assert record["state"] == "permission_prompt" and record["transcript"].endswith("t.jsonl")
    assert (
        len(record["message"]) == worker_chat.MAX_MESSAGE and "+" in record["at"]
    ) or "-" in record["at"][19:]
    assert not (tmp_path / "state.json").exists()
    other = json.dumps(
        {"session_id": "s1", "notification_type": "idle_prompt", "message": "waiting"}
    )
    (tmp_path / "permission.json").unlink()
    assert worker_chat.run(chat_args(tmp_path, "Notification"), other) == {}
    assert not (tmp_path / "permission.json").exists()


# --- hook failure semantics (fix round 4, PM addendum 2 item 1) ------------------------------------------------------


def test_process_guard_crash_while_classifying_blocks(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Claude Code runs the call on any exit code but 2: a crash must block, never exit 1."""
    monkeypatch.setattr(
        pg, "read_tool_event", lambda: {"tool_name": "Bash", "tool_input": {"command": "ls"}}
    )

    def boom(command: str, tool: str) -> str:
        raise RuntimeError("classifier bug")

    monkeypatch.setattr(pg, "classify", boom)
    assert pg.main() == 2
    assert "cannot be classified (RuntimeError)" in capsys.readouterr().err


def test_tool_guard_crash_blocks_unless_pm(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(argv: list[str]) -> int:
        raise KeyError("evaluate bug")

    monkeypatch.setattr(tg, "main", boom)
    assert tg.entry(["--git-mode", "worker"]) == 2
    with pytest.raises(KeyError):
        tg.entry(["--git-mode", "pm"])  # the PM's own session keeps the traceback


def test_deny_guard_crash_blocks(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(argv: list[str] | None, root: Path) -> list[str]:
        raise TypeError("scan bug")

    monkeypatch.setattr(deny_guard, "decide", boom)
    assert deny_guard.main([]) == 2


def test_guard_imports_fail_closed_under_main() -> None:
    """Each Claude/agy PreToolUse guard turns an import failure into a block (exit 2), not a traceback (exit 1)."""
    hooks = Path(pg.__file__).resolve().parent
    for name in ("process_guard.py", "tool_guard.py", "deny_guard.py", "agy_interactive_guard.py"):
        text = (hooks / name).read_text(encoding="utf-8")
        assert "import failed" in text and "SystemExit(2)" in text, name


# --- agy_interactive_guard.py --------------------------------------------------------------------------------------


@pytest.fixture
def agy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake_home: Path
) -> Iterator[dict[str, Any]]:
    """A policy directory inside the project root (the guard refuses one outside) with one worker policy."""
    policy_dir = ROOT / ".tmp" / "cliint" / "tmp" / f"agy-{uuid.uuid4().hex[:8]}"
    policy_dir.mkdir(parents=True)
    launch = uuid.uuid4().hex
    cwd = ROOT
    policy = {
        "schema": aig.POLICY_SCHEMA,
        "launch": launch,
        "worker": "w1",
        "cwd": str(cwd),
        "allowed_tools": ["run_command", "read_file", "write_file"],
        "command_tools": {"run_command": "CommandLine"},
        "deny": [str(tmp_path / "extra-denied")],
        "nested_agent": {
            "nested_agent_programs": ["claude", "codex", "agy"],
            "match_scope": "launch",
            "nested_agent_exemptions": ["search_pattern"],
        },
        "max_input_bytes": 65536,
        "receipts": str(policy_dir / f"{launch}.receipts.jsonl"),
    }
    path = policy_dir / f"{launch}.json"
    path.write_text(json.dumps(policy), encoding="utf-8")
    monkeypatch.setenv(aig.POLICY_ENV, str(path))
    yield {
        "dir": policy_dir,
        "path": path,
        "policy": policy,
        "home": fake_home,
        "extra": tmp_path / "extra-denied",
    }
    for child in policy_dir.iterdir():
        child.unlink()
    policy_dir.rmdir()


def agy_call(
    agy: dict[str, Any], tool: str, args: dict[str, Any], event: str = "pre"
) -> tuple[dict[str, str], int]:
    payload = {
        "conversationId": "conv-12345678",
        "toolCall": {"id": "c1", "name": tool, "args": args},
    }
    argv = ["--policy-dir", str(agy["dir"]), "--deny-exit", "7", "--event", event]
    return aig.run(argv, json.dumps(payload).encode("utf-8"))


def test_agy_guard_judges_relative_paths_from_the_agy_process_cwd_too(
    agy: dict[str, Any], tmp_path: Path
) -> None:
    """PM addendum 1 item 1: the hook `cwd` is agy's process cwd (the trusted folder), not the `--add-dir`. A
    relative path is judged against it as well as the worktree (policy cwd)."""
    argv = ["--policy-dir", str(agy["dir"]), "--deny-exit", "7", "--event", "pre"]

    def call(
        args: dict[str, Any], tool: str = "read_file", **extra: Any
    ) -> tuple[dict[str, str], int]:
        payload = {
            "conversationId": "c",
            "toolCall": {"id": "c1", "name": tool, "args": args},
            **extra,
        }
        return aig.run(argv, json.dumps(payload).encode("utf-8"))

    relative = {"AbsolutePath": "extra-denied/x"}
    assert call(relative) == ({"decision": "allow"}, 0)  # from the worktree it names nothing denied
    out, code = call(relative, cwd=str(tmp_path))
    assert code == 7 and out["decision"] == "deny"
    out, code = call(
        {"CommandLine": "Get-Content extra-denied/x"}, "run_command", cwd=str(tmp_path)
    )
    assert code == 7 and out["decision"] == "deny"
    out, code = call(relative, cwd="relative/dir")
    assert code == 7 and "not an absolute path" in out["reason"]


def test_agy_guard_admits_and_records(agy: dict[str, Any]) -> None:
    out, code = agy_call(agy, "read_file", {"AbsolutePath": str(ROOT / "README.md")})
    assert (out, code) == ({"decision": "allow"}, 0)
    out, code = agy_call(
        agy, "run_command", {"CommandLine": "git status --short", "WaitMsBeforeAsync": 5}
    )
    assert code == 0
    rows = [
        json.loads(x)
        for x in Path(agy["policy"]["receipts"]).read_text(encoding="utf-8").splitlines()
    ]
    assert [r["decision"] for r in rows] == ["allow", "allow"]
    assert rows[0]["conversation_id"] == "conv-12345678"
    assert agy_call(agy, "read_file", {}, event="post") == ({}, 0)


@pytest.mark.parametrize(
    "tool,args",
    [
        ("read_file", {"AbsolutePath": str(ROOT / ".secrets" / "x")}),
        ("write_file", {"TargetFile": "~/.gemini/settings.json", "CodeContent": "x"}),
        ("run_command", {"CommandLine": "Get-Content .secrets/README.md"}),
        ("run_command", {"CommandLine": "Get-Content $env:USERPROFILE/.gemini/x"}),
        ("run_command", {"CommandLine": "powershell"}),
        ("run_command", {"CommandLine": "codex exec hi"}),
        ("run_command", {"CommandLine": "Stop-Process -Name python"}),
        ("run_command", {"Other": "x"}),
        ("browser_open", {"url": "https://example.invalid"}),
    ],
)
def test_agy_guard_denies(agy: dict[str, Any], tool: str, args: dict[str, Any]) -> None:
    out, code = agy_call(agy, tool, args)
    assert code == 7 and out["decision"] == "deny", out


def test_agy_guard_extra_deny(agy: dict[str, Any]) -> None:
    out, code = agy_call(agy, "read_file", {"AbsolutePath": str(agy["extra"] / "f")})
    assert code == 7 and "denied" in out["reason"]


def test_agy_command_shells_follow_the_platform() -> None:
    """Fix round 6 (denyprobe c2): PowerShell is measured only on Windows; elsewhere both grammars judge."""
    assert aig.command_shells("win32") == ("PowerShell",)
    assert aig.command_shells("linux") == ("Bash", "PowerShell")
    assert aig.command_shells("darwin") == ("Bash", "PowerShell")


@pytest.mark.parametrize(
    "template",
    [
        "echo \\' ; cd {d}; cat extra-denied/x ; echo \\'",
        'echo \\" ; cd {d}; cat extra-denied/x ; echo \\"',
        'echo "\\"" ; cd {d}; cat extra-denied/x ; echo "x"',
    ],
)
def test_agy_bash_command_hidden_by_powershell_quoting_refused_off_windows(
    agy: dict[str, Any], monkeypatch: pytest.MonkeyPatch, template: str
) -> None:
    """denyprobe c2 verbatim shapes: PowerShell reads `\\'` as a quote and hides the `cd`, bash runs it."""
    command = template.format(d=agy["extra"].parent.as_posix())
    monkeypatch.setattr(aig, "command_shells", lambda platform=None: ("PowerShell",))
    assert agy_call(agy, "run_command", {"CommandLine": command}) == ({"decision": "allow"}, 0)
    monkeypatch.setattr(aig, "command_shells", lambda platform=None: ("Bash", "PowerShell"))
    out, code = agy_call(agy, "run_command", {"CommandLine": command})
    assert code == 7 and out["decision"] == "deny", out


@pytest.mark.parametrize("problem", ["no-env", "outside", "bad-name", "schema", "launch", "link"])
def test_agy_guard_policy_selection_fails_closed(
    agy: dict[str, Any], monkeypatch: pytest.MonkeyPatch, tmp_path: Path, problem: str
) -> None:
    path: Path = agy["path"]
    if problem == "no-env":
        monkeypatch.delenv(aig.POLICY_ENV)
    elif problem == "outside":
        other = tmp_path / path.name
        other.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
        monkeypatch.setenv(aig.POLICY_ENV, str(other))
    elif problem == "bad-name":
        monkeypatch.setenv(aig.POLICY_ENV, str(path.with_name("x.json")))
    elif problem == "schema":
        path.write_text(json.dumps({**agy["policy"], "schema": "other"}), encoding="utf-8")
    elif problem == "launch":
        path.write_text(json.dumps({**agy["policy"], "launch": "0" * 32}), encoding="utf-8")
    else:
        target = tmp_path / "target.json"
        target.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
        path.unlink()
        try:
            path.symlink_to(target)
        except OSError:
            pytest.skip("symlink creation not permitted on this host")
    out, code = agy_call(agy, "read_file", {"AbsolutePath": str(ROOT / "README.md")})
    assert code == 7 and out["decision"] == "deny"


def test_agy_guard_bad_input_denies(agy: dict[str, Any]) -> None:
    argv = ["--policy-dir", str(agy["dir"]), "--deny-exit", "7", "--event", "pre"]
    for data in (
        b"not json",
        b"[]",
        json.dumps({"toolCall": {"name": "read_file", "args": []}}).encode(),
    ):
        out, code = aig.run(argv, data)
        assert code == 7 and out["decision"] == "deny"
    out, code = aig.run(argv, b"x" * 70000)
    assert code == 7


@given(
    key=s.text(
        alphabet="abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ_", min_size=1, max_size=12
    )
)
def test_agy_guard_property_any_key_is_scanned(key: str) -> None:
    """Decision 913: a path under any argument key (a schema the guard has never seen) is still checked."""
    if key in ("CommandLine",):
        return
    pol = deny_paths.policy(
        gc.load()["deny_guard"], root=ROOT, cwd=ROOT, home=Path.home(), extra=(), launchers=()
    )
    assert deny_paths.check_tool_input("read_file", {key: ".secrets/x"}, ROOT, pol)


# --- Codex interactive policy, guard and Stop ----------------------------------------------------------------------


def test_codex_interactive_fields_only_for_interactive(tmp_path: Path) -> None:
    import codex_hooks as host

    worker: dict[str, Any] = {"codex": {"deny": [str(tmp_path / "d")]}}
    assert host.interactive_fields(worker, ROOT) == {}
    fields = host.interactive_fields({**worker, "interactive": {"mailbox": None}}, ROOT)
    assert fields == {
        "interactive": True,
        "deny_guard": True,
        "deny": [str(tmp_path / "d")],
        "mailbox": None,
    }
    with pytest.raises(ValueError):
        host.interactive_fields({**worker, "interactive": {"mailbox": None, "x": 1}}, ROOT)
    with pytest.raises(ValueError):
        host.interactive_fields(
            {"codex": {"deny": ["relative"]}, "interactive": {"mailbox": None}}, ROOT
        )
    with pytest.raises(ValueError):
        host.interactive_fields(
            {**worker, "interactive": {"mailbox": str(Path(ROOT.anchor) / "outside.md")}}, ROOT
        )


@pytest.mark.parametrize(
    "change",
    [
        {"interactive": True},
        {"interactive": True, "deny_guard": False, "deny": ["/x"], "mailbox": None},
        {"interactive": True, "deny_guard": True, "deny": [], "mailbox": None},
        {"interactive": True, "deny_guard": True, "deny": ["rel"], "mailbox": None},
        {"interactive": True, "deny_guard": True, "deny": ["/x"], "mailbox": "rel.md"},
    ],
)
def test_codex_guard_partial_interactive_policy_refused(change: dict[str, Any]) -> None:
    import codex_guard

    deny = [str(Path(ROOT.anchor) / "x") if p == "/x" else p for p in change.get("deny", [])]
    policy = {**change, **({"deny": deny} if "deny" in change else {})}
    with pytest.raises(ValueError):
        codex_guard.interactive_policy(policy, ROOT)
    codex_guard.interactive_policy({}, ROOT)  # print mode: no fields, accepted


def test_codex_guard_deny_policy_off_in_print_mode(tmp_path: Path) -> None:
    import codex_guard

    assert codex_guard.deny_policy({}, ROOT) is None
    codex_guard.deny_target(
        ".secrets/x", ROOT, {}
    )  # print mode: no deny check here (the sandbox owns it)


def test_codex_guard_deny_target_interactive(fake_home: Path, tmp_path: Path) -> None:
    import codex_guard

    policy = {
        "deny_guard": True,
        "root": str(ROOT),
        "options": {"guard_config": "tools/agent-workflow/guard_config.json"},
        "deny": [str(tmp_path / "lease")],
    }
    with pytest.raises(ValueError, match="denied"):
        codex_guard.deny_target(".secrets/x", ROOT, policy)
    with pytest.raises(ValueError, match="denied"):
        codex_guard.deny_target(str(tmp_path / "lease" / "t.json"), ROOT, policy)
    codex_guard.deny_target("src/a.py", ROOT, policy)


def test_codex_stop_delivers_mailbox_then_records_idle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import codex_guard

    mailbox = tmp_path / "iw-codex-w1.md"
    mailbox.write_text("check the docs too", encoding="utf-8")
    policy = {"interactive": True, "mailbox": str(mailbox), "launch_id": "a" * 32}
    event = {"stop_hook_active": False, "session_id": "thread-1", "turn_id": "t1"}
    monkeypatch.setattr(codex_guard, "_stop_checks", lambda *_a: {})
    out = codex_guard.stop(event, policy, tmp_path)
    assert out["decision"] == "block" and "check the docs too" in out["reason"]
    assert codex_guard.stop(event, policy, tmp_path) == {}
    rows = (tmp_path / ("a" * 32 + ".jsonl")).read_text(encoding="utf-8").splitlines()
    assert json.loads(rows[-1]) == {"type": "idle", "session_id": "thread-1", "turn_id": "t1"}


def test_codex_stop_print_mode_writes_no_idle_receipt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import codex_guard

    monkeypatch.setattr(codex_guard, "_stop_checks", lambda *_a: {})
    event = {"stop_hook_active": False, "session_id": "thread-1", "turn_id": "t1"}
    assert codex_guard.stop(event, {"launch_id": "b" * 32}, tmp_path) == {}
    assert not list(tmp_path.iterdir())


def test_codex_trust_files_cover_new_hook_imports() -> None:
    import codex_hooks as host

    assert "hooks/deny_paths.py" in host.TRUST_FILES and "hooks/ctx_nudge.py" in host.TRUST_FILES
