"""Start, feed and stop the OCR reader worker processes of one service instance.

Order is the contract (decisions 364, 366): weights are verified, then the host-local GPU
lease is taken by this front, then one child per slot is started and handshaken; on stop
every child is closed or killed and *reaped* before the lease is released. A child that
cannot be reaped strands the lease: it stays held and the instance refuses to start again.
Each child lives in its own reader venv and speaks ``ocr-worker-1`` over its standard
streams; a dead front closes the child's input, which makes the child release and exit.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import itertools
import os
import queue
import signal
import subprocess
import sys
import threading
import time
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, BinaryIO, Final, cast

from image_correction.wait_limits import bounded_wait

from . import ocr_worker_wire as wire
from .gpu_lease import (
    GpuLease,
    GpuLeaseConflictError,
    GpuLeaseError,
    GpuLeaseManager,
    GpuLeaseTimeoutError,
)
from .ocr_artifacts import VerifiedWeights, verify_reader_weights
from .ocr_contracts import OcrError
from .ocr_environment import child_environment, venv_python
from .ocr_identity import ReaderIdentity
from .ocr_image import PreparedImage
from .ocr_settings import OcrSettings, check_resolved_venv
from .paths import ProjectPaths
from .resource_admission import AdmissionError, admit_free, allocator_fraction
from .sam3_process_ownership import ProcessOwnershipError, WindowsJob

# Safety-bound: how much of a child's standard error is kept for diagnostics.
STDERR_TAIL_BYTES: Final = 8192
# Protocol-bound: the interpreter flags of a worker (no bytecode, no user site, no script dir).
WORKER_FLAGS: Final = ("-B", "-s", "-P")
_SCRIPTS: Final = {"surya": "ocr_worker_surya.py", "paddleocr_vl": "ocr_worker_paddle.py"}
# Safety-bound: waiting for a killed tree to be reaped before declaring it stranded.
_REAP_SECONDS: Final = 15.0
# Protocol-bound: how long a kill command may run.
_KILL_COMMAND_SECONDS: Final = 15.0


def process_alive(pid: int) -> bool:
    """Whether a process id still exists; a pid that cannot be opened counts as gone."""
    if sys.platform == "win32":
        import ctypes

        synchronize, wait_timeout = 0x00100000, 0x00000102
        kernel32 = ctypes.windll.kernel32
        kernel32.OpenProcess.restype = ctypes.c_void_p
        handle = kernel32.OpenProcess(synchronize, False, pid)
        if not handle:
            return False
        try:
            return bool(kernel32.WaitForSingleObject(ctypes.c_void_p(handle), 0) == wait_timeout)
        finally:
            kernel32.CloseHandle(ctypes.c_void_p(handle))
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def kill_tree(process: subprocess.Popen[bytes]) -> None:
    """Terminate the process and everything it started (the Windows venv launcher spawns one)."""
    if process.poll() is not None and sys.platform != "win32":
        return
    try:
        if sys.platform == "win32":
            subprocess.run(
                ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                capture_output=True,
                timeout=_KILL_COMMAND_SECONDS,
                check=False,
            )
        else:
            os.killpg(process.pid, signal.SIGKILL)
    except (OSError, subprocess.SubprocessError):
        pass
    with contextlib.suppress(OSError):
        process.kill()


WeightsVerifier = Callable[[Path, ReaderIdentity], VerifiedWeights]


class ReportedWorkerError(OcrError):
    """A well-formed ``error`` frame: the worker is alive and its stream is still in step."""


@dataclass(slots=True)
class WorkerSpec:
    slot: int
    gpu_id: int | None
    config: dict[str, Any]


@dataclass(slots=True)
class Release:
    """Evidence of one child's release; ``reported`` says the worker itself answered.

    A child that was killed (inside a batch, past a deadline, or deaf to ``shutdown``) cannot
    report an allocator: the proven exit is its release, which the OS completes (``reported``
    stays false, the byte figures are -1). A reported figure is always checked.
    """

    allocator_bytes: int
    reserved_bytes: int
    exited: bool
    reported: bool = False


class WorkerChild:
    """One reader process and the threads that pump its pipes; one caller at a time."""

    def __init__(
        self,
        spec: WorkerSpec,
        argv: Sequence[str],
        environment: Mapping[str, str],
        cwd: Path,
        *,
        generation: int,
        frame_limit: int,
        pass_fds: Sequence[int] = (),
    ) -> None:
        self.spec = spec
        self.generation = generation
        self._limit = frame_limit
        self._frames: queue.Queue[tuple[str, dict[str, Any] | None]] = queue.Queue()
        self._tail: deque[bytes] = deque()
        self._tail_size = 0
        self._tail_lock = threading.Lock()
        self._timed_out = threading.Event()
        self.worker_pid: int | None = None
        self.report: dict[str, Any] = {}
        creation = 0
        # Windows: a kill-on-close Job owned by this front takes the whole worker tree (the venv
        # launcher spawns the interpreter) down with the front, so a crashed front cannot leave
        # a worker holding VRAM after the host lease is gone. Linux: the worker itself asks for
        # SIGKILL on parent death (``ocr_worker_core.die_with_parent``), given our pid below.
        self._job: WindowsJob | None = None
        if sys.platform == "win32":
            creation = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
            try:
                self._job = WindowsJob()
            except ProcessOwnershipError:
                raise OcrError("setup_refused") from None
        try:
            self.process = subprocess.Popen(
                [*argv, str(generation), str(frame_limit), str(os.getpid())],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=dict(environment),
                cwd=cwd,
                creationflags=creation,
                start_new_session=sys.platform != "win32",
                pass_fds=tuple(pass_fds) if sys.platform != "win32" else (),
                close_fds=True,
            )
        except BaseException:
            self._close_job()
            raise
        if self._job is not None:
            try:
                self._job.assign(self.process.pid)
            except ProcessOwnershipError:
                kill_tree(self.process)
                with contextlib.suppress(subprocess.TimeoutExpired):
                    self.process.wait(timeout=_REAP_SECONDS)
                for stream in (self.process.stdin, self.process.stdout, self.process.stderr):
                    if stream is not None:
                        with contextlib.suppress(OSError, ValueError):
                            stream.close()
                self._close_job()
                raise OcrError("setup_refused") from None
        assert self.process.stdout is not None and self.process.stderr is not None
        self._reader = threading.Thread(
            target=self._pump_frames, args=(self.process.stdout,), daemon=True
        )
        self._drain = threading.Thread(
            target=self._pump_stderr, args=(self.process.stderr,), daemon=True
        )
        self._reader.start()
        self._drain.start()

    def _close_job(self) -> None:
        """Close the ownership Job (this kills anything still inside it)."""
        job, self._job = self._job, None
        if job is not None:
            with contextlib.suppress(ProcessOwnershipError):
                job.close()

    def _owned_by_job(self, pid: int) -> bool:
        """Whether the reported worker pid sits inside the Job (always true without one)."""
        if self._job is None:
            return True
        try:
            return pid in self._job.process_ids()
        except ProcessOwnershipError:
            return False

    def _pump_frames(self, stream: BinaryIO) -> None:
        try:
            while True:
                frame = wire.read_frame_or_eof(stream, self._limit)
                if frame is None:
                    self._frames.put(("eof", None))
                    return
                self._frames.put(("frame", frame))
        except (wire.WireError, OSError, ValueError):
            self._frames.put(("wire_error", None))

    def _pump_stderr(self, stream: BinaryIO) -> None:
        try:
            while chunk := stream.read(4096):
                with self._tail_lock:
                    self._tail.append(chunk)
                    self._tail_size += len(chunk)
                    while self._tail_size > STDERR_TAIL_BYTES and len(self._tail) > 1:
                        self._tail_size -= len(self._tail.popleft())
        except (OSError, ValueError):
            return

    def stderr_tail(self) -> bytes:
        with self._tail_lock:
            return b"".join(self._tail)[-STDERR_TAIL_BYTES:]

    def _watchdog(self, seconds: float) -> threading.Timer:
        def expire() -> None:
            self._timed_out.set()
            kill_tree(self.process)

        timer = threading.Timer(bounded_wait(seconds), expire)
        timer.daemon = True
        timer.start()
        return timer

    def _send(self, kind: str, **fields: Any) -> None:
        assert self.process.stdin is not None
        try:
            wire.write_frame(
                cast(BinaryIO, self.process.stdin),
                wire.envelope(self.generation, kind, **fields),
                self._limit,
            )
        except (OSError, ValueError, wire.WireError):
            raise self._broken() from None

    def _broken(self) -> OcrError:
        return OcrError("request_timeout" if self._timed_out.is_set() else "worker_protocol_error")

    def _receive(self, kinds: frozenset[str]) -> tuple[str, dict[str, Any]]:
        """The next frame of an allowed kind, or the failure it stands for."""
        outcome, payload = self._frames.get()
        if outcome != "frame" or payload is None:
            # The pump ends a stream with one marker. Put it back so a second waiter on a dead
            # stream ends too instead of waiting for a marker that never comes again.
            self._frames.put((outcome, payload))
            raise self._broken()
        try:
            kind = wire.check_envelope(payload, self.generation, kinds | {"error"})
        except wire.WireError:
            raise OcrError("worker_protocol_error") from None
        if kind == "error":
            code = payload["code"]
            if code not in wire.WORKER_ERROR_CODES:
                raise OcrError("worker_protocol_error")
            raise ReportedWorkerError(code)
        return kind, payload

    def handshake(self, timeout: float) -> None:
        timer = self._watchdog(timeout)
        try:
            self._send("init", config=self.spec.config)
            _, payload = self._receive(frozenset({"ready"}))
        finally:
            timer.cancel()
        report = payload["report"]
        pid = report.get("pid") if isinstance(report, dict) else None
        if type(pid) is not int or pid < 1:
            raise OcrError("worker_protocol_error")
        self.worker_pid, self.report = pid, report
        # The launcher may have started the interpreter before the Job existed: such a worker
        # would outlive a crashed front, so it is refused rather than trusted.
        if not self._owned_by_job(pid):
            raise OcrError("worker_protocol_error")

    def run(self, batch: int, items: list[dict[str, Any]], timeout: float) -> list[Any]:
        timer = self._watchdog(timeout)
        try:
            self._send("run", batch=batch, items=items)
            _, payload = self._receive(frozenset({"result"}))
        finally:
            timer.cancel()
        result = payload["items"]
        if payload["batch"] != batch or not isinstance(result, list) or len(result) != len(items):
            raise OcrError("worker_protocol_error")
        return result

    def close(self, timeout: float) -> Release:
        """Ask for a clean shutdown; kill after the deadline. Always ends reaped or stranded.

        A child that has not finished its handshake is killed, never sent ``shutdown``: its
        handshake thread is still the one reader of the frame queue, and a second reader would
        compete for the single end-of-stream marker the kill produces.
        """
        if self.worker_pid is None:
            return self.kill_release(timeout)
        timer = self._watchdog(timeout)
        allocator = reserved = -1
        reported = False
        try:
            if self.process.poll() is None:
                self._send("shutdown")
                _, payload = self._receive(frozenset({"closed"}))
                # The worker answered: its figures are evidence, even if malformed (-1 fails).
                reported = True
                release = payload["release"]
                if isinstance(release, dict) and set(release) == {
                    "allocator_bytes",
                    "reserved_bytes",
                }:
                    allocator = int(release["allocator_bytes"])
                    reserved = int(release["reserved_bytes"])
            self.process.wait(timeout=bounded_wait(max(timeout, 1.0)))
        except (OcrError, subprocess.TimeoutExpired):
            pass
        finally:
            timer.cancel()
        exited = self.reap()
        return Release(allocator, reserved, exited, reported)

    def kill(self) -> bool:
        return self.reap()

    def kill_release(self, _timeout: float) -> Release:
        """Release evidence of a killed child: no allocator report exists, only the exit."""
        return Release(-1, -1, self.reap(), False)

    def reap(self) -> bool:
        """Kill whatever remains, wait for the exit, and prove the worker pid is gone."""
        kill_tree(self.process)
        try:
            self.process.wait(timeout=_REAP_SECONDS)
        except subprocess.TimeoutExpired:
            return False
        deadline = time.monotonic() + _REAP_SECONDS
        while self.worker_pid is not None and process_alive(self.worker_pid):
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.05)
        for thread in (self._reader, self._drain):
            thread.join(timeout=_REAP_SECONDS)
        for stream in (self.process.stdin, self.process.stdout, self.process.stderr):
            if stream is not None:
                with contextlib.suppress(OSError, ValueError):
                    stream.close()
        # Exit is proven: closing the Job now also takes any straggler of the tree with it.
        self._close_job()
        return True


def worker_init_config(
    settings: OcrSettings, components: Sequence[Path], gpu_id: int | None
) -> dict[str, Any]:
    """The ``init`` configuration of one slot; every value comes from the validated profile."""
    local = settings.local()
    cuda = gpu_id is not None
    return {
        "reader": settings.reader,
        "device": "cuda" if cuda else "cpu",
        "gpu_id": gpu_id,
        "dtype": local.dtype,
        "attention": local.attention_implementation,
        "weights": [str(path) for path in components],
        "cap_bytes": settings.worker_vram_cap_bytes(gpu_id) if gpu_id is not None else 0,
        "reserve_bytes": settings.resources.gpu_reserve_bytes,
        "cpu_threads": settings.worker_cpu_threads(),
        "runtime": [list(pin) for pin in settings.identity.runtime],
        "settings": local.block.model_dump(mode="python"),
    }


def check_worker_device(
    report: Mapping[str, Any], config: Mapping[str, Any], host_total_bytes: int | None
) -> None:
    """Re-decide a CUDA worker's admission with the shared functions (F-S4).

    The worker runs in a reader venv without ``image_correction``, so it applies a stdlib
    copy of the rule (``ocr_worker_core.prepare_device``; a property test pins the two
    together). The front then checks the worker's reported device facts with
    :func:`admit_free` and :func:`allocator_fraction`, and refuses a host profile that
    declares more VRAM than the device has (budgeted ledger totals would be fiction).
    """
    if config["device"] != "cuda":
        return
    total, free, cap = report.get("total_bytes"), report.get("free_bytes"), report.get("cap_bytes")
    if (
        any(type(value) is not int or value < 0 for value in (total, free, cap))
        or cap != config["cap_bytes"]
    ):
        raise OcrError("worker_protocol_error")
    assert isinstance(total, int) and isinstance(free, int)
    reserve = config["reserve_bytes"]
    try:
        allocator_fraction(cap, reserve, total, device_total_bytes=total)
        admitted = admit_free(cap, reserve, free)
    except AdmissionError:
        raise OcrError("resource_unavailable") from None
    if not admitted or (host_total_bytes is not None and host_total_bytes > total):
        raise OcrError("resource_unavailable")


def worker_specs(settings: OcrSettings, components: Sequence[Path]) -> list[WorkerSpec]:
    """One spec per slot: ``workers_per_gpu`` per listed GPU, or that many CPU workers."""
    resources = settings.resources
    gpus: list[int | None] = list(resources.gpu_ids) if resources.device == "cuda" else [None]
    specs: list[WorkerSpec] = []
    for gpu in gpus:
        for _ in range(resources.workers_per_gpu):
            specs.append(WorkerSpec(len(specs), gpu, worker_init_config(settings, components, gpu)))
    return specs


def _lease_error(error: BaseException) -> OcrError:
    if isinstance(error, GpuLeaseTimeoutError):
        return OcrError("service_busy")
    if isinstance(error, GpuLeaseConflictError):
        return OcrError("gpu_lease_conflict")
    return OcrError("resource_unavailable")


@dataclass(slots=True)
class StopEvidence:
    """What a stop proved: releases per slot and whether the lease was released."""

    releases: list[Release] = field(default_factory=list)
    lease_released: bool = True
    stranded: int = 0


class OcrSupervisor:
    """Own the lease and the children of one OCR instance; ``start``/``run``/``stop``."""

    def __init__(
        self,
        settings: OcrSettings,
        project_paths: ProjectPaths,
        *,
        lease_manager: GpuLeaseManager | None,
        base_environment: Mapping[str, str],
        weights_verifier: WeightsVerifier = verify_reader_weights,
        interpreter: Path | None = None,
        script: Path | None = None,
    ) -> None:
        """``weights_verifier``, ``interpreter`` and ``script`` are seams for labelled tests."""
        settings.local()  # the VLM reader has no worker processes and never reaches here
        if (settings.resources.device == "cuda") != (lease_manager is not None):
            raise ValueError("OCR GPU workers require exactly the host lease manager")
        self._verify = weights_verifier
        self._interpreter = interpreter
        self._script = script
        self._settings = settings
        self._paths = project_paths
        self._manager = lease_manager
        self._base_environment = dict(base_environment)
        self._lock = asyncio.Lock()
        self._lease: GpuLease | None = None
        self._children: dict[int, WorkerChild] = {}
        self._idle: asyncio.Queue[int] = asyncio.Queue()
        self._stranded: list[WorkerChild] = []
        self._batches = itertools.count(1)
        self._generations = itertools.count(1)
        self._started = False
        self._launch: tuple[list[str], dict[str, str], Path, tuple[int, ...]] | None = None
        self._busy_slots: set[int] = set()
        self._retired = 0
        self._restarts = 0
        # Sticky code once every slot is retired: the instance cannot serve and says so by name.
        self._failure: str | None = None

    @property
    def started(self) -> bool:
        return self._started

    def snapshot(self) -> dict[str, Any]:
        total = self._settings.resources.worker_count
        if self._stranded:
            state = "stranded"
        elif self._failure is not None:
            state = "failed"
        else:
            state = "ready" if self._started else "idle"
        return {
            "state": state,
            "failure": self._failure,
            "slots_total": total,
            "slots_ready": len(self._children),
            "slots_busy": len(self._busy_slots),
            "slots_retired": self._retired,
            "worker_restarts": self._restarts,
            "stranded_processes": len(self._stranded),
            "lease_held": self._lease is not None,
        }

    async def start(self, *, deadline: float | None = None) -> None:
        async with self._lock:
            if self._started:
                return
            if self._failure is not None:
                raise OcrError(self._failure)
            if self._stranded:
                raise OcrError("cleanup_failed")
            try:
                await self._start_locked(deadline)
            except BaseException:
                await self._stop_locked()
                raise

    async def _start_locked(self, deadline: float | None) -> None:
        settings = self._settings
        local = settings.local()
        weights = self._paths.resolve(local.weights_path, approved_directories={"models"})
        verified = await asyncio.to_thread(self._verify, weights, settings.identity)
        venv = self._paths.resolve(local.venv_path, approved_directories=None)
        try:
            check_resolved_venv(self._paths.root, venv)
        except ValueError:
            raise OcrError("setup_refused") from None
        python = venv_python(venv) if self._interpreter is None else self._interpreter
        cache = self._paths.resolve(local.cache_path, approved_directories={".cache"})
        temp = self._paths.resolve(local.temp_path, approved_directories={".tmp"})
        cache.mkdir(parents=True, exist_ok=True)
        temp.mkdir(parents=True, exist_ok=True)
        cuda = settings.resources.device == "cuda"
        environment = child_environment(
            venv=venv,
            cache=cache,
            temp=temp,
            cuda=cuda,
            cpu_threads=settings.worker_cpu_threads(),
            base=self._base_environment,
        )
        if self._manager is not None:
            try:
                self._lease = await self._manager.acquire_async(
                    settings.resources.gpu_ids, deadline=deadline
                )
            except GpuLeaseError as error:
                raise _lease_error(error) from None
        pass_fds = self._lease.inheritable_descriptors() if self._lease is not None else ()
        script = self._script or Path(__file__).with_name(_SCRIPTS[settings.reader])
        argv = [str(python), *WORKER_FLAGS, str(script)]
        self._launch = (argv, environment, temp, tuple(pass_fds))
        self._retired = 0
        self._drain_idle()
        # Register each child as it is spawned so a failed start still reaps every child.
        for spec in worker_specs(settings, verified.components):
            self._children[spec.slot] = self._spawn(spec)
        children = list(self._children.values())
        await asyncio.gather(
            *(
                asyncio.to_thread(child.handshake, settings.worker_start_timeout_seconds)
                for child in children
            )
        )
        budget = None if self._manager is None else self._manager.policy.budget
        for child in children:
            gpu = child.spec.config["gpu_id"]
            host_total = (
                budget.capacity[gpu].vram_total_bytes
                if budget is not None and gpu in budget.capacity
                else None
            )
            check_worker_device(child.report, child.spec.config, host_total)
        for slot in self._children:
            self._idle.put_nowait(slot)
        self._started = True

    async def run(
        self, images: Sequence[PreparedImage], *, timeout: float, wait_seconds: float
    ) -> list[Any]:
        """Run one batch on the first idle slot; a failed slot is killed and retired."""
        if not self._started:
            raise OcrError(self._failure or "service_closed")
        try:
            slot = await asyncio.wait_for(self._idle.get(), timeout=wait_seconds)
        except TimeoutError:
            raise OcrError("request_timeout") from None
        if slot < 0:
            # Every slot is gone (or the instance stopped): pass the wake-up on to the next
            # waiter and refuse by name instead of hanging until the deadline.
            self._idle.put_nowait(slot)
            raise OcrError(self._failure or "service_closed")
        child = self._children.get(slot)
        if child is None:
            raise OcrError("service_closed")
        items = [
            {
                "index": position,
                "size": list(image.reader_input),
                "png": base64.b64encode(image.png).decode("ascii"),
            }
            for position, image in enumerate(images)
        ]
        self._busy_slots.add(slot)
        task = asyncio.ensure_future(
            asyncio.to_thread(child.run, next(self._batches), items, timeout)
        )
        try:
            result = await asyncio.shield(task)
        except ReportedWorkerError:
            # The worker answered in step: a failed batch does not cost the slot.
            self._busy_slots.discard(slot)
            self._idle.put_nowait(slot)
            raise
        except BaseException as error:
            if isinstance(error, asyncio.CancelledError):
                await asyncio.to_thread(child.kill)
                with contextlib.suppress(BaseException):
                    await task
            self._busy_slots.discard(slot)
            await self._replace(slot, child)
            raise
        self._busy_slots.discard(slot)
        self._idle.put_nowait(slot)
        return result

    async def _replace(self, slot: int, child: WorkerChild) -> None:
        """Kill a worker that lost protocol or deadline and start its successor in the slot."""
        if self._children.get(slot) is child:
            del self._children[slot]
        if not await asyncio.to_thread(child.kill):
            self._stranded.append(child)
            self._retire_slot_locked()
            return
        async with self._lock:
            if not self._started or self._launch is None:
                self._retired += 1
                return
            if self._stranded:
                self._retire_slot_locked()
                return
            try:
                successor = self._spawn(child.spec)
            except (OcrError, OSError):
                self._retire_slot_locked()
                return
            self._children[slot] = successor
            try:
                await asyncio.to_thread(
                    successor.handshake, self._settings.worker_start_timeout_seconds
                )
            except OcrError:
                self._children.pop(slot, None)
                if not await asyncio.to_thread(successor.kill):
                    self._stranded.append(successor)
                self._retire_slot_locked()
                return
            self._restarts += 1
            self._idle.put_nowait(slot)

    def _retire_slot_locked(self) -> None:
        """Count a slot that cannot be restored; with none left the instance gives up cleanly.

        No slot means nothing can ever serve: the instance reports ``failed`` and every request
        is refused by name; queued waiters are woken instead of running into their deadline.
        The lease goes back at once when every child is reaped; a child that could not be
        reaped keeps it (``cleanup_failed``), since the device may still be in use.
        """
        self._retired += 1
        if not self._started or self._retired < self._settings.resources.worker_count:
            return
        self._started = False
        self._launch = None
        self._drain_idle()
        self._idle.put_nowait(-1)
        if self._stranded:
            self._failure = "cleanup_failed"
            return
        self._failure = "reader_failed"
        lease, self._lease = self._lease, None
        if lease is not None:
            try:
                lease.release()
            except GpuLeaseError:
                self._failure = "cleanup_failed"

    def _drain_idle(self) -> None:
        while not self._idle.empty():
            self._idle.get_nowait()

    def _spawn(self, spec: WorkerSpec) -> WorkerChild:
        assert self._launch is not None
        argv, environment, cwd, pass_fds = self._launch
        return WorkerChild(
            spec,
            argv,
            environment,
            cwd,
            generation=next(self._generations),
            frame_limit=self._settings.local().worker_frame_max_bytes,
            pass_fds=pass_fds,
        )

    async def stop(self) -> StopEvidence:
        async with self._lock:
            return await self._stop_locked()

    async def _stop_locked(self) -> StopEvidence:
        evidence = StopEvidence()
        children = list(self._children.values())
        busy = set(self._busy_slots)
        self._children = {}
        self._started = False
        self._launch = None
        self._drain_idle()
        self._idle.put_nowait(-1)  # wakes any waiter for a slot; the next start drains it
        timeout = self._settings.worker_close_timeout_seconds
        # A child inside a batch cannot answer a shutdown frame: it is killed, not closed (so is
        # a child still in its handshake, which ``WorkerChild.close`` does by itself).
        evidence.releases = list(
            await asyncio.gather(
                *(
                    asyncio.to_thread(
                        child.kill_release if child.spec.slot in busy else child.close, timeout
                    )
                    for child in children
                )
            )
        )
        for child, release in zip(children, evidence.releases, strict=True):
            if not release.exited:
                self._stranded.append(child)
        evidence.stranded = len(self._stranded)
        # A lease is released only after every child is proven gone.
        if self._lease is not None and not self._stranded:
            try:
                self._lease.release()
            except GpuLeaseError:
                evidence.lease_released = False
                raise OcrError("cleanup_failed") from None
            finally:
                self._lease = None
        elif self._lease is not None:
            evidence.lease_released = False
        # Only a worker that answered ``shutdown`` has an allocator figure to check. A child that
        # never finished its handshake (a refused start such as resource_unavailable) or was
        # killed (inside a batch, past a deadline) holds no resident model once its exit is
        # proven, which is the ``process_exit`` release proof; checking its absent figure
        # (-1) would turn a clean stop into cleanup_failed and strand the service.
        if self._stranded or any(
            release.allocator_bytes != 0 or release.reserved_bytes < 0
            for release in evidence.releases
            if self._settings.resources.device == "cuda" and release.reported
        ):
            raise OcrError("cleanup_failed")
        return evidence
