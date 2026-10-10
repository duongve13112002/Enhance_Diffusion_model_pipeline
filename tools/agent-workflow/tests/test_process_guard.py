"""Unit tests for hooks/process_guard.py (classifier and hook entry point)."""

from __future__ import annotations

import base64
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

HOOK = Path(__file__).resolve().parents[1] / "hooks" / "process_guard.py"
spec = importlib.util.spec_from_file_location("process_guard", HOOK)
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)


def blocked(cmd: str, tool: str = "Bash") -> bool:
    return guard.classify(cmd, tool) is not None


BLOCKED_BASH = [
    "taskkill /IM python.exe",
    "taskkill /F /IM python.exe",
    "TASKKILL /f /im PYTHON.EXE",
    "taskkill.exe /F /IM python.exe /T",
    "taskkill //F //IM python.exe",
    "taskkill",
    "taskkill /F",
    'taskkill /F /FI "IMAGENAME eq python.exe"',
    'taskkill /PID 123 /FI "STATUS eq running"',
    "taskkill /PID $p",
    "taskkill /PID abc",
    "taskkill /S host /PID 12",
    "pkill python",
    "pkill -f cli_worker",
    "pkill -P 123",
    "killall python",
    "/usr/bin/killall -9 python",
    "skill -KILL -u bob",
    "kill $(pgrep python)",
    "kill `pgrep python`",
    "kill -9 $PID",
    "kill %1",
    "kill python",
    "kill -9 -123",
    "kill -s KILL -123",
    "pgrep python | xargs kill",
    "pgrep python | xargs -r kill -9",
    "ps aux | grep python | awk '{print $2}' | xargs kill -9",
    "sudo pkill python",
    "sudo -n killall python",
    "timeout 5 pkill python",
    "echo hi; pkill python",
    "echo hi && taskkill /IM python.exe",
    "false || taskkill /IM python.exe",
    "if true; then pkill python; fi",
    "FOO=bar pkill python",
    'powershell -Command "Stop-Process -Name python"',
    "powershell.exe -NoProfile -Command 'Get-Process python | Stop-Process -Force'",
    'pwsh -c "Get-CimInstance Win32_Process | Invoke-CimMethod -MethodName Terminate"',
    "cmd /c taskkill /IM python.exe",
    'cmd.exe /c "taskkill /F /IM python.exe & echo done"',
    "bash -c 'pkill python'",
    'sh -c "kill $(pgrep x)"',
    "wmic process where \"name='python.exe'\" delete",
    "wmic process where name='python.exe' call terminate",
    "wmic process delete",
    "pskill python",
    "tskill python",
    "pkill python 2>/dev/null",
    "taskkill /IM python.exe > nul 2>&1",
    "(Get-Process python).Kill()",
    "$p = Get-Process python; $p.Kill()",
    "Get-Process python | ForEach-Object { $_.Kill() }",
    "Get-Process python | % Kill",
    "Get-CimInstance Win32_Process | Where-Object CommandLine -like '*python*' | Remove-CimInstance",
    "Get-WmiObject Win32_Process -Filter \"name='python.exe'\" | ForEach-Object { $_.Terminate() }",
]

BLOCKED_PS = [
    "Stop-Process -Name python",
    "Stop-Process -Name python -Force",
    "stop-process -name python",
    "STOP-PROCESS -NAME PYTHON",
    "Stop-Process -ProcessName python",
    "Stop-Process -Na python",
    "Stop-Process python",
    "Stop-Process -Id $pid",
    "Stop-Process -Id (Get-Process python).Id",
    "Stop-Process -Id $proc.Id",
    "Stop-Process -Id abc",
    "Stop-Process -InputObject $p",
    "Get-Process python | Stop-Process",
    "Get-Process python | Stop-Process -Force",
    "Get-Process -Name python* | Stop-Process -Force -ErrorAction SilentlyContinue",
    "Get-Process -Id 123 | Stop-Process",
    "gps python | spps",
    "spps -Name python",
    "spps python",
    "kill -Name python",
    "kill $p",
    "Get-Process python | kill",
    "Get-Process python | ForEach-Object { Stop-Process -Id $_.Id }",
    "Get-Process python | % { spps -Id $_.Id -Force }",
    "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'python' } | ForEach-Object { Stop-Process -Id $_.ProcessId }",
    "Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | Invoke-CimMethod -MethodName Terminate",
    "Get-WmiObject Win32_Process | ForEach-Object { $_.Terminate() }",
    "Get-CimInstance Win32_Process | Remove-CimInstance",
    "& taskkill /IM python.exe",
    "& 'C:\\Windows\\System32\\taskkill.exe' /F /IM python.exe",
    "C:\\Windows\\System32\\taskkill.exe /IM python.exe",
    "Start-Process taskkill -ArgumentList '/IM python.exe'",
    'Invoke-Expression "Stop-Process -Name python"',
    "iex 'taskkill /IM python.exe'",
    "Stop-Process -Id 123 -Name python",
    "Stop-Process -Id 123 -Force:$x",
    "Stop-Process -Id 123 -ErrorAction $x",
    "Stop-Process -Id 123 | Out-Null; Stop-Process -Name python",
    "$ErrorActionPreference='SilentlyContinue'; taskkill /F /IM python.exe",
    "Get-Process python *>$null | Stop-Process",
    "Get-Process | Where-Object { $_.Name -eq 'python' } | Stop-Process -Force",
]

ALLOWED_BASH = [
    "kill 123",
    "kill -9 123",
    "kill -KILL 123 456",
    "kill -s TERM 123",
    "kill -SIGTERM 123",
    "kill -l",
    "kill -- 123",
    "kill 123 2>/dev/null",
    "kill 123; echo done",
    "kill 123 && echo done",
    "taskkill /PID 123",
    "taskkill /F /PID 123",
    "taskkill /T /F /PID 123",
    "taskkill /PID 123 /PID 456 /F",
    "taskkill //PID 123 //F",
    "TASKKILL /pid 123 /t /f",
    "taskkill.exe /PID 123 /F > nul 2>&1",
    "taskkill /?",
    "cmd /c taskkill /PID 123 /F",
    'powershell -Command "Stop-Process -Id 123 -Force"',
    "powershell -NoProfile -Command 'Stop-Process -Id 123,456'",
    "sudo kill -9 123",
    "xargs kill 123",
    "pgrep python",
    "pgrep -f cli_worker",
    "ps aux | grep python",
    "tasklist | findstr python",
    'echo "pkill python"',
    "echo 'taskkill /IM python.exe'",
    'grep -rn "taskkill" tools/agent-workflow',
    'git commit -m "document pkill and taskkill rule"',
    "git log --oneline",
    "ls -la",
    "python -m pytest -q",
    "cat notes.md | head",
    "wmic process get name,processid",
    "docker kill my-container",
    "skillet --run",
    "pskill 123",
    "python -c \"print('kill python')\"",
    "echo hello 2>&1 | tee out.txt",
    "true || echo failed",
]

ALLOWED_PS = [
    "Stop-Process -Id 123",
    "Stop-Process -Id 123,456",
    "Stop-Process -Id 123, 456",
    "stop-process -id 123 -force",
    "STOP-PROCESS -ID 123 -FORCE",
    "Stop-Process -Id:123",
    "Stop-Process 123",
    "Stop-Process -Id 123 -Force -ErrorAction SilentlyContinue",
    "Stop-Process -Id 123 -ErrorAction:Ignore",
    "Stop-Process -Id 123 -Confirm:$false",
    "Stop-Process -Id 123 -WhatIf",
    "spps -Id 123 -Force",
    "spps 123",
    "kill 123",
    "kill -Id 123",
    "Stop-Process -Id 123 *>$null",
    "Stop-Process -Id 123 2>$null",
    "Stop-Process -Id 123; Write-Output done",
    "taskkill /PID 123 /F",
    "& taskkill /PID 123 /T /F",
    "& 'C:\\Windows\\System32\\taskkill.exe' /PID 123 /F",
    "Get-Process -Id 123",
    "Get-Process python | Select-Object Id, ProcessName",
    "Get-CimInstance Win32_Process | Select-Object ProcessId, CommandLine",
    'Get-CimInstance Win32_Process -Filter "ProcessId=123" | Select-Object CommandLine',
    "Get-Process python | Format-Table -AutoSize",
    "Write-Output 'Stop-Process -Name python'",
    '"Stop-Process -Name python" | Out-File notes.txt',
    "Select-String -Path README.md -Pattern 'taskkill'",
    "Get-Content notes.md | Select-String 'pkill'",
    "Get-ChildItem | Where-Object { $_.Name -like '*.py' }",
]


@pytest.mark.parametrize("cmd", BLOCKED_BASH)
def test_bash_blocked(cmd: str) -> None:
    assert blocked(cmd, "Bash"), cmd


@pytest.mark.parametrize("cmd", BLOCKED_PS)
def test_powershell_blocked(cmd: str) -> None:
    assert blocked(cmd, "PowerShell"), cmd


@pytest.mark.parametrize("cmd", ALLOWED_BASH)
def test_bash_allowed(cmd: str) -> None:
    assert guard.classify(cmd, "Bash") is None, (cmd, guard.classify(cmd, "Bash"))


@pytest.mark.parametrize("cmd", ALLOWED_PS)
def test_powershell_allowed(cmd: str) -> None:
    assert guard.classify(cmd, "PowerShell") is None, (cmd, guard.classify(cmd, "PowerShell"))


def test_bash_tool_blocks_powershell_spellings_and_vice_versa() -> None:
    # Cross-shell: PowerShell verbs reached through Bash and bash-style kill through PowerShell.
    assert blocked("powershell -c 'spps -Name python'", "Bash")
    assert blocked("Stop-Process -Name python", "Bash")
    assert blocked("bash -c 'pkill python'", "PowerShell")
    assert blocked("wsl pkill python", "PowerShell")
    assert guard.classify("bash -c 'kill 123'", "PowerShell") is None


def test_encoded_command_is_decoded() -> None:
    payload = base64.b64encode("Stop-Process -Name python".encode("utf-16-le")).decode()
    assert blocked(f"powershell -NoProfile -EncodedCommand {payload}", "PowerShell")
    ok = base64.b64encode("Stop-Process -Id 123".encode("utf-16-le")).decode()
    assert guard.classify(f"powershell -EncodedCommand {ok}", "PowerShell") is None


def test_reason_mentions_the_cause() -> None:
    assert "name" in guard.classify("pkill python")
    assert "/PID" in guard.classify("taskkill /IM python.exe") or "image" in guard.classify(
        "taskkill /IM python.exe"
    )
    assert "pipeline" in guard.classify("Get-Process x | Stop-Process", "PowerShell")


def test_empty_and_odd_inputs_do_not_crash() -> None:
    for cmd in [
        "",
        "   ",
        "\n",
        "'",
        '"',
        "|",
        "&&",
        "((((",
        "}}}",
        "echo 'unterminated",
        "kill",
        "taskkill /?",
    ]:
        guard.classify(cmd, "Bash")
        guard.classify(cmd, "PowerShell")


def test_unparseable_text_with_a_guarded_verb_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*a: object, **k: object) -> None:
        raise RuntimeError("parser bug")

    monkeypatch.setattr(guard, "_classify", boom)
    assert guard.classify("pkill python") is not None
    assert guard.classify("ls -la") is None


def run_hook(payload: dict | str, tmp_path: Path) -> subprocess.CompletedProcess[str]:
    data = payload if isinstance(payload, str) else json.dumps(payload)
    # AGENT_WORKFLOW_STATE_DIR keeps the block log out of the real .tmp/pm-state.
    env = {**os.environ, "AGENT_WORKFLOW_STATE_DIR": str(tmp_path / "pm-state")}
    return subprocess.run(
        [sys.executable, "-B", "-I", str(HOOK)],
        input=data,
        capture_output=True,
        text=True,
        timeout=30,
        cwd=tmp_path,
        env=env,
    )


def test_hook_exit_codes_and_message(tmp_path: Path) -> None:
    deny = run_hook(
        {"tool_name": "Bash", "tool_input": {"command": "taskkill /IM notepad-does-not-exist.exe"}},
        tmp_path,
    )
    assert deny.returncode == 2
    assert "BLOCKED by process_guard" in deny.stderr and "Footer rule 12" in deny.stderr
    assert deny.stdout == ""
    log = tmp_path / "pm-state" / "process-guard.log"
    assert json.loads(log.read_text(encoding="utf-8").splitlines()[-1])["tool"] == "Bash"
    ok = run_hook(
        {"tool_name": "PowerShell", "tool_input": {"command": "Stop-Process -Id 99999999"}},
        tmp_path,
    )
    assert ok.returncode == 0 and ok.stderr == ""


def test_hook_ignores_other_tools_and_bad_input(tmp_path: Path) -> None:
    other = run_hook({"tool_name": "Read", "tool_input": {"command": "pkill python"}}, tmp_path)
    assert other.returncode == 0
    assert run_hook("not json", tmp_path).returncode == 0
    assert run_hook({"tool_name": "Bash", "tool_input": {}}, tmp_path).returncode == 0
    assert run_hook({"tool_name": "Bash"}, tmp_path).returncode == 0


try:
    from hypothesis import given, settings
    from hypothesis import strategies as st
except ImportError:  # hypothesis is optional for this tooling suite
    st = None

if st is not None:
    names = st.text(
        alphabet="abcdefghijklmnopqrstuvwxyz0123456789_*.-", min_size=1, max_size=12
    ).filter(lambda s: not s.isdigit() and not s.startswith("-"))
    pids = st.integers(min_value=1, max_value=10**7)

    @settings(max_examples=150, derandomize=True, deadline=None)
    @given(
        name=names,
        spelling=st.sampled_from(
            [
                "Stop-Process -Name {n}",
                "stop-process -name {n} -force",
                "spps -ProcessName {n}",
                "Get-Process {n} | Stop-Process",
                "Get-Process {n} | kill",
                "taskkill /IM {n}",
                "taskkill /F /IM {n}.exe",
                "pkill {n}",
                "killall {n}",
                "kill {n}",
                "echo x; taskkill /IM {n}",
                'powershell -Command "Stop-Process -Name {n}"',
            ]
        ),
    )
    def test_property_name_targets_are_always_blocked(name: str, spelling: str) -> None:
        cmd = spelling.format(n=name)
        assert blocked(cmd, "Bash"), cmd
        assert blocked(cmd, "PowerShell"), cmd

    @settings(max_examples=150, derandomize=True, deadline=None)
    @given(
        pid=pids,
        spelling=st.sampled_from(
            [
                "Stop-Process -Id {p}",
                "stop-process -id {p} -Force",
                "spps {p}",
                "taskkill /PID {p}",
                "taskkill /F /PID {p} /T",
                "kill {p}",
                "kill -9 {p}",
            ]
        ),
    )
    def test_property_literal_pids_are_allowed(pid: int, spelling: str) -> None:
        cmd = spelling.format(p=pid)
        tool = "PowerShell" if spelling.lower().startswith(("stop-process", "spps")) else "Bash"
        assert not blocked(cmd, tool), cmd


def _prefixes(full: str, start: int) -> list[str]:
    return [full[:k] for k in range(start, len(full) + 1)]


def _enc(text: str) -> str:
    return base64.b64encode(text.encode("utf-16-le")).decode()


@pytest.mark.parametrize(
    "opt", _prefixes("-command", 2) + _prefixes("-commandwithargs", 9) + ["-cwa", "-COM"]
)
@pytest.mark.parametrize("tool", ["Bash", "PowerShell"])
def test_powershell_command_parameter_prefixes_are_inspected(opt: str, tool: str) -> None:
    assert blocked(f'powershell {opt} "Stop-Process -Name python"', tool), opt
    assert blocked(f'pwsh -NoProfile {opt} "Stop-Process -Name python"', tool), opt
    assert blocked(f'powershell {opt}:"Stop-Process -Name python"', tool), opt
    assert not blocked(f'powershell {opt} "Stop-Process -Id 123"', tool), opt


@pytest.mark.parametrize("opt", [*_prefixes("-encodedcommand", 2), "-ec", "-EN"])
def test_powershell_encoded_parameter_prefixes_are_decoded(opt: str) -> None:
    bad, ok = _enc("Stop-Process -Name python"), _enc("Stop-Process -Id 123")
    assert blocked(f"powershell {opt} {bad}", "Bash"), opt
    assert blocked(f"powershell -NoProfile {opt} {bad}", "PowerShell"), opt
    assert not blocked(f"powershell {opt} {ok}", "PowerShell"), opt


@pytest.mark.parametrize(
    "cmd",
    [
        'cmd /c"taskkill /IM python.exe"',
        'cmd /C"taskkill /F /IM python.exe"',
        'cmd /k"taskkill /IM python.exe"',
        'cmd.exe /s /c"taskkill /IM python.exe"',
        "cmd /ctaskkill /IM python.exe",
        'cmd /c "taskkill /IM python.exe"',
        'cmd /r"taskkill /IM python.exe"',
    ],
)
def test_cmd_glued_and_spaced_switches_are_inspected(cmd: str) -> None:
    assert blocked(cmd, "Bash"), cmd
    assert blocked(cmd, "PowerShell"), cmd


def test_cmd_with_numeric_pid_is_allowed() -> None:
    assert not blocked('cmd /c"taskkill /PID 123"')
    assert not blocked("cmd /c echo hi")


@pytest.mark.parametrize(
    "cmd",
    [
        '$p."Kill"()',
        "$p.'Kill'()",
        "(Get-Process python).'Kill'()",
        '(Get-Process python)."Terminate"()',
        "$_.'kill' ()",
        "@(Get-Process python).ForEach({ $_.Kill() })",
        "Invoke-CimMethod (Get-CimInstance Win32_Process) Terminate",
        "Invoke-CimMethod -InputObject $x -Method Terminate",
        "Invoke-CimMethod -Me Terminate -InputObject $x",
        "Invoke-CimMethod $x -MethodName 'Terminate'",
        "Invoke-WmiMethod -Path $x terminate",
        "Invoke-CimMethod $x\nTerminate",
    ],
)
def test_powershell_method_spellings_are_blocked(cmd: str) -> None:
    assert blocked(cmd, "PowerShell"), cmd


def test_unrelated_method_calls_are_allowed() -> None:
    assert not blocked("$p.'Name'()", "PowerShell")
    assert not blocked("Invoke-CimMethod $x -MethodName Create", "PowerShell")
