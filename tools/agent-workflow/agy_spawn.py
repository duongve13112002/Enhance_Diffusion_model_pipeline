"""Host-owned Windows job gate: no worker process exists before the go byte."""

from __future__ import annotations

import argparse
import subprocess
import sys

# Wire token between the host and its trusted wrapper, never model input.
GO = b"\x01"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    command = args.command
    if command[:1] == ["--"]:
        command = command[1:]
    if not command:
        parser.error("a native worker command is required")
    if sys.stdin.buffer.read(1) != GO:
        return 1
    # No breakaway flag: every child inherits the already assigned host job.
    return subprocess.call(command, stdin=subprocess.DEVNULL)


if __name__ == "__main__":
    raise SystemExit(main())
