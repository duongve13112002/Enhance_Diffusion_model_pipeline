"""What a Codex worker is told about its shell, checked against the guard that judges it. Every event is a synthetic
double, never live evidence; nothing here runs a command or starts a worker."""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

TOOLS = Path(__file__).resolve().parents[1]
ROOT = TOOLS.parents[1]
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(TOOLS / "hooks"))
import codex_guard as guard  # noqa: E402
import guard_config  # noqa: E402
import tool_guard  # noqa: E402

import codex_hooks as host  # noqa: E402
import interactive_worker as iw  # noqa: E402

PROFILES = json.loads((TOOLS / "codex_profiles.json").read_text("utf-8"))
SHELL_REFUSAL = guard.TOOL_INPUT_REFUSED


@pytest.fixture(autouse=True)
def delete_helper(monkeypatch: pytest.MonkeyPatch) -> None:
    """Labelled double: a work tree has no interpreter of its own to name."""
    monkeypatch.setattr(iw, "delete_command", lambda: "DELETE")


def role_tools(role: str) -> list[str]:
    tools: list[str] = PROFILES["roles"][role]["hook_allowed_tools"]
    return tools


def prompt(backend: str, **more: Any) -> str:
    return iw.brief_prompt(Path("C:/b.md"), Path("C:/wt"), Path("C:/r.md"), backend, **more)


def admit(
    command: str, role: str, monkeypatch: pytest.MonkeyPatch, platform: str, tool: str = "Bash"
) -> str:
    """The note of an admitted call of an interactive worker whose work tree is this checkout."""
    runtime = PROFILES["runtime"]
    policy = {
        "allowed_tools": role_tools(role),
        "root": str(ROOT),
        "cwd": str(ROOT),
        "options": runtime["hooks"],
        "nested_agent": runtime,
        "deny_guard": True,
        "deny": [str(ROOT / "denied-area")],
    }
    # Platform double: selects the shell grammar only.
    monkeypatch.setattr(guard, "sys", SimpleNamespace(platform=platform))
    event = {"tool_name": tool, "tool_input": {"command": command}, "cwd": str(ROOT)}
    reply = guard.admit(event, policy)
    return str(reply.get("hookSpecificOutput", {}).get("additionalContext", ""))


def recommended(role: str, platform: str) -> list[str]:
    """The example commands a role is shown. The other quoted phrases name what it must not use."""
    text = iw.codex_shell_rule(platform) + iw.codex_write_rule(role_tools(role), platform)
    named = (SHELL_REFUSAL, "python -c", "node -e")
    return [item for item in re.findall(r"`([^`]+)`", text) if " " in item and item not in named]


def started_prompt(role: str) -> str:
    """The prompt argument of a new Codex console, built by the launcher's own argv function."""
    row = {
        "backend": "codex",
        "argv": ["codex"],
        "cwd": "C:/wt",
        "codex": {"hook_allowed_tools": role_tools(role)},
    }
    return iw.turn_argv(row, prompt("codex"), resume=False)[-1]


@pytest.mark.parametrize("role", sorted(PROFILES["roles"]))
def test_a_new_codex_worker_is_told_the_write_tool_of_its_role(role: str) -> None:
    text = started_prompt(role)
    assert text == f"{prompt('codex')} {iw.codex_write_rule(role_tools(role))}"
    assert iw.codex_shell_rule() in text and SHELL_REFUSAL in text
    assert ("Write files with the apply_patch tool." in text) is ("apply_patch" in role_tools(role))
    assert ("You have no patch tool" in text) is ("apply_patch" not in role_tools(role))
    assert "(`python -c`, `node -e`) or a here-document" in text
    assert "file tool" not in text and '"' not in text


def test_the_write_tool_comes_from_the_tool_list_not_the_role_name() -> None:
    assert "apply_patch tool." in iw.codex_write_rule(["apply_patch"])
    assert "no patch tool" in iw.codex_write_rule(["Bash", "view_image"])


def test_a_resumed_worker_gets_the_message_alone() -> None:
    """The thread already holds the start prompt."""
    row = {"backend": "codex", "argv": ["codex"], "cwd": "C:/wt", "thread": "th-123456789"}
    assert iw.turn_argv(row, "more", resume=True)[-1] == "more"


def test_the_other_backends_keep_their_prompt() -> None:
    tail = (
        "Use absolute paths for every file you write, and write files with the file tool or a command that names "
        "the literal path (never a path held in a shell variable: the guard refuses it). Keep commands in the "
        "foreground. Delete scratch folders only with `DELETE`, never with `rm -rf` or `Remove-Item -Recurse`. As "
        "your very last step write your report to C:/r.md."
    )
    head = "Read the complete task message at C:/b.md and do that task. Work in C:/wt. "
    assert prompt("claude") == head + tail
    context = Path("C:/wt/.tmp/g.md")
    no_git = iw.AGY_NO_GIT.format(context=context.as_posix())
    assert prompt("agy", git_context=context) == head + no_git + tail


@pytest.mark.parametrize("platform", ["win32", "linux"])
@pytest.mark.parametrize("role", sorted(PROFILES["roles"]))
def test_the_guard_admits_every_command_the_prompt_recommends(
    role: str, platform: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    commands = recommended(role, platform)
    patch_tool = "apply_patch" in role_tools(role)
    assert len(commands) == (3 if patch_tool else 5)
    appends = [item for item in commands if item.startswith("Add-Content ") or " >> " in item]
    assert len(appends) == (0 if patch_tool else 1)
    # The write tool is named by the role rule alone.
    assert "apply_patch" not in iw.codex_shell_rule(platform)
    target = (ROOT / ".tmp" / "start-prompt-example.md").as_posix()
    for command in commands:
        admit(command.replace("<absolute path>", target), role, monkeypatch, platform)
    patch = f"*** Begin Patch\n*** Add File: {target}\n+line 1\n+line 2\n*** End Patch"
    if patch_tool:
        admit(patch, role, monkeypatch, platform, "apply_patch")
    else:
        with pytest.raises(guard.ToolNotAllowedError):
            admit(patch, role, monkeypatch, platform, "apply_patch")


@pytest.mark.parametrize("platform", ["win32", "linux"])
def test_the_guard_refuses_the_words_the_prompt_names(
    platform: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Both write forms, first and append, with one named word or sign in the text."""
    forms = [item for item in recommended("codex-scout", platform) if "<absolute path>" in item]
    assert len(forms) == 2
    target = (ROOT / ".tmp" / "start-prompt-example.md").as_posix()
    words = [
        "a * b",
        "about ~100",
        "codex",
        "claude",
        "agy",
        "gemini",
        "read .secrets",
        "plan B: skip",
    ]
    if platform == "linux":
        words.append("a ` tick")
    for form in forms:
        command = form.replace("<absolute path>", target)
        for word in words:
            text = command.replace("line 1", word).replace("line 3", word)
            assert text != command
            with pytest.raises(guard.AdmissionRefusalError, match=SHELL_REFUSAL):
                admit(text, "codex-scout", monkeypatch, platform)


@pytest.mark.parametrize("platform", ["win32", "linux"])
@pytest.mark.parametrize(
    "command",
    [
        "python -c 'x = 1\ny = 2'",
        "python -c '" + "x = 1; " * 40 + "'",
        "node -e 'let x = 1\nlet y = 2'",
        "node -e '" + "x = 1; " * 40 + "'",
    ],
)
def test_the_guard_refuses_the_inline_code_the_prompt_names(
    command: str, platform: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(guard.AdmissionRefusalError, match=SHELL_REFUSAL):
        admit(command, "codex-scout", monkeypatch, platform)


@pytest.mark.parametrize(
    "platform,command",
    [
        ("win32", "Write-Output $env:TEMP"),
        ("win32", "$h = Get-Content README.md; $h"),
        ("win32", "Get-Content README.md | Where-Object { $_ -match 'a' }"),
        ("win32", "Get-Content README.md | Select-String -Pattern 'a'"),
        ("win32", "Write-Output $(git log -1)"),
        ("win32", "@('a', 'b') | Set-Content -LiteralPath .tmp/a.md"),
        ("linux", "cat $NOTES"),
        ("linux", "cat $(git ls-files)"),
        ("linux", "cat README.md | xargs cat"),
        ("win32", "@'\nprint(1)\n'@ | python -"),
        ("linux", "python <<'EOF'\nprint(1)\nEOF"),
        ("linux", "node <<'EOF'\n1\nEOF"),
    ],
)
def test_the_guard_refuses_what_the_prompt_forbids(
    platform: str, command: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(guard.AdmissionRefusalError, match=SHELL_REFUSAL):
        admit(command, "codex-dev", monkeypatch, platform)


@pytest.mark.parametrize(
    "command,claude,codex",
    [
        (
            "Get-Content README.md -TotalCount 5",
            "`get-content README.md` displays a file: use the Read tool (offset/limit) or Grep",
            "`get-content README.md` displays a file: the shell is your file reader, so read only the lines you need",
        ),
        (
            "Select-String -LiteralPath README.md -Pattern 'a'",
            "Select-String over files: use the Grep tool",
            "Select-String over files: keep the path and the pattern narrow",
        ),
        (
            "Get-ChildItem -LiteralPath docs -Recurse",
            "`get-childitem` recursive listing: use the Glob tool",
            "`get-childitem` recursive listing: list the smallest folder that answers the question",
        ),
        (
            "[IO.File]::ReadAllText('README.md')",
            "[IO.File]::ReadAll* displays a file: use the Read tool",
            "[IO.File]::ReadAll* displays a file: the shell is your file reader, so read only the lines you need",
        ),
    ],
)
def test_the_read_note_names_tools_the_worker_has(command: str, claude: str, codex: str) -> None:
    """Same rule and same number of notes for both backends; only the advice differs."""
    event = {"tool_name": "PowerShell", "tool_input": {"command": command}, "cwd": str(ROOT)}
    args = argparse.Namespace(git_mode="worker", worktree=None)
    cfg = guard_config.load(TOOLS / "guard_config.json")
    ctx = tool_guard.Context(event, cfg, args, ROOT)
    assert tool_guard.check_read(ctx) == ["[read-router] " + claude]
    ctx = tool_guard.Context(event, cfg, args, ROOT, file_tools=False)
    assert tool_guard.check_read(ctx) == ["[read-router] " + codex]


def test_a_codex_read_is_admitted_with_the_codex_note(monkeypatch: pytest.MonkeyPatch) -> None:
    note = admit("Get-Content README.md -TotalCount 5", "codex-image", monkeypatch, "win32")
    assert "the shell is your file reader" in note
    assert not re.search(r"\b(Read|Grep|Glob) tool|or Grep", note)


def test_the_digest_covers_every_module_a_trusted_file_loads_by_name() -> None:
    """Imports, and loads through a literal file name. A launcher-only sibling loaded by stem is not on this path."""
    known = {
        path.stem: path.relative_to(TOOLS).as_posix()
        for folder in (TOOLS, TOOLS / "hooks")
        for path in folder.glob("*.py")
    }
    loaded = set()
    for name in host.TRUST_FILES:
        if not name.endswith(".py"):
            continue
        for node in ast.walk(ast.parse((TOOLS / name).read_text("utf-8"))):
            if isinstance(node, ast.Import):
                loaded |= {alias.name for alias in node.names}
            elif isinstance(node, ast.ImportFrom) and node.module:
                loaded.add(node.module)
            elif isinstance(node, ast.Constant) and str(node.value).endswith(".py"):
                loaded.add(str(node.value).removesuffix(".py"))
    assert {"deny_options", "spawn_flags"} <= loaded
    assert {known[stem] for stem in loaded & known.keys()} <= set(host.TRUST_FILES)
