from __future__ import annotations

import io
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import FrozenInstanceError, replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from image_correction import resource_envelope as resource_envelope_module
from image_correction.resource_envelope import (
    GIB_BYTES,
    MAX_CAPACITY_BYTES,
    MAX_GPU_DEVICE_COUNT,
    MAX_MEMINFO_BYTES,
    DeviceMemory,
    DeviceResourceBudget,
    HostMemory,
    ResourceAdjustment,
    ResourceAdjustmentCode,
    ResourceAdjustmentEvidence,
    ResourceAdmissionError,
    ResourceEnvelope,
    ResourceEnvelopeEvidence,
    ResourceInventory,
    ResourceProbeError,
    evaluate_resource_envelope,
    gib_to_bytes,
    parse_linux_meminfo,
    parse_nvidia_smi_memory,
    probe_host_memory,
    probe_nvidia_gpu_memory,
    validate_managed_cuda_environment,
)


def _gib(value: float) -> int:
    return int(value * GIB_BYTES)


def _inventory(
    *,
    host_total: float = 32,
    host_available: float = 24,
    devices: tuple[tuple[int, float, float], ...] = ((0, 8, 8),),
) -> ResourceInventory:
    return ResourceInventory(
        host=HostMemory(_gib(host_total), _gib(host_available)),
        devices=tuple(
            DeviceMemory(device_id, _gib(total), _gib(available))
            for device_id, total, available in devices
        ),
    )


def _evaluate(
    inventory: ResourceInventory,
    *,
    selected_device_ids: tuple[int, ...] = (0,),
    minimum_host_ram_gb: float = 4.0,
    minimum_device_vram_gb: float = 1.0,
    maximum_ram_fraction: float = 0.85,
    maximum_vram_fraction: float = 0.85,
    requested_host_ram_gb: float | None = 16.0,
    requested_device_vram_gb: float | None = 6.0,
    device_vram_reserve_gb: float | None = 1.0,
    host_worker_count: int = 1,
):
    return evaluate_resource_envelope(
        inventory,
        selected_device_ids=selected_device_ids,
        minimum_host_ram_gb=minimum_host_ram_gb,
        minimum_device_vram_gb=minimum_device_vram_gb,
        maximum_ram_fraction=maximum_ram_fraction,
        maximum_vram_fraction=maximum_vram_fraction,
        requested_host_ram_gb=requested_host_ram_gb,
        requested_device_vram_gb=requested_device_vram_gb,
        device_vram_reserve_gb=device_vram_reserve_gb,
        host_worker_count=host_worker_count,
    )


def test_windows_and_linux_host_memory_adapters_are_injectable() -> None:
    windows = probe_host_memory(
        platform_name="win32",
        windows_provider=lambda: (_gib(32), _gib(12)),
    )
    linux = probe_host_memory(
        platform_name="linux",
        linux_reader=lambda: "MemTotal:       33554432 kB\nMemAvailable:   12582912 kB\n",
    )

    assert windows == linux == HostMemory(_gib(32), _gib(12))
    with pytest.raises(ResourceProbeError, match="omitted"):
        probe_host_memory(platform_name="linux", linux_reader=lambda: "MemTotal: 1 kB\n")
    with pytest.raises(ResourceProbeError, match="repeated"):
        parse_linux_meminfo("MemTotal: 8 kB\nMemTotal: 8 kB\nMemAvailable: 4 kB\n")


@pytest.mark.parametrize(
    ("meminfo", "error"),
    [
        (123, "invalid bounded output"),
        ("MemTotal: 8 GB\nMemAvailable: 4 kB\n", "invalid field"),
        ("MemTotal: -8 kB\nMemAvailable: 4 kB\n", "invalid field"),
        ("MemTotal: 123456789012345678901 kB\nMemAvailable: 4 kB\n", "invalid field"),
        ("MemTotal: 8 kB\nMemAvailable: 9 kB\n", "capacity is invalid"),
    ],
)
def test_linux_memory_parser_rejects_malformed_or_impossible_inventory(
    meminfo: object,
    error: str,
) -> None:
    with pytest.raises(ResourceProbeError, match=error):
        parse_linux_meminfo(meminfo)  # type: ignore[arg-type]


def test_host_probe_redacts_adapter_errors_and_rejects_unknown_platform() -> None:
    def broken_windows_provider() -> tuple[int, int]:
        raise OSError("private device details")

    def broken_linux_reader() -> str:
        raise OSError("private proc contents")

    with pytest.raises(ResourceProbeError, match="Windows host-memory probe failed") as win_error:
        probe_host_memory(platform_name="win32", windows_provider=broken_windows_provider)
    with pytest.raises(ResourceProbeError, match="Linux host-memory probe failed") as linux_error:
        probe_host_memory(platform_name="linux", linux_reader=broken_linux_reader)
    with pytest.raises(ResourceProbeError, match="unsupported"):
        probe_host_memory(platform_name="darwin")
    assert "private" not in str(win_error.value)
    assert "private" not in str(linux_error.value)


def test_native_platform_memory_probe_adapters_fail_closed_on_unavailable_capabilities(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(resource_envelope_module.ctypes, "windll", None, raising=False)
    with pytest.raises(ResourceProbeError, match="capability is unavailable"):
        resource_envelope_module._windows_memory_status()

    def failed_probe(_status: object) -> int:
        return 0

    monkeypatch.setattr(
        resource_envelope_module.ctypes,
        "windll",
        SimpleNamespace(kernel32=SimpleNamespace(GlobalMemoryStatusEx=failed_probe)),
        raising=False,
    )
    with pytest.raises(ResourceProbeError, match="probe failed"):
        resource_envelope_module._windows_memory_status()

    def successful_probe(status_pointer: object) -> int:
        status_pointer._obj.total_physical = _gib(32)  # type: ignore[attr-defined]
        status_pointer._obj.available_physical = _gib(12)  # type: ignore[attr-defined]
        return 1

    monkeypatch.setattr(
        resource_envelope_module.ctypes,
        "windll",
        SimpleNamespace(kernel32=SimpleNamespace(GlobalMemoryStatusEx=successful_probe)),
        raising=False,
    )
    assert resource_envelope_module._windows_memory_status() == (_gib(32), _gib(12))


@pytest.mark.parametrize(
    ("data", "error"),
    [
        (b"x" * (MAX_MEMINFO_BYTES + 1), "oversized"),
        (b"MemTotal: 8 kB\n\xff", "encoding"),
    ],
    ids=["oversized", "non-ascii"],
)
def test_linux_native_reader_rejects_oversized_or_non_ascii_input(
    monkeypatch: pytest.MonkeyPatch,
    data: bytes,
    error: str,
) -> None:
    real_open = Path.open

    def fake_open(path: Path, *args: object, **kwargs: object) -> io.BytesIO:
        if path == Path("/proc/meminfo"):
            return io.BytesIO(data)
        return real_open(path, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(Path, "open", fake_open)
    with pytest.raises(ResourceProbeError, match=error):
        resource_envelope_module._read_linux_meminfo()


def test_inventory_discovery_respects_gpu_selection_and_rejects_invalid_controls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    host = HostMemory(_gib(32), _gib(16))
    device = DeviceMemory(2, _gib(8), _gib(6))
    observed: list[float] = []

    monkeypatch.setattr(resource_envelope_module, "probe_host_memory", lambda: host)

    def gpu_probe(timeout: float) -> tuple[DeviceMemory, ...]:
        observed.append(timeout)
        return (device,)

    monkeypatch.setattr(resource_envelope_module, "probe_nvidia_gpu_memory", gpu_probe)
    assert resource_envelope_module.discover_resource_inventory(2.5, False) == ResourceInventory(
        host, ()
    )
    assert observed == []
    assert resource_envelope_module.discover_resource_inventory(3.5, True) == ResourceInventory(
        host, (device,)
    )
    assert observed == [3.5]

    with pytest.raises(ValueError, match="probe timeout"):
        resource_envelope_module.discover_resource_inventory(float("nan"), True)
    with pytest.raises(TypeError, match="boolean"):
        resource_envelope_module.discover_resource_inventory(1.0, 1)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("output", "error"),
    [
        (b"0, 8, 4\n\xff", "encoding"),
        (b"0, 0, 0\n", "capacity"),
        (b"0, 8, 9\n", "capacity"),
        (b"0, 999999999999999999999, 1\n", "field"),
    ],
)
def test_gpu_parser_rejects_invalid_capacity_and_encoding(output: bytes, error: str) -> None:
    with pytest.raises(ResourceProbeError, match=error):
        parse_nvidia_smi_memory(output)


def test_resource_gib_conversion_rejects_positive_sub_byte_values() -> None:
    with pytest.raises(ValueError, match="below one byte"):
        gib_to_bytes(1 / (GIB_BYTES * 2))
    with pytest.raises(ValueError, match="exceeds"):
        gib_to_bytes((MAX_CAPACITY_BYTES + 1) / GIB_BYTES)


def test_nvidia_inventory_parser_and_probe_timeout_are_redacted() -> None:
    devices = parse_nvidia_smi_memory(b"0, 8192, 7168\n2, 24576, 20480\n")
    assert devices == (
        DeviceMemory(0, 8_192 << 20, 7_168 << 20),
        DeviceMemory(2, 24_576 << 20, 20_480 << 20),
    )

    def timeout_runner(*_args, **_kwargs):
        raise subprocess.TimeoutExpired("private-command", 0.1, output=b"private-output")

    with pytest.raises(ResourceProbeError, match="probe failed") as caught:
        probe_nvidia_gpu_memory(
            0.1,
            executable_finder=lambda _name: "nvidia-smi",
            runner=timeout_runner,
        )
    assert "private" not in str(caught.value)
    with pytest.raises(ResourceProbeError, match="field is invalid"):
        parse_nvidia_smi_memory(b"0, not-a-number, 1\n")
    with pytest.raises(ResourceProbeError, match="invalid"):
        parse_nvidia_smi_memory(b"9" * 5_000 + b", 1, 1\n")


def test_nvidia_probe_rejects_nonzero_duplicate_empty_and_oversized_results() -> None:
    def nonzero_runner(*_args, **_kwargs):
        return subprocess.CompletedProcess((), 7, stdout=b"private output")

    with pytest.raises(ResourceProbeError, match="probe failed") as caught:
        probe_nvidia_gpu_memory(
            1.0,
            executable_finder=lambda _name: "nvidia-smi",
            runner=nonzero_runner,
        )
    assert "private" not in str(caught.value)
    with pytest.raises(ResourceProbeError, match="identity"):
        parse_nvidia_smi_memory(b"0, 8192, 8192\n0, 8192, 8192\n")
    with pytest.raises(ResourceProbeError, match="empty"):
        parse_nvidia_smi_memory(b"")
    with pytest.raises(ResourceProbeError, match="bounded"):
        parse_nvidia_smi_memory(b"0" * (64 * 1024 + 1))
    with pytest.raises(ResourceProbeError, match="unavailable"):
        probe_nvidia_gpu_memory(1.0, executable_finder=lambda _name: None)
    with pytest.raises(ValueError, match="timeout"):
        probe_nvidia_gpu_memory(0.0)
    with pytest.raises(ValueError, match="timeout"):
        probe_nvidia_gpu_memory(60.01)
    with pytest.raises(ResourceProbeError, match="unavailable"):
        probe_nvidia_gpu_memory(
            1.0,
            executable_finder=lambda _name: (_ for _ in ()).throw(OSError("private")),
        )
    with pytest.raises(ResourceProbeError, match="unavailable"):
        probe_nvidia_gpu_memory(
            1.0,
            executable_finder=lambda _name: "bad\nexecutable",
        )
    with pytest.raises(ResourceProbeError, match="probe failed"):
        probe_nvidia_gpu_memory(
            1.0,
            executable_finder=lambda _name: "nvidia-smi",
            runner=lambda *_args, **_kwargs: SimpleNamespace(stdout=b"0, 1, 1\n"),
        )


def test_default_probe_runner_stops_capturing_at_the_output_bound() -> None:
    command = (
        sys.executable,
        "-c",
        "import sys; sys.stdout.buffer.write(b'x' * (64 * 1024 + 1))",
    )

    with pytest.raises(ResourceProbeError, match="bounded output"):
        resource_envelope_module._run_bounded_probe_process(
            command,
            timeout_seconds=2.0,
            creation_flags=0,
        )


@pytest.mark.parametrize(
    "failure_point",
    ["reader_start", "process_wait", "stream_close", "reader_join"],
)
def test_default_probe_runner_kills_and_reaps_every_post_launch_failure(
    monkeypatch: pytest.MonkeyPatch,
    failure_point: str,
) -> None:
    class Stdout:
        def read(self, _size: int) -> bytes:
            return b""

        def close(self) -> None:
            if failure_point == "stream_close":
                raise RuntimeError("private close failure")
            return None

    class Process:
        def __init__(self) -> None:
            self.stdout = Stdout()
            self.returncode = None
            self.kill_count = 0
            self.wait_count = 0

        def kill(self) -> None:
            self.kill_count += 1

        def wait(self, *, timeout: float) -> int:
            del timeout
            self.wait_count += 1
            if failure_point == "process_wait":
                raise OSError("private wait failure")
            self.returncode = -9
            return self.returncode

    process = Process()
    monkeypatch.setattr(resource_envelope_module.subprocess, "Popen", lambda *_a, **_kw: process)
    if failure_point == "reader_start":
        monkeypatch.setattr(
            resource_envelope_module.threading.Thread,
            "start",
            lambda _self: (_ for _ in ()).throw(RuntimeError("private start failure")),
        )
    if failure_point == "reader_join":
        monkeypatch.setattr(
            resource_envelope_module.threading.Thread,
            "join",
            lambda _self, _timeout=None: (_ for _ in ()).throw(
                RuntimeError("private join failure")
            ),
        )

    with pytest.raises(ResourceProbeError, match="probe failed") as caught:
        probe_nvidia_gpu_memory(
            1.0,
            executable_finder=lambda _name: "nvidia-smi",
        )

    assert caught.value.__cause__ is None
    assert "private" not in str(caught.value)
    assert process.kill_count >= 1
    assert process.wait_count >= 1


@pytest.mark.parametrize(
    "environment",
    [
        {"CUDA_VISIBLE_DEVICES": "3"},
        {"CUDA_VISIBLE_DEVICES": ""},
        {"NVIDIA_VISIBLE_DEVICES": "GPU-private"},
        {"CUDA_DEVICE_ORDER": "FASTEST_FIRST"},
    ],
)
def test_managed_cuda_rejects_ambiguous_ambient_device_mapping(
    environment: dict[str, str],
) -> None:
    with pytest.raises(ResourceAdmissionError, match="Managed CUDA startup"):
        validate_managed_cuda_environment(environment)

    validate_managed_cuda_environment({})
    validate_managed_cuda_environment({"CUDA_DEVICE_ORDER": "PCI_BUS_ID"})


@pytest.mark.parametrize("fraction", [float("nan"), float("inf"), 0.0, -0.5])
def test_invalid_resource_fractions_fail_closed(fraction: float) -> None:
    with pytest.raises(ValueError, match="fraction"):
        _evaluate(_inventory(), maximum_ram_fraction=fraction)
    with pytest.raises(ValueError, match="fraction"):
        _evaluate(_inventory(), maximum_vram_fraction=fraction)


@pytest.mark.parametrize("fraction", [float("nan"), float("inf"), float("-inf")])
def test_resource_adjustment_evidence_rejects_non_finite_fractions(fraction: float) -> None:
    with pytest.raises(ValidationError):
        ResourceAdjustmentEvidence(
            code=ResourceAdjustmentCode.HOST_RAM_FRACTION_NORMALIZED,
            resource="host_ram",
            configured_fraction=fraction,
            effective_fraction=1.0,
        )


@pytest.mark.parametrize(
    ("inventory", "overrides", "message"),
    [
        (_inventory(host_total=3, host_available=3), {}, "physical minimum"),
        (_inventory(), {"requested_host_ram_gb": 3.0}, "Requested host RAM"),
        (_inventory(), {"requested_device_vram_gb": 0.5}, "Requested device VRAM"),
        (_inventory(devices=((0, 0.5, 0.5),)), {}, "physical minimum"),
        (_inventory(devices=((1, 8, 8),)), {}, "selected GPU is missing"),
        (_inventory(host_available=8), {}, "available host RAM"),
        (_inventory(devices=((0, 8, 4),)), {}, "available GPU VRAM"),
    ],
)
def test_fail_closed_resource_admission(
    inventory: ResourceInventory,
    overrides: dict[str, float],
    message: str,
) -> None:
    with pytest.raises(ResourceAdmissionError, match=message):
        _evaluate(inventory, **overrides)


def test_above_ceiling_requests_clamp_and_smallest_device_bounds_all_workers() -> None:
    result = _evaluate(
        _inventory(
            host_total=20,
            host_available=20,
            devices=((0, 8, 8), (1, 12, 12)),
        ),
        selected_device_ids=(0, 1),
        requested_host_ram_gb=20.0,
        requested_device_vram_gb=8.0,
    )

    assert result.effective_host_ram_bytes == _gib(17)
    assert result.effective_device_vram_bytes == _gib(6.8)
    assert tuple(item.effective_bytes for item in result.device_budgets) == (
        _gib(6.8),
        _gib(6.8),
    )
    assert tuple(item.code for item in result.adjustments) == (
        ResourceAdjustmentCode.HOST_RAM_CLAMPED_TO_FRACTION,
        ResourceAdjustmentCode.DEVICE_VRAM_CLAMPED_TO_FRACTION,
        ResourceAdjustmentCode.DEVICE_VRAM_BOUNDED_BY_SELECTED_MINIMUM,
    )


def test_fraction_above_one_normalizes_with_explicit_evidence() -> None:
    result = _evaluate(
        _inventory(host_total=20, host_available=20),
        maximum_ram_fraction=1.25,
        maximum_vram_fraction=2.0,
        requested_host_ram_gb=16.0,
        requested_device_vram_gb=6.0,
    )

    assert result.effective_host_ram_bytes == _gib(16)
    assert result.effective_device_vram_bytes == _gib(6)
    assert tuple(item.code for item in result.adjustments) == (
        ResourceAdjustmentCode.HOST_RAM_FRACTION_NORMALIZED,
        ResourceAdjustmentCode.DEVICE_VRAM_FRACTION_NORMALIZED,
    )
    evidence = result.evidence()["adjustments"]
    assert evidence[0]["configured_fraction"] == 1.25
    assert evidence[0]["effective_fraction"] == 1.0


def test_exact_capacity_boundaries_pass_and_one_byte_below_fails() -> None:
    minimum = _gib(4)
    device_minimum = _gib(1)
    exact = ResourceInventory(
        host=HostMemory(minimum, minimum),
        devices=(DeviceMemory(0, device_minimum, device_minimum),),
    )
    result = _evaluate(
        exact,
        maximum_ram_fraction=1.0,
        maximum_vram_fraction=1.0,
        requested_host_ram_gb=4.0,
        requested_device_vram_gb=1.0,
        device_vram_reserve_gb=None,
    )
    assert result.effective_host_ram_bytes == minimum
    assert result.effective_device_vram_bytes == device_minimum

    with pytest.raises(ResourceAdmissionError, match="available host RAM"):
        _evaluate(
            ResourceInventory(
                host=HostMemory(minimum, minimum - 1),
                devices=exact.devices,
            ),
            maximum_ram_fraction=1.0,
            maximum_vram_fraction=1.0,
            requested_host_ram_gb=4.0,
            requested_device_vram_gb=1.0,
            device_vram_reserve_gb=None,
        )
    with pytest.raises(ResourceAdmissionError, match="available GPU VRAM"):
        _evaluate(
            ResourceInventory(
                host=exact.host,
                devices=(DeviceMemory(0, device_minimum, device_minimum - 1),),
            ),
            maximum_ram_fraction=1.0,
            maximum_vram_fraction=1.0,
            requested_host_ram_gb=4.0,
            requested_device_vram_gb=1.0,
            device_vram_reserve_gb=None,
        )


def test_fraction_ceiling_below_minimum_fails_instead_of_clamping_under_policy() -> None:
    with pytest.raises(ResourceAdmissionError, match="RAM ceiling"):
        _evaluate(
            _inventory(host_total=4, host_available=4),
            requested_host_ram_gb=4.0,
        )
    with pytest.raises(ResourceAdmissionError, match="VRAM ceiling"):
        _evaluate(
            _inventory(devices=((0, 1, 1),)),
            requested_device_vram_gb=1.0,
            device_vram_reserve_gb=None,
        )
    with pytest.raises(ResourceAdmissionError, match="RAM ceiling"):
        _evaluate(
            _inventory(host_total=4, host_available=4),
            requested_host_ram_gb=None,
            requested_device_vram_gb=None,
            device_vram_reserve_gb=None,
        )


def test_requested_budget_exactly_at_fraction_cap_is_not_reported_as_clamped() -> None:
    result = _evaluate(
        _inventory(host_total=8, host_available=8, devices=((0, 8, 8),)),
        maximum_ram_fraction=0.75,
        maximum_vram_fraction=0.75,
        requested_host_ram_gb=6.0,
        requested_device_vram_gb=6.0,
    )

    assert result.effective_host_ram_bytes == _gib(6)
    assert result.effective_device_vram_bytes == _gib(6)
    assert result.adjustments == ()


def test_asymmetric_selected_devices_fail_on_the_insufficient_member() -> None:
    with pytest.raises(ResourceAdmissionError, match="available GPU VRAM"):
        _evaluate(
            _inventory(devices=((0, 12, 12), (1, 8, 5))),
            selected_device_ids=(0, 1),
        )


def test_asymmetric_free_memory_is_checked_against_final_common_budget() -> None:
    result = _evaluate(
        _inventory(devices=((0, 8, 5.5), (1, 5, 5))),
        selected_device_ids=(0, 1),
    )

    assert result.effective_device_vram_bytes == _gib(4.25)
    assert all(item.effective_bytes == _gib(4.25) for item in result.device_budgets)


def test_host_budget_is_aggregate_and_divided_across_workers() -> None:
    result = _evaluate(
        _inventory(host_total=32, host_available=20, devices=((0, 8, 8), (1, 8, 8))),
        selected_device_ids=(0, 1),
        host_worker_count=2,
    )

    assert result.effective_host_ram_bytes == _gib(16)
    assert result.host_worker_count == 2
    assert result.per_worker_host_ram_bytes == _gib(8)
    assert result.evidence()["host"]["per_worker_bytes"] == _gib(8)


def test_probe_wrappers_remove_raw_exception_chains() -> None:
    def timeout_runner(*_args, **_kwargs):
        raise subprocess.TimeoutExpired("PRIVATE-COMMAND", 0.1)

    with pytest.raises(ResourceProbeError) as caught:
        probe_nvidia_gpu_memory(
            0.1,
            executable_finder=lambda _name: "nvidia-smi",
            runner=timeout_runner,
        )
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is not None
    assert caught.value.__suppress_context__ is True


def test_numeric_probe_values_are_bounded_and_normalized() -> None:
    huge = "9" * 4_301
    with pytest.raises(ResourceProbeError):
        parse_linux_meminfo(f"MemTotal: {huge} kB\nMemAvailable: 1 kB\n")
    with pytest.raises(ResourceProbeError):
        parse_linux_meminfo(f"MemTotal: {'9' * 20} kB\nMemAvailable: 1 kB\n")
    with pytest.raises(ResourceProbeError):
        probe_host_memory(
            platform_name="win32",
            windows_provider=lambda: ("private", 1),  # type: ignore[return-value]
        )
    with pytest.raises(ValueError, match="exceeds"):
        gib_to_bytes(1e300)


def test_invalid_selected_device_topology_and_budget_pairing_fail_closed() -> None:
    with pytest.raises(ValueError, match="unique"):
        _evaluate(_inventory(), selected_device_ids=(0, 0))
    with pytest.raises(ResourceAdmissionError, match="requires a selected GPU"):
        _evaluate(_inventory(devices=()), selected_device_ids=())
    with pytest.raises(ResourceAdmissionError, match="reserve requires"):
        _evaluate(
            _inventory(),
            requested_device_vram_gb=None,
            device_vram_reserve_gb=1.0,
        )
    with pytest.raises(ValueError, match="supported range"):
        DeviceMemory(MAX_GPU_DEVICE_COUNT, _gib(8), _gib(8))
    with pytest.raises(ValueError, match="unique non-negative tuple"):
        _evaluate(_inventory(), selected_device_ids=(MAX_GPU_DEVICE_COUNT,))


def test_resource_contracts_reject_cross_field_inconsistency() -> None:
    gib = GIB_BYTES
    with pytest.raises(ValueError, match="effective device budget"):
        DeviceResourceBudget(0, 8 * gib, 4 * gib, 6 * gib, 6 * gib)
    with pytest.raises(ValueError, match="host resource budget"):
        ResourceEnvelope(
            host_total_bytes=16 * gib,
            host_available_bytes=8 * gib,
            requested_host_ram_bytes=16 * gib,
            effective_host_ram_bytes=12 * gib,
            host_worker_count=2,
            per_worker_host_ram_bytes=6 * gib,
            device_budgets=(),
            effective_device_vram_bytes=None,
            adjustments=(),
        )
    with pytest.raises(ValueError, match="device budget summary"):
        ResourceEnvelope(
            host_total_bytes=16 * gib,
            host_available_bytes=16 * gib,
            requested_host_ram_bytes=8 * gib,
            effective_host_ram_bytes=8 * gib,
            host_worker_count=2,
            per_worker_host_ram_bytes=4 * gib,
            device_budgets=(),
            effective_device_vram_bytes=gib,
            adjustments=(),
        )
    with pytest.raises(ValueError, match="resource adjustment fraction"):
        ResourceAdjustment(
            ResourceAdjustmentCode.HOST_RAM_FRACTION_NORMALIZED,
            "maximum_ram_fraction",
            effective_fraction=1.01,
        )

    valid = _evaluate(_inventory()).evidence()
    valid["host"]["per_worker_bytes"] = 1
    with pytest.raises(ValidationError, match="host resource evidence"):
        ResourceEnvelopeEvidence.model_validate(valid)


def test_inventory_and_adjustment_contracts_reject_mutable_or_ambiguous_evidence() -> None:
    host = HostMemory(_gib(16), _gib(12))
    gpu = DeviceMemory(0, _gib(8), _gib(6))
    with pytest.raises(ValueError, match="immutable"):
        ResourceInventory(host, [gpu])  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="item is invalid"):
        ResourceInventory(host, ("gpu-zero",))  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="duplicate devices"):
        ResourceInventory(host, (gpu, gpu))

    code = ResourceAdjustmentCode.HOST_RAM_FRACTION_NORMALIZED
    with pytest.raises(ValueError, match="identity"):
        ResourceAdjustment(code, "")
    with pytest.raises(ValueError, match="byte value"):
        ResourceAdjustment(code, "ram", requested_bytes=True)
    with pytest.raises(ValueError, match="device ID"):
        ResourceAdjustment(code, "ram", device_id=MAX_GPU_DEVICE_COUNT)
    with pytest.raises(ValueError, match="fraction"):
        ResourceAdjustment(code, "ram", configured_fraction=float("nan"))


def test_envelope_rejects_mismatched_device_ownership_and_mutable_adjustments() -> None:
    baseline = _evaluate(_inventory())
    device = baseline.device_budgets[0]
    with pytest.raises(ValueError, match="requested host budget"):
        replace(baseline, requested_host_ram_bytes=0)
    with pytest.raises(ValueError, match="device resource budgets must be immutable"):
        replace(baseline, device_budgets=[device])  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="repeat a device"):
        replace(baseline, device_budgets=(device, device))
    with pytest.raises(ValueError, match="summary is missing"):
        replace(baseline, effective_device_vram_bytes=None)
    with pytest.raises(ValueError, match="summary is inconsistent"):
        replace(baseline, effective_device_vram_bytes=device.effective_bytes + 1)
    with pytest.raises(ValueError, match="adjustments must be immutable"):
        replace(baseline, adjustments=list(baseline.adjustments))  # type: ignore[arg-type]


def test_serialized_resource_evidence_rejects_repeated_or_unbound_gpu_budgets() -> None:
    baseline = _evaluate(_inventory()).evidence()
    device = baseline["devices"][0]
    assert isinstance(device, dict)
    duplicated = dict(baseline)
    duplicated["devices"] = [device, dict(device)]
    with pytest.raises(ValidationError, match="repeats a device"):
        ResourceEnvelopeEvidence.model_validate(duplicated)

    missing_summary = dict(baseline)
    missing_summary["effective_device_vram_bytes"] = None
    with pytest.raises(ValidationError, match="missing its device budget summary"):
        ResourceEnvelopeEvidence.model_validate(missing_summary)

    wrong_summary = dict(baseline)
    wrong_summary["effective_device_vram_bytes"] = device["effective_bytes"] + 1
    with pytest.raises(ValidationError, match="inconsistent device budget summary"):
        ResourceEnvelopeEvidence.model_validate(wrong_summary)

    wrong_device = dict(baseline)
    wrong_device["devices"] = [{**device, "effective_bytes": device["available_bytes"] + 1}]
    with pytest.raises(ValidationError, match="device resource evidence is inconsistent"):
        ResourceEnvelopeEvidence.model_validate(wrong_device)


def test_envelope_and_adjustment_state_are_immutable_and_safe_for_parallel_reads() -> None:
    result = _evaluate(
        _inventory(host_total=20, host_available=20),
        requested_host_ram_gb=20.0,
    )

    with pytest.raises(FrozenInstanceError):
        result.effective_host_ram_bytes = 1  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        result.adjustments[0].effective_bytes = 1  # type: ignore[misc]
    with ThreadPoolExecutor(max_workers=8) as executor:
        evidence = tuple(executor.map(lambda _index: result.evidence(), range(64)))
    assert all(item == evidence[0] for item in evidence)


def test_sdxl_style_minimum_only_admission_does_not_invent_absolute_budgets() -> None:
    result = _evaluate(
        _inventory(),
        requested_host_ram_gb=None,
        requested_device_vram_gb=None,
        device_vram_reserve_gb=None,
    )

    assert result.requested_host_ram_bytes is None
    assert result.effective_host_ram_bytes == _gib(4)
    assert result.device_budgets[0].requested_bytes is None
    assert result.effective_device_vram_bytes == _gib(1)
