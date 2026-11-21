"""C7 regression contracts. All process, provider and filesystem-authority effects are doubles."""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier, Event

import guard_config as gc
import pytest
from hypothesis import given
from hypothesis import strategies as st

TOOLS = Path(__file__).resolve().parents[1]


def load(name, relative):
    root = Path(os.environ.get("C7_TARGET_DIR", str(TOOLS)))
    spec = importlib.util.spec_from_file_location(name, root / relative)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def contract(**overrides):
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


def lint(text):
    return load("c7_brief", "brief_lint.py").lint_message(
        text, full=True, footer="# Agent brief footer\ncanonical"
    )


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
    "field,value", [("loop_warning", 2), ("timeout_minutes", 7), ("advisor", "configured-advisor")]
)
def test_worker_required_setting_override_and_refusal(tmp_path, field, value):
    cw = load("c7_worker", "cli_worker.py")
    data = json.loads((TOOLS / "worker_profiles.json").read_text())
    entry = data["helper"]
    entry[field] = value
    path = tmp_path / "profiles.json"
    path.write_text(json.dumps({"chosen": entry}))
    assert cw.resolve_profile("chosen", path)[field] == value
    del entry[field]
    path.write_text(json.dumps({"chosen": entry}))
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
    cfg = json.loads((TOOLS / "guard_config.json").read_text())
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
    cfg = json.loads((TOOLS / "memory_hooks.json").read_text())
    cfg[field] = 37
    path = tmp_path / "memory.json"
    path.write_text(json.dumps(cfg))
    assert memory.load(path).int_(field) == 37
    for value in (None, True, -1):
        cfg[field] = value
        path.write_text(json.dumps(cfg))
        with pytest.raises(memory.NotConfigured):
            memory.load(path).int_(field)
    del cfg[field]
    path.write_text(json.dumps(cfg))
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
    cfg = json.loads((TOOLS / "guard_config.json").read_text())["question_guard"]
    cfg.update(
        answered_dir="answered",
        user_evidence_file="authority.json",
        decision_files=["decisions.md"],
        rules_file="rules.md",
    )
    (tmp_path / "answered").mkdir()
    (tmp_path / "answered/old.json").write_text(
        json.dumps({"status": "answered", "options": ["a sufficiently long option"]})
    )
    (tmp_path / "authority.json").write_text(
        json.dumps([{"id": "user-1", "quote": "Café reopened", "reopens": ["old"]}])
    )
    (tmp_path / "decisions.md").write_text("| 631 | exact NFC |")
    (tmp_path / "rules.md").write_text("S03 | structured |")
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
        cw.claude_entry(args, tmp_path, None)


@pytest.mark.parametrize("payload", ["[]", "{", '{"one": {}, "one": {}}'])
def test_invalid_registry_is_never_an_empty_registry(monkeypatch, tmp_path, payload):
    cw = load("c7_worker", "cli_worker.py")
    target = tmp_path / "registry.json"
    target.write_text(payload, encoding="utf-8")
    monkeypatch.setattr(cw, "REGISTRY", target)
    with pytest.raises(SystemExit, match="invalid worker registry"):
        cw.load()


def test_malformed_pid_and_unverified_tree_refuse_admission():
    cw = load("c7_worker", "cli_worker.py")
    for fields in ({"worker_pid": "missing"}, {"tree_unverified": True}):
        row = {"backend": "codex", "status": "idle", **fields}
        with pytest.raises(SystemExit, match="identity unknown"):
            cw.require_admission({"owned": row}, 5)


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
    assert nudge.main() == 1
    assert "worker_inbox_max_chars" in capsys.readouterr().err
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


def test_native_commands_use_configured_installation_roots(monkeypatch, tmp_path):
    native = load("c7_native", "native_authority.py")
    config = json.loads((TOOLS / "guard_config.json").read_text(encoding="utf-8"))
    system, programs = tmp_path / "machine-os", tmp_path / "programs"
    monkeypatch.setattr(native, "windows_roots", lambda: (system, programs))
    paths = gc.validate(config)
    assert native.configured_path(paths["native_git"]["windows"]) == str(
        programs / "Git/cmd/git.exe"
    )
    assert native.configured_path(paths["native_taskkill"]["command"]) == str(
        system / "System32/taskkill.exe"
    )
    probe = paths["tool_broken"]["probe_shell"]["windows"]["paths"][0]
    assert native.configured_path(probe) == str(programs / "Git/bin/bash.exe")
    config["native_git"]["windows"]["path"] = "../external/git.exe"
    with pytest.raises(gc.ConfigError, match=r"native_git\.windows"):
        gc.validate(config)
