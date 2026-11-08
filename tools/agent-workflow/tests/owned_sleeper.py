"""Test-owned sleepers use the same pre-execution containment as worker startup."""

import subprocess
import sys
import time


def spawn(cw, command, **kwargs):
    if sys.platform != "win32":
        return subprocess.Popen(command, start_new_session=True, **kwargs)
    tree = cw.sibling("owned_process_tree")
    job = tree.WindowsJob()
    proc, assigned = None, False
    try:
        proc = subprocess.Popen(command, **tree.suspended_options(kwargs))
        job.assign(proc)
        assigned = True
        job.resume(proc)
    except BaseException:
        if proc is not None:
            if assigned:
                job.terminate()
            else:
                proc.kill()
            proc.wait(timeout=3)
            job.drain(time.monotonic() + 3)
        job.close()
        raise

    def stop():
        if job.handle is not None:
            job.terminate()
            proc.wait(timeout=3)
            job.drain(time.monotonic() + 3)
            job.close()

    proc._owned_stop = stop
    return proc


def stop(cw, proc):
    cw.stop_worker(proc, cw.own_start(proc.pid))
    proc.wait(timeout=3)
