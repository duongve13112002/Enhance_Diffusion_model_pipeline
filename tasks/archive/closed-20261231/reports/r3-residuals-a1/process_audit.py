"""Inspect and stop only pytest trees identified by this task's exact basetemp."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import psutil

ROOT = Path(__file__).resolve().parents[3]
SCRATCH = ROOT / ".tmp/r3-residuals-a1"


def main() -> None:
    tag = sys.argv[1]
    marker = str((SCRATCH / f"pytest-{tag}").resolve())
    owned = []
    if "--receipt" in sys.argv:
        receipt = json.loads(Path(__file__).with_name(f"{tag}-command.json").read_text(encoding="utf-8"))
        process = psutil.Process(receipt["pid"])
        assert process.cmdline()[1:] == receipt["argv"][1:]
        owned = [process]
    for process in psutil.process_iter(["pid", "name"]):
        if "--receipt" in sys.argv:
            break
        if process.info["name"].lower() != "python.exe":
            continue
        try:
            arguments = process.cmdline()
            if "--basetemp" not in arguments:
                continue
            value = arguments[arguments.index("--basetemp") + 1]
            candidate = Path(value).resolve()
            if not (
                candidate.is_relative_to(SCRATCH.resolve())
                if tag == "all"
                else str(candidate) == marker
            ):
                continue
            owned.append(process)
        except (psutil.Error, IndexError, OSError):
            continue
    report = []
    for process in owned:
        try:
            row = {
                "pid": process.pid,
                "ppid": process.ppid(),
                "status": process.status(),
                "cpu": list(process.cpu_times()),
                "threads": len(process.threads()),
            }
        except psutil.NoSuchProcess:
            continue
        if "--stop" in sys.argv:
            for child in reversed(process.children(recursive=True)):
                child.kill()
                child.wait(timeout=30)
            if process.is_running():
                try:
                    process.kill()
                except psutil.NoSuchProcess:
                    row["launcher_exited_during_stop"] = True
                process.wait(timeout=30)
            row["stopped"] = True
        report.append(row)
    Path(__file__).with_name(f"process-{tag}.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(report))


if __name__ == "__main__":
    main()
