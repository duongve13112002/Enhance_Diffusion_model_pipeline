"""Structured brief parser and launcher integration; no live workers."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_c7_contract import contract

TOOLS = Path(__file__).resolve().parents[1]
REPO = TOOLS.parents[1]
FOOTER = (REPO / "tasks/AGENT_BRIEF_FOOTER.md").read_text(encoding="utf-8")


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


bl = load(TOOLS / "brief_lint.py", "brief_lint_contract")


def brief(kind="docs", body=""):
    text = contract(Kind=kind, **{"Test sets": "none"}).split("# Agent brief footer")[0]
    return text + body + "\n" + FOOTER


def rules(text, full=True, task=None):
    return {f.rule for f in bl.lint_message(text, full=full, footer=FOOTER, task_file_text=task)}


@pytest.mark.parametrize("kind", bl.KINDS)
def test_kind_contract(kind):
    text = brief(kind)
    if kind in bl.SETS_KINDS:
        text = text.replace("Test sets: none", "Test sets: " + ",".join(sorted(bl.TEST_SET_IDS)))
    if kind == "feature":
        text = "R-IDs: R-261\n" + text
    if kind == "run":
        text = text.replace(
            "Run preconditions: none", "Run preconditions: " + ",".join(sorted(bl.RUN_IDS))
        )
    assert rules(text) == set()


@pytest.mark.parametrize(
    "tag",
    [
        "[NEW TASK X]",
        "[new task x]",
        "\uff3b\uff2e\uff25\uff37 \uff34\uff21\uff33\uff2b x\uff3d",
        "\ufeff[NEW TASK x]",
        "> [NEW TASK x]",
    ],
)
def test_protocol_task_markers_are_not_hidden(tag):
    assert bl.is_brief_message(tag)


@pytest.mark.parametrize("tag", ["[QA FEEDBACK]", "[EVALUATE]", "[RETEST]"])
def test_feedback_is_partial_but_policy_is_still_required(tag):
    assert not bl.is_brief_message(tag)
    assert rules(tag, full=False) == {"git", "environment"}
    assert not rules(
        tag + '\nGit: forbidden\nEnvironment: {"ANTHROPIC_BASE_URL":"unset"}', full=False
    )


@given(st.text(max_size=400), st.booleans())
def test_lint_never_raises(text, full):
    assert all(f.line >= 1 for f in bl.lint_message(text, full=full, footer=FOOTER))


def test_slices_are_exact_identifiers():
    task = "| Slice | Scope |\n|---|---|\n| E2a | one |\n| `E2f` | two |\n"
    assert rules(brief(body="E2a E2f"), task=task) == set()
    assert rules(brief(body="E2ax E2f"), task=task) == {"slices"}


def test_approach_waiver_is_typed_and_code_only():
    waiver = json.dumps(
        {"mode": "waived", "reason": "small correction", "read_file": "brief_lint.py"}
    )
    text = contract(**{"Approach note": waiver}).replace("# Agent brief footer\ncanonical", FOOTER)
    assert rules(text) == set()
    assert "approach-note" in rules(text.replace("Kind: code", "Kind: feature"))


def test_same_approach_task_path_refused():
    text = contract(**{"Approach note": "tasks/a/../T.md", "Task file": "tasks/T.md"}).replace(
        "# Agent brief footer\ncanonical", FOOTER
    )
    assert "approach-note" in rules(text)


@pytest.fixture
def cw(tmp_path, monkeypatch):
    module = load(TOOLS / "cli_worker.py", "worker_lint_contract")
    monkeypatch.setattr(module, "ROOT", tmp_path)
    (tmp_path / "tasks").mkdir()
    (tmp_path / "tasks/AGENT_BRIEF_FOOTER.md").write_text(FOOTER, encoding="utf-8")
    return module


def test_launcher_refuses_bad_brief_before_launch(cw):
    with pytest.raises(SystemExit, match="brief lint refused"):
        cw.lint_gate("start", "worker", "bad", None)
    cw.lint_gate("start", "worker", brief(), None)


def test_waiver_is_explicit_and_logged(cw, tmp_path):
    cw.lint_gate("start", "worker", "bad", "owned approval double")
    path = tmp_path / ".tmp/pm-state/lint-waivers.jsonl"
    assert json.loads(path.read_text(encoding="utf-8"))["reason"] == "owned approval double"


def test_crashing_linter_refuses(cw, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("owned linter failure double")

    monkeypatch.setattr(cw.importlib.util, "spec_from_file_location", broken)
    with pytest.raises(SystemExit, match="validation unavailable"):
        cw.lint_gate("start", "worker", brief(), None)


def test_task_file_outside_or_missing_refused(tmp_path):
    assert bl.read_task_file(tmp_path, "../outside.md")[1]
    assert bl.read_task_file(tmp_path, "missing.md")[1]


def test_main_reads_bom_and_reports_missing_fields(tmp_path, capsys):
    path = tmp_path / "brief.md"
    path.write_text(brief(), encoding="utf-8-sig")
    footer = REPO / "tasks/AGENT_BRIEF_FOOTER.md"
    assert bl.main(["--brief", "--footer", str(footer), str(path)]) == 0
    path.write_text("Kind: docs", encoding="utf-8")
    assert bl.main(["--brief", "--footer", str(footer), str(path)]) == 1
    assert "[git]" in capsys.readouterr().out
