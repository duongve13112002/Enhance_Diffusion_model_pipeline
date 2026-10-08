"""Offline spawned store peer; stdin/ stdout acknowledgements establish causal order."""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import time
from pathlib import Path

import image_correction
from image_correction.correction_jobs import (
    AutoReferencePurgeError,
    CorrectionArtifactKind,
    CorrectionJobStore,
    CorrectionStoreLimits,
)


def main() -> None:
    assert (
        Path(image_correction.__file__).resolve()
        == Path(os.environ["PYTHONPATH"]).resolve() / "image_correction/__init__.py"
    )
    assert sys.flags.no_user_site and sys.dont_write_bytecode
    setup = json.loads(sys.stdin.readline())
    store = CorrectionJobStore(
        setup["root"],
        setup["database"],
        setup["artifacts"],
        CorrectionStoreLimits.model_validate(setup["limits"]),
    )
    print("ready", flush=True)
    for line in sys.stdin:
        action = line.strip()
        started = time.perf_counter()
        if action == "timed-write":
            print("attempt", flush=True)
        if action == "quit":
            return
        if action == "crash-b":
            with store._handoff_reservation():
                print("B", flush=True)
                assert sys.stdin.readline().strip() == "exit"
                os._exit(23)
        if action == "hold-b":
            with store._handoff_reservation():
                print("B", flush=True)
                assert sys.stdin.readline().strip() == "release-b"
            print("released", flush=True)
            continue
        try:
            if action == "purge":
                store.purge_auto_reference_images("job-1", reason="rights_revoked")
            elif action == "locked-purge":
                # Caller owns U in production; this synthetic writer probe targets D only.
                store._purge_auto_reference_images_locked("job-1", reason="rights_revoked")
            elif action in ("write", "timed-write"):
                store.add_artifact(
                    "job-1", CorrectionArtifactKind.AUTO_REFERENCE_REPLY, "text/plain", b"peer"
                )
            elif action == "cancel":
                job = store.get_job("job-1")
                assert job is not None
                store.request_cancel("job-1", expected_etag=job.etag)
            elif action.startswith("parent-cancel:"):
                # Terminal NEEDS_REVIEW ignores request_cancel. Isolate the parent
                # predicate with a test-only row mutation through the real writer.
                with store._write_transaction() as connection:
                    connection.execute(
                        "UPDATE correction_jobs SET cancel_requested = 1 WHERE job_id = ?",
                        (action.removeprefix("parent-cancel:"),),
                    )
            else:
                raise AssertionError("unknown peer action")
            print(
                json.dumps({"outcome": "committed", "seconds": time.perf_counter() - started})
                if action == "timed-write"
                else "committed",
                flush=True,
            )
        except AutoReferencePurgeError:
            assert store.auto_reference_purge_state("job-1") != "none"
            print("revoked_drain_incomplete", flush=True)
        except sqlite3.OperationalError as error:
            assert error.sqlite_errorcode & 0xFF == sqlite3.SQLITE_BUSY
            print("busy", flush=True)
        except Exception as error:
            if getattr(error, "reason_code", None) != "not_committed":
                raise
            print("not_committed", flush=True)


if __name__ == "__main__":
    main()
