"""DINO load-time admission on the ``resources`` block; labelled torch double, no CUDA."""

from __future__ import annotations

import importlib
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import image_correction.dino_backend as module
from image_correction.dino_artifacts import DinoError
from image_correction.dino_backend import TransformersDinoBackend
from image_correction.gpu_ledger import BudgetedClaim, GpuCapacity, snapshot_ledger
from tests.support.resource_profiles import gpu_resource_overrides, lease_block
from tests.unit.test_dino_service import profile

GIB = 1 << 30
SENTINEL = "stage_reached"


class FakeCuda:
    """Records the allocator calls of one worker; every memory number is a test input."""

    def __init__(self, *, total: int, free: int) -> None:
        self.total, self.free = total, free
        self.fractions: list[tuple[float, int]] = []

    def is_available(self) -> bool:
        return True

    def device_count(self) -> int:
        return 8

    def device(self, *_: Any) -> Any:
        from contextlib import nullcontext

        return nullcontext()

    def is_bf16_supported(self, **_: Any) -> bool:
        return True

    def memory_allocated(self, *_: Any) -> int:
        return 0

    def memory_reserved(self, *_: Any) -> int:
        return 0

    def get_per_process_memory_fraction(self, *_: Any) -> float:
        return 1.0

    def get_device_properties(self, *_: Any) -> Any:
        return SimpleNamespace(total_memory=self.total)

    def set_per_process_memory_fraction(self, fraction: float, index: int) -> None:
        self.fractions.append((fraction, index))

    def reset_peak_memory_stats(self, *_: Any) -> None:
        return None

    def mem_get_info(self, *_: Any) -> tuple[int, int]:
        return self.free, self.total


def load_with(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    *,
    cuda: FakeCuda,
    resources: dict[str, Any],
    device: str,
    lease_budget: BudgetedClaim | None = None,
    held: list[Any] | None = None,
) -> tuple[DinoError | None, TransformersDinoBackend]:
    """Run ``_load_sync`` up to artifact staging, which stops the load with a sentinel."""
    matmul, cudnn = SimpleNamespace(fp32_precision="ieee"), SimpleNamespace(fp32_precision="ieee")
    torch = SimpleNamespace(
        __version__="2.14.0",
        float32="float32",
        get_default_dtype=lambda: "float32",
        set_num_threads=lambda _: None,
        backends=SimpleNamespace(cuda=SimpleNamespace(matmul=matmul), cudnn=cudnn),
        cuda=cuda,
        _C=SimpleNamespace(_cuda_clearCublasWorkspaces=lambda: None),
    )
    libraries = SimpleNamespace(__version__="5.17.0")
    monkeypatch.setattr(
        importlib, "import_module", lambda name: torch if name == "torch" else libraries
    )
    monkeypatch.setattr(
        module,
        "discover_resource_inventory",
        lambda *_: SimpleNamespace(
            host=SimpleNamespace(available_bytes=1 << 40),
            devices=tuple(
                SimpleNamespace(device_id=index, available_bytes=1) for index in range(8)
            ),
        ),
    )
    monkeypatch.setattr(module, "validate_managed_cuda_environment", lambda: None)

    def stage(*_: Any) -> Any:
        if held is not None:  # what the host ledger records while the lease is held
            held.append(snapshot_ledger(tmp_path / ".tmp" / "leases"))
        raise DinoError(SENTINEL)

    settings = profile(**resources)
    backend = TransformersDinoBackend(
        settings, tmp_path, device, stage=stage, lease_budget=lease_budget
    )
    failure: DinoError | None = None
    try:
        backend._load_sync()
    except DinoError as error:
        failure = error
    finally:
        if backend._lease is not None:
            backend._lease.release()
            backend._lease = None
        backend._executor.shutdown(wait=True)
    return failure, backend


def test_each_gpu_worker_sets_its_own_budget_fraction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    total = 16 * GIB
    overrides = gpu_resource_overrides([0, 1], vram=4 * GIB, reserve=GIB)
    overrides["resources"]["gpu_vram_budget_bytes"] = {0: 4 * GIB, 1: 6 * GIB}
    for index, budget in ((0, 4 * GIB), (1, 6 * GIB)):
        cuda = FakeCuda(total=total, free=total)
        failure, _ = load_with(
            monkeypatch,
            tmp_path,
            cuda=cuda,
            resources=overrides,
            device=f"cuda:{index}",
        )
        assert failure is not None and failure.code == SENTINEL
        assert cuda.fractions == [(budget / total, index)]


@pytest.mark.parametrize(
    "free_delta,reached",
    [(0, True), (1, True), (-1, False)],
)
def test_free_memory_must_cover_budget_plus_reserve_exactly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, free_delta: int, reached: bool
) -> None:
    budget, reserve = 4 * GIB, GIB
    cuda = FakeCuda(total=16 * GIB, free=budget + reserve + free_delta)
    failure, _ = load_with(
        monkeypatch,
        tmp_path,
        cuda=cuda,
        resources=gpu_resource_overrides([0], vram=budget, reserve=reserve),
        device="cuda:0",
    )
    assert failure is not None
    assert failure.code == (SENTINEL if reached else "resource_unavailable")


@pytest.mark.parametrize("total_delta,reached", [(0, True), (-1, False)])
def test_budget_plus_reserve_must_fit_the_device_total(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, total_delta: int, reached: bool
) -> None:
    budget, reserve = 4 * GIB, GIB
    total = budget + reserve + total_delta
    cuda = FakeCuda(total=total, free=total)
    failure, _ = load_with(
        monkeypatch,
        tmp_path,
        cuda=cuda,
        resources=gpu_resource_overrides([0], vram=budget, reserve=reserve),
        device="cuda:0",
    )
    assert failure is not None
    assert failure.code == (SENTINEL if reached else "resource_unavailable")
    assert bool(cuda.fractions) is reached


def _budgeted() -> dict[str, Any]:
    lease = lease_block(timeout_seconds=1.0, host_service_set="./configs/hosts/h.yaml")
    return gpu_resource_overrides([0], vram=4 * GIB, reserve=GIB, share="budgeted", lease=lease)


def _claim(host_total: int) -> BudgetedClaim:
    return BudgetedClaim({0: 5 * GIB}, {0: GpuCapacity(host_total, host_total)})


@pytest.mark.parametrize("host_delta,reached", [(0, True), (-GIB, True), (1, False)])
def test_a_budgeted_worker_holds_a_ledger_entry_and_refuses_a_fictional_host_total(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, host_delta: int, reached: bool
) -> None:
    # B2: the ledger admits against the host profile's total; a total above the device's
    # would admit bytes that do not exist, so the worker refuses it after the lease.
    device_total = 16 * GIB
    held: list[Any] = []
    failure, backend = load_with(
        monkeypatch,
        tmp_path,
        cuda=FakeCuda(total=device_total, free=device_total),
        resources=_budgeted(),
        device="cuda:0",
        lease_budget=_claim(device_total + host_delta),
        held=held,
    )
    assert failure is not None
    assert failure.code == (SENTINEL if reached else "resource_unavailable")
    if reached:
        (records,) = held
        assert records is not None
        assert [entry.need_bytes for entry in records[0].entries] == [5 * GIB]
        assert [entry.label for entry in records[0].entries] == ["dino"]
    assert backend._lease is None  # released by the helper; nothing stays held


def test_the_ledger_claim_is_required_exactly_for_a_budgeted_profile(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="exactly for share=budgeted"):
        TransformersDinoBackend(profile(**_budgeted()), tmp_path, "cuda:0")
    time_shared = profile(**gpu_resource_overrides([0], vram=4 * GIB, reserve=GIB))
    with pytest.raises(ValueError, match="exactly for share=budgeted"):
        TransformersDinoBackend(time_shared, tmp_path, "cuda:0", lease_budget=_claim(16 * GIB))


def test_a_budgeted_dino_composition_needs_its_loaded_host_profile(tmp_path: Path) -> None:
    from image_correction import dino_server
    from image_correction.host_service_set import HostServiceSetError

    with pytest.raises(HostServiceSetError, match="loaded host profile"):
        dino_server.compose_dino(profile(**_budgeted()), tmp_path)
