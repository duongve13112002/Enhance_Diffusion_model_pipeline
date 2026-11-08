"""Test-owned sleepers use the same pre-execution containment as worker startup."""

import subprocess
import sys
import time
import uuid
from pathlib import Path


def spawn(cw, command, **kwargs):
    if sys.platform != "win32":
        return subprocess.Popen(command, start_new_session=True, **kwargs)
    tree = cw.sibling("owned_process_tree")
    job = tree.WindowsJob()
    proc, assigned = None, False

    def stop():
        deadline = time.monotonic() + 3
        if job.handle is not None:
            try:
                if proc is not None:
                    if assigned:
                        job.terminate(deadline)
                    else:
                        proc.kill()
                    proc.wait(timeout=max(0, deadline - time.monotonic()))
                job.drain(deadline)
                job.close()
            except BaseException:
                owner = object.__new__(tree.CommandOwner)
                owner.worker = {"cwd": str(Path(kwargs.get("cwd") or Path.cwd()).resolve())}
                owner.group, owner.empty, owner.proc, owner.assigned = job, False, proc, assigned
                tree.PENDING["test-sleeper/" + uuid.uuid4().hex] = owner
                job.stop_monitor(deadline)
                raise

    try:
        proc = subprocess.Popen(command, **tree.suspended_options(kwargs))
        job.assign(proc)
        assigned = True
        job.resume(proc)
    except BaseException:
        stop()
        raise
    proc._owned_stop = stop
    return proc


def stop(cw, proc):
    cw.stop_worker(proc, cw.own_start(proc.pid))
    proc.wait(timeout=3)
