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
from collections.abc import Callable, Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st

from image_correction.concept_model_pool import (
    CONCEPT_POOL_LEASE_LABEL,
    MEMBERS,
    ConceptModelPool,
    ConceptModelPoolError,
    ConceptModelPoolSettings,
    exceeded_budget,
    load_concept_model_pool,
)
from image_correction.gpu_lease import GpuLeaseTimeoutError, gpu_lease_manager_from_settings
from image_correction.paths import ProjectPaths
from image_correction.resources import ResourceFootprint, ResourceLifecycleError, WarmBudgets

REPOSITORY = Path(__file__).resolve().parents[2]
H200 = REPOSITORY / "configs/services/concept-models.h200.example.yaml"
DEV = REPOSITORY / "configs/services/concept-models.dev-8gb.example.yaml"
GIB = 1 << 30
# A budget too small for the three members' own caps (18 GiB RAM, 6 threads): pair only.
SMALL_BUDGET = {"ram_budget_bytes": 16 * GIB, "cpu_threads_budget": 4}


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


def _paths(tmp_path: Path) -> ProjectPaths:
    """Project paths over a code root that holds the committed host files."""

    return ProjectPaths(_code_root(tmp_path))


def test_the_committed_h200_profile_is_the_approved_warm_pool() -> None:
    settings, _ = load_concept_model_pool(REPOSITORY, H200)
    pool = settings.warm_pool
    assert settings.warm and settings.allow_warm_pool and pool is not None
    assert settings.idle_grace_seconds == 900.0
    # Decision 399: 24 GiB RAM, 6 CPU threads, 12 GiB VRAM (it raises the budget of 388).
    assert (pool.vram_budget_bytes, pool.ram_budget_bytes) == (12 * GIB, 24 * GIB)
    assert (pool.cpu_threads_budget, pool.max_resident_workers) == (6, 3)
    assert pool.approval_decision == "399" and pool.shared_gpu_residency == "allow"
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
    settings, _ = load_concept_model_pool(root, _write(root, small))
    assert settings.warm


def test_the_pool_refuses_a_member_that_cannot_fit_the_warm_budgets_alone() -> None:
    for key, value in (
        ("vram_budget_bytes", 3 * GIB - 1),  # the reranker and embedder need 3 GiB
        ("ram_budget_bytes", 8 * GIB - 1),  # the embedder needs 8 GiB
    ):
        block = _block(H200)
        block["warm_pool"][key] = value
        with pytest.raises(ValueError, match=rf"does not fit the warm pool budgets \({key}\)"):
            ConceptModelPoolSettings.model_validate(block)
    # The existing worker rule already refuses a CPU budget below the largest member (the
    # embedder's 4 threads).
    block = _block(H200)
    block["warm_pool"]["cpu_threads_budget"] = 3
    with pytest.raises(ValueError, match="cpu_threads_budget cannot be below"):
        ConceptModelPoolSettings.model_validate(block)
    # Fewer resident slots than members is valid: each member still fits alone.
    block = _block(H200)
    block["warm_pool"]["max_resident_workers"] = 2
    settings = ConceptModelPoolSettings.model_validate(block)
    assert settings.resident_shortfall(MEMBERS) == "max_resident_workers"


def _own_caps() -> dict[str, dict[str, int | None]]:
    """What each member's own profile caps it at, read straight from the example files."""

    services = REPOSITORY / "configs/services"

    def read(name: str) -> Any:
        return yaml.safe_load((services / name).read_text(encoding="utf-8"))

    restorer = read("diacritics-restorer.example.yaml")["diacritics_restorer"]
    reranker = read("reranker.example.yaml")["reranker"]["service"]
    resources = read("embedding-gemma2.example.yaml")["embedding"]["engine"]["resources"]
    return {
        "restorer": {
            "ram_bytes": restorer["max_ram_bytes"],
            "vram_bytes": restorer["max_vram_bytes_per_worker"],
            "cpu_threads": None,
        },
        "reranker": {
            "ram_bytes": reranker["max_ram_bytes"],
            "vram_bytes": reranker["max_vram_bytes_per_worker"],
            "cpu_threads": None,
        },
        "embedder": {
            "ram_bytes": resources["ram_budget_bytes"],
            "vram_bytes": resources["gpu_vram_budget_bytes"][0] * resources["workers_per_gpu"],
            "cpu_threads": resources["cpu_threads"],
        },
    }


@pytest.mark.parametrize("path", [H200, DEV], ids=["h200", "dev-8gb"])
def test_the_committed_footprints_are_the_member_profiles_own_caps(path: Path) -> None:
    # Review F3: the H200 file charged the embedder 6 GiB and 2 threads against its own
    # profile's 8 GiB and 4; every committed footprint now equals the member's cap.
    settings, _ = load_concept_model_pool(REPOSITORY, path)
    for name, caps in _own_caps().items():
        footprint = settings.footprints()[name]
        assert footprint.ram_bytes == caps["ram_bytes"], name
        assert footprint.vram_bytes == caps["vram_bytes"], name
        if caps["cpu_threads"] is not None:
            assert footprint.cpu_threads == caps["cpu_threads"], name


@pytest.mark.parametrize(
    ("member", "field", "lower"),
    [
        ("restorer", "ram_bytes", 4 * GIB - 1),
        ("restorer", "vram_bytes", 2 * GIB - 1),
        ("reranker", "ram_bytes", 6 * GIB - 1),
        ("reranker", "vram_bytes", 3 * GIB - 1),
        ("embedder", "ram_bytes", 8 * GIB - 1),
        ("embedder", "vram_bytes", 3 * GIB - 1),
        ("embedder", "cpu_threads", 3),
    ],
)
def test_the_loader_refuses_a_footprint_below_the_member_profiles_cap(
    tmp_path: Path, member: str, field: str, lower: int
) -> None:
    root = _code_root(tmp_path)
    block = _block(H200)
    block["members"][member]["footprint"][field] = lower
    with pytest.raises(ConceptModelPoolError, match=rf"member {member}.*below.*member profile"):
        load_concept_model_pool(root, _write(root, block))
    # Charging more than the member's own cap is allowed while the member still fits alone
    # (the embedder's 4 threads already fill the 4-thread budget).
    if field != "cpu_threads":
        block["members"][member]["footprint"][field] = lower + 2
        settings, _ = load_concept_model_pool(root, _write(root, block))
        assert getattr(settings.footprints()[member], field) == lower + 2


def test_the_loader_refuses_a_member_profile_of_another_kind(tmp_path: Path) -> None:
    root = _code_root(tmp_path)
    block = _block(H200)
    block["members"]["restorer"]["profile"] = "configs/services/reranker.example.yaml"
    with pytest.raises(ConceptModelPoolError, match=r"member restorer.*profile is unusable"):
        load_concept_model_pool(root, _write(root, block))


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (b"", r"empty or too large"),
        (b"#" * (65_536 + 1), r"empty or too large"),
        (b"embedding: \xff\xfe\n", r"utf-8"),
    ],
    ids=["empty", "oversize", "invalid-utf8"],
)
def test_the_loader_refuses_an_unbounded_or_undecodable_embedding_member_profile(
    tmp_path: Path, content: bytes, message: str
) -> None:
    root = _code_root(tmp_path)
    (root / "configs/services/embedding-gemma2.example.yaml").write_bytes(content)
    with pytest.raises(
        ConceptModelPoolError, match=rf"member embedder profile is unusable.*{message}"
    ):
        load_concept_model_pool(root, _write(root, _block(H200)))


def test_the_loader_accepts_an_embedding_member_profile_of_exactly_the_byte_cap(
    tmp_path: Path,
) -> None:
    root = _code_root(tmp_path)
    member = root / "configs/services/embedding-gemma2.example.yaml"
    body = member.read_bytes() + b"\n#"
    member.write_bytes(body + b"#" * (65_536 - len(body)))
    assert member.stat().st_size == 65_536
    settings, _ = load_concept_model_pool(root, _write(root, _block(H200)))
    assert settings.members.embedder.profile.endswith("embedding-gemma2.example.yaml")


def test_the_approved_h200_budget_holds_the_three_members_at_their_own_caps() -> None:
    # Decision 399: 24 GiB RAM, 6 CPU threads, 12 GiB VRAM against the members' own caps of
    # 18 GiB, 6 threads and 8 GiB in total.
    settings, _ = load_concept_model_pool(REPOSITORY, H200)
    assert settings.resident_shortfall(MEMBERS) is None
    footprints = settings.footprints()
    assert sum(item.ram_bytes for item in footprints.values()) == 18 * GIB
    assert sum(item.cpu_threads for item in footprints.values()) == 6
    assert sum(item.vram_bytes or 0 for item in footprints.values()) == 8 * GIB


def test_a_budget_below_the_three_caps_still_refuses_the_full_set_by_name() -> None:
    # The refusal stays when a profile's budget is too small (the former 16 GiB / 4 CPU).
    block = _block(H200)
    block["warm_pool"].update(SMALL_BUDGET)
    settings = ConceptModelPoolSettings.model_validate(block)
    assert settings.resident_shortfall(MEMBERS) == "ram_budget_bytes"
    assert settings.resident_shortfall(("restorer", "reranker")) is None
    assert settings.resident_shortfall(("restorer", "embedder")) == "cpu_threads_budget"
    assert settings.resident_shortfall(("reranker", "embedder")) == "cpu_threads_budget"
    for name in MEMBERS:
        assert settings.resident_shortfall((name,)) is None


_FOOTPRINTS = st.builds(
    ResourceFootprint,
    ram_bytes=st.integers(1, 40),
    vram_bytes=st.one_of(st.none(), st.integers(1, 40)),
    cpu_threads=st.integers(1, 9),
)
# Budgets sit at, just under or just over the resident set's totals, where an off-by-one hides.
_DELTAS = st.sampled_from((-1, 0, 1, 40))


@given(
    resident=st.lists(_FOOTPRINTS, max_size=5),
    slots=st.integers(1, 6),
    deltas=st.tuples(_DELTAS, _DELTAS, _DELTAS),
    gpu_budget=st.booleans(),
)
def test_property_a_named_shortfall_exists_exactly_when_the_resident_set_does_not_fit(
    resident: list[ResourceFootprint], slots: int, deltas: tuple[int, int, int], gpu_budget: bool
) -> None:
    # The refusal reuses the manager's admission: naming the budget never disagrees with it.
    vram = sum(item.vram_bytes or 0 for item in resident)
    budgets = WarmBudgets(
        max_resident=slots,
        ram_budget_bytes=max(1, sum(item.ram_bytes for item in resident) + deltas[0]),
        vram_budget_bytes=max(1, vram + deltas[1]) if gpu_budget else None,
        cpu_threads_budget=max(1, sum(item.cpu_threads for item in resident) + deltas[2]),
    )
    assert (exceeded_budget(budgets, resident) is None) == budgets.admits(resident)


def test_each_budget_admits_its_exact_total_and_names_itself_one_byte_below() -> None:
    resident = [ResourceFootprint(ram_bytes=5, vram_bytes=7, cpu_threads=3)] * 2
    exact = WarmBudgets(
        max_resident=2, ram_budget_bytes=10, vram_budget_bytes=14, cpu_threads_budget=6
    )
    assert exceeded_budget(exact, resident) is None
    assert exceeded_budget(replace(exact, max_resident=1), resident) == "max_resident_workers"
    assert exceeded_budget(replace(exact, ram_budget_bytes=9), resident) == "ram_budget_bytes"
    assert exceeded_budget(replace(exact, vram_budget_bytes=13), resident) == "vram_budget_bytes"
    assert exceeded_budget(replace(exact, cpu_threads_budget=5), resident) == "cpu_threads_budget"
    assert exceeded_budget(replace(exact, vram_budget_bytes=None), resident) == "vram_budget_bytes"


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
        (lambda b: b.update(load_wait_seconds=0.0), "load_wait_seconds"),
        (lambda b: b.update(load_wait_seconds=-1.0), "load_wait_seconds"),
        (lambda b: b.update(load_wait_seconds=math.inf), "load_wait_seconds"),
        (lambda b: b.update(load_wait_seconds=math.nan), "load_wait_seconds"),
        (lambda b: b.update(load_wait_seconds="30"), "load_wait_seconds"),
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


def test_the_load_wait_is_a_profile_value_with_an_override(tmp_path: Path) -> None:
    # Every committed profile states it (decision 315); an override reaches the settings.
    for path in (H200, DEV):
        assert ConceptModelPoolSettings.model_validate(_block(path)).load_wait_seconds == 300.0
    root = _code_root(tmp_path)
    block = _block(H200)
    block["load_wait_seconds"] = 7.5
    settings, _ = load_concept_model_pool(root, _write(root, block))
    assert settings.load_wait_seconds == 7.5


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


def test_constructing_a_pool_directly_checks_the_host_total_too(tmp_path: Path) -> None:
    # Review F4: the host check lived only in the loader. The approved H200 pool is valid on
    # its own, so only the host file of an 8 GB board refuses it at construction.
    root = _code_root(tmp_path)
    block = _block(H200)
    block["gpu_sharing"]["host_service_set"] = "configs/hosts/dev-8gb.example.yaml"
    settings = ConceptModelPoolSettings.model_validate(block)
    doubles: dict[str, Any] = {"shared_leases": FakeSharedLeases([])}
    with pytest.raises(ConceptModelPoolError, match="exceeds the host GPU total"):
        ConceptModelPool(settings, ProjectPaths(root), {}, **doubles)
    # A GPU pool cannot be checked without paths, and a host file the pool cannot read is
    # refused; the code root may differ from the project root (a worktree).
    with pytest.raises(ConceptModelPoolError, match="project paths"):
        ConceptModelPool(settings, None, {}, **doubles)
    other = tmp_path / "elsewhere"
    other.mkdir()
    with pytest.raises(ConceptModelPoolError, match="host file is unusable"):
        ConceptModelPool(settings, ProjectPaths(other), {}, **doubles)
    with pytest.raises(ConceptModelPoolError, match="exceeds the host GPU total"):
        ConceptModelPool(settings, ProjectPaths(other), {}, code_root=root, **doubles)
    fitting = ConceptModelPoolSettings.model_validate(_block(H200))
    ConceptModelPool(fitting, ProjectPaths(other), {}, code_root=root, **doubles)


def test_constructing_a_pool_directly_checks_the_member_caps_too(tmp_path: Path) -> None:
    # R4: the member-cap check lived only in the loader, so a pool built from hand-made settings
    # could charge a member less than its own profile lets it use. It runs on the same root as
    # the host check (the code root when given, else the project root).
    root = _code_root(tmp_path)
    block = _block(H200)
    block["members"]["embedder"]["footprint"]["ram_bytes"] = 8 * GIB - 1
    settings = ConceptModelPoolSettings.model_validate(block)
    doubles: dict[str, Any] = {"shared_leases": FakeSharedLeases([])}
    with pytest.raises(ConceptModelPoolError, match=r"member embedder.*below.*member profile"):
        ConceptModelPool(settings, ProjectPaths(root), {}, **doubles)
    other = tmp_path / "elsewhere"
    other.mkdir()
    with pytest.raises(ConceptModelPoolError, match=r"member embedder.*below.*member profile"):
        ConceptModelPool(settings, ProjectPaths(other), {}, code_root=root, **doubles)
    # Without paths and without a code root a CPU pool has no profile files to read: the member
    # check is skipped, not weakened elsewhere.
    cpu = _cpu_block()
    cpu["members"]["embedder"]["footprint"]["ram_bytes"] = 1
    ConceptModelPool(ConceptModelPoolSettings.model_validate(cpu), None, {})


def test_the_host_member_and_peer_checks_share_one_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # R4: the peer labels were read under the project root while the host file came from the
    # code root; a worktree pool then watched peers that were not its host's.
    from image_correction import host_service_set

    root = _code_root(tmp_path)
    other = tmp_path / "elsewhere"
    other.mkdir()
    seen: list[Path] = []
    real = host_service_set.peer_lease_labels

    def spy(code_root: Path, *args: Any, **kwargs: Any) -> Any:
        seen.append(code_root)
        return real(code_root, *args, **kwargs)

    monkeypatch.setattr(host_service_set, "peer_lease_labels", spy)
    settings = ConceptModelPoolSettings.model_validate(_block(H200))
    pool = ConceptModelPool(settings, ProjectPaths(other), {}, code_root=root)
    asyncio.run(pool.aclose())
    assert seen == [root]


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
    return ConceptModelPoolSettings.model_validate(block), _paths(tmp_path)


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

    def settle(self) -> None:
        self._contended = False


def _warm(idle: float, poll: float, **budget: int) -> ConceptModelPoolSettings:
    block = _block(H200)
    block["idle_grace_seconds"] = idle
    block["warm_pool"]["contention_poll_seconds"] = poll
    block["warm_pool"].update(budget)
    return ConceptModelPoolSettings.model_validate(block)


def test_a_warm_member_stays_resident_then_unloads_at_the_idle_timeout(tmp_path: Path) -> None:
    log: list[str] = []
    settings = _warm(0.3, 0.05)

    async def scenario() -> None:
        shared = FakeSharedLeases(log)
        pool = ConceptModelPool(settings, _paths(tmp_path), _loaders(log), shared_leases=shared)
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


def test_a_warm_member_yields_at_once_to_a_waiting_peer(tmp_path: Path) -> None:
    log: list[str] = []
    settings = _warm(900.0, 0.05)

    async def scenario() -> None:
        pool = ConceptModelPool(
            settings,
            _paths(tmp_path),
            _loaders(log),
            shared_leases=FakeSharedLeases(log, contended=True),
        )
        async with pool.use("reranker"):
            pass
        # A waiting peer: the drained member never stays resident.
        assert (await pool.snapshot())["reranker"] == "stopped"
        await pool.aclose()

    asyncio.run(scenario())
    assert log == ["lease:acquire", "load:reranker", "close:reranker", "lease:release"]


def test_closing_the_pool_unloads_resident_members(tmp_path: Path) -> None:
    log: list[str] = []
    settings = _warm(900.0, 0.05)

    async def scenario() -> None:
        pool = ConceptModelPool(
            settings, _paths(tmp_path), _loaders(log), shared_leases=FakeSharedLeases(log)
        )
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
    settings = _warm(900.0, 0.05)
    paths = _paths(tmp_path)
    declaration = paths.root / ".tmp" / "gpu-leases" / f"protocol-{CONCEPT_POOL_LEASE_LABEL}"
    log: list[str] = []

    async def scenario() -> None:
        async with ConceptModelPool(settings, paths, _loaders(log)) as pool:
            async with pool.use("reranker"):
                assert declaration.exists()
            assert (await pool.snapshot())["reranker"] == "stopped"

    asyncio.run(scenario())
    assert log == ["load:reranker", "close:reranker"]
    # The protocol declaration is withdrawn when the pool closes.
    assert not declaration.exists()


def test_a_slow_unload_fails_and_keeps_its_state() -> None:
    settings = ConceptModelPoolSettings.model_validate(_cpu_block(teardown_seconds=0.05))

    class Slow(FakeBackend):
        async def aclose(self) -> None:
            await asyncio.sleep(1.0)

    async def load() -> Slow:
        return Slow("reranker", [])

    async def scenario() -> None:
        pool = ConceptModelPool(settings, None, {"reranker": load})
        with pytest.raises(ConceptModelPoolError, match=r"reranker.*did not close") as caught:
            async with pool.use("reranker"):
                pass
        assert isinstance(caught.value.__cause__, TimeoutError)
        assert (await pool.snapshot())["reranker"] == "stop_failed"

    asyncio.run(scenario())


# Review F1: a member is forgotten and its lease released only after its close succeeded.


class FlakyBackend(FakeBackend):
    """Its first ``failures`` closes raise (a child that did not exit); then it closes."""

    def __init__(self, name: str, log: list[str], failures: int) -> None:
        super().__init__(name, log)
        self.failures, self.attempts = failures, 0

    async def aclose(self) -> None:
        self.attempts += 1
        if self.attempts <= self.failures:
            self.log.append(f"close-failed:{self.name}")
            raise RuntimeError("child did not exit")
        self.log.append(f"close:{self.name}")


def _flaky(log: list[str], failures: int, name: str = "reranker") -> dict[str, Any]:
    loads: list[str] = []

    async def load() -> FlakyBackend:
        log.append(f"load:{name}")
        loads.append(name)
        # Only the first backend is flaky; a reload after a repaired close is healthy.
        return FlakyBackend(name, log, failures if len(loads) == 1 else 0)

    return {name: load}


def test_a_failed_close_keeps_the_lease_until_a_retry_closes(tmp_path: Path) -> None:
    log: list[str] = []
    settings = _warm(900.0, 0.05)

    async def scenario() -> None:
        pool = ConceptModelPool(
            settings, _paths(tmp_path), _flaky(log, 1), shared_leases=FakeSharedLeases(log)
        )
        async with pool.use("reranker"):
            pass
        with pytest.raises(ResourceLifecycleError) as caught:
            await pool.aclose()
        assert isinstance(caught.value.__cause__, ConceptModelPoolError)
        assert "reranker" in str(caught.value.__cause__)
        assert (await pool.snapshot())["reranker"] == "stop_failed"
        assert "lease:release" not in log
        await pool.aclose()
        assert (await pool.snapshot())["reranker"] == "stopped"

    asyncio.run(scenario())
    assert log == [
        "lease:acquire",
        "load:reranker",
        "close-failed:reranker",
        "close:reranker",
        "lease:release",
    ]


def test_a_close_that_always_fails_never_releases_the_lease(tmp_path: Path) -> None:
    log: list[str] = []
    settings = _warm(900.0, 0.05)

    async def scenario() -> None:
        pool = ConceptModelPool(
            settings, _paths(tmp_path), _flaky(log, 99), shared_leases=FakeSharedLeases(log)
        )
        async with pool.use("reranker"):
            pass
        for _ in range(3):
            with pytest.raises(ResourceLifecycleError) as caught:
                await pool.aclose()
            assert "reranker" in str(caught.value.__cause__)
        assert (await pool.snapshot())["reranker"] == "stop_failed"

    asyncio.run(scenario())
    assert log.count("close-failed:reranker") == 3 and "close:reranker" not in log
    assert "lease:release" not in log


def test_a_failed_idle_stop_keeps_the_lease_until_the_next_close_succeeds(tmp_path: Path) -> None:
    log: list[str] = []
    settings = _warm(0.2, 0.05)

    async def scenario() -> None:
        pool = ConceptModelPool(
            settings, _paths(tmp_path), _flaky(log, 1), shared_leases=FakeSharedLeases(log)
        )
        async with pool.use("reranker"):
            pass
        await asyncio.sleep(0.6)
        # The idle stop failed with nobody waiting: the state shows it and the lease stays.
        assert (await pool.snapshot())["reranker"] == "stop_failed"
        assert "lease:release" not in log
        await pool.aclose()

    asyncio.run(scenario())
    assert log[-3:] == ["close-failed:reranker", "close:reranker", "lease:release"]


def test_a_failed_close_is_retried_when_the_member_is_used_again(tmp_path: Path) -> None:
    log: list[str] = []
    settings = _warm(900.0, 0.05)

    async def scenario() -> None:
        leases = FakeSharedLeases(log, contended=True)
        pool = ConceptModelPool(settings, _paths(tmp_path), _flaky(log, 1), shared_leases=leases)
        # A waiting peer unloads the drained member at once; that close fails.
        with pytest.raises(ConceptModelPoolError, match="did not close"):
            async with pool.use("reranker"):
                pass
        assert "lease:release" not in log
        # The peer is gone: the next use reaps the failed member (a second close) first.
        leases.settle()
        async with pool.use("reranker"):
            assert (await pool.snapshot())["reranker"] == "running"
        await pool.aclose()

    asyncio.run(scenario())
    assert log.index("close:reranker") < log.index("lease:release")
    assert log.count("close-failed:reranker") == 1


def _real_warm(tmp_path: Path) -> tuple[ConceptModelPoolSettings, ProjectPaths]:
    # The real file lease, no declared peers (so the drained member unloads at once).
    block = _block(H200)
    block["idle_grace_seconds"] = 900.0
    block["warm_pool"]["contention_poll_seconds"] = 0.05
    block["teardown_seconds"] = 0.1
    block["gpu_sharing"]["lease_timeout_seconds"] = 0.3
    return ConceptModelPoolSettings.model_validate(block), _paths(tmp_path)


@pytest.mark.parametrize("warm", [True, False], ids=["warm", "on-demand"])
def test_a_peer_waits_for_the_gpu_while_a_close_has_failed(tmp_path: Path, warm: bool) -> None:
    settings, paths = _real_warm(tmp_path) if warm else _gpu_on_demand(tmp_path)
    peer = gpu_lease_manager_from_settings(paths, settings.gpu_sharing, label="peer")
    assert peer is not None
    log: list[str] = []

    async def scenario() -> None:
        pool = ConceptModelPool(settings, paths, _flaky(log, 1))
        with pytest.raises(ConceptModelPoolError, match=r"reranker.*did not close"):
            async with pool.use("reranker"):
                pass
        # The backend that failed to close still holds the GPU: the peer is refused.
        with pytest.raises(GpuLeaseTimeoutError):
            peer.acquire((0,)).release()
        # The retry closes it for real, and only then may the peer take the GPU.
        await pool.aclose()
        peer.acquire((0,)).release()

    asyncio.run(scenario())
    assert log.count("close-failed:reranker") == 1 and log[-1] == "close:reranker"


def test_a_cancelled_user_still_closes_the_member_and_frees_the_lease(tmp_path: Path) -> None:
    settings, paths = _gpu_on_demand(tmp_path)
    peer = gpu_lease_manager_from_settings(paths, settings.gpu_sharing, label="peer")
    assert peer is not None
    log: list[str] = []

    async def scenario() -> None:
        async with ConceptModelPool(settings, paths, _loaders(log)) as pool:
            entered = asyncio.Event()

            async def body() -> None:
                async with pool.use("reranker"):
                    entered.set()
                    await asyncio.sleep(30)

            task = asyncio.create_task(body())
            await entered.wait()
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            peer.acquire((0,)).release()

    asyncio.run(scenario())
    assert log == ["load:reranker", "close:reranker"]


# Review F3 and decision 399: the approved budget holds the three members at their own caps.
# Under a smaller budget only the members that fit stay together: a load that does not fit
# first unloads idle members, least recently used first, and is refused by name only when
# members in use (or a failed unload) block it.


def _budget_pool(
    tmp_path: Path,
    log: list[str],
    loaders: Mapping[str, Any] | None = None,
    idle: float = 900.0,
    load_wait: float | None = None,
    **budget: Any,
) -> ConceptModelPool:
    block = _block(H200)
    block["idle_grace_seconds"] = idle
    if load_wait is not None:
        block["load_wait_seconds"] = load_wait
    block["warm_pool"]["contention_poll_seconds"] = 0.05
    block["warm_pool"].update(budget)
    return ConceptModelPool(
        ConceptModelPoolSettings.model_validate(block),
        _paths(tmp_path),
        loaders or _loaders(log),
        shared_leases=FakeSharedLeases(log),
    )


def _resident_pool(tmp_path: Path, log: list[str], idle: float = 900.0) -> ConceptModelPool:
    """The H200 pool under a budget too small for all three members (``SMALL_BUDGET``)."""

    return _budget_pool(tmp_path, log, idle=idle, **SMALL_BUDGET)


def _eviction_log(pool: ConceptModelPool) -> list[tuple[str, str, str, str]]:
    return [(item.kind, item.member, item.for_member, item.reason) for item in pool.events]


async def _touch_in_order(pool: ConceptModelPool, order: tuple[str, ...]) -> None:
    for name in order:
        async with pool.use(name):
            pass


def test_a_warm_pool_keeps_the_pair_that_fits_without_evicting_anything(tmp_path: Path) -> None:
    log: list[str] = []

    async def scenario() -> None:
        pool = _resident_pool(tmp_path, log)
        await _touch_in_order(pool, ("restorer", "reranker", "restorer", "reranker"))
        assert await pool.snapshot() == {
            "restorer": "running",
            "reranker": "running",
            "embedder": "stopped",
        }
        assert pool.events == ()
        await pool.aclose()

    asyncio.run(scenario())
    assert log.count("load:restorer") == 1 and log.count("load:reranker") == 1


def test_an_idle_pair_is_evicted_least_recently_used_first_for_the_third(tmp_path: Path) -> None:
    log: list[str] = []

    async def scenario() -> list[tuple[str, str, str, str]]:
        pool = _resident_pool(tmp_path, log)
        await _touch_in_order(pool, ("restorer", "reranker"))
        async with pool.use("embedder"):
            assert await pool.snapshot() == {
                "restorer": "stopped",
                "reranker": "stopped",
                "embedder": "running",
            }
        events = _eviction_log(pool)
        await pool.aclose()
        return events

    # The first budget short is RAM (18 > 16 GiB); once the restorer is gone the CPU is (5 > 4).
    assert asyncio.run(scenario()) == [
        ("evicted", "restorer", "embedder", "ram_budget_bytes"),
        ("evicted", "reranker", "embedder", "cpu_threads_budget"),
    ]
    assert log.index("close:restorer") < log.index("close:reranker") < log.index("load:embedder")


@pytest.mark.parametrize(
    ("order", "evicted"),
    [
        (("restorer", "reranker"), "restorer"),
        (("reranker", "restorer"), "reranker"),
        (("restorer", "reranker", "restorer"), "reranker"),
        (("reranker", "restorer", "reranker"), "restorer"),
    ],
)
def test_a_looser_budget_evicts_only_the_least_recently_used_member(
    tmp_path: Path, order: tuple[str, ...], evicted: str
) -> None:
    # Non-default budget: 16 GiB RAM with 8 CPU threads, so only RAM is short (18 > 16 GiB)
    # and one eviction is enough.
    log: list[str] = []
    kept = ({"restorer", "reranker"} - {evicted}).pop()

    async def scenario() -> None:
        pool = _budget_pool(tmp_path, log, ram_budget_bytes=16 * GIB, cpu_threads_budget=8)
        await _touch_in_order(pool, order)
        async with pool.use("embedder"):
            states = await pool.snapshot()
        assert states[evicted] == "stopped" and states[kept] == "running"
        assert _eviction_log(pool) == [("evicted", evicted, "embedder", "ram_budget_bytes")]
        await pool.aclose()

    asyncio.run(scenario())
    assert log.index(f"close:{evicted}") < log.index("load:embedder") < log.index(f"close:{kept}")


def test_the_approved_budget_holds_all_three_members_loaded_together(tmp_path: Path) -> None:
    # Decision 399 (24 GiB RAM, 6 threads, 12 GiB VRAM) is the committed H200 profile: the three
    # members at their own caps stay resident, none is evicted, each loads once.
    log: list[str] = []

    async def scenario() -> None:
        pool = _budget_pool(tmp_path, log)
        await _touch_in_order(pool, (*MEMBERS, "embedder", "restorer", "reranker"))
        assert set((await pool.snapshot()).values()) == {"running"}
        assert pool.events == ()
        await pool.aclose()

    asyncio.run(scenario())
    assert [item for item in log if item.startswith("load:")] == [f"load:{n}" for n in MEMBERS]


def test_one_resident_slot_evicts_the_previous_idle_member_on_every_load(tmp_path: Path) -> None:
    log: list[str] = []

    async def scenario() -> list[tuple[str, str, str, str]]:
        pool = _budget_pool(tmp_path, log, max_resident_workers=1)
        await _touch_in_order(pool, ("restorer", "reranker", "restorer"))
        events = _eviction_log(pool)
        await pool.aclose()
        return events

    assert asyncio.run(scenario()) == [
        ("evicted", "restorer", "reranker", "max_resident_workers"),
        ("evicted", "reranker", "restorer", "max_resident_workers"),
    ]


def test_a_member_in_use_is_never_evicted(tmp_path: Path) -> None:
    # Reranker is the least recently used but busy: the restorer, idle and more recent, goes.
    log: list[str] = []

    async def scenario() -> None:
        pool = _budget_pool(tmp_path, log, ram_budget_bytes=16 * GIB, cpu_threads_budget=8)
        async with pool.use("reranker"):
            await _touch_in_order(pool, ("restorer",))
            async with pool.use("embedder"):
                states = await pool.snapshot()
            assert states == {"restorer": "stopped", "reranker": "running", "embedder": "running"}
            assert "close:reranker" not in log
        assert _eviction_log(pool) == [("evicted", "restorer", "embedder", "ram_budget_bytes")]
        await pool.aclose()

    asyncio.run(scenario())
    assert log.count("close:reranker") == 1


def test_a_load_that_members_in_use_block_is_refused_by_name_without_evicting(
    tmp_path: Path,
) -> None:
    log: list[str] = []

    async def scenario() -> None:
        pool = _resident_pool(tmp_path, log)
        await _touch_in_order(pool, ("reranker",))
        async with pool.use("restorer"):
            # Evicting the idle reranker would not make room beside the busy restorer.
            with pytest.raises(
                ConceptModelPoolError, match=r"embedder.*ram_budget_bytes.*restorer \(in use\)"
            ):
                async with pool.use("embedder"):
                    pass
            assert (await pool.snapshot())["reranker"] == "running"
            assert "close:reranker" not in log
        assert pool.events == ()
        await pool.aclose()

    asyncio.run(scenario())
    assert "load:embedder" not in log


def test_a_failed_eviction_keeps_the_member_and_refuses_by_name(tmp_path: Path) -> None:
    log: list[str] = []

    async def scenario() -> None:
        pool = _budget_pool(
            tmp_path, log, {**_loaders(log), **_flaky(log, 99, "restorer")}, **SMALL_BUDGET
        )
        await _touch_in_order(pool, ("restorer",))
        with pytest.raises(ConceptModelPoolError, match=r"embedder.*'restorer' did not close"):
            async with pool.use("embedder"):
                pass
        snapshot = await pool.snapshot()
        assert snapshot["restorer"] == "stop_failed" and snapshot["embedder"] == "stopped"
        assert [item.kind for item in pool.events] == ["eviction_failed"]
        assert "lease:release" not in log
        # The failed member keeps blocking, named, until a close succeeds.
        with pytest.raises(ConceptModelPoolError, match=r"embedder.*restorer \(stop_failed\)"):
            async with pool.use("embedder"):
                pass
        with pytest.raises(ResourceLifecycleError):
            await pool.aclose()

    asyncio.run(scenario())
    assert "load:embedder" not in log and "lease:release" not in log


def test_a_member_whose_close_failed_still_counts_against_the_budgets(tmp_path: Path) -> None:
    log: list[str] = []

    async def scenario() -> None:
        pool = ConceptModelPool(
            _warm(900.0, 0.05, **SMALL_BUDGET),
            _paths(tmp_path),
            {**_loaders(log), **_flaky(log, 99)},
            shared_leases=FakeSharedLeases(log),
        )
        async with pool.use("reranker"):
            pass
        with pytest.raises(ResourceLifecycleError):
            await pool.aclose()
        assert (await pool.snapshot())["reranker"] == "stop_failed"
        # The failed member still holds RAM, CPU and the GPU: the embedder is refused beside it.
        with pytest.raises(ConceptModelPoolError, match=r"embedder.*cpu_threads_budget"):
            async with pool.use("embedder"):
                pass

    asyncio.run(scenario())
    assert "load:embedder" not in log


def test_concurrent_loads_cannot_both_pass_a_budget_check(tmp_path: Path) -> None:
    log: list[str] = []

    async def scenario() -> list[Any]:
        pool = _resident_pool(tmp_path, log)
        await pool.snapshot()
        acquire = pool._manager.acquire

        async def slow_acquire(name: str) -> Any:
            # A gap between the budget check and the member counting as loaded (labelled
            # double): only the pool's admission lock keeps a second check out of it.
            await asyncio.sleep(0.05)
            return await acquire(name)

        pool._manager.acquire = slow_acquire

        async def run(name: str) -> None:
            async with pool.use(name):
                await asyncio.sleep(0.05)

        results = await asyncio.gather(run("embedder"), run("restorer"), return_exceptions=True)
        await pool.aclose()
        return list(results)

    results = asyncio.run(scenario())
    refused = [item for item in results if isinstance(item, ConceptModelPoolError)]
    assert len(refused) == 1 and results.count(None) == 1


def test_a_load_does_not_wait_for_the_idle_timeout_while_idle_members_hold_the_budget(
    tmp_path: Path,
) -> None:
    log: list[str] = []

    async def scenario() -> float:
        pool = _resident_pool(tmp_path, log, idle=900.0)
        await _touch_in_order(pool, ("restorer", "reranker"))
        started = asyncio.get_running_loop().time()
        async with pool.use("embedder"):
            pass
        elapsed = asyncio.get_running_loop().time() - started
        await pool.aclose()
        return elapsed

    assert asyncio.run(scenario()) < 5.0
    assert "load:embedder" in log


class GatedBackend(FakeBackend):
    """Its close waits for ``gate`` so a second request can race the eviction."""

    def __init__(
        self, name: str, log: list[str], entered: asyncio.Event, gate: asyncio.Event
    ) -> None:
        super().__init__(name, log)
        self.entered, self.gate = entered, gate

    async def aclose(self) -> None:
        self.entered.set()
        await self.gate.wait()
        await super().aclose()


def test_a_use_racing_an_eviction_is_refused_by_name_then_reloads_once_the_member_is_idle(
    tmp_path: Path,
) -> None:
    log: list[str] = []

    async def scenario() -> list[tuple[str, str, str, str]]:
        entered, gate, loaded = asyncio.Event(), asyncio.Event(), asyncio.Event()
        held = asyncio.Event()

        async def load_restorer() -> GatedBackend:
            log.append("load:restorer")
            return GatedBackend("restorer", log, entered, gate)

        pool = _budget_pool(
            tmp_path, log, {**_loaders(log), "restorer": load_restorer}, **SMALL_BUDGET
        )
        await _touch_in_order(pool, ("restorer", "reranker"))

        async def embedder() -> None:
            async with pool.use("embedder"):
                loaded.set()
                await held.wait()

        async def touch_restorer() -> None:
            async with pool.use("restorer"):
                pass

        first = asyncio.create_task(embedder())
        await entered.wait()
        # The restorer is mid-eviction; this request must queue behind the admission lock.
        second = asyncio.create_task(touch_restorer())
        await asyncio.sleep(0.05)
        assert not second.done()
        gate.set()
        await loaded.wait()
        # Admitted after the eviction, the racer sees the embedder in use and is refused.
        with pytest.raises(ConceptModelPoolError, match=r"restorer.*embedder \(in use\)"):
            await second
        assert _eviction_log(pool) == [
            ("evicted", "restorer", "embedder", "ram_budget_bytes"),
            ("evicted", "reranker", "embedder", "cpu_threads_budget"),
        ]
        held.set()
        await first
        # The embedder is idle now: the restorer reloads a fresh backend by evicting it.
        await touch_restorer()
        events = _eviction_log(pool)
        await pool.aclose()
        return events

    assert asyncio.run(scenario())[2:] == [
        ("evicted", "embedder", "restorer", "cpu_threads_budget")
    ]
    assert log.count("load:restorer") == 2
    assert log.index("close:embedder") < len(log) - 1 - log[::-1].index("load:restorer")


# Two-phase admission (R3-RESIDUAL-P3 R1): the budget is reserved under the admission lock and
# the load runs outside it, so a resident member never waits behind another member's load.
# Labelled doubles: gated loaders and closes order the interleavings without sleeps; the tests
# that hold ``pool._admission`` or read ``pool._reserved`` say so.


async def _until(predicate: Callable[[], bool], limit: float = 5.0) -> None:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + limit
    while not predicate():
        assert loop.time() < deadline, "the condition never held"
        await asyncio.sleep(0.01)


def _gated(
    log: list[str], name: str, entered: asyncio.Event, gate: asyncio.Event, *, fail: bool = False
) -> Callable[[], Any]:
    """A loader that signals ``entered`` and then waits for ``gate`` (and may then fail)."""

    async def load() -> FakeBackend:
        log.append(f"load:{name}")
        entered.set()
        await gate.wait()
        if fail:
            raise RuntimeError("load failed")
        return FakeBackend(name, log)

    return load


async def _hold(pool: ConceptModelPool, name: str, held: asyncio.Event, leased: list[str]) -> None:
    async with pool.use(name):
        leased.append(name)
        await held.wait()


def test_a_resident_member_is_served_while_another_member_loads(tmp_path: Path) -> None:
    log: list[str] = []

    async def scenario() -> None:
        entered, gate = asyncio.Event(), asyncio.Event()
        pool = _budget_pool(
            tmp_path, log, {**_loaders(log), "embedder": _gated(log, "embedder", entered, gate)}
        )
        await _touch_in_order(pool, ("restorer",))
        loading = asyncio.create_task(_touch_in_order(pool, ("embedder",)))
        await entered.wait()
        async with asyncio.timeout(2.0):
            async with pool.use("restorer") as backend:
                assert backend.name == "restorer"
        assert not loading.done()
        gate.set()
        await loading
        await pool.aclose()

    asyncio.run(scenario())
    assert log.count("load:restorer") == 1


def test_an_on_demand_member_is_served_while_another_member_loads() -> None:
    settings = ConceptModelPoolSettings.model_validate(_cpu_block())
    log: list[str] = []

    async def scenario() -> None:
        entered, gate, held = asyncio.Event(), asyncio.Event(), asyncio.Event()
        loaders = {**_loaders(log), "embedder": _gated(log, "embedder", entered, gate)}
        async with ConceptModelPool(settings, None, loaders) as pool:
            leased: list[str] = []
            owner = asyncio.create_task(_hold(pool, "restorer", held, leased))
            await _until(lambda: bool(leased))
            loading = asyncio.create_task(_touch_in_order(pool, ("embedder",)))
            await entered.wait()
            async with asyncio.timeout(2.0):
                async with pool.use("restorer"):
                    pass
            gate.set()
            await loading
            held.set()
            await owner

    asyncio.run(scenario())
    assert log.count("load:restorer") == 1


def test_a_resident_member_is_served_while_an_eviction_closes_another(tmp_path: Path) -> None:
    # The reranker is idle and resident while the restorer's close is in flight: it is leased at
    # once, and because it is then in use the pending load is refused by name and never closes it.
    log: list[str] = []

    async def scenario() -> list[tuple[str, str, str, str]]:
        entered, gate, held = asyncio.Event(), asyncio.Event(), asyncio.Event()

        async def load_restorer() -> GatedBackend:
            log.append("load:restorer")
            return GatedBackend("restorer", log, entered, gate)

        pool = _budget_pool(
            tmp_path, log, {**_loaders(log), "restorer": load_restorer}, **SMALL_BUDGET
        )
        await _touch_in_order(pool, ("restorer", "reranker"))
        request = asyncio.create_task(_touch_in_order(pool, ("embedder",)))
        await entered.wait()
        leased: list[str] = []
        owner = asyncio.create_task(_hold(pool, "reranker", held, leased))
        await _until(lambda: bool(leased))
        gate.set()
        with pytest.raises(ConceptModelPoolError, match=r"embedder.*reranker \(in use\)"):
            await request
        assert "close:reranker" not in log
        held.set()
        await owner
        events = _eviction_log(pool)
        await pool.aclose()
        return events

    assert asyncio.run(scenario()) == [("evicted", "restorer", "embedder", "ram_budget_bytes")]


def test_two_requests_for_one_cold_member_load_it_once(tmp_path: Path) -> None:
    log: list[str] = []

    async def scenario() -> None:
        entered, gate = asyncio.Event(), asyncio.Event()
        pool = _budget_pool(
            tmp_path, log, {**_loaders(log), "restorer": _gated(log, "restorer", entered, gate)}
        )
        first = asyncio.create_task(_touch_in_order(pool, ("restorer",)))
        await entered.wait()
        second = asyncio.create_task(_touch_in_order(pool, ("restorer",)))
        await asyncio.sleep(0.02)
        gate.set()
        await asyncio.gather(first, second)
        assert pool._reserved == {}  # labelled: the reservation counter is empty again
        await pool.aclose()

    asyncio.run(scenario())
    assert log.count("load:restorer") == 1


def test_two_loads_over_the_budget_never_both_proceed(tmp_path: Path) -> None:
    # The restorer loads; the embedder cannot fit beside it. It waits for that load to settle,
    # then sees the restorer in use and is refused by name; its loader never runs.
    log: list[str] = []

    async def scenario() -> None:
        entered, gate, held = asyncio.Event(), asyncio.Event(), asyncio.Event()
        pool = _budget_pool(
            tmp_path,
            log,
            {**_loaders(log), "restorer": _gated(log, "restorer", entered, gate)},
            **SMALL_BUDGET,
        )
        leased: list[str] = []
        first = asyncio.create_task(_hold(pool, "restorer", held, leased))
        await entered.wait()
        second = asyncio.create_task(_touch_in_order(pool, ("embedder",)))
        await asyncio.sleep(0.05)
        assert not second.done()
        gate.set()
        with pytest.raises(ConceptModelPoolError, match=r"embedder.*restorer \(in use\)"):
            await second
        held.set()
        await first
        await pool.aclose()

    asyncio.run(scenario())
    assert "load:embedder" not in log


def test_a_waiting_load_proceeds_once_the_loaded_member_is_idle(tmp_path: Path) -> None:
    log: list[str] = []

    async def scenario() -> list[tuple[str, str, str, str]]:
        entered, gate = asyncio.Event(), asyncio.Event()
        pool = _budget_pool(
            tmp_path,
            log,
            {**_loaders(log), "restorer": _gated(log, "restorer", entered, gate)},
            **SMALL_BUDGET,
        )
        first = asyncio.create_task(_touch_in_order(pool, ("restorer",)))
        await entered.wait()
        second = asyncio.create_task(_touch_in_order(pool, ("embedder",)))
        await asyncio.sleep(0.05)
        assert not second.done()
        # Labelled technique: hold the admission lock so the waiter re-evaluates only after the
        # first request has returned the restorer (the waiter waits outside the lock).
        await asyncio.wait_for(pool._admission.acquire(), 2.0)
        try:
            gate.set()
            await first
            await asyncio.sleep(0.05)
            assert not second.done()
        finally:
            pool._admission.release()
        await second
        events = _eviction_log(pool)
        await pool.aclose()
        return events

    assert asyncio.run(scenario()) == [("evicted", "restorer", "embedder", "cpu_threads_budget")]
    assert log.index("close:restorer") < log.index("load:embedder")


def test_a_waiting_load_is_refused_by_name_when_the_wait_runs_out(tmp_path: Path) -> None:
    log: list[str] = []

    async def scenario() -> None:
        entered, gate, held = asyncio.Event(), asyncio.Event(), asyncio.Event()
        pool = _budget_pool(
            tmp_path,
            log,
            {**_loaders(log), "restorer": _gated(log, "restorer", entered, gate)},
            load_wait=0.1,
            **SMALL_BUDGET,
        )
        leased: list[str] = []
        first = asyncio.create_task(_hold(pool, "restorer", held, leased))
        await entered.wait()
        with pytest.raises(ConceptModelPoolError, match=r"embedder.*restorer \(loading\)"):
            await _touch_in_order(pool, ("embedder",))
        # The refused waiter held nothing: the load it waited for still completes.
        gate.set()
        await _until(lambda: bool(leased))
        held.set()
        await first
        assert pool._reserved == {}
        await pool.aclose()

    asyncio.run(scenario())
    assert "load:embedder" not in log


def test_a_cancelled_waiter_releases_nothing_it_does_not_hold(tmp_path: Path) -> None:
    log: list[str] = []

    async def scenario() -> None:
        entered, gate = asyncio.Event(), asyncio.Event()
        pool = _budget_pool(
            tmp_path,
            log,
            {**_loaders(log), "restorer": _gated(log, "restorer", entered, gate)},
            **SMALL_BUDGET,
        )
        first = asyncio.create_task(_touch_in_order(pool, ("restorer",)))
        await entered.wait()
        second = asyncio.create_task(_touch_in_order(pool, ("embedder",)))
        await asyncio.sleep(0.05)
        second.cancel()
        with pytest.raises(asyncio.CancelledError):
            await second
        # The load's own reservation is intact (the cancelled waiter never took one).
        assert pool._reserved == {"restorer": 1}
        gate.set()
        await first
        assert pool._reserved == {}
        assert (await pool.snapshot())["restorer"] == "running"
        await _touch_in_order(pool, ("embedder",))
        await pool.aclose()

    asyncio.run(scenario())
    assert log.count("load:restorer") == 1


@pytest.mark.parametrize("how", ["cancelled", "failed"])
def test_a_load_that_does_not_complete_releases_its_reservation(tmp_path: Path, how: str) -> None:
    log: list[str] = []

    async def scenario() -> None:
        entered, gate = asyncio.Event(), asyncio.Event()
        pool = _budget_pool(
            tmp_path,
            log,
            {
                **_loaders(log),
                "restorer": _gated(log, "restorer", entered, gate, fail=how == "failed"),
            },
            **SMALL_BUDGET,
        )
        first = asyncio.create_task(_touch_in_order(pool, ("restorer",)))
        await entered.wait()
        second = asyncio.create_task(_touch_in_order(pool, ("embedder",)))
        await asyncio.sleep(0.05)
        assert not second.done()
        if how == "cancelled":
            # R3-CONCEPT-BUDGET: the load is the pool's, so its caller leaving does not end it
            # and the reservation stays until the load settles.
            first.cancel()
            with pytest.raises(asyncio.CancelledError):
                await first
            await asyncio.sleep(0.05)
            assert not second.done() and pool._reserved == {"restorer": 1}
            gate.set()
        else:
            gate.set()
            with pytest.raises(ConceptModelPoolError, match="failed to load"):
                await first
        # The budget the load held is free again: the waiter loads beside nothing.
        await asyncio.wait_for(second, 5.0)
        assert pool._reserved == {}
        assert await pool.snapshot() == {
            "restorer": "stopped",
            "reranker": "stopped",
            "embedder": "running",
        }
        await pool.aclose()

    asyncio.run(scenario())
    assert "load:embedder" in log


def test_an_in_flight_stop_counts_as_freeable_capacity(tmp_path: Path) -> None:
    # Review R2. The embedder needs both the restorer and the reranker gone: the idle reranker is
    # evicted and the restorer, already stopping, is waited for rather than counted as blocking.
    log: list[str] = []

    async def scenario() -> None:
        entered, gate = asyncio.Event(), asyncio.Event()

        async def load_restorer() -> GatedBackend:
            log.append("load:restorer")
            return GatedBackend("restorer", log, entered, gate)

        pool = _budget_pool(
            tmp_path, log, {**_loaders(log), "restorer": load_restorer}, **SMALL_BUDGET
        )
        await _touch_in_order(pool, ("restorer", "reranker"))
        stopping = asyncio.create_task(pool._manager.stop_idle("restorer"))
        await entered.wait()
        assert (await pool.snapshot())["restorer"] == "stopping"
        request = asyncio.create_task(_touch_in_order(pool, ("embedder",)))
        await _until(lambda: "close:reranker" in log)
        await asyncio.sleep(0.05)
        assert not request.done() and "load:embedder" not in log
        gate.set()
        await asyncio.gather(stopping, request)
        assert await pool.snapshot() == {
            "restorer": "stopped",
            "reranker": "stopped",
            "embedder": "running",
        }
        await pool.aclose()

    asyncio.run(scenario())
    assert log.index("close:restorer") < log.index("load:embedder")


def test_an_in_flight_stop_that_makes_room_alone_is_awaited_before_evicting_anyone(
    tmp_path: Path,
) -> None:
    # Review R6. Only RAM is short (18 > 16 GiB): the restorer's stop in flight frees enough, so
    # the idle reranker must stay loaded.
    log: list[str] = []

    async def scenario() -> list[tuple[str, str, str, str]]:
        entered, gate = asyncio.Event(), asyncio.Event()

        async def load_restorer() -> GatedBackend:
            log.append("load:restorer")
            return GatedBackend("restorer", log, entered, gate)

        pool = _budget_pool(
            tmp_path,
            log,
            {**_loaders(log), "restorer": load_restorer},
            ram_budget_bytes=16 * GIB,
            cpu_threads_budget=8,
        )
        await _touch_in_order(pool, ("restorer", "reranker"))
        stopping = asyncio.create_task(pool._manager.stop_idle("restorer"))
        await entered.wait()
        request = asyncio.create_task(_touch_in_order(pool, ("embedder",)))
        await asyncio.sleep(0.05)
        assert not request.done() and "close:reranker" not in log
        gate.set()
        await asyncio.gather(stopping, request)
        states = await pool.snapshot()
        assert states == {"restorer": "stopped", "reranker": "running", "embedder": "running"}
        events = _eviction_log(pool)
        await pool.aclose()
        return events

    assert asyncio.run(scenario()) == []
    assert log.index("close:restorer") < log.index("load:embedder")


def test_the_lru_order_follows_the_last_release_of_overlapping_uses(tmp_path: Path) -> None:
    # Review R3. The restorer is acquired first but returned last, so the reranker is the
    # least recently used (stamping only at acquire would evict the restorer).
    log: list[str] = []

    async def scenario() -> list[tuple[str, str, str, str]]:
        pool = _budget_pool(tmp_path, log, ram_budget_bytes=16 * GIB, cpu_threads_budget=8)
        async with pool.use("restorer"), pool.use("reranker"):
            pass
        async with pool.use("embedder"):
            pass
        events = _eviction_log(pool)
        await pool.aclose()
        return events

    assert asyncio.run(scenario()) == [("evicted", "reranker", "embedder", "ram_budget_bytes")]
