"""One route order for a masked job: coordinator, operator and registry agree (decision 384).

A masked job runs hard-mask routes first, soft-guide routes second and never a mask-free
route. The coordinator already reordered its list and indexed ``candidate_index`` into it,
while the operator still read the configured chain, so the cursor named a different route in
each. These tests drive both from the same chain and capabilities.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_candidate_coordinator import job_store, queue_candidate, route, settings
from test_support_assembly import _capabilities
from test_user_mask_routes import soft, with_mask

import image_correction.correction_review_operator as operator_module
from image_correction.candidate_coordinator import CandidateCoordinator
from image_correction.correction_production import job_route_chain
from image_correction.correction_review_operator import OperatorReviewError
from image_correction.editor_contracts import MaskTransport
from image_correction.user_mask import order_routes_for_user_mask
from tests.unit import test_reviewed_fork as fork_module
from tests.unit.test_reviewed_fork import ROUTE, _decision, _planned_parent, _register
from tests.unit.test_user_mask_operator import CONTAINS_PLAN

# The configured chain puts FLUX first; ROUTE (a hard-mask route) second.
FLUX = "flux2-klein-images-edit"
CHAIN = (FLUX, ROUTE)


def test_order_is_hard_then_soft_and_drops_mask_free() -> None:
    kinds = {"free": (True, False), "soft": (False, True), "hard": (False, False)}
    ordered = order_routes_for_user_mask(
        ("free", "soft", "hard"),
        mask_free=lambda item: kinds[item][0],
        soft_mask=lambda item: kinds[item][1],
    )
    assert ordered == ("hard", "soft")


@given(st.lists(st.sampled_from(["hard", "soft", "free"]), max_size=8))
def test_order_is_a_stable_partition_that_never_keeps_a_mask_free_route(kinds: list[str]) -> None:
    routes = [f"r{index}-{kind}" for index, kind in enumerate(kinds)]

    def free(item: str) -> bool:
        return item.endswith("free")

    def soft_route(item: str) -> bool:
        return item.endswith("soft")

    ordered = order_routes_for_user_mask(routes, mask_free=free, soft_mask=soft_route)
    assert not any(free(item) for item in ordered)
    assert set(ordered) == {item for item in routes if not free(item)}
    flags = [soft_route(item) for item in ordered]
    assert flags == sorted(flags)
    for flag in (False, True):
        group = [item for item in ordered if soft_route(item) is flag]
        assert group == [item for item in routes if soft_route(item) is flag and not free(item)]
    assert order_routes_for_user_mask(ordered, mask_free=free, soft_mask=soft_route) == ordered


async def chained_harness(
    project_tmp: Path,
    project_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    mask: bool,
    flux_transport: MaskTransport = MaskTransport.VISUAL_HINT,
) -> Any:
    original = fork_module._resolved

    def resolved(root: Path, *, language_fields: dict[str, Any] | None) -> Any:
        from image_correction.config import RuntimeSettings, resolve_runtime_settings

        payload = original(root, language_fields=language_fields).settings.model_dump(mode="python")
        payload["correction"]["candidate_policy"]["ordered_service_ids"] = list(CHAIN)
        return resolve_runtime_settings(RuntimeSettings.model_validate(payload), root)

    monkeypatch.setitem(fork_module._planned_parent.__globals__, "_resolved", resolved)
    h = await _planned_parent(
        project_tmp, project_root, monkeypatch, user_mask=CONTAINS_PLAN if mask else None
    )
    table = {
        FLUX: _capabilities(flux_transport),
        ROUTE: _capabilities(MaskTransport.NATIVE_MASK),
    }
    monkeypatch.setattr(
        operator_module, "_load_route_capabilities", lambda _resolved, sid: table[sid]
    )
    h.composition = replace(
        h.composition,
        route_capability_ids={sid: caps.capability_id for sid, caps in table.items()},
    )
    return h


def coordinator_order(project_tmp: Path, job_id: str, flux_transport: MaskTransport, *, mask: bool):
    store = job_store(project_tmp)
    job = queue_candidate(store, job_id, *CHAIN)
    if mask:
        with_mask(store, job.job_id)
    flux = (
        soft(FLUX, lambda _c: None)
        if flux_transport is MaskTransport.VISUAL_HINT
        else route(FLUX, lambda _c: None, lambda: None, mask_free=True)
    )
    routes = (flux, route(ROUTE, lambda _c: None, lambda: None))
    coordinator = CandidateCoordinator(store=store, routes=routes, settings=settings(*CHAIN))
    return tuple(item.service_id for item in coordinator._eligible_routes(job.job_id))


def test_a_masked_placement_job_runs_only_the_first_route_of_the_masked_order(
    project_tmp: Path,
) -> None:
    """Gemini F6: ``routes[:1]`` is taken after the reorder, so the soft route never leads."""

    from image_correction.correction_jobs import CorrectionArtifactKind

    store = job_store(project_tmp)
    job = queue_candidate(store, "masked-placement", *CHAIN)
    with_mask(store, job.job_id)
    store.add_artifact(
        job.job_id, CorrectionArtifactKind.AUTOMATIC_PLACEMENT, "application/json", b"{}"
    )
    routes = (soft(FLUX, lambda _c: None), route(ROUTE, lambda _c: None, lambda: None))
    coordinator = CandidateCoordinator(store=store, routes=routes, settings=settings(*CHAIN))
    assert coordinator._is_placement_job(job.job_id)
    assert tuple(item.service_id for item in coordinator._eligible_routes(job.job_id)) == (ROUTE,)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("flux_transport", "expected"),
    [(MaskTransport.VISUAL_HINT, (ROUTE, FLUX)), (MaskTransport.NONE, (ROUTE,))],
)
async def test_coordinator_and_operator_order_the_same_masked_chain_identically(
    project_tmp: Path,
    project_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    flux_transport: MaskTransport,
    expected: tuple[str, ...],
) -> None:
    h = await chained_harness(
        project_tmp, project_root, monkeypatch, mask=True, flux_transport=flux_transport
    )
    try:
        operator_chain = job_route_chain(
            h.resolved,
            h.runtime.store,
            h.parent_id,
            load_capabilities=operator_module._load_route_capabilities,
        )
        masked = coordinator_order(project_tmp, "order-masked", flux_transport, mask=True)
        assert operator_chain == masked == expected
        assert coordinator_order(project_tmp, "order-plain", flux_transport, mask=False) == CHAIN
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
async def test_a_person_may_authorize_the_hard_route_the_coordinator_runs_first(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Configured order puts the soft route first; for a masked job the hard route leads."""

    h = await chained_harness(project_tmp, project_root, monkeypatch, mask=True)
    try:
        authorization_id, created = _register(h, _decision(h, h.parent_id, "masked-hard-first"))
        assert created is True and authorization_id
        assert h.runtime.store.authorization_for_job_route(h.parent_id, ROUTE) is not None
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
async def test_the_same_chain_without_a_mask_keeps_the_configured_first_route(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = await chained_harness(project_tmp, project_root, monkeypatch, mask=False)
    try:
        with pytest.raises(OperatorReviewError, match="first"):
            _register(h, _decision(h, h.parent_id, "unmasked-second-route"))
    finally:
        await h.runtime.close()
