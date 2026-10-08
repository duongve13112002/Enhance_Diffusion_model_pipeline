"""On-demand ownership and deterministic cleanup for project resources."""

from __future__ import annotations

import asyncio
import inspect
import logging
import os
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator, Mapping
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from enum import StrEnum
from threading import RLock
from typing import Any

LifecycleCallback = Callable[[], Awaitable[None] | None]


async def wait_non_abandonable_task[R](task: asyncio.Task[R]) -> R:
    """Delay caller cancellation until an already-owned task has terminated."""

    cancellation: asyncio.CancelledError | None = None
    while True:
        try:
            result = await asyncio.shield(task)
        except asyncio.CancelledError as error:
            if task.done():
                if cancellation is not None:
                    raise cancellation from None
                raise
            cancellation = error
            continue
        except BaseException:
            if cancellation is not None:
                raise cancellation from None
            raise
        if cancellation is not None:
            raise cancellation
        return result


async def run_non_abandonable_thread[**P, R](
    function: Callable[P, R], /, *args: P.args, **kwargs: P.kwargs
) -> R:
    """Run blocking owned work and delay cancellation until its thread exits."""

    task = asyncio.create_task(asyncio.to_thread(function, *args, **kwargs))
    return await wait_non_abandonable_task(task)


class ResourceState(StrEnum):
    STOPPED = "stopped"
    STARTING = "starting"
    RUNNING = "running"
    STOPPING = "stopping"
    STOP_FAILED = "stop_failed"


class ResourceLifecycleError(RuntimeError):
    """Raised for invalid resource registrations or cleanup failures."""


@dataclass(slots=True)
class _ResourceRecord:
    start: LifecycleCallback
    stop: LifecycleCallback
    state: ResourceState = ResourceState.STOPPED
    leases: int = 0


def _run_sync(callback: LifecycleCallback) -> None:
    result = callback()
    if inspect.isawaitable(result):
        if inspect.iscoroutine(result):
            result.close()
        raise ResourceLifecycleError("Synchronous resources cannot use asynchronous callbacks.")


async def _run_async(callback: LifecycleCallback) -> None:
    result = callback()
    if inspect.isawaitable(result):
        await result


async def _run_async_cleanup(callback: LifecycleCallback) -> None:
    """Finish cleanup even when the caller is already being cancelled."""

    cleanup = asyncio.create_task(_run_async(callback))
    cancellation: asyncio.CancelledError | None = None
    try:
        await asyncio.shield(cleanup)
    except asyncio.CancelledError as error:
        cancellation = error
        await cleanup
    if cancellation is not None:
        raise cancellation


class ResourceLease:
    """Idempotent synchronous lease that releases its resource exactly once."""

    def __init__(self, manager: ResourceManager, name: str) -> None:
        self._manager = manager
        self._name = name
        self._released = False

    def release(self) -> None:
        if not self._released:
            self._released = True
            self._manager.release(self._name)

    def __enter__(self) -> ResourceLease:
        return self

    def __exit__(self, *_: object) -> None:
        self.release()


class ResourceManager:
    """Synchronously start owned resources on demand and stop them at zero leases."""

    def __init__(self, *, allow_warm_pool: bool = False, idle_grace_seconds: float = 0) -> None:
        if (
            type(allow_warm_pool) is not bool
            or not isinstance(idle_grace_seconds, (int, float))
            or isinstance(idle_grace_seconds, bool)
        ):
            raise TypeError("Resource residency settings must use exact boolean/numeric types.")
        if allow_warm_pool or idle_grace_seconds != 0:
            raise ValueError("Warm resource residency is not enabled by the default profile.")
        self._records: dict[str, _ResourceRecord] = {}
        self._lock = RLock()

    def register(self, name: str, *, start: LifecycleCallback, stop: LifecycleCallback) -> None:
        with self._lock:
            if not name or name in self._records:
                raise ResourceLifecycleError("Resource name must be non-empty and unique.")
            self._records[name] = _ResourceRecord(start=start, stop=stop)

    def acquire(self, name: str) -> ResourceLease:
        with self._lock:
            record = self._record(name)
            if record.state is ResourceState.STOPPED:
                record.state = ResourceState.STARTING
                try:
                    _run_sync(record.start)
                except BaseException as start_error:
                    try:
                        _run_sync(record.stop)
                    except BaseException as stop_error:
                        record.state = ResourceState.STOP_FAILED
                        raise ResourceLifecycleError(
                            "Resource start failed and cleanup also failed."
                        ) from stop_error
                    else:
                        record.state = ResourceState.STOPPED
                    raise start_error
                record.state = ResourceState.RUNNING
            if record.state is not ResourceState.RUNNING:
                raise ResourceLifecycleError("Resource is not available for a new lease.")
            record.leases += 1
        return ResourceLease(self, name)

    def release(self, name: str) -> None:
        with self._lock:
            record = self._record(name)
            if record.leases < 1:
                if record.state is ResourceState.STOPPED:
                    return
                raise ResourceLifecycleError("Resource has no active lease to release.")
            record.leases -= 1
            if record.leases:
                return
            record.state = ResourceState.STOPPING
            try:
                _run_sync(record.stop)
            except BaseException:
                record.state = ResourceState.STOP_FAILED
                raise
            else:
                record.state = ResourceState.STOPPED

    @contextmanager
    def use(self, name: str) -> Iterator[ResourceLease]:
        lease = self.acquire(name)
        try:
            yield lease
        finally:
            lease.release()

    def close(self) -> None:
        """Release every owned resource, including leases abandoned by failed callers."""

        errors: list[BaseException] = []
        with self._lock:
            for record in self._records.values():
                record.leases = 0
                if record.state is ResourceState.STOPPED:
                    continue
                record.state = ResourceState.STOPPING
                try:
                    _run_sync(record.stop)
                except BaseException as error:
                    record.state = ResourceState.STOP_FAILED
                    errors.append(error)
                else:
                    record.state = ResourceState.STOPPED
        if errors:
            raise ResourceLifecycleError("One or more resources failed to stop.") from errors[0]

    def snapshot(self) -> dict[str, tuple[ResourceState, int]]:
        with self._lock:
            return {name: (item.state, item.leases) for name, item in self._records.items()}

    def _record(self, name: str) -> _ResourceRecord:
        try:
            return self._records[name]
        except KeyError as error:
            raise ResourceLifecycleError("Unknown project-owned resource.") from error

    def __enter__(self) -> ResourceManager:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


class AsyncResourceLease:
    """Idempotent asynchronous lease that releases its resource exactly once."""

    def __init__(self, manager: AsyncResourceManager, name: str) -> None:
        self._manager = manager
        self._name = name
        self._released = False
        self._release_task: asyncio.Task[None] | None = None

    async def release(self) -> None:
        if self._released:
            return
        if self._release_task is None:
            self._release_task = asyncio.create_task(self._manager.release(self._name))
        release_task = self._release_task
        cancellation: asyncio.CancelledError | None = None
        try:
            await asyncio.shield(release_task)
        except asyncio.CancelledError as error:
            cancellation = error
            await release_task
        except BaseException:
            self._released = True
            raise
        else:
            self._released = True
        if cancellation is not None:
            self._released = True
            raise cancellation

    async def __aenter__(self) -> AsyncResourceLease:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.release()


class AsyncResourceManager:
    """Asynchronous counterpart with cancellation-safe lease cleanup."""

    def __init__(self, *, allow_warm_pool: bool = False, idle_grace_seconds: float = 0) -> None:
        if (
            type(allow_warm_pool) is not bool
            or not isinstance(idle_grace_seconds, (int, float))
            or isinstance(idle_grace_seconds, bool)
        ):
            raise TypeError("Resource residency settings must use exact boolean/numeric types.")
        if allow_warm_pool or idle_grace_seconds != 0:
            raise ValueError("Warm resource residency is not enabled by the default profile.")
        self._records: dict[str, _ResourceRecord] = {}
        self._lock = asyncio.Lock()

    async def register(
        self,
        name: str,
        *,
        start: LifecycleCallback,
        stop: LifecycleCallback,
    ) -> None:
        async with self._lock:
            if not name or name in self._records:
                raise ResourceLifecycleError("Resource name must be non-empty and unique.")
            self._records[name] = _ResourceRecord(start=start, stop=stop)

    async def acquire(self, name: str) -> AsyncResourceLease:
        async with self._lock:
            record = self._record(name)
            if record.state is ResourceState.STOPPED:
                record.state = ResourceState.STARTING
                try:
                    await _run_async(record.start)
                except BaseException as start_error:
                    try:
                        await _run_async_cleanup(record.stop)
                    except BaseException as stop_error:
                        record.state = ResourceState.STOP_FAILED
                        raise ResourceLifecycleError(
                            "Resource start failed and cleanup also failed."
                        ) from stop_error
                    else:
                        record.state = ResourceState.STOPPED
                    raise start_error
                record.state = ResourceState.RUNNING
            if record.state is not ResourceState.RUNNING:
                raise ResourceLifecycleError("Resource is not available for a new lease.")
            record.leases += 1
        return AsyncResourceLease(self, name)

    async def release(self, name: str) -> None:
        async with self._lock:
            record = self._record(name)
            if record.leases < 1:
                if record.state is ResourceState.STOPPED:
                    return
                raise ResourceLifecycleError("Resource has no active lease to release.")
            record.leases -= 1
            if record.leases:
                return
            record.state = ResourceState.STOPPING
            try:
                await _run_async_cleanup(record.stop)
            except BaseException:
                record.state = ResourceState.STOP_FAILED
                raise
            else:
                record.state = ResourceState.STOPPED

    @asynccontextmanager
    async def use(self, name: str) -> AsyncIterator[AsyncResourceLease]:
        lease = await self.acquire(name)
        try:
            yield lease
        finally:
            await lease.release()

    async def aclose(self) -> None:
        """Stop all resources even if callers abandoned outstanding leases."""

        errors: list[BaseException] = []
        async with self._lock:
            for record in self._records.values():
                record.leases = 0
                if record.state is ResourceState.STOPPED:
                    continue
                record.state = ResourceState.STOPPING
                try:
                    await _run_async_cleanup(record.stop)
                except BaseException as error:
                    record.state = ResourceState.STOP_FAILED
                    errors.append(error)
                else:
                    record.state = ResourceState.STOPPED
        if errors:
            raise ResourceLifecycleError("One or more resources failed to stop.") from errors[0]

    async def snapshot(self) -> dict[str, tuple[ResourceState, int]]:
        async with self._lock:
            return {name: (item.state, item.leases) for name, item in self._records.items()}

    def _record(self, name: str) -> _ResourceRecord:
        try:
            return self._records[name]
        except KeyError as error:
            raise ResourceLifecycleError("Unknown project-owned resource.") from error

    async def __aenter__(self) -> AsyncResourceManager:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.aclose()


# Process-global Torch flags are leased only across actual load/compute operations.
# Same-policy work may overlap; conflicting policies refuse rather than change live math.
_TF32_LOCK = RLock()
_TF32_USERS = 0
_TF32_POLICY: bool | None = None
_TF32_TORCH: Any = None
_TF32_BASELINE: _PrecisionSnapshot | None = None


def tf32_environment(allow_tf32: bool) -> dict[str, str | None]:
    """Refuse ambiguous/contradictory driver overrides without changing the environment."""
    if type(allow_tf32) is not bool:
        raise ValueError("allow_tf32 must be a strict boolean")
    observed = {
        name: os.environ.get(name)
        for name in ("TORCH_ALLOW_TF32_CUBLAS_OVERRIDE", "NVIDIA_TF32_OVERRIDE")
    }
    validate_tf32_environment(allow_tf32, observed)
    return observed


def validate_tf32_environment(allow_tf32: bool, observed: Mapping[str, str | None]) -> None:
    """Validate recorded observations without consulting a reader's ambient environment."""
    if type(allow_tf32) is not bool:
        raise ValueError("allow_tf32 must be a strict boolean")
    if set(observed) != {"TORCH_ALLOW_TF32_CUBLAS_OVERRIDE", "NVIDIA_TF32_OVERRIDE"}:
        raise RuntimeError("TF32 environment evidence requires both override observations")
    if any(value not in (None, "0", "1") for value in observed.values()):
        raise RuntimeError("Unknown TF32 environment override value")
    if not allow_tf32 and "1" in observed.values():
        raise RuntimeError("TF32 environment override conflicts with allow_tf32=false")
    if allow_tf32 and observed["NVIDIA_TF32_OVERRIDE"] == "0":
        raise RuntimeError("NVIDIA_TF32_OVERRIDE disables the requested TF32 policy")


def configured_tf32(allow_tf32: bool) -> dict[str, bool]:
    """Declared CUDA-only policy; CPU selectors remain outside the write set."""
    if type(allow_tf32) is not bool:
        raise ValueError("allow_tf32 must be a strict boolean")
    return {
        **dict.fromkeys(
            (
                "requested_allow_tf32",
                "cuda_matmul_allow_tf32",
                "cudnn_allow_tf32",
                "cuda_matmul_fp32_tf32",
            ),
            allow_tf32,
        ),
        "cpu_mkldnn_untouched": True,
    }


def validate_tf32_evidence(observed: Mapping[str, bool]) -> None:
    """Require every declared selector and the unchanged-CPU scope assertion."""
    requested = observed.get("requested_allow_tf32")
    if type(requested) is not bool or any(type(value) is not bool for value in observed.values()):
        raise ValueError("TF32 evidence requires strict boolean observations")
    if dict(observed) != configured_tf32(requested):
        raise ValueError("TF32 evidence differs from the declared CUDA-only policy")


def validate_device_dtype(torch: Any, device: str, dtype: str) -> None:
    """BF16 requires native support on the selected GPU, never implicit emulation."""
    if dtype != "bfloat16":
        return
    # CPU embeddings retain their existing Torch BF16 software route; native-only
    # admission applies to CUDA. SAM/editors independently require CPU float32.
    if device == "cpu":
        if getattr(torch, "bfloat16", None) is None:
            raise RuntimeError("Torch CPU bfloat16 dtype is unavailable")
        return
    if not device.startswith("cuda"):
        raise RuntimeError("bfloat16 requires a selected CUDA device with native BF16 support")
    try:
        with torch.cuda.device(device):
            supported = torch.cuda.is_bf16_supported(including_emulation=False)
    except Exception as error:
        raise RuntimeError(f"Native bfloat16 support cannot be verified on {device}") from error
    if supported is not True:
        raise RuntimeError(f"Selected device {device} does not support native bfloat16")


@dataclass(frozen=True, slots=True)
class _PrecisionSnapshot:
    cuda_matmul: str
    # Observed only: these selectors are never written by this scope.
    parents_and_cpu: tuple[str, ...]
    cudnn: tuple[str, str]
    cudnn_allow_tf32: bool


def _precision_snapshot(torch: Any) -> _PrecisionSnapshot:
    try:
        backends = torch.backends
        cpu = backends.mkldnn
        snapshot = _PrecisionSnapshot(
            cuda_matmul=backends.cuda.matmul.fp32_precision,
            parents_and_cpu=(
                backends.fp32_precision,
                backends.cudnn.fp32_precision,
                cpu.fp32_precision,
                cpu.matmul.fp32_precision,
                cpu.conv.fp32_precision,
                cpu.rnn.fp32_precision,
            ),
            cudnn=(backends.cudnn.conv.fp32_precision, backends.cudnn.rnn.fp32_precision),
            cudnn_allow_tf32=backends.cudnn.allow_tf32,
        )
    except Exception as error:
        raise RuntimeError("Torch precision selectors cannot be captured exactly") from error
    if (
        snapshot.cuda_matmul not in ("none", "ieee", "tf32")
        or any(value not in ("none", "ieee", "tf32", "bf16") for value in snapshot.parents_and_cpu)
        or any(value not in ("none", "ieee", "tf32") for value in snapshot.cudnn)
        or type(snapshot.cudnn_allow_tf32) is not bool
    ):
        raise RuntimeError("Unknown Torch precision selector")
    return snapshot


def _restore_precision(torch: Any, baseline: _PrecisionSnapshot) -> None:
    # Only CUDA matmul is owned. Never normalize parents, DEFAULT, or CPU policy.
    torch.backends.cuda.matmul.fp32_precision = baseline.cuda_matmul
    if _precision_snapshot(torch) != baseline:
        raise RuntimeError("Torch did not restore the prior TF32 policy exactly")


def _active_precision(baseline: _PrecisionSnapshot, allow_tf32: bool) -> _PrecisionSnapshot:
    return _PrecisionSnapshot(
        cuda_matmul="tf32" if allow_tf32 else "ieee",
        parents_and_cpu=baseline.parents_and_cpu,
        cudnn=baseline.cudnn,
        cudnn_allow_tf32=baseline.cudnn_allow_tf32,
    )


def _precision_evidence(observed: _PrecisionSnapshot, allow_tf32: bool) -> dict[str, bool]:
    evidence = configured_tf32(allow_tf32)
    evidence["cuda_matmul_allow_tf32"] = observed.cuda_matmul == "tf32"
    evidence["cudnn_allow_tf32"] = observed.cudnn_allow_tf32
    evidence["cuda_matmul_fp32_tf32"] = observed.cuda_matmul == "tf32"
    return evidence


def read_tf32(torch: Any) -> tuple[bool, bool]:
    selector = torch.backends.cuda.matmul.fp32_precision
    if selector == "none":
        matmul = torch.backends.cuda.matmul.allow_tf32
    elif selector in ("ieee", "tf32"):
        matmul = selector == "tf32"
    else:
        raise RuntimeError("Unknown Torch CUDA matmul selector")
    values = (matmul, torch.backends.cudnn.allow_tf32)
    if any(type(value) is not bool for value in values):
        raise RuntimeError("Torch TF32 readback must contain booleans")
    return values


@contextmanager
def torch_tf32_scope(torch: Any, allow_tf32: bool) -> Iterator[dict[str, bool]]:
    """Lease only CUDA matmul; require matching, unchanged cuDNN and CPU state.

    This scope is for synchronous model loading/compute, never across an await.
    Process workers and shared library callers use the same restoring contract.
    """
    global _TF32_USERS, _TF32_POLICY, _TF32_TORCH, _TF32_BASELINE
    if type(allow_tf32) is not bool:
        raise ValueError("allow_tf32 must be a strict boolean")
    with _TF32_LOCK:
        environment = tf32_environment(allow_tf32)
        if _TF32_USERS:
            if _TF32_POLICY is not allow_tf32 or _TF32_TORCH is not torch:
                raise RuntimeError("Concurrent Torch services require the same TF32 policy")
            assert _TF32_BASELINE is not None
            observed = _precision_snapshot(torch)
            if observed != _active_precision(_TF32_BASELINE, allow_tf32):
                raise RuntimeError("Torch TF32 policy changed during active execution")
            evidence = _precision_evidence(observed, allow_tf32)
        else:
            baseline = _precision_snapshot(torch)
            # Effective getters cannot distinguish inherited from explicit selectors
            # under a parent override. cuDNN also hides an unrestorable DEFAULT.
            if baseline.parents_and_cpu[:2] != ("none", "none"):
                raise RuntimeError("Torch inherited CUDA precision cannot be captured exactly")
            if baseline.cudnn_allow_tf32 is not allow_tf32 or any(
                (value == "tf32") is not allow_tf32 for value in baseline.cudnn
            ):
                raise RuntimeError("Torch cuDNN baseline must already match the requested policy")
            try:
                torch.backends.cuda.matmul.fp32_precision = "tf32" if allow_tf32 else "ieee"
                observed = _precision_snapshot(torch)
                if observed.cuda_matmul != ("tf32" if allow_tf32 else "ieee"):
                    raise RuntimeError("Torch did not apply the requested TF32 policy")
                if observed != _active_precision(baseline, allow_tf32):
                    raise RuntimeError("Torch changed undeclared precision selectors")
                # Evidence construction is still part of unpublished admission:
                # cancellation/failure here must roll back the already-owned write.
                evidence = _precision_evidence(observed, allow_tf32)
            except BaseException:
                _restore_precision(torch, baseline)
                raise
            _TF32_BASELINE = baseline
            _TF32_POLICY = allow_tf32
            _TF32_TORCH = torch
        # All fallible backend reads finish before the lease is counted/published.
        _TF32_USERS += 1
    try:
        logging.getLogger(__name__).info(
            "Torch precision applied", extra={"tf32": evidence, "tf32_environment": environment}
        )
        yield evidence
    finally:
        with _TF32_LOCK:
            _TF32_USERS -= 1
            assert _TF32_BASELINE is not None
            baseline = _TF32_BASELINE
            try:
                if tf32_environment(allow_tf32) != environment:
                    raise RuntimeError("TF32 environment changed during active execution")
                expected = _active_precision(baseline, allow_tf32)
                if _precision_snapshot(torch) != expected:
                    raise RuntimeError("Torch TF32 policy changed during active execution")
                validate_tf32_evidence(evidence)
            finally:
                if not _TF32_USERS:
                    _TF32_BASELINE = None
                    _TF32_POLICY = None
                    _TF32_TORCH = None
                    _restore_precision(torch, baseline)


def editor_compute_bytes(dtype: str) -> int:
    """Source-qualified FLUX/Qwen allowlist; no aliases or implicit substitution."""
    if dtype == "bfloat16":
        return 2
    if dtype == "float32":
        return 4
    raise ValueError(
        "FLUX.2/Qwen-Image-2.1 compute dtype must be bfloat16 or float32; "
        "float16 is not source-qualified"
    )


def exact_weellm_dtype(base: Any, device: str, requested: Any, torch: Any) -> Any:
    """Refuse the pinned builder's automatic dtype substitution before weight load."""
    validate_device_dtype(torch, device, "bfloat16" if requested is torch.bfloat16 else "float32")
    resolver = getattr(base, "_resolve_dtype", None)
    if not callable(resolver):
        raise RuntimeError("Pinned WeeLLM dtype resolver is unavailable")
    # Torch device context restores the caller device and makes the support probe
    # examine the selected GPU rather than the process default GPU.
    with torch.cuda.device(device):
        resolved = resolver(device, requested)
    if resolved is not requested:
        raise RuntimeError(
            "Requested compute dtype is unsupported on this hardware; substitution is refused"
        )
    return requested
