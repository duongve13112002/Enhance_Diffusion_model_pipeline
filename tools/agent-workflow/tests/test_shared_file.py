"""Filesystem concurrency witnesses using only owned, project-local scratch."""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import statistics
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

TOOLS = Path(__file__).resolve().parents[1]
PEER_TIMEOUT = 30
APPENDERS = 8
RECORDS_PER_PEER = 32
PADDING = "Việt" * 2048
THREAD = "qa-thread"

sys.path.insert(0, str(TOOLS))
import shared_file as shared  # noqa: E402


@pytest.fixture
def slot(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    import test_slot

    monkeypatch.setattr(test_slot, "SLOTS", tmp_path / "slots")
    return test_slot


def test_unicode_slot_claim_can_be_reacquired(
    slot: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cwd = tmp_path / "thử-nghiệm"
    cwd.mkdir()
    monkeypatch.chdir(cwd)
    timing = shared.lock_timing()
    first = slot._acquire(timing, 30)
    assert str(cwd) in first.path.read_text(encoding="utf-8")
    assert slot._inspect(first.path)[2] == os.getpid()
    slot._release(first, timing)
    second = slot._acquire(timing, 30)
    assert second.path == first.path and second.identity != first.identity
    slot._release(second, timing)
    assert list(slot.SLOTS.iterdir()) == [slot.SLOTS / "slots.mutex"]


def _peer(*args: str) -> list[str]:
    return [sys.executable, "-B", "-I", "-X", "faulthandler", str(Path(__file__).resolve()), *args]


def _contender(path: Path) -> bool:
    response = subprocess.run(
        _peer("try-lock", str(path)), capture_output=True, check=True, timeout=PEER_TIMEOUT
    )
    assert response.stdout in (b"busy\n", b"free\n", b"busy\r\n", b"free\r\n")
    return response.stdout.strip() == b"free"


def test_reclaim_and_successor_publication_share_the_namespace_mutex(
    slot: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    slot.SLOTS.mkdir()
    stale = slot.SLOTS / "slot-0.lock"
    stale.write_bytes(b"12345 2026-11-23T12:00:00 legacy\n")
    monkeypatch.setattr(slot, "_limit", lambda: 1)
    monkeypatch.setattr(slot, "_alive", lambda _pid: False)
    inspect = slot._inspect
    create = slot._claim
    observations: list[str] = []

    def at_moved_identity(path: Path) -> Any:
        if path != stale:
            assert not stale.exists()
            assert not _contender(slot._namespace())
            observations.append("moved")
        return inspect(path)

    def before_successor(path: Path, data: bytes) -> Any:
        if not path.exists():
            assert not _contender(slot._namespace())
            observations.append("creating")
        return create(path, data)

    monkeypatch.setattr(slot, "_inspect", at_moved_identity)
    monkeypatch.setattr(slot, "_claim", before_successor)
    timing = shared.lock_timing()
    owned = slot._acquire(timing, 30)
    assert observations == ["moved", "creating"]
    assert owned.path == stale and _contender(slot._namespace())
    assert slot._inspect(stale)[2] == os.getpid()
    slot._release(owned, timing)


@pytest.mark.parametrize("verdicts", [(True,), (None,), (False, True), (False, None)])
def test_reclaim_preserves_live_or_uncertain_claims(
    slot: ModuleType, monkeypatch: pytest.MonkeyPatch, verdicts: tuple[bool | None, ...]
) -> None:
    slot.SLOTS.mkdir()
    path = slot.SLOTS / "slot-0.lock"
    path.write_bytes(b"12345 2026-11-23T12:00:00 legacy\n")
    before = slot._inspect(path)
    answers = iter(verdicts)
    monkeypatch.setattr(slot, "_alive", lambda _pid: next(answers))
    with shared.locked(slot._namespace()):
        assert not slot._reclaim(path, 30)
    assert before == slot._inspect(path)
    assert not list(slot.SLOTS.glob("*.stale-*"))
    assert list(answers) == []


def test_delayed_release_cannot_remove_a_successor(slot: ModuleType) -> None:
    timing = shared.lock_timing()
    previous = slot._acquire(timing, 30)
    slot._release(previous, timing)
    successor = slot._acquire(timing, 30)
    # Replay the former owner's release after the new generation owns the path.
    slot._release(previous, timing)
    assert slot._inspect(successor.path)[0] == successor
    slot._release(successor, timing)


@pytest.mark.parametrize("data", [b"", b"corrupt", b"-1 old", b"0 old", b"4294967296 old"])
def test_ownerless_grace_override(
    slot: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, data: bytes
) -> None:
    profile = tmp_path / "profile.json"
    config = json.loads((TOOLS / "memory_hooks.json").read_bytes())
    monkeypatch.setattr(slot, "WORKFLOW_CONFIG", profile)
    monkeypatch.setattr(slot, "_alive", lambda _pid: pytest.fail("invalid PID was queried"))
    slot.SLOTS.mkdir()
    path = slot.SLOTS / "slot-0.lock"
    path.write_bytes(data)
    _, modified, owner = slot._inspect(path)
    monkeypatch.setattr(time, "time_ns", lambda: modified + 8 * slot.NANOSECONDS_PER_SECOND)
    with shared.locked(slot._namespace()):
        for grace, expected in ((12, False), (7, True)):
            config["test_slot_ownerless_lock_grace_seconds"] = grace
            profile.write_text(json.dumps(config), encoding="utf-8")
            configured = slot._required(slot._settings(), "test_slot_ownerless_lock_grace_seconds")
            assert slot._reclaim(path, configured) is expected
        assert owner is None and not path.exists()


def test_short_slot_header_leaves_no_claim(
    slot: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    native_write = os.write
    with monkeypatch.context() as patch:
        patch.setattr(os, "write", lambda fd, data: native_write(fd, data[:-1]))
        with pytest.raises(OSError, match="short shared-file write"):
            slot._acquire(shared.lock_timing(), 30)
    assert not list(slot.SLOTS.glob("slot-*.lock"))
    timing = shared.lock_timing()
    claim = slot._acquire(timing, 30)
    assert slot._inspect(claim.path)[2] == os.getpid()
    slot._release(claim, timing)


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig"])
def test_slot_capacity_accepts_utf8(slot: ModuleType, encoding: str) -> None:
    slot.SLOTS.mkdir()
    (slot.SLOTS / "max").write_bytes("2\n".encode(encoding))
    assert slot._limit() == 2


@pytest.mark.parametrize(
    "data", ["2".encode("utf-16"), "٢".encode(), "\uff12".encode(), b"2 junk", b"\xff"]
)
def test_slot_capacity_refuses_junk_and_other_encodings(slot: ModuleType, data: bytes) -> None:
    slot.SLOTS.mkdir()
    (slot.SLOTS / "max").write_bytes(data)
    with pytest.raises(slot.SlotConfigurationError):
        slot._limit()


@settings(suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(st.binary(max_size=32))
def test_slot_pid_token_uses_only_bounded_ascii_decimal(slot: ModuleType, token: bytes) -> None:
    slot.SLOTS.mkdir(exist_ok=True)
    path = slot.SLOTS / "slot-0.lock"
    path.write_bytes(token.translate(None, b" \t\r\n\v\f") + b" legacy\n")
    _, _, owner = slot._inspect(path)
    if owner is not None:
        head = path.read_bytes().split()[0]
        assert all(one in b"0123456789" for one in head)
        assert 0 < owner <= slot.PID_MAX and int(head) == owner


@pytest.mark.parametrize("bad", [None, False])
@pytest.mark.parametrize(
    "field",
    [
        "test_slot_ownerless_lock_grace_seconds",
        "shared_file_lock_timeout_seconds",
        "shared_file_lock_retry_milliseconds",
    ],
)
def test_missing_or_invalid_new_setting_refuses_before_the_claim(
    slot: ModuleType,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    field: str,
    bad: object,
) -> None:
    profile = tmp_path / "profile.json"
    config = json.loads((TOOLS / "memory_hooks.json").read_bytes())
    if bad is None:
        del config[field]
    else:
        config[field] = bad
    profile.write_text(json.dumps(config), encoding="utf-8")
    monkeypatch.setattr(slot, "WORKFLOW_CONFIG", profile)
    monkeypatch.setattr(slot.subprocess, "call", lambda _: pytest.fail("child was launched"))
    assert slot.main(["--", "test"]) == 2
    assert f"not configured: {field}" in capsys.readouterr().err
    assert not slot.SLOTS.exists()


@pytest.mark.parametrize(
    ("timeout", "retry_ms", "outer", "pauses"),
    [
        (2, 750, None, [0.75, 0.75, 0.5]),
        (3, 500, None, [0.5] * 6),
        (3, 500, 1.25, [0.5, 0.5, 0.25]),
    ],
)
def test_lock_timeout_and_retry_overrides_respect_the_outer_deadline(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    timeout: int,
    retry_ms: int,
    outer: float | None,
    pauses: list[float],
) -> None:
    import memory_hooks_config

    conf = json.loads((TOOLS / "memory_hooks.json").read_bytes())
    conf.update(
        shared_file_lock_timeout_seconds=timeout, shared_file_lock_retry_milliseconds=retry_ms
    )
    path = tmp_path / "profile.json"
    path.write_text(json.dumps(conf), encoding="utf-8")
    now = 0.0
    observed: list[float] = []

    def sleep(seconds: float) -> None:
        nonlocal now
        now += seconds
        observed.append(seconds)

    monkeypatch.setattr(time, "monotonic", lambda: now)
    monkeypatch.setattr(time, "sleep", sleep)
    monkeypatch.setattr(shared, "try_lock", lambda _: False)
    timing = shared.lock_timing(memory_hooks_config.load(path))
    with (
        pytest.raises(shared.LockTimeoutError),
        shared.locked(tmp_path / "held", timing=timing, deadline=outer),
    ):
        pytest.fail("lock admitted after contention")
    assert observed == pauses


def _append_peer(directory: Path, peer: int) -> None:
    import codex_hooks as host

    original = host.shared_file.locked
    waits: list[int] = []

    @contextlib.contextmanager
    def measure(*args: Any, **kwargs: Any) -> Iterator[None]:
        started = time.perf_counter_ns()
        with original(*args, **kwargs):
            waits.append(time.perf_counter_ns() - started)
            yield

    host.shared_file.__dict__["locked"] = measure
    (directory / f"ready-{peer}").touch()
    assert sys.stdin.readline().strip() == "start"
    for index in range(RECORDS_PER_PEER):
        kind = ("context", "image_expected", "image", "hook_failure")[index % 4]
        host.append_receipt(
            directory / "launch.jsonl",
            {
                "type": kind,
                "session_id": THREAD,
                "thread_id": THREAD,
                "turn_id": f"{peer}-{index}",
                "kind": "sampling",
                "input_tokens": index,
                "call_id": f"test-call-{peer}-{index}",
                "path": "fixture",
                "event": "PostToolUse",
                "reason": PADDING,
            },
        )
    print(json.dumps(waits))


def test_process_receipt_appends_are_complete_and_measure_contention(tmp_path: Path) -> None:
    processes: list[subprocess.Popen[bytes]] = []
    waits: list[int] = []
    try:
        for peer in range(APPENDERS):
            processes.append(
                subprocess.Popen(
                    _peer("append", str(tmp_path), str(peer)),
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                )
            )
        ready = time.monotonic() + PEER_TIMEOUT
        while not all((tmp_path / f"ready-{peer}").is_file() for peer in range(APPENDERS)):
            assert time.monotonic() < ready
            time.sleep(0.01)
        started = time.perf_counter()
        for process in processes:
            assert process.stdin is not None
            process.stdin.write(b"start\n")
            process.stdin.flush()
        for process in processes:
            out, err = process.communicate(timeout=PEER_TIMEOUT)
            assert process.returncode == 0, err.decode(errors="replace")
            waits.extend(json.loads(out))
        elapsed = time.perf_counter() - started
    finally:
        for process in processes:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=PEER_TIMEOUT)
            for stream in (process.stdin, process.stdout, process.stderr):
                if stream is not None:
                    stream.close()
    lines = (tmp_path / "launch.jsonl").read_bytes().split(b"\n")
    assert lines.pop() == b""
    records = [json.loads(line.decode("utf-8")) for line in lines]
    assert len(records) == len(waits) == APPENDERS * RECORDS_PER_PEER
    assert {row["turn_id"] for row in records} == {
        f"{peer}-{index}" for peer in range(APPENDERS) for index in range(RECORDS_PER_PEER)
    }
    assert {row["type"] for row in records} == {
        "context",
        "image_expected",
        "image",
        "hook_failure",
    }
    assert all(row["reason"] == PADDING for row in records)
    (tmp_path / "contention.json").write_text(
        json.dumps(
            {
                "appenders": APPENDERS,
                "records": len(records),
                "record_bytes_min": min(map(len, lines)) + 1,
                "record_bytes_max": max(map(len, lines)) + 1,
                "wait_p50_ns": statistics.median(waits),
                "wait_max_ns": max(waits),
                "seconds": elapsed,
            }
        ),
        encoding="utf-8",
    )


@pytest.mark.parametrize("tail", ["short", "malformed", "unterminated"])
def test_bad_receipt_refuses_before_custody(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, tail: str
) -> None:
    import codex_hooks as host

    policy = tmp_path / "policy.json"
    policy.write_text('{"launch_id":"launch"}', encoding="utf-8")
    receipt = tmp_path / "launch.jsonl"
    handoff = {"session_id": THREAD, "call_id": "call"}
    source = tmp_path / "source.png"
    source.write_bytes(b"synthetic image")
    destination = tmp_path / "destination.png"
    monkeypatch.setattr(host, "image_path", lambda *_args: source)
    monkeypatch.setattr(host, "image_destination", lambda *_args: destination)
    host.append_receipt(receipt, {"type": "image_expected", **handoff})
    host.append_receipt(receipt, {"type": "image", "path": str(source), **handoff})
    valid = {
        "type": "context",
        "kind": "sampling",
        "thread_id": THREAD,
        "input_tokens": 10,
        **handoff,
    }
    if tail == "short":
        native_write = os.write
        wrote: list[bytes] = []

        def short(fd: int, data: bytes) -> int:
            wrote.append(data)
            return native_write(fd, data[:-1])

        with monkeypatch.context() as patch:
            patch.setattr(os, "write", short)
            with pytest.raises(OSError, match="short shared-file write"):
                host.append_receipt(receipt, valid)
        assert wrote == [(json.dumps(valid) + "\n").encode()]
    else:
        with receipt.open("ab") as stream:
            stream.write(b'{"type":\n' if tail == "malformed" else json.dumps(valid).encode())
    before = receipt.read_bytes()
    worker = {"codex": {"home": tmp_path, "hook_allowed_tools": [host.IMAGE_TOOL]}}
    with pytest.raises(ValueError, match="invalid host hook receipt"):
        host.read_receipts(worker, policy, THREAD)
    assert source.read_bytes() == b"synthetic image" and not destination.exists()
    assert receipt.read_bytes() == before


@pytest.mark.parametrize(
    "dependency",
    [
        "shared_file.py",
        "memory_hooks_config.py",
        "memory_hooks.json",
        "hooks/agent_names.py",
        "hooks/nested_agent.py",
        "hooks/deny_options.py",
        "spawn_flags.py",
    ],
)
def test_receipt_dependencies_are_bound_to_codex_trust(tmp_path: Path, dependency: str) -> None:
    import codex_hooks as host

    base = tmp_path / "tools" / "agent-workflow"
    for name in host.TRUST_FILES:
        path = base / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(b"synthetic trust input\n")
    extra = "example-policy.json"
    (tmp_path / extra).write_bytes(b"{}")
    opts = {"guard_config": extra}
    nested = {
        "nested_agent_programs": ["test-agent"],
        "match_scope": "launch_and_mentions",
        "nested_agent_exemptions": [],
    }
    first = host.fingerprint(tmp_path, opts, nested)
    (base / dependency).write_bytes(b"changed synthetic trust input\n")
    assert host.fingerprint(tmp_path, opts, nested) != first


@pytest.mark.parametrize("mailbox", ["worker", "pm"])
@pytest.mark.parametrize("first", ["publish", "claim"])
def test_mailbox_publish_and_claim_linearize(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mailbox: str, first: str
) -> None:
    import ctx_nudge

    import cli_worker
    import supervisor_events

    if mailbox == "worker":
        pending = tmp_path / "session.md"
        worker = {"status": "busy", "session_id": "session", "hooks": {"loop_window": 2}}
        monkeypatch.setattr(cli_worker, "inbox_dir", lambda: tmp_path)
        monkeypatch.setattr(cli_worker, "RegistryLock", contextlib.nullcontext)
        monkeypatch.setattr(cli_worker, "load", lambda: {"owner": worker})

        def publish() -> object:
            return cli_worker.notify("owner", "new message")

        def claim() -> list[str]:
            return ctx_nudge.inbox_lines(tmp_path, "session", 1000)

    else:
        pending = tmp_path / supervisor_events.PM_EVENTS_NAME

        def publish() -> object:
            return supervisor_events.append_events(tmp_path, ["new message"], 1000)

        def claim() -> list[str]:
            return ctx_nudge.pm_event_lines(tmp_path, 1000)

    pending.write_bytes(b"old message\n")
    paused = threading.Event()
    contended = threading.Event()
    resume = threading.Event()
    native_try_lock = shared.try_lock
    native_replace = shared.replace_bytes_locked
    native_rename = Path.rename

    def observe_attempt(fd: int) -> bool:
        acquired = native_try_lock(fd)
        if not acquired:
            contended.set()
        return acquired

    def pause() -> None:
        paused.set()
        assert resume.wait(PEER_TIMEOUT)

    def replace(path: Path, data: bytes) -> None:
        pause()
        native_replace(path, data)

    def rename(path: Path, target: str | Path) -> Path:
        result = native_rename(path, target)
        if path == pending:
            pause()
        return result

    monkeypatch.setattr(shared, "try_lock", observe_attempt)
    with monkeypatch.context() as patch, ThreadPoolExecutor(max_workers=2) as pool:
        if first == "publish":
            patch.setattr(shared, "replace_bytes_locked", replace)
            publisher = pool.submit(publish)
        else:
            patch.setattr(Path, "rename", rename)
            claimant = pool.submit(claim)
        try:
            assert paused.wait(PEER_TIMEOUT)
            if first == "publish":
                claimant = pool.submit(claim)
            else:
                publisher = pool.submit(publish)
            assert contended.wait(PEER_TIMEOUT)
        finally:
            resume.set()
        assert publisher.result(timeout=PEER_TIMEOUT) == 0
        delivery = " ".join(claimant.result(timeout=PEER_TIMEOUT))
    assert "old message" in delivery
    if first == "publish":
        assert "new message" in delivery and claim() == []
    else:
        assert "new message" not in delivery
        next_delivery = " ".join(claim())
        assert "new message" in next_delivery and "old message" not in next_delivery
        assert claim() == []


def test_ledger_waiver_and_guard_diagnostics_use_the_destination_mutex(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import process_guard
    import tool_guard
    import tool_monitor

    import cli_worker
    import usage_snapshot

    waiver = tmp_path / ".tmp" / "pm-state" / "lint-waivers.jsonl"
    ledger = tmp_path / "ledger.jsonl"
    process_log = tmp_path / "process-guard.jsonl"
    tool_log = tmp_path / "tool-guard.jsonl"
    crash_log = tmp_path / "guard-crash.log"
    monkeypatch.setattr(cli_worker, "ROOT", tmp_path)
    monkeypatch.setattr(process_guard, "LOG", process_log)
    monkeypatch.setattr(tool_guard, "LOG", tool_log)
    monkeypatch.setattr(tool_guard, "CRASH_LOG", crash_log)
    monkeypatch.setattr(tool_monitor, "CRASH_LOG", crash_log)
    original = shared.locked
    acquired: list[Path] = []

    @contextlib.contextmanager
    def locks(path: Path, **kwargs: Any) -> Iterator[None]:
        with original(path, **kwargs):
            acquired.append(path)
            yield

    monkeypatch.setattr(shared, "locked", locks)
    cli_worker.log_waiver({"message": "Unicode ✓"})
    usage_snapshot.append_ledger(ledger, {"message": "Unicode ✓"})
    process_guard._log("Bash", "fixture command", "fixture reason")
    tool_guard._log("Bash", "fixture command", ["fixture reason"])
    context = tool_guard.Context({"tool_name": "Bash"}, {}, argparse.Namespace(), tmp_path)
    tool_guard._crash_log("fixture-check", context)
    tool_monitor._crash({"tool_name": "Bash"})
    assert acquired == [waiver, ledger, process_log, tool_log, crash_log, crash_log]
    assert json.loads(waiver.read_bytes())["message"] == "Unicode ✓"
    assert json.loads(ledger.read_bytes())["message"] == "Unicode ✓"
    assert [json.loads(line)["hook"] for line in crash_log.read_bytes().splitlines()] == [
        "tool_guard",
        "tool_monitor",
    ]


if __name__ == "__main__":
    command, name, *rest = sys.argv[1:]
    path = Path(name)
    if command == "try-lock":
        fd = shared.open_file(path.with_name(path.name + shared.MUTEX_SUFFIX), os.O_RDWR)
        try:
            print("free" if shared.try_lock(fd) else "busy")
        finally:
            os.close(fd)
    elif command == "append":
        _append_peer(path, int(rest[0]))
    else:
        raise SystemExit("unknown test peer command")
