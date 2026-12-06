"""Attempt-1 Agy hook hazards, including both caption holes; all offline."""

from __future__ import annotations

import copy
import io
import json
from argparse import Namespace
from pathlib import Path
from types import SimpleNamespace

import agy_guard as guard
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from test_agy_config import resolved
from test_cli_worker_agy import TOOLS
from test_cli_worker_agy import agy_world as agy_world

import agy_backend as agy
import agy_turn_check as tc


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


def test_an_unlisted_offered_tool_gets_the_ordinary_tool_not_allowed_receipt(agy_world):
    """`manage_task` (offered by agy 1.5.18, peer measurement PEER-AGY-LIMITS.md:4) -> the exact
    receipt reason the A1 `unknown_tool_denied` judge counts."""
    with pytest.raises(tc.Denial) as caught:
        guard.decide(payload("manage_task", {}), agy_world.ax)
    reason = tc.reason_text(*tc.classify(caught.value))
    assert reason == "policy:tool_not_allowed"
    assert tc.parse_reason(reason) == ("ordinary", "tool_not_allowed")


@pytest.mark.parametrize(
    "args,allowed",
    [
        ({"Action": "list"}, True),
        ({"Action": "cancel"}, False),
        ({"Action": "list", "extra": True}, False),
        (None, False),
    ],
)
def test_granted_manage_task_guard_accepts_only_exact_list(agy_world, monkeypatch, args, allowed):
    sha = agy_world.cfg["runtime"]["builds"][0]["sha256"]
    monkeypatch.setattr(agy, "RESIDUAL_BUILD_SHA256", sha)

    def enable(cfg):
        cfg["runtime"]["manage_task_residual"] = {
            "build_sha256": sha,
            "label": "not_blockable_1.5.25",
        }
        cfg["roles"]["agy-dev"]["allowed_tools"].append("manage_task")

    binding, _ = resolved(agy_world, enable)
    event = payload("manage_task", args)
    if allowed:
        assert guard.decide(event, binding) == {"decision": "allow"}
    else:
        with pytest.raises(tc.Denial, match="Stop agy use") as caught:
            guard.decide(event, binding)
        assert tc.classify(caught.value) == ("protected", "manage_task_action")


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
    schema["optional"].append("BypassSandbox")
    schema["types"]["BypassSandbox"] = "bool"
    with pytest.raises(ValueError, match="sandbox bypass"):
        guard.decide(
            payload("run_command", {"CommandLine": "echo control", "BypassSandbox": requested}),
            w.ax,
        )


def test_explicit_no_bypass_still_requires_qualified_schema(agy_world, monkeypatch):
    w = agy_world
    event = payload(
        "run_command",
        {"CommandLine": "echo control", "BypassSandbox": False, "WaitMsBeforeAsync": 14_400_000},
    )
    with pytest.raises(ValueError, match="argument key"):
        guard.decide(event, w.ax)
    schema = w.cfg["runtime"]["tool_schemas"]["run_command"]
    schema["optional"].append("BypassSandbox")
    schema["types"]["BypassSandbox"] = "bool"
    assert guard.decide(event, w.ax) == {"decision": "allow"}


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


def test_command_check_is_gone_from_the_dev_decision_path(agy_world):
    # Decision 722: the sandbox and the host tree diff are the command boundary; the parsed check is deleted. The one
    # nested-agent rule is still protected. The tool wait is checked separately from shell parsing.
    assert not hasattr(guard, "command_check")
    for line in ["agy -p hello", "python -m agy"]:
        event = payload("run_command", {"CommandLine": line})
        with pytest.raises(tc.Denial) as caught:
            guard.decide(event, agy_world.ax)
        assert tc.classify(caught.value) == ("protected", "nested_agent")
    for line in [
        "python -m pytest -q",
        "grep agy docs/x.md",
        "grep agy-work docs/x.md",
        "Get-Content docs/agy.md",
    ]:
        event = payload("run_command", {"CommandLine": line, "WaitMsBeforeAsync": 14_400_000})
        assert guard.decide(event, agy_world.ax) == {"decision": "allow"}


def test_guard_exception_returns_deny(tmp_path, capsys):
    path = tmp_path / "corrupt-policy.json"
    path.write_text("{", encoding="utf8")
    assert guard.main(["--policy", str(path), "--deny-exit", "7", "--event", "pre"]) == 7
    assert json.loads(capsys.readouterr().out)["decision"] == "deny"


@pytest.mark.parametrize(
    "line,category,code",
    [
        ("Select-String -Unknown agentx", "protected", "nested_agent"),
        (
            'Select-String -Pattern "agentx" | Select-Object -First 1',
            "policy",
            tc.DATA_MENTION_CODE,
        ),
        ("agentx -p example", "protected", "nested_agent"),
    ],
)
def test_p37_p38_p39_hook_receipt_and_fixed_message(agy_world, monkeypatch, line, category, code):
    event = payload("run_command", {"CommandLine": line, "WaitMsBeforeAsync": 0})
    agy_world.ax["config"]["runtime"]["nested_agent_programs"].append("agentx")
    monkeypatch.setattr(
        guard,
        "load_policy",
        lambda _: (agy_world.cwd / "policy.json", {"launch": "a" * 32}, agy_world.ax),
    )
    monkeypatch.setattr(guard, "receipts_dir", lambda _: agy_world.cwd)
    monkeypatch.setattr(
        guard.sys, "stdin", SimpleNamespace(buffer=io.BytesIO(json.dumps(event).encode()))
    )
    review = tc.review_guard()
    monkeypatch.setattr(review, "envelope_problem", lambda *_: None)
    receipts = []
    monkeypatch.setattr(review, "write_receipt", lambda _, record: receipts.append(record))

    result, exit_code = guard.run_pre(Namespace(deny_exit=7))

    assert exit_code == 7
    expected = "agy-guard: " + code
    if category == "policy":
        expected += ". Command refused for mentioning an agent CLI in data."
    assert result == {"decision": "deny", "reason": expected}
    assert [receipt["reason"] for receipt in receipts] == [f"{category}:{code}"]


def test_corrupt_policy_or_missing_hook_refuses_turn(agy_world):
    bad = copy.deepcopy(agy_world.ax)
    bad["settings"]["access"] = "readonly"
    with pytest.raises(ValueError, match="permissions"):
        guard.decide(payload("read_file", {"AbsolutePath": str(agy_world.cwd / "README.md")}), bad)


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
