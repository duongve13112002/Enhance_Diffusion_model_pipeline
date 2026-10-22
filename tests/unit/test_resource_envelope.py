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
    MAX_MEMINFO_BYTES,
    DeviceMemory,
    DeviceResourceBudget,
    HostMemory,
    ResourceAdmissionError,
    ResourceEnvelope,
    ResourceEnvelopeEvidence,
    ResourceInventory,
    ResourceProbeError,
    evaluate_resource_envelope,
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
    worker_ram_budget_bytes: int = 16 * GIB_BYTES,
    device_vram_budget_bytes: int | None = 5 * GIB_BYTES,
    device_vram_reserve_bytes: int = GIB_BYTES,
    host_worker_count: int = 1,
) -> ResourceEnvelope:
    return evaluate_resource_envelope(
        inventory,
        selected_device_ids=selected_device_ids,
        worker_ram_budget_bytes=worker_ram_budget_bytes,
        device_vram_budget_bytes=device_vram_budget_bytes,
        device_vram_reserve_bytes=device_vram_reserve_bytes,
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
    # B3 (decision 315): the former 60 s ceiling is gone; a long profile deadline is accepted.
    with pytest.raises(ResourceProbeError, match="unavailable"):
        probe_nvidia_gpu_memory(600.0, executable_finder=lambda _name: None)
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


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"worker_ram_budget_bytes": 0}, "RAM budget must be positive"),
        ({"worker_ram_budget_bytes": -1}, "non-negative integer"),
        ({"worker_ram_budget_bytes": 1.0}, "non-negative integer"),
        ({"worker_ram_budget_bytes": True}, "non-negative integer"),
        ({"device_vram_reserve_bytes": -1}, "non-negative integer"),
        ({"device_vram_reserve_bytes": 1.0}, "non-negative integer"),
        ({"device_vram_budget_bytes": 0}, "positive integer byte count"),
        ({"device_vram_budget_bytes": 5.0 * GIB_BYTES}, "positive integer byte count"),
        ({"device_vram_budget_bytes": True}, "positive integer byte count"),
        ({"host_worker_count": 0}, "worker count"),
        ({"host_worker_count": True}, "worker count"),
    ],
)
def test_invalid_byte_budgets_fail_closed(overrides: dict[str, object], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        _evaluate(_inventory(), **overrides)  # type: ignore[arg-type]


def test_pre_b3_envelope_evidence_with_adjustments_is_refused() -> None:
    evidence = _evaluate(_inventory()).evidence()
    ResourceEnvelopeEvidence.model_validate(evidence)
    with pytest.raises(ValidationError, match="adjustments"):
        ResourceEnvelopeEvidence.model_validate({**evidence, "adjustments": ()})


@pytest.mark.parametrize(
    ("inventory", "overrides", "message"),
    [
        (_inventory(host_total=15, host_available=15), {}, "below the configured RAM budget"),
        (_inventory(host_available=15), {}, "available host RAM"),
        (_inventory(devices=((0, 5.5, 5.5),)), {}, "below the budget plus reserve"),
        (_inventory(devices=((1, 8, 8),)), {}, "selected GPU is missing"),
        (_inventory(devices=((0, 8, 5.5),)), {}, "available GPU VRAM"),
        (_inventory(host_available=20), {"host_worker_count": 2}, "available host RAM"),
    ],
)
def test_fail_closed_resource_admission(
    inventory: ResourceInventory,
    overrides: dict[str, int],
    message: str,
) -> None:
    with pytest.raises(ResourceAdmissionError, match=message):
        _evaluate(inventory, **overrides)


def test_budgets_above_the_removed_fraction_ceilings_are_admitted_unchanged() -> None:
    # B3 (decision 315): no 85 % clamp; each GPU gets exactly budget plus reserve.
    result = _evaluate(
        _inventory(host_total=20, host_available=20, devices=((0, 8, 8), (1, 12, 12))),
        selected_device_ids=(0, 1),
        worker_ram_budget_bytes=_gib(20),
        device_vram_budget_bytes=_gib(7),
        device_vram_reserve_bytes=_gib(1),
    )

    assert result.effective_host_ram_bytes == result.requested_host_ram_bytes == _gib(20)
    assert result.effective_device_vram_bytes == _gib(8)
    assert tuple(
        (item.requested_bytes, item.effective_bytes) for item in result.device_budgets
    ) == ((_gib(8), _gib(8)), (_gib(8), _gib(8)))


def test_h200_scale_budgets_are_admitted_without_a_source_ceiling() -> None:
    result = _evaluate(
        _inventory(host_total=2048, host_available=2000, devices=((0, 141, 140),)),
        worker_ram_budget_bytes=64 * GIB_BYTES,
        device_vram_budget_bytes=60 * GIB_BYTES,
        device_vram_reserve_bytes=4 * GIB_BYTES,
    )

    assert result.effective_device_vram_bytes == 64 * GIB_BYTES
    assert result.per_worker_host_ram_bytes == 64 * GIB_BYTES


def test_exact_capacity_boundaries_pass_and_one_byte_below_fails() -> None:
    ram = _gib(4)
    budget = _gib(1)
    reserve = 7
    exact = ResourceInventory(
        host=HostMemory(ram, ram),
        devices=(DeviceMemory(0, budget + reserve, budget + reserve),),
    )
    values = {
        "worker_ram_budget_bytes": ram,
        "device_vram_budget_bytes": budget,
        "device_vram_reserve_bytes": reserve,
    }
    result = _evaluate(exact, **values)
    assert result.effective_host_ram_bytes == ram
    assert result.effective_device_vram_bytes == budget + reserve

    with pytest.raises(ResourceAdmissionError, match="below the configured RAM budget"):
        _evaluate(ResourceInventory(HostMemory(ram - 1, ram - 1), exact.devices), **values)
    with pytest.raises(ResourceAdmissionError, match="available host RAM"):
        _evaluate(ResourceInventory(HostMemory(ram, ram - 1), exact.devices), **values)
    with pytest.raises(ResourceAdmissionError, match="below the budget plus reserve"):
        _evaluate(
            ResourceInventory(
                exact.host, (DeviceMemory(0, budget + reserve - 1, budget + reserve - 1),)
            ),
            **values,
        )
    with pytest.raises(ResourceAdmissionError, match="available GPU VRAM"):
        _evaluate(
            ResourceInventory(
                exact.host, (DeviceMemory(0, budget + reserve, budget + reserve - 1),)
            ),
            **values,
        )


def test_no_physical_minimum_floor_remains() -> None:
    # The removed minimum_host_ram_gb / minimum_device_vram_gb floors refused a small host
    # whatever the budget; a small declared budget now fits a small host.
    result = _evaluate(
        _inventory(host_total=1, host_available=1, devices=((0, 0.5, 0.5),)),
        worker_ram_budget_bytes=_gib(1),
        device_vram_budget_bytes=_gib(0.25),
        device_vram_reserve_bytes=_gib(0.25),
    )

    assert result.effective_device_vram_bytes == _gib(0.5)


def test_asymmetric_selected_devices_fail_on_the_insufficient_member() -> None:
    with pytest.raises(ResourceAdmissionError, match="available GPU VRAM"):
        _evaluate(
            _inventory(devices=((0, 12, 12), (1, 8, 5))),
            selected_device_ids=(0, 1),
        )


def test_asymmetric_devices_get_the_same_declared_budget() -> None:
    result = _evaluate(
        _inventory(devices=((0, 8, 6.5), (1, 6, 6))),
        selected_device_ids=(0, 1),
    )

    assert result.effective_device_vram_bytes == _gib(6)
    assert all(item.effective_bytes == _gib(6) for item in result.device_budgets)


def test_host_budget_is_per_worker_and_multiplied_by_the_worker_count() -> None:
    result = _evaluate(
        _inventory(host_total=32, host_available=20, devices=((0, 8, 8), (1, 8, 8))),
        selected_device_ids=(0, 1),
        worker_ram_budget_bytes=_gib(8),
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


def test_invalid_selected_device_topology_and_budget_pairing_fail_closed() -> None:
    with pytest.raises(ValueError, match="unique"):
        _evaluate(_inventory(), selected_device_ids=(0, 0))
    with pytest.raises(ValueError, match="exactly when GPUs are selected"):
        _evaluate(_inventory(devices=()), selected_device_ids=())
    with pytest.raises(ValueError, match="exactly when GPUs are selected"):
        _evaluate(_inventory(), device_vram_budget_bytes=None)
    with pytest.raises(ValueError, match="reserve requires"):
        _evaluate(
            _inventory(devices=()),
            selected_device_ids=(),
            device_vram_budget_bytes=None,
            device_vram_reserve_bytes=1,
        )
    with pytest.raises(ValueError, match="non-negative integer"):
        DeviceMemory(-1, _gib(8), _gib(8))
    # No device-count ceiling: an index far beyond any real host is a valid identity.
    assert DeviceMemory(10**6, _gib(8), _gib(8)).device_id == 10**6
    with pytest.raises(ValueError, match="unique non-negative tuple"):
        _evaluate(_inventory(), selected_device_ids=(-1,))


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
        )

    valid = _evaluate(_inventory()).evidence()
    valid["host"]["per_worker_bytes"] = 1
    with pytest.raises(ValidationError, match="host resource evidence"):
        ResourceEnvelopeEvidence.model_validate(valid)


def test_inventory_contracts_reject_mutable_or_ambiguous_evidence() -> None:
    host = HostMemory(_gib(16), _gib(12))
    gpu = DeviceMemory(0, _gib(8), _gib(6))
    with pytest.raises(ValueError, match="immutable"):
        ResourceInventory(host, [gpu])  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="item is invalid"):
        ResourceInventory(host, ("gpu-zero",))  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="duplicate devices"):
        ResourceInventory(host, (gpu, gpu))


def test_envelope_rejects_mismatched_device_ownership() -> None:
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


def test_envelope_state_is_immutable_and_safe_for_parallel_reads() -> None:
    result = _evaluate(
        _inventory(host_total=20, host_available=20), worker_ram_budget_bytes=_gib(20)
    )

    with pytest.raises(FrozenInstanceError):
        result.effective_host_ram_bytes = 1  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        result.device_budgets[0].effective_bytes = 1  # type: ignore[misc]
    with ThreadPoolExecutor(max_workers=8) as executor:
        evidence = tuple(executor.map(lambda _index: result.evidence(), range(64)))
    assert all(item == evidence[0] for item in evidence)


def test_cpu_admission_checks_host_ram_only() -> None:
    result = _evaluate(
        _inventory(devices=()),
        selected_device_ids=(),
        device_vram_budget_bytes=None,
        device_vram_reserve_bytes=0,
    )

    assert result.requested_host_ram_bytes == result.effective_host_ram_bytes == _gib(16)
    assert result.device_budgets == ()
    assert result.effective_device_vram_bytes is None
