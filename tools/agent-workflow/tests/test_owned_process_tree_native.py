"""Explicit PM-host qualification; no real provider/CLI, only owned inert Python."""

from __future__ import annotations

import ctypes
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
from fake_launcher_tree import identity, reap_handles, retain
from test_owned_process_tree import tree


@pytest.mark.skipif(
    sys.platform != "win32" or os.environ.get("AGY_HOST_TREE_QUALIFICATION") != "1",
    reason="PM host qualification explicitly enabled outside sandbox",
)
def test_native_launcher_two_levels_all_exit_before_job_release(tmp_path):
    fixture = Path(__file__).with_name("fake_launcher_tree.py")
    handles = []
    worker = {"session_id": "host-two-level-launcher", "cwd": str(tmp_path)}
    controller = tree.OwnedTree(
        worker, tmp_path / "owners", Path(sys.executable), fixture, lambda *args: True
    )
    records = tmp_path / "records"
    records.mkdir()
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.TerminateProcess.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    try:
        controller.start_direct(
            [
                sys.executable,
                "-I",
                "-B",
                str(fixture),
                str(records),
                "--depth",
                "2",
                "--seconds",
                "30",
            ],
            {"stdin": subprocess.DEVNULL},
            lambda *args: None,
            cleanup_timeout_seconds=3,
        )
        deadline = time.monotonic() + 10
        while len(list(records.glob("*.json"))) < 6 and time.monotonic() < deadline:
            time.sleep(0.01)
        assert len(list(records.glob("*.json"))) == 6, "launcher/base-interpreter chain not ready"
        for receipt in records.glob("*.json"):
            row = json.loads(receipt.read_text("utf8"))
            handle = retain(row["pid"])
            handles.append(handle)
            assert identity(handle) == row["created_filetime"]
            member = ctypes.c_int32()
            assert controller.group.kernel.IsProcessInJob(
                handle, controller.group.handle, ctypes.byref(member)
            )
            assert member.value, row
        controller.finish(3, None, False)
        assert all(kernel.WaitForSingleObject(handle, 0) == 0 for handle in handles)
        assert worker["_owned_process_exit"] is True
    finally:
        try:
            if controller.group is not None and not controller.empty:
                controller.finish(3, None, False)
        finally:
            primary_failure = sys.exc_info()[0] is not None
            diagnostics = reap_handles(handles, kernel)
            (tmp_path / "native-cleanup.json").write_text(json.dumps(diagnostics), encoding="utf8")
            if not primary_failure:
                assert all(
                    row.get("wait_result") == 0 and "close_exception" not in row
                    for row in diagnostics
                ), diagnostics
