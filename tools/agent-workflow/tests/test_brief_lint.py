"""Structured brief parser and launcher integration; no live workers."""

from __future__ import annotations

import importlib.util
import json
import string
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


@pytest.mark.parametrize("kind", [kind for kind in bl.KINDS if kind != bl.SHORT_KIND])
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


def short(**overrides):
    fields = {
        "Kind": "short",
        "Goal": "Correct the index",
        "Finish line": "the link check passes",
        "Scope": "docs/README.md",
        **overrides,
    }
    lines = [f"{key}: {value}" for key, value in fields.items() if value is not None]
    return "\n".join(lines) + "\n" + FOOTER


@pytest.mark.parametrize(
    "scope",
    [
        "docs/README.md",
        "docs/",
        "tasks/STATUS.md, tests/unit/test_x.py",
        "tools/agent-workflow",
        "AGENTS.md",
    ],
)
def test_the_short_form_needs_only_its_four_lines_and_the_footer(scope):
    assert rules(short(Scope=scope)) == set()


@pytest.mark.parametrize(
    "scope",
    [
        "src/image_correction/config.py",
        "configs/dev.yaml",
        "prompts/README.md",
        "contracts/README.md",
        "scripts/run.py",
        "requirements.txt",
        ".",
        "docs/../src/image_correction",
        "docs/ ../src",
        "docs\\..\\src",
        "/docs/README.md",
        "C:docs/README.md",
        "docsrc/config.py",
        "Docs/README.md",
        "docs/README.md,",
        "docs/README.md, src/image_correction/config.py",
        "requirements.txt and README.md",
        "docs/\uff0e\uff0e/src/config.py",
        "docs/.\u200b./src/config.py",
        "docs/%2e%2e/src/config.py",
    ],
)
def test_the_short_form_refuses_a_runtime_or_unclear_scope(scope):
    assert rules(short(Scope=scope)) == {"scope"}


@pytest.mark.parametrize("field", bl.SHORT_FIELDS)
def test_the_short_form_refuses_a_missing_empty_or_repeated_line(field):
    rule = field.lower().replace(" ", "-")
    assert rules(short(**{field: None})) == {rule}
    assert rules(short(**{field: " "})) == {rule}
    assert rules(f"{field}: docs/other.md\n" + short()) == {rule}


def test_the_short_form_keeps_the_footer_and_any_policy_line_it_carries():
    assert rules(short().replace(FOOTER, "")) == {"footer"}
    assert rules(short(Git="allowed")) == {"git"}
    assert rules(short(Environment="{}")) == {"environment"}
    # Only a full brief message is linted in full; a follow-up still states both lines.
    assert rules(short(), full=False) == {"git", "environment"}


def test_short_form_lines_stay_prose_in_every_other_brief():
    assert rules(brief(body="Goal: one\nGoal: two\nScope: src/")) == set()
    assert not bl.is_brief_message("[QA FEEDBACK]\nScope: src/")


def test_the_short_form_never_replaces_the_full_form_of_a_code_brief():
    text = short(Kind="code")
    assert {"git", "environment", "change", "test-sets", "approach-note"} <= rules(text)


ALLOWED_PATHS = ("docs/README.md", "docs/", "tests/unit/test_x.py", "AGENTS.md", "docs/*.md")
PATH_CHARACTERS = set(string.ascii_letters + string.digits + "_.*/-")
RUNTIME_PATHS = ("src/image_correction/config.py", "configs/dev.yaml", "requirements.txt")


@pytest.mark.parametrize("runtime", RUNTIME_PATHS)
@pytest.mark.parametrize(
    "separator",
    [
        " and ",
        " ",
        "; ",
        " + ",
        " | ",
        ", tasks/ and ",
        "\r",
        "\u2028",
        "\uff0c",
        "\u3001",
        " (also ",
        ":",
    ],
)
def test_a_runtime_path_behind_any_separator_is_refused(separator, runtime):
    assert "scope" in rules(short(Scope=f"docs/README.md{separator}{runtime}"))
    assert "scope" in rules(short(Scope=f"{runtime}{separator}docs/README.md"))


@given(
    st.sampled_from(ALLOWED_PATHS),
    st.text(max_size=6).filter(lambda text: not set(text) <= PATH_CHARACTERS),
    st.sampled_from(RUNTIME_PATHS),
)
def test_a_short_scope_holds_plain_allowed_paths_only(allowed, separator, runtime):
    assert bl._short_scope_path(allowed)
    assert not bl._short_scope_path(allowed + separator + runtime)
    assert not bl._short_scope_path(runtime + separator + allowed)


@given(st.sampled_from(ALLOWED_PATHS), st.text(alphabet="./*-_aB9", max_size=12))
def test_an_accepted_short_scope_never_leaves_the_non_runtime_areas(allowed, tail):
    path = allowed + tail
    if bl._short_scope_path(path):
        inside = any(path == a or path.startswith(a + "/") for a in bl.SHORT_SCOPE_AREAS)
        assert inside or ("/" not in path.removesuffix("/") and path.endswith(".md"))
        assert not {"", ".", ".."} & set(path.removesuffix("/").split("/"))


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
