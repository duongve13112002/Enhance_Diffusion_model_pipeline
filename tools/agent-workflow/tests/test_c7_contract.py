"""C7 regression contracts. All process, provider and filesystem-authority effects are doubles."""

from __future__ import annotations

import argparse
import importlib.util
import io
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier, Event
from typing import Any

import guard_config as gc
import pytest
from hypothesis import given
from hypothesis import strategies as st

TOOLS = Path(__file__).resolve().parents[1]


def load(name: str, relative: str) -> Any:
    root = Path(os.environ.get("C7_TARGET_DIR", str(TOOLS)))
    spec = importlib.util.spec_from_file_location(name, root / relative)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def contract(**overrides: str) -> str:
    fields = {
        "Kind": "code",
        "Git": "forbidden",
        "Change": "other",
        "Environment": '{"ANTHROPIC_BASE_URL":"unset"}',
        "Test sets": "config_profiles,test_config_key_effect,test_evidence_hash_scopes,test_json_depth,digest_pins,changed_module_importers",
        "Run preconditions": "none",
        "Approach note": "docs/note/reviewed-approach.md",
    }
    fields.update(overrides)
    return (
        "\n".join(f"{key}: {value}" for key, value in fields.items())
        + "\n# Agent brief footer\ncanonical"
    )


def lint(text: str) -> list[Any]:
    findings: list[Any] = load("c7_brief", "brief_lint.py").lint_message(
        text, full=True, footer="# Agent brief footer\ncanonical"
    )
    return findings


def test_structured_brief_accepts_opaque_prose():
    text = contract().replace(
        "# Agent brief footer",
        "commit all branches; never no unset empty smoke fix\n# Agent brief footer",
    )
    assert lint(text) == []


@pytest.mark.parametrize(
    "field", ["Git", "Change", "Environment", "Test sets", "Run preconditions", "Kind"]
)
def test_missing_or_duplicate_brief_field_refuses(field):
    text = contract()
    line = next(line for line in text.splitlines() if line.startswith(field + ":"))
    assert lint(text.replace(line + "\n", ""))
    assert lint(text.replace(line, line + "\n" + line))


@given(st.text(alphabet=st.characters(blacklist_characters="\r\n")))
def test_title_does_not_decide_fix_policy(title):
    assert lint("[NEW TASK " + title + "]\n" + contract()) == []


@pytest.mark.parametrize("change,expected", [("fix", True), ("other", False), ("fixes", True)])
def test_change_contract_controls_cause_requirement(change, expected):
    assert bool(lint(contract(Change=change))) is expected


def test_environment_duplicate_json_key_refuses():
    assert lint(contract(Environment='{"ANTHROPIC_BASE_URL":"bad","ANTHROPIC_BASE_URL":"unset"}'))


@pytest.mark.parametrize("backend", ["claude", "codex", "agy"])
def test_admission_cap_counts_every_family_and_override(monkeypatch, backend):
    cw = load("c7_worker", "cli_worker.py")
    monkeypatch.setattr(
        cw,
        "entry_process_state",
        lambda entry, role: (1, cw.ALIVE if role == "launcher" else cw.NO_PID),
    )
    data = {"one": {"backend": backend, "status": "busy"}}
    with pytest.raises(SystemExit, match="capacity"):
        cw.require_admission(data, 1)
    cw.require_admission(data, 2)


@pytest.mark.parametrize("state", ["unknown", "no_pid"])
def test_unknown_identity_never_grants_capacity(monkeypatch, state):
    cw = load("c7_worker", "cli_worker.py")
    selected = cw.UNKNOWN if state == "unknown" else cw.NO_PID
    monkeypatch.setattr(cw, "entry_process_state", lambda entry, role: (None, selected))
    with pytest.raises(SystemExit, match="identity unknown"):
        cw.require_admission({"worker": {"backend": "agy", "status": "busy"}}, 5)


@pytest.mark.parametrize("cap", [None, True, 0, -1, "5"])
def test_admission_invalid_cap_refuses(cap):
    cw = load("c7_worker", "cli_worker.py")
    with pytest.raises(SystemExit):
        cw.require_admission({}, cap)


@pytest.mark.parametrize(
    "field,value",
    [
        ("loop_warning", 2),
        ("timeout_minutes", 7),
        ("wait_idle_minutes", 7),
        ("advisor", "configured-advisor"),
    ],
)
def test_worker_required_setting_override_and_refusal(tmp_path, field, value):
    cw = load("c7_worker", "cli_worker.py")
    data = json.loads((TOOLS / "worker_profiles.json").read_text(encoding="utf-8"))
    entry = data["helper"]
    entry[field] = value
    path = tmp_path / "profiles.json"
    path.write_text(json.dumps({"chosen": entry}), encoding="utf-8")
    assert cw.resolve_profile("chosen", path)[field] == value
    del entry[field]
    path.write_text(json.dumps({"chosen": entry}), encoding="utf-8")
    with pytest.raises(SystemExit, match=field):
        cw.resolve_profile("chosen", path)


def test_hook_deadline_override_reaches_generated_hook(monkeypatch):
    cw = load("c7_worker", "cli_worker.py")
    monkeypatch.setattr(
        cw, "guard_config", lambda: {"worker_runtime": {"hook_timeout_seconds": 19}}
    )
    assert cw._hook("python", "tool_guard.py")["timeout"] == 19


@pytest.mark.parametrize("field", ["project_busy_cap", "hook_timeout_seconds", "claude_projects"])
def test_worker_runtime_required_setting_refuses_missing(field):
    cfg = json.loads((TOOLS / "guard_config.json").read_text(encoding="utf-8"))
    del cfg["worker_runtime"][field]
    with pytest.raises(gc.ConfigError, match=field):
        gc.validate(cfg)


@pytest.mark.parametrize(
    "field",
    [
        "standing_rules_chars",
        "worker_inbox_max_chars",
        "pm_events_max_chars",
        "pm_compaction_near",
        "worker_loop_window",
        "pm_loop_window",
        "recall_chunk_chars",
        "recall_limit",
        "recall_excerpt_chars",
    ],
)
def test_memory_budget_override_and_missing_invalid_refusal(tmp_path, field):
    memory = load("c7_memory", "memory_hooks_config.py")
    cfg = json.loads((TOOLS / "memory_hooks.json").read_text(encoding="utf-8"))
    cfg[field] = 37
    path = tmp_path / "memory.json"
    path.write_text(json.dumps(cfg), encoding="utf-8")
    assert memory.load(path).int_(field) == 37
    for value in (None, True, -1):
        cfg[field] = value
        path.write_text(json.dumps(cfg), encoding="utf-8")
        with pytest.raises(memory.NotConfigured):
            memory.load(path).int_(field)
    del cfg[field]
    path.write_text(json.dumps(cfg), encoding="utf-8")
    with pytest.raises(memory.NotConfigured):
        memory.load(path).int_(field)


def test_question_config_failure_blocks(monkeypatch, capsys):
    qg = load("c7_question", "hooks/question_guard.py")
    monkeypatch.setattr(
        qg,
        "read_event",
        lambda: json.dumps({"tool_name": "ArtifactData", "tool_input": {"action": "set"}}),
    )
    monkeypatch.setattr(
        qg.gc, "load", lambda: (_ for _ in ()).throw(ValueError("owned broken-config double"))
    )
    assert qg.main() == 2
    assert "validation unavailable" in capsys.readouterr().err


def test_exact_nfc_quotation_binding_and_typed_ids(tmp_path):
    qg = load("c7_question", "hooks/question_guard.py")
    cfg = json.loads((TOOLS / "guard_config.json").read_text(encoding="utf-8"))["question_guard"]
    cfg.update(
        answered_dir="answered",
        user_evidence_file="authority.json",
        decision_files=["decisions.md"],
        rules_file="rules.md",
    )
    (tmp_path / "answered").mkdir()
    (tmp_path / "answered/old.json").write_text(
        json.dumps({"status": "answered", "options": ["a sufficiently long option"]}),
        encoding="utf-8",
    )
    (tmp_path / "authority.json").write_text(
        json.dumps([{"id": "user-1", "quote": "Café reopened", "reopens": ["old"]}]),
        encoding="utf-8",
    )
    (tmp_path / "decisions.md").write_text("| 631 | exact NFC |", encoding="utf-8")
    (tmp_path / "rules.md").write_text("S03 | structured |", encoding="utf-8")
    data = {
        "options": ["a sufficiently long option"],
        "verified": ["observation"],
        "checked_against": {"decisions": ["631"], "rules": ["S03"]},
        "reopens": [
            {"question_id": "old", "evidence_id": "user-1", "quote": "Cafe\u0301 reopened"}
        ],
    }
    assert qg.checked_against_problem("new", data, cfg, tmp_path) is None
    assert qg.repeat_problem("new", data, cfg, tmp_path) is None
    data["reopens"][0]["quote"] = "CAFÉ reopened"
    assert qg.repeat_problem("new", data, cfg, tmp_path)
    data["checked_against"] = "decision 631 and S03"
    assert qg.checked_against_problem("new", data, cfg, tmp_path)


def test_home_missing_and_outside_refuse(tmp_path):
    cb = load("c7_codex", "codex_backend.py")
    for configured in (None, str(tmp_path.parent / "outside")):
        with pytest.raises(SystemExit):
            cb.effective_home(configured, tmp_path)
    assert cb.effective_home("owned", tmp_path) == tmp_path / "owned"


def test_recall_prose_never_supersedes_decisions():
    recall = load("c7_recall", "recall.py")
    text = recall.settled_text(
        ["| 1 | 2026-01-01 | keep this |\n| 2 | 2026-01-02 | replaces decision 1 |"], 4000, 200, 3
    )
    assert "| 1 |" in text and "| 2 |" in text


def test_negative_loop_is_refused_before_entry(monkeypatch, tmp_path):
    cw = load("c7_worker", "cli_worker.py")
    args = argparse.Namespace(loop_warning=-1, timeout_minutes=1, advisor="off")
    with pytest.raises(SystemExit, match="loop_warning"):
        # The loop check comes first; `cli` and `binary` (c60d7743) are the start gate's records, unused before it.
        cw.claude_entry(args, tmp_path, None, {}, {})


@pytest.mark.parametrize("payload", ["[]", "{", '{"one": {}, "one": {}}'])
def test_invalid_registry_is_never_an_empty_registry(monkeypatch, tmp_path, payload):
    cw = load("c7_worker", "cli_worker.py")
    target = tmp_path / "registry.json"
    target.write_text(payload, encoding="utf-8")
    monkeypatch.setattr(cw, "REGISTRY", target)
    with pytest.raises(SystemExit, match="invalid worker registry"):
        cw.load()


def test_malformed_pid_refuses_admission() -> None:
    cw = load("c7_worker", "cli_worker.py")
    row = {"backend": "codex", "status": "idle", "worker_pid": "missing"}
    with pytest.raises(SystemExit, match="identity unknown"):
        cw.require_admission({"owned": row}, 5)


@pytest.mark.parametrize("backend", ["claude", "codex", "agy"])
def test_review_unverified_tree_reserves_one_slot_without_global_wedge(
    backend: str, capsys: pytest.CaptureFixture[str]
) -> None:
    cw = load("c7_worker", "cli_worker.py")
    row = {"backend": backend, "status": "error incomplete", "tree_unverified": True}
    cw.require_admission({"owned": row}, 2)
    assert "owned" in capsys.readouterr().err
    with pytest.raises(SystemExit, match="capacity"):
        cw.require_admission({"owned": row}, 1)


@pytest.mark.parametrize("command", ["start", "send", "retire"])
def test_review_quarantined_target_cannot_be_reused_or_retired(
    command: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    cw = load("c7_worker", "cli_worker.py")
    row = {"backend": "claude", "status": "retired", "tree_unverified": True}
    monkeypatch.setattr(cw, "load", lambda: {"owned": row})
    args = argparse.Namespace(cmd=command, name="owned")
    if command == "start":
        message = tmp_path / "message.md"
        message.write_text("fixture", encoding="utf-8")
        args.message_file = str(message)
        args.lint_waive = None
        args.cwd = str(tmp_path)
        monkeypatch.setattr(cw, "LOCK", tmp_path / "worker.lock")
        monkeypatch.setattr(cw, "lint_gate", lambda *args: None)
        monkeypatch.setattr(cw, "turn_usage_settings", lambda *args: {})
        monkeypatch.setattr(cw, "guard_config", lambda: {"worker_runtime": {"project_busy_cap": 2}})
    with pytest.raises(SystemExit, match="owned tree exit unverified"):
        cw.leased_worker_command(argparse.ArgumentParser(), args, None, None)
    assert row["tree_unverified"] is True


def test_contention_admits_at_most_one_across_backends(monkeypatch, tmp_path):
    cw = load("c7_worker", "cli_worker.py")
    monkeypatch.setattr(cw, "LOCK", tmp_path / "registry.lock")
    monkeypatch.setattr(cw, "REGISTRY", tmp_path / "registry.json")
    barrier = Barrier(2, timeout=8)
    reserved = Event()
    pid = os.getpid()
    created = cw.process_start(pid)
    assert created is not None

    def reserve(backend):
        barrier.wait()
        try:
            with cw.RegistryLock():
                data = cw.load()
                cw.require_admission(data, 1)
                assert not reserved.is_set()
                data[backend] = {
                    "backend": backend,
                    "status": "busy",
                    "launcher_pid": pid,
                    "launcher_created": created,
                }
                cw.save(data)
                reserved.set()
        except SystemExit as exc:
            assert "capacity reached" in str(exc)
            return False
        return True

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(reserve, ("claude", "agy"))) == [False, True]
    assert len(cw.load()) == 1


def test_nudge_refuses_invalid_budget_before_claiming_pending_message(
    monkeypatch, tmp_path, capsys
):
    nudge = load("c7_nudge", "hooks/ctx_nudge.py")
    memory = load("c7_memory", "memory_hooks_config.py")
    raw = json.loads((TOOLS / "memory_hooks.json").read_text(encoding="utf-8"))
    raw["worker_inbox_max_chars"] = -1
    cfg = tmp_path / "memory.json"
    cfg.write_text(json.dumps(raw), encoding="utf-8")
    (tmp_path / "s.md").write_text("PM message", encoding="utf-8")
    monkeypatch.setattr(nudge, "settings", lambda: memory.load(cfg))
    monkeypatch.setattr(nudge, "read_event", lambda: '{"session_id":"s","tool_name":"Read"}')
    monkeypatch.setattr(nudge.sys, "argv", ["ctx_nudge", "--inbox-dir", str(tmp_path)])
    assert nudge.main() == 0
    reply = json.loads(capsys.readouterr().out)
    assert "worker_inbox_max_chars" in reply["hookSpecificOutput"]["additionalContext"]
    assert (tmp_path / "s.md").read_text(encoding="utf-8") == "PM message"


@pytest.mark.parametrize("kind", ["worker", "pm"])
def test_context_budget_override_reaches_delivered_text(kind, tmp_path):
    nudge = load("c7_nudge", "hooks/ctx_nudge.py")
    file_name = "s.md" if kind == "worker" else nudge.PM_EVENTS_NAME
    (tmp_path / file_name).write_text("123456789", encoding="utf-8")
    lines = (
        nudge.inbox_lines(tmp_path, "s", 3)
        if kind == "worker"
        else nudge.pm_event_lines(tmp_path, 3)
    )
    assert lines[0].endswith("123 [truncated by the hook]")
    assert not (tmp_path / file_name).exists()


@pytest.mark.parametrize("footer", ["", "   \n\t"])
def test_review_empty_canonical_footer_cannot_pass(footer: str) -> None:
    brief = load("c7_brief", "brief_lint.py")
    body = contract().split(brief.FOOTER_HEADING)[0]
    assert "footer" in {f.rule for f in brief.lint_message(body, full=True, footer=footer)}


def test_review_slice_id_in_footer_does_not_cover_task_slice() -> None:
    brief = load("c7_brief", "brief_lint.py")
    footer = "# Agent brief footer\ncanonical slice-A1"
    body = contract().split(brief.FOOTER_HEADING)[0]
    task = "| Slice | Work |\n|---|---|\n| slice-A1 | check |\n"
    findings = brief.lint_message(body + footer, full=True, footer=footer, task_file_text=task)
    assert any("slice-A1" in finding.message for finding in findings)


def test_review_settled_keywords_are_individual_unicode_words() -> None:
    recall = load("c7_recall", "recall.py")
    out = recall.settled_text(["| 1 | 2026-01-01 | Words, café! alpha_beta |"], 4000, 200, 4)
    assert "- words, café, alpha, beta | 1 |" in out


def test_review_settled_index_explicitly_labels_historical_rows() -> None:
    recall = load("c7_recall", "recall.py")
    out = recall.settled_text(
        ["| 1 | 2026-01-01 | Old rule |\n| 2 | 2026-01-02 | Replaces 1 |"], 4000, 200, 4
    )
    assert "| 1 |" in out and "| 2 |" in out
    assert "may be superseded" in out


@pytest.mark.parametrize(
    "field",
    ["total_inject_chars", "pm_events_max_chars", "worker_inbox_max_chars", "standing_rules_chars"],
)
def test_review_hook_budget_cannot_exceed_transport(field: str, tmp_path: Path) -> None:
    memory = load("c7_memory", "memory_hooks_config.py")
    raw = json.loads((TOOLS / "memory_hooks.json").read_text(encoding="utf-8"))
    path = tmp_path / "settings.json"
    raw[field] = 10000
    path.write_text(json.dumps(raw), encoding="utf-8")
    assert memory.load(path).int_(field) == 10000
    raw[field] = 10001
    path.write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(memory.NotConfigured, match=field):
        memory.load(path).int_(field)


@pytest.mark.parametrize(
    "mode,collection,action,expected",
    [
        ("block", "board", "delete", 0),
        ("warn", "questions", "query", 0),
        ("block", "questions", "query", 2),
        ("warn", "questions", "batch", 0),
        ("block", "board", "batch", 0),
    ],
)
def test_review_artifact_action_scope_and_mode(
    mode: str,
    collection: str,
    action: str,
    expected: int,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    qg = load("c7_question", "hooks/question_guard.py")
    cfg = gc.load()["question_guard"]
    cfg.update(mode=mode, collection="questions")
    monkeypatch.setattr(qg.gc, "load", lambda: {"question_guard": cfg})
    tool_input: dict[str, Any] = {"collection": collection, "action": action}
    if action == "batch":
        tool_input["writes"] = [{"op": "delete"}]
    monkeypatch.setattr(
        qg,
        "read_event",
        lambda: json.dumps({"tool_name": "ArtifactData", "tool_input": tool_input}),
    )
    assert qg.main() == expected
    output = capsys.readouterr()
    if mode == "warn" and collection == "questions":
        assert "ArtifactData" in json.loads(output.out)["hookSpecificOutput"]["additionalContext"]
    elif collection == "board":
        assert not output.out and not output.err


def test_review_committed_patterns_bind_full_rule_and_decision_ids(tmp_path: Path) -> None:
    qg = load("c7_question", "hooks/question_guard.py")
    cfg = gc.load()["question_guard"]
    cfg.update(decision_files=["decisions.md"], rules_file="rules.md")
    (tmp_path / "decisions.md").write_text("| 201a | decision |", encoding="utf-8")
    (tmp_path / "rules.md").write_text("S03 | rule |", encoding="utf-8")
    refs = {cfg["checked_against_field"]: {"decisions": ["201a"], "rules": ["S03"]}}
    assert qg.checked_against_problem("question", refs, cfg, tmp_path) is None


def test_review_batch_explicit_target_overrides_inherited_collection() -> None:
    qg = load("c7_question", "hooks/question_guard.py")
    event = {
        "action": "batch",
        "collection": "board",
        "writes": [
            {"op": "delete", "doc_id": "outside"},
            {"op": "delete", "collection": "questions", "doc_id": "unknown"},
            {"op": "set", "collection": "questions", "doc_id": "known"},
        ],
    }
    writes, problems = qg.writes_of(event, "questions")
    assert [write["doc_id"] for write in writes] == ["known"]
    assert len(problems) == 1 and "ArtifactData batch" in problems[0]


def test_review_metrics_skips_nonclaude_and_reports_bad_rows(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    metrics = load("c7_metrics", "workflow_metrics.py")
    registry = tmp_path / "workers.json"
    rows = {
        "agy": {"backend": "agy", "status": "idle", "hooks": {"task_file": None}},
        "codex": {"backend": "codex", "status": "idle", "hooks": {}},
        "broken": {"backend": "claude", "status": "idle", "hooks": {}},
        "undated": {"backend": "claude", "status": "idle", "created": "unparseable"},
        "claude": {
            "backend": "claude",
            "status": "idle",
            "hooks": {"ctx_nudge": "off", "loop_window": 0},
        },
    }
    registry.write_text(json.dumps(rows), encoding="utf-8")
    jobs = tmp_path / "jobs"
    for name in rows:
        (jobs / name).mkdir(parents=True)
        (jobs / name / "001.jsonl").write_text("{}\n", encoding="utf-8")
    monkeypatch.setattr(metrics, "JOBS", jobs)
    monkeypatch.setattr(metrics, "REGISTRY", registry)
    monkeypatch.setattr(
        sys, "argv", ["workflow_metrics", "--read-weight", "0.1", "--write-weight", "2.0", "--json"]
    )
    assert metrics.main() == 0
    output = capsys.readouterr()
    assert "broken" in output.err and "undated" in output.err
    assert [row["worker"] for row in json.loads(output.out)["Selected"]["workers"]] == ["claude"]


def test_review_supervisor_recovery_text_names_current_flag() -> None:
    text = (TOOLS / "pm-supervisor.ps1").read_text(encoding="utf-8")
    assert "--pid-checked" not in text
    assert "retire --force" in text


def test_review_claude_help_and_guide_use_profile_semantics(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    cw = load("c7_worker", "cli_worker.py")
    monkeypatch.setattr(sys, "argv", ["cli_worker", "start", "--help"])
    with pytest.raises(SystemExit) as exc:
        cw.main()
    assert exc.value.code == 0
    help_text = capsys.readouterr().out
    assert "default None" not in help_text and "default off" not in help_text
    guide = (TOOLS / "CLAUDE_CLI_SUBAGENTS.md").read_text(encoding="utf-8")
    assert "else 170K" not in guide


def test_review_question_evidence_documents_its_trust_boundary() -> None:
    readme = (TOOLS / "README.md").read_text(encoding="utf-8")
    assert "does not authenticate the original user message" in readme


@pytest.mark.parametrize("hook_file", ["process_guard", "tool_guard"])
def test_review_enforcement_hooks_refuse_invalid_event(
    hook_file: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    module = load("c7_guard", f"hooks/{hook_file}.py")
    monkeypatch.setattr(sys, "stdin", io.StringIO("{malformed"))
    assert module.main() == 2
    assert "BLOCKED" in capsys.readouterr().err


@pytest.mark.parametrize("field", ["advisor", "model"])
def test_review_claude_option_like_ids_are_refused(
    field: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cw = load("c7_worker", "cli_worker.py")
    profile = json.loads((TOOLS / "worker_profiles.json").read_text(encoding="utf-8"))["helper"]
    profile[field] = "--synthetic-flag"
    path = tmp_path / "profiles.json"
    path.write_text(json.dumps({"chosen": profile}), encoding="utf-8")
    with pytest.raises(SystemExit, match=field):
        cw.resolve_profile("chosen", path)
    # `build_command` checks the recorded binary first (c60d7743), so the row carries one.
    worker = {
        "model": "test-model",
        "effort": "low",
        "session_id": "fixture",
        "binary": {"path": "recorded-claude", "version": "1.0.0", "sha256": "a" * 64},
    }
    worker[field] = "--synthetic-flag"
    monkeypatch.setattr(cw, "hook_settings", lambda config: {})
    with pytest.raises(SystemExit, match=field):
        cw.build_command(worker, "synthetic prompt", resume=True)


def test_review_transcript_root_override_is_used_by_purge(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    cw = load("c7_worker", "cli_worker.py")
    raw = json.loads((TOOLS / "guard_config.json").read_text(encoding="utf-8"))
    projects = tmp_path / "alternate-transcripts"
    raw["worker_runtime"]["claude_projects"] = projects.as_posix()
    monkeypatch.setattr(cw, "guard_config", lambda: gc.validate(raw))
    session = projects / "owned-slug" / "11111111-2222-3333-4444-555555555555.jsonl"
    session.parent.mkdir(parents=True)
    session.write_text("{}\n", encoding="utf-8")
    assert session in cw.purge_transcript(session.stem)
    assert not session.exists()
    del raw["worker_runtime"]["claude_projects"]
    with pytest.raises(gc.ConfigError, match="claude_projects"):
        cw.claude_projects()


def test_review_recall_excerpt_setting_reaches_search_results(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    recall = load("c7_recall", "recall.py")
    raw = json.loads((TOOLS / "memory_hooks.json").read_text(encoding="utf-8"))
    note = tmp_path / "tasks" / "DECISIONS_INDEX.md"
    note.parent.mkdir()
    note.write_text("| 1 | 2026-01-01 | Needle appears in this longer text |\n", encoding="utf-8")
    cfg = tmp_path / "memory.json"
    raw["recall_excerpt_chars"] = 9
    cfg.write_text(json.dumps(raw), encoding="utf-8")
    monkeypatch.setattr(recall, "CONFIG", cfg)
    db = tmp_path / "recall.sqlite"
    recall.build(tmp_path, db, None, chunk_chars=100)
    excerpt = recall.search(db, "needle", None, root=tmp_path)[0][3]
    assert excerpt.endswith("...") and len(excerpt) <= 12
    del raw["recall_excerpt_chars"]
    cfg.write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(recall.RecallError, match="recall_excerpt_chars"):
        recall.search(db, "needle", None, root=tmp_path)


def test_review_pm_compaction_override_reaches_runtime_context(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    nudge = load("c7_nudge", "hooks/ctx_nudge.py")
    memory = load("c7_memory", "memory_hooks_config.py")
    raw = json.loads((TOOLS / "memory_hooks.json").read_text(encoding="utf-8"))
    cfg = tmp_path / "memory.json"
    raw["pm_compaction_near"] = 288000
    cfg.write_text(json.dumps(raw), encoding="utf-8")
    monkeypatch.setattr(nudge, "settings", lambda: memory.load(cfg))
    monkeypatch.delenv(nudge.WORKER_ENV_FLAG, raising=False)
    monkeypatch.setattr(
        nudge, "read_event", lambda: '{"session_id":"p","transcript_path":"fixture"}'
    )
    monkeypatch.setattr(nudge, "context_tokens", lambda path, chunk_bytes: 240000)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "ctx_nudge",
            "--role",
            "pm",
            "--thresholds",
            "200000",
            "--state-dir",
            str(tmp_path),
            "--inbox-dir",
            str(tmp_path),
        ],
    )
    assert nudge.main() == 0
    assert "Compaction runs near 288K" in capsys.readouterr().out
    del raw["pm_compaction_near"]
    cfg.write_text(json.dumps(raw), encoding="utf-8")
    pending = tmp_path / nudge.PM_EVENTS_NAME
    pending.write_text("retained", encoding="utf-8")
    assert nudge.main() == 0
    assert "not configured: pm_compaction_near" in capsys.readouterr().out
    assert pending.read_text(encoding="utf-8") == "retained"


def test_native_commands_use_configured_installation_roots(monkeypatch, tmp_path):
    native = load("c7_native", "native_authority.py")
    config = json.loads((TOOLS / "guard_config.json").read_text(encoding="utf-8"))
    system, programs = tmp_path / "machine-os", tmp_path / "programs"
    monkeypatch.setattr(native, "windows_roots", lambda: (system, programs))
    paths = gc.validate(config)
    assert native.configured_path(paths["native_git"]["windows"]) == str(
        programs / "Git/mingw64/libexec/git-core/git.exe"
    )
    assert native.configured_path(paths["native_taskkill"]["command"]) == str(
        system / "System32/taskkill.exe"
    )
    probe = paths["tool_broken"]["probe_shell"]["windows"]["paths"][0]
    assert native.configured_path(probe) == str(programs / "Git/bin/bash.exe")
    config["native_git"]["windows"]["path"] = "../external/git.exe"
    with pytest.raises(gc.ConfigError, match=r"native_git\.windows"):
        gc.validate(config)
