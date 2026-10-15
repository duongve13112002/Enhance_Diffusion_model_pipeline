"""Admission charges every worker process budget plus reserve (decision 373; R-254, R-255).

The pure checks of ``resource_admission`` run on claims built from real validated blocks (the
DINO and embedding settings) and on direct ``GpuBudgetClaim`` values for the ``budgeted`` share,
which no profile may select until the runtime ledger exists.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from image_correction.config import RuntimeSettings
from image_correction.resource_admission import (
    AdmissionError,
    GpuBudgetClaim,
    admit_free,
    admit_static,
    claim_from_resources,
)
from image_correction.resource_settings import ResourceSettings
from tests.support.embedding_service_profile import embedding_service_payload
from tests.support.resource_profiles import (
    embedding_resource_block,
    gpu_resource_overrides,
    lease_block,
    resource_block,
)
from tests.unit.test_dino_service import profile as dino_profile

GIB = 1 << 30


def _resources(
    *,
    workers: int,
    budget: int,
    reserve: int,
    share: str = "time_shared",
    proof: str = "process_exit",
) -> ResourceSettings:
    return ResourceSettings.model_validate(
        resource_block(
            [0],
            vram=budget,
            reserve=reserve,
            workers_per_gpu=workers,
            share=share,
            release_proof=proof,
        )
    )


def _claim(member: str, **values: Any) -> GpuBudgetClaim:
    claim = claim_from_resources(member, _resources(**values))
    assert claim is not None
    return claim


@pytest.mark.parametrize("workers", [1, 2, 3])
def test_need_is_workers_times_budget_plus_reserve(workers: int) -> None:
    claim = _claim("svc", workers=workers, budget=5 * GIB, reserve=GIB)
    assert claim.need_bytes(0) == workers * 6 * GIB


@pytest.mark.parametrize("workers", [1, 2, 3])
def test_a_single_claim_fits_at_equality_and_is_refused_one_byte_over(workers: int) -> None:
    claim = _claim("svc", workers=workers, budget=5 * GIB, reserve=GIB)
    need = workers * 6 * GIB
    assert admit_static({0: need}, [claim])[0].time_shared_peak_bytes == need
    with pytest.raises(AdmissionError, match="exceeds the total"):
        admit_static({0: need - 1}, [claim])
    assert admit_static({0: need + 1}, [claim])[0].time_shared_peak_bytes == need


def test_a_set_that_fits_one_worker_is_refused_at_two() -> None:
    board = 8 * GIB
    assert admit_static({0: board}, [_claim("svc", workers=1, budget=5 * GIB, reserve=GIB)])
    with pytest.raises(AdmissionError, match="exceeds the total"):
        admit_static({0: board}, [_claim("svc", workers=2, budget=5 * GIB, reserve=GIB)])


def test_two_services_fit_with_one_worker_each_and_not_when_one_runs_two() -> None:
    # Time-shared holders run one at a time: the board must hold the larger need, not the sum.
    board = 12 * GIB
    one = [
        _claim("a", workers=1, budget=5 * GIB, reserve=GIB),
        _claim("b", workers=1, budget=4 * GIB, reserve=GIB),
    ]
    assert admit_static({0: board}, one)[0].time_shared_peak_bytes == 6 * GIB
    two = [_claim("a", workers=2, budget=5 * GIB, reserve=GIB), one[1]]
    assert admit_static({0: board}, two)[0].time_shared_peak_bytes == 12 * GIB
    with pytest.raises(AdmissionError):
        admit_static({0: board - 1}, two)


def _budgeted(member: str, *, workers: int, budget: int, reserve: int) -> GpuBudgetClaim:
    return GpuBudgetClaim(
        member=member,
        share="budgeted",
        budgets={0: budget},
        reserve_bytes=reserve,
        workers_per_gpu=workers,
        idle_residency="none",
    )


@pytest.mark.parametrize(
    ("time_shared_workers", "budgeted_workers", "needed"),
    [
        # The larger phase decides: time-shared 1 x 6 vs budgeted 1 x 3 + 1 x 3 ...
        (1, 1, 6 * GIB),
        # ... a second time-shared worker makes it the larger phase (12) ...
        (2, 1, 12 * GIB),
        # ... and three budgeted workers make the budgeted group the larger one (9 + 3 = 12).
        (1, 3, 12 * GIB),
    ],
)
def test_mixed_shares_check_each_phase_at_its_boundary(
    time_shared_workers: int, budgeted_workers: int, needed: int
) -> None:
    claims = [
        _claim("ts", workers=time_shared_workers, budget=5 * GIB, reserve=GIB),
        _budgeted("b1", workers=budgeted_workers, budget=2 * GIB, reserve=GIB),
        _budgeted("b2", workers=1, budget=2 * GIB, reserve=GIB),
    ]
    admitted = admit_static({0: needed}, claims)[0]
    assert max(admitted.time_shared_peak_bytes, admitted.budgeted_sum_bytes) == needed
    with pytest.raises(AdmissionError):
        admit_static({0: needed - 1}, claims)


def test_mixed_shares_charge_idle_contexts_of_the_other_phase() -> None:
    # An allocator_zero member keeps its CUDA contexts (workers x reserve) while others run.
    holder = _claim("ts", workers=1, budget=4 * GIB, reserve=GIB, proof="allocator_zero")
    group = GpuBudgetClaim(
        member="b",
        share="budgeted",
        budgets={0: 2 * GIB},
        reserve_bytes=GIB,
        workers_per_gpu=2,
        idle_residency="context",
    )
    # time_shared phase: its 5 + the budgeted group's idle contexts 2 x 1 = 7.
    # budgeted phase: 2 x 3 + the holder's idle context 1 = 7.
    assert admit_static({0: 7 * GIB}, [holder, group])[0].time_shared_peak_bytes == 7 * GIB
    with pytest.raises(AdmissionError):
        admit_static({0: 7 * GIB - 1}, [holder, group])


def test_an_exclusive_claim_is_alone_and_fits_at_equality() -> None:
    alone = _claim("ex", workers=2, budget=2 * GIB, reserve=GIB, share="exclusive")
    assert admit_static({0: 6 * GIB}, [alone])[0].exclusive_member == "ex"
    with pytest.raises(AdmissionError, match="exceeds the total"):
        admit_static({0: 6 * GIB - 1}, [alone])
    other = _claim("ts", workers=1, budget=GIB, reserve=0)
    with pytest.raises(AdmissionError, match="not alone"):
        admit_static({0: 64 * GIB}, [alone, other])


@pytest.mark.parametrize(("free_delta", "starts"), [(0, True), (1, True), (-1, False)])
def test_the_next_worker_starts_only_with_budget_plus_reserve_free(
    free_delta: int, starts: bool
) -> None:
    assert admit_free(4 * GIB, GIB, 5 * GIB + free_delta) is starts


def test_each_worker_start_is_checked_against_what_the_earlier_one_left() -> None:
    # Two workers of 4 GiB + 1 GiB on a 9 GiB board: the first starts, the second does not.
    free = 9 * GIB
    assert admit_free(4 * GIB, GIB, free)
    free -= 4 * GIB + GIB
    assert not admit_free(4 * GIB, GIB, free)
    assert admit_free(4 * GIB, GIB, free + GIB)


def test_dino_claim_charges_its_budget_plus_reserve() -> None:
    settings = dino_profile(**gpu_resource_overrides([0], vram=4 * GIB, reserve=GIB))
    claim = claim_from_resources("dino", settings.resources)
    assert claim is not None and claim.need_bytes(0) == 5 * GIB
    assert admit_static({0: 5 * GIB}, [claim])
    with pytest.raises(AdmissionError):
        admit_static({0: 5 * GIB - 1}, [claim])


def test_dino_refuses_a_second_worker_per_gpu() -> None:
    with pytest.raises(ValueError, match="exactly one worker per device slot"):
        dino_profile(**gpu_resource_overrides([0], workers_per_gpu=2))


def _embedding_resources(project_root: Path, **block: Any) -> ResourceSettings:
    payload = embedding_service_payload(
        project_root,
        engine={
            "resources": embedding_resource_block([0], share="time_shared", **block),
            "gpu_lease": lease_block(),
        },
    )
    service = RuntimeSettings.model_validate(payload).embedding
    assert service is not None and service.engine.resources is not None
    return service.engine.resources


def test_embedding_claim_charges_its_budget_plus_reserve(project_root: Path) -> None:
    resources = _embedding_resources(project_root, vram=4 * GIB, reserve=GIB)
    claim = claim_from_resources("embedding", resources)
    assert claim is not None and claim.need_bytes(0) == 5 * GIB
    assert admit_static({0: 5 * GIB}, [claim])
    with pytest.raises(AdmissionError):
        admit_static({0: 5 * GIB - 1}, [claim])


def test_embedding_refuses_a_second_worker_per_gpu(project_root: Path) -> None:
    resources = embedding_resource_block([0], vram=4 * GIB, reserve=GIB, share="time_shared")
    resources["workers_per_gpu"] = 2
    payload = embedding_service_payload(
        project_root, engine={"resources": resources, "gpu_lease": lease_block()}
    )
    with pytest.raises(ValueError, match="exactly one worker per device slot"):
        RuntimeSettings.model_validate(payload)
