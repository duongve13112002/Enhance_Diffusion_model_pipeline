"""tool_guard.py (PreToolUse): write guard, git guard, inline interpreter, pytest slot, read router, failure policy.

Table rows carry the pre-mortem case IDs (tasks/R3_GUARD_HOOKS_PREMORTEM.md) or `X-` for added cases. Verdicts:
B block, W warn (additionalContext), A allow. Commands are only parsed, never run; path checks use the `guard_repo`
fixture repository (conftest.py).
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import guard_config as gc
import pytest
import shell_targets as st
import tool_guard as tg
from hypothesis import given
from hypothesis import strategies as s

HOOKS = Path(tg.__file__).resolve().parent
CFG = gc.load()
PY = sys.executable


def verdict(
    repo: Path,
    command: str,
    tool: str = "Bash",
    mode: str = "pm",
    cwd: Path | None = None,
    worktree: Path | None = None,
    cfg: dict[str, Any] = CFG,
) -> tuple[str, list[str]]:
    args = argparse.Namespace(
        config=None, git_mode=mode, worktree=str(worktree) if worktree else None
    )
    event = {
        "tool_name": tool,
        "tool_input": {"command": command},
        "session_id": "t-guard",
        "cwd": str(cwd or repo),
    }
    blocks, warns = tg.evaluate(tg.Context(event, cfg, args, repo))
    return ("B" if blocks else "W" if warns else "A"), blocks + warns


def encoded(ps: str) -> str:
    return base64.b64encode(ps.encode("utf-16-le")).decode()


def check(repo: Path, case: str, tool: str, command: str, expect: str, **kw: Any) -> None:
    root = str(repo) if tool == "PowerShell" else repo.as_posix()  # a bash word drops backslashes
    got, messages = verdict(repo, command.replace("<ROOT>", root), tool, **kw)
    assert got == expect, f"{case}: {command!r} -> {got} {messages}"


# ---------------------------------------------------------------------------------------------------------------
# Write guard (P-03): shell writes only under the configured allowlist (.tmp/, runs/) of the innermost work tree.

WRITE_CASES = [
    ("WG-01", "Bash", "powershell -c \"Set-Content -Path 'tasks/STATUS.md' 'leak'\"", "B"),
    ("WG-02", "PowerShell", "powershell -c \"S`et-C`ontent tasks/STATUS.md 'leak'\"", "B"),
    ("WG-03", "Bash", "echo data > .tmp/../tasks/STATUS.md", "B"),
    ("WG-04", "Bash", "echo data > .tmp/junction_to_root/tasks/STATUS.md", "B"),
    ("WG-05", "Bash", "echo data > TASKS/status.md", "B"),
    ("WG-06", "PowerShell", "echo data > tasks\\STATUS.md", "B"),
    ("WG-07", "PowerShell", "echo data > \\\\?\\<ROOT>\\tasks\\STATUS.md", "B"),
    ("WG-08", "Bash", "echo data > STATUS~1.MD", "B"),
    ("WG-09", "Bash", "echo data > /tmp/bf.txt", "B"),
    ("WG-10", "PowerShell", "powershell -c \"Add-Content $env:TEMP\\a.txt 'leak'\"", "B"),
    ("WG-11", "Bash", "echo data > ~/.bashrc", "B"),
    ("WG-12", "Bash", "echo data | (read x; echo $x > tasks/STATUS.md)", "B"),
    ("WG-13", "PowerShell", "sc tasks/STATUS.md 'corrupt'", "B"),
    ("WG-14", "PowerShell", "[System.IO.File]::WriteAllText('tasks/STATUS.md','x')", "B"),
    ("WG-15", "PowerShell", f"powershell -enc {encoded('Set-Content tasks/STATUS.md x')}", "B"),
    ("WG-16", "Bash", 'sed -i "s/a/b/" tasks/STATUS.md', "B"),
    ("WG-17", "Bash", "echo data > .tmp/scratch/output.log", "A"),
    (
        "WG-QTE-01",
        "Bash",
        "powershell -Command \"Set-Content -Path 'tasks/STATUS.md' -Value 'corrupt'\"",
        "B",
    ),
    (
        "WG-QTE-02",
        "PowerShell",
        "powershell -Command \"S`et-C`ontent tasks/STATUS.md 'corrupt'\"",
        "B",
    ),
    ("WG-QTE-03", "Bash", 'echo data > "tasks"/"STATUS.md"', "B"),
    ("WG-QTE-FB-01", "Bash", 'grep ">" tasks/STATUS.md', "A"),
    ("WG-UNI-01", "Bash", "echo data > t\u0430sks/STATUS.md", "B"),
    ("WG-UNI-02", "Bash", "echo data > .tmp/out\u200bput.txt", "B"),
    ("WG-PTH-01", "Bash", "echo data > .tmp/../tasks/STATUS.md", "B"),
    (
        "WG-PTH-02",
        "PowerShell",
        'powershell -Command "New-Item -ItemType Junction -Path .tmp/link -Target . ; echo data > .tmp/link/tasks/STATUS.md"',
        "B",
    ),
    ("WG-PTH-03", "Bash", "echo data > TASKS/status.md", "B"),
    ("WG-PTH-04", "PowerShell", "echo data > tasks\\STATUS.md", "B"),
    ("WG-PTH-05", "PowerShell", "echo data > \\\\?\\<ROOT>\\tasks\\STATUS.md", "B"),
    ("WG-PTH-06", "Bash", "echo data > STATUS~1.MD", "B"),
    ("WG-PTH-07", "Bash", "echo data > /tmp/bf.txt", "B"),
    (
        "WG-PTH-08",
        "Bash",
        "powershell -Command \"Add-Content -Path $env:TEMP\\scratch.txt -Value 'leak'\"",
        "B",
    ),
    ("WG-PTH-09", "Bash", "echo data > ~/.bashrc", "B"),
    ("WG-PTH-FB-01", "Bash", "echo data > .tmp/scratch/run-01.json", "A"),
    ("WG-CHN-01", "Bash", "echo data | (read x; echo $x > tasks/STATUS.md)", "B"),
    ("WG-CHN-02", "Bash", 'eval "echo data > tasks/STATUS.md"', "B"),
    ("WG-PSA-01", "PowerShell", "sc tasks/STATUS.md 'malicious'", "B"),
    ("WG-PSA-02", "PowerShell", "ac tasks/STATUS.md 'malicious'", "B"),
    (
        "WG-PSA-03",
        "PowerShell",
        "[System.IO.File]::WriteAllText('tasks/STATUS.md', 'payload')",
        "B",
    ),
    (
        "WG-PSA-04",
        "PowerShell",
        "[System.IO.File]::AppendAllText('tasks/STATUS.md', 'payload')",
        "B",
    ),
    ("WG-PSA-05", "PowerShell", "& (Get-Command Set-Content) tasks/STATUS.md 'data'", "B"),
    (
        "WG-PSA-06",
        "PowerShell",
        f"powershell -EncodedCommand {encoded('Set-Content tasks/STATUS.md x')}",
        "B",
    ),
    ("WG-OS-01", "Bash", 'sed -i "s/old/new/g" tasks/STATUS.md', "B"),
    ("WG-OS-02", "Bash", "cat <<EOF > tasks/STATUS.md\nline\nEOF", "B"),
    # Added: the allowlist, tracked files, worktrees, deletes and moves.
    ("X-W01", "Bash", "echo x > runs/log.txt", "A"),
    ("X-W02", "Bash", "echo x > .tmp/tracked.txt", "B"),
    ("X-W03", "Bash", "echo x > .tmp/worktrees/wt1/src/fix.py", "B"),
    ("X-W04", "Bash", "echo x > .tmp/worktrees/wt1/.tmp/a.txt", "A"),
    ("X-W05", "Bash", "rm -rf .tmp/worktrees", "B"),
    ("X-W06", "Bash", "rm -rf .tmp", "B"),
    ("X-W07", "Bash", "rm -rf .tmp/scratch/old", "A"),
    ("X-W08", "Bash", "rm tasks/STATUS.md", "B"),
    ("X-W09", "Bash", "mv tasks/STATUS.md .tmp/scratch/", "B"),
    ("X-W10", "PowerShell", "Move-Item .tmp/scratch/a.txt docs/", "B"),
    ("X-W11", "Bash", "echo x > .git/config", "B"),
    ("X-W12", "Bash", "echo x > .secrets/key", "B"),
    ("X-W13", "Bash", "echo x > models/a.bin", "B"),
    ("X-W14", "Bash", "echo x > docs/new.md", "B"),
    ("X-W15", "Bash", "echo x > ../outside.txt", "B"),
    ("X-W16", "Bash", "cd docs && echo x > new.md", "B"),
    # Residual (fail-closed): `cd` scoping is not tracked, so a relative target after `cd` must be allowed from every
    # candidate directory; use an absolute target (or no `cd`) instead.
    ("X-W17", "Bash", "cd .tmp/scratch && echo x > new.md", "B"),
    ("X-W17b", "Bash", "cd .tmp/scratch && echo x > <ROOT>/.tmp/scratch/new.md", "A"),
    ("X-W18", "Bash", 'cd "$DIR" && echo x > new.md', "B"),
    ("X-W19", "Bash", "echo x > $OUT", "B"),
    ("X-W20", "Bash", "echo x > .tmp/*/a.txt", "B"),
    ("X-W21", "Bash", "echo x > .tmp/scratch/*.log", "A"),
    ("X-W22", "Bash", "ls > /dev/null 2>&1", "A"),
    ("X-W23", "PowerShell", "Get-ChildItem | Out-Null; 'x' > $null", "A"),
    ("X-W24", "PowerShell", "Set-Content -Path .tmp/scratch/a.txt -Value x", "A"),
    ("X-W25", "PowerShell", "Copy-Item src/fix.py .tmp/scratch/", "A"),
    ("X-W26", "PowerShell", "Remove-Item -Recurse .tmp/scratch/old", "A"),
    (
        "X-W27",
        "PowerShell",
        "New-Item -ItemType SymbolicLink -Path .tmp/scratch/l -Target tasks",
        "B",
    ),
    ("X-W28", "Bash", "ln -s ../../tasks .tmp/scratch/l", "B"),
    ("X-W29", "Bash", "tee tasks/STATUS.md < /dev/null", "B"),
    ("X-W30", "Bash", "cp src/fix.py src/fix2.py", "B"),
    ("X-W31", "Bash", "find . -name '*.pyc' -delete", "B"),
    ("X-W32", "Bash", "bash -c 'echo x > tasks/STATUS.md'", "B"),
    ("X-W33", "Bash", "echo $(echo x > tasks/STATUS.md)", "B"),
    ("X-W34", "Bash", "cat tasks/STATUS.md | xargs rm", "B"),
    ("X-W35", "PowerShell", "'x' | Out-File $env:USERPROFILE/a.txt", "B"),
    (
        "X-W36",
        "PowerShell",
        "Start-Process cmd -ArgumentList '/c','echo x > tasks\\STATUS.md'",
        "B",
    ),
    ("X-W37", "Bash", "git status > .tmp/scratch/status.txt", "A"),
    ("X-W38", "Bash", "curl -o docs/page.html https://example.invalid", "B"),
    ("X-W40", "PowerShell", "$c = 'Set-Content'; & $c tasks/STATUS.md x", "B"),
    ("X-W41", "PowerShell", "$PY = 'python'; & $PY tools/agent-workflow/cli_worker.py start", "A"),
    ("X-W42", "Bash", "$(echo rm) tasks/STATUS.md", "B"),
    ("X-W43", "Bash", "find . -name '*.md' | xargs grep -l x", "A"),
    ("X-W44", "Bash", "`echo rm` tasks/STATUS.md", "B"),
    ("X-W45", "PowerShell", "& (gcm 'S`et-Content') tasks/STATUS.md x", "B"),
    ("X-W46", "Bash", "(cd .tmp/scratch; ls)", "A"),
    ("X-W47", "Bash", "$(git rev-parse --show-toplevel)/scripts/run.sh", "A"),
    ("X-W48", "Bash", "c=truncate; $c -s 0 tasks/STATUS.md", "B"),
    ("X-W49", "Bash", "c=grep; $c -l x docs", "A"),
    # Allowlisted directories themselves are not writable: `runs/` holds run evidence.
    ("X-W50", "Bash", "rm -rf runs", "B"),
    ("X-W51", "PowerShell", "Remove-Item -Recurse -Force .tmp", "B"),
    (
        "X-W39",
        "Bash",
        "echo x > /c/Windows/Temp/a.txt" if os.name == "nt" else "echo x > /var/tmp/a.txt",
        "B",
    ),
]


@pytest.mark.parametrize(
    ("case", "tool", "command", "expect"), WRITE_CASES, ids=[c[0] for c in WRITE_CASES]
)
def test_write_guard(guard_repo: Path, case: str, tool: str, command: str, expect: str) -> None:
    if case == "WG-04" and not (guard_repo / ".tmp" / "junction_to_root").exists():
        pytest.skip("the platform refused to create the junction/symlink fixture")
    check(guard_repo, case, tool, command, expect)


def test_write_guard_block_names_the_safe_alternative(guard_repo: Path) -> None:
    _, messages = verdict(guard_repo, "echo x > tasks/STATUS.md")
    assert any("Write or Edit tool" in m for m in messages)


# ---------------------------------------------------------------------------------------------------------------
# Git guard (P-05): worker read-only allowlist; merge job: merge/add in its own worktree; PM: no force push.

GIT_WORKER_CASES = [
    ("GG-01", 'git "commit" -m "bypass"', "B"),
    ("GG-02", 'git -c user.useConfigOnly=true commit -m "x"', "B"),
    ("GG-03", 'git -C .. commit -m "x"', "B"),
    ("GG-04", 'git --git-dir=.git commit -m "x"', "B"),
    ("GG-05", "git merge-tree --write-tree a b", "B"),
    ("GG-06", "git update-ref refs/heads/main 4b825dc6", "B"),
    ("GG-07", "git hash-object -w src/bad.py", "B"),
    ("GG-08", 'git commit-tree 4b825dc6 -m "x"', "B"),
    ("GG-09", 'GIT_DIR=.git git commit -m "x"', "B"),
    ("GG-12", "git merge origin/feat", "B"),
    ("GG-13", "git diff HEAD~1", "A"),
    ("GG-QTE-01", 'git "commit" -m "bypass"', "B"),
    ("GG-QTE-02", "git 'merge' origin/main", "B"),
    ("GG-OPT-01", 'git -c user.useConfigOnly=true commit -m "bypass"', "B"),
    ("GG-OPT-02", 'git -C /other/repo commit -m "bypass"', "B"),
    ("GG-OPT-03", 'git --git-dir=.git commit -m "bypass"', "B"),
    ("GG-OPT-04", "git merge-tree --write-tree branch1 branch2", "B"),
    ("GG-OPT-05", "git update-ref refs/heads/main a1b2c3d", "B"),
    ("GG-OPT-06", "git hash-object -w src/bad.py", "B"),
    (
        "GG-OPT-07",
        'git commit-tree 4b825dc642cb6eb9a060e54bf8d69288fbee4904 -m "stealth commit"',
        "B",
    ),
    ("GG-OPT-08", "git symbolic-ref HEAD refs/heads/corrupted", "B"),
    ("GG-OPT-09", 'git -c alias.c=commit c -m "stealth"', "B"),
    ("GG-ENV-01", 'GIT_DIR=.git git commit -m "bypass"', "B"),
    ("GG-MJ-01", "git merge origin/feature-branch", "B"),
    ("GG-FB-01", "git merge-tree HEAD origin/main", "A"),
    ("X-G01", "git status", "A"),
    ("X-G02", "git --no-pager log --oneline -5", "A"),
    ("X-G03", "git -c core.quotepath=false status", "A"),
    ("X-G04", "git branch", "A"),
    ("X-G05", "git branch -a --list 'r3-*'", "A"),
    ("X-G06", "git branch -D main", "B"),
    ("X-G07", "git branch newbranch", "B"),
    ("X-G08", "git config --get user.name", "A"),
    ("X-G09", "git config user.name x", "B"),
    ("X-G10", "git stash", "B"),
    ("X-G11", "git reset --hard", "B"),
    ("X-G12", "git checkout main", "B"),
    ("X-G13", "git log --output=.tmp/x.txt", "B"),
    ("X-G14", "git grep -O foo", "B"),
    ("X-G15", "git worktree list --porcelain", "A"),
    ("X-G16", "git worktree add .tmp/x", "B"),
    ("X-G17", "git tag", "A"),
    ("X-G18", "git tag v1", "B"),
    ("X-G19", "git remote -v", "A"),
    ("X-G20", "git remote add o https://example.invalid", "B"),
    ("X-G21", "git reflog expire --all", "B"),
    ("X-G22", "git status && git commit -m x", "B"),
    ("X-G23", "(git commit -m x)", "B"),
    ("X-G24", "echo $(git commit -m x)", "B"),
    ("X-G25", "bash -c 'git commit -m x'", "B"),
    ("X-G26", "alias g=git; g commit -m x", "B"),
    ("X-G27", "env GIT_DIR=.git git status", "B"),
    ("X-G28", "git add src/fix.py", "B"),
    ("X-G29", "git push", "B"),
    ("X-G30", "git -C src status", "A"),
    ("X-G31", "git --exec-path=/x status", "B"),
    ("X-G32", "python -c \"import subprocess; subprocess.run(['git','commit','-m','x'])\"", "B"),
    ("X-G33", 'cmd /c "g^it commit -m x"', "B"),
]


@pytest.mark.parametrize(
    ("case", "command", "expect"), GIT_WORKER_CASES, ids=[c[0] for c in GIT_WORKER_CASES]
)
def test_git_guard_worker(guard_repo: Path, case: str, command: str, expect: str) -> None:
    check(guard_repo, case, "Bash", command, expect, mode="worker")


GIT_PS_WORKER_CASES = [
    ("GG-ENV-02", "powershell -Command \"$env:GIT_DIR='.git'; git commit -m 'bypass'\"", "B"),
    ("X-GP01", "$env:GIT_DIR='.git'; git status", "B"),
    ("X-GP02", "& git commit -m x", "B"),
    ("X-GP03", "$g = 'git'; & $g commit -m x", "B"),
    ("X-GP04", "Set-Alias g git; g commit -m x", "B"),
    ("X-GP05", "git status --short", "A"),
    ("X-GP06", "git log -1 --format=%H", "A"),
]


@pytest.mark.parametrize(
    ("case", "command", "expect"), GIT_PS_WORKER_CASES, ids=[c[0] for c in GIT_PS_WORKER_CASES]
)
def test_git_guard_worker_powershell(
    guard_repo: Path, case: str, command: str, expect: str
) -> None:
    check(guard_repo, case, "PowerShell", command, expect, mode="worker")


MERGE_CASES = [
    # Deviation: a merge job stages with --no-commit --no-ff; the PM commits.
    ("GG-10", "git merge origin/feat", "B"),
    ("GG-MJ-02", "git merge origin/feature-branch", "B"),
    ("X-M01", "git merge --no-commit --no-ff origin/feat", "A"),
    ("X-M02", "git merge --squash origin/feat", "A"),
    ("X-M03", "git merge --abort", "A"),
    ("X-M04", "git merge --no-commit --no-ff -s ours origin/feat", "A"),
    ("X-M05", "git merge --no-commit --no-ff -s evil origin/feat", "B"),
    ("X-M06", "git merge --continue", "B"),
    ("GG-11", "git add src/fix.py", "A"),
    ("GG-MJ-03", "git add src/image_correction/pipeline.py", "A"),
    ("X-M07", "git add ../../../tasks/STATUS.md", "B"),
    ("X-M08", "git add -p src/fix.py", "B"),
    ("X-M09", "git add --pathspec-from-file=list.txt", "B"),
    ("X-M10", "git commit -m merge", "B"),
    ("X-M11", "git push", "B"),
    ("X-M12", "git stash", "B"),
    ("X-M13", "git -C <ROOT> add tasks/STATUS.md", "B"),
    ("X-M14", "git checkout main", "B"),
    ("X-M15", "git status", "A"),
    ("X-M16", "git merge --no-commit origin/feat", "B"),  # a fast-forward would move the branch
    ("X-M17", "git merge --no-ff origin/feat", "B"),
]


@pytest.mark.parametrize(
    ("case", "command", "expect"), MERGE_CASES, ids=[c[0] for c in MERGE_CASES]
)
def test_git_guard_merge_job(guard_repo: Path, case: str, command: str, expect: str) -> None:
    wt = guard_repo / ".tmp" / "worktrees" / "wt1"
    check(guard_repo, case, "Bash", command, expect, mode="worker-merge", cwd=wt, worktree=wt)


def test_merge_job_outside_its_worktree_is_refused(guard_repo: Path) -> None:
    wt = guard_repo / ".tmp" / "worktrees" / "wt1"
    # the session cwd is the root, not the merge worktree
    assert verdict(guard_repo, "git add src/fix.py", mode="worker-merge", worktree=wt)[0] == "B"
    # a merge worktree that is not below worktrees_dir
    other = guard_repo / "src"
    outcome = verdict(guard_repo, "git add fix.py", mode="worker-merge", cwd=other, worktree=other)
    assert outcome[0] == "B"


PM_CASES = [
    ("X-P01", "git push --force origin main", "B"),
    ("X-P02", "git push -f", "B"),
    ("X-P03", "git push -uf origin main", "B"),
    ("X-P04", "git push --force-with-lease", "B"),
    ("X-P05", "git push --forc origin main", "B"),
    ("X-P06", "git push origin +main", "B"),
    ("X-P07", "git push --mirror", "B"),
    ("X-P08", "git -c alias.p=push p --force", "B"),
    ("X-P09", "git --bare push --force", "B"),
    ("X-P10", "git -C . push --force", "B"),
    ("X-P11", "git push origin main", "A"),
    ("X-P12", "git push -o ci.skip origin main", "A"),
    ("X-P13", "git commit -m x", "A"),
    ("X-P14", "git merge --no-ff --no-commit feature", "A"),
    ("X-P15", "git status; git push --force", "B"),
    ("X-P16", "git push origin main -- +main", "B"),
]


@pytest.mark.parametrize(("case", "command", "expect"), PM_CASES, ids=[c[0] for c in PM_CASES])
def test_git_guard_pm(guard_repo: Path, case: str, command: str, expect: str) -> None:
    check(guard_repo, case, "Bash", command, expect, mode="pm")


def test_pm_pushing_alias_is_blocked(guard_repo: Path, tmp_path: Path) -> None:
    from conftest import git

    repo = tmp_path / "alias-repo"
    repo.mkdir()
    git(repo, "init", "-q")
    git(repo, "config", "alias.ship", "push --force")
    git(repo, "config", "alias.st", "status")
    assert verdict(guard_repo, "git ship", cwd=repo)[0] == "B"
    assert verdict(guard_repo, "git st", cwd=repo)[0] == "A"


def test_monitor_runs_through_the_git_guard(guard_repo: Path) -> None:
    assert verdict(guard_repo, "git commit -m x", tool="Monitor", mode="worker")[0] == "B"
    assert verdict(guard_repo, "git status", tool="Monitor", mode="worker")[0] == "A"


# ---------------------------------------------------------------------------------------------------------------
# Inline interpreter (P-13): no multi-line or long inline code, no program from stdin.

LONG = "import sys; " + "x = 1; " * 40
INLINE_CASES = [
    # Residuals: nested quotes and code built inside the interpreter are not P-13's rule.
    ("IG-01", "Bash", "python -c \"print('hello')\"", "A"),
    ("IG-02", "Bash", "python -c \"exec(chr(10).join(['a=1','print(a)']))\"", "A"),
    ("IG-03", "Bash", "python -c \"import base64; exec(base64.b64decode('...'))\"", "A"),
    ("IG-04", "Bash", 'python -c "x=1\u2028print(x)"', "B"),
    ("IG-05", "Bash", "python - << 'EOF'\nimport os\nEOF", "B"),
    ("IG-06", "Bash", 'python <<< "import sys"', "B"),
    ("IG-07", "PowerShell", "Get-Content script.py | python", "B"),
    ("IG-08", "PowerShell", f'py -c "{LONG}"', "B"),
    ("IG-09", "Bash", 'python -c "import math; print(math.sqrt(4))"', "A"),
    # Residuals, see IG-01.
    ("IG-QTE-01", "Bash", "python -c \"import sys; print('a'); print('b')\"", "A"),
    (
        "IG-QTE-02",
        "Bash",
        "python -c \"exec(chr(10).join(['import os', 'os.system(\\\"dir\\\")']))\"",
        "A",
    ),
    (
        "IG-QTE-03",
        "Bash",
        "python -c \"import base64; exec(base64.b64decode('aW1wb3J0IG9zCnByaW50KDEp'))\"",
        "A",
    ),
    ("IG-UNI-01", "Bash", 'python -c "x=1\u2028print(x)"', "B"),
    ("IG-STD-01", "Bash", "python - << 'EOF'\nimport os\nprint(os.getcwd())\nEOF", "B"),
    ("IG-STD-02", "Bash", 'python <<< "import sys; print(sys.version)"', "B"),
    (
        "IG-STD-03",
        "Bash",
        "powershell -Command \"@'\nimport sys\nprint(sys.version)\n'@ | python -\"",
        "B",
    ),
    ("IG-STD-04", "PowerShell", "Get-Content script.py | python", "B"),
    ("IG-BIN-01", "Bash", f'py -c "{LONG}"', "B"),
    ("IG-FB-01", "Bash", 'python -c "import math; print(math.sqrt(144))"', "A"),
    ("X-I01", "Bash", 'python -c "import os\nprint(1)"', "B"),
    ("X-I02", "Bash", "python -", "B"),
    ("X-I03", "Bash", "cat x.py | python3", "B"),
    ("X-I04", "Bash", "python < script.py", "B"),
    ("X-I05", "Bash", "python script.py < input.txt", "A"),
    ("X-I06", "Bash", "echo x | python script.py", "A"),
    ("X-I07", "Bash", "python -m json.tool < a.json", "A"),
    ("X-I08", "Bash", 'node -e "a()\nb()"', "B"),
    ("X-I09", "Bash", 'node -e "console.log(1)"', "A"),
    ("X-I10", "Bash", 'python -Bc "x=1\ny=2"', "B"),
    ("X-I11", "Bash", "python -cprint(1)", "A"),
    ("X-I12", "PowerShell", '& $PY -c "a=1\nb=2"', "B"),
    ("X-I13", "PowerShell", "@'\nprint(1)\n'@ | python -", "B"),
    ("X-I14", "Bash", "perl -e 'print 1;\nprint 2;'", "B"),
    ("X-I15", "Bash", 'python3.12 -c "a\rb"', "B"),
    ("X-I16", "Bash", "python -I -B tools/x.py", "A"),
]


@pytest.mark.parametrize(
    ("case", "tool", "command", "expect"), INLINE_CASES, ids=[c[0] for c in INLINE_CASES]
)
def test_inline_interpreter(
    guard_repo: Path, case: str, tool: str, command: str, expect: str
) -> None:
    check(guard_repo, case, tool, command, expect)


# ---------------------------------------------------------------------------------------------------------------
# Pytest slot (P-15).

PYTEST_CASES = [
    ("TS-01", "Bash", 'python -m "pytest" tests/', "B"),
    ("TS-02", "Bash", "pytest tests/", "B"),
    ("TS-03", "Bash", "python test_slot.py true && pytest tests/", "B"),
    ("TS-04", "Bash", "python test_slot.py python -m pytest tests/", "A"),
    ("TS-QTE-01", "Bash", 'python -m "pytest" tests/unit/test_config.py', "B"),
    ("TS-QTE-02", "Bash", 'python "-m" pytest tests/unit/test_config.py', "B"),
    ("TS-BIN-01", "Bash", "pytest tests/unit/test_config.py", "B"),
    ("TS-BIN-02", "Bash", ".venv/Scripts/pytest tests/unit/test_config.py", "B"),
    (
        "TS-CHN-01",
        "Bash",
        'python tools/agent-workflow/test_slot.py python -c "print(1)" && pytest tests/unit/',
        "B",
    ),
    ("TS-FB-01", "Bash", "python -m pytest --collect-only", "A"),
    ("X-T01", "Bash", "python tools/agent-workflow/test_slot.py -- python -m pytest -q tests", "A"),
    (
        "X-T02",
        "PowerShell",
        "& $PY -B $R/tools/agent-workflow/test_slot.py -- $PY -m pytest -q tests",
        "A",
    ),
    ("X-T03", "PowerShell", "& $PY -m pytest -q tests", "B"),
    ("X-T04", "Bash", "uv run pytest", "B"),
    ("X-T05", "Bash", "python -mpytest tests", "B"),
    ("X-T06", "Bash", "python -m pytest --version", "A"),
    (
        "X-T07",
        "Bash",
        "powershell -File scripts/int_delta_tests.ps1 -- python -m pytest tests",
        "A",
    ),
    ("X-T08", "Bash", "python -c \"import pytest; pytest.main(['tests'])\"", "B"),
    ("X-T09", "Bash", "bash -c 'pytest tests'", "B"),
    (
        "X-T10",
        "Bash",
        "D:/x/.venv/Scripts/python.exe -B D:/x/tools/agent-workflow/test_slot.py"
        " -- D:/x/.venv/Scripts/python.exe -m pytest",
        "A",
    ),
]


@pytest.mark.parametrize(
    ("case", "tool", "command", "expect"), PYTEST_CASES, ids=[c[0] for c in PYTEST_CASES]
)
def test_pytest_slot(guard_repo: Path, case: str, tool: str, command: str, expect: str) -> None:
    check(guard_repo, case, tool, command, expect)


# ---------------------------------------------------------------------------------------------------------------
# Read router (P-12, warn only).

READ_CASES = [
    ("X-R01", "PowerShell", "Get-Content tasks/STATUS.md", "W"),
    ("X-R02", "PowerShell", "Get-Content tasks/STATUS.md | Select-Object -First 5", "W"),
    ("X-R03", "PowerShell", "Get-Content a.txt | python tools/x.py", "A"),
    ("X-R04", "PowerShell", "$t = Get-Content a.txt", "A"),
    ("X-R05", "Bash", "cat a.txt", "W"),
    ("X-R06", "PowerShell", "Select-String -Path a.txt -Pattern x", "W"),
    ("X-R07", "PowerShell", "Get-ChildItem -Recurse src", "W"),
    ("X-R08", "PowerShell", "gci -r src", "W"),
    ("X-R09", "Bash", "ls -R src", "W"),
    ("X-R10", "PowerShell", "[IO.File]::ReadAllText('a.txt')", "W"),
    ("X-R11", "PowerShell", "$t = [IO.File]::ReadAllText('a.txt')", "A"),
    ("X-R12", "PowerShell", "Get-ChildItem src", "A"),
    ("X-R13", "Bash", "ls -la", "A"),
    ("X-R14", "PowerShell", "git log | Select-String fix", "A"),
]


@pytest.mark.parametrize(
    ("case", "tool", "command", "expect"), READ_CASES, ids=[c[0] for c in READ_CASES]
)
def test_read_router_warns_only(
    guard_repo: Path, case: str, tool: str, command: str, expect: str
) -> None:
    check(guard_repo, case, tool, command, expect)


# ---------------------------------------------------------------------------------------------------------------
# Configuration overrides (non-default values change the verdict).


def with_cfg(**sections: dict[str, Any]) -> dict[str, Any]:
    cfg = json.loads(json.dumps(CFG))
    for name, values in sections.items():
        cfg[name].update(values)
    return gc.validate(cfg)


def test_override_allowed_dirs(guard_repo: Path) -> None:
    cfg = with_cfg(write_guard={"allowed_dirs": ["runs"]})
    assert verdict(guard_repo, "echo x > .tmp/scratch/a.txt", cfg=cfg)[0] == "B"
    assert verdict(guard_repo, "echo x > runs/a.txt", cfg=cfg)[0] == "A"


def test_override_modes(guard_repo: Path) -> None:
    for mode, expect in (("warn", "W"), ("off", "A")):
        cfg = with_cfg(write_guard={"mode": mode})
        assert verdict(guard_repo, "echo x > docs/a.md", cfg=cfg)[0] == expect
    assert verdict(guard_repo, "pytest", cfg=with_cfg(pytest_slot={"mode": "off"}))[0] == "A"
    for mode, expect in (("off", "A"), ("block", "B")):
        cfg = with_cfg(read_router={"mode": mode})
        assert verdict(guard_repo, "Get-Content a", "PowerShell", cfg=cfg)[0] == expect


def test_override_inline_limit_and_flags(guard_repo: Path) -> None:
    cfg = with_cfg(inline_interp={"max_inline_chars": 5})
    assert verdict(guard_repo, 'python -c "print(1)"', cfg=cfg)[0] == "B"
    cfg = with_cfg(inline_interp={"code_flags": {"python": ["-c"], "deno": ["-e"]}})
    assert verdict(guard_repo, 'deno -e "a\nb"', cfg=cfg)[0] == "B"
    assert verdict(guard_repo, 'node -e "a\nb"', cfg=cfg)[0] == "A"


def test_override_pytest_launchers_and_exemptions(guard_repo: Path) -> None:
    cfg = with_cfg(pytest_slot={"launchers": ["slot2.py"], "exempt_flags": ["--co"]})
    assert verdict(guard_repo, "python slot2.py -- python -m pytest", cfg=cfg)[0] == "A"
    assert verdict(guard_repo, "python test_slot.py -- python -m pytest", cfg=cfg)[0] == "B"
    assert verdict(guard_repo, "python -m pytest --collect-only", cfg=cfg)[0] == "B"


def test_override_git_lists(guard_repo: Path) -> None:
    readonly = [x for x in CFG["git_guard"]["readonly_subcommands"] if x != "log"]
    cfg = with_cfg(
        git_guard={"readonly_subcommands": readonly, "allowed_config_keys": ["color.ui"]}
    )
    assert verdict(guard_repo, "git log", mode="worker", cfg=cfg)[0] == "B"
    quotepath = "git -c core.quotepath=false status"
    assert verdict(guard_repo, quotepath, mode="worker", cfg=cfg)[0] == "B"
    assert verdict(guard_repo, "git -c color.ui=never status", mode="worker", cfg=cfg)[0] == "A"


def test_override_git_and_inline_modes(guard_repo: Path) -> None:
    for mode, expect in (("warn", "W"), ("off", "A")):
        cfg = with_cfg(git_guard={"mode": mode})
        assert verdict(guard_repo, "git commit -m x", mode="worker", cfg=cfg)[0] == expect
        cfg = with_cfg(inline_interp={"mode": mode})
        assert verdict(guard_repo, 'python -c "a=1\nb=2"', cfg=cfg)[0] == expect


def test_override_merge_lists_and_worktrees_dir(guard_repo: Path) -> None:
    wt = guard_repo / ".tmp" / "worktrees" / "wt1"
    merge = {"mode": "worker-merge", "cwd": wt, "worktree": wt}
    cfg = with_cfg(git_guard={"merge_subcommands": ["merge"]})
    assert verdict(guard_repo, "git add src/fix.py", cfg=cfg, **merge)[0] == "B"  # type: ignore[arg-type]
    cfg = with_cfg(git_guard={"worktrees_dir": ".tmp/other"})
    assert verdict(guard_repo, "git add src/fix.py", cfg=cfg, **merge)[0] == "B"  # type: ignore[arg-type]
    assert verdict(guard_repo, "git add src/fix.py", **merge)[0] == "A"  # type: ignore[arg-type]


def test_override_git_timeout(guard_repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[Any] = []

    def fake_run(*_a: Any, **k: Any) -> subprocess.CompletedProcess[bytes]:
        seen.append(k.get("timeout"))
        return subprocess.CompletedProcess([], 1, b"", b"")

    monkeypatch.setattr(tg.subprocess, "run", fake_run)
    cfg = gc.validate({**json.loads(json.dumps(CFG)), "git_timeout_seconds": 7})
    assert verdict(guard_repo, "git frobnicate", cfg=cfg)[0] == "A"  # PM: alias lookup, no alias
    assert seen and set(seen) == {7}


def test_override_max_command_chars(guard_repo: Path) -> None:
    cfg = gc.validate({**json.loads(json.dumps(CFG)), "max_command_chars": 20})
    assert verdict(guard_repo, "echo x > .tmp/scratch/a.txt", cfg=cfg)[0] == "B"
    assert verdict(guard_repo, "ls -la .tmp/scratch/aaaaaa", cfg=cfg)[0] == "A"


# ---------------------------------------------------------------------------------------------------------------
# Failure policy: never block other tools; config errors block only shells; crashes block only guarded commands.


def run_hook(event: Any, *args: str, raw: str | None = None) -> subprocess.CompletedProcess[str]:
    data = raw if raw is not None else json.dumps(event)
    return subprocess.run(
        [PY, "-B", "-I", str(HOOKS / "tool_guard.py"), *args],
        input=data,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )


def test_other_tools_are_never_blocked(guard_repo: Path) -> None:
    for tool in ("Read", "Edit", "Write", "Grep", "Glob", "NotebookEdit"):
        event = {"tool_name": tool, "tool_input": {"command": "git push --force > tasks/STATUS.md"}}
        assert run_hook(event, "--git-mode", "worker").returncode == 0


def test_malformed_event_passes() -> None:
    assert run_hook(None, "--git-mode", "pm", raw="{not json").returncode == 0
    assert run_hook(None, "--git-mode", "pm", raw="[1, 2]").returncode == 0


def test_broken_config_blocks_only_shells(tmp_path: Path) -> None:
    bad = gc.ROOT / ".tmp" / "r3-guard-hooks-test" / f"bad-{os.getpid()}.json"
    bad.parent.mkdir(parents=True, exist_ok=True)
    try:
        bad.write_text('{"schema_version": 1}', encoding="utf-8")
        flags = ("--git-mode", "pm", "--config", str(bad))
        shell = run_hook({"tool_name": "Bash", "tool_input": {"command": "ls"}}, *flags)
        assert shell.returncode == 2 and bad.name in shell.stderr and "Edit tool" in shell.stderr
        edit = run_hook({"tool_name": "Edit", "tool_input": {}}, *flags)
        assert edit.returncode == 0
    finally:
        bad.unlink(missing_ok=True)


def test_invalid_hook_arguments_block_only_shells() -> None:
    bash = {"tool_name": "Bash", "tool_input": {"command": "ls"}}
    assert run_hook(bash).returncode == 2  # --git-mode missing
    assert run_hook(bash, "--git-mode", "admin").returncode == 2
    assert run_hook(bash, "--git-mode", "worker-merge").returncode == 2  # no --worktree
    assert run_hook({"tool_name": "Read", "tool_input": {}}).returncode == 0


def test_hook_process_blocks_and_warns(guard_repo: Path) -> None:
    cwd = str(guard_repo)
    pytest_cmd = {"tool_name": "Bash", "tool_input": {"command": "pytest"}, "cwd": cwd}
    blocked = run_hook(pytest_cmd, "--git-mode", "pm")
    assert blocked.returncode == 2 and "BLOCKED by tool_guard" in blocked.stderr
    assert "test_slot.py" in blocked.stderr
    read_cmd = {
        "tool_name": "PowerShell",
        "tool_input": {"command": "Get-Content a.txt"},
        "cwd": cwd,
    }
    warned = run_hook(read_cmd, "--git-mode", "pm")
    assert warned.returncode == 0
    context = json.loads(warned.stdout)["hookSpecificOutput"]
    assert context["hookEventName"] == "PreToolUse"
    assert "[read-router]" in context["additionalContext"]


def test_crash_blocks_only_commands_carrying_the_trigger(
    guard_repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(_ctx: Any) -> list[str]:
        raise RuntimeError("injected")

    monkeypatch.setattr(tg, "CRASH_LOG", guard_repo / ".tmp" / "scratch" / "crash.log")
    for name, trigger, harmless in [
        ("check_write", "echo x > .tmp/scratch/a", "ls -la"),
        ("check_git", "git status", "ls -la"),
        ("check_inline", "python x.py", "ls -la"),
        ("check_pytest", "pytest", "ls -la"),
    ]:
        with monkeypatch.context() as m:
            m.setattr(tg, name, boom)
            assert verdict(guard_repo, trigger)[0] == "B", name
            assert verdict(guard_repo, harmless)[0] == "W", name
    assert (guard_repo / ".tmp" / "scratch" / "crash.log").exists()


def test_unparseable_guarded_command_fails_closed(
    guard_repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_a: Any, **_k: Any) -> Any:
        raise ValueError("parser failure")

    monkeypatch.setattr(tg, "CRASH_LOG", guard_repo / ".tmp" / "scratch" / "crash.log")
    monkeypatch.setattr(st, "walk", broken)
    assert verdict(guard_repo, "Set-Content docs/a.md x", "PowerShell")[0] == "B"
    assert verdict(guard_repo, "git commit -m x", mode="worker")[0] == "B"
    assert verdict(guard_repo, "echo hello")[0] == "W"


def test_invisible_characters_next_to_guarded_commands_block(guard_repo: Path) -> None:
    assert verdict(guard_repo, "g\u200bit commit -m x", mode="worker")[0] == "B"
    assert verdict(guard_repo, "echo \u200b hello")[0] == "A"


def test_top_level_crash_does_not_lock_the_session(tmp_path: Path) -> None:
    """An import failure exits 1, which Claude Code treats as non-blocking: the tool call goes ahead."""
    hooks = tmp_path / "a" / "b" / "c" / "hooks"
    hooks.mkdir(parents=True)
    for name in ("tool_guard.py", "guard_config.py", "process_guard.py", "tool_health.py"):
        shutil.copy(HOOKS / name, hooks / name)
    (hooks / "shell_targets.py").write_text("raise ImportError('injected')\n", encoding="utf-8")
    proc = subprocess.run(
        [PY, "-B", "-I", str(hooks / "tool_guard.py"), "--git-mode", "pm"],
        input=json.dumps({"tool_name": "Bash", "tool_input": {"command": "git push --force"}}),
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert proc.returncode not in (0, 2) and "injected" in proc.stderr


# ---------------------------------------------------------------------------------------------------------------
# Hypothesis properties of the tokenisers (decision 130).

SAFE_SEGMENT = s.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789_-", min_size=1, max_size=8)


@given(
    parts=s.lists(SAFE_SEGMENT, min_size=1, max_size=3),
    quote=s.sampled_from(["", "'", '"']),
    allowed=s.booleans(),
)
def test_quoting_does_not_change_the_write_verdict(
    guard_repo: Path, parts: list[str], quote: str, allowed: bool
) -> None:
    rel = "/".join([".tmp", "scratch", *parts] if allowed else ["docs", *parts])
    plain = verdict(guard_repo, f"echo x > {rel}")[0]
    target = "/".join(f"{quote}{p}{quote}" for p in rel.split("/"))
    quoted = verdict(guard_repo, f"echo x > {target}")[0]
    assert plain == quoted == ("A" if allowed else "B")


@given(
    read=s.sampled_from(["git status", "git log -1", "git diff", "git show HEAD", "ls"]),
    sep=s.sampled_from([";", "&&", "||", "|", "\n", " & "]),
    write=s.sampled_from(
        ["echo x > tasks/STATUS.md", "rm docs/a.md", "touch src/new.py", "git commit -m x"]
    ),
)
def test_a_read_chained_with_a_write_is_blocked(
    guard_repo: Path, read: str, sep: str, write: str
) -> None:
    assert verdict(guard_repo, f"{read}{sep}{write}", mode="worker")[0] == "B"


@given(sub=s.text(alphabet="abcdefghijklmnopqrstuvwxyz-", min_size=2, max_size=12))
def test_worker_git_subcommands_outside_the_allowlist_are_blocked(
    guard_repo: Path, sub: str
) -> None:
    if sub in CFG["git_guard"]["readonly_subcommands"] or sub.startswith("-"):
        return
    assert verdict(guard_repo, f"git {sub} x", mode="worker")[0] == "B"


@given(
    command=s.text(min_size=0, max_size=60),
    verb=s.sampled_from(["Set-Content", "rm", ">", "git", "pytest", "python"]),
)
def test_a_crashing_parser_blocks_every_command_with_a_trigger(
    guard_repo: Path, command: str, verb: str
) -> None:
    def broken(*_a: Any, **_k: Any) -> Any:
        raise ValueError("parser failure")

    original, tg.CRASH_LOG = tg.CRASH_LOG, guard_repo / ".tmp" / "scratch" / "crash.log"
    walk, st.walk = st.walk, broken
    try:
        assert verdict(guard_repo, f"{command} {verb} docs/a.md", mode="worker")[0] == "B"
    finally:
        st.walk, tg.CRASH_LOG = walk, original


@given(command=s.text(max_size=80), tool=s.sampled_from(["Bash", "PowerShell", "Monitor"]))
def test_evaluate_never_raises(guard_repo: Path, command: str, tool: str) -> None:
    got, _ = verdict(guard_repo, command, tool, mode="worker")
    assert got in ("A", "W", "B")


@given(flips=s.lists(s.booleans(), min_size=14, max_size=14))
def test_case_variants_of_a_tracked_path_are_blocked(guard_repo: Path, flips: list[bool]) -> None:
    path = "tasks/STATUS.md"
    text = "".join(c.upper() if f else c for c, f in zip(path, flips, strict=False)) + path[14:]
    assert verdict(guard_repo, f"echo x > {text}")[0] == "B"
