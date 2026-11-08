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
    owner = object.__new__(tree.CommandOwner)
    owner.worker = {"cwd": str(Path(kwargs.get("cwd") or Path.cwd()).resolve())}
    owner.group, owner.empty, owner.exit_verified, owner.exit_error = job, False, False, None
    token = "test-sleeper/" + uuid.uuid4().hex

    def stop():
        if owner.exit_error is not None:
            raise tree.TreeError(
                "previous sleeper cleanup failed; ownership retained"
            ) from owner.exit_error
        if owner.empty:
            return
        deadline = time.monotonic() + 3
        try:
            if proc is not None:
                if assigned:
                    job.terminate(deadline)
                else:
                    proc.kill()
                proc.wait(timeout=max(0, deadline - time.monotonic()))
            job.drain(deadline)
            owner.exit_verified = True
            job.close()
            owner.empty = True
        except BaseException as exit_error:
            owner.exit_error = exit_error
            owner.proc, owner.assigned = proc, assigned
            tree.PENDING[token] = owner
            try:
                job.stop_monitor(deadline)
            except BaseException as monitor_error:
                exit_error.add_note("secondary collector failure: " + type(monitor_error).__name__)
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
