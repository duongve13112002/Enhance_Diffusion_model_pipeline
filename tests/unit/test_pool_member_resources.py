"""Resource block of the two concept-pool members (R3-SERVICE-RESOURCES B4; R-254, R-255).

The reranker and the diacritics restorer are in-process members of the knowledge host's
``ConceptModelPool`` (decision 411). Both profiles carry the shared ``resources`` and
``gpu_lease`` blocks; this file holds the rules they share: the committed values, a
non-default override and a refusal for every key, the keys refused by name, the host admission of
the pool's members (pure, file-based, no GPU) and the pool's ``allocator_zero_on_drain`` release
proof. The allocator probe, the backends and the host lease are labelled doubles or the real file
lease under a test-owned root; nothing here loads a model or claims GPU execution.
"""

from __future__ import annotations

import asyncio
import copy
import shutil
import sys
from collections.abc import Callable
from contextlib import aclosing
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any, get_args

import pytest
import yaml
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from image_correction.concept_model_pool import (
    CONCEPT_POOL_LEASE_LABEL,
    MEMBERS,
    ConceptModelPool,
    ConceptModelPoolError,
    ConceptModelPoolSettings,
)
from image_correction.concept_pool_loaders import cuda_allocated_bytes
from image_correction.diacritics_restoration import RestorerSettings, load_restorer_profile
from image_correction.gpu_lease import GpuLeaseTimeoutError, gpu_lease_manager_from_settings
from image_correction.host_service_set import (
    POOL_MEMBER_KINDS,
    HostServiceSetError,
    load_host_service_set,
    peer_lease_protocols,
    validate_host_service_set,
    validate_pool_host_members,
)
from image_correction.ocr_settings import OCR_CAPABILITIES, load_ocr_service_settings
from image_correction.paths import ProjectPaths
from image_correction.pool_member_resources import (
    MEMBER_REMOVED_RESOURCE_KEYS,
    POOL_MEMBER_CPU_CAPABILITIES,
    POOL_MEMBER_CUDA_CAPABILITIES,
    pool_member_device_ids,
    pool_member_vram_budget_bytes,
)
from image_correction.reranker import RerankerProfile, load_reranker_profile
from image_correction.resource_admission import HostServiceKind, claim_from_resources
from image_correction.resource_settings import check_capabilities
from image_correction.resources import ResourceLifecycleError
from tests.support.pool_member_profiles import set_ram_budget, set_vram_budget, to_cpu

ROOT = Path(__file__).resolve().parents[2]
GIB = 1 << 30
RERANKER = "configs/services/reranker.example.yaml"
RESTORER = "configs/services/diacritics-restorer.example.yaml"
DINO = "configs/services/dino-dev-8gb.example.yaml"
SURYA = "configs/services/ocr-surya-dev-8gb.example.yaml"
PADDLE = "configs/services/ocr-paddle-dev-8gb.example.yaml"
HOST = "configs/hosts/dev-8gb.example.yaml"
POOL_HOST = "configs/hosts/pool-test.yaml"
EMBEDDING = "configs/services/embedding-gemma2.example.yaml"
LEASES = "./.tmp/gpu-leases"
BOARD = 8_546_942_976  # the committed dev-8gb host total (nvidia-smi 8151 MiB)


@dataclass(frozen=True)
class Member:
    kind: str
    relative: str
    vram_budget: int
    ram_budget: int

    def block(self) -> dict[str, Any]:
        """The raw member settings (the dict the member model validates)."""
        data = yaml.safe_load((ROOT / self.relative).read_text(encoding="utf-8"))
        if self.kind == "reranker":
            return copy.deepcopy(data["reranker"]["service"])
        return copy.deepcopy(data["diacritics_restorer"])

    def build(self, block: dict[str, Any]) -> Any:
        if self.kind == "reranker":
            return RerankerProfile.model_validate({"service": block}).service
        return RestorerSettings.model_validate(block)


RERANK = Member("reranker", RERANKER, 3 * GIB, 6 * GIB)
RESTORE = Member("restorer", RESTORER, 2 * GIB, 4 * GIB)
MEMBER_CASES = pytest.mark.parametrize("member", [RERANK, RESTORE], ids=["reranker", "restorer"])


def with_change(member: Member, change: Callable[[dict[str, Any]], None]) -> Any:
    block = member.block()
    change(block)
    return member.build(block)


# ---------------------------------------------------------------- committed values and overrides


@MEMBER_CASES
def test_the_committed_profile_states_every_resource_value(member: Member) -> None:
    settings = member.build(member.block())
    resources = settings.resources
    assert (resources.device, resources.gpu_ids, resources.workers_per_gpu) == ("cuda", (0,), 1)
    assert (resources.share, resources.cap) == ("time_shared", "none")
    assert resources.gpu_vram_budget_bytes == {0: member.vram_budget}
    assert resources.ram_budget_bytes == member.ram_budget
    assert (resources.gpu_reserve_bytes, resources.cpu_threads) == (GIB, 1)
    assert resources.lifecycle.unload == "on_drain"
    assert resources.lifecycle.idle_timeout_seconds is None
    assert resources.lifecycle.release_proof == "allocator_zero_on_drain"
    assert settings.device_ids == ("cuda:0",) and settings.max_ram_bytes == member.ram_budget
    assert settings.vram_budget_bytes("cuda:0") == member.vram_budget
    sharing = settings.gpu_sharing
    assert sharing is not None and sharing.mode == "host_lease"
    assert (sharing.lease_directory, sharing.lease_timeout_seconds) == (LEASES, 60.0)


def test_a_committed_profile_loads_through_its_loader() -> None:
    assert load_reranker_profile(ROOT, Path(RERANKER)).service.device_ids == ("cuda:0",)
    assert load_restorer_profile(ROOT, Path(RESTORER)).device_ids == ("cuda:0",)


@MEMBER_CASES
@pytest.mark.parametrize(
    "key",
    [
        "device",
        "gpu_ids",
        "workers_per_gpu",
        "gpu_vram_budget_bytes",
        "gpu_reserve_bytes",
        "ram_budget_bytes",
        "cpu_threads",
        "share",
        "cap",
        "lifecycle",
    ],
)
def test_a_missing_resource_key_is_refused(member: Member, key: str) -> None:
    def drop(block: dict[str, Any]) -> None:
        del block["resources"][key]

    with pytest.raises(ValueError, match=key):
        with_change(member, drop)


@MEMBER_CASES
@pytest.mark.parametrize("key", ["unload", "idle_timeout_seconds", "release_proof"])
def test_a_missing_lifecycle_key_is_refused(member: Member, key: str) -> None:
    def drop(block: dict[str, Any]) -> None:
        del block["resources"]["lifecycle"][key]

    with pytest.raises(ValueError, match=key):
        with_change(member, drop)


@MEMBER_CASES
@pytest.mark.parametrize("key", ["lease_directory", "lease_timeout_seconds", "host_service_set"])
def test_a_missing_gpu_lease_key_is_refused(member: Member, key: str) -> None:
    def drop(block: dict[str, Any]) -> None:
        del block["gpu_lease"][key]

    with pytest.raises(ValueError, match=key):
        with_change(member, drop)


@MEMBER_CASES
def test_resource_values_are_deployment_choices_with_no_source_ceiling(member: Member) -> None:
    def override(block: dict[str, Any]) -> None:
        resources = block["resources"]
        resources["gpu_vram_budget_bytes"] = {0: 10**13}
        resources["gpu_reserve_bytes"] = 10**12
        resources["ram_budget_bytes"] = 10**15
        resources["cpu_threads"] = 4096
        block["gpu_lease"].update(
            lease_directory="./.tmp/other-leases", lease_timeout_seconds=299.0
        )

    settings = with_change(member, override)
    assert settings.vram_budget_bytes("cuda:0") == 10**13
    assert settings.max_ram_bytes == 10**15
    assert (settings.resources.gpu_reserve_bytes, settings.resources.cpu_threads) == (10**12, 4096)
    assert settings.gpu_sharing is not None
    assert settings.gpu_sharing.lease_directory == "./.tmp/other-leases"
    assert settings.gpu_sharing.lease_timeout_seconds == 299.0


@MEMBER_CASES
def test_another_gpu_is_a_profile_value(member: Member) -> None:
    def move(block: dict[str, Any]) -> None:
        block["resources"]["gpu_ids"] = [3]
        block["resources"]["gpu_vram_budget_bytes"] = {3: 5 * GIB}

    settings = with_change(member, move)
    assert settings.device_ids == ("cuda:3",) and settings.vram_budget_bytes("cuda:3") == 5 * GIB
    with pytest.raises(ValueError, match="no configured VRAM budget"):
        settings.vram_budget_bytes("cuda:0")


# ---------------------------------------------------------------------------------- refusals

REFUSED_RESOURCE_CHANGES: list[tuple[str, dict[str, Any]]] = [
    ("two workers", {"workers_per_gpu": 2}),
    ("zero workers", {"workers_per_gpu": 0}),
    ("two GPUs", {"gpu_ids": [0, 1], "gpu_vram_budget_bytes": {0: GIB, 1: GIB}}),
    ("budget for another GPU", {"gpu_vram_budget_bytes": {1: GIB}}),
    ("zero budget", {"gpu_vram_budget_bytes": {0: 0}}),
    ("negative reserve", {"gpu_reserve_bytes": -1}),
    ("zero RAM", {"ram_budget_bytes": 0}),
    ("zero threads", {"cpu_threads": 0}),
    ("float RAM", {"ram_budget_bytes": 4.5}),
    ("exclusive share", {"share": "exclusive"}),
    ("budgeted share", {"share": "budgeted"}),
    ("allocator fraction cap", {"cap": "allocator_fraction"}),
    ("library budget cap", {"cap": "library_budget"}),
    ("watcher cap", {"cap": "watcher"}),
    ("warm unload", {"lifecycle": {"unload": "warm", "idle_timeout_seconds": 30.0}}),
    ("process exit proof", {"lifecycle": {"release_proof": "process_exit"}}),
    ("per-service allocator proof", {"lifecycle": {"release_proof": "allocator_zero"}}),
    ("unknown device", {"device": "mps"}),
]


@MEMBER_CASES
@pytest.mark.parametrize(
    "changes",
    [change for _, change in REFUSED_RESOURCE_CHANGES],
    ids=[name for name, _ in REFUSED_RESOURCE_CHANGES],
)
def test_a_resource_choice_the_pool_cannot_honour_is_refused(
    member: Member, changes: dict[str, Any]
) -> None:
    def apply(block: dict[str, Any]) -> None:
        resources = block["resources"]
        for key, value in changes.items():
            if key == "lifecycle":
                resources["lifecycle"] = {**resources["lifecycle"], **value}
            else:
                resources[key] = value

    with pytest.raises(ValueError):
        with_change(member, apply)


@MEMBER_CASES
@pytest.mark.parametrize("timeout", [300.0, 301.0, 0.0, float("nan")])
def test_a_lease_timeout_at_or_over_the_load_deadline_is_refused(
    member: Member, timeout: float
) -> None:
    def apply(block: dict[str, Any]) -> None:
        block["gpu_lease"]["lease_timeout_seconds"] = timeout

    with pytest.raises(ValueError):
        with_change(member, apply)


@MEMBER_CASES
def test_a_member_host_service_set_is_refused_with_where_the_value_lives(member: Member) -> None:
    # One member profile serves every pool profile, so the host file is the pool's own
    # ``gpu_sharing.host_service_set``; a member value would be read by nothing.
    def apply(block: dict[str, Any]) -> None:
        block["gpu_lease"]["host_service_set"] = "configs/hosts/dev-8gb.example.yaml"

    with pytest.raises(ValueError, match=r"host_service_set must be null.*gpu_sharing"):
        with_change(member, apply)


@MEMBER_CASES
def test_a_gpu_member_without_a_lease_block_is_refused(member: Member) -> None:
    def apply(block: dict[str, Any]) -> None:
        block["gpu_lease"] = None

    with pytest.raises(ValueError):
        with_change(member, apply)


@MEMBER_CASES
@pytest.mark.parametrize("key", sorted(MEMBER_REMOVED_RESOURCE_KEYS))
def test_a_pre_resources_key_is_refused_by_name(member: Member, key: str) -> None:
    def apply(block: dict[str, Any]) -> None:
        block[key] = 1

    with pytest.raises(ValueError, match=rf"no longer accepts.*{key}"):
        with_change(member, apply)


def test_the_renamed_keys_say_where_they_moved() -> None:
    assert set(MEMBER_REMOVED_RESOURCE_KEYS) == {
        "device_ids",
        "max_ram_bytes",
        "max_vram_bytes_per_worker",
        "gpu_sharing",
    }
    with pytest.raises(ValueError, match=r"max_vram_bytes_per_worker -> resources\.gpu_vram"):
        with_change(RESTORE, lambda block: block.update(max_vram_bytes_per_worker=1))


# --------------------------------------------------------------------------------- CPU form


@MEMBER_CASES
def test_the_cpu_form_takes_no_gpu_values_and_keeps_its_budgets(member: Member) -> None:
    def apply(block: dict[str, Any]) -> None:
        to_cpu(block, ram_budget_bytes=3 * GIB)

    settings = with_change(member, apply)
    assert settings.device_ids == ("cpu",) and settings.gpu_sharing is None
    assert settings.max_ram_bytes == 3 * GIB and settings.vram_budget_bytes("cpu") == 0
    assert settings.resources.lifecycle.release_proof == "allocator_zero_on_drain"


@MEMBER_CASES
def test_a_cpu_block_refuses_a_lease_a_gpu_share_and_an_unsupported_proof(member: Member) -> None:
    def lease(block: dict[str, Any]) -> None:
        to_cpu(block)
        block["gpu_lease"] = member.block()["gpu_lease"]

    def share(block: dict[str, Any]) -> None:
        to_cpu(block)
        block["resources"]["share"] = "time_shared"

    def proof(block: dict[str, Any]) -> None:
        to_cpu(block)
        block["resources"]["lifecycle"]["release_proof"] = "process_exit"

    for change in (lease, share, proof):
        with pytest.raises(ValueError):
            with_change(member, change)


def test_the_member_helpers_follow_the_pool_device_vocabulary() -> None:
    resources = RERANK.build(RERANK.block()).resources
    assert pool_member_device_ids(resources) == ("cuda:0",)
    assert pool_member_vram_budget_bytes(resources, "cuda:0") == 3 * GIB
    assert pool_member_vram_budget_bytes(resources, "cpu") == 0
    for device in ("cuda:1", "cuda:00", "cuda:-1", "cuda", "cuda:0 ", "gpu:0"):
        with pytest.raises(ValueError, match="no configured VRAM budget"):
            pool_member_vram_budget_bytes(resources, device)


def test_the_capability_tables_name_only_what_the_pool_honours() -> None:
    for table in (POOL_MEMBER_CUDA_CAPABILITIES, POOL_MEMBER_CPU_CAPABILITIES):
        assert table.caps == {"none"} and table.unloads == {"on_drain"}
        assert table.release_proofs == {"allocator_zero_on_drain"}
    assert POOL_MEMBER_CUDA_CAPABILITIES.shares == {"time_shared"}
    assert POOL_MEMBER_CPU_CAPABILITIES.shares == {"exclusive"}


# -------------------------------------------------------------------------- host admission


@pytest.fixture
def root(project_root: Path, project_tmp: Path) -> Path:
    owned = project_tmp / "pool-host-root"
    for relative in (HOST, DINO, SURYA, PADDLE, RERANKER, RESTORER):
        target = owned / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((project_root / relative).read_bytes())
    return owned


def edit(root: Path, relative: str, change: Callable[[dict[str, Any]], None]) -> None:
    path = root / relative
    payload = yaml.safe_load(path.read_text(encoding="utf-8"))
    change(payload)
    path.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")


def pool_host(
    root: Path, *, total: int = BOARD, kinds: tuple[str, ...] = ("reranker", "restorer")
) -> str:
    """A host file listing the pool members (and nothing else) on one GPU of ``total`` bytes."""

    profiles = {"reranker": RERANKER, "restorer": RESTORER}
    document = {
        "schema_version": "host-resources/1",
        "lease_directory": LEASES,
        "gpus": [{"id": 0, "vram_total_bytes": total}],
        "members": [
            {"profile": f"./{profiles[kind]}", "kind": kind, "service_id": None} for kind in kinds
        ],
    }
    (root / POOL_HOST).write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")
    return POOL_HOST


def check(root: Path, host: str = POOL_HOST, **changes: str) -> Any:
    arguments = {
        "lease_directory": LEASES,
        "reranker_profile": RERANKER,
        "restorer_profile": RESTORER,
    }
    arguments.update(changes)
    return validate_pool_host_members(root, host, **arguments)


def test_the_pool_member_kinds_are_listed_in_the_host_vocabulary() -> None:
    assert {"reranker", "restorer"} == POOL_MEMBER_KINDS
    assert set(get_args(HostServiceKind)) >= POOL_MEMBER_KINDS


def test_a_pool_only_host_admits_exactly_its_largest_phase_and_refuses_one_byte_less(
    root: Path,
) -> None:
    # Reranker holds the GPU: (3 + 1) GiB, with the restorer's idle CUDA context (1 GiB) beside it.
    pool_host(root, total=5 * GIB)
    claims = check(root)
    assert sorted(claim.member.kind for claim in claims) == ["reranker", "restorer"]
    assert all(claim.gpu_ids == frozenset({0}) for claim in claims)
    pool_host(root, total=5 * GIB - 1)
    with pytest.raises(HostServiceSetError, match="idle members' resident bytes exceed"):
        check(root)


def test_a_host_listing_no_pool_member_declares_no_claim_for_the_pool(root: Path) -> None:
    assert check(root, host=HOST) == ()


def test_the_committed_8gb_set_beside_both_pool_members_is_refused_for_bytes(root: Path) -> None:
    # DINO (6 + 1 GiB) holds the board while the two pool members keep an idle CUDA context
    # each: 9 GiB > 7.96 GiB. The committed host files therefore list no pool member (PM answer
    # 1); a deployment that runs both on one 8 GB board must lower a budget.
    edit(
        root,
        HOST,
        lambda payload: payload["members"].extend(
            {"profile": f"./{relative}", "kind": kind, "service_id": None}
            for kind, relative in (("reranker", RERANKER), ("restorer", RESTORER))
        ),
    )
    with pytest.raises(HostServiceSetError, match=r"dino:.*idle members' resident bytes exceed"):
        check(root, host=HOST)


def test_a_serving_member_of_a_host_set_sees_the_pool_claims(root: Path) -> None:
    # Zero reserves keep the pool members' idle contexts out of the sum, so the five members fit.
    for relative in (RERANKER, RESTORER):
        edit(
            root,
            relative,
            lambda payload: _resources(payload).update(gpu_reserve_bytes=0),
        )
    edit(
        root,
        HOST,
        lambda payload: payload["members"].extend(
            {"profile": f"./{relative}", "kind": kind, "service_id": None}
            for kind, relative in (("reranker", RERANKER), ("restorer", RESTORER))
        ),
    )
    from image_correction.dino_settings import load_dino_service_settings

    claims = validate_host_service_set(load_dino_service_settings(DINO, root), "dino")
    assert sorted(claim.member.kind for claim in claims) == [
        "dino",
        "ocr",
        "ocr",
        "reranker",
        "restorer",
    ]


@pytest.mark.parametrize("relative", [SURYA, PADDLE], ids=["surya", "paddle"])
def test_each_committed_ocr_profile_passes_its_table_and_the_set_beside_the_pool(
    root: Path, relative: str
) -> None:
    # B4 adds no OCR key: the profile already sits on the block (B2). It still has to pass the
    # OCR capability table and the host admission when the pool members share its board.
    for pool_relative in (RERANKER, RESTORER):
        edit(root, pool_relative, lambda payload: _resources(payload).update(gpu_reserve_bytes=0))
    edit(
        root,
        HOST,
        lambda payload: payload["members"].extend(
            {"profile": f"./{member}", "kind": kind, "service_id": None}
            for kind, member in (("reranker", RERANKER), ("restorer", RESTORER))
        ),
    )
    resolved = load_ocr_service_settings(relative, root)
    ocr = resolved.settings.ocr
    assert ocr is not None
    check_capabilities(ocr.resources, OCR_CAPABILITIES)
    claims = validate_host_service_set(resolved, "ocr")
    assert sorted(claim.member.kind for claim in claims) == [
        "dino",
        "ocr",
        "ocr",
        "reranker",
        "restorer",
    ]


def _resources(payload: dict[str, Any]) -> dict[str, Any]:
    block = (
        payload["reranker"]["service"] if "reranker" in payload else payload["diacritics_restorer"]
    )
    resources: dict[str, Any] = block["resources"]
    return resources


@pytest.mark.parametrize("listed", [("reranker",), ("restorer",)])
def test_a_host_listing_one_pool_member_is_refused(root: Path, listed: tuple[str, ...]) -> None:
    pool_host(root, kinds=listed)
    missing = "restorer" if listed == ("reranker",) else "reranker"
    with pytest.raises(HostServiceSetError, match=rf"not exactly this pool's {missing} profile"):
        check(root)


def test_a_host_naming_another_member_profile_is_refused(root: Path) -> None:
    pool_host(root)
    with pytest.raises(HostServiceSetError, match="not exactly this pool's restorer profile"):
        check(root, restorer_profile="configs/services/other-restorer.yaml")


def test_a_host_listing_a_pool_member_kind_twice_is_refused(root: Path) -> None:
    pool_host(root)
    second = "configs/services/restorer-second.yaml"
    shutil.copyfile(root / RESTORER, root / second)
    edit(
        root,
        POOL_HOST,
        lambda payload: payload["members"].append(
            {"profile": f"./{second}", "kind": "restorer", "service_id": None}
        ),
    )
    with pytest.raises(HostServiceSetError, match="not exactly this pool's restorer profile"):
        check(root)


def test_a_pool_lease_directory_other_than_the_hosts_is_refused(root: Path) -> None:
    pool_host(root)
    with pytest.raises(HostServiceSetError, match="pool lease directory differs"):
        check(root, lease_directory="./.tmp/elsewhere")


def test_a_member_lease_directory_other_than_the_hosts_is_refused(root: Path) -> None:
    pool_host(root)
    edit(
        root,
        RESTORER,
        lambda payload: payload["diacritics_restorer"]["gpu_lease"].update(
            lease_directory="./.tmp/elsewhere"
        ),
    )
    with pytest.raises(HostServiceSetError, match="another lease directory"):
        check(root)


def test_a_member_on_a_gpu_the_host_does_not_declare_is_refused(root: Path) -> None:
    pool_host(root)

    def move(payload: dict[str, Any]) -> None:
        resources = payload["reranker"]["service"]["resources"]
        resources.update(gpu_ids=[1], gpu_vram_budget_bytes={1: 3 * GIB})

    edit(root, RERANKER, move)
    with pytest.raises(HostServiceSetError, match="GPU 1 is not declared"):
        check(root)


def test_a_member_profile_the_pool_would_refuse_fails_the_set(root: Path) -> None:
    pool_host(root)
    edit(
        root,
        RERANKER,
        lambda payload: payload["reranker"]["service"]["resources"].update(share="budgeted"),
    )
    with pytest.raises(HostServiceSetError, match="member profile is invalid"):
        check(root)


def test_a_cpu_pool_member_listed_by_the_host_is_refused(root: Path) -> None:
    pool_host(root)

    def cpu(payload: dict[str, Any]) -> None:
        to_cpu(payload["diacritics_restorer"])

    edit(root, RESTORER, cpu)
    with pytest.raises(HostServiceSetError, match="uses no shared GPU"):
        check(root)


def test_the_pool_members_claim_their_budget_plus_reserve_with_an_idle_context() -> None:
    for member in (RERANK, RESTORE):
        resources = member.build(member.block()).resources
        claim = claim_from_resources(member.kind, resources)
        assert claim is not None and claim.share == "time_shared"
        assert claim.need_bytes(0) == member.vram_budget + GIB
        assert claim.idle_bytes(0) == GIB  # the CUDA context of the pool process
    for member in (RERANK, RESTORE):
        block = member.block()
        to_cpu(block)
        assert claim_from_resources(member.kind, member.build(block).resources) is None


def test_the_committed_host_files_list_no_pool_member(project_root: Path) -> None:
    for relative in ("configs/hosts/dev-8gb.example.yaml", "configs/hosts/gpu-host.example.yaml"):
        host = load_host_service_set(project_root, relative)
        assert not {member.kind for member in host.members} & POOL_MEMBER_KINDS


def test_a_budget_edit_moves_the_admission_boundary(root: Path) -> None:
    # The admission reads the profile, not a source constant: a smaller restorer budget lowers
    # the total the pool-only host needs (reranker 4 GiB + restorer idle 1 GiB is unchanged),
    # a larger reranker budget raises it.
    pool_host(root, total=5 * GIB)
    check(root)
    edit(
        root,
        RERANKER,
        lambda payload: set_vram_budget(payload["reranker"]["service"], 3 * GIB + 1),
    )
    with pytest.raises(HostServiceSetError, match="exceed"):
        check(root)


def test_the_ram_budget_is_not_a_host_vram_input(root: Path) -> None:
    pool_host(root, total=5 * GIB)
    edit(
        root,
        RESTORER,
        lambda payload: set_ram_budget(payload["diacritics_restorer"], 10**15),
    )
    check(root)


# ------------------------------------------------------------------------ the pool's proof


@pytest.fixture
def paths(project_tmp: Path) -> ProjectPaths:
    code = project_tmp / "code"
    for relative in (HOST, "configs/hosts/gpu-host.example.yaml", RESTORER, RERANKER, EMBEDDING):
        target = code / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / relative, target)
    return ProjectPaths(code)


def pool_block(*, cpu: bool = False) -> dict[str, Any]:
    data = yaml.safe_load(
        (ROOT / "configs/services/concept-models.dev-8gb.example.yaml").read_text(encoding="utf-8")
    )
    block: dict[str, Any] = copy.deepcopy(data["concept_model_pool"])
    if cpu:
        block.update(device_id="cpu", gpu_sharing=None)
        for member in block["members"].values():
            member["footprint"]["vram_bytes"] = None
    else:
        block["gpu_sharing"]["lease_timeout_seconds"] = 0.2
    return block


class Backend:
    """Labelled double: a member backend that records its close."""

    def __init__(self, name: str, log: list[str]) -> None:
        self.name, self.log = name, log

    async def aclose(self) -> None:
        self.log.append(f"close:{self.name}")


def loaders(log: list[str]) -> dict[str, Any]:
    def loader(name: str) -> Any:
        async def load() -> Backend:
            log.append(f"load:{name}")
            return Backend(name, log)

        return load

    return {name: loader(name) for name in ("reranker", "restorer")}


class Probe:
    """Labelled double of the CUDA allocator reading: answers from a script, logs each call."""

    def __init__(self, log: list[str], *answers: Any) -> None:
        self.log, self.answers, self.calls = log, list(answers), 0

    def __call__(self, index: int) -> Any:
        self.calls += 1
        self.log.append(f"probe:{index}")
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, Exception):
            raise answer
        return answer


def run_pool(
    settings: ConceptModelPoolSettings,
    paths: ProjectPaths | None,
    log: list[str],
    probe: Callable[[int], Any] | None,
    scenario: Callable[[ConceptModelPool], Any],
) -> None:
    async def main() -> None:
        async with aclosing(
            ConceptModelPool(settings, paths, loaders(log), allocator_probe=probe)
        ) as pool:
            await scenario(pool)

    asyncio.run(main())


def test_a_zero_allocator_after_the_last_close_releases_the_lease(paths: ProjectPaths) -> None:
    settings = ConceptModelPoolSettings.model_validate(pool_block())
    peer = gpu_lease_manager_from_settings(paths, settings.gpu_sharing, label="peer")
    assert peer is not None
    log: list[str] = []
    probe = Probe(log, 0)

    async def scenario(pool: ConceptModelPool) -> None:
        async with pool.use("reranker"):
            with pytest.raises(GpuLeaseTimeoutError):
                peer.acquire((0,)).release()
        peer.acquire((0,)).release()
        await pool.aclose()

    run_pool(settings, paths, log, probe, scenario)
    assert log == ["load:reranker", "close:reranker", "probe:0"]


@pytest.mark.parametrize(
    "answer", [1, 4096, None, True, False, 0.0, "0", -1], ids=lambda value: repr(value)
)
def test_an_allocator_that_is_not_an_integer_zero_keeps_the_lease(
    paths: ProjectPaths, answer: Any
) -> None:
    settings = ConceptModelPoolSettings.model_validate(pool_block())
    peer = gpu_lease_manager_from_settings(paths, settings.gpu_sharing, label="peer")
    assert peer is not None
    log: list[str] = []
    probe = Probe(log, answer, 0)

    async def scenario(pool: ConceptModelPool) -> None:
        with pytest.raises(ConceptModelPoolError, match="did not return to zero"):
            async with pool.use("reranker"):
                pass
        # The closed backend is forgotten but the GPU is not proven free: the peer still waits.
        with pytest.raises(GpuLeaseTimeoutError):
            peer.acquire((0,)).release()
        # The retry repeats the proof; only a zero reading frees the GPU.
        await pool.aclose()
        peer.acquire((0,)).release()

    run_pool(settings, paths, log, probe, scenario)
    assert probe.calls == 2 and log.count("close:reranker") == 1


def test_a_probe_error_keeps_the_lease_like_a_failed_close(paths: ProjectPaths) -> None:
    settings = ConceptModelPoolSettings.model_validate(pool_block())
    peer = gpu_lease_manager_from_settings(paths, settings.gpu_sharing, label="peer")
    assert peer is not None
    log: list[str] = []
    probe = Probe(log, RuntimeError("driver error"), 0)

    async def scenario(pool: ConceptModelPool) -> None:
        with pytest.raises(RuntimeError, match="driver error"):
            async with pool.use("reranker"):
                pass
        with pytest.raises(GpuLeaseTimeoutError):
            peer.acquire((0,)).release()
        await pool.aclose()
        peer.acquire((0,)).release()

    run_pool(settings, paths, log, probe, scenario)
    assert probe.calls == 2


def test_a_pool_without_a_probe_claims_no_proof(paths: ProjectPaths) -> None:
    settings = ConceptModelPoolSettings.model_validate(pool_block())
    peer = gpu_lease_manager_from_settings(paths, settings.gpu_sharing, label="peer")
    assert peer is not None
    log: list[str] = []

    async def scenario(pool: ConceptModelPool) -> None:
        async with pool.use("restorer"):
            pass
        peer.acquire((0,)).release()

    run_pool(settings, paths, log, None, scenario)
    assert log == ["load:restorer", "close:restorer"]


def test_a_cpu_pool_has_no_device_to_probe() -> None:
    settings = ConceptModelPoolSettings.model_validate(pool_block(cpu=True))
    log: list[str] = []
    probe = Probe(log, 7)

    async def scenario(pool: ConceptModelPool) -> None:
        async with pool.use("reranker"):
            pass
        await pool.aclose()

    run_pool(settings, None, log, probe, scenario)
    assert probe.calls == 0 and log == ["load:reranker", "close:reranker"]


class SharedLeases:
    """Labelled double of a warm pool's host-lease view: no peers, no contention."""

    def __init__(self, log: list[str]) -> None:
        self.log = log

    def acquire(self, *, deadline: float | None = None) -> Any:
        self.log.append("lease:acquire")
        return SimpleNamespace(release=lambda: self.log.append("lease:release"))

    async def acquire_async(self) -> Any:
        return self.acquire()

    def peers_ready(self) -> bool:
        return True

    def contended(self) -> bool:
        return False

    def settle(self) -> None:
        return None


def test_the_proof_waits_for_the_last_loaded_member(paths: ProjectPaths) -> None:
    # A warm pool keeps both members loaded: stopping the first leaves its peer's model on the
    # GPU, so the allocator cannot read zero and no probe runs; the probe follows the last close.
    block = pool_block_h200()
    settings = ConceptModelPoolSettings.model_validate(block)
    log: list[str] = []
    probe = Probe(log, 0)

    async def main() -> None:
        pool = ConceptModelPool(
            settings, paths, loaders(log), shared_leases=SharedLeases(log), allocator_probe=probe
        )
        async with pool.use("reranker"):
            pass
        async with pool.use("restorer"):
            pass
        assert log == ["lease:acquire", "load:reranker", "load:restorer"]
        await pool.aclose()

    asyncio.run(main())
    closes = [index for index, entry in enumerate(log) if entry.startswith("close:")]
    assert len(closes) == 2 and probe.calls == 1
    assert log.index("probe:0") > closes[-1] and log.index("lease:release") > log.index("probe:0")


def test_no_proof_runs_while_a_peer_is_loading(paths: ProjectPaths) -> None:
    # The restorer is idle-stopped while the reranker's load is in flight: the backend table is
    # empty at that moment, but the load is reserved and will put a model on the GPU, so the
    # allocator is not expected at zero. Nothing is probed until the last model has closed.
    block = pool_block_h200()
    block["idle_grace_seconds"] = 0.2
    settings = ConceptModelPoolSettings.model_validate(block)
    log: list[str] = []
    probe = Probe(log, 0)

    async def main() -> None:
        gate = asyncio.Event()
        members = loaders(log)

        async def slow_reranker() -> Backend:
            log.append("loading:reranker")
            await gate.wait()
            log.append("load:reranker")
            return Backend("reranker", log)

        members["reranker"] = slow_reranker
        pool = ConceptModelPool(
            settings, paths, members, shared_leases=SharedLeases(log), allocator_probe=probe
        )
        async with pool.use("restorer"):
            pass

        async def use_reranker() -> None:
            async with pool.use("reranker"):
                pass

        loading = asyncio.create_task(use_reranker())
        await asyncio.sleep(0.8)  # the restorer's idle timeout (0.2 s) elapses mid-load
        assert "close:restorer" in log and "loading:reranker" in log
        assert "probe:0" not in log and "lease:release" not in log
        gate.set()
        await loading
        await pool.aclose()

    asyncio.run(main())
    assert log[-3:] == ["close:reranker", "probe:0", "lease:release"] and probe.calls == 1


def pool_block_h200() -> dict[str, Any]:
    data = yaml.safe_load(
        (ROOT / "configs/services/concept-models.h200.example.yaml").read_text(encoding="utf-8")
    )
    block: dict[str, Any] = copy.deepcopy(data["concept_model_pool"])
    block["idle_grace_seconds"] = 900.0
    block["warm_pool"]["contention_poll_seconds"] = 0.05
    return block


def test_the_pool_refuses_a_host_set_whose_bytes_do_not_fit(paths: ProjectPaths) -> None:
    code = paths.root
    settings_block = pool_block()
    pool_host(code, total=5 * GIB - 1)
    settings_block["gpu_sharing"]["host_service_set"] = POOL_HOST
    settings = ConceptModelPoolSettings.model_validate(settings_block)
    with pytest.raises(ConceptModelPoolError, match="the pool's host set is refused"):
        ConceptModelPool(settings, paths, {})
    pool_host(code, total=5 * GIB)
    asyncio.run(ConceptModelPool(settings, paths, {}).aclose())


def test_the_pool_members_constant_matches_the_host_vocabulary() -> None:
    assert set(MEMBERS) >= POOL_MEMBER_KINDS


# ------------------------------------------------- the proof on a failed load (B4 fix round 1)


def failing_loaders(log: list[str], error: BaseException) -> dict[str, Any]:
    """Labelled double: the reranker's load puts bytes on the GPU, then fails with ``error``."""

    members = loaders(log)

    async def load() -> Backend:
        log.append("loading:reranker")
        raise error

    members["reranker"] = load
    return members


UNPROVEN = [123456, None, False, True, -1, "0"]


@pytest.mark.parametrize("answer", UNPROVEN, ids=lambda value: repr(value))
@pytest.mark.parametrize("error", [RuntimeError("load"), TimeoutError()], ids=["error", "timeout"])
def test_a_failed_on_demand_load_keeps_the_lease_until_the_allocator_reads_zero(
    paths: ProjectPaths, answer: Any, error: BaseException
) -> None:
    settings = ConceptModelPoolSettings.model_validate(pool_block())
    peer = gpu_lease_manager_from_settings(paths, settings.gpu_sharing, label="peer")
    assert peer is not None
    log: list[str] = []
    probe = Probe(log, answer, 0)

    async def main() -> None:
        async with aclosing(
            ConceptModelPool(settings, paths, failing_loaders(log, error), allocator_probe=probe)
        ) as pool:
            with pytest.raises(ResourceLifecycleError):
                async with pool.use("reranker"):
                    pass
            # The load died holding bytes the allocator still counts: no peer may take the GPU.
            with pytest.raises(GpuLeaseTimeoutError):
                peer.acquire((0,)).release()
        peer.acquire((0,)).release()

    asyncio.run(main())
    assert probe.calls == 2


def test_a_failed_on_demand_load_that_left_nothing_releases_the_lease(
    paths: ProjectPaths,
) -> None:
    settings = ConceptModelPoolSettings.model_validate(pool_block())
    peer = gpu_lease_manager_from_settings(paths, settings.gpu_sharing, label="peer")
    assert peer is not None
    log: list[str] = []
    probe = Probe(log, 0)

    async def main() -> None:
        async with aclosing(
            ConceptModelPool(
                settings, paths, failing_loaders(log, RuntimeError("load")), allocator_probe=probe
            )
        ) as pool:
            with pytest.raises(RuntimeError, match="load"):
                async with pool.use("reranker"):
                    pass
            peer.acquire((0,)).release()

    asyncio.run(main())
    assert probe.calls == 1


def test_a_lease_that_was_never_taken_is_not_probed_or_blamed(paths: ProjectPaths) -> None:
    # A peer holds the GPU, so this pool's lease wait times out before any model loads: the
    # failure is the busy GPU, not an allocator that was never touched.
    settings = ConceptModelPoolSettings.model_validate(pool_block())
    peer = gpu_lease_manager_from_settings(paths, settings.gpu_sharing, label="peer")
    assert peer is not None
    log: list[str] = []
    probe = Probe(log, 7)

    async def main() -> None:
        async with aclosing(
            ConceptModelPool(settings, paths, loaders(log), allocator_probe=probe)
        ) as pool:
            held = peer.acquire((0,))
            try:
                with pytest.raises(GpuLeaseTimeoutError):
                    async with pool.use("reranker"):
                        pass
            finally:
                held.release()

    asyncio.run(main())
    assert probe.calls == 0 and "load:reranker" not in log


def test_a_cancelled_on_demand_load_keeps_the_lease_while_bytes_remain(
    paths: ProjectPaths,
) -> None:
    settings = ConceptModelPoolSettings.model_validate(pool_block())
    peer = gpu_lease_manager_from_settings(paths, settings.gpu_sharing, label="peer")
    assert peer is not None
    log: list[str] = []
    probe = Probe(log, 4096, 0)

    async def main() -> None:
        members = loaders(log)
        started = asyncio.Event()

        async def hang() -> Backend:
            log.append("loading:reranker")
            started.set()
            await asyncio.Event().wait()
            raise AssertionError("unreachable")

        members["reranker"] = hang
        async with aclosing(
            ConceptModelPool(settings, paths, members, allocator_probe=probe)
        ) as pool:

            async def use() -> None:
                async with pool.use("reranker"):
                    pass

            task = asyncio.create_task(use())
            await started.wait()
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            with pytest.raises(GpuLeaseTimeoutError):
                peer.acquire((0,)).release()
        peer.acquire((0,)).release()

    asyncio.run(main())
    assert probe.calls == 2


@pytest.mark.parametrize("answer", UNPROVEN, ids=lambda value: repr(value))
def test_a_failed_warm_load_keeps_the_host_lease_until_the_allocator_reads_zero(
    paths: ProjectPaths, answer: Any
) -> None:
    # The failed member's own reservation lasts until its load task ends, so the proof must not
    # treat it as a load in flight: the bytes it left behind are what the proof is about.
    settings = ConceptModelPoolSettings.model_validate(pool_block_h200())
    log: list[str] = []
    probe = Probe(log, answer, 0)

    async def main() -> None:
        pool = ConceptModelPool(
            settings,
            paths,
            failing_loaders(log, RuntimeError("load")),
            shared_leases=SharedLeases(log),
            allocator_probe=probe,
        )
        with pytest.raises(ConceptModelPoolError, match="failed to load"):
            async with pool.use("reranker"):
                pass
        assert "lease:release" not in log
        await pool.aclose()

    asyncio.run(main())
    assert probe.calls == 2
    assert log.index("lease:release") > max(i for i, e in enumerate(log) if e == "probe:0")


@settings(
    max_examples=40,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(
    answer=st.one_of(
        st.integers(),
        st.booleans(),
        st.none(),
        st.floats(),
        st.text(max_size=3),
        st.builds(RuntimeError, st.text(max_size=3)),
    )
)
def test_property_the_host_lease_goes_back_only_on_an_integer_zero_after_a_failed_load(
    paths: ProjectPaths, answer: Any
) -> None:
    # Invariant: whatever the probe answers (or raises), the shared host lease is released after a
    # failed warm load if and only if the reading is the integer zero.
    settings_ = ConceptModelPoolSettings.model_validate(pool_block_h200())
    log: list[str] = []
    probe = Probe(log, answer)

    async def main() -> None:
        pool = ConceptModelPool(
            settings_,
            paths,
            failing_loaders(log, RuntimeError("load")),
            shared_leases=SharedLeases(log),
            allocator_probe=probe,
        )
        with pytest.raises(ConceptModelPoolError, match="failed to load"):
            async with pool.use("reranker"):
                pass
        released = "lease:release" in log
        assert released == (type(answer) is int and answer == 0)
        probe.answers = [0]
        await pool.aclose()

    asyncio.run(main())
    assert log[-1] == "lease:release"


def test_a_failed_warm_load_that_left_nothing_releases_the_host_lease(
    paths: ProjectPaths,
) -> None:
    settings = ConceptModelPoolSettings.model_validate(pool_block_h200())
    log: list[str] = []
    probe = Probe(log, 0)

    async def main() -> None:
        pool = ConceptModelPool(
            settings,
            paths,
            failing_loaders(log, RuntimeError("load")),
            shared_leases=SharedLeases(log),
            allocator_probe=probe,
        )
        with pytest.raises(ConceptModelPoolError, match="failed to load"):
            async with pool.use("reranker"):
                pass
        await pool.aclose()

    asyncio.run(main())
    assert probe.calls == 1 and log.index("probe:0") < log.index("lease:release")


def test_a_failed_warm_load_beside_a_peer_that_is_loading_is_not_probed(
    paths: ProjectPaths,
) -> None:
    # The restorer's reservation is another member's load in flight: its bytes are expected, so
    # the failed reranker neither probes nor releases (the restorer's own stop proves later).
    settings = ConceptModelPoolSettings.model_validate(pool_block_h200())
    log: list[str] = []
    probe = Probe(log, 4096)

    async def main() -> None:
        gate = asyncio.Event()
        members = failing_loaders(log, RuntimeError("load"))

        async def slow_restorer() -> Backend:
            await gate.wait()
            return Backend("restorer", log)

        members["restorer"] = slow_restorer
        pool = ConceptModelPool(
            settings, paths, members, shared_leases=SharedLeases(log), allocator_probe=probe
        )

        async def use_restorer() -> None:
            async with pool.use("restorer"):
                pass

        loading = asyncio.create_task(use_restorer())
        await asyncio.sleep(0.2)
        with pytest.raises(ConceptModelPoolError, match="failed to load"):
            async with pool.use("reranker"):
                pass
        assert probe.calls == 0 and "lease:release" not in log
        gate.set()
        await loading
        probe.answers = [0]
        await pool.aclose()

    asyncio.run(main())


def test_a_member_stranded_by_an_unproven_release_blocks_its_peer_by_name(
    paths: ProjectPaths,
) -> None:
    # On demand a stranded member keeps the GPU lease, so the peer would wait out the whole
    # lease timeout. It is refused at once, by name; the stranded member is reaped by its own
    # next use (or the pool's close), which repeats the proof.
    settings = ConceptModelPoolSettings.model_validate(pool_block())
    log: list[str] = []
    probe = Probe(log, 7, 0)

    async def main() -> None:
        async with aclosing(
            ConceptModelPool(settings, paths, loaders(log), allocator_probe=probe)
        ) as pool:
            with pytest.raises(ConceptModelPoolError, match="did not return to zero"):
                async with pool.use("restorer"):
                    pass
            with pytest.raises(ConceptModelPoolError, match=r"'restorer'.*keeps its GPU lease"):
                async with pool.use("reranker"):
                    pass
            assert "load:reranker" not in log
            async with pool.use("restorer"):
                pass
            async with pool.use("reranker"):
                pass

    asyncio.run(main())
    assert log.count("load:reranker") == 1 and log.count("load:restorer") == 2


# ------------------------------------------------- pool members are not lease peers (F1)


def test_pool_members_listed_by_a_host_are_not_lease_peers(paths: ProjectPaths) -> None:
    pool_host(paths.root)
    sharing = SimpleNamespace(host_service_set=POOL_HOST)
    # No process serves the reranker or the restorer: the pool is the one lease participant.
    own = peer_lease_protocols(paths.root, sharing, own_label=CONCEPT_POOL_LEASE_LABEL)
    assert own is not None and own.participants == ()
    # Another service on that host sees the pool, under the label the pool publishes.
    peer = peer_lease_protocols(paths.root, sharing, own_label="sam3")
    assert peer is not None and peer.participants == (CONCEPT_POOL_LEASE_LABEL,)
    assert peer.legacy_labels == (CONCEPT_POOL_LEASE_LABEL,)


def test_a_warm_pool_stays_warm_on_a_host_that_lists_its_members(paths: ProjectPaths) -> None:
    pool_host(paths.root, total=141 * GIB)
    block = pool_block_h200()
    block["gpu_sharing"]["host_service_set"] = POOL_HOST
    settings = ConceptModelPoolSettings.model_validate(block)
    log: list[str] = []

    async def main() -> str:
        pool = ConceptModelPool(settings, paths, loaders(log))
        try:
            async with pool.use("reranker"):
                pass
            return (await pool.snapshot())["reranker"]
        finally:
            await pool.aclose()

    assert asyncio.run(main()) == "running"


# ------------------------------------------------------------------- the allocator reading


def fake_torch(monkeypatch: pytest.MonkeyPatch, **cuda: Any) -> None:
    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(cuda=SimpleNamespace(**cuda)))


def test_the_allocator_reading_is_the_tensor_bytes_of_the_device(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[int] = []

    def allocated(index: int) -> int:
        calls.append(index)
        return 123

    fake_torch(
        monkeypatch, is_available=lambda: True, device_count=lambda: 2, memory_allocated=allocated
    )
    assert cuda_allocated_bytes(1) == 123 and calls == [1]


@pytest.mark.parametrize(
    ("available", "count", "allocated"),
    [(False, 2, 0), (True, 1, 0), (True, 2, True), (True, 2, 0.0)],
    ids=["no-cuda", "no-such-device", "bool", "float"],
)
def test_the_allocator_reading_proves_nothing_when_it_is_unknown(
    monkeypatch: pytest.MonkeyPatch, available: bool, count: int, allocated: Any
) -> None:
    fake_torch(
        monkeypatch,
        is_available=lambda: available,
        device_count=lambda: count,
        memory_allocated=lambda index: allocated,
    )
    assert cuda_allocated_bytes(1) is None


def test_the_allocator_reading_is_none_without_torch_or_on_a_driver_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(sys.modules, "torch", None)  # an import of torch now raises ImportError
    assert cuda_allocated_bytes(0) is None

    def broken(index: int) -> int:
        raise RuntimeError("driver")

    fake_torch(
        monkeypatch, is_available=lambda: True, device_count=lambda: 1, memory_allocated=broken
    )
    assert cuda_allocated_bytes(0) is None
