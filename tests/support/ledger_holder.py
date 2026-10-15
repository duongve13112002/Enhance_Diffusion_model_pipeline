"""Labelled test process: one GPU lease holder of the real ``gpu_lease`` code (B2 tests).

Usage: ``ledger_holder.py <directory> <mode> <label> <timeout> <gpu:need:total:capacity>...``
where ``mode`` is ``budgeted``, ``host_lease`` or ``dedicated``. The process takes one lease
through ``GpuLeaseManager`` and prints one JSON line: ``{"state": "held"}``, ``"timeout"``,
``"conflict"`` or ``"ledger_error"``. While holding, it waits for ``release`` (release and
print ``"released"``) or ``inherit`` (Linux: start a child that inherits the lease
descriptors, print its pid, then release; the child keeps the lock until it is killed). It
never touches a GPU.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from image_correction.gpu_lease import (
    GpuLeaseConflictError,
    GpuLeaseManager,
    GpuLeasePolicy,
    GpuLeaseTimeoutError,
    GpuLedgerError,
)
from image_correction.gpu_ledger import BudgetedClaim, GpuCapacity


def _say(**fields: object) -> None:
    print(json.dumps(fields), flush=True)


def main(argv: list[str]) -> int:
    directory, mode, label, timeout = Path(argv[0]), argv[1], argv[2], float(argv[3])
    gpus: list[int] = []
    needs: dict[int, int] = {}
    capacity: dict[int, GpuCapacity] = {}
    for spec in argv[4:]:
        gpu, need, total, cap = (int(part) for part in spec.split(":"))
        gpus.append(gpu)
        needs[gpu] = need
        capacity[gpu] = GpuCapacity(total, cap)
    budget = BudgetedClaim(needs, capacity) if mode == "budgeted" else None
    policy = GpuLeasePolicy(
        mode,  # type: ignore[arg-type]
        directory,
        None if mode == "dedicated" else timeout,
        label=label,
        budget=budget,
    )
    manager = GpuLeaseManager(policy, poll_seconds=0.02)
    try:
        lease = manager.acquire(gpus)
    except GpuLeaseTimeoutError:
        _say(state="timeout")
        return 0
    except GpuLeaseConflictError:
        _say(state="conflict")
        return 0
    except GpuLedgerError:
        _say(state="ledger_error")
        return 0
    _say(state="held")
    command = sys.stdin.readline().strip()
    if command == "inherit":
        descriptors = lease.inheritable_descriptors()
        child = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(600)"], pass_fds=descriptors
        )
        lease.release()
        _say(state="inherited", pid=child.pid)
        sys.stdin.readline()
        return 0
    lease.release()
    _say(state="released")
    # Keep the process alive until told to exit, so a released holder is not also a dead one.
    sys.stdin.readline()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
