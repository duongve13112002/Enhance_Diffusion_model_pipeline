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


def inbox_files(inbox: Path) -> list[Path]:
    """Inbox entries except the lock sidecar that the shared-file mutex leaves beside a file."""
    suffix = load(TOOLS / "shared_file.py", "shared_file_suffix").MUTEX_SUFFIX
    return [entry for entry in inbox.iterdir() if not entry.name.endswith(suffix)]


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
    output: str = recall.settled_text([text], max_chars, line, 3)
    return output


def row(out: str, ident: str) -> str:
    return next(line for line in out.split("\n") if f" | {ident} | " in line)


def test_newest_first_with_historical_rows_retained(recall: ModuleType) -> None:
    out = settled(recall)
    assert ids_of(out) == ["9", "8", "7", "6a", "6", "5", "4", "3", "2", "1"]
    assert "historical rows may be superseded" in out


def test_partial_amendment_prose_does_not_annotate_other_rows(recall: ModuleType) -> None:
    out = settled(recall)
    assert "[amended in part" not in row(out, "2")
    assert "Amends 2(1)" in row(out, "4")


def test_non_references_and_forward_references_change_nothing(recall) -> None:
    out = settled(recall)  # "the old habit", the missing row 99 and a later row 9 drop nothing
    assert all(f" | {ident} | " in out for ident in ("5", "7", "9"))


def ids_of(out: str) -> list[str]:
    return [line.split(" | ")[1] for line in out.split("\n") if line.startswith("- ")]


def test_a_number_after_the_verb_that_is_not_a_decision_reference_removes_nothing(recall) -> None:
    text = (
        "| 1 | 2026-01-01 | Keep the gate. | x |\n"
        "| 2 | 2026-01-02 | Keep the cache. | x |\n"
        "| 3 | 2026-01-03 | This replaces 2 flaky tests with a fixture. | x |\n"
        "| 4 | 2026-01-04 | Supersedes 1 old habit; amends 2 sources. | x |\n"
    )
    assert ids_of(settled(recall, text)) == ["4", "3", "2", "1"]


@pytest.mark.parametrize(
    "phrase",
    [
        "Replaces 1.",
        "Supersedes 1, and the cache.",
        "Amends decision 1;",
        "Replaces 1",
        "Replaces 1 (stale).",
        "Amends 1)",  # the real row 131 form: "... (supersedes 125)."
        "Supersedes 1\u2014user words",
        "Replaces 1 \u2013 user words",
        "Replaces 1 - user words",
        'Amends 1" and more',
        "Replaces 1!",
        "Supersedes decision 1]",
        "Amends 1, 2.",
    ],
)
def test_supersession_prose_at_clause_end_keeps_both_rows(recall: ModuleType, phrase: str) -> None:
    text = f"| 1 | 2026-01-01 | Keep the gate. | x |\n| 2 | 2026-01-02 | New gate. {phrase} | x |\n"
    assert ids_of(settled(recall, text)) == ["2", "1"]


def test_the_real_row_131_form_keeps_the_historical_row_searchable(recall: ModuleType) -> None:
    text = (
        "| 125 | 2026-01-01 | WP8 excludes the editor for that batch (superseded by 131). | x |\n"
        "| 131 | 2026-01-02 | Run the edit as a separate resumable phase (supersedes 125). | x |\n"
    )
    assert ids_of(settled(recall, text)) == ["131", "125"]


@pytest.mark.parametrize(
    "phrase",
    [
        "replaces 1.5 seconds",
        "replaces 1,000 rows",
        "replaces 1-minute polling",
        "supersedes 1 old habit",
        "amends 1st draft",
        "amends 1%",
        "replaces 1.5",
    ],
)
def test_a_number_glued_to_a_word_or_digit_is_not_a_reference(recall, phrase) -> None:
    text = f"| 1 | 2026-01-01 | Older rule. | x |\n| 2 | 2026-01-02 | New gate, {phrase} now. | x |"
    assert ids_of(settled(recall, text)) == ["2", "1"]


def test_a_suffixless_reference_never_touches_suffixed_rows(recall) -> None:
    text = (
        "| 188 | 2026-01-01 | Base rule. | x |\n| 188a | 2026-01-02 | Sub rule a. | x |\n"
        "| 188b | 2026-01-03 | Sub rule b. | x |\n| 190 | 2026-01-04 | Amends 188. | x |\n"
    )
    assert ids_of(settled(recall, text)) == ["190", "188b", "188a", "188"]
    only_suffixed = text.replace("| 188 |", "| 187 |")
    assert ids_of(settled(recall, only_suffixed)) == [
        "190",
        "188b",
        "188a",
        "187",
    ]
    named = text + "| 191 | 2026-01-05 | Replaces 188a. | x |\n"
    assert ids_of(settled(recall, named)) == ["191", "190", "188b", "188a", "188"]


@given(
    n=st.integers(min_value=1, max_value=60),
    word=st.from_regex(r"[A-Za-z]{2,12}", fullmatch=True),
    verb=st.sampled_from(["replaces", "supersedes", "amends", "Replaces", "AMENDS"]),
)
def test_a_number_followed_by_a_word_never_removes_that_row(n, word, verb) -> None:
    recall = load(TOOLS / "recall.py", "recall_prop")
    lines = [f"| {k} | 2026-01-01 | Rule {k} text. | x |" for k in range(1, 61)]
    lines.append(f"| 61 | 2026-01-02 | This {verb} {n} {word} in the suite. | x |")
    out = recall.settled_text(["\n".join(lines)], 100000, 90, 3)
    assert f" | {n} | " in out


@given(
    n=st.integers(min_value=1, max_value=60),
    mark=st.sampled_from(
        [")", '"', "\u2014", "\u2013", "-", ".", ",", ";", ":", "]", "!", "?", "'"]
    ),
    verb=st.sampled_from(["replaces", "supersedes", "amends", "Replaces", "AMENDS"]),
    glued_word=st.from_regex(r"[A-Za-z0-9]{1,8}", fullmatch=True),
)
def test_punctuation_in_prose_cannot_remove_a_decision_row(
    n: int, mark: str, verb: str, glued_word: str
) -> None:
    recall = load(TOOLS / "recall.py", "recall_prop2")
    lines = [f"| {k} | 2026-01-01 | Rule {k} text. | x |" for k in range(1, 61)]

    def kept(rule: str) -> bool:
        text = "\n".join([*lines, f"| 61 | 2026-01-02 | {rule} | x |"])
        return f" | {n} | " in recall.settled_text([text], 100000, 90, 3)

    assert kept(f"New rule ({verb} {n}{mark} then words)")
    assert kept(f"New rule {verb} {n} {mark} then words")
    if mark in ".,-":
        assert kept(f"New rule {verb} {n}{mark}{glued_word} tail")  # "1.5", "1,000", "1-minute"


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
    out = module.settled_text([ROWS], max_chars, line, 4)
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
    assert recall.build_settled(root, out, config) == 11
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
    ["settled_max_chars", "settled_line_chars", "settled_keywords_per_row"],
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
    assert "settled=11" in capsys.readouterr().out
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
        (" a. applied: src/a.py | b. applied: src/b.py", "malformed", ()),
        (" a. **applied:** src/a.py", "applied", ("src/a.py",)),
        (" a. **applied: pending**", "pending", ()),
        (" a. applied: `src/a.py`", "applied", ("src/a.py",)),
        (" a. applied: tools/agent-workflow/", "applied", ("tools/agent-workflow/",)),
        *[
            (f" a. applied: {word}", "malformed", ())
            for word in ("none", "todo", "tbd", "yes", "n/a", "done", "TODO", "-", "x", "a, none")
        ],
        *[
            (f" a. applied: {path}", "malformed", ())
            for path in ("../x.py", "src/../../x.py", "/etc/x.py", "C:/x.py", "c:x.py")
        ],
        *[(f" a. applied: {path}", "malformed", ()) for path in ("src\\x.py", "~/x.py", "./", ".")],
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
    assert all(module.path_shaped(item) for item in files)  # never absolute, drive-lettered or `..`


def test_unresolved_files_are_an_error_only_with_a_root(applied, tmp_path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("x", encoding="utf-8")
    text = (
        "| 1 | 2026-01-01 | ok. applied: src/a.py | x |\n"
        "| 2 | 2026-01-01 | gone. applied: src/a.py, src/gone.py | x |\n"
        "| 3 | 2026-01-01 | out. applied: ../outside.txt | x |\n"
    )
    assert [r.state for r in applied.scan(text, 1, tmp_path)] == [
        "applied",
        "unresolved",
        "malformed",
    ]
    assert [r.state for r in applied.scan(text, 1)] == ["applied", "applied", "malformed"]


def test_a_nul_in_a_marker_path_is_unresolved_not_a_crash(applied, tmp_path) -> None:
    text = "| 5 | 2026-01-01 | x applied: a\x00b.py | l |\n"
    assert [r.state for r in applied.scan(text, 1, tmp_path)] == ["unresolved"]
    assert applied.exists_inside(tmp_path, "a\x00b.py") is False
    index = tmp_path / "idx.md"
    index.write_text(text, encoding="utf-8")
    config = write_config(tmp_path / "c.json", applied_from_decision=1)
    done = run_lint(
        "check", "--index", str(index), "--config", str(config), "--root", str(tmp_path)
    )
    assert done.returncode == 1 and "decision 5: unresolved" in done.stdout
    assert "Traceback" not in done.stderr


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
    (tmp_path / "p.py").write_text("x", encoding="utf-8")
    index = tmp_path / "idx.md"
    index.write_text(
        "| 9 | 2026-01-01 | old | x |\n| 10 | 2026-01-01 | a. applied: p.py | x |\n"
        "| 11 | 2026-01-01 | b. applied: pending | x |\n",
        encoding="utf-8",
    )
    root = ("--root", str(tmp_path))
    ok = run_lint("check", "--index", str(index), "--config", str(config), *root)
    assert ok.returncode == 0 and "pending 1 (11); bad 0" in ok.stdout
    elsewhere = ("--root", str(tmp_path / "src"))
    missing = run_lint("check", "--index", str(index), "--config", str(config), *elsewhere)
    assert missing.returncode == 1 and "decision 10: unresolved" in missing.stdout
    index.write_text(
        index.read_text(encoding="utf-8") + "| 12 | 2026-01-01 | c. | x |\n", encoding="utf-8"
    )
    bad = run_lint("check", "--index", str(index), "--config", str(config), *root)
    assert bad.returncode == 1 and "idx.md:4 decision 12: missing" in bad.stdout
    gone = write_config(tmp_path / "g.json", remove=("applied_from_decision",))
    refused = run_lint("check", "--index", str(index), "--config", str(gone), *root)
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
        e=worker("idle", 0),
    )
    env.poll()
    text = env.inbox()
    assert "turn ended with error: a T1 (error rc=3)" in text
    assert (
        text.count("\n") == 1
    )  # restarted session, retired, idle->busy and a new worker without a turn: no events


def test_a_turn_between_two_polls_is_detected_by_the_turns_counter(events, tmp_path) -> None:
    env = Env(events, tmp_path)
    env.registry_with(w1=worker("idle", 2), w2=worker("idle", 4), w3=worker("busy", 1))
    env.poll()  # baseline: idle, idle, busy
    env.registry_with(w1=worker("idle", 3), w2=worker("idle", 4), w3=worker("idle", 2))
    env.poll()  # w1 ran a whole turn unseen; w2 did nothing; w3 busy -> idle
    lines = env.inbox().strip().split("\n")
    assert len(lines) == 2 and "turn done: w1 T1 (turn 3)" in lines[0] and "w3" in lines[1]
    env.registry_with(w1=worker("idle", 3), w2=worker("idle", 4), w3=worker("idle", 2))
    env.poll()
    assert env.inbox().count("\n") == 2  # no repeat


def test_a_new_or_restarted_worker_that_finished_its_first_turn_is_announced(
    events, tmp_path
) -> None:
    env = Env(events, tmp_path)
    env.registry_with(w1=worker("busy", 1))
    env.poll()
    env.registry_with(w1=worker("idle", 1, session="s2"), w2=worker("idle", 1, label="T2"))
    env.poll()
    text = env.inbox()
    assert (
        "Step 0 ready / turn done: w1 T1 (turn 1)" in text
        and "Step 0 ready / turn done: w2 T2" in text
    )


def test_state_written_by_an_older_version_without_turns_still_works(events, tmp_path) -> None:
    env = Env(events, tmp_path)
    (tmp_path / "ev.json").write_text(
        json.dumps({"seen": {"w1": {"status": "busy", "session_id": "s1"}}}), encoding="utf-8"
    )
    env.registry_with(w1=worker("idle", 5))
    env.poll()
    assert "turn done: w1 T1 (turn 5)" in env.inbox()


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


def test_inbox_limit_above_the_hook_maximum_is_refused(events, tmp_path, capsys) -> None:
    env = Env(events, tmp_path, write_config(tmp_path / "c.json", inbox_max_chars=9001))
    env.registry_with(w1=worker("busy"))
    assert env.poll() == 2 and "inbox_max_chars" in capsys.readouterr().err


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
    assert not inbox_files(inbox)
    assert run_nudge(tmp_path, "--role", "pm", *base) is None


def test_pm_event_budget_stays_within_the_hook_transport(tmp_path: Path) -> None:
    config = load(TOOLS / "memory_hooks_config.py", "memory_hooks_config_cap")
    path = write_config(tmp_path / "config.json", pm_events_max_chars=10000)
    assert config.load(path).int_("pm_events_max_chars") == config.HOOK_CONTEXT_MAX_CHARS
    path = write_config(path, pm_events_max_chars=10001)
    with pytest.raises(config.NotConfigured, match="pm_events_max_chars"):
        config.load(path).int_("pm_events_max_chars")


def test_pm_events_are_truncated_at_the_inbox_limit(tmp_path) -> None:
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    (inbox / "pm.events.md").write_text("- " + "e" * 20000 + "\n", encoding="utf-8")
    out = run_nudge(
        tmp_path, "--role", "pm", "--inbox-dir", str(inbox), "--thresholds", "300000,350000"
    )
    hook_output = out["hookSpecificOutput"] if out else {}  # type: ignore[index]
    context = str(hook_output.get("additionalContext", "")) if out else ""
    assert context.endswith("[truncated by the hook]") and len(context) < 9200
    assert not inbox_files(inbox)


def test_producer_and_receiver_use_independent_configured_budgets(
    events: ModuleType,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    nudge = load(NUDGE, "ctx_nudge_budget")
    config_module = load(TOOLS / "memory_hooks_config.py", "memory_hooks_budget")
    path = write_config(tmp_path / "config.json", inbox_max_chars=135, pm_events_max_chars=140)
    monkeypatch.setattr(nudge, "settings", lambda: config_module.load(path))
    env = Env(events, tmp_path, path)
    env.registry_with(**{f"worker{i}": worker("busy") for i in range(6)})
    assert env.poll() == 0
    env.registry_with(**{f"worker{i}": worker("idle", 2) for i in range(6)})
    assert env.poll() == 0
    queued = env.inbox()
    assert len(queued) <= 135 and "earlier event(s) dropped" in queued
    assert "worker5" in queued
    inbox = tmp_path / "inbox"
    monkeypatch.delenv(nudge.WORKER_ENV_FLAG, raising=False)
    monkeypatch.setattr(nudge, "read_event", lambda: '{"session_id":"pm"}')
    monkeypatch.setattr(
        sys,
        "argv",
        ["ctx_nudge", "--role", "pm", "--state-dir", str(tmp_path), "--inbox-dir", str(inbox)],
    )
    assert nudge.main() == 0
    reply = json.loads(capsys.readouterr().out)["hookSpecificOutput"]["additionalContext"]
    assert queued.strip() in reply
    (inbox / nudge.PM_EVENTS_NAME).write_text("x" * 150, encoding="utf-8")
    assert nudge.main() == 0
    reply = json.loads(capsys.readouterr().out)["hookSpecificOutput"]["additionalContext"]
    assert "x" * 140 in reply and "x" * 141 not in reply
    write_config(path, inbox_max_chars=141, pm_events_max_chars=140)
    assert env.poll() == 2
