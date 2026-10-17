"""Bounded host/GPU discovery and fail-closed managed-service admission."""

from __future__ import annotations

import ctypes
import math
import os
import shutil
import subprocess
import sys
import threading
from collections.abc import Callable, Mapping
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator

from image_correction.wait_limits import bounded_wait

GIB_BYTES = 1 << 30
MIB_BYTES = 1 << 20
MAX_MEMINFO_BYTES = 64 * 1024
MAX_NVIDIA_SMI_OUTPUT_BYTES = 64 * 1024
MAX_GPU_DEVICE_COUNT = 64
MAX_CAPACITY_BYTES = (1 << 64) - 1
PROBE_OUTPUT_READ_CHUNK_BYTES = 8 * 1024
PROBE_READER_JOIN_SECONDS = 1.0
GPU_VISIBILITY_ENVIRONMENT_VARIABLES = (
    "CUDA_VISIBLE_DEVICES",
    "NVIDIA_VISIBLE_DEVICES",
)


class ResourceEnvelopeError(RuntimeError):
    """Base error for redacted resource discovery and admission failures."""

    code = "resource_envelope_failed"


class ResourceProbeError(ResourceEnvelopeError):
    """Raised when a bounded system capacity probe cannot be trusted."""

    code = "resource_probe_failed"


class ResourceAdmissionError(ResourceEnvelopeError):
    """Raised before model construction when configured capacity is unavailable."""

    code = "resource_unavailable"


def validate_managed_cuda_environment(
    environment: Mapping[str, str] | None = None,
) -> None:
    """Reject ambiguous logical-to-physical GPU remapping for managed workers."""

    selected = os.environ if environment is None else environment
    if any(name in selected for name in GPU_VISIBILITY_ENVIRONMENT_VARIABLES):
        raise ResourceAdmissionError(
            "Managed CUDA startup does not support ambient GPU visibility remapping."
        )
    device_order = selected.get("CUDA_DEVICE_ORDER")
    if device_order not in {None, "PCI_BUS_ID"}:
        raise ResourceAdmissionError("Managed CUDA startup requires CUDA_DEVICE_ORDER=PCI_BUS_ID.")


class _EvidenceModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class HostResourceEvidence(_EvidenceModel):
    total_bytes: StrictInt = Field(ge=1, le=MAX_CAPACITY_BYTES)
    available_bytes: StrictInt = Field(ge=0, le=MAX_CAPACITY_BYTES)
    requested_bytes: StrictInt | None = Field(default=None, ge=1, le=MAX_CAPACITY_BYTES)
    effective_bytes: StrictInt = Field(ge=1, le=MAX_CAPACITY_BYTES)
    worker_count: StrictInt = Field(ge=1, le=MAX_GPU_DEVICE_COUNT)
    per_worker_bytes: StrictInt = Field(ge=1, le=MAX_CAPACITY_BYTES)

    @model_validator(mode="after")
    def validate_consistency(self) -> HostResourceEvidence:
        if (
            self.available_bytes > self.total_bytes
            or self.effective_bytes > self.available_bytes
            or self.per_worker_bytes != self.effective_bytes // self.worker_count
        ):
            raise ValueError("host resource evidence is inconsistent")
        return self


class DeviceResourceEvidence(_EvidenceModel):
    device_id: StrictInt = Field(ge=0, le=MAX_GPU_DEVICE_COUNT - 1)
    total_bytes: StrictInt = Field(ge=1, le=MAX_CAPACITY_BYTES)
    available_bytes: StrictInt = Field(ge=0, le=MAX_CAPACITY_BYTES)
    requested_bytes: StrictInt | None = Field(default=None, ge=1, le=MAX_CAPACITY_BYTES)
    effective_bytes: StrictInt = Field(ge=1, le=MAX_CAPACITY_BYTES)

    @model_validator(mode="after")
    def validate_consistency(self) -> DeviceResourceEvidence:
        if self.available_bytes > self.total_bytes or self.effective_bytes > self.available_bytes:
            raise ValueError("device resource evidence is inconsistent")
        return self


class ResourceEnvelopeEvidence(_EvidenceModel):
    """Strict serializable form used to bind live evidence to admitted budgets.

    B3 removed the pre-B3 ``adjustments`` list (budgets are no longer clamped), so a recorded
    pre-B3 envelope is refused (``extra="forbid"``) rather than reinterpreted.
    """

    host: HostResourceEvidence
    devices: tuple[DeviceResourceEvidence, ...]
    effective_device_vram_bytes: StrictInt | None = Field(
        default=None,
        ge=1,
        le=MAX_CAPACITY_BYTES,
    )

    @model_validator(mode="after")
    def validate_consistency(self) -> ResourceEnvelopeEvidence:
        identifiers = tuple(item.device_id for item in self.devices)
        if len(set(identifiers)) != len(identifiers):
            raise ValueError("resource evidence repeats a device")
        if self.effective_device_vram_bytes is None:
            if self.devices:
                raise ValueError("resource evidence is missing its device budget summary")
        elif not self.devices or any(
            item.effective_bytes != self.effective_device_vram_bytes for item in self.devices
        ):
            raise ValueError("resource evidence has an inconsistent device budget summary")
        return self

    @classmethod
    def from_envelope(cls, envelope: ResourceEnvelope) -> ResourceEnvelopeEvidence:
        return cls.model_validate(envelope.evidence())


@dataclass(frozen=True, slots=True)
class HostMemory:
    total_bytes: int
    available_bytes: int

    def __post_init__(self) -> None:
        _validate_capacity(self.total_bytes, self.available_bytes, "host memory")


@dataclass(frozen=True, slots=True)
class DeviceMemory:
    device_id: int
    total_bytes: int
    available_bytes: int

    def __post_init__(self) -> None:
        if (
            type(self.device_id) is not int
            or self.device_id < 0
            or self.device_id >= MAX_GPU_DEVICE_COUNT
        ):
            raise ValueError("GPU device ID is outside its supported range")
        _validate_capacity(self.total_bytes, self.available_bytes, "GPU memory")


@dataclass(frozen=True, slots=True)
class ResourceInventory:
    host: HostMemory
    devices: tuple[DeviceMemory, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.host, HostMemory) or type(self.devices) is not tuple:
            raise ValueError("resource inventory must be immutable")
        if any(not isinstance(item, DeviceMemory) for item in self.devices):
            raise ValueError("GPU inventory item is invalid")
        identifiers = tuple(item.device_id for item in self.devices)
        if len(identifiers) > MAX_GPU_DEVICE_COUNT or len(set(identifiers)) != len(identifiers):
            raise ValueError("GPU inventory contains too many or duplicate devices")


@dataclass(frozen=True, slots=True)
class DeviceResourceBudget:
    device_id: int
    total_bytes: int
    available_bytes: int
    requested_bytes: int | None
    effective_bytes: int

    def __post_init__(self) -> None:
        DeviceMemory(self.device_id, self.total_bytes, self.available_bytes)
        if self.requested_bytes is not None and (
            type(self.requested_bytes) is not int or self.requested_bytes < 1
        ):
            raise ValueError("requested device budget is invalid")
        if (
            type(self.effective_bytes) is not int
            or not 1 <= self.effective_bytes <= self.total_bytes
            or self.effective_bytes > self.available_bytes
        ):
            raise ValueError("effective device budget is invalid")


@dataclass(frozen=True, slots=True)
class ResourceEnvelope:
    """Validated immutable capacity snapshot and effective managed-service budgets."""

    host_total_bytes: int
    host_available_bytes: int
    requested_host_ram_bytes: int | None
    effective_host_ram_bytes: int
    host_worker_count: int
    per_worker_host_ram_bytes: int
    device_budgets: tuple[DeviceResourceBudget, ...]
    effective_device_vram_bytes: int | None

    def __post_init__(self) -> None:
        HostMemory(self.host_total_bytes, self.host_available_bytes)
        if self.requested_host_ram_bytes is not None and (
            type(self.requested_host_ram_bytes) is not int or self.requested_host_ram_bytes < 1
        ):
            raise ValueError("requested host budget is invalid")
        if (
            type(self.effective_host_ram_bytes) is not int
            or not 1 <= self.effective_host_ram_bytes <= self.host_total_bytes
            or self.effective_host_ram_bytes > self.host_available_bytes
            or type(self.host_worker_count) is not int
            or not 1 <= self.host_worker_count <= MAX_GPU_DEVICE_COUNT
            or type(self.per_worker_host_ram_bytes) is not int
            or self.per_worker_host_ram_bytes < 1
            or self.per_worker_host_ram_bytes
            != self.effective_host_ram_bytes // self.host_worker_count
        ):
            raise ValueError("host resource budget is invalid")
        if type(self.device_budgets) is not tuple or any(
            not isinstance(item, DeviceResourceBudget) for item in self.device_budgets
        ):
            raise ValueError("device resource budgets must be immutable")
        identifiers = tuple(item.device_id for item in self.device_budgets)
        if len(set(identifiers)) != len(identifiers):
            raise ValueError("device resource budgets repeat a device")
        if self.effective_device_vram_bytes is None:
            if self.device_budgets:
                raise ValueError("device budget summary is missing")
        elif (
            type(self.effective_device_vram_bytes) is not int
            or self.effective_device_vram_bytes < 1
            or not self.device_budgets
            or any(
                item.effective_bytes != self.effective_device_vram_bytes
                for item in self.device_budgets
            )
        ):
            raise ValueError("device budget summary is inconsistent")

    def evidence(self) -> dict[str, object]:
        """Return structured non-secret evidence suitable for lifecycle reports."""

        return {
            "host": {
                "total_bytes": self.host_total_bytes,
                "available_bytes": self.host_available_bytes,
                "requested_bytes": self.requested_host_ram_bytes,
                "effective_bytes": self.effective_host_ram_bytes,
                "worker_count": self.host_worker_count,
                "per_worker_bytes": self.per_worker_host_ram_bytes,
            },
            "devices": tuple(
                {
                    "device_id": item.device_id,
                    "total_bytes": item.total_bytes,
                    "available_bytes": item.available_bytes,
                    "requested_bytes": item.requested_bytes,
                    "effective_bytes": item.effective_bytes,
                }
                for item in self.device_budgets
            ),
            "effective_device_vram_bytes": self.effective_device_vram_bytes,
        }


ResourceInventoryProbe = Callable[[float, bool], ResourceInventory]


def _require_probe_timeout(timeout_seconds: float) -> None:
    # The deadline is a profile value with no source ceiling (decision 315, B3).
    if (
        isinstance(timeout_seconds, bool)
        or not isinstance(timeout_seconds, (int, float))
        or not math.isfinite(timeout_seconds)
        or timeout_seconds <= 0
    ):
        raise ValueError("resource probe timeout must be finite and positive")


def discover_resource_inventory(timeout_seconds: float, include_gpus: bool) -> ResourceInventory:
    """Discover local capacity without shell use or model/runtime initialization."""

    _require_probe_timeout(timeout_seconds)
    if type(include_gpus) is not bool:
        raise TypeError("GPU discovery selection must be boolean")
    host = probe_host_memory()
    devices = probe_nvidia_gpu_memory(float(timeout_seconds)) if include_gpus else ()
    return ResourceInventory(host=host, devices=devices)


def probe_host_memory(
    *,
    platform_name: str | None = None,
    linux_reader: Callable[[], str] | None = None,
    windows_provider: Callable[[], tuple[int, int]] | None = None,
) -> HostMemory:
    """Read physical host-memory totals through an injectable platform adapter."""

    selected = sys.platform if platform_name is None else platform_name
    if selected == "win32":
        try:
            total_bytes, available_bytes = (
                _windows_memory_status() if windows_provider is None else windows_provider()
            )
            return HostMemory(total_bytes=total_bytes, available_bytes=available_bytes)
        except ResourceProbeError:
            raise
        except Exception:
            raise ResourceProbeError("Windows host-memory probe failed.") from None
    if selected.startswith("linux"):
        try:
            text = _read_linux_meminfo() if linux_reader is None else linux_reader()
            return parse_linux_meminfo(text)
        except ResourceProbeError:
            raise
        except Exception:
            raise ResourceProbeError("Linux host-memory probe failed.") from None
    raise ResourceProbeError("Host-memory discovery is unsupported on this platform.")


def parse_linux_meminfo(text: str) -> HostMemory:
    """Parse only the bounded Linux physical-memory fields used for admission."""

    if not isinstance(text, str) or len(text) > MAX_MEMINFO_BYTES:
        raise ResourceProbeError("Linux host-memory probe returned invalid bounded output.")
    try:
        encoded_length = len(text.encode("utf-8"))
    except UnicodeError:
        raise ResourceProbeError(
            "Linux host-memory probe returned invalid bounded output."
        ) from None
    if encoded_length > MAX_MEMINFO_BYTES:
        raise ResourceProbeError("Linux host-memory probe returned invalid bounded output.")
    values: dict[str, int] = {}
    for line in text.splitlines():
        key, separator, remainder = line.partition(":")
        if not separator or key not in {"MemTotal", "MemAvailable"}:
            continue
        if key in values:
            raise ResourceProbeError("Linux host-memory probe repeated a required field.")
        fields = remainder.split()
        if len(fields) != 2 or fields[1] != "kB" or not fields[0].isdigit():
            raise ResourceProbeError("Linux host-memory probe returned an invalid field.")
        if len(fields[0]) > 20:
            raise ResourceProbeError("Linux host-memory probe returned an invalid field.")
        try:
            value_kib = int(fields[0])
        except ValueError:
            raise ResourceProbeError("Linux host-memory probe returned an invalid field.") from None
        if value_kib > MAX_CAPACITY_BYTES // 1024:
            raise ResourceProbeError("Linux host-memory probe returned an invalid field.")
        values[key] = value_kib * 1024
    if set(values) != {"MemTotal", "MemAvailable"}:
        raise ResourceProbeError("Linux host-memory probe omitted a required field.")
    try:
        return HostMemory(values["MemTotal"], values["MemAvailable"])
    except ValueError:
        raise ResourceProbeError("Linux host-memory capacity is invalid.") from None


def probe_nvidia_gpu_memory(
    timeout_seconds: float,
    *,
    executable_finder: Callable[[str], str | None] = shutil.which,
    runner: Callable[..., subprocess.CompletedProcess[bytes]] | None = None,
) -> tuple[DeviceMemory, ...]:
    """Query per-device NVIDIA memory through one bounded no-shell prerequisite call."""

    _require_probe_timeout(timeout_seconds)
    try:
        executable = executable_finder("nvidia-smi")
    except Exception:
        raise ResourceProbeError("NVIDIA GPU inventory is unavailable.") from None
    if (
        not isinstance(executable, str)
        or not executable
        or len(executable) > 4_096
        or any(character in executable for character in "\r\n\x00")
    ):
        raise ResourceProbeError("NVIDIA GPU inventory is unavailable.")
    command = (
        executable,
        "--query-gpu=index,memory.total,memory.free",
        "--format=csv,noheader,nounits",
    )
    creation_flags = 0
    if sys.platform == "win32":
        value = getattr(subprocess, "CREATE_NO_WINDOW", None)
        if type(value) is not int:
            raise ResourceProbeError("Windows GPU inventory launch support is unavailable.")
        creation_flags = value
    try:
        if runner is None:
            completed = _run_bounded_probe_process(
                command,
                timeout_seconds=timeout_seconds,
                creation_flags=creation_flags,
            )
        else:
            completed = runner(
                command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                shell=False,
                timeout=timeout_seconds,
                check=False,
                creationflags=creation_flags,
            )
    except (OSError, subprocess.SubprocessError):
        raise ResourceProbeError("NVIDIA GPU inventory probe failed.") from None
    returncode = getattr(completed, "returncode", None)
    if type(returncode) is not int or returncode != 0:
        raise ResourceProbeError("NVIDIA GPU inventory probe failed.")
    output = getattr(completed, "stdout", None)
    if not isinstance(output, bytes) or len(output) > MAX_NVIDIA_SMI_OUTPUT_BYTES:
        raise ResourceProbeError("NVIDIA GPU inventory returned invalid bounded output.")
    return parse_nvidia_smi_memory(output)


def _run_bounded_probe_process(
    command: tuple[str, ...],
    *,
    timeout_seconds: float,
    creation_flags: int,
) -> subprocess.CompletedProcess[bytes]:
    """Capture a prerequisite probe without allowing an unbounded pipe allocation."""

    try:
        process = subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            shell=False,
            creationflags=creation_flags,
        )
    except OSError:
        raise ResourceProbeError("NVIDIA GPU inventory probe failed.") from None
    stdout = process.stdout
    if stdout is None:
        _kill_and_reap_probe(process)
        raise ResourceProbeError("NVIDIA GPU inventory probe failed.")

    output = bytearray()
    overflow = threading.Event()
    reader_failed = threading.Event()

    def read_stdout() -> None:
        try:
            while chunk := stdout.read(PROBE_OUTPUT_READ_CHUNK_BYTES):
                remaining = MAX_NVIDIA_SMI_OUTPUT_BYTES + 1 - len(output)
                if remaining > 0:
                    output.extend(chunk[:remaining])
                if len(output) > MAX_NVIDIA_SMI_OUTPUT_BYTES or len(chunk) > remaining:
                    overflow.set()
                    _kill_probe(process)
                    return
        except (OSError, ValueError):
            reader_failed.set()
            _kill_probe(process)

    reader = threading.Thread(target=read_stdout, name="nvidia-smi-reader", daemon=True)
    reader_started = False
    try:
        reader.start()
        reader_started = True
        timed_out = False
        try:
            process.wait(timeout=bounded_wait(timeout_seconds))
        except subprocess.TimeoutExpired:
            timed_out = True
            _kill_and_reap_probe(process)
        reader.join(PROBE_READER_JOIN_SECONDS)
        if reader.is_alive():
            _kill_and_reap_probe(process)
            _close_probe_stream(stdout)
            reader.join(PROBE_READER_JOIN_SECONDS)
        else:
            stdout.close()
    except BaseException as error:
        _kill_and_reap_probe(process)
        _close_probe_stream(stdout)
        if reader_started:
            _join_probe_reader(reader)
        if isinstance(error, (KeyboardInterrupt, SystemExit)):
            raise
        raise ResourceProbeError("NVIDIA GPU inventory probe failed.") from None

    if timed_out or reader.is_alive() or reader_failed.is_set():
        raise ResourceProbeError("NVIDIA GPU inventory probe failed.")
    if overflow.is_set():
        raise ResourceProbeError("NVIDIA GPU inventory returned invalid bounded output.")
    return subprocess.CompletedProcess(command, process.returncode, stdout=bytes(output))


def _kill_probe(process: subprocess.Popen[bytes]) -> None:
    with suppress(Exception):
        process.kill()


def _kill_and_reap_probe(process: subprocess.Popen[bytes]) -> None:
    _kill_probe(process)
    with suppress(Exception):
        process.wait(timeout=PROBE_READER_JOIN_SECONDS)


def _close_probe_stream(stream: object) -> None:
    with suppress(Exception):
        close = getattr(stream, "close", None)
        if callable(close):
            close()


def _join_probe_reader(reader: threading.Thread) -> None:
    with suppress(Exception):
        reader.join(PROBE_READER_JOIN_SECONDS)


def parse_nvidia_smi_memory(output: bytes) -> tuple[DeviceMemory, ...]:
    """Parse the exact index/total/free MiB query without exposing raw output."""

    if not isinstance(output, bytes) or len(output) > MAX_NVIDIA_SMI_OUTPUT_BYTES:
        raise ResourceProbeError("NVIDIA GPU inventory returned invalid bounded output.")
    try:
        text = output.decode("ascii", errors="strict")
    except UnicodeDecodeError:
        raise ResourceProbeError("NVIDIA GPU inventory encoding is invalid.") from None
    devices: list[DeviceMemory] = []
    for line in text.splitlines():
        fields = tuple(field.strip() for field in line.split(","))
        if len(fields) != 3 or any(not field.isdigit() for field in fields):
            raise ResourceProbeError("NVIDIA GPU inventory field is invalid.")
        if any(len(field) > 20 for field in fields):
            raise ResourceProbeError("NVIDIA GPU inventory field is invalid.")
        try:
            device_id, total_mib, available_mib = (int(field) for field in fields)
            if total_mib > MAX_CAPACITY_BYTES // MIB_BYTES:
                raise ValueError("capacity exceeds bound")
            devices.append(
                DeviceMemory(
                    device_id=device_id,
                    total_bytes=total_mib * MIB_BYTES,
                    available_bytes=available_mib * MIB_BYTES,
                )
            )
        except ValueError:
            raise ResourceProbeError("NVIDIA GPU inventory capacity is invalid.") from None
        if len(devices) > MAX_GPU_DEVICE_COUNT:
            raise ResourceProbeError("NVIDIA GPU inventory exceeds its device bound.")
    if not devices:
        raise ResourceProbeError("NVIDIA GPU inventory is empty.")
    identifiers = tuple(item.device_id for item in devices)
    if len(set(identifiers)) != len(identifiers):
        raise ResourceProbeError("NVIDIA GPU inventory identity is invalid.")
    return tuple(devices)


def evaluate_resource_envelope(
    inventory: ResourceInventory,
    *,
    selected_device_ids: tuple[int, ...],
    worker_ram_budget_bytes: int,
    device_vram_budget_bytes: int | None,
    device_vram_reserve_bytes: int,
    host_worker_count: int,
) -> ResourceEnvelope:
    """Admit the declared budgets against current capacity; never reduce one (B3).

    The host must have ``host_worker_count * worker_ram_budget_bytes`` available. Each
    selected GPU must exist and hold ``budget + reserve`` in total and free now (one worker per
    GPU). A budget that does not fit is refused (``ResourceAdmissionError``), never clamped.
    """

    for value in (worker_ram_budget_bytes, device_vram_reserve_bytes):
        if type(value) is not int or value < 0:
            raise ValueError("resource budgets must be non-negative integer byte counts")
    if worker_ram_budget_bytes < 1:
        raise ValueError("the worker RAM budget must be positive")
    if device_vram_budget_bytes is not None and (
        type(device_vram_budget_bytes) is not int or device_vram_budget_bytes < 1
    ):
        raise ValueError("the device VRAM budget must be a positive integer byte count")
    if type(host_worker_count) is not int or not 1 <= host_worker_count <= MAX_GPU_DEVICE_COUNT:
        raise ValueError("host worker count is outside its supported range")
    if (
        type(selected_device_ids) is not tuple
        or len(selected_device_ids) > MAX_GPU_DEVICE_COUNT
        or any(
            type(device_id) is not int or device_id < 0 or device_id >= MAX_GPU_DEVICE_COUNT
            for device_id in selected_device_ids
        )
        or len(set(selected_device_ids)) != len(selected_device_ids)
    ):
        raise ValueError("selected GPU IDs must be a unique non-negative tuple")
    if (device_vram_budget_bytes is None) != (not selected_device_ids):
        raise ValueError("a device VRAM budget is declared exactly when GPUs are selected")
    if device_vram_budget_bytes is None and device_vram_reserve_bytes != 0:
        raise ValueError("a device VRAM reserve requires a device VRAM budget")
    host_need = worker_ram_budget_bytes * host_worker_count
    if inventory.host.total_bytes < host_need:
        raise ResourceAdmissionError("Host RAM is below the configured RAM budget.")
    if inventory.host.available_bytes < host_need:
        raise ResourceAdmissionError("Currently available host RAM cannot satisfy the budget.")
    device_need = (
        None
        if device_vram_budget_bytes is None
        else device_vram_budget_bytes + device_vram_reserve_bytes
    )
    by_id = {item.device_id: item for item in inventory.devices}
    device_budgets: list[DeviceResourceBudget] = []
    for device_id in selected_device_ids:
        assert device_need is not None
        discovered = by_id.get(device_id)
        if discovered is None:
            raise ResourceAdmissionError("A selected GPU is missing from the local inventory.")
        if discovered.total_bytes < device_need:
            raise ResourceAdmissionError("Selected GPU VRAM is below the budget plus reserve.")
        if discovered.available_bytes < device_need:
            raise ResourceAdmissionError("Currently available GPU VRAM cannot satisfy the budget.")
        device_budgets.append(
            DeviceResourceBudget(
                device_id=device_id,
                total_bytes=discovered.total_bytes,
                available_bytes=discovered.available_bytes,
                requested_bytes=device_need,
                effective_bytes=device_need,
            )
        )
    return ResourceEnvelope(
        host_total_bytes=inventory.host.total_bytes,
        host_available_bytes=inventory.host.available_bytes,
        requested_host_ram_bytes=host_need,
        effective_host_ram_bytes=host_need,
        host_worker_count=host_worker_count,
        per_worker_host_ram_bytes=worker_ram_budget_bytes,
        device_budgets=tuple(device_budgets),
        effective_device_vram_bytes=device_need,
    )


def _validate_capacity(total_bytes: int, available_bytes: int, label: str) -> None:
    if (
        type(total_bytes) is not int
        or type(available_bytes) is not int
        or total_bytes < 1
        or total_bytes > MAX_CAPACITY_BYTES
        or available_bytes < 0
        or available_bytes > total_bytes
    ):
        raise ValueError(f"{label} capacity is invalid")


def _read_linux_meminfo() -> str:
    try:
        with Path("/proc/meminfo").open("rb") as stream:
            data = stream.read(MAX_MEMINFO_BYTES + 1)
    except OSError:
        raise ResourceProbeError("Linux host-memory probe failed.") from None
    if len(data) > MAX_MEMINFO_BYTES:
        raise ResourceProbeError("Linux host-memory probe returned oversized output.")
    try:
        return data.decode("ascii", errors="strict")
    except UnicodeDecodeError:
        raise ResourceProbeError("Linux host-memory probe encoding is invalid.") from None


def _windows_memory_status() -> tuple[int, int]:
    class MemoryStatusEx(ctypes.Structure):
        _fields_ = (
            ("length", ctypes.c_ulong),
            ("memory_load", ctypes.c_ulong),
            ("total_physical", ctypes.c_ulonglong),
            ("available_physical", ctypes.c_ulonglong),
            ("total_page_file", ctypes.c_ulonglong),
            ("available_page_file", ctypes.c_ulonglong),
            ("total_virtual", ctypes.c_ulonglong),
            ("available_virtual", ctypes.c_ulonglong),
            ("available_extended_virtual", ctypes.c_ulonglong),
        )

    status = MemoryStatusEx()
    status.length = ctypes.sizeof(status)
    loader = getattr(ctypes, "windll", None)
    kernel32 = None if loader is None else getattr(loader, "kernel32", None)
    global_memory_status = (
        None if kernel32 is None else getattr(kernel32, "GlobalMemoryStatusEx", None)
    )
    if not callable(global_memory_status):
        raise ResourceProbeError("Windows host-memory probe capability is unavailable.")
    try:
        succeeded = global_memory_status(ctypes.byref(status))
    except (OSError, TypeError):
        raise ResourceProbeError("Windows host-memory probe failed.") from None
    if not succeeded:
        raise ResourceProbeError("Windows host-memory probe failed.")
    return int(status.total_physical), int(status.available_physical)
