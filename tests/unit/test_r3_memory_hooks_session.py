"""R3-MEMORY-HOOKS (decision 353): memory_hooks.json, SessionStart injection, IN-FLIGHT copy.

Covers WP-02, WP-07, WP-10 and the configuration gate of tools/agent-workflow. Git runs on a real
fixture repository under tmp_path (read-only commands only in the hook); subprocess failures use
labelled doubles.
"""

from __future__ import annotations

import importlib.util
import io
import json
import os
import subprocess
from pathlib import Path
from types import ModuleType

import pytest
from hypothesis import given
from hypothesis import strategies as st

TOOLS = Path(__file__).resolve().parents[2] / "tools" / "agent-workflow"
HOOKS = TOOLS / "hooks"
COMMITTED_CONFIG = TOOLS / "memory_hooks.json"


def load(path: Path, name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


CONFIG_MODULE = load(TOOLS / "memory_hooks_config.py", "memory_hooks_config")


def write_config(path: Path, remove: tuple[str, ...] = (), **changes: object) -> Path:
    data = json.loads(COMMITTED_CONFIG.read_text(encoding="utf-8"))
    data.update(changes)
    for field in remove:
        del data[field]
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


# ---------------------------------------------------------------- memory_hooks.json


def test_committed_config_is_complete_and_valid() -> None:
    settings = CONFIG_MODULE.load(COMMITTED_CONFIG)
    assert settings.notes() == [] and settings.problems == {}
    assert set(settings.values) == set(CONFIG_MODULE.SPEC)
    assert settings.int_("total_inject_chars") <= CONFIG_MODULE.HOOK_CONTEXT_MAX_CHARS == 10000
    assert settings.int_("applied_from_decision") == 340
    assert settings.int_("note_inject_chars") == 8000  # the approved default (review R1)
    assert settings.int_("inbox_max_chars") <= settings.int_("pm_events_max_chars")


@pytest.mark.parametrize("field", sorted(CONFIG_MODULE.SPEC))
def test_every_missing_field_is_refused_by_name(tmp_path: Path, field: str) -> None:
    settings = CONFIG_MODULE.load(write_config(tmp_path / "c.json", remove=(field,)))
    with pytest.raises(CONFIG_MODULE.NotConfigured) as caught:
        settings.get(field)
    assert caught.value.field == field and str(caught.value).startswith(f"not configured: {field}")
    others = [f for f in CONFIG_MODULE.SPEC if f != field]
    assert all(settings.get(f) is not None for f in others)  # only the missing field is refused


@pytest.mark.parametrize(
    ("field", "bad"),
    [
        ("batch_branch", "--upload-pack=x"),
        ("batch_branch", "a..b"),
        ("batch_branch", ""),
        ("batch_branch", 5),
        ("git_timeout_seconds", 0),
        ("git_timeout_seconds", True),
        ("git_timeout_seconds", "8"),
        ("max_branch_lines", -1),
        ("total_inject_chars", 10001),
        ("total_inject_chars", 0),
        ("note_inject_chars", 1.5),
        ("inject_headings", []),
        ("inject_headings", ["USER AGREEMENTS"]),
        ("inject_headings", "## NOW"),
        ("settled_line_chars", 5),
        ("applied_from_decision", 0),
        ("decisions_default", -1),
        ("decisions_max", 0),
        ("decision_text_chars", 5),
        ("precompact_git_timeout_seconds", 0),
        ("precompact_git_status_lines", 0),
        ("inbox_max_chars", 0),
        ("pm_events_max_chars", 10001),
        ("worker_inbox_max_chars", 10001),
        ("inbox_max_chars", 10001),
    ],
)
def test_invalid_values_are_refused(tmp_path: Path, field: str, bad: object) -> None:
    settings = CONFIG_MODULE.load(write_config(tmp_path / "c.json", **{field: bad}))
    with pytest.raises(CONFIG_MODULE.NotConfigured) as caught:
        settings.get(field)
    assert caught.value.field == field and "missing" not in caught.value.reason


def test_values_override_and_the_documented_cap_is_accepted(tmp_path: Path) -> None:
    settings = CONFIG_MODULE.load(
        write_config(
            tmp_path / "c.json",
            batch_branch="release/2",
            total_inject_chars=10000,
            inject_headings=["## A", "## B"],
            inbox_max_chars=9000,
            decisions_default=0,
            precompact_git_status_lines=3,
        )
    )
    assert settings.int_("inbox_max_chars") == 9000 and settings.int_("decisions_default") == 0
    assert settings.int_("precompact_git_status_lines") == 3
    assert settings.str_("batch_branch") == "release/2"
    assert settings.int_("total_inject_chars") == 10000
    assert settings.tuple_("inject_headings") == ("## A", "## B")


def test_unreadable_or_non_object_file_and_unknown_fields_are_visible(tmp_path: Path) -> None:
    missing = CONFIG_MODULE.load(tmp_path / "nope.json")
    assert "unusable" in missing.notes()[0]
    with pytest.raises(CONFIG_MODULE.NotConfigured):
        missing.get("batch_branch")
    (tmp_path / "list.json").write_text("[1]", encoding="utf-8")
    assert "not a JSON object" in CONFIG_MODULE.load(tmp_path / "list.json").notes()[0]
    typo = CONFIG_MODULE.load(write_config(tmp_path / "t.json", batch_brnch="x"))
    assert typo.notes() == ["memory_hooks.json has unknown field(s): batch_brnch"]


# ---------------------------------------------------------------- SessionStart hook


def git(repo: Path, *args: str) -> None:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.invalid",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.invalid",
    }
    subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True, env=env, timeout=60
    )


def commit(repo: Path, name: str) -> None:
    (repo / name).write_text(name, encoding="utf-8")
    git(repo, "add", name)
    git(repo, "commit", "-m", name)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-b", "batch")
    commit(root, "base.txt")
    git(root, "branch", "feat-merged")
    git(root, "checkout", "-b", "feat-unmerged")
    commit(root, "feature.txt")
    git(root, "checkout", "batch")
    return root


NOTE = (
    "# PM note\n## USER AGREEMENTS 2026-10-11\n- ask before CI\n## History\n- old detail\n"
    "## IN-FLIGHT\n- worker w1: task T1, next: review\n- user question: Q9\n"
    "## NOW\n- worker x busy\n## AUTO SNAPSHOT t\n- IN-FLIGHT copy\n  - old copy\n"
)


@pytest.fixture
def hook(repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    module = load(HOOKS / "session_context.py", "session_context")
    state = repo / ".tmp" / "pm-state"
    state.mkdir(parents=True)
    budgets = tmp_path / "doc_budgets.json"
    budgets.write_text(
        json.dumps({"project": {}, "pm_note": 100000, "memory": {}}), encoding="utf-8"
    )
    monkeypatch.setattr(module, "ROOT", repo)
    monkeypatch.setattr(module, "STATE", state)
    monkeypatch.setattr(module, "BUDGETS", budgets)
    monkeypatch.setattr(
        module, "CONFIG", write_config(tmp_path / "memory_hooks.json", batch_branch="batch")
    )
    monkeypatch.delenv(module.WORKER_ENV_FLAG, raising=False)
    (state / "cli-workers.json").write_text("{}", encoding="utf-8")
    (state / "pm-continuation.md").write_text(NOTE, encoding="utf-8")
    return module


def run(
    hook: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    argv: tuple[str, ...] = ("--decisions", "0"),
) -> str:
    monkeypatch.setattr(
        "sys.stdin", io.StringIO(json.dumps({"session_id": "s-pm", "source": "compact"}))
    )
    assert hook.main(list(argv)) == 0
    return json.loads(capsys.readouterr().out)["hookSpecificOutput"]["additionalContext"]


def reconfigure(hook: ModuleType, remove: tuple[str, ...] = (), **changes: object) -> None:
    write_config(hook.CONFIG, remove, **changes)


def test_unmerged_branches_and_worktrees_are_listed(
    hook, repo, tmp_path, monkeypatch, capsys
) -> None:
    git(repo, "worktree", "add", str(repo / "work tree"), "feat-unmerged")
    text = run(hook, monkeypatch, capsys)
    assert "Branches not merged into batch" in text
    assert "- feat-unmerged" in text and "feat-merged" not in text
    assert "Worktrees:" in text and "work tree [feat-unmerged]" in text and "[batch]" in text


def test_branch_and_worktree_line_caps_are_configurable(hook, repo, monkeypatch, capsys) -> None:
    for n in range(3):
        git(repo, "branch", f"extra-{n}", "feat-unmerged")
    reconfigure(hook, batch_branch="batch", max_branch_lines=2, max_worktree_lines=1)
    text = run(hook, monkeypatch, capsys)
    assert text.count("\n- extra-") + text.count("\n- feat-unmerged") == 2 and "... 2 more" in text
    reconfigure(hook, batch_branch="batch", max_branch_lines=10)
    assert "... " not in run(hook, monkeypatch, capsys).split("Worktrees:")[0]


def test_only_read_only_git_runs_and_the_repository_is_unchanged(
    hook, repo, monkeypatch, capsys
) -> None:
    def refs() -> str:
        return subprocess.run(
            ["git", "-C", str(repo), "for-each-ref", "--format=%(refname) %(objectname)"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout

    before, calls = refs(), []
    real = subprocess.run

    def recording(args, **kwargs):  # labelled wrapper: records, then runs the real command
        calls.append(list(args))
        return real(args, **kwargs)

    monkeypatch.setattr(hook.subprocess, "run", recording)
    run(hook, monkeypatch, capsys)
    assert calls and all(c[:3] == ["git", "-C", str(repo)] for c in calls)
    assert {tuple(c[3:5]) for c in calls} == {("branch", "--no-merged"), ("worktree", "list")}
    assert refs() == before


@pytest.mark.parametrize(
    ("failure", "reason"),
    [
        (subprocess.TimeoutExpired("git", 1), "timed out"),
        (FileNotFoundError("git"), "FileNotFoundError"),
    ],
)
def test_git_failure_never_blocks_the_other_blocks(
    hook, monkeypatch, capsys, failure, reason
) -> None:
    def broken(*args, **kwargs):  # labelled double: git hangs or is not installed
        raise failure

    monkeypatch.setattr(hook.subprocess, "run", broken)
    text = run(hook, monkeypatch, capsys)
    assert f"unavailable ({reason})" in text and "- ask before CI" in text


def test_unknown_batch_branch_and_exhausted_deadline_are_reported(
    hook, monkeypatch, capsys
) -> None:
    reconfigure(hook, batch_branch="no-such-branch")
    assert "`git branch --no-merged no-such-branch` unavailable" in run(hook, monkeypatch, capsys)
    assert hook.run_git(["status"], deadline=0.0) == (None, "timed out")


def test_exhausted_deadline_never_starts_git(hook, monkeypatch) -> None:
    def forbidden(*args, **kwargs):  # labelled double: any call means the deadline was ignored
        raise AssertionError("git started after the deadline")

    monkeypatch.setattr(hook.subprocess, "run", forbidden)
    assert hook.run_git(["status"], deadline=0.0) == (None, "timed out")


def test_line_clip_marks_only_real_overflow(hook) -> None:
    assert hook.clipped_lines(["a", "b"], 2) == ["a", "b"]
    assert hook.clipped_lines(["a", "b", "c"], 2) == ["a", "b", "... 1 more"]


def test_a_head_too_small_to_be_useful_is_omitted_and_named(hook: ModuleType) -> None:
    out = hook.assemble([("first", "a" * 230), ("second", "b" * 500)], 400, 100, 40)
    assert out.startswith("a" * 230) and "b" * 5 not in out and "[cut: second" not in out
    assert out.endswith("[not injected, injection budget: second]")
    cut = hook.assemble([("first", "a" * 100), ("second", "b" * 500)], 400, 100, 40)
    assert "[cut: second over the injection budget]" in cut and len(cut) <= 400


def test_git_timeout_is_the_configured_value(hook, monkeypatch, capsys) -> None:
    seen = []
    real = subprocess.run

    def recording(args, **kwargs):  # labelled wrapper: records the timeout handed to subprocess
        seen.append(kwargs["timeout"])
        return real(args, **kwargs)

    monkeypatch.setattr(hook.subprocess, "run", recording)
    reconfigure(hook, batch_branch="batch", git_timeout_seconds=3)
    run(hook, monkeypatch, capsys)
    assert seen and all(0 < t <= 3 for t in seen)


def test_in_flight_is_injected_from_the_note_once_and_in_note_order(
    hook, monkeypatch, capsys
) -> None:
    text = run(hook, monkeypatch, capsys)
    assert text.count("worker w1: task T1") == 1 and "user question: Q9" in text
    assert text.index("ask before CI") < text.index("worker w1") < text.index("worker x busy")
    assert "old detail" not in text and "old copy" not in text  # the snapshot copy is not injected


def test_pending_decisions_are_listed_with_a_count_of_unmarked_rows(
    hook, repo, monkeypatch, capsys
) -> None:
    (repo / "tasks").mkdir()
    for name in ("src/a.py", "docs/b.md"):
        (repo / name).parent.mkdir(exist_ok=True)
        (repo / name).write_text("x", encoding="utf-8")
    (repo / "tasks" / "DECISIONS_INDEX.md").write_text(
        "| 339 | 2026-10-15 | old, no marker | x |\n"
        "| 340 | 2026-10-15 | done. applied: src/a.py, docs/b.md | x |\n"
        "| 341 | 2026-10-15 | open. applied: pending | x |\n"
        "| 342 | 2026-10-15 | no marker | x |\n"
        "| 343a | 2026-10-15 | open. applied: pending | x |\n",
        encoding="utf-8",
    )
    text = run(hook, monkeypatch, capsys)
    assert "not yet applied (`applied: pending`): 341, 343a." in text
    assert "1 decision row(s) from 340 on have no valid `applied:` marker (first: 342)" in text
    reconfigure(hook, batch_branch="batch", applied_from_decision=343, pending_rows_max=1)
    later = run(hook, monkeypatch, capsys)
    assert "applied: pending`): 343a." in later and "marker" not in later
    reconfigure(hook, batch_branch="batch", pending_rows_max=1)
    assert "341 (+1 more)" in run(hook, monkeypatch, capsys)


def test_settled_head_is_cut_at_a_line_and_a_missing_file_says_how_to_build_it(
    hook, monkeypatch, capsys
) -> None:
    text = run(hook, monkeypatch, capsys)
    assert "settled.md missing: run `recall.py build --settled`" in text
    lines = ["# Settled"] + [f"- kw{n} | {n} | line {n}" for n in range(100)]
    (hook.STATE / "settled.md").write_text("\n".join(lines), encoding="utf-8")
    reconfigure(hook, batch_branch="batch", settled_head_chars=120)
    text = run(hook, monkeypatch, capsys)
    head = text.split("Settled decisions (head of .tmp/pm-state/settled.md):\n")[1]
    assert len(head) <= 120 and head.endswith(tuple("0123456789")) and "line 99" not in head


def test_total_budget_cuts_lower_blocks_never_the_note(hook, repo, monkeypatch, capsys) -> None:
    (hook.STATE / "settled.md").write_text(
        "\n".join(f"- row {n} | {n} | " + "x" * 80 for n in range(200)), encoding="utf-8"
    )
    (repo / "tasks").mkdir()
    (repo / "tasks" / "DECISIONS_INDEX.md").write_text(
        "".join(f"| {n} | 2026-01-01 | rule {n} | x |\n" for n in range(1, 40)), encoding="utf-8"
    )
    reconfigure(hook, batch_branch="batch", total_inject_chars=900, settled_head_chars=5000)
    text = run(hook, monkeypatch, capsys, ("--decisions", "20"))
    assert len(text) <= 900
    for needed in ("ask before CI", "worker w1", "worker x busy"):
        assert needed in text
    assert "[cut: settled decisions over the injection budget]" in text or "[not injected" in text
    reconfigure(hook, batch_branch="batch", total_inject_chars=9500, settled_head_chars=2000)
    full = run(hook, monkeypatch, capsys, ("--decisions", "20"))
    assert len(full) <= 9500 and "[cut:" not in full and "[not injected" not in full


def test_default_output_stays_inside_the_documented_cap_with_the_committed_config(
    hook, repo, monkeypatch, capsys
) -> None:
    write_config(hook.CONFIG, batch_branch="batch", note_inject_chars=10**6)
    hook.STATE.joinpath("pm-continuation.md").write_text(
        "## USER AGREEMENTS\n" + "- agreement line\n" * 2000, encoding="utf-8"
    )
    hook.STATE.joinpath("settled.md").write_text("- s\n" * 5000, encoding="utf-8")
    assert len(run(hook, monkeypatch, capsys)) <= 9500


@pytest.mark.parametrize(
    "field", ["batch_branch", "git_timeout_seconds", "max_branch_lines", "max_worktree_lines"]
)
def test_unconfigured_git_field_switches_off_only_the_git_block(
    hook, monkeypatch, capsys, field
) -> None:
    reconfigure(hook, remove=(field,))
    text = run(hook, monkeypatch, capsys)
    assert f"not configured: {field} (missing)" in text
    assert (
        "Branches not merged" not in text and "Worktrees:" not in text and "- ask before CI" in text
    )


def test_bad_note_settings_preserve_agreements_with_a_valid_total_budget(
    hook: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for removed in ("inject_headings", "note_inject_chars"):
        reconfigure(hook, remove=(removed,))
        text = run(hook, monkeypatch, capsys)
        assert f"not configured: {removed}" in text
        assert "ask before CI" in text
        for skipped in ("worker w1", "user question: Q9", "worker x busy", "old detail"):
            assert skipped not in text
    reconfigure(hook, remove=("total_inject_chars",))
    text = run(hook, monkeypatch, capsys)
    assert "not configured: total_inject_chars" in text
    assert "ask before CI" not in text
    hook.CONFIG.write_text("{broken", encoding="utf-8")
    text = run(hook, monkeypatch, capsys)
    assert "memory_hooks.json unusable" in text
    assert "ask before CI" not in text
    hook.CONFIG.unlink()
    text = run(hook, monkeypatch, capsys)
    assert "unusable" in text and "ask before CI" not in text


def test_nondefault_headings_and_note_budget_limit_actual_injection(
    hook: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (hook.STATE / hook.NOTE_NAME).write_text(
        "## CUSTOM\n- keep from the configured section " + "x" * 220 + " end marker\n"
        "## NOW\n- unselected section\n",
        encoding="utf-8",
    )
    reconfigure(hook, inject_headings=["## CUSTOM"], note_inject_chars=97, total_inject_chars=1400)
    text = run(hook, monkeypatch, capsys)
    assert "keep from the configured section" in text
    assert "end marker" not in text and "unselected section" not in text


def test_note_cap_default_keeps_a_long_note_whole_and_a_cut_is_named(
    hook, repo, monkeypatch, capsys
) -> None:
    agreements = "".join(
        f"- agreement {n:04d} " + "a" * 60 + "\n" for n in range(80)
    )  # ~6,200 chars
    hook.STATE.joinpath("pm-continuation.md").write_text(
        "## USER AGREEMENTS\n" + agreements + "## IN-FLIGHT\n- last-line-of-flight\n",
        encoding="utf-8",
    )
    text = run(hook, monkeypatch, capsys)
    assert "agreement 0079" in text and "last-line-of-flight" in text and "[cut" not in text
    assert "note_inject_chars" not in text
    # The note is cut last, and a cut is named; a cap above the room the total leaves is said so.
    hook.STATE.joinpath("settled.md").write_text("- s | 1 | row\n" * 400, encoding="utf-8")
    reconfigure(hook, batch_branch="batch", total_inject_chars=3000, note_inject_chars=8000)
    short = run(hook, monkeypatch, capsys)
    assert len(short) <= 3000 and "[cut: continuation note over the injection budget]" in short
    assert "[not injected, injection budget: configuration problems, branches" in short
    reconfigure(hook, batch_branch="batch", total_inject_chars=10000, note_inject_chars=9990)
    assert "note_inject_chars 9990 is above the room" in run(hook, monkeypatch, capsys)
    assert "agreement 0000" in short and "Settled decisions (head" not in short


def test_newest_decisions_follow_the_configured_default_cap_and_text_length(
    hook, repo, monkeypatch, capsys
) -> None:
    (repo / "tasks").mkdir()
    (repo / "tasks" / "DECISIONS_INDEX.md").write_text(
        "".join(f"| {n} | 2026-01-01 | rule {n} " + "w" * 60 + " | x |\n" for n in range(1, 40)),
        encoding="utf-8",
    )
    reconfigure(hook, batch_branch="batch", decisions_default=3, decisions_max=5)
    default = run(hook, monkeypatch, capsys, ())
    assert "rule 39" in default and "rule 37" in default and "rule 36" not in default
    capped = run(hook, monkeypatch, capsys, ("--decisions", "99"))
    assert "rule 35" in capped and "rule 34" not in capped  # decisions_max wins over the option
    reconfigure(hook, batch_branch="batch", decision_text_chars=25)
    assert "w" * 30 not in run(hook, monkeypatch, capsys, ("--decisions", "2"))
    reconfigure(hook, remove=("decisions_max",))
    text = run(hook, monkeypatch, capsys, ("--decisions", "2"))
    assert "not configured: decisions_max" in text and "rule 39" not in text
    assert "ask before CI" in text


def test_worktrees_on_unmerged_branches_come_first_then_newest_first(hook) -> None:
    porcelain = "\n\n".join(
        f"worktree /w/{name}\nHEAD abc\nbranch refs/heads/{name}"
        for name in ("main", "old-merged", "open-1", "new-merged", "open-2")
    )
    lines = hook.worktree_lines(porcelain, frozenset({"open-1", "open-2"}))
    assert [line.split(" ")[0] for line in lines] == [
        "/w/open-1",
        "/w/open-2",
        "/w/new-merged",
        "/w/old-merged",
        "/w/main",
    ]


def test_email_like_text_is_replaced(hook, monkeypatch, capsys) -> None:
    hook.STATE.joinpath("pm-continuation.md").write_text(
        "## USER AGREEMENTS\n- mail me at someone.name+x@example.com please\n", encoding="utf-8"
    )
    text = run(hook, monkeypatch, capsys)
    assert "[email]" in text and "@example.com" not in text


def test_worker_sessions_still_get_nothing(hook, monkeypatch, capsys) -> None:
    monkeypatch.setenv(hook.WORKER_ENV_FLAG, "1")
    monkeypatch.setattr(
        "sys.stdin", io.StringIO(json.dumps({"session_id": "s", "source": "startup"}))
    )
    assert hook.main([]) == 0 and capsys.readouterr().out == ""


@given(
    blocks=st.lists(st.tuples(st.text(min_size=1, max_size=12), st.text(max_size=400)), max_size=8),
    limit=st.integers(min_value=0, max_value=1200),
)
def test_assemble_never_exceeds_the_limit_and_keeps_a_fitting_first_block(
    blocks: list[tuple[str, str]], limit: int
) -> None:
    module = load(HOOKS / "session_context.py", "session_context_property")
    reserve = limit // 4
    out = module.assemble(blocks, limit, reserve, 40)
    assert len(out) <= limit
    if blocks:
        first = module.EMAIL.sub("[email]", blocks[0][1]).strip()
        if first and len(first) <= limit - reserve:
            assert out.startswith(first)


# ---------------------------------------------------------------- PreCompact IN-FLIGHT copy


@pytest.fixture
def snapshot(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    module = load(HOOKS / "precompact_snapshot.py", "precompact_snapshot")
    state = tmp_path / ".tmp" / "pm-state"
    state.mkdir(parents=True)
    monkeypatch.setattr(module, "ROOT", tmp_path)
    monkeypatch.setattr(module, "STATE", state)
    monkeypatch.setattr(module, "NOTE", state / "pm-continuation.md")
    monkeypatch.setattr(module, "git_status", lambda: ["## main"])
    monkeypatch.setattr(module, "CONFIG", write_config(tmp_path / "memory_hooks.json"))
    monkeypatch.delenv(module.WORKER_ENV_FLAG, raising=False)
    module.NOTE.write_text(NOTE, encoding="utf-8")
    return module


def compact(module: ModuleType, monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setattr(
        "sys.stdin", io.StringIO(json.dumps({"session_id": "s-pm", "trigger": "auto"}))
    )
    assert module.main() == 0
    return module.NOTE.read_text(encoding="utf-8")


def test_in_flight_section_is_copied_into_the_snapshot(snapshot, monkeypatch) -> None:
    text = compact(snapshot, monkeypatch)
    snap = text.split("## AUTO SNAPSHOT", 1)[1]
    assert "- IN-FLIGHT (copy of the note's `## IN-FLIGHT` section at snapshot time):" in snap
    assert "  - worker w1: task T1, next: review" in snap and "  - user question: Q9" in snap
    assert (
        text.count("\n## IN-FLIGHT\n") == 1
    )  # the PM's own section is untouched and not duplicated
    assert "old copy" not in text  # the earlier snapshot was replaced
    assert not [line for line in snap.split("\n")[1:] if line.startswith("## ")]


def test_repeated_compactions_do_not_grow_the_note(snapshot, monkeypatch) -> None:
    first = compact(snapshot, monkeypatch)
    second = compact(snapshot, monkeypatch)
    assert len(second) <= len(first) + 40 and second.count("worker w1: task T1") == 2


def test_copy_is_bounded_and_says_so(snapshot, monkeypatch) -> None:
    write_config(snapshot.CONFIG, inflight_snapshot_chars=20)
    snap = compact(snapshot, monkeypatch).split("## AUTO SNAPSHOT", 1)[1]
    assert "[cut at 20 characters]" in snap and "user question" not in snap


def test_a_heading_inside_the_section_cannot_start_a_fake_section(snapshot, monkeypatch) -> None:
    snapshot.NOTE.write_text("## IN-FLIGHT\nbody\n### sub\n## NOW\nn\n", encoding="utf-8")
    text = compact(snapshot, monkeypatch)
    assert text.count("\n## ") + text.startswith("## ") == 3  # IN-FLIGHT, NOW, AUTO SNAPSHOT
    assert "  ### sub" in text


def test_git_status_limits_are_configured_and_a_missing_value_is_named(
    tmp_path, monkeypatch
) -> None:
    module = load(HOOKS / "precompact_snapshot.py", "precompact_snapshot_git")
    seen = []

    def fake_run(
        args, **kwargs
    ):  # labelled double: a fixed short status, records the timeout handed over
        seen.append(kwargs["timeout"])
        status = "\n".join(f" M f{n}.py" for n in range(6))
        return subprocess.CompletedProcess(args, 0, stdout=status, stderr="")

    monkeypatch.setattr(module.subprocess, "run", fake_run)
    monkeypatch.setattr(
        module,
        "CONFIG",
        write_config(
            tmp_path / "g.json", precompact_git_timeout_seconds=7, precompact_git_status_lines=2
        ),
    )
    lines = module.git_status()
    assert seen == [7] and len(lines) == 3 and lines[-1] == "... 4 more lines"
    for field in ("precompact_git_timeout_seconds", "precompact_git_status_lines"):
        monkeypatch.setattr(
            module, "CONFIG", write_config(tmp_path / f"{field}.json", remove=(field,))
        )
        lines = module.git_status()
        assert len(lines) == 1 and f"not configured: {field}" in lines[0]


def test_missing_section_and_missing_setting_are_reported_not_hidden(snapshot, monkeypatch) -> None:
    snapshot.NOTE.write_text("## NOW\nn\n", encoding="utf-8")
    assert "- IN-FLIGHT: none (the note has no `## IN-FLIGHT` section or it is empty)" in compact(
        snapshot, monkeypatch
    )
    write_config(snapshot.CONFIG, remove=("inflight_snapshot_chars",))
    text = compact(snapshot, monkeypatch)
    assert "- IN-FLIGHT copy skipped: not configured: inflight_snapshot_chars (missing)" in text
    assert "- git status:" in text  # the rest of the snapshot is still written
