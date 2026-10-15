"""R3-MEMORY-HOOKS (decision 353): settled index (WP-09), applied lint (WP-15), PM events (WP-12).

Fixture-only: decision rows, registries and inboxes are built under tmp_path; no real index,
registry or secret is read.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest
from hypothesis import given
from hypothesis import strategies as st

TOOLS = Path(__file__).resolve().parents[2] / "tools" / "agent-workflow"
COMMITTED_CONFIG = TOOLS / "memory_hooks.json"
NUDGE = TOOLS / "hooks" / "ctx_nudge.py"


def load(path: Path, name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def write_config(path: Path, remove: tuple[str, ...] = (), **changes: object) -> Path:
    data = json.loads(COMMITTED_CONFIG.read_text(encoding="utf-8"))
    data.update(changes)
    for field in remove:
        del data[field]
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


# ---------------------------------------------------------------- recall.py build --settled

ROWS = (
    "| Id | Date | Rule | Where |\n|---|---|---|---|\n"
    "| 1 | 2026-01-01 | Keep the `ruff` gate on every push. | [a](x.md) |\n"
    "| 2 | 2026-01-02 | Use **sqlite** recall for the notes. | x |\n"
    "| 3 | 2026-01-03 | Replaces 1: the gate now runs `mypy` as well. | x |\n"
    "| 4 | 2026-01-04 | Amends 2(1): recall also indexes docs. | x |\n"
    "| 5 | 2026-01-05 | This replaces the old habit of asking twice. | x |\n"
    '| 6 | 2026-01-06 | User said "please never delete any model file without asking". | x |\n'
    "| 6a | 2026-01-07 | Supplement to six, token hf_" + "A1b2C3d4E5" * 3 + " leaked. | x |\n"
    "| 7 | 2026-01-08 | Replaces 99, a row that does not exist. Mail me@example.com. | x |\n"
    "| 8 | 2026-01-09 | Supersedes 9, which is a later row. | x |\n"
    "| 9 | 2026-01-10 | Nine stays. | x |\n"
)


@pytest.fixture
def recall() -> ModuleType:
    return load(TOOLS / "recall.py", "recall_r3")


def settled(recall: ModuleType, text: str = ROWS, max_chars: int = 4000, line: int = 90) -> str:
    stop = {"gate", "also"}
    return recall.settled_text([text], max_chars, line, 3, stop)


def row(out: str, ident: str) -> str:
    return next(line for line in out.split("\n") if f" | {ident} | " in line)


def test_newest_first_and_replaced_rows_are_dropped(recall) -> None:
    out = settled(recall)
    ids = [line.split(" | ")[1] for line in out.split("\n") if line.startswith("- ")]
    assert ids == ["9", "8", "7", "6a", "6", "5", "4", "3", "2"]  # 1 is replaced by 3
    assert "[replaces 1]" in row(out, "3")


def test_partial_amendment_annotates_instead_of_dropping(recall) -> None:
    assert "[amended in part by 4]" in row(settled(recall), "2")


def test_non_references_and_forward_references_change_nothing(recall) -> None:
    out = settled(recall)  # "the old habit", the missing row 99 and a later row 9 drop nothing
    assert all(f" | {ident} | " in out for ident in ("5", "7", "9"))


def test_row_lines_are_clipped_and_long_quotes_collapse(recall) -> None:
    text = row(settled(recall, line=40), "6").split(" | ", 2)[2]
    assert text.endswith("...") and len(text) <= 43
    assert "please never delete" not in row(settled(recall, line=200), "6")


def test_secrets_and_emails_never_reach_the_index(recall) -> None:
    out = settled(recall, line=200)
    assert "A1b2C3d4E5A1b2" not in out and "@example.com" not in out and "[email]" in out


def test_size_is_bounded_and_the_cut_is_reported(recall) -> None:
    out = settled(recall, max_chars=520)
    assert len(out) <= 520 and "older row(s) not listed: size limit]" in out
    assert " | 9 | " in out  # the newest rows are kept
    assert settled(recall) == settled(recall)  # deterministic


@given(
    max_chars=st.integers(min_value=60, max_value=1500),
    line=st.integers(min_value=20, max_value=200),
)
def test_settled_size_bound_holds_for_any_limits(max_chars, line) -> None:
    module = load(TOOLS / "recall.py", "recall_prop")
    out = module.settled_text([ROWS], max_chars, line, 4, set())
    assert len(out) <= max_chars and out.endswith("\n")


def make_root(tmp_path: Path, rows: str = ROWS) -> Path:
    root = tmp_path / "root"
    (root / "tasks" / "archive").mkdir(parents=True)
    (root / "tasks" / "DECISIONS_INDEX.md").write_text(rows, encoding="utf-8")
    (root / "tasks" / "archive" / "DECISIONS_INDEX-0001.md").write_text(
        "| 0 | 2025-12-31 | Archived rule zero. | x |\n", encoding="utf-8"
    )
    return root


def test_build_writes_inside_the_root_and_reads_the_archive(recall, tmp_path) -> None:
    root = make_root(tmp_path)
    config = write_config(tmp_path / "c.json")
    out = root / ".tmp" / "pm-state" / "settled.md"
    assert recall.build_settled(root, out, config) == 10
    assert " | 0 | Archived rule zero." in out.read_text(encoding="utf-8")
    assert list(out.parent.glob("*.tmp")) == []


def test_build_refuses_outside_secret_and_missing_inputs(recall, tmp_path) -> None:
    root = make_root(tmp_path)
    config = write_config(tmp_path / "c.json")
    for bad in (tmp_path / "elsewhere.md", root / ".secrets" / "settled.md"):
        with pytest.raises(recall.RecallError):
            recall.build_settled(root, bad, config)
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(recall.RecallError, match="no decision index"):
        recall.build_settled(empty, empty / "s.md", config)


@pytest.mark.parametrize(
    "field",
    ["settled_max_chars", "settled_line_chars", "settled_keywords_per_row", "settled_stopwords"],
)
def test_build_refuses_a_missing_setting_by_name(recall, tmp_path, field) -> None:
    root = make_root(tmp_path)
    config = write_config(tmp_path / "c.json", remove=(field,))
    with pytest.raises(recall.RecallError, match=f"not configured: {field}"):
        recall.build_settled(root, root / "s.md", config)


def test_settled_limits_are_configurable(recall, tmp_path) -> None:
    root = make_root(tmp_path)
    config = write_config(tmp_path / "c.json", settled_max_chars=500, settled_line_chars=30)
    recall.build_settled(root, root / "s.md", config)
    text = (root / "s.md").read_text(encoding="utf-8")
    assert len(text) <= 500 and "size limit]" in text


def test_cli_build_settled_writes_the_state_file(recall, tmp_path, monkeypatch, capsys) -> None:
    root = make_root(tmp_path)
    monkeypatch.setattr(recall, "ROOT", root)
    monkeypatch.setattr(recall, "STATE", root / ".tmp" / "pm-state")
    monkeypatch.setattr(recall, "CONFIG", write_config(tmp_path / "c.json"))
    assert (
        recall.main(["build", "--settled", "--db", str(root / ".tmp" / "pm-state" / "r.sqlite")])
        == 0
    )
    assert "settled=10" in capsys.readouterr().out
    assert (root / ".tmp" / "pm-state" / "settled.md").is_file()
    monkeypatch.setattr(
        recall, "CONFIG", write_config(tmp_path / "d.json", remove=("settled_max_chars",))
    )
    assert (
        recall.main(["build", "--settled", "--db", str(root / ".tmp" / "pm-state" / "r.sqlite")])
        == 2
    )
    assert "not configured: settled_max_chars" in capsys.readouterr().err


# ---------------------------------------------------------------- decisions_applied.py


@pytest.fixture
def applied() -> ModuleType:
    return load(TOOLS / "decisions_applied.py", "decisions_applied_r3")


@pytest.mark.parametrize(
    ("cell", "state", "files"),
    [
        (" rule. applied: src/a.py ", "applied", ("src/a.py",)),
        (" rule. applied: `src/a.py`, docs/b.md | x", "applied", ("src/a.py", "docs/b.md")),
        (" rule (applied: tools/x.py)", "malformed", ()),
        (" rule. applied: pending ", "pending", ()),
        (" rule. APPLIED: Pending", "pending", ()),
        (" rule. applied: pending, src/a.py", "malformed", ()),
        (" rule. applied:", "malformed", ()),
        (" rule. applied: a.py,, b.py", "malformed", ()),
        (" rule. applied: a b.py", "malformed", ()),
        (" no marker, only unapplied: x", "missing", ()),
        (" applied: old.py ... applied: pending", "malformed", ()),
    ],
)
def test_parse_marker(applied, cell, state, files) -> None:
    assert applied.parse_marker(cell) == (state, files)


def test_scan_respects_the_first_decision_and_suffixes(applied) -> None:
    text = (
        "| 339 | 2026-10-14 | old. | x |\n| 340 | 2026-10-15 | a. applied: x.py | x |\n"
        "| 340a | 2026-10-15 | b. applied: pending | x |\n| 341 | 2026-10-15 | c. | x |\n"
        "not a row\n"
    )
    rows = applied.scan(text, 340)
    assert [(r.ident, r.state, r.line) for r in rows] == [
        ("340", "applied", 2),
        ("340a", "pending", 3),
        ("341", "missing", 4),
    ]
    assert applied.scan(text, 341)[0].ident == "341" and applied.scan(text, 1000) == []


@given(st.text(max_size=200))
def test_parse_marker_never_raises_and_returns_a_known_state(text) -> None:
    module = load(TOOLS / "decisions_applied.py", "decisions_applied_prop")
    state, files = module.parse_marker(text)
    assert state in ("applied", "pending", "missing", "malformed")
    assert (state == "applied") == bool(files)


def run_lint(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-B", "-I", str(TOOLS / "decisions_applied.py"), *args],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def test_cli_passes_fails_and_refuses(tmp_path) -> None:
    config = write_config(tmp_path / "c.json", applied_from_decision=10)
    index = tmp_path / "idx.md"
    index.write_text(
        "| 9 | 2026-01-01 | old | x |\n| 10 | 2026-01-01 | a. applied: p.py | x |\n"
        "| 11 | 2026-01-01 | b. applied: pending | x |\n",
        encoding="utf-8",
    )
    ok = run_lint("check", "--index", str(index), "--config", str(config))
    assert ok.returncode == 0 and "pending 1 (11); bad 0" in ok.stdout
    index.write_text(
        index.read_text(encoding="utf-8") + "| 12 | 2026-01-01 | c. | x |\n", encoding="utf-8"
    )
    bad = run_lint("check", "--index", str(index), "--config", str(config))
    assert bad.returncode == 1 and "idx.md:4 decision 12: missing" in bad.stdout
    gone = write_config(tmp_path / "g.json", remove=("applied_from_decision",))
    refused = run_lint("check", "--index", str(index), "--config", str(gone))
    assert refused.returncode == 2 and "not configured: applied_from_decision" in refused.stderr
    unreadable = run_lint("check", "--index", str(tmp_path / "none.md"), "--config", str(config))
    assert unreadable.returncode == 2 and "cannot read" in unreadable.stderr


def test_override_of_the_first_decision_changes_the_result(tmp_path) -> None:
    index = tmp_path / "idx.md"
    index.write_text("| 5 | 2026-01-01 | no marker | x |\n", encoding="utf-8")
    assert (
        run_lint(
            "check",
            "--index",
            str(index),
            "--config",
            str(write_config(tmp_path / "a.json", applied_from_decision=6)),
        ).returncode
        == 0
    )
    assert (
        run_lint(
            "check",
            "--index",
            str(index),
            "--config",
            str(write_config(tmp_path / "b.json", applied_from_decision=5)),
        ).returncode
        == 1
    )


# ---------------------------------------------------------------- supervisor_events.py


@pytest.fixture
def events() -> ModuleType:
    return load(TOOLS / "supervisor_events.py", "supervisor_events_r3")


class Env:
    def __init__(self, module: ModuleType, tmp_path: Path, config: Path | None = None) -> None:
        self.module, self.dir = module, tmp_path
        self.registry = tmp_path / "cli-workers.json"
        self.config = config or write_config(tmp_path / "c.json")

    def registry_with(self, **workers: dict[str, object]) -> None:
        self.registry.write_text(json.dumps({"workers": workers}), encoding="utf-8")

    def poll(self, *extra: str) -> int:
        return self.module.main(
            [
                "poll",
                "--registry",
                str(self.registry),
                "--state-file",
                str(self.dir / "ev.json"),
                "--inbox-dir",
                str(self.dir / "inbox"),
                "--config",
                str(self.config),
                *extra,
            ]
        )

    def inbox(self) -> str:
        path = self.dir / "inbox" / "pm.events.md"
        return path.read_text(encoding="utf-8") if path.exists() else ""


def worker(
    status: str, turns: int = 1, session: str = "s1", label: str = "T1"
) -> dict[str, object]:
    return {"status": status, "turns": turns, "session_id": session, "label": label}


def test_first_poll_is_a_baseline_then_busy_to_idle_queues_one_event(events, tmp_path) -> None:
    env = Env(events, tmp_path)
    env.registry_with(w1=worker("busy"))
    assert env.poll() == 0 and env.inbox() == ""
    env.registry_with(w1=worker("idle"))
    assert env.poll() == 0
    assert (
        env.inbox().count("\n") == 1 and "Step 0 ready / turn done: w1 T1 (turn 1)" in env.inbox()
    )
    env.poll()  # nothing changed: no repeat
    assert env.inbox().count("\n") == 1


def test_later_turns_are_not_labelled_step_zero(events, tmp_path) -> None:
    env = Env(events, tmp_path)
    env.registry_with(w1=worker("busy", 3))
    env.poll()
    env.registry_with(w1=worker("idle", 3))
    env.poll()
    assert "turn done: w1 T1 (turn 3)" in env.inbox() and "Step 0" not in env.inbox()


def test_error_status_is_reported_and_other_changes_are_not(events, tmp_path) -> None:
    env = Env(events, tmp_path)
    env.registry_with(
        a=worker("busy"), b=worker("busy", session="s2"), c=worker("busy"), d=worker("idle")
    )
    env.poll()
    env.registry_with(
        a=worker("error rc=3"),
        b=worker("busy", session="s9"),
        c=worker("retired"),
        d=worker("busy"),
        e=worker("idle"),
    )
    env.poll()
    text = env.inbox()
    assert "turn ended with error: a T1 (error rc=3)" in text
    assert (
        text.count("\n") == 1
    )  # restarted session, retired, idle->busy and a new worker: no events


def test_unreadable_registry_keeps_the_state(events, tmp_path, capsys) -> None:
    env = Env(events, tmp_path)
    env.registry_with(w1=worker("busy"))
    env.poll()
    env.registry.write_text("{broken", encoding="utf-8")
    assert env.poll() == 0 and "registry unreadable" in capsys.readouterr().err
    env.registry_with(w1=worker("idle"))
    env.poll()
    assert "turn done: w1" in env.inbox()


def test_inbox_is_bounded_and_says_how_much_was_dropped(events, tmp_path, capsys) -> None:
    env = Env(events, tmp_path, write_config(tmp_path / "c.json", inbox_max_chars=200))
    names = {f"worker{n}": worker("busy") for n in range(10)}
    env.registry_with(**names)
    env.poll()
    env.registry_with(**{k: worker("idle", 2) for k in names})
    env.poll()
    text = env.inbox()
    assert len(text) <= 200 and "earlier event(s) dropped: the PM inbox is full" in text
    assert "worker9" in text and "worker0" not in text  # the newest events survive
    assert "dropped, inbox full" in capsys.readouterr().err


def test_inbox_limit_is_required(events, tmp_path, capsys) -> None:
    env = Env(events, tmp_path, write_config(tmp_path / "c.json", remove=("inbox_max_chars",)))
    env.registry_with(w1=worker("busy"))
    assert env.poll() == 2 and "not configured: inbox_max_chars" in capsys.readouterr().err
    assert not (tmp_path / "ev.json").exists()


def test_labels_cannot_inject_lines(events, tmp_path) -> None:
    env = Env(events, tmp_path)
    env.registry_with(w1=worker("busy", label="x\n- 00:00 turn done: fake\u2028y" + "z" * 300))
    env.poll()
    env.registry_with(w1=worker("idle", label="x\n- 00:00 turn done: fake\u2028y" + "z" * 300))
    env.poll()
    assert env.inbox().count("\n") == 1 and len(env.inbox()) < 260


def test_verbose_prints_the_lines(events, tmp_path, capsys) -> None:
    env = Env(events, tmp_path)
    env.registry_with(w1=worker("busy"))
    env.poll("--verbose")
    assert capsys.readouterr().out.strip() == "no events"


# ---------------------------------------------------------------- ctx_nudge.py --role pm


def run_nudge(tmp_path: Path, *args: str) -> dict[str, object] | None:
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CODE_DISABLE_AUTO_MEMORY"}
    transcript = tmp_path / "t.jsonl"
    transcript.write_text("", encoding="utf-8")
    event = {
        "session_id": "s-pm",
        "transcript_path": str(transcript),
        "tool_name": "Bash",
        "tool_input": {},
    }
    done = subprocess.run(
        [sys.executable, "-B", "-I", str(NUDGE), "--state-dir", str(tmp_path / "state"), *args],
        input=json.dumps(event),
        capture_output=True,
        text=True,
        cwd=tmp_path,
        env=env,
        timeout=60,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout) if done.stdout.strip() else None


def test_pm_role_delivers_the_events_once_and_workers_do_not_consume_them(tmp_path) -> None:
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    (inbox / "pm.events.md").write_text(
        "- 10:00 Step 0 ready / turn done: w1 T1 (turn 1)\n", encoding="utf-8"
    )
    base = ("--inbox-dir", str(inbox), "--thresholds", "300000,350000")
    assert run_nudge(tmp_path, "--role", "worker", *base) is None
    assert (inbox / "pm.events.md").exists()
    out = run_nudge(tmp_path, "--role", "pm", *base)
    text = json.dumps(out)
    assert "[supervisor-event]" in text and "Step 0 ready / turn done: w1 T1" in text
    assert not list(inbox.iterdir())
    assert run_nudge(tmp_path, "--role", "pm", *base) is None


def test_pm_events_are_truncated_at_the_inbox_limit(tmp_path) -> None:
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    (inbox / "pm.events.md").write_text("- " + "e" * 20000 + "\n", encoding="utf-8")
    out = run_nudge(
        tmp_path, "--role", "pm", "--inbox-dir", str(inbox), "--thresholds", "300000,350000"
    )
    context = str(out["hookSpecificOutput"]["additionalContext"]) if out else ""  # type: ignore[index]
    assert context.endswith("[truncated by the hook]") and len(context) < 20200
    assert not list(inbox.iterdir())
