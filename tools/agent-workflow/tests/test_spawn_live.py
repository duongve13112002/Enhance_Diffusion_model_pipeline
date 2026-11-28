"""Windows-only live checks of decision 756: real children, no model, no provider, bounded by timeouts."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from test_cli_worker_codex import cw
from test_owned_process_tree import tree

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows console behaviour")

sf = cw.sibling("spawn_flags")
TIMEOUT = 60
PRINT_CONSOLE = "import ctypes;print(ctypes.windll.kernel32.GetConsoleWindow())"


def owned_run(argv: list[str]) -> subprocess.CompletedProcess[str]:
    """The project's real owned helper: suspended, job-assigned, flagged by `suspended_options` (no double)."""
    return tree.run(argv, capture_output=True, text=True, timeout=TIMEOUT, check=False)  # type: ignore[no-any-return]


def test_t4_an_owned_child_has_no_console_window() -> None:
    done = owned_run([sys.executable, "-B", "-c", PRINT_CONSOLE])
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "0"  # GetConsoleWindow() is NULL: a console without a window


def test_t4b_the_grandchild_started_by_cmd_inherits_the_hidden_console(tmp_path: Path) -> None:
    """The cmd.exe -> program chain of a worker CLI (its MCP servers): the inheriting child has no window either."""
    script = tmp_path / "console_window.py"
    script.write_text(PRINT_CONSOLE + "\n", encoding="utf-8")
    cmd = os.path.join(os.environ["SYSTEMROOT"], "System32", "cmd.exe")
    done = owned_run([cmd, "/c", sys.executable, "-B", str(script)])
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "0"


def test_t4c_the_flag_does_not_change_capture_or_exit_code() -> None:
    done = owned_run(
        [sys.executable, "-B", "-c", "import sys;print('out');sys.stderr.write('err');sys.exit(3)"]
    )
    assert (done.returncode, done.stdout.strip(), done.stderr.strip()) == (3, "out", "err")


def run_child(snippet: str) -> subprocess.CompletedProcess[str]:
    """A parent whose stdout is a pipe (like an agent shell) running `snippet` with test_slot's child options."""
    code = (
        "import subprocess,sys;sys.path.insert(0,sys.argv[1]);import test_slot;"
        f"sys.exit(subprocess.call([sys.executable,'-B','-c',{snippet!r}],**test_slot._child_options()))"
    )
    tools = str(Path(cw.__file__).resolve().parent)
    return subprocess.run(
        [sys.executable, "-B", "-X", "faulthandler", "-c", code, tools],
        capture_output=True,
        text=True,
        timeout=TIMEOUT,
        check=False,
        creationflags=sf.CREATE_NO_WINDOW,
    )


def test_t5_a_windowless_limited_child_still_writes_to_the_callers_pipe() -> None:
    done = run_child("import sys;print('limited-out');sys.stderr.write('limited-err');sys.exit(5)")
    assert (done.returncode, done.stdout.strip(), done.stderr.strip()) == (
        5,
        "limited-out",
        "limited-err",
    )


def test_t5_control_without_explicit_handles_the_output_is_lost() -> None:
    """Why `_child_options` passes the handles: the bare flag leaves a piped caller without the child's output."""
    code = (
        "import subprocess,sys;"
        f"subprocess.call([sys.executable,'-B','-c',\"print('lost')\"],creationflags={sf.CREATE_NO_WINDOW})"
    )
    done = subprocess.run(
        [sys.executable, "-B", "-c", code],
        capture_output=True,
        text=True,
        timeout=TIMEOUT,
        check=False,
        creationflags=sf.CREATE_NO_WINDOW,
    )
    assert done.returncode == 0
    assert "lost" not in done.stdout


def test_t6_the_owned_helper_runs_taskkill_on_a_numeric_pid_and_the_sleeper_dies() -> None:
    sleeper = subprocess.Popen(
        [sys.executable, "-B", "-c", "import time;time.sleep(120)"],
        creationflags=sf.CREATE_NO_WINDOW,
    )
    try:
        taskkill = os.path.join(os.environ["SYSTEMROOT"], "System32", "taskkill.exe")
        done = owned_run([taskkill, "/T", "/F", "/PID", str(sleeper.pid)])
        assert done.returncode == 0, done.stderr
        assert (
            sleeper.wait(timeout=TIMEOUT) is not None
        )  # gone: the owned child exited with the kill
    finally:
        if sleeper.poll() is None:
            sleeper.kill()  # our own child by handle, never by name
            sleeper.wait(timeout=TIMEOUT)
