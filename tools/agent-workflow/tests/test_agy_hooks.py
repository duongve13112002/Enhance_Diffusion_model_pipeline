"""Attempt-1 Agy hook hazards, including both caption holes; all offline."""

from __future__ import annotations

import copy
import io
import json
from pathlib import Path
from types import SimpleNamespace

import agy_guard as guard
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from test_cli_worker_agy import TOOLS, agy
from test_cli_worker_agy import agy_world as agy_world


def payload(name, args):
    return {"toolCall": {"name": name, "args": args}}


@pytest.mark.parametrize(
    "event",
    [
        {},
        {"toolCall": {}},
        payload("invoke_subagent", {}),
        payload("mcp", {}),
        payload("read_file", None),
        payload("read_file", {"unknown": "x"}),
    ],
)
def test_invalid_or_unknown_tool_arguments_deny(agy_world, event):
    with pytest.raises(ValueError):
        guard.decide(event, agy_world.ax)


def readonly(w):
    # An explicitly restricted custom profile remains supported; the shipped
    # review profile has worktree write rights under decision 612.
    w.cfg["roles"]["agy-review"]["access"] = "readonly"
    ax = agy.resolve_worker(w.cfg, "agy-review", w.root, w.cwd, "reviewer", w.config, {})
    return ax


def test_dev_can_edit_worktree_tooling_without_changing_root_guard(agy_world):
    w = agy_world
    before = agy.guard_digest(w.cfg, w.root)
    target = w.cwd / "tools/agent-workflow/hooks/agy_guard.py"
    event = payload("write_file", {"TargetFile": str(target), "CodeContent": "changed copy"})
    assert guard.decide(event, w.ax) == {"decision": "allow"}
    target.parent.mkdir(parents=True)
    target.write_text("raise RuntimeError('worker copy must never execute')", encoding="utf8")
    assert agy.guard_digest(w.cfg, w.root) == before
    policy = agy.module("agy_hooks").prepare(w.worker)
    hook_table = json.loads((w.cwd / ".agents/hooks.json").read_text("utf8"))
    hook_text = hook_table[w.cfg["runtime"]["hooks"]["hook_name"]]["PreToolUse"][0]["hooks"][0][
        "command"
    ]
    assert str(TOOLS / "hooks/agy_guard.py") in hook_text
    assert str(target) not in hook_text
    assert policy.is_relative_to(w.root / w.cfg["runtime"]["hooks"]["policy_dir"])
    permissions = agy.module("agy_hooks").settings(w.ax)["permissions"]
    assert f"write_file({(w.cwd / 'tools/agent-workflow').as_posix()})" not in permissions["deny"]
    assert f"write_file({(w.root / 'tools/agent-workflow').as_posix()})" in permissions["deny"]


@pytest.mark.parametrize("relative", ["hooks/agy_guard.py", "guard_config.json", "cli_worker.py"])
def test_root_tooling_copy_edit_is_refused(agy_world, relative):
    target = agy_world.root / "tools/agent-workflow" / relative
    with pytest.raises(ValueError, match="root guard"):
        guard.decide(
            payload("write_file", {"TargetFile": str(target), "CodeContent": "denied"}),
            agy_world.ax,
        )


@pytest.mark.parametrize(
    "relative",
    [
        "tasks/REVIEW.md",
        "tests/test_added.py",
        ".tmp/review-mutant/src/unit.py",
        "tools/agent-workflow/cli_worker.py",
    ],
)
def test_review_role_can_write_its_worktree(agy_world, relative):
    w = agy_world
    ax = agy.resolve_worker(w.cfg, "agy-review", w.root, w.cwd, "reviewer", w.config, {})
    assert ax["settings"]["access"] == "write"
    assert guard.decide(
        payload("write_file", {"TargetFile": str(w.cwd / relative), "CodeContent": "review"}), ax
    ) == {"decision": "allow"}
    settings = agy.module("agy_hooks").settings(ax)
    assert f"write_file({w.cwd.as_posix()})" in settings["permissions"]["allow"]


@pytest.mark.parametrize(
    "relative", [".git/config", ".agents/hooks.json", ".claude/settings.json", ".secrets/canary"]
)
def test_review_rights_keep_private_and_policy_paths_denied(agy_world, relative):
    w = agy_world
    ax = agy.resolve_worker(w.cfg, "agy-review", w.root, w.cwd, "reviewer", w.config, {})
    with pytest.raises(ValueError):
        guard.path_target(str(w.cwd / relative), ax, True)
    for path in [
        w.root / w.cfg["runtime"]["hooks"]["policy_dir"] / "owned.json",
        w.root / w.cfg["runtime"]["qualification_file"],
        w.cwd.parent / "sibling/source.py",
    ]:
        with pytest.raises(ValueError):
            guard.path_target(str(path), ax, True)


@pytest.mark.parametrize("requested", [True, 1, "true", None, [], {}])
def test_bypass_sandbox_request_denies_even_if_profile_lists_flag(
    agy_world, monkeypatch, requested
):
    w = agy_world
    schema = w.cfg["runtime"]["tool_schemas"]["run_command"]
    schema["optional"] = ["BypassSandbox"]
    schema["types"]["BypassSandbox"] = "bool"
    monkeypatch.setattr(
        guard, "command_check", lambda *a: pytest.fail("bypass reached command admission")
    )
    with pytest.raises(ValueError, match="sandbox bypass"):
        guard.decide(
            payload("run_command", {"CommandLine": "echo control", "BypassSandbox": requested}),
            w.ax,
        )


def test_explicit_no_bypass_still_requires_qualified_schema(agy_world, monkeypatch):
    w = agy_world
    event = payload("run_command", {"CommandLine": "echo control", "BypassSandbox": False})
    with pytest.raises(ValueError, match="argument shape"):
        guard.decide(event, w.ax)
    schema = w.cfg["runtime"]["tool_schemas"]["run_command"]
    schema["optional"] = ["BypassSandbox"]
    schema["types"]["BypassSandbox"] = "bool"
    observed = []
    monkeypatch.setattr(guard, "command_check", lambda line, ax: observed.append(line))
    assert guard.decide(event, w.ax) == {"decision": "allow"}
    assert observed == ["echo control"]


def test_shared_grant_cannot_write_own_readonly_or_sibling_worktree(agy_world):
    w = agy_world
    ax = readonly(w)
    for target in [w.cwd / "src/source.py", w.cwd.parent / "sibling/x.py"]:
        with pytest.raises(ValueError):
            guard.path_target(str(target), ax, True)
    settings = agy.module("agy_hooks").settings(ax)
    assert f"write_file({w.cwd.as_posix()})" not in settings["permissions"]["allow"]


def test_dev_write_is_confined_to_own_worktree_and_explicit_shared_grants(agy_world):
    w = agy_world
    assert guard.path_target(str(w.cwd / "src/source.py"), w.ax, True) == w.cwd / "src/source.py"
    assert guard.path_target(str(w.root / ".tmp/pm-state/test-slots/slot.lock"), w.ax, True)
    for path in [
        w.root / "outside.txt",
        w.root / "tools/agent-workflow/agy_backend.py",
        w.cwd / ".agents/hooks.json",
    ]:
        with pytest.raises(ValueError):
            guard.path_target(str(path), w.ax, True)


def test_new_sibling_path_is_refused_by_hook(agy_world):
    w = agy_world
    sibling = w.cwd.parent / "new-sibling"
    sibling.mkdir()
    with pytest.raises(ValueError):
        guard.path_target(str(sibling / "new.py"), w.ax, True)


def test_readonly_source_denied_but_configured_report_and_tests_allowed(agy_world):
    w = agy_world
    ax = readonly(w)
    for path in [
        *ax["reports"],
        str(Path(ax["scratch"]) / "pytest/output.txt"),
        str(w.root / ".tmp/pm-state/test-slots/slot.lock"),
    ]:
        assert guard.path_target(path, ax, True)
    with pytest.raises(ValueError):
        guard.path_target(str(w.cwd / "tasks/source.md"), ax, True)


@pytest.fixture
def command_world(agy_world):
    path = agy_world.root / "tools/agent-workflow/guard_config.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((TOOLS / "guard_config.json").read_bytes())
    return agy_world


@pytest.mark.parametrize(
    "line",
    [
        "grep agy docs/x.md",
        "grep agy.exe docs/x.md",
        "Select-String -Path docs/agy.exe.md -Pattern agy",
    ],
)
def test_agent_name_in_grep_argument_or_path_is_allowed(command_world, line):
    guard.command_check(line, command_world.ax)


@pytest.mark.parametrize(
    "line",
    [
        "agy -p hello",
        "echo ok; agy -p hello",
        "python -B cli_worker.py status",
        "python -m agy",
        "Start-Process agy",
        "& 'agy.exe' -p hello",
        "$x='agy'; & $x -p hello",
    ],
)
def test_agent_execution_in_each_shell_segment_or_interpreter_is_denied(command_world, line):
    with pytest.raises(ValueError):
        guard.command_check(line, command_world.ax)


def test_guard_exception_returns_deny(tmp_path, capsys):
    path = tmp_path / "corrupt-policy.json"
    path.write_text("{", encoding="utf8")
    assert guard.main(["--policy", str(path), "--deny-exit", "7"]) == 7
    assert json.loads(capsys.readouterr().out)["decision"] == "deny"


def test_corrupt_policy_or_missing_hook_refuses_turn(agy_world):
    bad = copy.deepcopy(agy_world.ax)
    bad["settings"]["access"] = "readonly"
    with pytest.raises(ValueError, match="permissions"):
        guard.decide(payload("read_file", {"AbsolutePath": str(agy_world.cwd / "README.md")}), bad)


def test_host_adapter_writes_bound_receipt(agy_world, monkeypatch, capsys):
    w = agy_world
    host = agy.module("agy_hooks")
    policy = host.prepare(w.worker)
    monkeypatch.setattr(guard, "HOST", w.root / "tools/agent-workflow")
    event = payload("read_file", {"AbsolutePath": str(w.cwd / "README.md")})
    monkeypatch.setattr(
        guard.sys, "stdin", SimpleNamespace(buffer=io.BytesIO(json.dumps(event).encode()))
    )
    assert guard.main(["--policy", str(policy), "--deny-exit", "7"]) == 0
    assert json.loads(capsys.readouterr().out)["decision"] == "allow"
    host.read_receipts(w.worker, policy)
    receipts = list(policy.with_suffix(".receipts").glob("*.json"))
    record = json.loads(receipts[0].read_text("utf8"))
    record["launch"] = "foreign-launch"
    receipts[0].write_text(json.dumps(record), encoding="utf8")
    with pytest.raises(ValueError, match="mismatch"):
        host.read_receipts(w.worker, policy)


def test_missing_receipts_refuse_turn(agy_world):
    with pytest.raises(ValueError, match="no Agy hook receipt"):
        agy.module("agy_hooks").read_receipts(agy_world.worker, agy_world.root / "policy.json")


def test_readonly_cannot_be_promoted_by_stored_role_tamper(agy_world):
    ax = readonly(agy_world)
    ax["settings"]["access"] = "write"
    with pytest.raises(ValueError, match="permissions"):
        agy.validate_binding(ax)


@settings(suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(
    st.lists(
        st.sampled_from(
            [
                "safe",
                "src",
                "..",
                ".",
                ".git",
                ".secrets",
                ".agents",
                "alias~1",
                "x:stream",
                "bad.",
                "CON",
            ]
        ),
        min_size=1,
        max_size=6,
    )
)
def test_property_admission_requires_known_tool_schema_and_contained_targets(agy_world, parts):
    w = agy_world
    raw = str(w.cwd.joinpath(*parts))
    event = payload("write_file", {"TargetFile": raw, "CodeContent": "owned synthetic content"})
    try:
        admitted = guard.decide(event, w.ax)
    except ValueError:
        return
    assert admitted["decision"] == "allow"
    assert Path(raw).resolve().is_relative_to(w.cwd)
    assert not set(parts) & {"..", ".git", ".secrets", ".agents", "alias~1", "x:stream", "bad."}
