"""Unit tests for hooks/session_context.py (SessionStart agreements injection and document budgets)."""

from __future__ import annotations

import importlib.util
import io
import json
from pathlib import Path

import pytest

HOOK = Path(__file__).resolve().parents[1] / "hooks" / "session_context.py"


@pytest.fixture
def hook(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    spec = importlib.util.spec_from_file_location("session_context", HOOK)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    state = tmp_path / ".tmp" / "pm-state"
    state.mkdir(parents=True)
    budgets = tmp_path / "doc_budgets.json"
    budgets.write_text(
        json.dumps(
            {"project": {"CLAUDE.md": 10}, "pm_note": 1000, "memory": {"index": 5, "topic": 50}}
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(module, "ROOT", tmp_path)
    monkeypatch.setattr(module, "STATE", state)
    monkeypatch.setattr(module, "BUDGETS", budgets)
    monkeypatch.delenv(module.WORKER_ENV_FLAG, raising=False)
    (state / "cli-workers.json").write_text(
        json.dumps({"workers": {"w1": {"session_id": "s-worker", "status": "busy"}}}),
        encoding="utf-8",
    )
    (state / "pm-continuation.md").write_text(
        "# PM note\n## USER AGREEMENTS 2026-10-11\n- ask before CI\n## History\n- old detail\n"
        "## NOW\n- worker x busy\n## AUTO SNAPSHOT t\n- git\n",
        encoding="utf-8",
    )
    return module


def run(hook, monkeypatch: pytest.MonkeyPatch, capsys, event: object) -> str:
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(event)))
    assert hook.main() == 0
    out = capsys.readouterr().out
    if not out:
        return ""
    data = json.loads(out)["hookSpecificOutput"]
    assert data["hookEventName"] == "SessionStart"
    return data["additionalContext"]


def test_compact_injects_only_agreements_and_now(hook, monkeypatch, capsys, tmp_path) -> None:
    text = run(
        hook,
        monkeypatch,
        capsys,
        {"session_id": "s-pm", "source": "compact", "transcript_path": str(tmp_path / "t.jsonl")},
    )
    assert "Session start (compact)" in text
    assert "- ask before CI" in text and "- worker x busy" in text
    assert "old detail" not in text and "AUTO SNAPSHOT" not in text


def test_worker_sessions_are_skipped(hook, monkeypatch, capsys) -> None:
    assert run(hook, monkeypatch, capsys, {"session_id": "s-worker", "source": "compact"}) == ""
    monkeypatch.setenv(hook.WORKER_ENV_FLAG, "1")
    assert run(hook, monkeypatch, capsys, {"session_id": "s-pm", "source": "startup"}) == ""


def test_over_budget_documents_are_listed(hook, monkeypatch, capsys, tmp_path) -> None:
    (tmp_path / "CLAUDE.md").write_text("x" * 11, encoding="utf-8")
    memory = tmp_path / "proj" / "memory"
    memory.mkdir(parents=True)
    (memory / "MEMORY.md").write_text("123456", encoding="utf-8")
    (memory / "small.md").write_text("ok", encoding="utf-8")
    text = run(
        hook,
        monkeypatch,
        capsys,
        {
            "session_id": "s-pm",
            "source": "resume",
            "transcript_path": str(tmp_path / "proj" / "t.jsonl"),
        },
    )
    assert "CLAUDE.md 11 > 10" in text and "memory/MEMORY.md 6 > 5" in text
    budget_line = text.split("over their size budget", 1)[1]
    assert "small.md" not in budget_line and "pm-continuation" not in budget_line


def test_long_section_is_cut_and_flagged(hook, monkeypatch, capsys) -> None:
    monkeypatch.setattr(hook, "MAX_INJECT_CHARS", 30)
    text = run(hook, monkeypatch, capsys, {"session_id": "s-pm", "source": "compact"})
    assert "[cut at 30 characters" in text


def test_missing_note_and_bad_input_still_exit_zero(hook, monkeypatch, capsys) -> None:
    (hook.STATE / "pm-continuation.md").unlink()
    text = run(hook, monkeypatch, capsys, {"session_id": "s-pm", "source": "startup"})
    assert "has no agreements or NOW section" in text
    monkeypatch.setattr("sys.stdin", io.StringIO("[1"))
    assert hook.main() == 0
