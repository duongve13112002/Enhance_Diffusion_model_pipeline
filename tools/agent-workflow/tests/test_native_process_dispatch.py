"""Process dispatch contracts with canaries at every OS boundary exercised here."""

from __future__ import annotations

import ctypes
import os
import sys
from ctypes import wintypes
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any, NoReturn, cast
from unittest.mock import Mock

import pm_invariants as pi
import pytest
from test_cli_worker_codex import cw

TOOLS = Path(__file__).resolve().parents[1]


def unexpected_os_call(*args: object, **kwargs: object) -> NoReturn:
    pytest.fail(f"unexpected OS call: {args!r} {kwargs!r}")


class PretendPosixOS:
    name = "posix"
    kill = staticmethod(unexpected_os_call)
    killpg = staticmethod(unexpected_os_call)

    def __getattr__(self, name: str) -> Any:
        return getattr(os, name)


def pretend_posix(module: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(module, "sys", SimpleNamespace(platform="linux", modules=sys.modules))
    monkeypatch.setattr(module, "os", PretendPosixOS())


@pytest.fixture
def slot(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(TOOLS))
    return cast(ModuleType, cw.sibling("test_slot"))


@pytest.mark.parametrize("pid", [-1, 0, None, True], ids=["negative", "zero", "overflow", "bool"])
def test_slot_invalid_pid_refuses_before_any_os_call(
    slot: ModuleType, monkeypatch: pytest.MonkeyPatch, pid: int | None
) -> None:
    pretend_posix(slot, monkeypatch)
    # On POSIX also present the opposite fake platform string.
    if not slot.NATIVE_WINDOWS:
        monkeypatch.setattr(slot, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(ctypes, "WinDLL", unexpected_os_call, raising=False)
    assert slot._alive(slot.PID_MAX + 1 if pid is None else pid) is False


@pytest.mark.skipif(not cw.NATIVE_WINDOWS, reason="native Windows PID width and query dispatch")
def test_slot_valid_pid_uses_native_query_despite_platform_strings(
    slot: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    pretend_posix(slot, monkeypatch)
    handle = 0x1_0000_0001

    def read_exit_code(queried: int, code: Any) -> int:
        assert queried == handle
        code._obj.value = slot.WINDOWS_STILL_ACTIVE
        return 1

    kernel = Mock()
    kernel.OpenProcess.return_value = handle
    kernel.GetExitCodeProcess.side_effect = read_exit_code
    monkeypatch.setattr(ctypes, "WinDLL", Mock(return_value=kernel))

    assert slot.PID_MAX == 2**32 - 1
    assert slot._alive(slot.PID_MAX) is True
    kernel.OpenProcess.assert_called_once_with(
        slot.WINDOWS_QUERY_LIMITED_INFORMATION, False, slot.PID_MAX
    )
    assert kernel.OpenProcess.restype is wintypes.HANDLE
    assert kernel.OpenProcess.argtypes == (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    assert kernel.GetExitCodeProcess.argtypes[0] is wintypes.HANDLE
    kernel.CloseHandle.assert_called_once_with(handle)


@pytest.mark.parametrize("handle", [0, 73], ids=["denied-open", "failed-exit-query"])
def test_slot_unknown_native_liveness_preserves_claim(
    slot: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, handle: int
) -> None:
    monkeypatch.setattr(slot, "NATIVE_WINDOWS", True)
    pretend_posix(slot, monkeypatch)
    kernel = Mock()
    kernel.OpenProcess.return_value = handle
    kernel.GetExitCodeProcess.return_value = 0
    monkeypatch.setattr(ctypes, "WinDLL", Mock(return_value=kernel), raising=False)
    monkeypatch.setattr(ctypes, "get_last_error", lambda: 5, raising=False)
    monkeypatch.setattr(slot, "SLOTS", tmp_path)

    claim = tmp_path / "slot-0.lock"
    claim.write_bytes(b"12345 2026-11-23T12:00:00 legacy\n")
    assert slot._alive(12345) is None
    initial = slot._inspect(claim)
    with cw.sibling("shared_file").locked(slot._namespace()):
        assert slot._reclaim(claim, 30) is False
    assert slot._inspect(claim) == initial
    if handle:
        assert kernel.CloseHandle.call_count == 2
    else:
        kernel.CloseHandle.assert_not_called()


@pytest.mark.parametrize("pid", [-1, 0, 2**32, True, "123", 1.5])
def test_worker_and_owned_tree_reject_invalid_pids_before_os_calls(
    monkeypatch: pytest.MonkeyPatch, pid: object
) -> None:
    tree = cw.sibling("owned_process_tree")
    pretend_posix(cw, monkeypatch)
    monkeypatch.setattr(cw, "process_state", unexpected_os_call)
    monkeypatch.setattr(ctypes, "WinDLL", unexpected_os_call, raising=False)

    assert cw.pid_alive(pid) is False
    assert cw.windows_process_start(pid) is None
    assert cw.posix_process_start(pid, None) is None
    assert cw.kill_tree(pid, 123.0) is False

    job = object.__new__(tree.WindowsJob)
    with pytest.raises(tree.TreeError, match="invalid job member PID"):
        job.retain(pid)
    monkeypatch.setattr(tree, "POSIX_OS", SimpleNamespace(getpgid=unexpected_os_call))
    group = tree.PosixGroup(SimpleNamespace(pid=pid), unexpected_os_call)
    with pytest.raises(tree.TreeError, match="invalid process-group identifier"):
        group.terminate()


def test_worker_identity_and_unowned_stop_use_native_fact(monkeypatch: pytest.MonkeyPatch) -> None:
    tree = cw.sibling("owned_process_tree")
    pretend_posix(cw, monkeypatch)
    monkeypatch.setattr(cw, "NATIVE_WINDOWS", True)
    windows_query = Mock(return_value=123.0)
    monkeypatch.setattr(cw, "windows_process_start", windows_query)
    monkeypatch.setattr(cw, "posix_process_start", unexpected_os_call)
    monkeypatch.setattr(cw, "kill_tree", unexpected_os_call)

    assert cw.process_start(12345) == 123.0
    windows_query.assert_called_once_with(12345)
    with pytest.raises(tree.TreeError, match="ownership"):
        cw.stop_worker(SimpleNamespace(pid=12345, kill=unexpected_os_call), 123.0)


def test_owned_tree_and_helper_use_native_fact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tree = cw.sibling("owned_process_tree")
    pretend_posix(tree, monkeypatch)
    monkeypatch.setattr(tree, "NATIVE_WINDOWS", True)
    monkeypatch.setattr(tree, "subprocess", SimpleNamespace(run=unexpected_os_call))
    owner = tree.OwnedTree(
        {}, tmp_path, tmp_path / "python", tmp_path / "wrapper", lambda *_: False
    )
    assert owner.native_windows is True
    assert owner.platform == tree.PLATFORM
    with pytest.raises(ValueError, match="requires a finite positive timeout"):
        tree.run(["inert"])


def test_native_authority_checks_windows_descriptor_with_pretend_posix_strings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    native = cw.sibling("native_authority")
    pretend_posix(native, monkeypatch)
    monkeypatch.setattr(native, "NATIVE_WINDOWS", True)
    descriptor = Mock(return_value="O:SYD:AI(A;;FRFX;;;SY)")
    monkeypatch.setattr(native, "windows_descriptor", descriptor)
    target = tmp_path / "inert.exe"

    native.protected_file(target, position="file", allowed={"S-1-5-18"}, workers=set())
    descriptor.assert_called_once_with(target)


def test_pm_process_inventory_uses_native_query_and_creation_flag(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pretend_posix(pi, monkeypatch)
    monkeypatch.setattr(pi, "NATIVE_WINDOWS", True)
    monkeypatch.setattr(pi, "shutil", SimpleNamespace(which=lambda _: "inert-powershell"))
    run = Mock(return_value=SimpleNamespace(returncode=0, stdout=b"inert-worker\n"))
    monkeypatch.setattr(pi, "subprocess", SimpleNamespace(run=run))

    assert pi.process_command_lines(17) == ["inert-worker"]
    assert run.call_args.args[0][0] == "inert-powershell"
    assert "Get-CimInstance Win32_Process" in run.call_args.args[0][-1]
    assert run.call_args.kwargs["creationflags"] == pi.spawn_flags().CREATE_NO_WINDOW
