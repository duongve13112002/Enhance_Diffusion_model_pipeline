"""Explicit CPU process double; never selected by production configuration."""

from __future__ import annotations

import argparse
import os
import signal
import sys
import time
from pathlib import Path

from image_correction.sam3_contracts import SamProvenance, SamQueryResult, SamResponse
from image_correction.sam3_process_ownership import establish_linux_parent_death
from image_correction.sam3_worker_protocol import (
    WorkerResidencyReport,
    encode_frame,
    envelope,
    parse_batch,
    read_frame,
    read_frame_or_eof,
    report_frame,
)


def _write_ready(generation: int) -> None:
    sys.stdout.buffer.write(encode_frame(envelope(generation, "ready"), 1024 * 1024))
    sys.stdout.buffer.flush()


def _responses(items: tuple) -> list[dict]:
    return [
        SamResponse(
            request_id=item.request.request_id,
            image_id=item.request.image_id,
            results=tuple(
                SamQueryResult(query_id=query.query_id, status="not_detected")
                for query in item.request.queries
            ),
            provenance=SamProvenance(
                tf32={
                    "requested_allow_tf32": False,
                    "cuda_matmul_allow_tf32": False,
                    "cudnn_allow_tf32": False,
                    "cuda_matmul_fp32_tf32": False,
                    "cpu_mkldnn_untouched": True,
                },
                model_revision="3c879f39826c281e95690f02c7821c4de09afae7",
                transformers_version="5.17.0",
                device="cpu",
                dtype="float32",
            ),
        ).model_dump(mode="json")
        for item in items
    ]


def _write(payload: dict) -> None:
    sys.stdout.buffer.write(encode_frame(payload, 1024 * 1024))
    sys.stdout.buffer.flush()


def _serve_persistent(generation: int, mode: str) -> None:
    """Resident-child double: ready, report, then (result, report) per batch until EOF."""

    report = None
    if mode != "persistent_unmeasured":
        report = WorkerResidencyReport(48 * 1024 * 1024, None, None, None)
    _write(envelope(generation, "ready"))
    _write(report_frame(generation, report))
    served = 0
    while True:
        payload = read_frame_or_eof(sys.stdin.buffer, 1024 * 1024)
        if payload is None:
            return
        items = parse_batch(payload, generation, 1024 * 1024)
        served += 1
        if mode == "persistent_crash_second" and served == 2:
            os._exit(9)
        if mode == "persistent_hang_second" and served == 2:
            if sys.platform == "linux":
                signal.signal(signal.SIGTERM, signal.SIG_IGN)
            while True:
                time.sleep(1)
        _write(envelope(generation, "result", responses=_responses(items)))
        _write(report_frame(generation, report))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", required=True)
    parser.add_argument("--generation", type=int, required=True)
    parser.add_argument("--parent-pid", type=int, required=True)
    arguments = parser.parse_args()
    if sys.platform == "linux":
        establish_linux_parent_death(arguments.parent_pid)
    root = Path.cwd().resolve()
    for name in (
        "TEMP",
        "TMP",
        "TMPDIR",
        "HF_HOME",
        "HF_HUB_CACHE",
        "HF_XET_CACHE",
        "TORCH_HOME",
        "XDG_CACHE_HOME",
        "CUDA_CACHE_PATH",
        "PYTHONPYCACHEPREFIX",
        "HOME",
        "USERPROFILE",
        "APPDATA",
        "LOCALAPPDATA",
        "TRITON_CACHE_DIR",
        "TORCHINDUCTOR_CACHE_DIR",
    ):
        assert Path(os.environ[name]).resolve().is_relative_to(root)
    assert os.environ["HF_HUB_OFFLINE"] == "1"
    assert os.environ["TRANSFORMERS_OFFLINE"] == "1"
    assert "HF_TOKEN" not in os.environ
    assert "OPENAI_API_KEY" not in os.environ
    assert "torch" not in sys.modules and "transformers" not in sys.modules
    allocation = bytearray(32 * 1024 * 1024)
    allocation[::4096] = b"x" * (len(allocation) // 4096)
    if arguments.mode.startswith("persistent"):
        _serve_persistent(arguments.generation, arguments.mode)
        return
    payload = read_frame(sys.stdin.buffer, 1024 * 1024)
    items = parse_batch(payload, arguments.generation, 1024 * 1024)
    if arguments.mode == "crash":
        os._exit(7)
    if arguments.mode == "malformed":
        sys.stdout.buffer.write(b"BAD!")
        sys.stdout.buffer.flush()
        return
    if arguments.mode == "oom":
        sys.stdout.buffer.write(
            encode_frame(
                envelope(
                    arguments.generation,
                    "error",
                    code="out_of_memory",
                    diagnostic="Sam3AdapterError:out_of_memory",
                ),
                1024 * 1024,
            )
        )
        sys.stdout.buffer.flush()
        return
    if arguments.mode in {"hang", "hang_startup"}:
        if arguments.mode == "hang":
            # Readiness precedes the hang: the inference deadline, not startup, applies.
            _write_ready(arguments.generation)
        if sys.platform == "linux":
            signal.signal(signal.SIGTERM, signal.SIG_IGN)
        while True:
            time.sleep(1)
    if arguments.mode != "result_without_ready":
        _write_ready(arguments.generation)
    if arguments.mode == "slow":
        time.sleep(0.25)
    responses = _responses(items)
    sys.stdout.buffer.write(
        encode_frame(envelope(arguments.generation, "result", responses=responses), 1024 * 1024)
    )
    sys.stdout.buffer.flush()
    if arguments.mode == "trailing":
        sys.stdout.buffer.write(b"unexpected")
        sys.stdout.buffer.flush()
    if arguments.mode == "hang_after_response":
        if sys.platform == "linux":
            signal.signal(signal.SIGTERM, signal.SIG_IGN)
        while True:
            time.sleep(1)


if __name__ == "__main__":
    main()
