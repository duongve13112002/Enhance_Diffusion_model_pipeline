"""Private fixed-entrypoint compute child: one batch, one result, then process exit."""

from __future__ import annotations

import argparse
import os
import sys
from contextlib import suppress
from pathlib import Path
from typing import BinaryIO

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded

from .sam3_process_ownership import establish_linux_parent_death
from .wait_limits import bounded_int32


class WorkerSetupError(RuntimeError):
    """The child cannot run this launch (reported as ``setup_required``)."""

    code = "setup_required"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--parent-pid", type=int, required=True)
    parser.add_argument("--generation", type=int, required=True)
    parser.add_argument("--launch", required=True)
    arguments = parser.parse_args()
    if sys.platform == "linux":
        establish_linux_parent_death(arguments.parent_pid)
    elif sys.platform != "win32":
        return 2

    # Reserve a private binary channel before any runtime import. Native and Python
    # stdout thereafter both point at the owned log rather than corrupting IPC.
    wire_fd = os.dup(sys.stdout.fileno())
    os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
    with os.fdopen(wire_fd, "wb", buffering=0) as wire:
        return _run_generation(arguments.launch, arguments.generation, sys.stdin.buffer, wire)


def _run_generation(launch_json: str, generation: int, source: BinaryIO, wire: BinaryIO) -> int:
    """Execute one framed generation; streams are injectable only for CPU contract tests."""

    from .process_memory import ProcessMemoryError, cuda_memory_facts, process_resident_bytes
    from .sam3_worker_protocol import (
        WorkerResidencyReport,
        bounded_responses,
        envelope,
        failure_diagnostic,
        parse_batch,
        read_frame,
        read_frame_or_eof,
        report_frame,
        write_frame,
    )

    adapter = None
    frame_limit = 128 * 1024 * 1024
    try:
        launch = loads_bounded(launch_json, max_depth=MAX_STORED_JSON_DEPTH)
        if set(launch) != {
            "project_root",
            "package_root",
            "adapter",
            "max_image_bytes",
            "max_frame_bytes",
            "max_response_bytes",
            "cpu_threads",
            "startup_timeout_seconds",
            "request_timeout_seconds",
            "persistent",
        }:
            raise ValueError("invalid trusted worker launch")
        persistent = launch["persistent"]
        if type(persistent) is not bool:
            raise ValueError("invalid trusted worker launch")
        root = Path(launch["project_root"]).resolve(strict=True)
        if (
            Path(sys.prefix).resolve() != (root / ".venv").resolve()
            or sys.prefix == sys.base_prefix
        ):
            raise ValueError("worker interpreter is not the project virtual environment")
        # The parent's code, not the venv's editable install of another source tree.
        if Path(__file__).resolve().parents[1] != Path(launch["package_root"]).resolve():
            raise WorkerSetupError("worker imports another image_correction than its parent")
        from .sam3_adapter import Sam3Adapter, Sam3AdapterConfig
        from .sam3_process import Sam3ProcessConfig, project_python

        project_python(root)
        raw_adapter = launch["adapter"]
        if raw_adapter.get("max_response_bytes") != launch["max_response_bytes"]:
            raise ValueError("worker adapter and IPC response budgets differ")
        raw_adapter["snapshot_path"] = Path(raw_adapter["snapshot_path"])
        config = Sam3ProcessConfig(
            project_root=root,
            adapter=Sam3AdapterConfig(**raw_adapter),
            max_image_bytes=launch["max_image_bytes"],
            max_frame_bytes=launch["max_frame_bytes"],
            max_response_bytes=launch["max_response_bytes"],
            cpu_threads=launch["cpu_threads"],
            startup_timeout_seconds=launch["startup_timeout_seconds"],
            request_timeout_seconds=launch["request_timeout_seconds"],
        )
        frame_limit = config.max_frame_bytes
        # Windows job assignment precedes this frame. EOF here exits before Torch.
        payload = read_frame(source, frame_limit)
        items = parse_batch(payload, generation, config.max_image_bytes)
        from .resources import initialize_owned_torch_precision

        initialize_owned_torch_precision((config.adapter.allow_tf32,), "sam3_worker")
        import torch

        torch.set_num_threads(bounded_int32(config.cpu_threads))
        torch.set_num_interop_threads(bounded_int32(config.cpu_threads))
        adapter = Sam3Adapter(config.adapter)
        # Import, weight load and device placement are complete: the parent's startup
        # deadline ends here and its inference deadline begins.
        adapter.load()

        def measure() -> WorkerResidencyReport | None:
            # A worker that cannot measure itself reports nothing; its parent then
            # refuses to keep it warm (fail closed).
            try:
                cuda = cuda_memory_facts(torch, config.adapter.device)
                rss = process_resident_bytes()
            except ProcessMemoryError:
                return None
            return WorkerResidencyReport(rss, *(cuda if cuda is not None else (None,) * 3))

        write_frame(wire, envelope(generation, "ready"), frame_limit)
        if persistent:
            write_frame(wire, report_frame(generation, measure()), frame_limit)
        response_budget = config.max_response_bytes
        if response_budget is None:
            raise RuntimeError("worker response budget was not normalized")
        while True:
            responses = bounded_responses(
                adapter.process_batch(items),
                generation=generation,
                max_response_bytes=response_budget,
            )
            result = envelope(
                generation,
                "result",
                responses=[response.model_dump(mode="json") for response in responses],
            )
            write_frame(wire, result, frame_limit)
            if not persistent:
                return 0
            write_frame(wire, report_frame(generation, measure()), frame_limit)
            # A persistent worker serves batches until its parent closes the pipe.
            follow_up = read_frame_or_eof(source, frame_limit)
            if follow_up is None:
                return 0
            items = parse_batch(follow_up, generation, config.max_image_bytes)
    except Exception as error:
        code = getattr(error, "code", "runtime_failed")
        if isinstance(error, MemoryError):
            code = "out_of_memory"
        if code not in {"setup_required", "out_of_memory", "unsupported_precision_baseline"}:
            code = "runtime_failed"
        diagnostic = failure_diagnostic(error)
        # The owned log names the failure (class and code names only, no message or payload).
        with suppress(OSError, ValueError):
            print(f"sam3_worker_failed code={code} error={diagnostic}", file=sys.stderr, flush=True)
        with suppress(OSError, RuntimeError, ValueError):
            write_frame(
                wire, envelope(generation, "error", code=code, diagnostic=diagnostic), frame_limit
            )
        return 1
    finally:
        if adapter is not None:
            adapter.unload()


if __name__ == "__main__":
    raise SystemExit(main())
