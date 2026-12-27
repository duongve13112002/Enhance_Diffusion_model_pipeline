"""interactive_worker.py (task cliint) CPU contract tests. No console, CLI, watcher or kill runs: `spawn`,
`spawn_watcher`, `kill_console`, `codex_queue`, memory and admission are labelled test doubles."""

from __future__ import annotations

import argparse
import copy
import datetime as dt
import functools
import json
import os
import shutil
import subprocess
import sys
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from conftest import make_link
from hypothesis import given
from hypothesis import strategies as st

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(TOOLS / "hooks"))
import pm_invariants  # noqa: E402

import cli_worker as cw  # noqa: E402
import interactive_worker as iw  # noqa: E402

SHIPPED = json.loads(iw.CONFIG.read_text(encoding="utf-8"))


@pytest.fixture
def area() -> Iterator[Path]:
    """A scratch folder inside the project root (registry and jobs must be root-relative under .tmp/)."""
    path = iw.ROOT / ".tmp" / "cliint" / "tmp" / f"iw-{uuid.uuid4().hex[:8]}"
    path.mkdir(parents=True)
    yield path
    shutil.rmtree(path)


def rel(path: Path) -> str:
    return path.relative_to(iw.ROOT).as_posix()


@pytest.fixture
def cfg(area: Path) -> dict[str, Any]:
    raw = copy.deepcopy(SHIPPED)
    raw["registry"] = rel(area / "iworkers.json")
    raw["jobs_dir"] = rel(area / "jobs")
    path = area / "interactive_workers.json"
    path.write_text(json.dumps(raw), encoding="utf-8")
    return iw.load_config(path)


@pytest.fixture
def doubles(monkeypatch: pytest.MonkeyPatch, area: Path) -> dict[str, Any]:
    """Labelled doubles for every side effect of start/chat/watch."""
    calls: dict[str, Any] = {"spawn": [], "killed": [], "queue": []}

    def spawn(command: list[str], cwd: Path, env: dict[str, str], flags: int) -> tuple[int, float]:
        calls["spawn"].append({"command": command, "cwd": cwd, "env": env, "flags": flags})
        return 4000 + len(calls["spawn"]), 1000.0 + len(calls["spawn"])

    monkeypatch.setattr(iw, "spawn", spawn)
    monkeypatch.setattr(iw, "spawn_watcher", lambda name: 99)
    monkeypatch.setattr(
        cw, "venv_python", lambda: "C:/venv/python.exe"
    )  # worktrees have no own .venv
    monkeypatch.setattr(cw, "own_start", lambda pid: 5.0)
    monkeypatch.setattr(iw, "free_memory_gib", lambda: (64.0, 64.0))
    monkeypatch.setattr(cw, "lint_gate", lambda *a: None)
    monkeypatch.setattr(cw, "load", lambda: {})
    monkeypatch.setattr(
        iw, "kill_console", lambda row: calls["killed"].append(row["console_pid"]) or True
    )
    monkeypatch.setattr(iw, "mailbox_dir", lambda: area / "mailboxes")
    state = {"console": cw.ALIVE}
    monkeypatch.setattr(iw, "console_state", lambda row: state["console"])
    calls["state"] = state
    return calls


def fake_plan(backend: str) -> Any:
    def plan(cfg: dict[str, Any], a: Any, job: Path, cwd: Path) -> dict[str, Any]:
        row: dict[str, Any] = {"binary": {"path": "C:/x/cli.exe", "sha256": "0" * 64}}
        if backend == "claude":
            row.update(session="sess-0001", state_file=str(job / "state.json"), cache_ttl="5m")
        if backend == "codex":
            row.update(
                receipts=str(job / "r.jsonl"),
                mailbox=None,
                thread=None,
                policy=str(job / "p.json"),
                codex={"hook_allowed_tools": ["Bash", "view_image"]},
            )
        if backend == "agy":
            row.update(
                receipts=str(job / "r.jsonl"),
                conversation=None,
                policy=str(job / "p.json"),
                env_allow=[],
            )
        return {
            "argv": ["C:/x/cli.exe", "--model", a.model or "m1"],
            "env": {"PATH": "x"},
            "launch_cwd": cwd,
            "model": a.model or "m1",
            "effort": "high",
            "timeout_minutes": 30,
            "wait_idle_minutes": 3.0,
            "row": row,
        }

    return plan


def start_args(area: Path, backend: str = "claude", name: str = "w1", **extra: Any) -> Any:
    brief = area / "brief.md"
    brief.write_text("[NEW TASK] brief", encoding="utf-8")
    base = {
        "backend": backend,
        "name": name,
        "role": "dev",
        "cwd": str(iw.ROOT),
        "brief": str(brief),
        "result": str(area / f"{name}.result.md"),
        "model": None,
        "effort": None,
        "task_file": None,
        "git_guard": "readonly",
        "mcp": "default",
        "codex_config": None,
        "codex_go": None,
        "agy_config": None,
        "lint_waive": None,
    }
    return argparse.Namespace(**{**base, **extra})


def registry(cfg: dict[str, Any]) -> dict[str, Any]:
    return iw.read_registry(iw.registry_path(cfg))


# --- configuration -------------------------------------------------------------------------------------------------


def test_shipped_config_validates() -> None:
    cfg = iw.load_config()
    assert cfg["max_busy"] == 4 and cfg["codex"]["sandbox"] == "danger-full-access"
    assert cfg["agy"]["trusted_cwd"] == ".tmp/cli-workers" and cfg["console"]["posix"] is None


def test_config_non_default_overrides(area: Path) -> None:
    raw = copy.deepcopy(SHIPPED)
    raw.update(max_busy=2, min_free_ram_gib=2.5, window_title_prefix="Other proj")
    raw["console"]["posix"] = ["xterm", "-e", "{script}"]
    raw["codex"]["chat"] = "mailbox"
    raw["claude"]["allowed_models"] = ["claude-sonnet-5-5"]
    raw["claude"]["permission_prompt_slack_seconds"] = 9
    raw["agy"].update(git_context_max_bytes=4096, git_context_timeout_seconds=2.5)
    path = area / "c.json"
    path.write_text(json.dumps(raw), encoding="utf-8")
    cfg = iw.load_config(path)
    assert cfg["claude"]["permission_prompt_slack_seconds"] == 9
    assert (
        cfg["agy"]["git_context_max_bytes"] == 4096
        and cfg["agy"]["git_context_timeout_seconds"] == 2.5
    )
    assert (
        cfg["max_busy"] == 2
        and cfg["console"]["posix"][2] == "{script}"
        and cfg["codex"]["chat"] == "mailbox"
    )
    with pytest.raises(iw.Refused, match="not allowed"):
        iw.check_model(cfg, "claude", "claude-opus-5-5")


@pytest.mark.parametrize(
    "path,value",
    [
        (("registry",), "/abs/reg.json"),
        (("registry",), "state/reg.json"),
        (("jobs_dir",), ".tmp/../x"),
        (("max_busy",), 0),
        (("max_busy",), True),
        (("min_free_ram_gib",), -1),
        (("window_title_prefix",), "bad'quote"),
        (("protected_paths",), []),
        (("protected_paths",), ["C:/abs"]),
        (("console", "windows"), "C:/Windows/powershell.exe"),
        (("console", "posix"), ["xterm", "-e"]),
        (("claude", "permission_mode"), "bypassPermissions"),
        (("claude", "safety_denied_tools"), ["Agent", "Agent"]),
        (("claude", "chat"), "queue"),
        (("claude", "permission_prompt_slack_seconds"), 0),
        (("claude", "permission_prompt_slack_seconds"), "5"),
        (("agy", "git_context_max_bytes"), 0),
        (("agy", "git_context_max_bytes"), 1.5),
        (("agy", "git_context_timeout_seconds"), -1),
        (("codex", "sandbox"), "dangerously-bypass"),
        (("codex", "approval"), "always"),
        (("codex", "allowed_models"), []),
        (("agy", "chat"), "mailbox"),
        (("agy", "idle_close_minutes"), 0),
        (("agy", "trusted_cwd"), "../outside"),
    ],
)
def test_config_refusals(area: Path, path: tuple[str, ...], value: object) -> None:
    raw = copy.deepcopy(SHIPPED)
    target = raw
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    file = area / "bad.json"
    file.write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(iw.Refused):
        iw.load_config(file)


@pytest.mark.parametrize(
    "missing", ["registry", "max_busy", "console", "claude", "protected_paths"]
)
def test_config_missing_or_unknown_field_refused(area: Path, missing: str) -> None:
    raw = copy.deepcopy(SHIPPED)
    del raw[missing]
    file = area / "bad.json"
    file.write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(iw.Refused):
        iw.load_config(file)
    raw = {**copy.deepcopy(SHIPPED), "unknown": 1}
    file.write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(iw.Refused):
        iw.load_config(file)
    raw = copy.deepcopy(SHIPPED)
    del raw["codex"]["approval"]
    file.write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(iw.Refused):
        iw.load_config(file)
    for section, key in (
        ("claude", "permission_prompt_slack_seconds"),
        ("agy", "git_context_max_bytes"),
    ):
        raw = copy.deepcopy(SHIPPED)
        del raw[section][key]
        file.write_text(json.dumps(raw), encoding="utf-8")
        with pytest.raises(iw.Refused, match=key):
            iw.load_config(file)


# --- console scripts -----------------------------------------------------------------------------------------------


def test_windows_script_contract(tmp_path: Path) -> None:
    argv = ["C:/x/codex.exe", "-c", 'hooks={"a"="b c"}', "prompt with 'quote'"]
    text = iw.windows_script(
        "Enhance_Diffusion:w1", argv, tmp_path, 1_800_000, tmp_path / "exit.json"
    )
    assert iw.ps_quote(subprocess.list2cmdline(argv[1:])) in text
    assert "WaitForExit(1800000)" in text and "taskkill.exe" in text and "/T /F /PID $p.Id" in text
    assert "WindowTitle = 'Enhance_Diffusion:w1'" in text and "UseShellExecute = $false" in text
    assert str(tmp_path / "exit.json") in text


def test_posix_script_contract(tmp_path: Path) -> None:
    text = iw.posix_script(
        ["/opt/claude", "--model", "m", "a b"], tmp_path, 1800, tmp_path / "exit.json"
    )
    assert "timeout --kill-after=30 1800 /opt/claude --model m 'a b'" in text
    assert text.startswith("#!/bin/sh")


def test_console_command_posix(
    cfg: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    with pytest.raises(iw.Refused, match="unsupported"):
        iw.console_command(cfg, tmp_path, "t", ["/bin/true"], tmp_path, 1)
    cfg["console"]["posix"] = ["xterm", "-T", "t", "-e", "{script}"]
    command, flags = iw.console_command(cfg, tmp_path, "t", ["/bin/true"], tmp_path, 1)
    assert command == ["xterm", "-T", "t", "-e", str(tmp_path / "start.sh")] and flags == 0


@pytest.mark.skipif(sys.platform != "win32", reason="Windows console shell lookup")
def test_console_command_windows(cfg: dict[str, Any], tmp_path: Path) -> None:
    command, flags = iw.console_command(cfg, tmp_path, "t", ["C:/x.exe", "a"], tmp_path, 2)
    assert command[0].lower().endswith("powershell.exe") and command[-1] == str(
        tmp_path / "start.ps1"
    )
    assert flags == iw.CREATE_NEW_CONSOLE


# --- argv builders -------------------------------------------------------------------------------------------------


def test_turn_argv_shapes(tmp_path: Path) -> None:
    assert iw.claude_turn(["c", "--model", "m"], "s1", False, "go") == [
        "c",
        "--model",
        "m",
        "--session-id",
        "s1",
        "--",
        "go",
    ]
    assert iw.claude_turn(["c"], "s1", True, "msg")[-4:] == ["--resume", "s1", "--", "msg"]
    assert iw.codex_turn(["x", "-m", "g"], tmp_path, None, "go") == [
        "x",
        "-m",
        "g",
        "-C",
        str(tmp_path),
        "go",
    ]
    assert iw.codex_turn(["x", "-m", "g"], tmp_path, "th-123456789", "msg") == [
        "x",
        "resume",
        "-m",
        "g",
        "th-123456789",
        "msg",
    ]
    assert iw.agy_turn(["a", "--mode", "auto"], None, "go") == ["a", "-i", "go", "--mode", "auto"]
    assert iw.agy_turn(["a"], "conv-1234567", "m")[-2:] == ["--conversation", "conv-1234567"]


def test_resume_needs_captured_identity() -> None:
    with pytest.raises(iw.Refused, match="thread"):
        iw.turn_argv(
            {"backend": "codex", "argv": ["x"], "cwd": "C:/w", "thread": None}, "m", resume=True
        )
    with pytest.raises(iw.Refused, match="conversation"):
        iw.turn_argv({"backend": "agy", "argv": ["x"], "conversation": None}, "m", resume=True)


# --- binaries ------------------------------------------------------------------------------------------------------


def test_native_binary_rules(tmp_path: Path) -> None:
    install = tmp_path / "install"
    install.mkdir()
    exe = install / ("tool.exe" if sys.platform == "win32" else "tool")
    exe.write_bytes(b"MZ\x90\x00")
    exe.chmod(0o755)
    found = iw.native_binary("tool", [str(install)], [tmp_path / "work"])
    assert Path(found["path"]) == exe and len(found["sha256"]) == 64
    (install / "shim.cmd").write_text("@echo off", encoding="utf-8")
    with pytest.raises(iw.Refused):
        iw.native_binary(str(install / "shim.cmd"), [str(install)], [])
    with pytest.raises(iw.Refused):
        iw.native_binary(str(exe), [str(tmp_path / "elsewhere")], [])
    script = install / "script"
    script.write_bytes(b"#!/bin/sh\n")
    with pytest.raises(iw.Refused):
        iw.native_binary(str(script), [str(install)], [])
    with pytest.raises(iw.Refused):
        iw.native_binary(str(exe), [str(install)], [install])  # overlaps a writable area
    nested = install / "node_modules" / "pkg" / "bin"
    nested.mkdir(parents=True)
    deep = nested / ("deep.exe" if sys.platform == "win32" else "deep")
    deep.write_bytes(b"MZ")
    deep.chmod(0o755)
    assert iw.native_binary("absent", [str(install)], [], ["node_modules/*/bin/deep*"])[
        "path"
    ] == str(deep)


def test_free_memory_reads_host() -> None:
    ram, commit = iw.free_memory_gib()
    assert ram > 0 and commit > 0


# --- start ---------------------------------------------------------------------------------------------------------


def test_start_registers_and_launches(
    cfg: dict[str, Any], area: Path, doubles: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(iw.PLANS, "claude", fake_plan("claude"))
    assert iw.start(cfg, start_args(area, model="claude-sonnet-5-5")) == 0
    row = registry(cfg)["w1"]
    assert row["state"] == "running" and row["console_pid"] == 4001 and row["watcher_pid"] == 99
    assert row["wait_idle_minutes"] == 3.0  # stored at start from the plan's role value
    assert (
        row["chat"] == "mailbox"
        and row["idle_close_minutes"] == 60
        and row["title"] == "Enhance_Diffusion:w1"
    )
    spawned = doubles["spawn"][0]
    assert spawned["env"] == {"PATH": "x"}
    env_names = json.loads((Path(row["job"]) / "env.json").read_text(encoding="utf-8"))
    assert env_names == ["PATH"]  # names only, never values


@pytest.mark.parametrize(
    "problem",
    ["result-exists", "cwd-outside", "relative", "duplicate", "capacity", "memory", "name"],
)
def test_start_refusals(
    cfg: dict[str, Any],
    area: Path,
    doubles: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    problem: str,
) -> None:
    monkeypatch.setitem(iw.PLANS, "claude", fake_plan("claude"))
    args = start_args(area)
    if problem == "result-exists":
        Path(args.result).write_text("stale", encoding="utf-8")
    elif problem == "cwd-outside":
        args.cwd = str(tmp_path.parent.parent.parent.parent)
        if Path(args.cwd).resolve().is_relative_to(iw.ROOT.resolve()):
            args.cwd = str(Path(iw.ROOT.anchor))
    elif problem == "relative":
        args.brief = "brief.md"
    elif problem == "duplicate":
        iw.start(cfg, start_args(area))
        args = start_args(area, name="w1")
        args.result = str(area / "other.result.md")
    elif problem == "capacity":
        monkeypatch.setattr(iw, "occupied", lambda cfg, data: 4)
    elif problem == "memory":
        monkeypatch.setattr(iw, "free_memory_gib", lambda: (2.0, 64.0))
    else:
        args.name = "bad name!"
    with pytest.raises(iw.Refused):
        iw.start(cfg, args)


def test_occupied_counts_both_registries(
    cfg: dict[str, Any], doubles: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    data = {
        k: {"state": v, "console_pid": 10 + i}
        for i, (k, v) in enumerate((("a", "running"), ("b", "idle"), ("c", "closed")))
    }
    entry = {"status": "busy", "backend": "claude", "launcher_pid": 1, "worker_pid": 2}
    monkeypatch.setattr(cw, "load", lambda: {"p": entry, "r": {"status": "retired"}})
    monkeypatch.setattr(cw, "entry_process_state", lambda e, role: (1, cw.ALIVE))
    assert iw.occupied(cfg, data) == 3
    monkeypatch.setattr(cw, "entry_process_state", lambda e, role: (1, cw.UNKNOWN))
    with pytest.raises(iw.Refused, match="identity unknown"):
        iw.occupied(cfg, data)
    monkeypatch.setattr(cw, "entry_process_state", lambda e, role: (1, cw.ALIVE))
    doubles["state"]["console"] = cw.UNKNOWN
    with pytest.raises(iw.Refused, match="console identity unknown"):
        iw.occupied(cfg, data)


def test_codex_needs_go_and_config(
    cfg: dict[str, Any], area: Path, doubles: dict[str, Any]
) -> None:
    with pytest.raises(iw.Refused, match="user go"):
        iw.codex_plan(cfg, start_args(area, "codex"), area, iw.ROOT)
    with pytest.raises(iw.Refused, match="codex-config"):
        iw.codex_plan(cfg, start_args(area, "codex", codex_go="go ahead"), area, iw.ROOT)


@pytest.mark.parametrize("pinned", ["0.0.1", "installed"])
def test_codex_console_plan_never_reads_or_compares_the_codex_version(
    cfg: dict[str, Any], area: Path, monkeypatch: pytest.MonkeyPatch, pinned: str
) -> None:
    """Only the print path (cli_worker) holds the version pin; every side effect here is a labelled double."""
    cb = cw.sibling("codex_backend")
    policy = area / "policy.json"
    policy.write_text(json.dumps({"launch_id": "1" * 32}), encoding="utf-8")
    cx = {
        "codex_version": pinned,
        "deny": [],
        "command": ["codex"],
        "install_dirs": [],
        "web_search": "disabled",
        "disabled_features": [],
        "venv_dir": str(area / ".venv"),
        "timeout_minutes": 30,
    }
    hooks = argparse.Namespace(
        prepare=lambda worker: policy, declaration=lambda *a: {}, toml=lambda table: "{}"
    )

    def no_version(*args: object, **kwargs: object) -> None:
        raise AssertionError("the console path must not read the Codex version")

    for name in ("identify_installed", "binary_gate"):
        monkeypatch.setattr(cb, name, no_version)
    role = {"wait_idle_minutes": 3}
    monkeypatch.setattr(cb, "load_codex_config", lambda path: {"roles": {"dev": role}})
    monkeypatch.setattr(cb, "resolve_worker", lambda *a: (dict(cx), "m-test", "high"))
    monkeypatch.setattr(cb, "hook_module", lambda: hooks)
    monkeypatch.setattr(cb, "child_env", lambda *a: {"PATH": "x"})
    monkeypatch.setattr(iw, "check_model", lambda cfg, backend, model: model)
    monkeypatch.setattr(
        iw, "native_binary", lambda *a, **k: {"path": "C:/c/codex.exe", "sha256": "1" * 64}
    )
    args = start_args(area, "codex", codex_go="go ahead", codex_config=str(area / "c.json"))
    plan = iw.codex_plan(cfg, args, area / "job", iw.ROOT)
    assert plan["argv"][0] == "C:/c/codex.exe" and "features.hooks=true" in plan["argv"]


# --- Claude plan ---------------------------------------------------------------------------------------------------


def test_claude_plan_hooks_and_flags(
    cfg: dict[str, Any], area: Path, doubles: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    profile = {
        "autocompact_window": 300000,
        "ctx_nudge": "off",
        "cache_ttl": "1h",
        "loop_warning": 0,
        "timeout_minutes": 240,
        "wait_idle_minutes": 7.5,
        "advisor": "off",
    }  # fmt: skip  (committed profiles say "off")
    monkeypatch.setattr(cw, "resolve_profile", lambda role: profile)
    monkeypatch.setattr(cw, "claude_runtime", lambda: {"command": "claude", "install_dirs": []})
    monkeypatch.setattr(
        iw, "native_binary", lambda *a, **k: {"path": "C:/c/claude.exe", "sha256": "1" * 64}
    )
    monkeypatch.setattr(cw, "claude_env", lambda cli, ttl, window: {"TTL": ttl, "W": str(window)})
    job = area / "job"
    job.mkdir()
    plan = iw.claude_plan(
        cfg, start_args(area, model="claude-sonnet-5-5", effort="high"), job, iw.ROOT
    )
    argv = plan["argv"]
    assert argv[argv.index("--permission-mode") + 1] == "auto"
    assert "--advisor" not in argv  # CLI 2.1.340 reads "--advisor off" as a model id and exits 1
    assert argv[argv.index("--disallowedTools") + 1] == ",".join(
        cfg["claude"]["safety_denied_tools"]
    )
    assert not any(a.startswith("--dangerously") for a in argv)
    settings = json.loads((job / "settings.json").read_text(encoding="utf-8"))
    flat = json.dumps(settings["hooks"])
    tool_guard = next(
        h
        for g in settings["hooks"]["PreToolUse"]
        for h in g["hooks"]
        if "tool_guard.py" in json.dumps(h)
    )
    assert "--deny-guard" in tool_guard["args"] and tool_guard["args"].count("--deny-extra") == len(
        cfg["protected_paths"]
    )
    assert any(
        g["matcher"] == "*" and "deny_guard.py" in json.dumps(g)
        for g in settings["hooks"]["PreToolUse"]
    )
    assert "ctx_nudge.py" in json.dumps(
        settings["hooks"]["PostToolUse"]
    )  # inbox hook even with ctx_nudge off
    assert (
        "worker_chat.py" in json.dumps(settings["hooks"]["Stop"])
        and "UserPromptSubmit" in settings["hooks"]
    )
    assert "process_guard.py" in flat
    assert any(".secrets" in d for d in settings["permissions"]["deny"])
    notification = settings["hooks"]["Notification"]
    assert notification[0]["matcher"] == "permission_prompt" and "--event" in json.dumps(
        notification
    )
    tools_rule = f"{cw.permission_path(iw.ROOT / 'tools/agent-workflow')}/**"
    venv_rule = f"{cw.permission_path(iw.ROOT / '.venv')}/**"
    for tool in (
        "Edit",
        "Write",
        "NotebookEdit",
    ):  # PM addendum 1 item 6: no worker rewrites its guard
        assert f"{tool}({tools_rule})" in settings["permissions"]["deny"]
        assert f"{tool}({venv_rule})" in settings["permissions"]["deny"]
    assert plan["env"] == {"TTL": "1h", "W": "300000"} and plan["timeout_minutes"] == 240
    assert plan["wait_idle_minutes"] == 7.5  # the role's value, not a source default
    # n7idle: every tool-running marker hook carries the job folder; Stop clears before it delivers chat.
    marks = [
        h["args"]
        for g in settings["hooks"]["PreToolUse"]
        for h in g["hooks"]
        if "--tool-mark" in h["args"]
    ]
    assert marks == [["-B", "-I", marks[0][2], "--job-dir", str(job), "--tool-mark", "start"]]
    assert marks[0][2].endswith("hooks/ctx_nudge.py")
    failure = settings["hooks"]["PostToolUseFailure"]
    assert failure[-1]["hooks"][0]["args"][-2:] == ["--tool-mark", "end"]
    stop = settings["hooks"]["Stop"][0]["hooks"]
    assert stop[0]["args"][-2:] == ["--tool-mark", "clear"] and "worker_chat.py" in json.dumps(
        stop[1]
    )
    nudge = [
        h["args"]
        for g in settings["hooks"]["PostToolUse"]
        for h in g["hooks"]
        if "ctx_nudge.py" in json.dumps(h)
    ]
    assert nudge and all(a[-2:] == ["--job-dir", str(job)] for a in nudge)
    with pytest.raises(iw.Refused):
        iw.claude_plan(cfg, start_args(area, model="m", effort="extreme"), job, iw.ROOT)


# --- agy plan pieces -----------------------------------------------------------------------------------------------


def agy_rt() -> dict[str, Any]:
    return {
        "hooks": {"deny_exit_code": 7, "timeout_seconds": 20, "hook_name": "project-worker", "max_input_bytes": 1024,
                  "policy_dir": ".tmp/pm-state/agy-hooks", "guard_config": "tools/agent-workflow/guard_config.json"},
        "acl": {"worktrees_dir": ".tmp/worktrees", "lease_dir": ".tmp/pm-state/worktree-turns"},
        "external_deny_paths": [], "extra_deny_paths": [], "read_only_paths": [], "venv_dir": ".venv",
        "qualification_file": "tools/agent-workflow/agy_qualification.json",
    }  # fmt: skip


def test_agy_hooks_file_shared_and_exact(
    cfg: dict[str, Any], area: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(iw, "venv_python", lambda: "C:/venv/python.exe")
    trusted = area / "trusted"
    target = iw.install_agy_hooks(cfg, agy_rt(), trusted)
    body = json.loads(target.read_text(encoding="utf-8"))
    command = body["project-worker"]["PreToolUse"][0]["hooks"][0]["command"]
    assert (
        "agy_interactive_guard.py" in command and "--deny-exit 7" in command and "w1" not in command
    )
    assert (
        iw.install_agy_hooks(cfg, agy_rt(), trusted) == target
    )  # second worker: same bytes accepted
    target.write_text("{}", encoding="utf-8")
    with pytest.raises(iw.Refused, match="reconcile"):
        iw.install_agy_hooks(cfg, agy_rt(), trusted)


def test_agy_settings_no_sandbox_and_protected(cfg: dict[str, Any]) -> None:
    settings = iw.agy_settings(agy_rt(), iw.ROOT, [iw.ROOT], iw.protected_paths(cfg))
    assert settings["enableTerminalSandbox"] is False
    deny = settings["permissions"]["deny"]
    assert any(".secrets" in d for d in deny) and any("iworkers" in d for d in deny)


def test_agy_env_selects_policy(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATH", "p")
    monkeypatch.setenv("SECRET_TOKEN_DOUBLE", "x")
    env = iw.agy_env(["PATH"], "C:/p/abc.json")
    assert env[iw.AGY_POLICY_ENV] == "C:/p/abc.json" and "SECRET_TOKEN_DOUBLE" not in env


# --- chat ----------------------------------------------------------------------------------------------------------


def started(
    cfg: dict[str, Any], area: Path, monkeypatch: pytest.MonkeyPatch, backend: str
) -> dict[str, Any]:
    monkeypatch.setitem(iw.PLANS, backend, fake_plan(backend))
    real = iw.write_git_context
    answers = {"status": (0, b" M a.py\n"), "log": (0, b"abc123 one\n"), "diff": (0, b"")}
    monkeypatch.setattr(  # labelled double: no real git in unit tests
        iw, "write_git_context", lambda cwd, name, agy: real(cwd, name, agy, run=FakeGit(answers))
    )
    iw.start(cfg, start_args(area, backend, codex_go="go" if backend == "codex" else None))
    return dict(registry(cfg)["w1"])


@pytest.mark.parametrize("backend", ["claude", "codex", "agy"])
def test_start_gives_the_shell_rule_to_every_codex_worker_only(
    cfg: dict[str, Any],
    area: Path,
    doubles: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    backend: str,
) -> None:
    prompts: list[str] = []
    real = iw.turn_argv

    def capture(row: dict[str, Any], prompt: str, *, resume: bool) -> list[str]:
        prompts.append(prompt)
        return real(row, prompt, resume=resume)

    monkeypatch.setattr(iw, "turn_argv", capture)
    started(cfg, area, monkeypatch, backend)
    assert [iw.codex_shell_rule() in prompt for prompt in prompts] == [backend == "codex"]
    assert ("Your shell guard" in prompts[0]) is (backend == "codex")


def chat_args(message: str = "also check docs", interrupt: bool = False) -> Any:
    return argparse.Namespace(name="w1", message=message, interrupt=interrupt)


def test_chat_busy_claude_uses_mailbox(
    cfg: dict[str, Any], area: Path, doubles: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    started(cfg, area, monkeypatch, "claude")
    assert iw.chat(cfg, chat_args("first")) == 0
    assert iw.chat(cfg, chat_args("second")) == 0
    text = (area / "mailboxes" / "sess-0001.md").read_text(encoding="utf-8")
    assert "first" in text and "second" in text and "---" in text
    assert len(doubles["spawn"]) == 1


def test_chat_idle_claude_resumes(
    cfg: dict[str, Any], area: Path, doubles: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    row = started(cfg, area, monkeypatch, "claude")
    Path(row["state_file"]).write_text(
        json.dumps({"state": "idle", "at": iw.stamp()}), encoding="utf-8"
    )
    monkeypatch.setattr(iw, "resume_env", lambda row: ({"PATH": "y"}, {}))
    assert iw.chat(cfg, chat_args("next step")) == 0
    assert doubles["killed"] == [4001]
    resumed = doubles["spawn"][1]
    script = Path(row["job"]) / ("start.ps1" if sys.platform == "win32" else "start.sh")
    if sys.platform == "win32":
        assert "--resume sess-0001 -- " in script.read_text(encoding="utf-8-sig")
    assert resumed["env"] == {"PATH": "y"}
    assert registry(cfg)["w1"]["console_pid"] == 4002 and not Path(row["state_file"]).exists()


def test_chat_codex_queue_after_thread_capture(
    cfg: dict[str, Any], area: Path, doubles: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    row = started(cfg, area, monkeypatch, "codex")
    with pytest.raises(iw.Refused, match="thread"):
        iw.chat(cfg, chat_args())
    Path(row["receipts"]).write_text(
        json.dumps({"type": "context", "thread_id": "019a-thread-0001"}) + "\n", encoding="utf-8"
    )
    seen: list[Any] = []

    def queue(row: dict[str, Any], message: str) -> Any:
        seen.append((row["thread"], message))
        return subprocess.CompletedProcess([], 0, "", "")

    monkeypatch.setattr(iw, "codex_queue", queue)
    assert iw.chat(cfg, chat_args("hi")) == 0
    assert (
        seen == [("019a-thread-0001", "hi")] and registry(cfg)["w1"]["thread"] == "019a-thread-0001"
    )
    monkeypatch.setattr(
        iw, "codex_queue", lambda row, m: subprocess.CompletedProcess([], 2, "", "unknown thread")
    )
    with pytest.raises(iw.Refused, match="rc=2"):
        iw.chat(cfg, chat_args("hi"))


def test_codex_queue_argv(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}

    def run(argv: list[str], **kw: Any) -> Any:
        captured.update(argv=argv, **kw)
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(subprocess, "run", run)
    iw.codex_queue(
        {"binary": {"path": "C:/c/codex.exe"}, "thread": "th-12345678", "cwd": "C:/w"}, "msg"
    )
    assert captured["argv"] == [
        "C:/c/codex.exe",
        "queue",
        "--thread",
        "th-12345678",
        "--message",
        "msg",
    ]
    assert captured["timeout"] == iw.QUEUE_TIMEOUT_SECONDS and "-c" not in captured["argv"]
    if sys.platform == "win32":
        assert captured["creationflags"] & iw.CREATE_NO_WINDOW  # no helper console from the watcher


def test_chat_busy_agy_needs_interrupt(
    cfg: dict[str, Any], area: Path, doubles: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    row = started(cfg, area, monkeypatch, "agy")
    context = iw.git_context_path(Path(row["cwd"]), "w1")
    assert " M a.py" in context.read_text(encoding="utf-8")  # addendum 4: written before the launch
    context.unlink()
    with pytest.raises(iw.Refused, match="interrupt"):
        iw.chat(cfg, chat_args())
    with pytest.raises(iw.Refused, match="conversation"):
        iw.chat(cfg, chat_args(interrupt=True))
    Path(row["receipts"]).write_text(
        json.dumps({"event": "pre", "conversation_id": "conv-12345678"}) + "\n", encoding="utf-8"
    )
    monkeypatch.setattr(iw, "resume_env", lambda row: ({}, {}))
    assert iw.chat(cfg, chat_args(interrupt=True)) == 0
    assert registry(cfg)["w1"]["conversation"] == "conv-12345678"
    assert context.is_file()  # refreshed before the resume


def test_chat_refusals(
    cfg: dict[str, Any], area: Path, doubles: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    started(cfg, area, monkeypatch, "claude")
    with pytest.raises(iw.Refused, match="empty"):
        iw.chat(cfg, chat_args("  "))
    doubles["state"]["console"] = cw.UNKNOWN
    with pytest.raises(iw.Refused, match="identity unknown"):
        iw.chat(cfg, chat_args())
    with pytest.raises(iw.Refused, match="not registered"):
        iw.chat(cfg, argparse.Namespace(name="nobody", message="x", interrupt=False))


# --- stop / retire / watch ----------------------------------------------------------------------------------------


@pytest.fixture
def transcript(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[dict[str, Any], Path]:
    root = tmp_path / "repo"
    cwd = root / ".tmp" / "worktrees" / "worker"
    cwd.mkdir(parents=True)
    projects = tmp_path / "projects"
    row = {
        "backend": "claude",
        "state": "running",
        "session": str(uuid.uuid4()),
        "console_pid": 123,
        "console_created": 123.0,
        "cwd": str(cwd),
        "launch_cwd": str(cwd),
    }
    path = projects / cw.project_slug(cwd) / f"{row['session']}.jsonl"
    path.parent.mkdir(parents=True)
    path.write_text("mine", encoding="utf-8")
    monkeypatch.setattr(iw, "ROOT", root)
    monkeypatch.setattr(cw, "ROOT", root)
    monkeypatch.setattr(iw, "registry_path", lambda cfg: tmp_path / "reg.json")
    monkeypatch.setattr(iw, "mailbox_dir", lambda: tmp_path / "mail")
    monkeypatch.setattr(iw, "console_state", lambda row: cw.GONE)
    monkeypatch.setattr(pm_invariants, "process_command_lines", lambda timeout, *, strict: [])
    monkeypatch.setattr(
        cw, "guard_config", lambda: {"worker_runtime": {"claude_projects": str(projects)}}
    )
    return row, path


def purge_row(row: dict[str, Any], **others: Any) -> int:
    iw.write_registry(iw.registry_path({}), {"one": row, **others})
    return iw.retire({}, iw.parse_args(["retire", "--name", "one", "--purge-transcript"]))


@pytest.mark.parametrize("flag", ["--session-id", "--resume"])
def test_purge_dead_wrapper_live_session(
    transcript: tuple[dict[str, Any], Path], monkeypatch: pytest.MonkeyPatch, flag: str
) -> None:
    row, path = transcript
    session = row["session"]
    commands = ["unrelated", f"claude {flag} {session.upper()} -- busy"]
    monkeypatch.setattr(pm_invariants, "process_command_lines", lambda *args, **kw: commands)
    mail = iw.mailbox_file(session)
    mail.parent.mkdir(parents=True, exist_ok=True)
    mail.write_text("pending", encoding="utf-8")
    with pytest.raises(iw.Refused, match="still in use"):
        purge_row(row)
    assert registry({}) == {"one": row}
    assert path.read_text(encoding="utf-8") == "mine" and mail.is_file()


@pytest.mark.parametrize("failure", ["unavailable", "error"])
def test_purge_unavailable_process_list(
    transcript: tuple[dict[str, Any], Path], monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    row, path = transcript

    def unavailable(timeout: int, *, strict: bool) -> None:
        assert strict
        if failure == "error":
            raise PermissionError
        return None

    monkeypatch.setattr(pm_invariants, "process_command_lines", unavailable)
    with pytest.raises(iw.Refused, match="process list"):
        purge_row(row)
    assert registry({}) == {"one": row} and path.is_file()


def test_purge_no_process(
    transcript: tuple[dict[str, Any], Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    row, path = transcript
    calls = []
    cfg = pm_invariants.load_config()
    cfg["process_list_timeout_seconds"] += 1
    monkeypatch.setattr(pm_invariants, "load_config", lambda: cfg)

    def empty(timeout: int, *, strict: bool) -> list[str]:
        calls.append((timeout, strict))
        assert registry({}) == {"one": row}
        return []

    monkeypatch.setattr(pm_invariants, "process_command_lines", empty)
    assert purge_row(row) == 0
    assert calls == [(cfg["process_list_timeout_seconds"], True)]
    assert registry({})["one"]["state"] == "retired"
    assert not path.exists()


def test_purge_wrong_launch_cwd(transcript: tuple[dict[str, Any], Path]) -> None:
    row, path = transcript
    row["launch_cwd"] = str(iw.ROOT)
    with pytest.raises(iw.Refused):
        purge_row(row)
    assert registry({}) == {"one": row} and path.is_file()


@pytest.mark.parametrize("relative", [True, False])
def test_purge_projects_spelling(
    transcript: tuple[dict[str, Any], Path], monkeypatch: pytest.MonkeyPatch, relative: bool
) -> None:
    row, path = transcript
    projects = path.parent.parent
    monkeypatch.chdir(projects.parent)
    configured = Path(projects.name) if relative else projects / ".." / projects.name
    monkeypatch.setattr(
        cw, "guard_config", lambda: {"worker_runtime": {"claude_projects": str(configured)}}
    )
    with pytest.raises(iw.Refused, match="projects"):
        purge_row(row)
    assert registry({}) == {"one": row} and path.is_file()


def test_purge_unknown_state(transcript: tuple[dict[str, Any], Path]) -> None:
    row, path = transcript
    row["state"] = "unrecognized"
    with pytest.raises(iw.Refused):
        purge_row(row)
    assert registry({}) == {"one": row} and path.is_file()


def test_purge_force_unknown(
    transcript: tuple[dict[str, Any], Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    row, path = transcript
    monkeypatch.setattr(iw, "console_state", lambda row: cw.UNKNOWN)
    monkeypatch.setattr(iw, "unknown_verdict", lambda row: None)
    iw.write_registry(iw.registry_path({}), {"one": row})
    args = iw.parse_args(["retire", "--name", "one", "--force-unknown", "--purge-transcript"])
    with pytest.raises(iw.Refused, match="purge requires"):
        iw.retire({}, args)
    assert registry({}) == {"one": row} and path.is_file()


def test_purge_nested_hard_link(transcript: tuple[dict[str, Any], Path], tmp_path: Path) -> None:
    row, path = transcript
    evidence = tmp_path / "evidence"
    evidence.touch()
    child = path.with_suffix("") / "subagents" / "agent.jsonl"
    child.parent.mkdir(parents=True)
    child.hardlink_to(evidence)
    with pytest.raises(iw.Refused):
        purge_row(row)
    assert path.is_file() and child.is_file() and evidence.is_file()


def test_purge_exact_session(
    transcript: tuple[dict[str, Any], Path], capsys: pytest.CaptureFixture[str]
) -> None:
    row, path = transcript
    other = path.with_name(f"{uuid.uuid4()}.jsonl")
    other.touch()
    sibling = path.with_suffix("")
    sibling.mkdir()
    (sibling / "tool").touch()
    assert purge_row(row, second=dict(row, session=other.stem)) == 0
    assert registry({})["one"]["state"] == "retired"
    assert not path.exists() and not sibling.exists() and other.is_file()
    assert str(path) in capsys.readouterr().out
    assert purge_row(dict(row, session=other.stem)) == 0
    assert not other.parent.exists()


@pytest.mark.parametrize("backend", ["codex", "claude"])
def test_purge_missing(
    transcript: tuple[dict[str, Any], Path], backend: str, capsys: pytest.CaptureFixture[str]
) -> None:
    row, path = transcript
    if backend == "claude":
        path.unlink()
    assert purge_row(dict(row, backend=backend)) == 0
    assert registry({})["one"]["state"] == "retired"
    assert "nothing to purge" in capsys.readouterr().out
    assert path.exists() == (backend == "codex")
    assert path.parent.exists()


@pytest.mark.parametrize("identity", [cw.ALIVE, cw.UNKNOWN])
def test_purge_busy(
    transcript: tuple[dict[str, Any], Path], monkeypatch: pytest.MonkeyPatch, identity: str
) -> None:
    row, path = transcript
    monkeypatch.setattr(iw, "console_state", lambda row: identity)
    monkeypatch.setattr(iw, "kill_console", lambda row: pytest.fail("live worker"))
    with pytest.raises(iw.Refused):
        purge_row(row)
    assert path.exists() and registry({})["one"]["state"] == "running"


def test_purge_failed_retire(
    transcript: tuple[dict[str, Any], Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    row, path = transcript
    monkeypatch.setattr(iw, "update_row", lambda *args, **kw: None)
    with pytest.raises(iw.Refused):
        purge_row(row)
    assert path.exists()


@pytest.mark.parametrize("attack", ["outside", "foreign", "traversal", "cwd", "session", "other"])
def test_purge_refuses_wrong_target(
    transcript: tuple[dict[str, Any], Path], tmp_path: Path, attack: str
) -> None:
    row, path = transcript
    foreign = path.parent.parent / "other-project" / path.name
    foreign.parent.mkdir()
    foreign.touch()
    outside = tmp_path / path.name
    outside.touch()
    if attack == "cwd":
        row["cwd"] = row["launch_cwd"] = str(tmp_path / "other-project")
    elif attack == "session":
        row["session"] = "../" + path.stem
    elif attack == "other":
        row["transcript"] = str(path.with_name(f"{uuid.uuid4()}.jsonl"))
    else:
        row["transcript"] = str(
            {
                "outside": outside,
                "foreign": foreign,
                "traversal": foreign.parent / ".." / path.parent.name / path.name,
            }[attack]
        )
    with pytest.raises(iw.Refused):
        purge_row(row)
    assert path.is_file() and foreign.is_file() and outside.is_file()


@pytest.mark.parametrize("place", ["projects", "folder", "file", "nested"])
def test_purge_link(transcript: tuple[dict[str, Any], Path], tmp_path: Path, place: str) -> None:
    row, path = transcript
    target = tmp_path / "elsewhere"
    if place == "nested":
        path.with_suffix("").mkdir()
        link = path.with_suffix("") / "link"
        target.mkdir()
        (target / "evidence").touch()
    else:
        link = {"projects": path.parent.parent, "folder": path.parent, "file": path}[place]
        link.rename(target)
    if target.is_dir():
        assert make_link(link, target, record=True)
    else:
        try:
            link.symlink_to(target)
        except OSError as exc:
            pytest.skip(str(exc))
    with pytest.raises(iw.Refused):
        purge_row(row)
    assert target.exists() and path.is_file() and (link.is_symlink() or link.is_junction())


@given(st.text())
def test_purge_exact_binding(recorded: str) -> None:
    row = {"backend": "claude", "session": str(uuid.UUID(int=0)), "cwd": str(iw.ROOT)}
    with pytest.MonkeyPatch.context() as patch:
        root = iw.ROOT / "projects"
        patch.setattr(
            cw, "guard_config", lambda: {"worker_runtime": {"claude_projects": str(root)}}
        )
        expected = root / cw.project_slug(iw.ROOT) / f"{row['session']}.jsonl"
        if recorded != str(expected):
            with pytest.raises(iw.Refused):
                iw.transcript_target(dict(row, transcript=recorded))


def test_purge_hard_link(transcript: tuple[dict[str, Any], Path], tmp_path: Path) -> None:
    row, path = transcript
    alias = tmp_path / "hard"
    alias.hardlink_to(path)
    with pytest.raises(iw.Refused):
        purge_row(row)
    assert path.is_file() and alias.is_file()


def test_purge_replaced_row(
    transcript: tuple[dict[str, Any], Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    row, path = transcript
    update = iw.update_row

    def replace(*args: Any, **kwargs: Any) -> Any:
        result = update(*args, **kwargs)
        iw.write_registry(iw.registry_path({}), {"one": dict(row, session=str(uuid.uuid4()))})
        return result

    monkeypatch.setattr(iw, "update_row", replace)
    with pytest.raises(iw.Refused):
        purge_row(row)
    assert path.is_file()


def test_purge_main_folder(transcript: tuple[dict[str, Any], Path]) -> None:
    row, path = transcript
    row["cwd"] = row["launch_cwd"] = str(iw.ROOT)
    log = path.parent.parent / cw.project_slug(iw.ROOT) / path.name
    log.parent.mkdir()
    log.touch()
    assert purge_row(row) == 0
    assert not log.exists() and log.parent.is_dir() and path.is_file()


def test_purge_shared_session_and_default(
    transcript: tuple[dict[str, Any], Path],
) -> None:
    row, path = transcript
    with pytest.raises(iw.Refused):
        purge_row(row, second=row)
    assert path.exists()
    assert iw.retire({}, iw.parse_args(["retire", "--name", "one"])) == 0
    assert path.exists()


def test_stop_and_retire(
    cfg: dict[str, Any], area: Path, doubles: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    row = started(cfg, area, monkeypatch, "agy")
    Path(row["policy"]).write_text("{}", encoding="utf-8")
    assert iw.stop(cfg, argparse.Namespace(name="w1")) == 0
    assert registry(cfg)["w1"]["state"] == "closed" and doubles["killed"] == [4001]
    assert iw.retire(cfg, argparse.Namespace(name="w1")) == 0
    assert registry(cfg)["w1"]["state"] == "retired" and not Path(row["policy"]).exists()


def test_stop_refuses_unknown_identity(
    cfg: dict[str, Any], area: Path, doubles: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    started(cfg, area, monkeypatch, "claude")
    doubles["state"]["console"] = cw.UNKNOWN
    with pytest.raises(iw.Refused, match="nothing was killed"):
        iw.stop(cfg, argparse.Namespace(name="w1"))
    assert doubles["killed"] == []


def test_watch_marks_exit(
    cfg: dict[str, Any], area: Path, doubles: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    row = started(cfg, area, monkeypatch, "claude")
    assert iw.watch_once(cfg, "w1") is True
    doubles["state"]["console"] = cw.GONE
    (Path(row["job"]) / "exit.json").write_text(
        json.dumps({"reason": "deadline", "exit_code": 1}), encoding="utf-8"
    )
    assert iw.watch_once(cfg, "w1") is False
    after = registry(cfg)["w1"]
    assert after["state"] == "closed" and after["exit"]["reason"] == "deadline"


def test_watch_closes_idle_console(
    cfg: dict[str, Any], area: Path, doubles: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    row = started(cfg, area, monkeypatch, "claude")
    recent = iw.stamp()
    Path(row["state_file"]).write_text(
        json.dumps({"state": "idle", "at": recent}), encoding="utf-8"
    )
    assert iw.watch_once(cfg, "w1") is True and registry(cfg)["w1"]["state"] == "idle"
    old = iw.stamp(iw.now() - dt.timedelta(minutes=61))
    Path(row["state_file"]).write_text(json.dumps({"state": "idle", "at": old}), encoding="utf-8")
    assert iw.watch_once(cfg, "w1") is False
    assert registry(cfg)["w1"]["close_reason"] == "idle" and doubles["killed"] == [4001]


def test_idle_detection_per_backend(area: Path) -> None:
    receipts = area / "r.jsonl"
    result = area / "res.md"
    codex = {"backend": "codex", "receipts": str(receipts), "result": str(result)}
    assert iw.idle_since(codex) is None
    receipts.write_text(
        json.dumps({"type": "context"}) + "\n" + json.dumps({"type": "idle"}) + "\n",
        encoding="utf-8",
    )
    assert iw.idle_since(codex) is not None
    agy = {"backend": "agy", "receipts": str(area / "none.jsonl"), "result": str(result)}
    assert iw.idle_since(agy) is None
    result.write_text("done", encoding="utf-8")
    assert iw.idle_since(agy) is not None


def test_status_prints_rows(
    cfg: dict[str, Any],
    area: Path,
    doubles: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    started(cfg, area, monkeypatch, "claude")
    assert iw.status(cfg, argparse.Namespace(name=None)) == 0
    line = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert line["name"] == "w1" and line["console"] == cw.ALIVE and line["thread"] == "sess-0001"
    assert "permission_prompt" in line and line["permission_prompt"] is None
    with pytest.raises(iw.Refused):
        iw.status(cfg, argparse.Namespace(name="nobody"))


def test_brief_prompt_names_the_delete_helper_and_literal_paths(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Fix round 4: scratch only through delete_scratch.py; results never through a variable path (addendum 1)."""
    monkeypatch.setattr(iw, "venv_python", lambda: "C:/venv/python.exe")
    text = iw.brief_prompt(Path("C:/b.md"), Path("C:/wt"), Path("C:/r.md"), "claude")
    assert "C:/venv/python.exe -B " in text and "/tools/agent-workflow/delete_scratch.py" in text
    assert "never with `rm -rf` or `Remove-Item -Recurse`" in text
    assert "never a path held in a shell variable" in text and text.endswith("C:/r.md.")
    assert (iw.TOOLS / "delete_scratch.py").is_file()
    # addendum 3: only agy workers are told that git is unavailable in their shell
    assert "do not run git" not in text
    assert "do not run git" not in iw.brief_prompt(
        Path("C:/b.md"), Path("C:/wt"), Path("C:/r.md"), "codex"
    )
    context = Path("C:/wt/.tmp/git-context-w1.md")
    agy = iw.brief_prompt(Path("C:/b.md"), Path("C:/wt"), Path("C:/r.md"), "agy", context)
    assert (
        "do not run git" in agy
        and "leave every git step to the PM" in agy
        and agy.endswith("C:/r.md.")
    )
    assert "C:/wt/.tmp/git-context-w1.md" in agy
    with pytest.raises(ValueError, match="git-context"):
        iw.brief_prompt(Path("C:/b.md"), Path("C:/wt"), Path("C:/r.md"), "agy")


class FakeGit:
    """Labelled test double for subprocess.run: records each git argv, answers per subcommand."""

    def __init__(self, answers: dict[str, Any]) -> None:
        self.answers = answers
        self.calls: list[tuple[list[str], dict[str, Any]]] = []

    def __call__(self, argv: list[str], **kw: Any) -> Any:
        self.calls.append((argv, kw))
        answer = self.answers[argv[4]]  # git -C <cwd> --no-pager <subcommand> ...
        if isinstance(answer, BaseException):
            raise answer
        code, out = answer
        return subprocess.CompletedProcess(argv, code, out, b"")


def test_git_context_snapshot_is_bounded_read_only_and_excludes_secrets(area: Path) -> None:
    """Addendum 4: the launcher writes the agy worker's git state; each section is cut at the profile cap."""
    wt = area / "wt"
    wt.mkdir()
    fake = FakeGit({"status": (0, b" M src/a.py\n?? new.txt\n"), "log": (128, b""),
                    "diff": (0, b"+" * 50)})  # fmt: skip
    agy = {"git_context_max_bytes": 20, "git_context_timeout_seconds": 3}
    target = iw.write_git_context(wt, "w1", agy, run=fake)
    assert target == wt / ".tmp" / "git-context-w1.md"
    text = target.read_text(encoding="utf-8")
    assert " M src/a.py" in text and "(git failed: exit 128)" in text
    assert "+" * 20 in text and "+" * 21 not in text and "[cut at 20 of 50 bytes" in text
    for argv, kw in fake.calls:
        assert argv[:4] == ["git", "-C", str(wt), "--no-pager"] and kw["timeout"] == 3
        assert kw["env"]["GIT_OPTIONAL_LOCKS"] == "0" and kw["check"] is False
    status, _log, diff = (argv for argv, _kw in fake.calls)
    assert all(x in status and x in diff for x in iw.GIT_EXCLUDES)
    assert any(".secrets" in x and "exclude" in x for x in status)


def test_git_context_reports_a_missing_git_and_refuses_a_planted_link(area: Path) -> None:
    wt = area / "wt2"
    wt.mkdir()
    agy = {"git_context_max_bytes": 100, "git_context_timeout_seconds": 1}
    fake = FakeGit({"status": FileNotFoundError(), "log": subprocess.TimeoutExpired("git", 1),
                    "diff": (0, b"")})  # fmt: skip
    text = iw.write_git_context(wt, "w2", agy, run=fake).read_text(encoding="utf-8")
    assert (
        "git could not run: FileNotFoundError" in text
        and "TimeoutExpired" in text
        and "(empty)" in text
    )
    outside = area / "outside.txt"
    outside.write_text("keep", encoding="utf-8")
    link = iw.git_context_path(wt, "w3")
    try:
        link.symlink_to(outside)
    except OSError:
        pytest.skip("symlink creation not permitted on this host")
    with pytest.raises(iw.Refused, match="cannot write the git context"):
        iw.write_git_context(
            wt, "w3", agy, run=FakeGit({"status": (0, b""), "log": (0, b""), "diff": (0, b"")})
        )
    assert outside.read_text(encoding="utf-8") == "keep"


def permission_world(area: Path, *, transcript_after: float | None) -> dict[str, Any]:
    job = area / "jobp"
    job.mkdir(exist_ok=True)
    transcript = area / "t.jsonl"
    transcript.write_text("{}", encoding="utf-8")
    at = dt.datetime.now().astimezone() - dt.timedelta(minutes=2)
    record = {"state": "permission_prompt", "at": at.isoformat(timespec="seconds"),
              "message": "Claude needs your permission to use Bash", "transcript": str(transcript)}  # fmt: skip
    (job / "permission.json").write_text(json.dumps(record), encoding="utf-8")
    stamp_at = (at + dt.timedelta(seconds=transcript_after or -60)).timestamp()
    os.utime(transcript, (stamp_at, stamp_at))
    return {"backend": "claude", "state_file": str(job / "state.json")}


@pytest.mark.parametrize(
    "transcript_after,alive,idle,waiting",
    [
        (None, cw.ALIVE, False, True),  # transcript older than the prompt: still waiting
        (3, cw.ALIVE, False, True),  # written within the 5 s slack (the tool_use line)
        (30, cw.ALIVE, False, False),  # written later: the prompt was answered or auto-denied
        (None, cw.GONE, False, False),
        (None, cw.ALIVE, True, False),
    ],
)
def test_permission_prompt_waiting_detection(
    area: Path, transcript_after: float | None, alive: str, idle: bool, waiting: bool
) -> None:
    row = permission_world(area, transcript_after=transcript_after)
    since = dt.datetime.now().astimezone() if idle else None
    found = iw.permission_prompt(row, 5, alive, since)
    assert found is not None and found["waiting"] is waiting and "Bash" in found["message"]


def test_permission_prompt_absent_or_other_backend(area: Path) -> None:
    job = area / "jobq"
    job.mkdir()
    assert (
        iw.permission_prompt(
            {"backend": "claude", "state_file": str(job / "s.json")}, 5, cw.ALIVE, None
        )
        is None
    )
    row = permission_world(area, transcript_after=None)
    assert iw.permission_prompt({**row, "backend": "codex"}, 5, cw.ALIVE, None) is None
    (Path(row["state_file"]).with_name("permission.json")).write_text("not json", encoding="utf-8")
    assert iw.permission_prompt(row, 5, cw.ALIVE, None) is None


def test_usage_per_backend(area: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    receipts = area / "r.jsonl"
    receipts.write_text(
        "\n".join(
            json.dumps(r)
            for r in (
                {"type": "context", "input_tokens": 1200},
                {"type": "context", "input_tokens": 5400},
                {"event": "pre", "decision": "allow"},
                {"event": "pre", "decision": "deny"},
            )
        ),
        encoding="utf-8",
    )
    assert iw.usage({"backend": "codex", "receipts": str(receipts)}) == {
        "context_tokens": 5400,
        "model_requests": 2,
    }
    assert iw.usage({"backend": "agy", "receipts": str(receipts)}) == {
        "allowed_calls": 1,
        "denied_calls": 1,
        "tokens": "unmeasured",
    }
    projects = area / "projects"
    monkeypatch.setattr(cw, "claude_projects", lambda: projects)
    row = {"backend": "claude", "cwd": str(iw.ROOT), "session": "sess-1"}
    assert iw.usage(row) == {"context_tokens": None}
    folder = projects / cw.project_slug(iw.ROOT)
    folder.mkdir(parents=True)
    line = {
        "type": "assistant",
        "message": {
            "role": "assistant",
            "usage": {"input_tokens": 10, "cache_read_input_tokens": 90},
        },
    }
    (folder / "sess-1.jsonl").write_text(json.dumps(line) + "\n", encoding="utf-8")
    assert iw.usage(row)["context_tokens"] == 100


def test_failed_render_leaves_no_stale_script(
    cfg: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("start.ps1", "start.sh"):
        (tmp_path / name).write_text("old unguarded script", encoding="utf-8")
    monkeypatch.setattr(sys, "platform", "linux")
    with pytest.raises(iw.Refused, match="unsupported"):
        iw.console_command(cfg, tmp_path, "t", ["/bin/true"], tmp_path, 1)
    assert not (tmp_path / "start.ps1").exists() and not (tmp_path / "start.sh").exists()


def test_agy_conversation_from_log(area: Path) -> None:
    uuid_text = "0f8fad5b-d9cb-469f-a165-70867728950e"
    (area / "agy.log").write_text(
        f"... user message to conversation {uuid_text} ...\n", encoding="utf-8"
    )
    row = {
        "backend": "agy",
        "conversation": None,
        "receipts": str(area / "none.jsonl"),
        "job": str(area),
    }
    assert iw.capture_identity(row) == {"conversation": uuid_text}


def test_main_requires_absolute_config() -> None:
    with pytest.raises(iw.Refused, match="absolute"):
        iw.main(["--config", "relative.json", "status"])


# --- review fix round 1: F3 draft rows, F4 resume order, F5 CAS/deadline/mailbox, F6 deny mode, F7 cap, F9 recovery -


def write_registry(cfg: dict[str, Any], data: dict[str, Any]) -> None:
    iw.write_registry(iw.registry_path(cfg), data)


def draft_row() -> dict[str, Any]:
    """A row of the earlier prototype launcher (`pid`, no `console_pid`)."""
    return {"pid": 4242, "state": "running", "backend": "claude", "result": "x"}


def test_unmanaged_draft_rows_are_ignored(
    cfg: dict[str, Any], area: Path, doubles: dict[str, Any], monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:  # fmt: skip
    write_registry(cfg, {"old": draft_row(), "w0": {**draft_row(), "state": "exited_no_result"}})
    doubles["state"]["console"] = (
        cw.UNKNOWN
    )  # judging a draft row would refuse: it must never be judged
    assert iw.occupied(cfg, registry(cfg)) == 0
    assert iw.registry_slots(area / "interactive_workers.json") == 0
    iw.status(cfg, argparse.Namespace(name="old"))
    assert json.loads(capsys.readouterr().out)["managed"] is False
    for verb in (iw.stop, iw.retire):
        with pytest.raises(iw.Refused, match="no console_pid"):
            verb(cfg, argparse.Namespace(name="old", force_unknown=True))
    with pytest.raises(iw.Refused, match="no console_pid"):
        iw.chat(cfg, argparse.Namespace(name="old", message="x", interrupt=False))
    assert iw.watch_once(cfg, "old") is False
    assert registry(cfg)["old"] == draft_row()  # never rewritten
    monkeypatch.setitem(iw.PLANS, "claude", fake_plan("claude"))
    with pytest.raises(iw.Refused, match="no console_pid"):
        iw.start(cfg, start_args(area, "claude", name="old"))
    doubles["state"]["console"] = cw.ALIVE
    assert iw.start(cfg, start_args(area, "claude", name="fresh")) == 0


def idle_claude(cfg: dict[str, Any], area: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    row = started(cfg, area, monkeypatch, "claude")
    Path(row["state_file"]).write_text(
        json.dumps({"state": "idle", "at": iw.stamp()}), encoding="utf-8"
    )
    return row


@pytest.mark.parametrize("failure", ["resume_env", "render", "deadline"])
def test_resume_validates_before_stopping(
    cfg: dict[str, Any], area: Path, doubles: dict[str, Any], monkeypatch: pytest.MonkeyPatch,
    failure: str,
) -> None:  # fmt: skip
    idle_claude(cfg, area, monkeypatch)
    before = registry(cfg)["w1"]
    if failure == "resume_env":
        monkeypatch.setattr(iw, "resume_env", lambda row: iw.refuse("profile gone"))
    else:
        monkeypatch.setattr(iw, "resume_env", lambda row: ({"PATH": "y"}, {}))
    if failure == "render":
        monkeypatch.setattr(iw, "render_launch", lambda *a: iw.refuse("console.posix is null"))
    if failure == "deadline":
        past = iw.stamp(iw.now() - dt.timedelta(minutes=1))
        write_registry(cfg, {"w1": {**before, "job_deadline": past}})
        before = registry(cfg)["w1"]
    with pytest.raises(iw.Refused):
        iw.chat(cfg, chat_args("next"))
    assert (
        doubles["killed"] == [] and len(doubles["spawn"]) == 1
    )  # old console alive, nothing spawned
    assert registry(cfg)["w1"] == before


def test_resume_refuses_when_the_row_changed_meanwhile(
    cfg: dict[str, Any], area: Path, doubles: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    idle_claude(cfg, area, monkeypatch)
    monkeypatch.setattr(iw, "resume_env", lambda row: ({"PATH": "y"}, {}))

    def other_chat_resumed(row: dict[str, Any]) -> dict[str, Any]:
        data = registry(cfg)
        data["w1"].update(console_pid=9999, console_created=99.0)
        write_registry(cfg, data)
        return {}

    monkeypatch.setattr(iw, "capture_identity", other_chat_resumed)
    with pytest.raises(iw.Refused, match="changed while chat ran"):
        iw.chat(cfg, chat_args("next"))
    assert doubles["killed"] == [] and len(doubles["spawn"]) == 1


def test_resume_keeps_job_deadline_and_folds_pending_mail(
    cfg: dict[str, Any], area: Path, doubles: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    row = started(cfg, area, monkeypatch, "claude")
    assert iw.chat(cfg, chat_args("early note")) == 0  # busy: mailbox
    Path(row["state_file"]).write_text(
        json.dumps({"state": "idle", "at": iw.stamp()}), encoding="utf-8"
    )
    seen: dict[str, Any] = {}
    real_turn = iw.turn_argv

    def turn(row: dict[str, Any], message: str, *, resume: bool) -> list[str]:
        seen["message"] = message
        return real_turn(row, message, resume=resume)

    monkeypatch.setattr(iw, "turn_argv", turn)
    monkeypatch.setattr(iw, "resume_env", lambda row: ({"PATH": "y"}, {}))
    assert iw.chat(cfg, chat_args("next step")) == 0
    assert "early note" in seen["message"] and seen["message"].endswith("next step")
    assert not (area / "mailboxes" / "sess-0001.md").exists()  # nothing stale is delivered later
    after = registry(cfg)["w1"]
    assert after["job_deadline"] == row["job_deadline"] == row["deadline"]
    slack = dt.timedelta(seconds=2)
    assert (
        dt.datetime.fromisoformat(after["deadline"])
        <= dt.datetime.fromisoformat(row["job_deadline"]) + slack
    )


def test_resume_spawn_failure_closes_the_row_and_keeps_mail(
    cfg: dict[str, Any], area: Path, doubles: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Re-review P3: the old console is stopped before the spawn; a failed spawn must not leave a `running` row."""
    row = started(cfg, area, monkeypatch, "claude")
    assert iw.chat(cfg, chat_args("early note")) == 0  # busy: mailbox
    Path(row["state_file"]).write_text(
        json.dumps({"state": "idle", "at": iw.stamp()}), encoding="utf-8"
    )
    monkeypatch.setattr(iw, "resume_env", lambda row: ({"PATH": "y"}, {}))

    def no_console(*args: Any) -> tuple[int, float]:
        raise FileNotFoundError("terminal missing")

    monkeypatch.setattr(iw, "spawn", no_console)
    with pytest.raises(iw.Refused, match="could not start"):
        iw.chat(cfg, chat_args("next step"))
    after = registry(cfg)["w1"]
    assert after["state"] == "closed" and after["close_reason"] == "resume spawn failed"
    assert after["console_pid"] == row["console_pid"] and doubles["killed"] == [row["console_pid"]]
    assert "early note" in (area / "mailboxes" / "sess-0001.md").read_text(encoding="utf-8")


def test_consume_mail_keeps_text_appended_after_the_peek(area: Path) -> None:
    target = area / "m.md"
    iw.publish(target, "one")
    found = iw.peek_mail([target])
    iw.publish(target, "two")
    iw.consume_mail(found)
    assert target.read_text(encoding="utf-8").strip() == "two"


def test_stale_watcher_never_closes_a_resumed_console(
    cfg: dict[str, Any], area: Path, doubles: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    row = started(cfg, area, monkeypatch, "claude")
    old = {k: row[k] for k in iw.IDENTITY_KEYS}
    data = registry(cfg)
    data["w1"].update(console_pid=5555, console_created=55.0)
    write_registry(cfg, data)
    doubles["state"]["console"] = cw.GONE  # the OLD console is gone
    assert iw.watch_once(cfg, "w1", old) is False
    assert registry(cfg)["w1"]["state"] == "running"
    assert iw.update_row(cfg, "w1", {"state": "closed"}, expect=old) is None
    assert registry(cfg)["w1"]["state"] == "running"


def test_retire_clears_mailboxes_and_start_drops_stale_mail(
    cfg: dict[str, Any], area: Path, doubles: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    row = started(cfg, area, monkeypatch, "claude")
    iw.publish(iw.mailbox_file(row["session"]), "late")
    assert iw.retire(cfg, argparse.Namespace(name="w1")) == 0
    assert not iw.mailbox_file(row["session"]).exists()
    stale = area / "mailboxes" / "iw-cx-w2.md"
    iw.publish(stale, "for the previous w2")
    plan = fake_plan("codex")

    def mailbox_plan(cfg: dict[str, Any], a: Any, job: Path, cwd: Path) -> dict[str, Any]:
        out = plan(cfg, a, job, cwd)
        out["row"]["mailbox"] = str(stale)
        return dict(out)

    monkeypatch.setitem(iw.PLANS, "codex", mailbox_plan)
    iw.start(cfg, start_args(area, "codex", name="w2", codex_go="go"))
    assert not stale.exists()


def test_deny_mode_must_block(
    cfg: dict[str, Any], area: Path, doubles: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    idle_claude(cfg, area, monkeypatch)
    monkeypatch.setattr(iw, "resume_env", lambda row: ({"PATH": "y"}, {}))
    for mode in ("warn", "off"):
        monkeypatch.setattr(cw, "guard_config", lambda mode=mode: {"deny_guard": {"mode": mode}})
        with pytest.raises(iw.Refused, match="require 'block'"):
            iw.start(cfg, start_args(area, "claude", name="w9"))
        with pytest.raises(iw.Refused, match="require 'block'"):
            iw.chat(cfg, chat_args("next"))
    assert doubles["killed"] == [] and len(doubles["spawn"]) == 1


def test_shipped_guard_config_blocks() -> None:
    iw.require_deny_block()  # the committed guard_config.json admits interactive workers


def test_print_mode_admission_counts_interactive_consoles(
    cfg: dict[str, Any], area: Path, doubles: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    started(cfg, area, monkeypatch, "claude")
    monkeypatch.setattr(iw, "CONFIG", area / "interactive_workers.json")
    with pytest.raises(SystemExit, match="capacity reached \\(1/1\\)"):
        cw.require_admission({}, 1)
    cw.require_admission({}, 2)
    doubles["state"]["console"] = cw.UNKNOWN
    with pytest.raises(SystemExit, match="identity unknown"):
        cw.require_admission({}, 5)


@pytest.mark.parametrize(
    "probe,clears",
    [
        ("no-pid", True),
        ("no-process", True),
        ("newer-process", True),
        ("older-process", False),
        ("unreadable", False),
    ],
)
def test_retire_force_unknown_verifies_before_clearing(
    cfg: dict[str, Any], area: Path, doubles: dict[str, Any], monkeypatch: pytest.MonkeyPatch,
    probe: str, clears: bool, capsys: pytest.CaptureFixture[str],
) -> None:  # fmt: skip
    row = started(cfg, area, monkeypatch, "claude")
    doubles["state"]["console"] = cw.UNKNOWN
    console_start = dt.datetime.fromisoformat(row["started"]).timestamp()
    if probe == "no-pid":
        data = registry(cfg)
        data["w1"]["console_pid"] = None
        write_registry(cfg, data)
    starts = {
        "no-process": None,
        "newer-process": console_start + 60,
        "older-process": console_start - 60,
    }

    def process_start(pid: int) -> float | None:
        if probe == "unreadable":
            raise cw.IdentityUnavailable()
        return starts.get(probe)

    monkeypatch.setattr(cw, "process_start", process_start)
    with pytest.raises(iw.Refused, match="force-unknown"):
        iw.retire(cfg, argparse.Namespace(name="w1", force_unknown=False))
    with pytest.raises(iw.Refused, match="force-unknown"):
        iw.stop(cfg, argparse.Namespace(name="w1", force_unknown=True))  # only retire may force
    if clears:
        assert iw.retire(cfg, argparse.Namespace(name="w1", force_unknown=True)) == 0
        after = registry(cfg)["w1"]
        assert after["state"] == "retired" and after["close_reason"].startswith("forced")
        printed = capsys.readouterr().out
        assert after["close_reason"] in printed and "already gone" not in printed
    else:
        with pytest.raises(iw.Refused, match="by hand"):
            iw.retire(cfg, argparse.Namespace(name="w1", force_unknown=True))
        assert registry(cfg)["w1"]["state"] == "running"
    assert doubles["killed"] == []


def test_parser_force_unknown_only_on_retire() -> None:
    assert iw.parse_args(["retire", "--name", "w1", "--force-unknown"]).force_unknown is True
    with pytest.raises(SystemExit):
        iw.parse_args(["stop", "--name", "w1", "--force-unknown"])


# --- supervisor gate (decision 939) ---
# Heartbeats are real files with this test process's real identity; the dispatch targets are labelled doubles.


def gate_world(monkeypatch: pytest.MonkeyPatch, area: Path) -> tuple[Path, Path, list[str]]:
    state = area / "pm-state"
    state.mkdir()
    monkeypatch.setenv("AGENT_WORKFLOW_STATE_DIR", str(state))
    hook_cfg = area / "pm_invariants_config.json"
    hook_cfg.write_text(pm_invariants.DEFAULT_CONFIG.read_text(encoding="utf-8"), encoding="utf-8")
    ran: list[str] = []

    def double(verb: str) -> Callable[[dict[str, Any], argparse.Namespace], int]:
        def run(cfg: dict[str, Any], a: argparse.Namespace) -> int:
            ran.append(verb)
            return 0

        return run

    for verb in list(iw.COMMANDS):  # nothing may start, message or touch a registry here
        monkeypatch.setitem(iw.COMMANDS, verb, double(verb))
    monkeypatch.setattr(iw, "load_config", lambda path=None: {})
    monkeypatch.setattr(
        iw, "require_supervisor", functools.partial(iw.require_supervisor, hook_cfg)
    )
    return state, hook_cfg, ran


def beat(state: Path, pid: int, created: float | None) -> None:
    (state / "pm-supervisor.json").write_text(
        json.dumps({"pid": pid, "created": created}), encoding="utf-8"
    )


def finished_pid() -> int:
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    return proc.pid


START_ARGV = (
    "start --backend claude --name w1 --role dev --cwd C:/x --brief C:/x/b.md --result C:/x/r.md"
)
GATED_ARGV = (START_ARGV.split(), ["chat", "--name", "w1", "--message", "hi"])


@pytest.mark.parametrize("argv", GATED_ARGV, ids=("start", "chat"))
@pytest.mark.parametrize("kind", ["missing", "stale", "foreign", "garbage", "no-identity"])
def test_gate_refuses_without_a_live_supervisor(
    monkeypatch: pytest.MonkeyPatch, area: Path, argv: list[str], kind: str
) -> None:
    state, _hook_cfg, ran = gate_world(monkeypatch, area)
    mine = os.getpid()
    if kind == "stale":
        beat(state, finished_pid(), 1.0)
    elif kind == "foreign":
        beat(state, mine, (cw.own_start(mine) or 1.0) + 100000)  # live PID, another creation time
    elif kind == "garbage":
        (state / "pm-supervisor.json").write_text("[not json", encoding="utf-8")
    elif kind == "no-identity":
        beat(state, mine, None)
    with pytest.raises(
        iw.Refused, match=r"supervisor is not running.*pm-supervisor\.ps1 -MaxMinutes 45"
    ):
        iw.main(list(argv))
    assert ran == [] and not list(area.glob("iworkers.json"))


@pytest.mark.parametrize("argv", GATED_ARGV, ids=("start", "chat"))
def test_gate_allows_a_live_supervisor(
    monkeypatch: pytest.MonkeyPatch, area: Path, argv: list[str]
) -> None:
    state, _hook_cfg, ran = gate_world(monkeypatch, area)
    beat(state, os.getpid(), cw.own_start(os.getpid()))
    assert iw.main(list(argv)) == 0 and ran == [argv[0]]


@pytest.mark.parametrize("argv", [["status"], ["stop", "--name", "w1"], ["retire", "--name", "w1"]])
def test_gate_leaves_cleanup_and_status_open(
    monkeypatch: pytest.MonkeyPatch, area: Path, argv: list[str]
) -> None:
    _state, _hook_cfg, ran = gate_world(monkeypatch, area)  # no heartbeat at all
    assert iw.main(argv) == 0 and ran == [argv[0]]


@pytest.mark.parametrize("break_key", ["missing", "wrong-type", "path"])
def test_gate_fails_closed_on_a_bad_hook_config(
    monkeypatch: pytest.MonkeyPatch, area: Path, break_key: str
) -> None:
    state, hook_cfg, ran = gate_world(monkeypatch, area)
    beat(state, os.getpid(), cw.own_start(os.getpid()))  # alive, so only the config can refuse
    body = json.loads(hook_cfg.read_text(encoding="utf-8"))
    if break_key == "missing":
        del body["supervisor_heartbeat_file"]
    else:
        body["supervisor_heartbeat_file"] = 5 if break_key == "wrong-type" else "sub/x.json"
    hook_cfg.write_text(json.dumps(body), encoding="utf-8")
    with pytest.raises(iw.Refused, match=r"hook configuration error.*supervisor_heartbeat_file"):
        iw.main(list(GATED_ARGV[0]))
    assert ran == []


def test_gate_reads_the_configured_heartbeat_name(
    monkeypatch: pytest.MonkeyPatch, area: Path
) -> None:
    state, hook_cfg, ran = gate_world(monkeypatch, area)
    body = json.loads(hook_cfg.read_text(encoding="utf-8"))
    body["supervisor_heartbeat_file"] = "other.json"
    hook_cfg.write_text(json.dumps(body), encoding="utf-8")
    beat(state, os.getpid(), cw.own_start(os.getpid()))  # default name: not the configured one
    with pytest.raises(iw.Refused, match="supervisor is not running"):
        iw.main(list(GATED_ARGV[1]))
    other = state / "other.json"
    other.write_text((state / "pm-supervisor.json").read_text(encoding="utf-8"), encoding="utf-8")
    assert iw.main(list(GATED_ARGV[1])) == 0 and ran == ["chat"]


# --- wait: idle at prompt (n7idle) ---------------------------------------------------------------------------------


def wait_args(**extra: Any) -> argparse.Namespace:
    return argparse.Namespace(**{"name": "w1", "poll_seconds": 0.01, "idle_minutes": None, **extra})


def stamped(row: dict[str, Any]) -> float:
    return dt.datetime.fromisoformat(row["started"]).timestamp()


def test_wait_exit_codes_are_distinct_and_six_is_new() -> None:
    assert sorted(iw.WAIT_EXIT.values()) == [0, 3, 4, 5, 6] and iw.WAIT_EXIT["idle_at_prompt"] == 6


def test_wait_idle_at_prompt_after_the_stored_threshold(
    cfg: dict[str, Any], area: Path, doubles: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    row = started(cfg, area, monkeypatch, "claude")
    start = stamped(row)
    assert (
        iw.wait_verdict("w1", row, 3.0, start + 170) is None
    )  # 2.8 min: still within the threshold
    code, text = iw.wait_verdict("w1", row, 3.0, start + 190) or (None, "")
    assert code == 6 and "idle at prompt for 3.2 min" in text and "left running" in text
    assert iw.wait_verdict("w1", row, 1.0, start + 70) is not None  # non-default threshold
    assert iw.wait_verdict("w1", row, 120.0, start + 190) is None


def test_wait_progress_signals_push_the_idle_clock_per_backend(
    cfg: dict[str, Any], area: Path, doubles: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    row = started(cfg, area, monkeypatch, "claude")
    start = stamped(row)
    job = Path(row["job"])
    far = start + 600
    assert iw.wait_verdict("w1", row, 3.0, far) is not None
    for name in (
        "progress.stamp",
        "agy.log",
        "r.jsonl",
    ):  # the hook stamp, the agy log, a receipt file
        path = job / name
        path.write_text("x", encoding="utf-8")
        os.utime(path, (far - 60, far - 60))
        probe = {**row, "receipts": str(job / "r.jsonl")}
        assert iw.wait_verdict("w1", probe, 3.0, far) is None, name
        path.unlink()
    state = Path(row["state_file"])  # the Claude Stop/UserPromptSubmit state file counts too
    state.write_text("{}", encoding="utf-8")
    os.utime(state, (far - 60, far - 60))
    assert iw.wait_verdict("w1", row, 3.0, far) is None


def test_wait_running_tool_call_is_not_idle_until_its_marker_goes(
    cfg: dict[str, Any], area: Path, doubles: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    row = started(cfg, area, monkeypatch, "claude")
    far = stamped(row) + 25 * 60  # inside the 30 min job deadline of the plan double
    job = Path(row["job"])
    iw.tool_marks.mark_tool(job, {"tool_use_id": "toolu_1"}, running=True)
    assert iw.wait_verdict("w1", row, 3.0, far) is None  # 25 min inside one tool call
    assert iw.progress_fields(row, far)["tool_running"] is True
    iw.tool_marks.mark_tool(job, {"tool_use_id": "toolu_1"}, running=False)
    assert iw.wait_verdict("w1", row, 3.0, far) is not None


def test_wait_result_and_dead_and_unknown_and_timeout(
    cfg: dict[str, Any], area: Path, doubles: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    row = started(cfg, area, monkeypatch, "claude")
    now_ = stamped(row) + 10
    assert iw.wait_verdict("w1", row, 3.0, now_) is None
    doubles["state"]["console"] = cw.GONE
    assert iw.wait_verdict("w1", row, 3.0, now_)[0] == 3  # type: ignore[index]
    doubles["state"]["console"] = cw.UNKNOWN
    assert iw.wait_verdict("w1", row, 3.0, now_)[0] == 5  # type: ignore[index]
    doubles["state"]["console"] = cw.ALIVE
    assert iw.wait_verdict("w1", {**row, "state": "closed"}, 3.0, now_)[0] == 3  # type: ignore[index]
    deadline = dt.datetime.fromisoformat(row["deadline"]).timestamp()
    assert iw.wait_verdict("w1", row, 10**6, deadline + 1)[0] == 4  # type: ignore[index]
    assert iw.wait_verdict("w1", {**row, "deadline": "garbage"}, 3.0, now_)[0] == 5  # type: ignore[index]
    Path(row["result"]).write_text("done", encoding="utf-8")
    doubles["state"]["console"] = cw.GONE
    assert iw.wait_verdict("w1", row, 3.0, deadline + 1)[0] == 0  # type: ignore[index]  # a result wins
    Path(row["result"]).write_text("", encoding="utf-8")  # an empty result file is not a result
    assert iw.wait_verdict("w1", row, 3.0, now_)[0] == 3  # type: ignore[index]


def test_wait_threshold_source_override_and_refusals(
    cfg: dict[str, Any], area: Path, doubles: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    row = started(cfg, area, monkeypatch, "claude")
    assert iw.idle_limit_minutes("w1", row, None) == 3.0
    assert iw.idle_limit_minutes("w1", {**row, "wait_idle_minutes": 0.5}, None) == 0.5
    assert iw.idle_limit_minutes("w1", row, 12) == 12.0  # --idle-minutes overrides the stored value
    old = {
        k: v for k, v in row.items() if k != "wait_idle_minutes"
    }  # a row from before the key existed
    with pytest.raises(iw.Refused, match="--idle-minutes"):
        iw.idle_limit_minutes("w1", old, None)
    assert iw.idle_limit_minutes("w1", old, 4) == 4.0
    for bad in (0, -1, float("nan"), float("inf"), True):
        with pytest.raises(iw.Refused, match="--idle-minutes"):
            iw.idle_limit_minutes("w1", row, bad)  # type: ignore[arg-type]
    for stored in ("3", 0, -2, False, [3], float("nan")):
        with pytest.raises(iw.Refused, match="stored wait_idle_minutes"):
            iw.idle_limit_minutes("w1", {**row, "wait_idle_minutes": stored}, None)


def test_wait_command_returns_the_verdict_code(
    cfg: dict[str, Any], area: Path, doubles: dict[str, Any], monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:  # fmt: skip
    row = started(cfg, area, monkeypatch, "claude")
    stale = iw.stamp(dt.datetime.fromtimestamp(stamped(row) - 3600).astimezone())
    write_registry(cfg, {"w1": {**row, "started": stale}})
    assert iw.wait(cfg, wait_args()) == 6 and "idle at prompt" in capsys.readouterr().out
    Path(row["result"]).write_text("done", encoding="utf-8")
    assert iw.wait(cfg, wait_args(idle_minutes=10**6)) == 0
    with pytest.raises(iw.Refused, match="not registered"):
        iw.wait(cfg, wait_args(name="nobody"))
    with pytest.raises(iw.Refused, match="--poll-seconds"):
        iw.wait(cfg, wait_args(poll_seconds=0))


def test_status_reports_progress_and_threshold(
    cfg: dict[str, Any], area: Path, doubles: dict[str, Any], monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:  # fmt: skip
    started(cfg, area, monkeypatch, "claude")
    assert iw.status(cfg, argparse.Namespace(name="w1")) == 0
    line = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert line["wait_idle_minutes"] == 3.0 and line["tool_running"] is False
    assert isinstance(line["progress_idle_minutes"], float)


def test_start_clears_markers_and_resume_clears_them(
    cfg: dict[str, Any], area: Path, doubles: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    row = idle_claude(cfg, area, monkeypatch)
    marker = Path(row["job"]) / "tool-running.toolu_9"
    marker.write_text("", encoding="utf-8")
    monkeypatch.setattr(iw, "resume_env", lambda row: ({"PATH": "y"}, {}))
    assert iw.chat(cfg, chat_args("next step")) == 0
    assert not marker.exists()  # the old console's running call ended with it


@pytest.mark.parametrize("backend", ["codex", "agy"])
def test_codex_and_agy_plans_take_the_role_value_and_refuse_a_bad_one(backend: str) -> None:
    role = {"wait_idle_minutes": 2.5}
    assert iw.role_idle_minutes(f"{backend} role 'r'", role) == 2.5
    for broken in (
        {},
        {"wait_idle_minutes": 0},
        {"wait_idle_minutes": "3"},
        {"wait_idle_minutes": True},
    ):
        with pytest.raises(iw.Refused, match="wait_idle_minutes"):
            iw.role_idle_minutes(f"{backend} role 'r'", broken)


def test_main_dispatches_wait_without_the_supervisor_gate() -> None:
    assert "wait" in iw.COMMANDS and "wait" not in iw.GATED_COMMANDS
    parsed = iw.parse_args(["wait", "--name", "w1", "--idle-minutes", "2.5", "--poll-seconds", "1"])
    assert (parsed.idle_minutes, parsed.poll_seconds, parsed.command) == (2.5, 1.0, "wait")
    assert iw.parse_args(["wait", "--name", "w1"]).idle_minutes is None
