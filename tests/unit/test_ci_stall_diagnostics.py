"""CI stall diagnostics (R3-CI-FIX7): the heartbeat and the Ubuntu-only stall options."""

from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest
from _pytest.faulthandler import fault_handler_stderr_fd_key

from tests.support.ci_heartbeat import (
    INTERVAL_VARIABLE,
    UNKNOWN,
    Heartbeat,
    format_line,
    host_figures,
    parse_interval,
)
from tests.support.pytest_safety import rearm_stall_timer

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "cpu-ci.yml"
CHILD_MARKER = "CI_STALL_DIAGNOSTICS_CHILD"
WAIT_SECONDS = 20.0


@pytest.mark.parametrize("raw", [None, "", "   "])
def test_an_unset_interval_disables_the_heartbeat(raw: str | None) -> None:
    assert parse_interval(raw) == 0.0


@pytest.mark.parametrize(("raw", "expected"), [("120", 120.0), (" 0.5 ", 0.5), ("1e2", 100.0)])
def test_a_valid_interval_is_used_unchanged(raw: str, expected: float) -> None:
    assert parse_interval(raw) == expected


@pytest.mark.parametrize("raw", ["abc", "0", "-1", "-0.5", "nan", "inf", "-inf", "1,5"])
def test_an_invalid_interval_is_refused(raw: str) -> None:
    with pytest.raises(ValueError, match=INTERVAL_VARIABLE):
        parse_interval(raw)


def test_a_heartbeat_with_a_bad_interval_is_refused() -> None:
    for interval in (0.0, -1.0, math.nan, math.inf):
        with pytest.raises(ValueError, match="interval"):
            Heartbeat(interval, "main", 2)


def test_host_figures_read_procfs_in_mebibytes(tmp_path: Path) -> None:
    (tmp_path / "self").mkdir()
    (tmp_path / "self" / "status").write_text(
        "Name:\tpython\nVmRSS:\t  2048 kB\n", encoding="utf-8"
    )
    (tmp_path / "meminfo").write_text(
        "MemTotal:        7340032 kB\nMemAvailable:    5120 kB\nSwapFree:      1048576 kB\n",
        encoding="utf-8",
    )
    (tmp_path / "loadavg").write_text("3.25 2.00 1.00 2/300 9999\n", encoding="utf-8")
    assert host_figures(tmp_path) == {
        "rss_mb": "2",
        "mem_available_mb": "5",
        "swap_free_mb": "1024",
        "load1": "3.25",
    }


def test_host_figures_say_so_when_procfs_is_missing(tmp_path: Path) -> None:
    assert set(host_figures(tmp_path / "absent").values()) == {UNKNOWN}


def test_host_figures_say_so_when_a_procfs_file_is_not_utf8(tmp_path: Path) -> None:
    (tmp_path / "self").mkdir()
    (tmp_path / "self" / "status").write_bytes(b"Name:\t\xff\xfe\nVmRSS:\t  2048 kB\n")
    assert set(host_figures(tmp_path).values()) == {UNKNOWN}


def test_a_line_names_the_worker_the_test_and_the_figures() -> None:
    line = format_line("gw1", 42, "tests/unit/test_a.py::test_b", 61.4, {"rss_mb": "9"})
    assert line == (
        "[heartbeat] gw1 pid=42 in_test_s=61 rss_mb=9 test=tests/unit/test_a.py::test_b\n"
    )
    assert "(between tests)" in format_line("gw1", 42, None, 0.0, {})


def test_the_thread_writes_lines_until_it_is_closed(tmp_path: Path) -> None:
    target = tmp_path / "beats.txt"
    descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_APPEND)
    clock = iter(range(1000, 100000, 3))
    beat = Heartbeat(0.02, "gw0", descriptor, clock=lambda: float(next(clock)))
    beat.start()
    beat.test_started("tests/unit/test_x.py::test_y")
    deadline = time.monotonic() + WAIT_SECONDS
    while target.read_text(encoding="utf-8").count("\n") < 2 and time.monotonic() < deadline:
        time.sleep(0.02)
    beat.test_finished()
    beat.close()
    lines = target.read_text(encoding="utf-8").splitlines()
    assert len(lines) >= 2
    assert all(line.startswith("[heartbeat] gw0 pid=") for line in lines)
    assert any("test=tests/unit/test_x.py::test_y" in line for line in lines)
    size = target.stat().st_size
    time.sleep(0.1)
    assert target.stat().st_size == size, "a closed heartbeat must not write again"


def test_a_child_that_only_sleeps() -> None:
    """Runs only inside the nested pytest of the tests below; it does nothing otherwise."""

    if os.environ.get(CHILD_MARKER) != "1":
        pytest.skip("only the nested pytest runs this")
    time.sleep(1.5)


def _nested_pytest(
    tmp_path: Path, interval: str | None, node: str
) -> subprocess.CompletedProcess[str]:
    source_root = (ROOT / "src").as_posix()
    environment = os.environ.copy()
    environment.update(PYTHONPATH=source_root, PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1")
    environment[CHILD_MARKER] = "1"
    environment.pop(INTERVAL_VARIABLE, None)
    if interval is not None:
        environment[INTERVAL_VARIABLE] = interval
    command = [
        sys.executable,
        "-s",
        "-B",
        "-X",
        "faulthandler",
        "-m",
        "pytest",
        "-q",
        "-p",
        "no:cacheprovider",
        "-o",
        f"pythonpath={source_root}",
        "--basetemp",
        str(tmp_path / "child-temp"),
        f"{Path(__file__).resolve()}::{node}",
    ]
    return subprocess.run(
        command, cwd=ROOT, env=environment, capture_output=True, text=True, timeout=120
    )


def test_a_running_pytest_prints_a_liveness_line_for_the_running_test(tmp_path: Path) -> None:
    result = _nested_pytest(tmp_path, "0.2", "test_a_child_that_only_sleeps")
    assert result.returncode == 0, result.stdout + result.stderr
    beats = [line for line in result.stderr.splitlines() if line.startswith("[heartbeat] main ")]
    assert beats, result.stderr
    assert any("test_a_child_that_only_sleeps" in line for line in beats)


def test_pytest_prints_no_liveness_line_without_the_variable(tmp_path: Path) -> None:
    result = _nested_pytest(tmp_path, None, "test_a_child_that_only_sleeps")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "[heartbeat]" not in result.stdout + result.stderr


def test_pytest_refuses_a_bad_interval_before_collection(tmp_path: Path) -> None:
    result = _nested_pytest(tmp_path, "abc", "test_a_child_that_only_sleeps")
    assert result.returncode == pytest.ExitCode.USAGE_ERROR, result.stdout + result.stderr
    assert INTERVAL_VARIABLE in result.stderr


def test_the_pinned_pytest_has_the_exit_on_timeout_option(request: pytest.FixtureRequest) -> None:
    # The Ubuntu CI step passes -o faulthandler_exit_on_timeout=true, so the value is True there
    # and False elsewhere; what must hold is that pytest registers the key as a boolean option
    # (getini raises ValueError for an unknown key, which `-o` alone only warns about).
    assert isinstance(request.config.getini("faulthandler_exit_on_timeout"), bool)


class _RecordingTimer:
    """Labelled double for the faulthandler module; no real timer is ever armed."""

    def __init__(self) -> None:
        self.calls: list[tuple[float, object, bool]] = []

    def dump_traceback_later(self, timeout: float, *, file: object, exit: bool) -> None:
        self.calls.append((timeout, file, exit))


def _ini_values(monkeypatch: pytest.MonkeyPatch, config: pytest.Config, **values: object) -> None:
    original = config.getini
    monkeypatch.setattr(config, "getini", lambda name: values.get(name, original(name)))


def test_a_failed_test_gets_its_stall_timer_back_for_the_teardown(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    # pytest's own pytest_exception_interact cancels the timer, which left the teardown of a
    # failed test unguarded (R3-CI-FIX10). The timeout and the exit flag come from the options.
    _ini_values(
        monkeypatch, request.config, faulthandler_timeout="7.5", faulthandler_exit_on_timeout=True
    )
    timer = _RecordingTimer()
    assert rearm_stall_timer(request.node, timer) is True
    assert timer.calls == [(7.5, request.config.stash[fault_handler_stderr_fd_key], True)]
    _ini_values(
        monkeypatch, request.config, faulthandler_timeout=3, faulthandler_exit_on_timeout=False
    )
    assert rearm_stall_timer(request.node, timer) is True
    assert timer.calls[-1][0::2] == (3.0, False)


@pytest.mark.parametrize("timeout", [0, 0.0, "0", "", -1, None])
def test_the_stall_timer_stays_off_when_no_timeout_is_configured(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch, timeout: object
) -> None:
    _ini_values(monkeypatch, request.config, faulthandler_timeout=timeout)
    timer = _RecordingTimer()
    assert rearm_stall_timer(request.node, timer) is False
    assert timer.calls == []


def test_only_a_test_item_gets_the_stall_timer_back(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A collection error has no protocol wrapper that would cancel a timer armed for it.
    _ini_values(monkeypatch, request.config, faulthandler_timeout="600")
    timer = _RecordingTimer()
    for node in (request.session, request.node.parent, object(), None):
        assert rearm_stall_timer(node, timer) is False
    assert timer.calls == []


def test_the_conftest_runs_the_rearm_after_pytests_own_cancelling_hook(
    request: pytest.FixtureRequest,
) -> None:
    impls = request.config.pluginmanager.hook.pytest_exception_interact.get_hookimpls()
    cancelling = [impl for impl in impls if impl.plugin_name.endswith("faulthandler")]
    rearming = [impl for impl in impls if impl.plugin_name.endswith("conftest.py")]
    assert len(cancelling) == 1 and cancelling[0].tryfirst
    assert len(rearming) == 1 and rearming[0].trylast


STALL_LINE = re.compile(
    r"\$stall = if \(\$IsWindows\) \{ (?P<win>.*?) \} else \{ (?P<nix>.*?) \}\n"
)


def test_the_stall_options_are_ubuntu_only_and_the_windows_leg_stays_quiet() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    match = STALL_LINE.search(text)
    assert match is not None, "the $stall line moved; update this contract"
    assert match["win"] == '@("-q")', "Windows refuses faulthandler_timeout (tests/conftest.py)"
    assert "-v" in match["nix"]
    assert "faulthandler_timeout=600" in match["nix"]
    assert "faulthandler_exit_on_timeout=true" in match["nix"]
    pytest_lines = [line for line in text.splitlines() if "-m pytest" in line]
    assert len(pytest_lines) == 2
    for line in pytest_lines:
        assert "@stall" in line
        assert " -q " not in line, "-q would cancel the -v of the Ubuntu leg"
    assert 'if (-not $IsWindows) { $env:CI_HEARTBEAT_SECONDS = "120" }' in text


SPLAT_NAMES = ("cov", "stall", "covAppend")
ARGV_DUMP = "import json, sys\nprint(json.dumps(sys.argv[1:]))\n"


def _splat_lines(text: str) -> dict[str, str]:
    lines = {}
    for name in SPLAT_NAMES:
        found = re.findall(rf"^\s*(.*?\${name} = if \(\$IsWindows\) .*)$", text, re.MULTILINE)
        assert len(found) == 1, f"${name} must be assigned exactly once from $IsWindows"
        lines[name] = found[0]
    return lines


def test_every_splatted_option_list_is_a_string_array() -> None:
    # R3-CI-FIX8: `$x = if (...) { @("-q") }` unrolls a one-element array to the string "-q",
    # and `@x` splats a string character by character ("-", "q"), so the Windows pytest got
    # stray arguments and collected 0 items. A [string[]] declaration keeps the array.
    for name, line in _splat_lines(WORKFLOW.read_text(encoding="utf-8")).items():
        assert line.startswith(f"[string[]]${name} = if"), f"declare ${name} as [string[]]"


@pytest.mark.parametrize("on_windows", [True, False])
def test_the_splatted_options_reach_pytest_as_whole_arguments(
    on_windows: bool, tmp_path: Path
) -> None:
    shell = shutil.which("pwsh") or shutil.which("powershell")
    if shell is None:
        pytest.skip("PowerShell is not installed")
    dump = tmp_path / "argv_dump.py"
    dump.write_text(ARGV_DUMP, encoding="utf-8")
    assignments = [
        line.replace("$IsWindows", "$onWindows")
        for line in _splat_lines(WORKFLOW.read_text(encoding="utf-8")).values()
    ]
    script = tmp_path / "splat.ps1"
    script.write_text(
        "\n".join(
            [
                f"$onWindows = ${str(on_windows).lower()}",
                *assignments,
                f"& '{sys.executable}' '{dump}' --first @stall @cov @covAppend --last",
                "exit $LASTEXITCODE",
            ]
        ),
        encoding="utf-8",
    )
    result = subprocess.run(
        [shell, "-NoProfile", "-NonInteractive", "-File", str(script)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    if on_windows:
        expected = ["--first", "-q", "--last"]
    else:
        expected = ["--first", "-v", "-o", "faulthandler_timeout=600", "-o"]
        expected += ["faulthandler_exit_on_timeout=true", "--cov=image_correction", "--cov-report="]
        expected += ["--cov-fail-under=0", "--cov=image_correction", "--cov-append"]
        expected += ["--cov-report=", "--cov-fail-under=0", "--last"]
    assert json.loads(result.stdout) == expected


def test_the_test_step_ends_before_its_job_limit() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    job = re.search(
        r"timeout-minutes: \$\{\{ matrix\.os == 'ubuntu-24\.04' && (\d+) \|\| (\d+) \}\}", text
    )
    step = re.search(
        r"- name: Run CPU tests and coverage\n(?:\s+#.*\n)*\s+timeout-minutes: "
        r"\$\{\{ matrix\.os == 'ubuntu-24\.04' && (\d+) \|\| (\d+) \}\}",
        text,
    )
    assert job is not None and step is not None
    assert int(step[1]) < int(job[1]) and int(step[2]) < int(job[2])
