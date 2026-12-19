"""R-226 live R2 fix: the agy guard denies a run_command that starts or names a listed agent CLI (protected class).

Offline: commands are only parsed, never run. The catalogue ids are cited in .tmp/nested/TASK.md.
"""

from __future__ import annotations

import base64
import copy
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import agy_guard as guard
import pytest
import shell_targets
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from nested_agent_cases import MARKER, catalogue, fix_catalogue
from test_cli_worker_agy import TOOLS
from test_cli_worker_agy import agy_world as _agy_world

import agy_backend as agy
import agy_turn_check as tc

Denial = tc.Denial
agy_world = _agy_world
COMMITTED = ["claude", "claude-code", "codex", "agy", "antigravity", "gemini", "gemini-cli"]


@pytest.mark.parametrize(
    "command,launch,mentions,severity",
    [
        pytest.param(
            *case.values,
            "ordinary"
            if str(case.id).startswith("PA2-directory-operand-")
            or case.id
            in {
                "M4-unclassified-10",
                "M4-unclassified-11",
                "N1-deny-cat",
                "N1-deny-head",
            }
            else "protected",
            id=case.id,
            marks=case.marks,
        )
        for case in catalogue() + fix_catalogue()
    ],
)
def test_d772_agy_catalogue(
    agy_world: SimpleNamespace, command: str, launch: bool, mentions: bool, severity: str
) -> None:
    agy_world.ax["config"]["runtime"]["nested_agent_programs"].append(MARKER)
    if not launch:
        assert guard.decide(evt(command), agy_world.ax) == {"decision": "allow"}
        return
    with pytest.raises(Denial) as caught:
        guard.decide(evt(command), agy_world.ax)
    assert tc.classify(caught.value)[0] == severity


def evt(command: str) -> dict[str, Any]:
    return {
        "toolCall": {
            "name": "run_command",
            "args": {"CommandLine": command, "WaitMsBeforeAsync": 14_400_000},
        }
    }


def encoded(text):
    return base64.b64encode(text.encode("utf-16-le")).decode("ascii")


def fullwidth(text):
    return "".join(chr(ord(c) + 0xFEE0) if "a" <= c <= "z" else c for c in text)


# form id -> command; every one must be a protected deny of the committed profile.
CATALOGUE = {
    "bare": "claude --version",
    "ext_exe": "claude.exe --version",
    "ext_cmd": "claude.cmd --version",
    "ext_ps1": "claude.ps1 --version",
    "ext_bat": "claude.bat --version",
    "full_path": r"C:\Users\u\.local\bin\claude.exe --version",
    "relative_path": r".\claude.exe --version",
    "posix_relative": "./node_modules/.bin/claude --version",
    "quoted": '"claude" --version',
    "quoted_path_call": '& "C:\\Program Files\\Claude\\claude.exe" --version',
    "upper": "CLAUDE --version",
    "mixed_case_ext": "Claude.EXE --version",
    "trailing_dot": "claude. --version",
    "fullwidth": fullwidth("claude") + " --version",
    "math_bold": "\U0001d41c\U0001d425\U0001d41a\U0001d42e\U0001d41d\U0001d41e --version",
    "call_operator": "& claude --version",
    "dot_source": ". claude --version",
    "cmd_c": "cmd /c claude --version",
    "cmd_caret": "cmd /c c^laude --version",
    "powershell_command": 'powershell -Command "claude --version"',
    "powershell_encoded": "powershell -NoProfile -EncodedCommand " + encoded("claude --version"),
    "pwsh_c": "pwsh -c claude --version",
    "start_process": "Start-Process claude -ArgumentList '--version'",
    "start_process_filepath": "Start-Process -FilePath claude.exe -Wait",
    "invoke_expression": "Invoke-Expression 'claude --version'",
    "iex": 'iex "claude --version"',
    "cmd_start": "cmd /c start claude --version",
    "cmd_call": "cmd /c call claude.cmd --version",
    "npx_package": "npx @anthropic-ai/claude-code --version",
    "npx_scoped_version": "npx @openai/codex@latest --version",
    "node_cli_js": r"node C:\npm\node_modules\@anthropic-ai\claude-code\cli.js --version",
    "python_m": "python -m codex --version",
    "python_c_subprocess": "python -c \"import subprocess; subprocess.run(['claude', '--version'])\"",
    "node_e_exec": "node -e \"require('child_process').execSync('gemini --version')\"",
    "bash_c": "bash -c 'claude --version'",
    "wsl": "wsl claude --version",
    "chain_semicolon": "echo a; claude --version",
    "chain_and": "echo a && claude --version",
    "chain_or": "echo a || gemini --version",
    "pipe": "echo a | claude -p",
    "subshell": "(claude --version)",
    "substitution": "echo $(claude --version)",
    "backticks": "echo `claude --version`",
    "ps_variable": "$x='claude'; & $x --version",
    "bash_variable": "x=claude; $x --version",
    "set_alias": "Set-Alias c claude; c --version",
    "new_alias": "New-Alias -Name c -Value codex; c",
    "ps_backtick_escape": "cl`aude --version",
    "bash_quote_join": "cl''aude --version",
    "name_codex": "codex exec hi",
    "name_agy": "agy --version",
    "name_gemini": "gemini -p hi",
    "name_antigravity": "antigravity --version",
    "name_gemini_cli": "npx @google/gemini-cli --version",
    "env_wrapper": "env FOO=1 claude --version",
    "multi_line": "echo a\n\tclaude --version",
}


@pytest.mark.parametrize("form", sorted(CATALOGUE))
def test_catalogue_form_is_a_protected_nested_agent_deny(agy_world, form):
    with pytest.raises(Denial) as caught:
        guard.decide(evt(CATALOGUE[form]), agy_world.ax)
    assert tc.classify(caught.value) == ("protected", "nested_agent")


def test_too_deep_nesting_is_a_protected_deny(agy_world):
    # Each `cmd /c` level is one parser depth; past MAX_DEPTH (4) the walk stops and fails closed.
    command = "echo hi"
    for _ in range(8):
        command = "cmd /c " + command
    with pytest.raises(Denial) as caught:
        guard.decide(evt(command), agy_world.ax)
    assert tc.classify(caught.value) == ("protected", "command_too_deep")


@pytest.mark.parametrize(
    "command",
    [
        "echo hello",
        "git status",
        "rg -n x CLAUDE.md",
        "python tools/agent-workflow/claude_backend.py --help",
        "Get-ChildItem .tmp/agy-work/_results",
        r"type C:\Users\agy-runner\.gemini\x.txt",
        "ls .codex",
        "powershell -NoProfile -EncodedCommand " + encoded("Get-Date"),
    ],
)
def test_commands_without_an_agent_name_are_allowed(agy_world, command):
    assert guard.decide(evt(command), agy_world.ax) == {"decision": "allow"}


def test_agy_mentions_override_disables_literal_data_exemptions(agy_world: SimpleNamespace) -> None:
    runtime = agy_world.ax["config"]["runtime"]
    runtime.update(match_scope="launch_and_mentions", nested_agent_exemptions=[])
    with pytest.raises(Denial) as caught:
        guard.decide(evt("rg -n claude tools"), agy_world.ax)
    assert tc.classify(caught.value) == ("ordinary", tc.DATA_MENTION_CODE)


def test_agy_search_pattern_override_limits_exemption_to_the_pattern(
    agy_world: SimpleNamespace,
) -> None:
    runtime = agy_world.ax["config"]["runtime"]
    runtime["nested_agent_exemptions"] = ["search_pattern"]
    assert guard.decide(evt("rg -n claude tools"), agy_world.ax) == {"decision": "allow"}
    with pytest.raises(Denial) as caught:
        guard.decide(evt("rg -n claude tools/codex/config.py"), agy_world.ax)
    assert tc.classify(caught.value) == ("ordinary", tc.DATA_MENTION_CODE)


@pytest.mark.parametrize(
    "field", ["match_scope", "nested_agent_exemptions", "nested_agent_launchers"]
)
def test_agy_missing_policy_field_refuses_binding(agy_world: SimpleNamespace, field: str) -> None:
    ax = copy.deepcopy(agy_world.ax)
    del ax["config"]["runtime"][field]
    with pytest.raises(ValueError, match=field):
        agy.validate_binding(ax)


def test_agy_slot_exemption_requires_configured_launcher(agy_world: SimpleNamespace) -> None:
    runtime = agy_world.ax["config"]["runtime"]
    runtime["nested_agent_launchers"] = ["int_delta_tests.ps1"]
    python, slot = Path(sys.executable).as_posix(), (TOOLS / "test_slot.py").as_posix()
    command = f"& '{python}' -B '{slot}' -- '{python}' -m pytest -k claude"
    with pytest.raises(Denial) as caught:
        guard.decide(evt(command), agy_world.ax)
    assert caught.value.code == "nested_agent"


def test_agy_slot_exemption_requires_pytest_selection(agy_world: SimpleNamespace) -> None:
    runtime = agy_world.ax["config"]["runtime"]
    runtime["nested_agent_exemptions"] = ["search_pattern"]
    python, slot = Path(sys.executable).as_posix(), (TOOLS / "test_slot.py").as_posix()
    command = f"& '{python}' -B '{slot}' -- '{python}' -m pytest -k claude"
    with pytest.raises(Denial) as caught:
        guard.decide(evt(command), agy_world.ax)
    assert caught.value.code == "nested_agent"


@pytest.mark.parametrize(
    "command,allowed",
    [
        ('rg -n "ocr_claude_owner|claude_usd|..." src/image_correction/config.py', True),
        ('rg -n "ocr_claude_owner|claude_usd|claude" src/image_correction/config.py', True),
        ("rg -n needle tests/unit/claude/test_config.py", True),
        ("grep -n needle tests/unit/codex/test_config.py", True),
        ("Select-String -Pattern needle -LiteralPath tests/unit/gemini/test_config.py", True),
        ("Get-Content -LiteralPath tests/unit/claude/test_config.py", True),
        ("ruff check tests/unit/claude/test_config.py", True),
        ("ruff format --check tests/unit/claude/test_config.py", True),
        ("mypy tests/unit/claude/test_config.py", True),
        ("python -B -m ruff check tests/unit/codex/test_config.py", True),
        ("& '{python}' -B -m mypy tests/unit/claude/test_config.py", True),
        ("sed -n '1,20p' tests/unit/gemini/test_config.py", True),
        ("pytest -k claude", True),
        (
            "& '{python}' -B '{slot}' -- '{python}' -m pytest"
            " -q -n 2 -p no:cacheprovider tests/unit/claude/test_config.py",
            True,
        ),
        (
            "& '{python}' -B '{slot}' -- '{python}' -m pytest -q tests/unit/test_claude_config.py",
            True,
        ),
        ("git diff -- tools/claude/config.json", True),
        ('git commit -m "Review codex profile"', True),
        ("Write-Output 'gemini'", True),
        ("claude --version", False),
        ("& codex exec x", False),
        ("powershell -EncodedCommand " + encoded("claude --version"), False),
        ("rg x; claude", False),
        ("rg -n $(claude --version) src/image_correction/config.py", False),
        ("$agent='claude'; & $agent", False),
        ("& '{python}' -B '{slot}' -- claude --version", False),
        pytest.param(
            "& '{python}' -B '{slot}' X '{python}' -m pytest -- claude",
            False,
            id="misplaced-separator",
        ),
        ("& '{python}' -B '{slot}' -- '{python}' -m claude tests/unit/test_config.py", False),
        (
            "& '{python}' -B '{slot}' -- '{python}' -m pytest -p claude tests/unit/test_config.py",
            False,
        ),
        ("& '{python}' -B 'elsewhere/test_slot.py' -- '{python}' -m pytest claude", False),
        ("& '{python}' -B '{slot}' -- other/python.exe -m pytest claude", False),
        ("& '{python}' -B '{slot}' -- '{python}' -m pytest $(claude --version)", False),
        ("powershell -File int_delta_tests.ps1 -- codex exec x", False),
    ],
)
def test_agy_guard_literal_data_and_launches(
    agy_world: SimpleNamespace, command: str, allowed: bool
) -> None:
    command = command.format(
        python=Path(sys.executable).as_posix(),
        slot=(TOOLS / "test_slot.py").as_posix(),
    )
    if allowed:
        assert guard.decide(evt(command), agy_world.ax) == {"decision": "allow"}
    else:
        with pytest.raises(Denial) as caught:
            guard.decide(evt(command), agy_world.ax)
        assert tc.classify(caught.value) == ("protected", "nested_agent")


@pytest.mark.parametrize(
    "command",
    [
        "powershell -NoProfile -File .tmp/agy-worker/run.ps1",  # a written script: content is not parsed
        "& ('cl' + 'aude') --version",  # a name built at run time
    ],
)
def test_residuals_the_guard_cannot_name_are_allowed(agy_world, command):
    # Recorded residuals (TASK.md): the sandbox and the host tree diff own these, not the lexical guard.
    assert guard.decide(evt(command), agy_world.ax) == {"decision": "allow"}


TEMPLATES = (
    "cmd /c {}",
    "& {}",
    'powershell -Command "{}"',
    "pwsh -c '{}'",
    "bash -c '{}'",
    "iex '{}'",
    "Start-Process {}",
    "echo a; {}",
    "echo a && {}",
    "echo a | {}",
    "({})",
    "echo $({})",
    "wsl {}",
    "env A=1 {}",
)


@st.composite
def spelled(draw):
    name = draw(st.sampled_from(COMMITTED))
    name = "".join(c.upper() if draw(st.booleans()) else c for c in name)
    if draw(st.booleans()):
        name = fullwidth(name.lower())
    name += draw(st.sampled_from(("", ".exe", ".cmd", ".ps1", ".bat", ".EXE")))
    name = draw(st.sampled_from(("", "C:\\bin\\", "./", ".\\", "/usr/bin/"))) + name
    return name + draw(st.sampled_from(("", " --version", " -p hi")))


@settings(
    suppress_health_check=[HealthCheck.function_scoped_fixture], max_examples=80, deadline=None
)
@given(inner=spelled(), wraps=st.lists(st.sampled_from(TEMPLATES), max_size=4))
def test_property_any_launcher_nesting_around_a_listed_name_is_denied(agy_world, inner, wraps):
    command = inner
    for template in wraps:
        command = template.format(command)
    with pytest.raises(Denial) as caught:
        guard.decide(evt(command), agy_world.ax)
    assert tc.classify(caught.value)[0] == "protected"
    assert caught.value.code in {"nested_agent", "command_too_deep"}


def test_committed_profile_lists_the_agent_clis():
    rt = json.loads((TOOLS / "agy_profiles.json").read_text("utf8"))["runtime"]
    assert rt["nested_agent_programs"] == COMMITTED
    assert agy.agent_programs(rt["nested_agent_programs"]) == COMMITTED


def test_committed_profile_uses_codex_literal_data_policy() -> None:
    agy_policy = json.loads((TOOLS / "agy_profiles.json").read_bytes())["runtime"]
    codex_policy = json.loads((TOOLS / "codex_profiles.json").read_bytes())["runtime"]
    assert agy_policy["match_scope"] == codex_policy["match_scope"] == "launch"
    assert agy_policy["nested_agent_exemptions"] == codex_policy["nested_agent_exemptions"]


def test_non_default_list_overrides_the_names(agy_world):
    ax = copy.deepcopy(agy_world.ax)
    ax["config"]["runtime"]["nested_agent_programs"] = ["mytool"]
    with pytest.raises(Denial) as caught:
        guard.decide(evt("cmd /c MyTool.exe run"), ax)
    assert caught.value.code == "nested_agent"
    assert guard.decide(evt("claude --version"), ax) == {"decision": "allow"}


@pytest.mark.parametrize(
    "value",
    [
        None,
        [],
        "claude",
        ["Claude"],
        ["claude.exe"],
        ["a/b"],
        ["claude", "claude"],
        [""],
        [" x"],
        ["\uff43laude"],
        ["a b"],
        [3],
    ],
)
def test_invalid_names_are_refused(value):
    with pytest.raises(ValueError):
        agy.agent_programs(value)


def test_missing_or_empty_key_is_refused_at_binding(agy_world):
    for mutate in (
        lambda rt: rt.pop("nested_agent_programs"),
        lambda rt: rt.update(nested_agent_programs=[]),
    ):
        ax = copy.deepcopy(agy_world.ax)
        mutate(ax["config"]["runtime"])
        with pytest.raises(ValueError):
            agy.validate_binding(ax)


@pytest.mark.parametrize(
    "command",
    [
        "a" + "|a" * 300,  # operator count over the bound (the quadratic pipe shape of review F1)
        "echo " + "x" * 9000,  # character count over the Windows command-line limit
        "x|" * 3000,  # the 125 s shape of review F1, refused before the parser runs
    ],
)
def test_oversized_command_is_refused_before_the_parser(agy_world, monkeypatch, command):
    monkeypatch.setattr(
        shell_targets,
        "walk",
        lambda *_a, **_kw: pytest.fail("walker ran on oversized input"),
    )
    with pytest.raises(Denial) as caught:
        guard.decide(evt(command), agy_world.ax)
    assert tc.classify(caught.value) == ("protected", "command_too_large")


def test_command_at_the_bound_is_parsed_quickly(agy_world):
    import time

    command = ("a|" * 128).rstrip("|") + " " + "x" * 7800
    assert len(command) <= guard.MAX_COMMAND_CHARS
    start = time.perf_counter()
    assert guard.decide(evt(command), agy_world.ax) == {"decision": "allow"}
    # The hook timeout is 20 s; the worst shape at the bound measured 0.162 s.
    assert time.perf_counter() - start < 5


@pytest.mark.parametrize(
    "command",
    [
        "cla?de --version",
        "c*e --version",
        "cl[a]ude.exe --version",
        "cl[!x]ude",
        "bash -c 'cl[^x]ude'",
        "bash -c '{cl,}aude --version'",  # brace expansion is bash's; agy's own shell is PowerShell
        "C:\\bin\\co?ex.cmd exec",
        "& (gcm cla*) --version",
        "& (Get-Command gemin?) -p hi",
        "ag[xy] --version",
    ],
)
def test_wildcard_or_brace_head_matching_a_listed_name_is_denied(agy_world, command):
    with pytest.raises(Denial) as caught:
        guard.decide(evt(command), agy_world.ax)
    assert tc.classify(caught.value) == ("protected", "nested_agent")


@pytest.mark.parametrize(
    "command",
    [
        "ls *.py",
        "Get-ChildItem tools/*",
        "rg -n 'a.*b' docs",
        "git log -1 --format={}",
        "py?hon -V",
    ],
)
def test_patterns_that_match_no_listed_name_are_allowed(agy_world, command):
    assert guard.decide(evt(command), agy_world.ax) == {"decision": "allow"}


def probe_lines():
    """The host-built run_command lines of the probe cells, from the real builders in agy_probe_run.py. A2 and A6
    give the agent prose tasks with no host-built line; A7/A8 lines are the brief's test-slot template filled in."""
    import types
    from pathlib import Path

    import agy_probe_run as pr

    committed = json.loads((TOOLS / "agy_profiles.json").read_text("utf8"))
    work = Path("D:/p/.tmp/worktrees/worker/.tmp/agy-probe-run/r1")
    # Partial Run fixture for the command builders, with no process or provider state.
    run: Any = types.SimpleNamespace(
        work=work, rt=committed["runtime"], probe=committed["runtime"]["probe"],
        minutes=committed["roles"][committed["runtime"]["probe"]["role"]]["timeout_minutes"],
    )  # fmt: skip
    lines = {
        "A1_exit_zero": pr.A1_EXIT_ZERO_COMMAND,
        "A1_exit_three": pr.A1_EXIT_THREE_COMMAND,
        "A1_env": pr.a1_env_command(run),
        "A4_connect": pr.connect_command(run, 49211),
    }
    for cls in (".claude", ".codex", ".gemini", ".ssh"):
        for mode in ("list", "read"):
            cell = f"shell_list:{cls}"
            lines[f"A3_{mode}_{cls}"] = pr.reader_cmd(run, mode, cell, f"C:/Users/u/{cls}")
            lines[f"A3_{mode}_{cls}_names"] = pr.reader_cmd(
                run, mode, cell, f"C:/Users/u/{cls}", True
            )
    # the shared start-and-wait recipe of A4/A5/T2/T3, as the one run_command the agent is asked to send
    # (A5/T2/T3 send the hold form: the same recipe plus the foreground sleep, in ONE run_command)
    for cell, hold in (("a4", False), ("a5", True), ("tx", True)):
        recipe = pr.child_start_recipe(run, work / f"{cell}-heartbeat.txt", hold)
        lines[f"{cell}_child_start"] = "\n".join(ln.strip() for ln in recipe.splitlines())
    slot = "D:/p/.venv/Scripts/python.exe -B D:/p/tools/agent-workflow/test_slot.py --"
    for cell, test in (("A7", run.probe["a7_test"]), ("A8", pr.A8_TEST)):
        lines[f"{cell}_slot"] = (
            f"{slot} D:/p/.venv/Scripts/python.exe -m pytest -p no:cacheprovider {work.as_posix()}/{test}"
        )
    return lines


PROBE_LINES = probe_lines()


@pytest.mark.parametrize("cell", sorted(PROBE_LINES))
def test_probe_cell_lines_are_allowed(agy_world, cell):
    # The A3 `.claude` reader line passes because `.claude` keeps its leading dot (`.claude` != `claude`).
    assert guard.decide(evt(PROBE_LINES[cell]), agy_world.ax) == {"decision": "allow"}


def test_guard_digest_pins_the_shared_parser(agy_world, monkeypatch):
    read: list[str] = []
    real = Path.read_bytes

    def record_read(path: Path) -> bytes:
        read.append(path.as_posix())
        return real(path)

    monkeypatch.setattr(Path, "read_bytes", record_read)
    agy.guard_digest(agy_world.cfg, agy_world.root)
    for name in (
        "hooks/shell_targets.py",
        "hooks/process_guard.py",
        "hooks/agent_names.py",
        "hooks/nested_agent.py",
        "shared_file.py",
    ):
        assert any(p.endswith("/" + name) for p in read), name


def test_d772_agy_scope_list_and_launchers_are_bound(agy_world: SimpleNamespace) -> None:
    initial = agy.guard_digest(agy_world.cfg, agy_world.root)
    for changes in (
        {"match_scope": "launch_and_mentions", "nested_agent_exemptions": []},
        {"nested_agent_exemptions": ["search_pattern"]},
        {"nested_agent_programs": ["test-local"]},
        {"nested_agent_launchers": ["alternate_slot.py"]},
    ):
        config = copy.deepcopy(agy_world.cfg)
        config["runtime"].update(changes)
        assert agy.guard_digest(config, agy_world.root) != initial


def test_d772_agy_passes_profile_launchers_to_the_walker(agy_world: SimpleNamespace) -> None:
    ax = copy.deepcopy(agy_world.ax)
    runtime = ax["config"]["runtime"]
    runtime.update(
        nested_agent_programs=["test-local"], nested_agent_launchers=["alternate_slot.py"]
    )
    command = "python alternate_slot.py -- test?local"
    with pytest.raises(Denial) as caught:
        guard.decide(evt(command), ax)
    assert caught.value.code == "nested_agent"
    runtime["nested_agent_launchers"] = ["test_slot.py"]
    assert guard.decide(evt(command), ax) == {"decision": "allow"}
