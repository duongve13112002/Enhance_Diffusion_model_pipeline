"""Regression tests for cli_worker.py liveness, registry safety and `status` (no claude process is started)."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "cli_worker.py"
spec = importlib.util.spec_from_file_location("cli_worker_live", SCRIPT)
assert spec is not None and spec.loader is not None
cw = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cw)

FAKE_CLAUDE = (
    "import json\n"
    "print(json.dumps({'type': 'assistant', 'message': {'usage': {'input_tokens': 5,"
    " 'cache_read_input_tokens': 100, 'cache_creation_input_tokens': 20}}}))\n"
    "print(json.dumps({'type': 'result', 'result': 'done', 'total_cost_usd': 0.5}))\n"
)


@pytest.fixture
def reg(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(cw, "REGISTRY", tmp_path / "cli-workers.json")
    monkeypatch.setattr(cw, "LOCK", tmp_path / "cli-workers.lock")
    monkeypatch.setattr(cw, "JOBS", tmp_path / "jobs")
    return tmp_path


def worker(**extra: object) -> dict:
    return {
        "model": "haiku",
        "effort": "low",
        "session_id": "sid",
        "cwd": ".",
        "status": "idle",
        "turns": 0,
        **extra,
    }


def assistant(tokens: int) -> str:
    usage = {"input_tokens": tokens, "cache_read_input_tokens": 0}
    return json.dumps({"type": "assistant", "message": {"usage": usage}})


def test_pid_alive_distinguishes_a_running_and_an_exited_process() -> None:
    assert cw.pid_alive(os.getpid())
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait()
    assert not cw.pid_alive(child.pid)


def test_kill_tree_ends_only_the_given_process() -> None:
    kwargs = {"start_new_session": True} if os.name != "nt" else {}
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], **kwargs)
    try:
        assert cw.pid_alive(child.pid)
        cw.kill_tree(child.pid)
        child.wait(timeout=20)
        assert not cw.pid_alive(child.pid)
        assert cw.pid_alive(os.getpid())
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()


def test_stale_registry_lock_is_broken_and_a_fresh_one_is_not(
    reg: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cw.LOCK.write_text("", encoding="utf-8")
    old = time.time() - cw.STALE_LOCK_SECONDS - 5
    os.utime(cw.LOCK, (old, old))
    with cw.RegistryLock():
        assert cw.LOCK.exists()
    assert not cw.LOCK.exists()
    assert not list(reg.glob("*.stale-*"))

    cw.LOCK.write_text("", encoding="utf-8")  # fresh: held by a live launcher
    monkeypatch.setattr(cw.time, "sleep", lambda _s: None)
    with pytest.raises(SystemExit, match="lock busy"), cw.RegistryLock():
        pass
    assert cw.LOCK.exists()


def test_save_leaves_no_temp_file_and_retries_a_blocked_replace(
    reg: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = os.replace
    calls: list[int] = []

    def flaky(src: object, dst: object) -> None:
        calls.append(1)
        if len(calls) < 3:
            raise PermissionError("reader holds the registry open")
        real(src, dst)  # type: ignore[arg-type]

    monkeypatch.setattr(cw.os, "replace", flaky)
    monkeypatch.setattr(cw.time, "sleep", lambda _s: None)
    cw.save({"a": worker()})
    assert len(calls) == 3
    assert json.loads(cw.REGISTRY.read_text(encoding="utf-8"))["a"]["model"] == "haiku"
    assert [p.name for p in reg.iterdir()] == [cw.REGISTRY.name]


def test_save_gives_up_after_the_attempt_budget_and_cleans_up(
    reg: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def blocked(src: object, dst: object) -> None:
        raise PermissionError("blocked")

    monkeypatch.setattr(cw.os, "replace", blocked)
    monkeypatch.setattr(cw.time, "sleep", lambda _s: None)
    monkeypatch.setattr(cw, "REPLACE_ATTEMPTS", 3)
    with pytest.raises(PermissionError):
        cw.save({})
    assert not list(reg.glob("*.tmp"))


def test_next_log_number_never_reuses_a_log_of_a_retired_namesake(reg: Path) -> None:
    job = reg / "jobs" / "w"
    job.mkdir(parents=True)
    assert cw.next_log_number(job, 0) == 1
    (job / "001.jsonl").write_text("", encoding="utf-8")
    (job / "002.jsonl").write_text("", encoding="utf-8")
    assert cw.next_log_number(job, 0) == 3  # restarted name: registry says 0 turns
    assert cw.next_log_number(job, 5) == 6  # registry ahead of the logs


def test_live_log_reads_context_from_the_tail_of_a_growing_log(reg: Path) -> None:
    log = reg / "001.jsonl"
    log.write_text(assistant(10) + "\n" + assistant(777) + "\n" + '{"type": "us', encoding="utf-8")
    info = cw.live_log(log)
    assert (
        info["live_context_tokens"] == 777
    )  # last complete assistant event, partial last line ignored
    assert info["log_bytes"] == log.stat().st_size and info["log_idle_minutes"] < 1
    assert cw.live_log(reg / "missing.jsonl") == {}


def test_live_log_tail_is_bounded_and_survives_a_cut_first_line(
    reg: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cw, "LOG_TAIL_BYTES", 400)
    log = reg / "001.jsonl"
    filler = json.dumps({"type": "user", "text": "x" * 300})
    log.write_text(
        "\n".join([assistant(1), filler, filler, assistant(42), filler[:200]]), encoding="utf-8"
    )
    assert cw.live_log(log)["live_context_tokens"] == 42
    log.write_text("\n".join([assistant(1), filler, filler, filler]), encoding="utf-8")
    assert (
        cw.live_log(log)["live_context_tokens"] is None
    )  # the only assistant event is outside the tail


def test_status_shows_live_context_log_activity_and_launcher_for_a_busy_worker(
    reg: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    (reg / "jobs" / "b").mkdir(parents=True)
    (reg / "jobs" / "b" / "004.jsonl").write_text(assistant(1234) + "\n", encoding="utf-8")
    cw.save(
        {
            "b": worker(status="busy", launcher_pid=os.getpid(), current_log="004.jsonl"),
            "gone": worker(status="busy", launcher_pid=2**22 + 12345, current_log="x.jsonl"),
            "old": worker(status="retired"),
        }
    )
    monkeypatch.setattr("sys.argv", ["cli_worker.py", "status"])
    assert cw.main() == 0
    out = capsys.readouterr().out
    assert "b: haiku/low busy" in out and "ctx=1234(live)" in out
    assert "log=004.jsonl" in out and "launcher=alive" in out
    assert "launcher=DEAD" in out.split("gone:")[1].split("\n")[0]
    assert "old:" not in out and "1 retired workers hidden" in out

    monkeypatch.setattr("sys.argv", ["cli_worker.py", "status", "--all", "--json"])
    assert cw.main() == 0
    rows = {r["name"]: r for r in json.loads(capsys.readouterr().out)}
    assert set(rows) == {"b", "gone", "old"}
    assert rows["b"]["live_context_tokens"] == 1234 and rows["b"]["launcher_alive"] is True
    assert rows["gone"]["launcher_alive"] is False
    assert rows["old"]["status"] == "retired"


def test_status_of_a_busy_worker_registered_before_the_pid_field_stays_readable(
    reg: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    cw.save({"legacy": worker(status="busy")})
    monkeypatch.setattr("sys.argv", ["cli_worker.py", "status"])
    assert cw.main() == 0
    assert "legacy: haiku/low busy" in capsys.readouterr().out


def test_run_turn_records_the_result_and_clears_the_launcher_fields(
    reg: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cw.save({"w": worker(status="busy", launcher_pid=1, current_log="003.jsonl")})
    monkeypatch.setattr(cw, "build_command", lambda w, m, r: [sys.executable, "-c", FAKE_CLAUDE])
    assert cw.run_turn("w", cw.load()["w"], "hi", False, 5, log_number=3) == 0
    stored = cw.load()["w"]
    assert stored["status"] == "idle" and stored["context_tokens"] == 125 and stored["turns"] == 1
    assert "launcher_pid" not in stored and "current_log" not in stored
    assert (reg / "jobs" / "w" / "003.result.md").read_text(encoding="utf-8") == "done"


def test_a_launcher_that_cannot_start_the_worker_leaves_it_in_error_not_busy(
    reg: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cw.save({"w": worker(status="busy", launcher_pid=os.getpid(), current_log="001.jsonl")})
    monkeypatch.setattr(cw, "build_command", lambda w, m, r: ["definitely-not-a-program-xyz"])
    with pytest.raises(OSError):
        cw.run_turn("w", cw.load()["w"], "hi", False, 5, log_number=1)
    stored = cw.load()["w"]
    assert stored["status"].startswith("error") and "launcher_pid" not in stored


def test_an_interrupted_launcher_kills_the_worker_and_records_the_error(
    reg: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    killed: list[int] = []

    class FakeProc:
        pid = 4242

        def wait(self, timeout: float) -> int:
            raise KeyboardInterrupt

    cw.save({"w": worker(status="busy", launcher_pid=os.getpid())})
    monkeypatch.setattr(cw, "build_command", lambda w, m, r: ["x"])
    monkeypatch.setattr(cw.subprocess, "Popen", lambda *a, **k: FakeProc())
    monkeypatch.setattr(cw, "kill_tree", killed.append)
    with pytest.raises(KeyboardInterrupt):
        cw.run_turn("w", cw.load()["w"], "hi", False, 5, log_number=1)
    assert killed == [4242]
    assert cw.load()["w"]["status"] == "error KeyboardInterrupt"


@pytest.fixture
def send_env(reg: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, list[tuple[dict, int]]]:
    runs: list[tuple[dict, int]] = []
    monkeypatch.setattr(cw, "venv_python", lambda: "py")
    monkeypatch.setattr(
        cw,
        "run_turn",
        lambda name, w, *a, log_number, **k: runs.append((w, log_number)) or 0,
    )
    msg = reg / "m.md"
    msg.write_text("hi", encoding="utf-8")
    return msg, runs


def send(monkeypatch: pytest.MonkeyPatch, msg: Path) -> int:
    monkeypatch.setattr(
        "sys.argv", ["cli_worker.py", "send", "--name", "w", "--message-file", str(msg)]
    )
    return cw.main()


def test_send_refuses_a_busy_worker_whose_launcher_is_alive(
    reg: Path, send_env: tuple[Path, list], monkeypatch: pytest.MonkeyPatch
) -> None:
    msg, runs = send_env
    cw.save({"w": worker(status="busy", launcher_pid=os.getpid())})
    with pytest.raises(SystemExit, match="not available"):
        send(monkeypatch, msg)
    cw.save({"w": worker(status="busy")})  # legacy entry without a PID: cannot be judged dead
    with pytest.raises(SystemExit, match="not available"):
        send(monkeypatch, msg)
    assert runs == []


def test_send_resumes_a_busy_worker_whose_launcher_died(
    reg: Path,
    send_env: tuple[Path, list],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    msg, runs = send_env
    dead = subprocess.Popen([sys.executable, "-c", "pass"])
    dead.wait()
    cw.save({"w": worker(status="busy", launcher_pid=dead.pid, turns=2)})
    (reg / "jobs" / "w").mkdir(parents=True)
    (reg / "jobs" / "w" / "002.jsonl").write_text("", encoding="utf-8")
    assert send(monkeypatch, msg) == 0
    assert "launcher" in capsys.readouterr().out
    stored = cw.load()["w"]
    assert runs[0][1] == 3 and stored["launcher_pid"] == os.getpid()
    assert stored["current_log"] == "003.jsonl"


def test_a_retired_worker_cannot_be_sent_to(
    reg: Path, send_env: tuple[Path, list], monkeypatch: pytest.MonkeyPatch
) -> None:
    msg, _ = send_env
    cw.save({"w": worker(status="retired")})
    with pytest.raises(SystemExit, match="not available"):
        send(monkeypatch, msg)
