"""Every process the tooling starts gets CREATE_NO_WINDOW on Windows and nothing on Linux (decision 756).

Behaviour per site class with labelled recorders (no process is started), plus an AST sweep that fails when a new
`subprocess` call appears in `tools/agent-workflow` or `scripts` without the flag or a reasoned allow-list entry.
"""

from __future__ import annotations

import ast
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from test_cli_binary import identify, make_tool
from test_cli_worker_codex import cw

sf = cw.sibling("spawn_flags")
NO_WINDOW = 0x08000000
ROOT = Path(__file__).resolve().parents[3]
TOOLS = ROOT / "tools" / "agent-workflow"


class Recorder:
    """Labelled double for `subprocess.run` or an injected runner: records the keyword options, returns nothing real."""

    def __init__(self) -> None:
        self.kwargs: list[dict[str, Any]] = []

    def __call__(self, argv: Any, **kwargs: Any) -> SimpleNamespace:
        self.kwargs.append(kwargs)
        return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")


Case = Callable[[pytest.MonkeyPatch, Path], Recorder]


def patched_run(monkeypatch: pytest.MonkeyPatch) -> Recorder:
    rec = Recorder()
    monkeypatch.setattr(subprocess, "run", rec)
    return rec


def git_eol(monkeypatch: pytest.MonkeyPatch, tmp: Path) -> Recorder:
    rec = patched_run(monkeypatch)
    cw.sibling("eol_check").ls_eol(tmp)
    return rec


def git_doc_ids(monkeypatch: pytest.MonkeyPatch, tmp: Path) -> Recorder:
    rec = patched_run(monkeypatch)
    cw.sibling("doc_id_unique")._git_lines(tmp, "ls-files")
    return rec


def git_decisions(monkeypatch: pytest.MonkeyPatch, tmp: Path) -> Recorder:
    rec = patched_run(monkeypatch)
    cw.sibling("decisions_archive").tracked_files(tmp, {"tasks/x.md"})
    return rec


def git_prepush(monkeypatch: pytest.MonkeyPatch, tmp: Path) -> Recorder:
    rec = patched_run(monkeypatch)
    prepush = cw.sibling("prepush_mark")
    with pytest.raises(
        SystemExit
    ):  # the empty fake output is not a commit id; only the call matters
        prepush.head_id(tmp, 5)
    return rec


def git_hook_progress(monkeypatch: pytest.MonkeyPatch, tmp: Path) -> Recorder:
    import worker_progress

    rec = patched_run(monkeypatch)
    cfg = {"worker_progress": {"git_status_lines": 5}, "git_timeout_seconds": 3}
    worker_progress.git_status(tmp, cfg)
    return rec


def git_hook_session(monkeypatch: pytest.MonkeyPatch, tmp: Path) -> Recorder:
    import session_context

    rec = patched_run(monkeypatch)
    session_context.run_git(["status"], time.monotonic() + 30)
    return rec


def hook_precompact_options(monkeypatch: pytest.MonkeyPatch, tmp: Path) -> Recorder:
    import precompact_snapshot

    rec = Recorder()
    rec(["unused"], **precompact_snapshot.no_window_options())  # the options the git call receives
    return rec


def query_usage(monkeypatch: pytest.MonkeyPatch, tmp: Path) -> Recorder:
    rec = Recorder()
    cw.sibling("usage_snapshot").antigravity_snapshot("agy", 5, rec)
    return rec


def query_version(monkeypatch: pytest.MonkeyPatch, tmp: Path) -> Recorder:
    rec = Recorder()
    tool = make_tool(tmp / "installed")

    def runner(
        argv: Any, **kwargs: Any
    ) -> SimpleNamespace:  # version text instead of the bytes of `Recorder`
        rec.kwargs.append(kwargs)
        return SimpleNamespace(stdout="tool-cli 1.2.3\n", returncode=0)

    identify([str(tool)], tmp, runner)
    return rec


def slot_child(monkeypatch: pytest.MonkeyPatch, tmp: Path) -> Recorder:
    slot = cw.sibling("test_slot")
    rec = Recorder()
    rec(["unused"], **slot._child_options())
    return rec


CASES: dict[str, Case] = {
    "git_eol_check": git_eol,
    "git_doc_id_unique": git_doc_ids,
    "git_decisions_archive": git_decisions,
    "git_prepush_mark": git_prepush,
    "hook_worker_progress": git_hook_progress,
    "hook_session_context": git_hook_session,
    "hook_precompact_snapshot": hook_precompact_options,
    "query_usage_snapshot": query_usage,
    "query_cli_binary_version": query_version,
    "test_slot_child": slot_child,
}


@pytest.mark.parametrize("name", sorted(CASES))
def test_windows_sites_or_the_flag_and_keep_every_other_option(
    name: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(sf, "NATIVE_WINDOWS", True)
    rec = CASES[name](monkeypatch, tmp_path)
    assert rec.kwargs, f"{name}: the site made no call"
    assert all(k["creationflags"] == NO_WINDOW for k in rec.kwargs)
    if name != "hook_precompact_snapshot":
        # the existing options survive (capture, timeout, stdin) next to the flag
        assert all(("timeout" in k or "stdin" in k or "stdout" in k) for k in rec.kwargs)


@pytest.mark.parametrize("name", sorted(CASES))
def test_posix_sites_pass_no_creationflags_at_all(
    name: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(sf, "NATIVE_WINDOWS", False)
    rec = CASES[name](monkeypatch, tmp_path)
    assert rec.kwargs, f"{name}: the site made no call"
    assert all("creationflags" not in k for k in rec.kwargs)


def test_test_slot_hands_its_own_standard_handles_to_a_windowless_child(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A CREATE_NO_WINDOW child with no redirection receives none of our handles (CPython sets STARTF_USESTDHANDLES
    only when one is passed): the output of the limited pytest would vanish when a caller captures it."""
    slot = cw.sibling("test_slot")
    monkeypatch.setattr(sf, "NATIVE_WINDOWS", True)
    options = slot._child_options()
    assert options["stdin"] is sys.__stdin__ or options["stdin"] is subprocess.DEVNULL
    assert options["stdout"] is sys.__stdout__ or options["stdout"] is subprocess.DEVNULL
    assert options["stderr"] is sys.__stderr__ or options["stderr"] is subprocess.DEVNULL
    monkeypatch.setattr(sys, "__stdout__", None)
    assert (
        slot._child_options()["stdout"] is subprocess.DEVNULL
    )  # nothing to inherit: never a hidden console


# ---------------------------------------------------------------- AST sweep of every spawn call

CALLS = {
    ("subprocess", name) for name in ("run", "Popen", "call", "check_call", "check_output")
} | {
    ("asyncio", "create_subprocess_exec"),
    ("asyncio", "create_subprocess_shell"),
    ("os", "system"),
}
CALLS |= {("os", "startfile"), ("os", "popen")}
# A `creationflags` keyword alone proves nothing (creationflags=0 or a group flag without the no-window bit):
# the call or, for a variable or a spread, its enclosing function must name one of these.
MARKERS = (
    "with_no_window",
    "windows_no_window",
    "suspended_options",
    "no_window_options",
    "_child_options",
    "CREATE_NO_WINDOW",
)
# (file relative to the project root, enclosing function) -> why a call without the flag is correct.
ALLOWED: dict[tuple[str, str], str] = {
    (
        "tools/agent-workflow/agy_spawn.py",
        "main",
    ): "inherits the hidden console of its owned parent (decision 756)",
    (
        "tools/agent-workflow/agy_probe_run.py",
        "run_tree",
    ): "POSIX branch only; Windows goes through the owned run",
    (
        "tools/agent-workflow/cli_worker.py",
        "launch_turn",
    ): "POSIX branch only; Windows returns earlier",
    (
        "tools/agent-workflow/owned_process_tree.py",
        "run",
    ): "POSIX branch only (passes the caller's kwargs through); Windows goes through the owned run",
    (
        "scripts/r3_ocr/ocr_live_round.py",
        "start_front",
    ): "stop_process sends CTRL_BREAK_EVENT, which needs the shared console (no hidden console of its own)",
    (
        "scripts/r3_ocr/ocr_live_round.py",
        "run_probe",
    ): "stop_process sends CTRL_BREAK_EVENT to the probe child: own process group, shared console",
}


def spawn_files() -> list[Path]:
    found = [p for p in TOOLS.rglob("*.py") if "tests" not in p.relative_to(TOOLS).parts]
    return sorted([*found, *(ROOT / "scripts").rglob("*.py")])


def enclosing_functions(tree: ast.AST) -> dict[int, ast.AST]:
    owner: dict[int, ast.AST] = {}
    for fn in ast.walk(tree):
        if isinstance(fn, ast.FunctionDef | ast.AsyncFunctionDef):
            for node in ast.walk(fn):
                owner[id(node)] = (
                    fn  # the innermost function wins because nested ones are visited later
                )
    return owner


def unflagged_calls(path: Path) -> list[tuple[str, int]]:
    return unflagged_in(path.read_text(encoding="utf-8"), path.relative_to(ROOT).as_posix())


def names_a_marker(node: ast.AST) -> bool:
    """True when the code under `node` references a marker: an identifier or attribute that contains one,
    or a string that is exactly one (`getattr(subprocess, "CREATE_NO_WINDOW", 0)`). Docstrings and comments
    are never code, and longer strings that merely mention a marker do not count."""
    skipped: set[int] = set()
    for scope in ast.walk(node):
        if isinstance(scope, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef | ast.Module):
            first = scope.body[0] if scope.body else None
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                skipped.add(id(first.value))
    for item in ast.walk(node):
        if isinstance(item, ast.Name) and any(m in item.id for m in MARKERS):
            return True
        if isinstance(item, ast.Attribute) and any(m in item.attr for m in MARKERS):
            return True
        if isinstance(item, ast.Constant) and id(item) not in skipped and item.value in MARKERS:
            return True
    return False


def assigned_values(function: ast.AST | None, name: str) -> list[ast.AST]:
    """Every value the enclosing function assigns to `name`: `name = v`, `name: T = v`, `name += v` or
    `name[key] = v`."""
    values: list[ast.AST] = []
    for node in ast.walk(function) if function is not None else ():
        if isinstance(node, ast.Assign):
            targets, value = node.targets, node.value
        elif isinstance(node, ast.AnnAssign | ast.AugAssign) and node.value is not None:
            targets, value = [node.target], node.value
        else:
            continue
        for target in targets:
            holder = target.value if isinstance(target, ast.Subscript) else target
            if isinstance(holder, ast.Name) and holder.id == name:
                values.append(value)
    return values


def call_is_flagged(call: ast.Call, function: ast.AST | None) -> bool:
    """The call names a marker itself, or a variable it spreads or passes as `creationflags` is assigned a
    value that does (a parameter or an unrelated marker elsewhere in the function proves nothing)."""
    if names_a_marker(call):
        return True
    variables = [
        k.value.id
        for k in call.keywords
        if isinstance(k.value, ast.Name) and (k.arg is None or k.arg == "creationflags")
    ]
    return any(
        names_a_marker(value)
        for variable in variables
        for value in assigned_values(function, variable)
    )


def unflagged_in(source: str, rel: str) -> list[tuple[str, int]]:
    tree = ast.parse(source)
    owner = enclosing_functions(tree)
    bad: list[tuple[str, int]] = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
            continue
        base = node.func.value
        if not (isinstance(base, ast.Name) and (base.id, node.func.attr) in CALLS):
            continue
        function = owner.get(id(node))
        name = getattr(function, "name", "<module>")
        if not call_is_flagged(node, function) and (rel, name) not in ALLOWED:
            bad.append((f"{rel}:{name}", node.lineno))
    return bad


def test_every_spawn_call_is_flagged_or_listed() -> None:
    files = spawn_files()
    assert len(files) > 50, "the sweep must see the tool and script trees"
    found = [item for path in files for item in unflagged_calls(path)]
    assert found == [], "spawn call without CREATE_NO_WINDOW (decision 756): " + ", ".join(
        f"{where} line {line}" for where, line in found
    )


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("subprocess.run(['x'])", [("probe.py:<module>", 2)]),
        ("subprocess.Popen(['x'], stdout=1)", [("probe.py:<module>", 2)]),
        ("def f(o):\n    subprocess.call(['x'], **o)", [("probe.py:f", 3)]),
        ("subprocess.run(['x'], creationflags=0)", [("probe.py:<module>", 2)]),
        (
            "subprocess.run(['x'], creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)",
            [("probe.py:<module>", 2)],
        ),
        (
            "def f(flags):\n    subprocess.run(['x'], creationflags=flags)",
            [("probe.py:f", 3)],
        ),
        ("subprocess.run(['x'], creationflags=subprocess.CREATE_NO_WINDOW)", []),
        (
            "def f():\n    flags = subprocess.CREATE_NO_WINDOW\n    subprocess.run(['x'], creationflags=flags)",
            [],
        ),
        ("def f():\n    o = with_no_window()\n    subprocess.run(['x'], **o)", []),
        (
            "def f():\n    '''Uses CREATE_NO_WINDOW and with_no_window.'''\n    o = {}\n    subprocess.run(['x'], **o)",
            [("probe.py:f", 5)],
        ),
        (
            "def f():\n    # CREATE_NO_WINDOW\n    o = {}\n    subprocess.run(['x'], **o)",
            [("probe.py:f", 5)],
        ),
        (
            "def f():\n    o = with_no_window()\n    subprocess.run(['y'], **o)\n    p = {}\n"
            "    subprocess.run(['x'], **p)",
            [("probe.py:f", 6)],
        ),
        (
            "def f(o):\n    unrelated = with_no_window()\n    subprocess.run(['x'], **o)",
            [("probe.py:f", 4)],
        ),
        (
            "def f():\n    o = {}\n    o['creationflags'] = subprocess.CREATE_NO_WINDOW\n"
            "    subprocess.run(['x'], **o)",
            [],
        ),
        (
            "def f():\n    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)\n"
            "    subprocess.run(['x'], creationflags=flags)",
            [],
        ),
    ],
)
def test_the_sweep_catches_an_unflagged_call(body: str, expected: list[tuple[str, int]]) -> None:
    assert unflagged_in("import subprocess\n" + body + "\n", "probe.py") == expected


def test_the_ocr_children_keep_the_shared_console_for_ctrl_break() -> None:
    """The OCR front and the reader probe are stopped with CTRL_BREAK_EVENT: their shared launch flags keep
    the process group and have no no-window bit (a console of its own would never see the event)."""
    lines = (ROOT / "scripts/r3_ocr/ocr_live_round.py").read_text(encoding="utf-8").splitlines()
    group = [ln for ln in lines if "CREATE_NEW_PROCESS_GROUP" in ln]
    assert len(group) == 1
    assert "CREATE_NO_WINDOW" not in group[0]


@pytest.mark.parametrize(
    "script",
    [
        "scripts/r3_e2e/generate_count_sets.py",
        "scripts/r3_e2e/test_ui_launch.py",
    ],
)
def test_scripts_or_the_flag_into_the_process_group_flag_never_replace_it(script: str) -> None:
    """A script that already sets CREATE_NEW_PROCESS_GROUP keeps it next to CREATE_NO_WINDOW (decision 756)."""
    lines = (ROOT / script).read_text(encoding="utf-8").splitlines()
    group = [ln for ln in lines if "CREATE_NEW_PROCESS_GROUP" in ln]
    assert group, "the script no longer sets the process-group flag: review this test"
    assert all("CREATE_NO_WINDOW" in ln for ln in group)


def test_the_allow_list_has_no_stale_entry() -> None:
    seen = set()
    for path in spawn_files():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        owner = enclosing_functions(tree)
        rel = path.relative_to(ROOT).as_posix()
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                base = node.func.value
                if isinstance(base, ast.Name) and (base.id, node.func.attr) in CALLS:
                    seen.add((rel, getattr(owner.get(id(node)), "name", "<module>")))
    assert set(ALLOWED) <= seen
