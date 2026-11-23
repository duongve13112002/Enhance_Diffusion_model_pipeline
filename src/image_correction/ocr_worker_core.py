"""Shared frame loop of the OCR reader workers (``ocr-worker-1``), run inside a reader venv.

Loaded by path by ``ocr_worker_surya.py`` and ``ocr_worker_paddle.py`` after they register
``ocr_worker_wire`` in ``sys.modules``. It imports neither ``image_correction``, FastAPI nor
Pydantic: a reader venv holds only the reader's own pinned libraries. Everything a worker
needs arrives in the ``init`` frame; standard output belongs to the frame protocol alone
(file descriptor 1 is redirected to standard error for every library print).
"""

from __future__ import annotations

import base64
import contextlib
import gc
import importlib.metadata
import io
import os
import sys
import traceback
from typing import Any, BinaryIO, Protocol

# The worker scripts register ``ocr_worker_wire`` before they load this module by path.
wire: Any = sys.modules["ocr_worker_wire"]
# The same launchers load the stdlib-only native limits by sibling file path.
wait_limits: Any = sys.modules["wait_limits"]
bounded_int32 = wait_limits.bounded_int32

# Protocol-bound: exact ``init`` configuration keys and their parent-checked types.
INIT_KEYS = frozenset(
    {
        "reader",
        "device",
        "gpu_id",
        "dtype",
        "attention",
        "weights",
        "cap_bytes",
        "reserve_bytes",
        "cpu_threads",
        "runtime",
        "settings",
    }
)


class WorkerFailure(Exception):  # noqa: N818 - the protocol names the outcome, not an error type
    """A fixed worker error code; the message is for standard error only."""

    def __init__(self, code: str, detail: str = "") -> None:
        if code not in wire.WORKER_ERROR_CODES:
            raise ValueError("unknown worker error code")
        super().__init__(detail or code)
        self.code = code


class Adapter(Protocol):
    def report(self) -> dict[str, Any]: ...

    def run(self, images: list[Any]) -> list[dict[str, Any]]: ...

    def close(self) -> None: ...


def claim_stdout() -> BinaryIO:
    """Keep the original standard output for frames; send fd 1 to standard error."""
    sys.stdout.flush()
    frame_fd = os.dup(1)
    os.dup2(2, 1)
    if sys.platform == "win32":
        import msvcrt

        msvcrt.setmode(frame_fd, os.O_BINARY)
        msvcrt.setmode(0, os.O_BINARY)
    sys.stdout = sys.stderr
    return os.fdopen(frame_fd, "wb")


def check_init(config: dict[str, Any]) -> None:
    ints = ("cap_bytes", "reserve_bytes", "cpu_threads")
    if (
        set(config) != INIT_KEYS
        or config["device"] not in {"cpu", "cuda"}
        or any(type(config[key]) is not int or config[key] < 0 for key in ints)
        or not 1 <= config["cpu_threads"] <= wait_limits.INT32_MAX
        or (config["device"] == "cuda") != (type(config["gpu_id"]) is int)
        or (config["device"] == "cuda" and config["cap_bytes"] < 1)
        or not isinstance(config["weights"], list)
        or not all(isinstance(item, str) for item in config["weights"])
        or not isinstance(config["runtime"], list)
        or not isinstance(config["settings"], dict)
    ):
        raise WorkerFailure("setup_refused", "init configuration is invalid")


def check_runtime(expected: list[Any]) -> dict[str, str]:
    found: dict[str, str] = {}
    for item in expected:
        if not isinstance(item, list) or len(item) != 2:
            raise WorkerFailure("setup_refused", "runtime pin is malformed")
        name, version = item
        try:
            installed = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            raise WorkerFailure("runtime_incompatible", f"{name} is not installed") from None
        # A local version label (``+cu130``) names the build, not the release.
        if installed.split("+", 1)[0] != version:
            raise WorkerFailure("runtime_incompatible", f"{name} {installed} != {version}")
        found[name] = installed
    return found


def device_admits(cap: int, reserve: int, free: int, total: int) -> bool:
    """Whether one worker with allocator cap ``cap`` and ``reserve`` may start now.

    A stdlib copy of ``resource_admission.allocator_fraction`` plus ``admit_free`` (this venv
    has no ``image_correction``); the front re-decides with those functions and a property
    test pins the two rules together (B2 F-S4).
    """
    return cap + reserve <= total and free >= cap + reserve


def prepare_device(config: dict[str, Any]) -> dict[str, Any]:
    """Pin the device, cap the allocator and refuse a GPU that cannot hold the budget."""
    threads = config["cpu_threads"]
    if type(threads) is not int or not 1 <= threads <= wait_limits.INT32_MAX:
        raise WorkerFailure("setup_refused", "cpu_threads does not fit the positive native C int")

    import torch

    torch.set_num_threads(bounded_int32(threads))
    if config["device"] == "cpu":
        return {"device": "cpu", "cap_bytes": 0}
    gpu = config["gpu_id"]
    if not torch.cuda.is_available() or gpu >= torch.cuda.device_count():
        raise WorkerFailure("device_unavailable", f"cuda:{gpu} is not available")
    torch.cuda.set_device(gpu)
    free, total = torch.cuda.mem_get_info(gpu)
    cap, reserve = config["cap_bytes"], config["reserve_bytes"]
    if not device_admits(cap, reserve, free, total):
        raise WorkerFailure("resource_unavailable", f"free {free} < cap {cap} + reserve {reserve}")
    torch.cuda.set_per_process_memory_fraction(cap / total, gpu)
    torch.cuda.reset_peak_memory_stats(gpu)
    return {
        "device": f"cuda:{gpu} {torch.cuda.get_device_name(gpu)}",
        "cap_bytes": cap,
        "total_bytes": total,
        "free_bytes": free,
    }


def reset_peak(config: dict[str, Any]) -> None:
    """Start each batch with a fresh peak so one over-budget batch cannot fail its successors."""
    if config["device"] != "cuda":
        return
    import torch

    torch.cuda.reset_peak_memory_stats(config["gpu_id"])


def check_peak(config: dict[str, Any]) -> None:
    """Fail the batch when the measured peak crossed the budget the allocator should enforce."""
    if config["device"] != "cuda":
        return
    import torch

    peak = torch.cuda.max_memory_allocated(config["gpu_id"])
    if peak > config["cap_bytes"]:
        raise WorkerFailure("resource_unavailable", f"peak {peak} > cap {config['cap_bytes']}")


def release_report(config: dict[str, Any]) -> dict[str, int]:
    """After the adapter closed: collect, empty the cache and report what stays allocated."""
    gc.collect()
    if config["device"] != "cuda":
        return {"allocator_bytes": 0, "reserved_bytes": 0}
    import torch

    torch.cuda.synchronize(config["gpu_id"])
    # cuBLAS keeps a per-handle workspace inside the caching allocator (32 MiB on the 8 GB
    # RTX 5070 laptop, torch 2.14 cu130), so any matmul leaves allocated bytes with no model
    # resident; it is released here so the report measures what the reader still holds.
    clear_workspaces = getattr(torch._C, "_cuda_clearCublasWorkspaces", None)
    if clear_workspaces is not None:
        clear_workspaces()
    torch.cuda.empty_cache()
    return {
        "allocator_bytes": int(torch.cuda.memory_allocated(config["gpu_id"])),
        "reserved_bytes": int(torch.cuda.memory_reserved(config["gpu_id"])),
    }


def decode_images(items: Any) -> list[Any]:
    """PNG items ``{index, size, png}`` to RGB images whose size matches the declaration."""
    from PIL import Image

    images: list[Any] = []
    if not isinstance(items, list) or not items:
        raise WorkerFailure("reader_failed", "run items are invalid")
    for position, item in enumerate(items):
        if (
            not isinstance(item, dict)
            or set(item) != {"index", "size", "png"}
            or item["index"] != position
            or not isinstance(item["png"], str)
            or not isinstance(item["size"], list)
        ):
            raise WorkerFailure("reader_failed", "run item is invalid")
        try:
            data = base64.b64decode(item["png"].encode("ascii"), validate=True)
            with Image.open(io.BytesIO(data), formats=["PNG"]) as opened:
                image = opened.convert("RGB")
        except Exception:
            raise WorkerFailure("reader_failed", "run image could not be decoded") from None
        if list(image.size) != item["size"]:
            raise WorkerFailure("reader_failed", "run image size differs from its declaration")
        images.append(image)
    return images


def _failure_code(error: BaseException) -> str:
    if isinstance(error, WorkerFailure):
        return error.code
    if isinstance(error, MemoryError) or type(error).__name__ == "OutOfMemoryError":
        return "resource_unavailable"
    return "reader_failed"


def die_with_parent(parent_pid: int) -> None:
    """Linux: have the kernel SIGKILL this worker when its parent thread dies.

    ``prctl(PR_SET_PDEATHSIG, SIGKILL)`` (``PR_SET_PDEATHSIG`` is 1 in ``linux/prctl.h``) follows
    the thread that spawned us; the front spawns from its event-loop thread, which lives as long
    as the process. The parent may already have died before the call, so its pid is compared
    after arming. Windows ties the worker to the front through a kill-on-close Job created by
    the supervisor, so nothing runs here.
    """
    if sys.platform != "linux":
        return
    import ctypes
    import signal

    libc = ctypes.CDLL(None, use_errno=True)
    libc.prctl.argtypes = [ctypes.c_int, *([ctypes.c_ulong] * 4)]
    libc.prctl.restype = ctypes.c_int
    if libc.prctl(1, int(signal.SIGKILL), 0, 0, 0) != 0 or os.getppid() != parent_pid:
        raise WorkerFailure("setup_refused", "parent-death ownership could not be established")


def serve(adapter_factory: Any, argv: list[str]) -> int:
    """Run one worker: ``argv`` is ``[script, generation, frame_limit, parent_pid]``."""
    generation, limit, parent = int(argv[1]), int(argv[2]), int(argv[3])
    wire.validate_limit(limit)
    out = claim_stdout()
    incoming = sys.stdin.buffer
    config: dict[str, Any] = {}

    def send(kind: str, **fields: Any) -> None:
        wire.write_frame(out, wire.envelope(generation, kind, **fields), limit)

    adapter: Adapter | None = None
    try:
        die_with_parent(parent)
        init = wire.read_frame(incoming, limit)
        wire.check_envelope(init, generation, frozenset({"init"}))
        config = init["config"]
        check_init(config)
        versions = check_runtime(config["runtime"])
        device = prepare_device(config)
        adapter = adapter_factory(config)
        report = {
            "pid": os.getpid(),
            "python": sys.version.split()[0],
            "versions": versions,
            **device,
            **adapter.report(),
        }
        send("ready", report=report)
    except BaseException as error:
        traceback.print_exc()
        with contextlib.suppress(Exception):
            send("error", code=_failure_code(error))
        return 3
    try:
        while True:
            frame = wire.read_frame_or_eof(incoming, limit)
            if frame is None:
                # The front closed our input: it died or gave up. Release and leave quietly.
                adapter.close()
                release_report(config)
                return 0
            kind = wire.check_envelope(frame, generation, frozenset({"run", "shutdown"}))
            if kind == "shutdown":
                adapter.close()
                send("closed", release=release_report(config))
                return 0
            try:
                images = decode_images(frame["items"])
                reset_peak(config)
                items = adapter.run(images)
                check_peak(config)
                send("result", batch=frame["batch"], items=items)
            except BaseException as error:
                if isinstance(error, KeyboardInterrupt | SystemExit):
                    raise
                traceback.print_exc()
                send("error", code=_failure_code(error))
    except wire.WireError:
        traceback.print_exc()
        return 4
