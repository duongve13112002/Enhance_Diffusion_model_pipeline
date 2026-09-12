"""Private fixed-entrypoint editor child: one batch, one result, then exit."""

from __future__ import annotations

import argparse
import json
import os
import sys
from contextlib import suppress
from pathlib import Path
from typing import BinaryIO

from .sam3_process_ownership import establish_linux_parent_death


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
    wire_fd = os.dup(sys.stdout.fileno())
    os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
    with os.fdopen(wire_fd, "wb", buffering=0) as wire:
        return _run_generation(arguments.launch, arguments.generation, sys.stdin.buffer, wire)


def _run_generation(launch_json: str, generation: int, source: BinaryIO, wire: BinaryIO) -> int:
    """Run one trusted generation with injectable streams for CPU contract tests."""

    from .editor_process import EditorProcessConfig, project_editor_python
    from .editor_worker_protocol import (
        envelope,
        parse_requests,
        read_frame,
        result_payload,
        write_frame,
    )
    from .local_editor import (
        EditorBackendRegistry,
        EditorWorkItem,
        SdxlBackendConfig,
        SdxlDiffusersBackend,
    )

    registry = None
    frame_limit = 128 * 1024 * 1024
    try:
        launch = json.loads(launch_json)
        if set(launch) != {
            "project_root",
            "backend",
            "max_image_bytes",
            "max_request_body_bytes",
            "max_frame_bytes",
            "max_output_bytes",
            "max_batch_size",
            "request_timeout_seconds",
            "shutdown_seconds",
            "kill_seconds",
            "cpu_threads",
        }:
            raise ValueError("invalid trusted editor worker launch")
        root = Path(launch["project_root"]).resolve(strict=True)
        if (
            Path(sys.prefix).resolve() != (root / ".venv").resolve()
            or sys.prefix == sys.base_prefix
        ):
            raise ValueError("editor worker interpreter is not the project virtual environment")
        project_editor_python(root)
        raw_backend = launch["backend"]
        raw_backend["project_root"] = root
        raw_backend["snapshot_path"] = Path(raw_backend["snapshot_path"])
        config = EditorProcessConfig(
            project_root=root,
            backend=SdxlBackendConfig(**raw_backend),
            max_image_bytes=launch["max_image_bytes"],
            max_request_body_bytes=launch["max_request_body_bytes"],
            max_frame_bytes=launch["max_frame_bytes"],
            max_output_bytes=launch["max_output_bytes"],
            max_batch_size=launch["max_batch_size"],
            request_timeout_seconds=launch["request_timeout_seconds"],
            shutdown_seconds=launch["shutdown_seconds"],
            kill_seconds=launch["kill_seconds"],
            cpu_threads=launch["cpu_threads"],
        )
        frame_limit = config.max_frame_bytes
        requests = parse_requests(
            read_frame(source, frame_limit),
            generation,
            max_image_bytes=config.max_image_bytes,
            max_request_body_bytes=config.max_request_body_bytes,
        )
        if len(requests) > config.max_batch_size:
            raise ValueError("editor worker batch exceeds its trusted capacity")
        import torch

        torch.set_num_threads(config.cpu_threads)
        torch.set_num_interop_threads(config.cpu_threads)
        registry = EditorBackendRegistry()
        registry.register(SdxlDiffusersBackend(config.backend))
        results = registry.edit_batch(tuple(EditorWorkItem(request) for request in requests))
        write_frame(wire, result_payload(results, generation), frame_limit)
        return 0
    except Exception as error:
        code = getattr(error, "code", "runtime_failed")
        if isinstance(error, MemoryError):
            code = "out_of_memory"
        if code not in {"setup_required", "out_of_memory", "deadline_exceeded"}:
            code = "runtime_failed"
        with suppress(OSError, RuntimeError, ValueError):
            write_frame(wire, envelope(generation, "error", code=code), frame_limit)
        return 1
    finally:
        if registry is not None:
            with suppress(Exception):
                registry.unload()


if __name__ == "__main__":
    raise SystemExit(main())
