"""Resource block, host profile and static admission (B0; decisions 364, 366, 315)."""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.resource_admission import (
    AdmissionError,
    GpuBudgetClaim,
    HostResourceProfile,
    admit_free,
    admit_static,
    allocator_fraction,
    budgeted_capacity,
    check_warm_binding,
    claim_from_resources,
)
from image_correction.resource_settings import (
    ResourceCapabilities,
    ResourceSettings,
    check_capabilities,
)

GIB = 1 << 30
SRC = Path(__file__).resolve().parents[2] / "src" / "image_correction"
NEW_MODULES = (
    "resource_settings.py",
    "resource_admission.py",
    "service_signals.py",
    "service_dispatch.py",
)


def _lifecycle(unload: str, idle: float | None, proof: str) -> dict[str, Any]:
    return {"unload": unload, "idle_timeout_seconds": idle, "release_proof": proof}


def _resources(**overrides: Any) -> dict[str, Any]:
    value: dict[str, Any] = {
        "device": "cuda",
        "gpu_ids": [0],
        "workers_per_gpu": 1,
        "gpu_vram_budget_bytes": {0: 6 * GIB},
        "gpu_reserve_bytes": GIB,
        "ram_budget_bytes": 8 * GIB,
        "cpu_threads": 4,
        "share": "time_shared",
        "cap": "allocator_fraction",
        "lifecycle": _lifecycle("on_drain", None, "allocator_zero"),
    }
    value.update(overrides)
    return value


def _host(**overrides: Any) -> dict[str, Any]:
    value: dict[str, Any] = {
        "schema_version": "host-resources/1",
        "lease_directory": ".tmp/gpu-leases",
        "gpus": [{"id": 0, "vram_total_bytes": 8 * GIB}],
        "members": [{"profile": "configs/sam3.yaml", "kind": "sam3", "service_id": None}],
    }
    value.update(overrides)
    return value


def _claim(
    member: str,
    share: str,
    budgets: dict[int, int],
    reserve: int = 0,
    workers: int = 1,
    idle: str = "none",
) -> GpuBudgetClaim:
    return GpuBudgetClaim(member, share, budgets, reserve, workers, idle)  # type: ignore[arg-type]


# --- resource block shape (classes 22, 24, 26) -------------------------------------------


@pytest.mark.parametrize("bad", [6.0, "6GB", "6442450944", True, 0, -1])
def test_resource_settings_refuses_float_string_bool_and_nonpositive_budgets(bad: Any) -> None:
    with pytest.raises(ValidationError):
        ResourceSettings.model_validate(_resources(gpu_vram_budget_bytes={0: bad}))


@pytest.mark.parametrize("field", ["gpu_reserve_bytes", "ram_budget_bytes", "cpu_threads"])
def test_resource_settings_refuses_float_byte_and_count_values(field: str) -> None:
    with pytest.raises(ValidationError):
        ResourceSettings.model_validate(_resources(**{field: 1.0}))


@pytest.mark.parametrize("missing", sorted(_resources()))
def test_resource_settings_refuses_each_missing_key(missing: str) -> None:
    payload = _resources()
    del payload[missing]
    with pytest.raises(ValidationError):
        ResourceSettings.model_validate(payload)


@pytest.mark.parametrize("missing", ["unload", "idle_timeout_seconds", "release_proof"])
def test_resource_lifecycle_refuses_each_missing_key(missing: str) -> None:
    payload = _resources()
    del payload["lifecycle"][missing]
    with pytest.raises(ValidationError):
        ResourceSettings.model_validate(payload)


def test_resource_settings_admits_h200_budget_above_64gb() -> None:
    # Finding 9: weellm_vram_budget_gb le=64 refused this; the block has no ceiling.
    total = 150_754_820_096  # H200-class board total (illustrative, not a measurement)
    resources = ResourceSettings.model_validate(
        _resources(gpu_vram_budget_bytes={0: 120 * GIB}, share="exclusive")
    )
    claim = claim_from_resources("flux2", resources)
    assert claim is not None
    report = admit_static({0: total}, [claim])
    assert report[0].exclusive_member == "flux2"


def test_no_numeric_ceiling_in_new_resource_and_signal_modules() -> None:
    # Decision 315: no le=/lt= or length cap on any field of the new modules.
    for name in NEW_MODULES:
        tree = ast.parse((SRC / name).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "Field":
                capped = {kw.arg for kw in node.keywords} & {"le", "lt", "max_length"}
                assert not capped, f"{name}:{node.lineno} caps a field with {capped}"


def test_heavy_model_capabilities_refuse_non_exclusive_share() -> None:
    heavy = ResourceCapabilities(
        caps=frozenset({"library_budget"}),
        shares=frozenset({"exclusive"}),
        unloads=frozenset({"on_drain"}),
        release_proofs=frozenset({"process_exit"}),
    )
    resources = ResourceSettings.model_validate(
        _resources(cap="library_budget", lifecycle=_lifecycle("on_drain", None, "process_exit"))
    )
    with pytest.raises(ValueError, match="share=time_shared"):
        check_capabilities(resources, heavy)
    exclusive = resources.model_copy(update={"share": "exclusive"})
    check_capabilities(exclusive, heavy)


# --- host profile -------------------------------------------------------------------------


def test_host_profile_accepts_override_values() -> None:
    host = HostResourceProfile.model_validate(
        _host(
            lease_directory="./.tmp/other-leases",  # the "./" form the service blocks use
            gpus=[
                {"id": 0, "vram_total_bytes": 8 * GIB},
                {"id": 3, "vram_total_bytes": 48 * GIB},
                {"id": 99, "vram_total_bytes": 141_000_000_000},
            ],
            members=[
                {"profile": "configs/editor.yaml", "kind": "editor", "service_id": "sdxl"},
                {"profile": "configs/dino.yaml", "kind": "dino", "service_id": None},
                {"profile": "configs/ocr.yaml", "kind": "ocr", "service_id": None},
                {"profile": "configs/reranker.yaml", "kind": "reranker", "service_id": None},
            ],
        )
    )
    assert host.vram_totals() == {0: 8 * GIB, 3: 48 * GIB, 99: 141_000_000_000}
    # B2: no source member cap; the loader's byte bound bounds the document.
    many = [
        {"profile": f"configs/s{index}.yaml", "kind": "sam3", "service_id": None}
        for index in range(40)
    ]
    assert len(HostResourceProfile.model_validate(_host(members=many)).members) == 40


@pytest.mark.parametrize(
    "overrides",
    [
        {"schema_version": "host-resources/0"},
        {"lease_directory": "/abs/leases"},
        {"lease_directory": "C:/leases"},
        {"lease_directory": ".tmp"},
        {"lease_directory": ".tmp/../x"},
        {"lease_directory": "runs/leases"},
        # B2: the lease timeout is each service's gpu_lease value, not a host key.
        {"lease_timeout_seconds": 30.0},
        {"schema_version": "0.1"},
        {"gpus": []},
        {"members": []},
        {"gpus": [{"id": 100, "vram_total_bytes": GIB}]},
        {"gpus": [{"id": 0, "vram_total_bytes": 0}]},
        {"gpus": [{"id": 0}]},
        {"gpus": [{"id": 1, "vram_total_bytes": GIB}, {"id": 0, "vram_total_bytes": GIB}]},
        {"gpus": [{"id": 0, "vram_total_bytes": GIB}, {"id": 0, "vram_total_bytes": GIB}]},
        {"gpus": [{"id": 0, "vram_total_bytes": 8.0 * GIB}]},
        {"gpus": [{"id": -1, "vram_total_bytes": GIB}]},
        {"members": [{"profile": "configs/e.yaml", "kind": "editor", "service_id": None}]},
        {"members": [{"profile": "configs/s.yaml", "kind": "sam3", "service_id": "x"}]},
        {"members": [{"profile": "../s.yaml", "kind": "sam3", "service_id": None}]},
        {"members": [{"profile": "configs/s.yaml", "kind": "knowledge", "service_id": None}]},
        {
            "members": [
                {"profile": "configs/s.yaml", "kind": "sam3", "service_id": None},
                {"profile": "configs\\s.yaml", "kind": "sam3", "service_id": None},
            ]
        },
        {"extra": 1},
    ],
)
def test_host_profile_refusals(overrides: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        HostResourceProfile.model_validate(_host(**overrides))


@pytest.mark.parametrize("missing", sorted(_host()))
def test_host_profile_refuses_each_missing_key(missing: str) -> None:
    payload = _host()
    del payload[missing]
    with pytest.raises(ValidationError):
        HostResourceProfile.model_validate(payload)


# --- static admission (class 21; Q3, Q4) -------------------------------------------------


def test_host_service_set_refuses_aggregate_budget_exceeding_gpu_total() -> None:
    claims = [
        _claim("embedding", "budgeted", {0: 8 * GIB}),
        _claim("dino", "budgeted", {0: 6 * GIB}),
        _claim("sam3", "budgeted", {0: 4 * GIB}),
    ]
    with pytest.raises(AdmissionError, match="budgeted members exceed"):
        admit_static({0: 16 * GIB}, claims)
    assert admit_static({0: 18 * GIB}, claims)[0].budgeted_sum_bytes == 18 * GIB


def test_reserve_counts_per_member_not_max() -> None:
    # Q3: each process has its own CUDA context; sum(budget + reserve) per member.
    claims = [
        _claim("a", "budgeted", {0: 7 * GIB}, reserve=GIB),
        _claim("b", "budgeted", {0: 7 * GIB}, reserve=GIB),
    ]
    with pytest.raises(AdmissionError):
        admit_static({0: 15 * GIB}, claims)  # sum(budget) + max(reserve) = 15 would admit
    assert admit_static({0: 16 * GIB}, claims)[0].budgeted_sum_bytes == 16 * GIB


def test_budget_and_reserve_count_once_per_worker_process() -> None:
    # Review F2: each worker process sets allocator fraction budget/total, so two workers of
    # 5 GiB plus a 1 GiB reserve each cannot fit an 8 GiB board.
    claim = _claim("sam3", "time_shared", {0: 5 * GIB}, reserve=GIB, workers=2)
    with pytest.raises(AdmissionError, match="exceeds the total"):
        admit_static({0: 8 * GIB}, [claim])
    with pytest.raises(AdmissionError, match="exceeds the total"):
        admit_static({0: 12 * GIB - 1}, [claim])
    assert admit_static({0: 12 * GIB}, [claim])[0].time_shared_peak_bytes == 12 * GIB
    budgeted = _claim("dino", "budgeted", {0: 2 * GIB}, reserve=GIB, workers=3)
    with pytest.raises(AdmissionError, match="exceeds"):
        admit_static({0: 9 * GIB - 1}, [budgeted])
    assert admit_static({0: 9 * GIB}, [budgeted])[0].budgeted_sum_bytes == 9 * GIB


@given(
    budget=st.integers(1, 8),
    reserve=st.integers(0, 3),
    workers=st.integers(1, 4),
    total=st.integers(1, 40),
)
def test_static_admission_free_admission_and_allocator_fraction_agree(
    budget: int, reserve: int, workers: int, total: int
) -> None:
    # One meaning everywhere: a statically admitted claim can start all its workers one by one
    # on an empty board, and their allocator caps plus reserves fit; a refused one cannot.
    claim = _claim("svc", "time_shared", {0: budget * GIB}, reserve=reserve * GIB, workers=workers)
    free = total * GIB
    started = 0
    while started < workers and admit_free(budget * GIB, reserve * GIB, free):
        fraction = allocator_fraction(
            budget * GIB, reserve * GIB, total * GIB, device_total_bytes=None
        )
        free -= round(fraction * total * GIB) + reserve * GIB
        started += 1
    try:
        admit_static({0: total * GIB}, [claim])
    except AdmissionError:
        assert started < workers
    else:
        assert started == workers and free >= 0


@given(
    budget=st.integers(1, 8),
    reserve=st.integers(0, 3),
    idle_reserve=st.integers(0, 3),
    idle_workers=st.integers(1, 3),
    proof=st.sampled_from(["allocator_zero", "process_exit"]),
    total=st.integers(1, 30),
)
def test_static_admission_agrees_with_free_memory_beside_idle_members(
    budget: int, reserve: int, idle_reserve: int, idle_workers: int, proof: str, total: int
) -> None:
    # Review S4 F4: after an idle time_shared member has served once, its processes keep
    # their CUDA contexts (allocator_zero) or are gone (process_exit). The holder's start is
    # then checked against what is really free; static admission must give the same answer.
    holder = ResourceSettings.model_validate(
        _resources(gpu_vram_budget_bytes={0: budget * GIB}, gpu_reserve_bytes=reserve * GIB)
    )
    other = ResourceSettings.model_validate(
        _resources(
            gpu_vram_budget_bytes={0: GIB},
            gpu_reserve_bytes=idle_reserve * GIB,
            workers_per_gpu=idle_workers,
            lifecycle=_lifecycle("on_drain", None, proof),
        )
    )
    claims = [claim_from_resources("holder", holder), claim_from_resources("other", other)]
    resident = idle_workers * idle_reserve * GIB if proof == "allocator_zero" else 0
    holder_starts = admit_free(budget * GIB, reserve * GIB, max(0, total * GIB - resident))
    # The holder is allocator_zero too: its context stays while the other member serves.
    free = max(0, (total - reserve) * GIB)
    other_starts = True
    for _ in range(idle_workers):
        other_starts = other_starts and admit_free(GIB, idle_reserve * GIB, free)
        free = max(0, free - (1 + idle_reserve) * GIB)
    try:
        admit_static({0: total * GIB}, [claim for claim in claims if claim is not None])
    except AdmissionError:
        assert not (holder_starts and other_starts)
    else:
        assert holder_starts and other_starts


def _time_shared(budget: int, reserve: int, unload: str, proof: str) -> ResourceSettings:
    idle = 600 if unload == "warm" else None
    return ResourceSettings.model_validate(
        _resources(
            gpu_vram_budget_bytes={0: budget * GIB},
            gpu_reserve_bytes=reserve * GIB,
            lifecycle=_lifecycle(unload, idle, proof),
        )
    )


def test_time_shared_admission_counts_idle_members_cuda_contexts() -> None:
    # Review S4 F4 input: each member fits alone, but the other's context stays resident
    # under allocator_zero, so a (7 + 1) GiB phase beside a 1 GiB context needs 9 GiB.
    a = claim_from_resources("a", _time_shared(7, 1, "on_drain", "allocator_zero"))
    b = claim_from_resources("b", _time_shared(6, 1, "on_drain", "allocator_zero"))
    assert a is not None and b is not None
    with pytest.raises(AdmissionError, match="a holding it plus the idle members"):
        admit_static({0: 8 * GIB}, [a, b])
    assert admit_static({0: 9 * GIB}, [a, b])[0].time_shared_peak_bytes == 9 * GIB
    # process_exit leaves nothing behind, so the same budgets fit 8 GiB.
    gone_a = claim_from_resources("a", _time_shared(7, 1, "on_drain", "process_exit"))
    gone_b = claim_from_resources("b", _time_shared(6, 1, "on_drain", "process_exit"))
    assert gone_a is not None and gone_b is not None
    assert admit_static({0: 8 * GIB}, [gone_a, gone_b])[0].time_shared_peak_bytes == 8 * GIB


def test_idle_residency_follows_lifecycle_and_warm_keeps_the_whole_need() -> None:
    warm = claim_from_resources("w", _time_shared(3, 1, "warm", "allocator_zero"))
    context = claim_from_resources("c", _time_shared(3, 1, "on_drain", "allocator_zero"))
    gone = claim_from_resources("g", _time_shared(3, 1, "on_drain", "process_exit"))
    assert warm is not None and context is not None and gone is not None
    assert [claim.idle_residency for claim in (warm, context, gone)] == ["model", "context", "none"]
    assert [claim.idle_bytes(0) for claim in (warm, context, gone)] == [4 * GIB, GIB, 0]
    # A warm member keeps its model: the other's (3 + 1) GiB phase needs 8 GiB beside it.
    with pytest.raises(AdmissionError, match="holding it plus the idle members"):
        admit_static({0: 8 * GIB - 1}, [warm, gone])
    assert admit_static({0: 8 * GIB}, [warm, gone])[0].time_shared_peak_bytes == 8 * GIB


def test_budgeted_phase_counts_idle_time_shared_contexts() -> None:
    # The budgeted group runs while a time_shared member is idle with its context resident.
    editor = _claim("editor", "time_shared", {0: 2 * GIB}, reserve=GIB, idle="context")
    dino = _claim("dino", "budgeted", {0: 5 * GIB}, reserve=GIB, idle="context")
    with pytest.raises(AdmissionError, match="co-resident budgeted members"):
        admit_static({0: 7 * GIB - 1}, [editor, dino])
    report = admit_static({0: 7 * GIB}, [editor, dino])[0]
    assert (report.time_shared_peak_bytes, report.budgeted_sum_bytes) == (4 * GIB, 7 * GIB)


def test_budgeted_capacity_subtracts_only_idle_bytes_of_members_outside_the_group() -> None:
    # B2: the ledger capacity of a GPU is its total minus what non-budgeted members keep
    # resident while idle; budgeted members and other GPUs do not reduce it.
    claims = [
        _claim("editor", "time_shared", {0: 2 * GIB}, reserve=GIB, workers=2, idle="context"),
        _claim("warm", "time_shared", {0: 3 * GIB}, reserve=GIB, idle="model"),
        _claim("gone", "time_shared", {0: 5 * GIB}, reserve=GIB, idle="none"),
        _claim("dino", "budgeted", {0: 5 * GIB}, reserve=GIB, idle="context"),
        _claim("other", "time_shared", {1: 5 * GIB}, reserve=GIB, idle="model"),
    ]
    assert budgeted_capacity(16 * GIB, 0, claims) == 16 * GIB - 2 * GIB - 4 * GIB
    assert budgeted_capacity(16 * GIB, 2, claims) == 16 * GIB
    with pytest.raises(AdmissionError, match="no capacity"):
        budgeted_capacity(6 * GIB, 0, claims)
    for bad in (0, -1, True, 8.0 * GIB):
        with pytest.raises(AdmissionError):
            budgeted_capacity(bad, 0, claims)  # type: ignore[arg-type]


@given(totals=st.integers(1, 40), claims=st.data())
def test_budgeted_capacity_admits_exactly_what_static_admission_admits(
    totals: int, claims: st.DataObject
) -> None:
    # Property: the budgeted members of an admitted set fit the ledger capacity, so the
    # runtime ledger never refuses the declared group that static admission accepted.
    drawn = claims.draw(_claims)
    on_gpu = [claim for claim in drawn if 0 in claim.budgets]
    try:
        admit_static({0: totals, **{g: 40 for c in drawn for g in c.budgets if g}}, drawn)
    except AdmissionError:
        return
    try:
        capacity = budgeted_capacity(totals, 0, on_gpu)
    except AdmissionError:
        assert not any(claim.share == "budgeted" for claim in on_gpu)
        return
    need = sum(
        (c.budgets[0] + c.reserve_bytes) * c.workers_per_gpu
        for c in on_gpu
        if c.share == "budgeted"
    )
    assert need <= capacity


def test_exclusive_member_must_be_alone() -> None:
    claims = [_claim("flux2", "exclusive", {0: 4 * GIB}), _claim("dino", "time_shared", {0: GIB})]
    with pytest.raises(AdmissionError, match="exclusive member flux2"):
        admit_static({0: 80 * GIB}, claims)
    assert admit_static({0: 80 * GIB, 1: GIB}, [claims[0], _claim("d", "time_shared", {1: GIB})])


def test_mixed_time_shared_and_budgeted_checks_each_residency() -> None:
    claims = [
        _claim("editor", "time_shared", {0: 7 * GIB}),
        _claim("dino", "budgeted", {0: 3 * GIB}),
        _claim("embedding", "budgeted", {0: 4 * GIB}),
    ]
    report = admit_static({0: 8 * GIB}, claims)[0]
    assert (report.time_shared_peak_bytes, report.budgeted_sum_bytes) == (7 * GIB, 7 * GIB)


@pytest.mark.parametrize(
    "claims, totals, message",
    [
        ([_claim("a", "time_shared", {1: GIB})], {0: 8 * GIB}, "not declared"),
        ([_claim("a", "time_shared", {0: 9 * GIB})], {0: 8 * GIB}, "exceeds the total"),
        (
            [_claim("a", "time_shared", {0: GIB}), _claim("a", "budgeted", {0: GIB})],
            {0: 8 * GIB},
            "twice",
        ),
    ],
)
def test_admit_static_refusals(
    claims: list[GpuBudgetClaim], totals: dict[int, int], message: str
) -> None:
    with pytest.raises(AdmissionError, match=message):
        admit_static(totals, claims)


@pytest.mark.parametrize(
    "args",
    [
        ("", "budgeted", {0: 1}, 0, 1, "none"),
        ("a", "budgeted", {0: 1}, -1, 1, "none"),
        ("a", "budgeted", {0: 1}, True, 1, "none"),
        ("a", "budgeted", {0: 1}, 0, 0, "none"),
        ("a", "budgeted", {0: 0}, 0, 1, "none"),
        ("a", "budgeted", {0: 1.0}, 0, 1, "none"),
        ("a", "budgeted", {-1: 1}, 0, 1, "none"),
        # Review F4: an unknown share matched no admission rule and was admitted unchecked.
        ("a", "dedicated", {0: 1}, 0, 1, "none"),
        ("a", "Budgeted", {0: 1}, 0, 1, "none"),
        ("a", None, {0: 1}, 0, 1, "none"),
        # Same class for the idle residency (S4 F4): an unknown one would count zero bytes.
        ("a", "budgeted", {0: 1}, 0, 1, "weights"),
        ("a", "budgeted", {0: 1}, 0, 1, None),
    ],
)
def test_gpu_budget_claim_refusals(args: tuple[Any, ...]) -> None:
    with pytest.raises(AdmissionError):
        GpuBudgetClaim(*args)


def test_claim_from_resources_cpu_has_no_claim_and_cuda_copies_values() -> None:
    cpu = ResourceSettings.model_validate(
        _resources(
            device="cpu",
            gpu_ids=[],
            gpu_vram_budget_bytes={},
            gpu_reserve_bytes=0,
            share="exclusive",
            cap="none",
        )
    )
    assert claim_from_resources("correction", cpu) is None
    cuda = ResourceSettings.model_validate(
        _resources(gpu_ids=[0, 2], gpu_vram_budget_bytes={0: GIB, 2: 2 * GIB}, workers_per_gpu=3)
    )
    claim = claim_from_resources("sam3", cuda)
    assert claim is not None
    assert (claim.share, dict(claim.budgets), claim.reserve_bytes, claim.workers_per_gpu) == (
        "time_shared",
        {0: GIB, 2: 2 * GIB},
        GIB,
        3,
    )


# --- free-memory admission and allocator fraction (U3) -----------------------------------


def test_admit_free_needs_budget_plus_reserve() -> None:
    assert admit_free(6 * GIB, GIB, 7 * GIB)
    assert not admit_free(6 * GIB, GIB, 7 * GIB - 1)


@pytest.mark.parametrize("args", [(0, 0, 1), (True, 0, 1), (1, -1, 1), (1, 0, 1.0)])
def test_admit_free_refusals(args: tuple[Any, ...]) -> None:
    with pytest.raises(AdmissionError):
        admit_free(*args)


def test_allocator_fraction_is_budget_over_total_not_minus_reserve() -> None:
    # Decision 366(3): the budget is allocator-level; the reserve is outside it.
    assert allocator_fraction(6 * GIB, GIB, 8 * GIB, device_total_bytes=None) == 0.75
    with pytest.raises(AdmissionError):
        allocator_fraction(7 * GIB, 2 * GIB, 8 * GIB, device_total_bytes=None)
    with pytest.raises(AdmissionError):
        allocator_fraction(0, 0, 8 * GIB, device_total_bytes=None)


def test_allocator_fraction_uses_the_device_total_where_known() -> None:
    # Review S4 F10: PyTorch multiplies the fraction by the device's own total, so a profile
    # total below the board's would let the worker allocate more than its budget.
    device = 8_585_216_000  # an illustrative board total, below 8 GiB
    fraction = allocator_fraction(6 * GIB, GIB, 8 * GIB, device_total_bytes=device)
    assert fraction == 6 * GIB / device
    assert round(fraction * device) == 6 * GIB
    with pytest.raises(AdmissionError):
        allocator_fraction(6 * GIB, 2 * GIB, 8 * GIB, device_total_bytes=device)
    for bad in (0, -1, True, 8.0 * GIB):
        with pytest.raises(AdmissionError):
            allocator_fraction(GIB, 0, 8 * GIB, device_total_bytes=bad)  # type: ignore[arg-type]


# --- warm binding (Q5) --------------------------------------------------------------------


def test_warm_binding_requires_both_sides() -> None:
    warm = ResourceSettings.model_validate(
        _resources(lifecycle=_lifecycle("warm", 600, "allocator_zero"))
    )
    on_drain = ResourceSettings.model_validate(_resources())
    approved = object()  # stands in for the service's approved WarmPoolSettings block
    check_warm_binding(warm, approved)
    check_warm_binding(on_drain, None)
    with pytest.raises(ValueError, match="approved warm_pool"):
        check_warm_binding(warm, None)
    with pytest.raises(ValueError, match="needs lifecycle unload=warm"):
        check_warm_binding(on_drain, approved)


# --- property: static admission equals a residency-scenario oracle -----------------------


def _oracle_admits(totals: dict[int, int], claims: list[GpuBudgetClaim]) -> bool:
    """Independent formulation: every residency scenario the ledger can allow must fit."""
    if len({claim.member for claim in claims}) != len(claims):
        return False
    for gpu in {gpu for claim in claims for gpu in claim.budgets}:
        if gpu not in totals:
            return False
        on_gpu = [claim for claim in claims if gpu in claim.budgets]
        if any(claim.share == "exclusive" for claim in on_gpu) and len(on_gpu) != 1:
            return False
        scenarios = [[claim] for claim in on_gpu if claim.share != "budgeted"]
        scenarios.append([claim for claim in on_gpu if claim.share == "budgeted"])
        for scenario in scenarios:
            # Every worker process holds its own budget and its own reserve; each process of
            # a member outside the scenario keeps what its idle residency leaves behind.
            processes = [
                c.budgets[gpu] + c.reserve_bytes for c in scenario for _ in range(c.workers_per_gpu)
            ]
            inside = {c.member for c in scenario}
            processes += [
                _left_behind(c, gpu)
                for c in on_gpu
                if c.member not in inside
                for _ in range(c.workers_per_gpu)
            ]
            if sum(processes) > totals[gpu]:
                return False
    return True


def _left_behind(claim: GpuBudgetClaim, gpu: int) -> int:
    """Bytes one idle worker process of ``claim`` keeps on ``gpu``."""
    if claim.idle_residency == "model":
        return claim.budgets[gpu] + claim.reserve_bytes
    return claim.reserve_bytes if claim.idle_residency == "context" else 0


_claims = st.lists(
    st.builds(
        _claim,
        member=st.sampled_from(["a", "b", "c", "d", "e"]),
        share=st.sampled_from(["exclusive", "time_shared", "budgeted"]),
        budgets=st.dictionaries(st.integers(0, 3), st.integers(1, 20), min_size=1, max_size=3),
        reserve=st.integers(0, 4),
        workers=st.integers(1, 3),
        idle=st.sampled_from(["none", "context", "model"]),
    ),
    max_size=5,
)
_totals = st.dictionaries(st.integers(0, 3), st.integers(1, 40), max_size=4)


@given(totals=_totals, claims=_claims)
def test_admit_static_matches_residency_oracle(
    totals: dict[int, int], claims: list[GpuBudgetClaim]
) -> None:
    expected = _oracle_admits(totals, claims)
    try:
        report = admit_static(totals, claims)
    except AdmissionError:
        assert not expected
        return
    assert expected
    for gpu, admitted in report.items():
        assert admitted.budgeted_sum_bytes <= totals[gpu]
        assert admitted.time_shared_peak_bytes <= totals[gpu]


@given(totals=_totals, claims=_claims, extra=_claims)
def test_admit_static_refusal_is_monotonic(
    totals: dict[int, int], claims: list[GpuBudgetClaim], extra: list[GpuBudgetClaim]
) -> None:
    # Adding members never turns a refused set into an admitted one.
    if _oracle_admits(totals, claims):
        return
    with pytest.raises(AdmissionError):
        admit_static(totals, claims + extra)
