"""R3 tool-audit proposals P-02, P-08, P-10, P-11, P-14, P-16 (decision 352).

Agent tool lists, delta-test script guards, brief lint, duplicate-id lint, footer budget,
settings drift. Tooling only; no runtime code.
"""

from __future__ import annotations

import importlib.util
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / "tools" / "agent-workflow"
AGENTS = ROOT / ".claude" / "agents"
FOOTER = ROOT / "tasks" / "AGENT_BRIEF_FOOTER.md"


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, WORKFLOW / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


brief_lint = _load("brief_lint")
doc_id_unique = _load("doc_id_unique")
settings_drift = _load("settings_drift")


def _frontmatter(path: Path) -> dict[str, object]:
    text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    assert text.startswith("---\n"), path.name
    block = text.split("\n---\n", 1)[0].removeprefix("---\n")
    out: dict[str, object] = {}
    key: str | None = None
    for line in block.splitlines():
        if line.startswith("  - ") and key is not None:
            items = out[key]
            assert isinstance(items, list)
            items.append(line[4:].strip())
        elif ":" in line:
            key, value = (part.strip() for part in line.split(":", 1))
            out[key] = [] if value in ("", "[]") else value
    return out


def _tools(meta: dict[str, object]) -> set[str]:
    raw = meta["tools"]
    assert isinstance(raw, str) and raw, "tools must be a non-empty comma-separated list"
    return {item.strip() for item in raw.strip("[]").replace('"', "").split(",") if item.strip()}


AGENT_FILES = sorted(AGENTS.glob("*.md"))


def test_agent_files_present() -> None:
    assert len(AGENT_FILES) >= 12


@pytest.mark.parametrize("path", AGENT_FILES, ids=lambda p: p.stem)
def test_p02_agent_declares_explicit_tools_for_its_duties(path: Path) -> None:
    meta = _frontmatter(path)
    assert "tools" in meta, f"{path.name} inherits every tool"
    tools = _tools(meta)
    assert {"Read", "Grep", "Glob"} <= tools
    assert not tools & {"Agent", "Task", "Workflow"}, "delegated agents never spawn agents"
    if meta["skills"]:
        assert "Skill" in tools, "an agent that preloads skills needs the Skill tool"
    if path.stem.endswith("advisor-high"):
        assert not tools & {"Edit", "Write", "Bash", "PowerShell"}, "advisor is read-only"
        assert {"WebSearch", "WebFetch"} <= tools
    else:
        assert {"Edit", "Write", "PowerShell"} <= tools, (
            "builders, reviewers and researchers write reports and run commands"
        )
    if "researcher" in path.stem:
        assert {"WebSearch", "WebFetch"} <= tools
    else:
        assert not tools & {"WebSearch", "WebFetch"} or "advisor" in path.stem


# P-08

POWERSHELL = shutil.which("powershell") or shutil.which("pwsh")


def _ps_root(tmp_path: Path) -> Path:
    """A throw-away project root with a copy of the script and a worktree `wt` (no .venv)."""
    script_dir = tmp_path / "tools" / "agent-workflow"
    script_dir.mkdir(parents=True)
    shutil.copy(WORKFLOW / "int_delta_tests.ps1", script_dir)
    (tmp_path / ".tmp" / "worktrees" / "wt" / "tests").mkdir(parents=True)
    (tmp_path / ".tmp" / "worktrees" / "wt" / "tests" / "test_ok.py").write_text(
        "def test_a():\n    pass\n", encoding="utf-8"
    )
    return tmp_path


def _run_ps(root: Path, tests: list[str]) -> tuple[int, str, str, str]:
    """Run the script from a caller dir; return (exit, stdout, stderr, final location)."""
    assert POWERSHELL is not None
    caller = root / "caller"
    caller.mkdir(exist_ok=True)
    script = (root / "tools" / "agent-workflow" / "int_delta_tests.ps1").as_posix()
    items = ",".join("'" + item.replace("'", "''") + "'" for item in tests)
    command = (
        f"Set-Location '{caller.as_posix()}'; & '{script}' -Worktree wt -Tests @({items}); "
        "$code = $LASTEXITCODE; (Get-Location).Path; exit $code"
    )
    done = subprocess.run(
        [POWERSHELL, "-NoProfile", "-NonInteractive", "-Command", command],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    lines = done.stdout.strip().splitlines()
    return done.returncode, done.stdout, done.stderr, lines[-1] if lines else ""


@pytest.mark.skipif(POWERSHELL is None, reason="PowerShell is not installed")
@pytest.mark.parametrize(
    "tests",
    [
        ["tests/missing.py"],
        ["tests/test_ok.py", "tests/missing.py"],
        ["tests/test_ok.py::test_a", "tests/missing.py::test_b"],
        ["-k", "a or b", "tests/missing.py"],
    ],
)
def test_p08_missing_test_path_fails_before_pytest(tmp_path: Path, tests: list[str]) -> None:
    root = _ps_root(tmp_path)
    code, _, err, location = _run_ps(root, tests)
    assert code == 2
    assert (
        "missing test path" in err and "tests/missing.py" in err and "tests/test_ok.py," not in err
    )
    assert "interpreter not found" not in err, (
        "path validation must run before the interpreter is needed"
    )
    assert not (root / ".tmp" / "worktrees" / "wt" / ".tmp" / "pm-int").exists(), (
        "no scratch directory before validation"
    )
    assert Path(location) == root / "caller"


@pytest.mark.skipif(POWERSHELL is None, reason="PowerShell is not installed")
@pytest.mark.parametrize(
    "tests",
    [
        ["tests/test_ok.py::test_a", "--maxfail=1"],
        ["-k", "a or b", "tests/test_ok.py"],
        ["-m", "smoke", "tests/test_ok.py"],
        ["tests/test_ok.py", "-k=a or b"],
        ["tests/with space/test_sp.py"],
        ["tests/with space/test_sp.py::test_b"],
    ],
)
def test_p08_valid_arguments_pass_validation(tmp_path: Path, tests: list[str]) -> None:
    root = _ps_root(tmp_path)
    spaced = root / ".tmp" / "worktrees" / "wt" / "tests" / "with space"
    spaced.mkdir()
    (spaced / "test_sp.py").write_text("def test_b():\n    pass\n", encoding="utf-8")
    code, _, err, location = _run_ps(root, tests)
    assert code == 2 and "interpreter not found" in err and "missing test path" not in err
    assert Path(location) == root / "caller"


@pytest.mark.skipif(POWERSHELL is None, reason="PowerShell is not installed")
@pytest.mark.parametrize("tests", [["--maxfail=1"], ["-k", "a or b"], ["-m", "smoke"]])
def test_p08_no_path_is_refused(tmp_path: Path, tests: list[str]) -> None:
    code, _, err, _ = _run_ps(_ps_root(tmp_path), tests)
    assert code == 2 and "no test path" in err


def test_p08_script_restores_location_and_counts_exit_5() -> None:
    text = (WORKFLOW / "int_delta_tests.ps1").read_text(encoding="utf-8")
    assert "Set-Location" not in text
    assert re.search(
        r"Push-Location[^\n]*\ntry \{.*\}\s*finally \{\s*Pop-Location", text, re.DOTALL
    )
    assert "$LASTEXITCODE" in text and "exit $code" in text and "-eq 5" in text


# P-10

FOOTER_TEXT = FOOTER.read_text(encoding="utf-8")
OPUS_WORDING = "Run the focused tests, fix the failures, and commit locally if git allows it.\n"
GIT_HEADER = "Git: forbidden\n"
LINT_HEADER = GIT_HEADER + 'Environment: {"ANTHROPIC_BASE_URL":"unset"}\n'


def test_p10_prose_cannot_substitute_for_git_field() -> None:
    hits = brief_lint.lint_brief("# Brief\n\n" + OPUS_WORDING + "\n" + FOOTER_TEXT)
    assert hits == [(1, "exactly one Git: forbidden is required")]


@pytest.mark.parametrize(
    "line",
    [
        "Merge the result into main when done.",
        "Then stash your changes and continue.",
        "Create a new branch for the fix.",
        "Push the branch to origin.",
        "Run `git switch -c fix` first.".replace("`", ""),
        "Please git commit the files.",
        "Do not edit config files, but commit the code changes locally.",
        "If the PM agrees, commit locally.",
        "Never merge, but commit the changes locally.",
        "Do not push, then commit the changes locally.",
        "Commit the changes for the PM.",
        "Fix the tests, then commit the changes\nlocally.",
        "Never edit src/; push onto the batch branch.",
    ],
)
def test_p10_prose_is_opaque_to_git_policy(line: str) -> None:
    assert brief_lint.lint_brief(line)
    assert brief_lint.lint_brief(GIT_HEADER + line) == []


@pytest.mark.parametrize(
    "line",
    [
        "Do not commit; the PM commits.",
        "Never merge, stash or create a branch.",
        "The PM will commit and merge after review.",
        'User words: "commit locally if git allows it".',
        "Quoted: `git commit -m x` is denied.",
        "> commit everything",
        "Branch `r3-audit-nonhook-20261015` holds the worktree.",
        "Use git merge-tree without --write-tree for a dry run.",
        "Run the merge check through the delta script.",
        "Commits are made by the PM; merged work is reviewed.",
        "Merge the masks before scoring.",
        "Push onto the queue, then pop it.",
        "Commit the transaction after the write.",
        "Stash the file in the cache.",
        "The PM commits.",
        "The PM merges the batch.",
        "Committing is forbidden.",
        "Pushing is not allowed.",
        "Merging to main is denied.",
        "User said 'commit locally' once.",
        "Never merge,\nstash or push.",
    ],
)
def test_p10_prose_never_supplies_or_changes_git_policy(line: str) -> None:
    assert brief_lint.lint_brief(line)
    assert brief_lint.lint_brief(GIT_HEADER + line) == []


def test_p10_footer_only_brief_and_fenced_git_field_are_refused() -> None:
    assert brief_lint.lint_brief(FOOTER_TEXT)
    assert brief_lint.lint_brief("```\n" + GIT_HEADER + "```\n")
    assert brief_lint.lint_brief(GIT_HEADER + "```\nGit: allowed\n```\n") == []


def test_p10_footer_states_denial_is_final() -> None:
    assert "do not retry" in FOOTER_TEXT.lower()


def test_p10_cli_exit_codes(tmp_path: Path) -> None:
    bad, good = tmp_path / "bad.md", tmp_path / "good.md"
    bad.write_text(OPUS_WORDING, encoding="utf-8")
    good.write_text(LINT_HEADER + "\n" + FOOTER_TEXT, encoding="utf-8")
    assert brief_lint.main([str(bad)]) == 1
    assert brief_lint.main([str(good), "--require-footer"]) == 0
    assert brief_lint.main(["--require-footer", str(bad)]) == 1


@settings(max_examples=60, deadline=None)
@given(
    st.text(
        alphabet=st.characters(blacklist_categories=["Cs"], blacklist_characters='"`“”'),
        max_size=120,
    ).filter(lambda s: "\n" not in s)
)
def test_p10_property_quoted_text_and_footer_never_change_the_result(body: str) -> None:
    quoted = f'"{body}"'
    assert brief_lint.lint_brief(quoted)
    assert brief_lint.lint_brief(GIT_HEADER + quoted) == []
    assert brief_lint.lint_brief(body + "\n" + FOOTER_TEXT) == brief_lint.lint_brief(body)


# P-11


def test_p11_finds_two_n078_files_and_exits_1(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    note_dir = tmp_path / "docs" / "note"
    note_dir.mkdir(parents=True)
    for name in (
        "N078-generation-pipeline-design.md",
        "N078-other-topic.md",
        "N079-vast-gpu-host.md",
    ):
        (note_dir / name).write_text("# note\n", encoding="utf-8")
    (tmp_path / "tasks").mkdir()
    (tmp_path / "tasks" / "DECISIONS_INDEX.md").write_text(
        "| 1 | x |\n| 2 | y |\n", encoding="utf-8"
    )
    assert doc_id_unique.main(["--root", str(tmp_path)]) == 1
    out = capsys.readouterr().out
    assert "duplicate note N078" in out and "N078-other-topic.md" in out and "N079" not in out


def test_p11_duplicate_decisions_and_suffixed_ids() -> None:
    text = "| Id | Date |\n|---|---|\n| 188 | a |\n| 188a | b |\n| 188 | c |\n| 105-200 | d |\n"
    assert doc_id_unique.duplicate_decisions(text) == {"188": [3, 5]}


def test_p11_tracked_and_untracked_are_reported_separately() -> None:
    names = {"N078-a.md": "tracked", "N078-b.md": "untracked", "README.md": "tracked"}
    assert doc_id_unique.duplicate_notes(names) == {
        "078": ["N078-a.md (tracked)", "N078-b.md (untracked)"]
    }


def test_p11_letter_suffixed_note_names_are_distinct_ids() -> None:
    names = dict.fromkeys(["N078a-x.md", "N078a-y.md", "N078-z.md", "N078b-w.md"], "tracked")
    assert doc_id_unique.duplicate_notes(names) == {
        "078a": ["N078a-x.md (tracked)", "N078a-y.md (tracked)"]
    }


def test_p11_real_decision_ids_are_unique() -> None:
    # Live rows plus the closed-row shards the live index points to (an invalid shard raises).
    assert (
        doc_id_unique.duplicate_decisions_all(
            ROOT, (ROOT / "tasks" / "DECISIONS_INDEX.md").read_text(encoding="utf-8")
        )
        == {}
    )


# P-14 / P-16


def test_p14_footer_within_character_budget() -> None:
    budgets = json.loads((WORKFLOW / "doc_budgets.json").read_text(encoding="utf-8"))
    limit = budgets["project"]["tasks/AGENT_BRIEF_FOOTER.md"]
    assert len(FOOTER_TEXT) <= limit


EXAMPLE = {
    "hooks": {
        "PreCompact": [{"hooks": [{"timeout": 30, "args": ["-B", "x/precompact_snapshot.py"]}]}],
        "SessionStart": [{"hooks": [{"timeout": 30, "args": ["x/session_context.py"]}]}],
    }
}
LIVE = {
    "hooks": {
        "PreCompact": [{"hooks": [{"timeout": 60, "args": ["-B", "y/precompact_snapshot.py"]}]}],
        "SessionStart": [
            {
                "matcher": "startup|resume|compact",
                "hooks": [{"timeout": 30, "args": ["y/session_context.py"]}],
            }
        ],
    }
}


def test_p16_reports_known_hook_drifts_and_none_when_equal() -> None:
    drifts = settings_drift.compare_hooks(EXAMPLE, LIVE)
    assert any("timeout 30 (example) vs 60 (live)" in d for d in drifts)
    assert any("matcher None (example)" in d for d in drifts)
    assert settings_drift.compare_hooks(LIVE, LIVE) == []
    assert settings_drift.compare_hooks({"hooks": {"Stop": []}}, LIVE)


def test_p16_footer_pair_checks(tmp_path: Path) -> None:
    # check_footer_slots compares the footer with the validated workflow profile (chunk 3).
    profile = tmp_path / "profile.json"
    config = json.loads((WORKFLOW / "memory_hooks.json").read_text(encoding="utf-8"))
    config["test_slot_max_count"] = 4
    config["test_slot_missing_max_count"] = 2
    profile.write_text(json.dumps(config), encoding="utf-8")
    good = (
        "It allows 4 test commands at once "
        "(2 in a GPU job; limit file `.tmp/pm-state/test-slots/max`, else 2)."
    )
    assert settings_drift.check_footer_slots(good, profile) == []
    assert settings_drift.check_footer_slots("It allows 4 test commands at once.", profile)
    assert settings_drift.check_footer_slots(good.replace("else 2", "else 3"), profile)
    assert settings_drift.check_footer_slots(good.replace("allows 4", "allows 3"), profile)
    profile.write_text("not json", encoding="utf-8")
    assert settings_drift.check_footer_slots(good, profile)


def test_p16_mcp_docstring_check() -> None:
    src = (
        '"""Workers get no MCP servers."""\nx(\n    "--mcp",\n    choices=MODES,\n'
        '    default="default",\n)\n'
    )
    assert settings_drift.check_mcp_docstring(src)
    assert settings_drift.check_mcp_docstring(src.replace('"default",', '"minimal",')) == []
    assert (
        settings_drift.check_mcp_docstring(src.replace("no MCP servers", "MCP servers per --mcp"))
        == []
    )


def test_p16_repository_has_no_drift_without_live_settings(tmp_path: Path) -> None:
    drifts, not_run = settings_drift.run(ROOT, tmp_path / "absent.json")
    assert drifts == []
    assert len(not_run) == 1


def test_p16_template_matches_known_live_shape() -> None:
    example = json.loads((WORKFLOW / "settings.example.json").read_text(encoding="utf-8"))
    summary = settings_drift._hook_summary(example)
    assert summary["PreCompact"][0][1] == 60
    assert summary["SessionStart"][0][0] == "startup|resume|compact"


def test_p10_git_field_after_the_footer_heading_is_not_checked() -> None:
    footer_block = brief_lint.FOOTER_HEADING + "\n\n" + GIT_HEADER
    assert brief_lint.lint_brief(footer_block)
    assert brief_lint.lint_brief(GIT_HEADER + footer_block) == []
