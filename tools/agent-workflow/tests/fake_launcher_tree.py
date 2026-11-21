"""Inert host fixture: venv launcher -> base Python, repeated for two child levels."""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import subprocess
import sys
import time
from pathlib import Path


def identity(handle):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetProcessTimes.argtypes = [ctypes.c_void_p, *[ctypes.POINTER(ctypes.c_uint64)] * 4]
    stamps = [ctypes.c_uint64() for _ in range(4)]
    if not kernel.GetProcessTimes(handle, *(ctypes.byref(stamp) for stamp in stamps)):
        raise OSError("fixture GetProcessTimes failed")
    return stamps[0].value


def retain(pid):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int32, ctypes.c_uint32]
    kernel.OpenProcess.restype = ctypes.c_void_p
    handle = kernel.OpenProcess(0x101001, False, pid)  # query, synchronize, terminate
    if not handle:
        raise OSError("fixture OpenProcess failed")
    return handle


def close(handle):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    if not kernel.CloseHandle(handle):
        raise OSError("fixture CloseHandle failed")


def reap_handles(handles, kernel, *, closer=close, seconds=3, clock=time.monotonic):
    """Record termination races, wait independently, and close the entire handle set."""
    deadline, rows = clock() + seconds, []
    for handle in handles:
        row = {"handle": int(handle)}
        rows.append(row)
        try:
            if kernel.WaitForSingleObject(handle, 0) != 0:
                row["terminate_result"] = int(kernel.TerminateProcess(handle, 1))
                row["terminate_last_error"] = int(kernel.GetLastError())
        except BaseException as exc:
            row["terminate_exception"] = type(exc).__name__
        try:
            row["wait_result"] = int(
                kernel.WaitForSingleObject(
                    handle, max(0, min(0xFFFFFFFE, int((deadline - clock()) * 1000)))
                )
            )
        except BaseException as exc:
            row["wait_exception"] = type(exc).__name__
        finally:
            try:
                closer(handle)
            except BaseException as exc:
                row["close_exception"] = type(exc).__name__
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--depth", type=int, required=True)
    parser.add_argument("--seconds", type=float, required=True)
    args = parser.parse_args()
    for pid in (os.getpid(), os.getppid()):
        handle = retain(pid)
        try:
            body = {"pid": pid, "created_filetime": identity(handle)}
            temporary = args.directory / f"{pid}.tmp"
            temporary.write_text(json.dumps(body), encoding="utf8")
            temporary.replace(args.directory / f"{pid}.json")
        finally:
            close(handle)
    if args.depth:
        subprocess.Popen(
            [
                sys.executable,
                "-I",
                "-B",
                __file__,
                str(args.directory),
                "--depth",
                str(args.depth - 1),
                "--seconds",
                str(args.seconds),
            ]
        )
    time.sleep(args.seconds)


if __name__ == "__main__":
    main()
