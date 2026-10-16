"""Concept-retrieval model pool (user decision 388(1)): profiles, refusals and lifecycle.

CPU scheduling tests only: the loaders and the warm pool's host-lease view are labelled
test doubles; the on-demand GPU lease is the real file lease under a temporary root. No
model loads and nothing here claims H200 execution.
"""

from __future__ import annotations

import asyncio
import copy
import math
import shutil
from pathlib import Path
from typing import Any

import pytest
import yaml

from image_correction.concept_model_pool import (
    CONCEPT_POOL_LEASE_LABEL,
    MEMBERS,
    ConceptModelPool,
    ConceptModelPoolError,
    ConceptModelPoolSettings,
    load_concept_model_pool,
)
from image_correction.gpu_lease import GpuLeaseTimeoutError, gpu_lease_manager_from_settings
from image_correction.paths import ProjectPaths

REPOSITORY = Path(__file__).resolve().parents[2]
H200 = REPOSITORY / "configs/services/concept-models.h200.example.yaml"
DEV = REPOSITORY / "configs/services/concept-models.dev-8gb.example.yaml"
GIB = 1 << 30


def _block(path: Path) -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
    return copy.deepcopy(data["concept_model_pool"])


def _code_root(tmp_path: Path) -> Path:
    """A code root holding the committed hosts and member profiles."""

    root = tmp_path / "code"
    for relative in (
        "configs/hosts/gpu-host.example.yaml",
        "configs/hosts/dev-8gb.example.yaml",
        "configs/services/diacritics-restorer.example.yaml",
        "configs/services/reranker.example.yaml",
        "configs/services/embedding-gemma2.example.yaml",
    ):
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPOSITORY / relative, target)
    return root


def _write(root: Path, block: dict[str, Any], name: str = "pool.yaml") -> Path:
    path = root / "configs" / "services" / name
    path.write_text(yaml.safe_dump({"concept_model_pool": block}), encoding="utf-8")
    return path


def test_the_committed_h200_profile_is_the_approved_warm_pool() -> None:
    settings, _ = load_concept_model_pool(REPOSITORY, H200)
    pool = settings.warm_pool
    assert settings.warm and settings.allow_warm_pool and pool is not None
    assert settings.idle_grace_seconds == 900.0
    assert (pool.vram_budget_bytes, pool.ram_budget_bytes) == (12 * GIB, 16 * GIB)
    assert (pool.cpu_threads_budget, pool.max_resident_workers) == (4, 3)
    assert pool.approval_decision == "388" and pool.shared_gpu_residency == "allow"
    assert pool.contention_poll_seconds == 5.0
    assert settings.gpu_sharing is not None and settings.gpu_sharing.mode == "host_lease"


def test_the_committed_8gb_profile_loads_on_demand() -> None:
    settings, _ = load_concept_model_pool(REPOSITORY, DEV)
    assert not settings.warm and settings.warm_pool is None
    assert settings.idle_grace_seconds == 0.0 and not settings.allow_warm_pool


def test_the_8gb_host_refuses_the_warm_pool(tmp_path: Path) -> None:
    root = _code_root(tmp_path)
    warm = _block(H200)
    # The approved H200 pool on the 8 GB host: 12 GiB exceeds the declared board total.
    warm["gpu_sharing"]["host_service_set"] = "configs/hosts/dev-8gb.example.yaml"
    with pytest.raises(ConceptModelPoolError, match="exceeds the host GPU total"):
        load_concept_model_pool(root, _write(root, warm))
    # The 8 GB profile with the warm block put in: refused the same way.
    dev = _block(DEV)
    for key in ("resource_residency", "idle_grace_seconds", "allow_warm_pool", "warm_pool"):
        dev[key] = warm[key]
    dev["members"] = warm["members"]
    with pytest.raises(ConceptModelPoolError, match="exceeds the host GPU total"):
        load_concept_model_pool(root, _write(root, dev))
    # A warm pool that fits the board is not refused by name: the GPU total decides.
    small = copy.deepcopy(dev)
    small["warm_pool"]["vram_budget_bytes"] = 6 * GIB
    for member in small["members"].values():
        member["footprint"]["vram_bytes"] = GIB
    settings, _ = load_concept_model_pool(root, _write(root, small))
    assert settings.warm


def test_the_pool_refuses_members_over_the_warm_budgets() -> None:
    for key, value in (
        ("vram_budget_bytes", 8 * GIB - 1),  # 2 + 3 + 3 GiB
        ("ram_budget_bytes", 16 * GIB - 1),  # 4 + 6 + 6 GiB
        ("cpu_threads_budget", 3),  # 1 + 1 + 2
        ("max_resident_workers", 2),
    ):
        block = _block(H200)
        block["warm_pool"][key] = value
        with pytest.raises(ValueError, match=r"fit the warm pool budgets|max_resident_workers"):
            ConceptModelPoolSettings.model_validate(block)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda b: b.update(idle_grace_seconds=-1.0), "idle_grace_seconds"),
        (lambda b: b.update(idle_grace_seconds=math.nan), "idle_grace_seconds"),
        (lambda b: b.update(idle_grace_seconds=0.0), "positive if and only if"),
        (lambda b: b.update(allow_warm_pool=False), "allow_warm_pool must equal"),
        (lambda b: b.update(allow_warm_pool="true"), "allow_warm_pool"),
        (lambda b: b.update(warm_pool=None), "allow_warm_pool|warm_pool"),
        (lambda b: b.update(resource_residency="warm"), "resource_residency"),
        (lambda b: b.update(teardown_seconds=0.0), "teardown_seconds"),
        (lambda b: b.update(teardown_seconds=math.inf), "teardown_seconds"),
        (lambda b: b.update(teardown_seconds=56.0), "shorter than the GPU lease timeout"),
        (lambda b: b.update(device_id="gpu0"), "device_id"),
        (lambda b: b.update(device_id="cuda:x"), "device_id"),
        (lambda b: b.update(gpu_sharing=None), "host_lease"),
        (lambda b: b["gpu_sharing"].update(mode="dedicated"), "dedicated GPU sharing"),
        (
            lambda b: b["gpu_sharing"].update(mode="dedicated", lease_timeout_seconds=None),
            "host_lease",
        ),
        (lambda b: b["gpu_sharing"].update(host_service_set=None), "host_service_set"),
        (
            lambda b: b["warm_pool"].update(shared_gpu_residency="refuse"),
            "contention_poll_seconds is only valid with allow",
        ),
        (
            lambda b: b["warm_pool"].update(
                shared_gpu_residency="refuse", contention_poll_seconds=None
            ),
            "shared_gpu_residency",
        ),
        (lambda b: b["warm_pool"].update(contention_poll_seconds=None), "contention_poll"),
        (lambda b: b["warm_pool"].update(approval_decision="user"), "approval_decision"),
        (lambda b: b["members"]["reranker"]["footprint"].update(vram_bytes=None), "vram_bytes"),
        (lambda b: b["members"].update(other=b["members"]["reranker"]), "other"),
        (lambda b: b["members"].pop("embedder"), "embedder"),
        (lambda b: b.update(surprise=1), "surprise"),
    ],
)
def test_the_pool_refuses_an_invalid_profile(change: Any, message: str) -> None:
    block = _block(H200)
    change(block)
    with pytest.raises(ValueError, match=message):
        ConceptModelPoolSettings.model_validate(block)


def test_the_pool_refuses_a_missing_key() -> None:
    block = _block(H200)
    for key in block:
        with pytest.raises(ValueError, match=key):
            ConceptModelPoolSettings.model_validate({k: v for k, v in block.items() if k != key})
    for key in _block(H200)["warm_pool"]:
        partial = _block(H200)
        del partial["warm_pool"][key]
        with pytest.raises(ValueError, match=key):
            ConceptModelPoolSettings.model_validate(partial)


def test_a_cpu_pool_takes_no_gpu_settings() -> None:
    block = _cpu_block()
    ConceptModelPoolSettings.model_validate(block)
    with pytest.raises(ValueError, match="no gpu_sharing"):
        ConceptModelPoolSettings.model_validate(
            {**block, "gpu_sharing": _block(DEV)["gpu_sharing"]}
        )
    bad = _cpu_block()
    bad["members"]["restorer"]["footprint"]["vram_bytes"] = GIB
    with pytest.raises(ValueError, match="cannot declare vram_bytes"):
        ConceptModelPoolSettings.model_validate(bad)


def test_the_loader_refuses_paths_and_hosts_it_cannot_prove(tmp_path: Path) -> None:
    root = _code_root(tmp_path)
    block = _block(H200)
    block["members"]["embedder"]["profile"] = "../outside.yaml"
    with pytest.raises(ConceptModelPoolError, match="member embedder"):
        load_concept_model_pool(root, _write(root, block))
    block = _block(H200)
    block["members"]["restorer"]["profile"] = "configs/services/missing.yaml"
    with pytest.raises(ConceptModelPoolError, match="member restorer"):
        load_concept_model_pool(root, _write(root, block))
    block = _block(H200)
    block["device_id"] = "cuda:7"
    with pytest.raises(ConceptModelPoolError, match="not declared by its host file"):
        load_concept_model_pool(root, _write(root, block))
    block = _block(H200)
    block["gpu_sharing"]["host_service_set"] = "configs/hosts/absent.yaml"
    with pytest.raises(ConceptModelPoolError, match="host file is unusable"):
        load_concept_model_pool(root, _write(root, block))
    outside = tmp_path / "pool.yaml"
    outside.write_text("concept_model_pool: {}\n", encoding="utf-8")
    with pytest.raises(ConceptModelPoolError, match="under the code root's configs"):
        load_concept_model_pool(root, outside)
    two = _write(root, _block(H200))
    two.write_text(two.read_text("utf-8") + "other: 1\n", encoding="utf-8")
    with pytest.raises(ConceptModelPoolError, match="exactly one"):
        load_concept_model_pool(root, two)


def test_the_idle_timeout_and_poll_are_overridable(tmp_path: Path) -> None:
    root = _code_root(tmp_path)
    block = _block(H200)
    block["idle_grace_seconds"] = 1.0
    block["warm_pool"]["contention_poll_seconds"] = 2.5
    settings, _ = load_concept_model_pool(root, _write(root, block))
    assert settings.idle_grace_seconds == 1.0
    assert settings.warm_pool is not None and settings.warm_pool.contention_poll_seconds == 2.5


# Lifecycle: labelled doubles.


class FakeBackend:
    def __init__(self, name: str, log: list[str]) -> None:
        self.name, self.log = name, log

    async def aclose(self) -> None:
        self.log.append(f"close:{self.name}")


def _loaders(log: list[str], *names: str) -> dict[str, Any]:
    def loader(name: str) -> Any:
        async def load() -> FakeBackend:
            log.append(f"load:{name}")
            return FakeBackend(name, log)

        return load

    return {name: loader(name) for name in names or MEMBERS}


def _cpu_block(**changes: Any) -> dict[str, Any]:
    block = _block(DEV)
    block.update(device_id="cpu", gpu_sharing=None)
    for member in block["members"].values():
        member["footprint"]["vram_bytes"] = None
    block.update(changes)
    return block


def test_on_demand_members_load_on_use_and_unload_on_return() -> None:
    settings = ConceptModelPoolSettings.model_validate(_cpu_block())
    log: list[str] = []

    async def scenario() -> None:
        async with ConceptModelPool(settings, None, _loaders(log)) as pool:
            async with pool.use("reranker") as backend:
                assert backend.name == "reranker"
                assert (await pool.snapshot())["reranker"] == "running"
            assert (await pool.snapshot())["reranker"] == "stopped"
            async with pool.use("restorer"):
                pass

    asyncio.run(scenario())
    assert log == ["load:reranker", "close:reranker", "load:restorer", "close:restorer"]


def test_a_member_without_a_loader_is_refused() -> None:
    settings = ConceptModelPoolSettings.model_validate(_cpu_block())

    async def scenario() -> None:
        pool = ConceptModelPool(settings, None, _loaders([], "reranker"))
        with pytest.raises(ConceptModelPoolError, match="embedder"):
            async with pool.use("embedder"):
                pass
        await pool.aclose()

    asyncio.run(scenario())
    with pytest.raises(ConceptModelPoolError, match="unknown pool member"):
        ConceptModelPool(settings, None, {"vlm": _loaders([], "reranker")["reranker"]})


def _gpu_on_demand(tmp_path: Path) -> tuple[ConceptModelPoolSettings, ProjectPaths]:
    block = _block(DEV)
    block["gpu_sharing"]["lease_timeout_seconds"] = 0.2
    return ConceptModelPoolSettings.model_validate(block), ProjectPaths(tmp_path)


def test_an_on_demand_gpu_member_holds_the_host_lease_only_while_loaded(tmp_path: Path) -> None:
    settings, paths = _gpu_on_demand(tmp_path)
    other = gpu_lease_manager_from_settings(paths, settings.gpu_sharing, label="peer")
    assert other is not None
    log: list[str] = []

    async def scenario() -> None:
        async with ConceptModelPool(settings, paths, _loaders(log)) as pool:
            async with pool.use("reranker"):
                with pytest.raises(GpuLeaseTimeoutError):
                    other.acquire((0,)).release()
            other.acquire((0,)).release()

    asyncio.run(scenario())
    assert log == ["load:reranker", "close:reranker"]


def test_a_failed_load_releases_the_lease(tmp_path: Path) -> None:
    settings, paths = _gpu_on_demand(tmp_path)
    other = gpu_lease_manager_from_settings(paths, settings.gpu_sharing, label="peer")
    assert other is not None

    async def broken() -> Any:
        raise RuntimeError("load failed")

    async def scenario() -> None:
        async with ConceptModelPool(settings, paths, {"reranker": broken}) as pool:
            with pytest.raises(RuntimeError, match="load failed"):
                async with pool.use("reranker"):
                    pass
            other.acquire((0,)).release()

    asyncio.run(scenario())


class FakeLease:
    def __init__(self, log: list[str]) -> None:
        self.log = log

    def release(self) -> None:
        self.log.append("lease:release")


class FakeSharedLeases:
    """Host-lease view of a warm pool (labelled double): peers publish, contention is set."""

    def __init__(self, log: list[str], *, contended: bool = False) -> None:
        self.log, self._contended = log, contended

    def acquire(self, *, deadline: float | None = None) -> FakeLease:
        self.log.append("lease:acquire")
        return FakeLease(self.log)

    async def acquire_async(self) -> FakeLease:
        return self.acquire()

    def peers_ready(self) -> bool:
        return True

    def contended(self) -> bool:
        return self._contended


def _warm(idle: float, poll: float) -> ConceptModelPoolSettings:
    block = _block(H200)
    block["idle_grace_seconds"] = idle
    block["warm_pool"]["contention_poll_seconds"] = poll
    return ConceptModelPoolSettings.model_validate(block)


def test_a_warm_member_stays_resident_then_unloads_at_the_idle_timeout() -> None:
    log: list[str] = []
    settings = _warm(0.3, 0.05)

    async def scenario() -> None:
        shared = FakeSharedLeases(log)
        pool = ConceptModelPool(settings, None, _loaders(log), shared_leases=shared)
        async with pool.use("reranker"):
            pass
        async with pool.use("restorer"):
            pass
        # Returned but resident: one lease for the pool, no reload on the next use.
        assert (await pool.snapshot()) == {
            "restorer": "running",
            "reranker": "running",
            "embedder": "stopped",
        }
        async with pool.use("reranker"):
            pass
        assert log.count("load:reranker") == 1 and log.count("lease:acquire") == 1
        await asyncio.sleep(0.6)
        assert set((await pool.snapshot()).values()) == {"stopped"}
        await pool.aclose()

    asyncio.run(scenario())
    assert log.count("close:reranker") == 1 and log.count("close:restorer") == 1
    assert log[-1] == "lease:release" and log.count("lease:release") == 1


def test_a_warm_member_yields_at_once_to_a_waiting_peer() -> None:
    log: list[str] = []
    settings = _warm(900.0, 0.05)

    async def scenario() -> None:
        pool = ConceptModelPool(
            settings, None, _loaders(log), shared_leases=FakeSharedLeases(log, contended=True)
        )
        async with pool.use("reranker"):
            pass
        # A waiting peer: the drained member never stays resident.
        assert (await pool.snapshot())["reranker"] == "stopped"
        await pool.aclose()

    asyncio.run(scenario())
    assert log == ["lease:acquire", "load:reranker", "close:reranker", "lease:release"]


def test_closing_the_pool_unloads_resident_members() -> None:
    log: list[str] = []
    settings = _warm(900.0, 0.05)

    async def scenario() -> None:
        pool = ConceptModelPool(settings, None, _loaders(log), shared_leases=FakeSharedLeases(log))
        async with pool.use("embedder"):
            pass
        assert (await pool.snapshot())["embedder"] == "running"
        await pool.aclose()
        assert (await pool.snapshot())["embedder"] == "stopped"

    asyncio.run(scenario())
    assert log[-2:] == ["close:embedder", "lease:release"]


def test_a_warm_gpu_pool_without_declared_peers_never_stays_resident(tmp_path: Path) -> None:
    # The real host-lease view: no peer has published gpu-lease/2 in this lease directory,
    # so contention cannot be observed and the pool unloads at once (fail closed).
    host = tmp_path / "configs" / "hosts" / "gpu-host.example.yaml"
    host.parent.mkdir(parents=True)
    shutil.copyfile(REPOSITORY / "configs/hosts/gpu-host.example.yaml", host)
    settings = _warm(900.0, 0.05)
    paths = ProjectPaths(tmp_path)
    log: list[str] = []

    async def scenario() -> None:
        async with ConceptModelPool(settings, paths, _loaders(log)) as pool:
            async with pool.use("reranker"):
                assert (
                    tmp_path / ".tmp" / "gpu-leases" / f"protocol-{CONCEPT_POOL_LEASE_LABEL}"
                ).exists()
            assert (await pool.snapshot())["reranker"] == "stopped"

    asyncio.run(scenario())
    assert log == ["load:reranker", "close:reranker"]
    # The protocol declaration is withdrawn when the pool closes.
    assert not (tmp_path / ".tmp" / "gpu-leases" / f"protocol-{CONCEPT_POOL_LEASE_LABEL}").exists()


def test_a_slow_unload_fails_and_keeps_its_state() -> None:
    settings = ConceptModelPoolSettings.model_validate(_cpu_block(teardown_seconds=0.05))

    class Slow(FakeBackend):
        async def aclose(self) -> None:
            await asyncio.sleep(1.0)

    async def load() -> Slow:
        return Slow("reranker", [])

    async def scenario() -> None:
        pool = ConceptModelPool(settings, None, {"reranker": load})
        with pytest.raises(TimeoutError):
            async with pool.use("reranker"):
                pass
        assert (await pool.snapshot())["reranker"] == "stop_failed"

    asyncio.run(scenario())
