"""Unit tests for cli_worker.py command building (no claude process is started)."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path, PurePosixPath, PureWindowsPath

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "cli_worker.py"
spec = importlib.util.spec_from_file_location("cli_worker", SCRIPT)
assert spec is not None and spec.loader is not None
cw = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cw)

WORKER = {"model": "haiku", "effort": "low", "session_id": "sid-1", "hooks": {}}


def test_default_command_has_no_mcp_flags() -> None:
    cmd = cw.build_command(WORKER, "hello", resume=False)
    assert "--strict-mcp-config" not in cmd and "--mcp-config" not in cmd
    assert cmd[-1] == "hello" and cmd[cmd.index("--session-id") + 1] == "sid-1"


def test_minimal_mcp_uses_strict_empty_config() -> None:
    cmd = cw.build_command({**WORKER, "mcp": "minimal"}, "hello", resume=True)
    assert "--strict-mcp-config" in cmd
    assert json.loads(cmd[cmd.index("--mcp-config") + 1]) == {"mcpServers": {}}
    assert cmd[cmd.index("--resume") + 1] == "sid-1" and "--session-id" not in cmd


def test_workers_without_hooks_need_no_venv(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom() -> str:
        raise AssertionError("venv_python must not be called without hooks")

    monkeypatch.setattr(cw, "venv_python", boom)
    assert cw.hook_settings({}) is cw.SETTINGS
    assert (
        cw.hook_settings({"process_guard": False, "ctx_nudge": "off", "loop_window": 0})
        is cw.SETTINGS
    )


def test_hook_settings_wires_each_enabled_hook(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cw, "venv_python", lambda: "py")
    full = cw.hook_settings({"process_guard": True, "ctx_nudge": "10,20", "loop_window": 3})
    pre = full["hooks"]["PreToolUse"][0]["hooks"][0]
    post = full["hooks"]["PostToolUse"][0]["hooks"][0]
    assert pre["args"][-1].endswith("hooks/process_guard.py")
    assert post["args"][-4:] == ["--thresholds", "10,20", "--loop-window", "3"]
    only_guard = cw.hook_settings({"process_guard": True, "ctx_nudge": "off", "loop_window": 0})
    assert "PostToolUse" not in only_guard["hooks"]


@pytest.mark.parametrize(
    ("text", "expected"),
    [("off", "off"), ("", "off"), ("1000,2000", "1000,2000")],
)
def test_validate_ctx_nudge_accepts(text: str, expected: str) -> None:
    assert cw.validate_ctx_nudge(text) == expected


@pytest.mark.parametrize("text", ["abc", "0,5", "5,5", "9,3", "-1"])
def test_validate_ctx_nudge_rejects(text: str) -> None:
    with pytest.raises(SystemExit):
        cw.validate_ctx_nudge(text)


def test_permission_path_syntax() -> None:
    assert cw.permission_path(PureWindowsPath("D:/proj/repo")) == "//d/proj/repo"
    assert cw.permission_path(PurePosixPath("/home/dev/repo")) == "//home/dev/repo"


def test_secrets_deny_rules_follow_the_project_root() -> None:
    deny = cw.SETTINGS["permissions"]["deny"]
    assert f"Read({cw.permission_path(cw.ROOT)}/.secrets/**)" in deny
