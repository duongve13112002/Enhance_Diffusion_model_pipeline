"""Consumer-level checks for the required agent-workflow settings (T93 Chunk 3)."""

from __future__ import annotations

import importlib.util
import io
import json
import os
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from types import ModuleType
from typing import BinaryIO

import pytest
from hypothesis import given
from hypothesis import strategies as st

TOOLS = Path(__file__).resolve().parents[1]


def load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(Path(name).stem, TOOLS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def profile(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    config = load("memory_hooks_config")
    path = tmp_path / "profile.json"
    path.write_bytes(config.CONFIG_PATH.read_bytes())
    monkeypatch.setattr(config, "CONFIG_PATH", path)
    monkeypatch.setitem(sys.modules, "memory_hooks_config", config)
    return path


def configure(profile: Path, **changes: object) -> None:
    data = json.loads(profile.read_bytes())
    for field, value in changes.items():
        if value is None:
            del data[field]
        else:
            data[field] = value
    profile.write_text(json.dumps(data), encoding="utf-8")


def cli(name: str, profile: Path, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    module = load(name)
    monkeypatch.setattr(module, "WORKFLOW_CONFIG", profile)
    return module


def event(tokens: int, read: int = 0, **details: object) -> dict[str, object]:
    return {
        "type": "assistant",
        "message": {
            "role": "assistant",
            "id": str(tokens),
            "usage": {"input_tokens": tokens, "cache_read_input_tokens": read},
        },
        **details,
    }


@given(blob=st.binary(max_size=512), chunk=st.integers(min_value=1, max_value=128))
def test_reverse_lf_matches_the_forward_snapshot(blob: bytes, chunk: int) -> None:
    reverse = load("workflow_log").reverse_lf_lines
    stream = io.BytesIO(blob + b"appended later")
    expected = list(reversed(blob.split(b"\n"))) if blob else []
    assert list(reverse(stream, len(blob), chunk)) == expected


def test_cache_threshold_is_shared_by_both_reports(
    profile: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    cache = cli("cache_check", profile, monkeypatch)
    metrics = cli("workflow_metrics", profile, monkeypatch)
    jobs = tmp_path / "jobs"
    (jobs / "w").mkdir(parents=True)
    (jobs / "w" / "001.jsonl").write_text(
        "\n".join(map(json.dumps, (event(1000), event(200, 800)))), encoding="utf-8"
    )
    for module in (cache, metrics):
        monkeypatch.setattr(module, "JOBS", jobs)
    monkeypatch.setattr(sys, "argv", ["cache_check", "--since-hours", "24"])
    entry = {"backend": "claude", "hooks": {"ctx_nudge": "off", "loop_window": 0}}
    for threshold, expected in ((200, 0), (199, 1)):
        configure(profile, cache_miss_min_shrink_tokens=threshold)
        cache.main()
        assert capsys.readouterr().out.splitlines()[2] == f"MISSES {expected}"
        assert metrics.analyse_worker("w", entry, (1.0, 0.1, 2.0))["call_misses"] == expected


def nudge_setup(
    profile: Path, tmp_path: Path, transcript: Path, monkeypatch: pytest.MonkeyPatch
) -> ModuleType:
    hook = load("hooks/ctx_nudge")
    memory = sys.modules["memory_hooks_config"]
    monkeypatch.setattr(hook, "settings", lambda: memory.load(profile))
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "ctx_nudge",
            "--thresholds",
            "1000",
            "--state-dir",
            str(tmp_path / "nudge"),
            "--inbox-dir",
            str(tmp_path / "inbox"),
        ],
    )
    monkeypatch.setattr(
        hook,
        "read_event",
        lambda: json.dumps({"session_id": "test", "transcript_path": str(transcript)}),
    )
    return hook


def test_three_log_consumers_recover_the_latest_qualifying_row(
    profile: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    numbers = {
        "worker_log_read_chunk_bytes": 4093,
        "ctx_nudge_read_chunk_bytes": 8191,
        "codex_usage_read_chunk_bytes": 16381,
    }
    configure(profile, **numbers)
    logs = load("workflow_log")
    observed: list[int] = []
    reverse = logs.reverse_lf_lines

    def recording(stream: BinaryIO, end: int, chunk_bytes: int) -> Iterator[bytes]:
        observed.append(chunk_bytes)
        yield from reverse(stream, end, chunk_bytes)

    monkeypatch.setattr(logs, "reverse_lf_lines", recording)
    monkeypatch.setitem(sys.modules, "workflow_log", logs)
    transcript = tmp_path / "transcript.jsonl"
    hook = nudge_setup(profile, tmp_path, transcript, monkeypatch)
    original_loader = hook.load_tool
    monkeypatch.setattr(
        hook, "load_tool", lambda name: logs if name == "workflow_log" else original_loader(name)
    )
    padding = "é\u2028" * 250_000
    token = {"timestamp": "2026-01-01T00:00:00Z", "payload": {"type": "token_count", "count": 11}}
    newer = {"timestamp": "2026-01-02T00:00:00Z", "payload": {"type": "token_count", "count": 12}}
    events = (
        event(1000),
        token,
        event(2000, padding=padding),
        newer,
        event(3000, isSidechain=True),
        {"padding": padding},
    )
    transcript.write_bytes(
        (
            "\r\n".join(json.dumps(row, ensure_ascii=False) for row in events) + '\r\n{"cut":'
        ).encode()
    )
    assert load("cli_worker").live_log(transcript)["live_context_tokens"] == 3000
    assert hook.main() == 0
    assert "Context is about 2K tokens" in capsys.readouterr().out
    usage = load("usage_snapshot")
    row = usage.last_token_row(transcript)
    assert row["payload"] == newer["payload"]
    assert row["time"] == usage.parse_time(newer["timestamp"])
    assert observed == list(numbers.values())
    assert usage.last_token_row(tmp_path / "absent.jsonl") is None


def test_ownerless_grace_controls_reclamation(
    profile: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    worker = load("cli_worker")
    path = tmp_path / "lock"
    path.touch()
    os.utime(path, (100, 100))
    monkeypatch.setattr(worker, "LOCK", path)
    monkeypatch.setattr(worker.time, "time", lambda: 115)
    configure(profile, worker_ownerless_lock_grace_seconds=20)
    worker.RegistryLock.break_stale()
    assert path.is_file()
    configure(profile, worker_ownerless_lock_grace_seconds=10)
    worker.RegistryLock.break_stale()
    assert not path.exists()


def test_precompact_retry_budget_controls_the_attempt_count(
    profile: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    hook = load("hooks/precompact_snapshot")
    note = tmp_path / "continuation.md"
    monkeypatch.setattr(hook, "CONFIG", profile)
    monkeypatch.setattr(hook, "NOTE", note)
    monkeypatch.setattr(hook.time, "sleep", lambda seconds: None)
    real_replace = os.replace
    attempts: list[Path] = []

    def flaky_replace(source: Path, target: Path) -> None:
        attempts.append(source)
        if len(attempts) == 1:
            raise PermissionError("sharing violation fixture")
        real_replace(source, target)

    monkeypatch.setattr(hook.os, "replace", flaky_replace)
    for budget in (1, 2):
        configure(profile, precompact_replace_attempts=budget)
        attempts.clear()
        hook.write_note(f"snapshot {budget}\n")
        assert len(attempts) == budget
        assert note.read_text(encoding="utf-8").endswith(f"snapshot {budget}\n")
        assert not attempts[0].exists()


def session_setup(profile: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    hook = load("hooks/session_context")
    monkeypatch.setattr(hook, "CONFIG", profile)
    monkeypatch.setattr(hook, "ROOT", tmp_path)
    monkeypatch.setattr(hook, "STATE", tmp_path)
    monkeypatch.setattr(hook, "is_worker", lambda session: False)
    monkeypatch.setattr(hook, "read_event", lambda: "{}")
    monkeypatch.setattr(hook, "over_budget", lambda memory_dir: [])
    monkeypatch.setattr(hook, "git_block", lambda *args: "")
    return hook


def test_render_minimum_and_reserve_control_the_actual_output(
    profile: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    hook = session_setup(profile, tmp_path, monkeypatch)
    real_assemble = hook.assemble
    marker = "\n[cut: sample over the injection budget]"
    monkeypatch.setattr(
        hook,
        "assemble",
        lambda blocks, total, reserve, keep: real_assemble(
            [("sample", "x" * total)], total, reserve, keep
        ),
    )
    total = 160 + 39 + len(marker)
    configure(profile, total_inject_chars=total)
    for reserve, keep, expected_cut in ((160, 40, False), (160, 39, True), (159, 40, True)):
        configure(
            profile,
            session_context_notice_reserve_chars=reserve,
            session_context_min_cut_keep_chars=keep,
        )
        assert hook.main([]) == 0
        text = json.loads(capsys.readouterr().out)["hookSpecificOutput"]["additionalContext"]
        expected_keep = total - reserve - len(marker)
        assert text == (
            "x" * expected_keep + marker
            if expected_cut
            else "[not injected, injection budget: sample]"
        )


def test_report_size_override_governs_archival(
    profile: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    purge = cli("purge_tmp", profile, monkeypatch)
    worktree = tmp_path / "fixture"
    staging = worktree / ".tmp"
    staging.mkdir(parents=True)
    report = staging / "report.log"
    report.write_bytes(b"abc")
    archive = tmp_path / "archive"
    monkeypatch.setattr(purge, "PROJECT", tmp_path)
    monkeypatch.setattr(purge, "ARCHIVE", archive)
    for budget in (2, 3):
        configure(profile, purge_archive_max_report_bytes=budget)
        count = purge._archive_reports(worktree, purge._archive_report_limit())
        assert count == budget - 2
    assert (archive / worktree.name / report.name).read_bytes() == b"abc"


def test_slot_limits_are_applied_and_reported_by_drift_checker(
    profile: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    slot = cli("test_slot", profile, monkeypatch)
    slots = tmp_path / "slots"
    slots.mkdir()
    monkeypatch.setattr(slot, "SLOTS", slots)
    assert slot._limit() == 1
    configure(profile, test_slot_missing_max_count=2)
    assert slot._limit() == 2
    (slots / "max").write_text("3", encoding="ascii")
    with pytest.raises(slot.SlotConfigurationError, match="count 3 outside"):
        slot._limit()
    configure(profile, test_slot_max_count=3)
    assert slot._limit() == 3
    drift = load("settings_drift")
    footer = "allows 3 test commands (test-slots/max`, else 2)"
    assert drift.check_footer_slots(footer, profile) == []
    configure(profile, test_slot_max_count=None)
    assert "test_slot_max_count (missing)" in drift.check_footer_slots(footer, profile)[0]


@pytest.mark.parametrize("text", ["9", "0", "-1", "", "bad", "0_2", None])
def test_invalid_live_slot_counts_never_acquire_or_launch(
    text: str | None,
    profile: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    slot = cli("test_slot", profile, monkeypatch)
    slots = tmp_path / "slots"
    slots.mkdir()
    if text is None:
        (slots / "max").mkdir()
    else:
        (slots / "max").write_text(text, encoding="ascii")
    monkeypatch.setattr(slot, "SLOTS", slots)
    monkeypatch.setattr(slot.subprocess, "call", unexpected_io)
    assert slot.main(["--", "fixture-command"]) == 2
    assert "test_slot:" in capsys.readouterr().err
    assert list(slots.iterdir()) == [slots / "max"]


def unexpected_io(*args: object, **kwargs: object) -> None:
    pytest.fail(f"operation should have refused before I/O: {args}, {kwargs}")


@pytest.mark.parametrize("kind", ["missing", "invalid"])
@pytest.mark.parametrize(
    ("field", "invalid"),
    [
        ("cache_miss_min_shrink_tokens", -1),
        ("worker_log_read_chunk_bytes", 0),
        ("worker_ownerless_lock_grace_seconds", True),
        ("ctx_nudge_read_chunk_bytes", 0),
        ("precompact_replace_attempts", "2"),
        ("session_context_min_cut_keep_chars", 10_000),
        ("session_context_notice_reserve_chars", 10_000),
        ("purge_archive_max_report_bytes", 0),
        ("test_slot_max_count", 0),
        ("test_slot_missing_max_count", 3),
        ("codex_usage_read_chunk_bytes", True),
    ],
)
def test_required_workflow_setting_refuses_at_the_consumer(
    field: str,
    invalid: object,
    kind: str,
    profile: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure(profile, **{field: None if kind == "missing" else invalid})
    untouched = tmp_path / "untouched"
    match = f"not configured: {field}"
    operations: list[Callable[[], object]]
    if field == "cache_miss_min_shrink_tokens":
        cache = cli("cache_check", profile, monkeypatch)
        metrics = cli("workflow_metrics", profile, monkeypatch)
        monkeypatch.setattr(sys, "argv", ["cache_check", "--since-hours", "24"])
        operations = [cache.main, lambda: metrics.analyse_worker("w", {}, (1, 1, 1))]
    elif field.startswith("worker_"):
        worker = load("cli_worker")
        monkeypatch.setattr(worker, "lock_identity", unexpected_io)
        operations = (
            [worker.RegistryLock.break_stale]
            if "grace" in field
            else [lambda: worker.live_log(untouched)]
        )
    elif field == "ctx_nudge_read_chunk_bytes":
        hook = nudge_setup(profile, tmp_path, untouched, monkeypatch)
        monkeypatch.setattr(hook, "context_tokens", unexpected_io)
        assert hook.main() == 0
        assert match in capsys.readouterr().out
        return
    elif field == "precompact_replace_attempts":
        hook = load("hooks/precompact_snapshot")
        monkeypatch.setattr(hook, "CONFIG", profile)
        monkeypatch.setattr(hook, "NOTE", untouched)
        monkeypatch.setattr(hook, "STATE", tmp_path / "state")
        monkeypatch.delenv(hook.WORKER_ENV_FLAG, raising=False)
        monkeypatch.setattr(hook, "read_event", lambda: "{}")
        monkeypatch.setattr(hook, "build_snapshot", lambda *_args: "snapshot")
        assert hook.main() == 0
        assert match in capsys.readouterr().err
        assert not list(tmp_path.glob("untouched*"))
        return
    elif field.startswith("session_context_"):
        hook = session_setup(profile, tmp_path, monkeypatch)
        monkeypatch.setattr(hook, "assemble", unexpected_io)
        assert hook.main([]) == 0
        assert match in capsys.readouterr().out
        return
    elif field == "purge_archive_max_report_bytes":
        purge = cli("purge_tmp", profile, monkeypatch)
        monkeypatch.setattr(purge, "_busy_cwds", unexpected_io)
        operations = [lambda: purge.archive_remove([str(untouched)])]
    elif field.startswith("test_slot_"):
        slot = cli("test_slot", profile, monkeypatch)
        monkeypatch.setattr(slot, "SLOTS", untouched)
        monkeypatch.setattr(slot.subprocess, "call", unexpected_io)
        assert slot.main(["--", "fixture-command"]) == 2
        assert match in capsys.readouterr().err
        assert not untouched.exists()
        return
    else:
        usage = load("usage_snapshot")
        operations = [lambda: usage.last_token_row(untouched)]

    for operation in operations:
        with pytest.raises(
            (SystemExit, sys.modules["memory_hooks_config"].NotConfigured), match=match
        ):
            operation()
    assert not untouched.exists()


def test_workflow_schema_refuses_invalid_integer_shapes(profile: Path) -> None:
    config = load("memory_hooks_config")
    valid = json.loads(profile.read_text(encoding="utf-8"))
    integer_fields = {key for key in config.SPEC if type(valid.get(key)) is int}
    assert integer_fields == set(config.SPEC) - {"batch_branch", "inject_headings", "mailbox_queue"}
    invalid_shapes: tuple[object, ...] = (True, False, -1, "2", 2.0, None, [], {})
    for field in sorted(integer_fields):
        for bad in invalid_shapes:
            override = {**valid, field: bad}
            profile.write_text(json.dumps(override), encoding="utf-8")
            with pytest.raises(config.NotConfigured, match=field):
                config.load(profile).int_(field)
        profile.write_text(json.dumps({**valid, field: 0}), encoding="utf-8")
        if field in (
            "decisions_default",
            "worker_loop_window",
            "pm_loop_window",
            "cache_miss_min_shrink_tokens",
        ):
            assert config.load(profile).int_(field) == 0
        else:
            with pytest.raises(config.NotConfigured, match=field):
                config.load(profile).int_(field)
