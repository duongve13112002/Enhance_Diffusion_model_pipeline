"""R3-ADD-OPTIONS option 1 (decision 287a): the automatic mint of a re-planned route.

Requirements: R-193, R-218, R-075. Pre-mortem rows 2.1/2.2 (boxes never reused across
routes) and 6.2 (each route binds its own evidence). The SAM executor and the on-disk
receipt re-read are the labelled doubles of ``test_automatic_add_mint``; the store,
registry, acceptors and operator are the real implementations.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

import image_correction.correction_review_operator as operator
import tests.unit.test_automatic_add_mint as mint_tests
from image_correction.audit_receipt import audit_receipt_view
from image_correction.automatic_placement import (
    PLACEMENT_ROUTE_KEY,
    PlacementRoute,
    accept_replanned_placement,
)
from image_correction.automatic_review import AutomaticRefusal
from image_correction.config import RuntimeSettings, resolve_runtime_settings
from image_correction.correction_jobs import (
    PLACEMENT_REPLAN_REQUIRED,
    CorrectionArtifactKind,
    CorrectionJobState,
)
from tests.unit.test_automatic_add_mint import SERVICE, Minted
from tests.unit.test_support_preview_operator import SamDouble

# Defined by the committed dev profile; the operator tests order SDXL first.
FALLBACK = "flux2-klein-images-edit"
_BASE_RESOLVED = mint_tests.automatic_resolved


def replan_resolved(project_root: Path, fx: Any) -> Any:
    payload = _BASE_RESOLVED(project_root, fx).settings.model_dump(mode="python")
    payload["correction"]["candidate_policy"]["fallback_service_ids"] = [FALLBACK]
    payload["correction"]["review"]["automatic_add"]["placement_fallback"] = "replan"
    return resolve_runtime_settings(RuntimeSettings.model_validate(payload), project_root)


class Replanned(Minted):
    """A minted automatic ADD job whose profile re-plans the fallback route."""

    def __init__(self, *args: Any, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(mint_tests, "automatic_resolved", replan_resolved)
        super().__init__(*args, monkeypatch)
        routes = self.composition.route_capability_ids
        routes[FALLBACK] = routes[SERVICE]
        self.routes: list[int] = []

    def stub_receipt_reread(self) -> None:
        """Labelled double of the on-disk re-read; records the route it was asked for."""

        def record(_resolved: Any, receipt: Any, _output_dir: str, *, replan_route: int = 0) -> Any:
            self.verified.append(receipt)
            self.routes.append(replan_route)
            return audit_receipt_view(receipt)  # what the real verifier returns

        self.monkeypatch.setattr(operator, "_verify_planner_receipt", record)

    def rest_at_route_one(self) -> Any:
        job = self.store.get_job(self.job_id)
        assert job is not None
        job = self.store.transition(
            self.job_id, CorrectionJobState.CANDIDATE_QUEUED, expected_etag=job.etag
        )
        return self.store.transition(
            self.job_id,
            CorrectionJobState.AWAITING_ROUTE_AUTHORIZATION,
            expected_etag=job.etag,
            reason_code=PLACEMENT_REPLAN_REQUIRED,
            candidate_index=1,
        )

    def accept_route_one(self, job: Any) -> Any:
        correction = self.resolved.settings.correction
        assert correction is not None
        route = PlacementRoute(
            index=1,
            service_id=FALLBACK,
            capability_id=self.composition.route_capability_ids[FALLBACK],
        )
        raw = json.loads(self.fx.stopped_evidence_bytes)
        raw[PLACEMENT_ROUTE_KEY] = route.payload()
        return accept_replanned_placement(
            store=self.store,
            registry=self.registry,
            request=self.fx.proposal.parent_request,
            job=job,
            route=route,
            planning_bytes=json.dumps(raw, separators=(",", ":")).encode("utf-8"),
            planning=self.resolved.settings.placement_planning,
            guard=self.resolved.settings.placement_semantic_guard,
            limits=correction.review.automatic_add,
            config_sha256=self.config,
            editor_seed=correction.review.placement_editor_seed,
        )

    def grants(self) -> int:
        return sum(
            item.kind is CorrectionArtifactKind.REVIEWED_AUTHORIZATION
            for item in self.store.artifacts_for_job(self.job_id)
        )


def replanned(
    tmp_path: Path, project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> Replanned:
    value = Replanned(tmp_path, project_tmp, project_root, monkeypatch=monkeypatch)
    value.stub_receipt_reread()
    assert value.settle().state is CorrectionJobState.AWAITING_PLAN_REVIEW
    return value


@pytest.mark.asyncio
async def test_route_zero_mints_only_its_own_route(
    tmp_path: Path, project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Decision (a): a grant for the fallback route over route 0's boxes is never minted.
    value = replanned(tmp_path, project_tmp, project_root, monkeypatch)
    try:
        result = value.mint(SamDouble(count=1))
        assert result.service_ids == (SERVICE,)
        assert value.routes == [0]
        assert value.grants() == 1
    finally:
        await value.runtime.close()


@pytest.mark.asyncio
async def test_a_fallback_rest_without_its_own_replan_is_never_minted(
    tmp_path: Path, project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Pre-mortem 2.1/2.2: route 0's record, evidence and bundle never authorize route 1.
    value = replanned(tmp_path, project_tmp, project_root, monkeypatch)
    try:
        value.mint(SamDouble(count=1))
        value.rest_at_route_one()
        with pytest.raises(AutomaticRefusal) as raised:
            value.mint(SamDouble(count=1))
        assert raised.value.reason_code == "automatic_authorization_refused"
        assert value.grants() == 1
    finally:
        await value.runtime.close()


@pytest.mark.asyncio
async def test_a_replanned_fallback_route_mints_on_its_own_selection(
    tmp_path: Path, project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    value = replanned(tmp_path, project_tmp, project_root, monkeypatch)
    try:
        value.mint(SamDouble(count=1))
        value.accept_route_one(value.rest_at_route_one())
        result = value.mint(SamDouble(count=1))
        assert result.service_ids == (FALLBACK,)
        # Route 1's receipt is re-read under its own response directory.
        assert value.routes == [0, 1]
        assert value.grants() == 2
        stored = value.registry.resolve(
            result.authorization_ids[0], actor_id=value.fx.proposal.parent_actor_id
        )
        assert (stored.service_id, stored.job_id) == (FALLBACK, value.job_id)
    finally:
        await value.runtime.close()


@pytest.mark.asyncio
async def test_a_cursor_route_that_cannot_serve_the_job_is_a_refusal_not_a_skip(
    tmp_path: Path, project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Decision (h): the boxes bind the cursor route; skipping to a later eligible route would
    # run it on another route's selection, so the mint refuses (G34).
    value = replanned(tmp_path, project_tmp, project_root, monkeypatch)
    try:
        # Labelled double: only the fallback route is eligible.
        monkeypatch.setattr(operator, "_first_eligible_service_id", lambda *_a, **_k: FALLBACK)
        with pytest.raises(AutomaticRefusal) as raised:
            value.mint(SamDouble(count=1))
        assert (raised.value.gate_id, raised.value.reason_code) == (
            "G34",
            "candidate_route_unsupported",
        )
        assert value.grants() == 0
    finally:
        await value.runtime.close()


def test_the_mint_window_follows_the_policy(project_root: Path) -> None:
    from tests.unit.reviewed_placement_fixtures import placement_fixture

    fx = placement_fixture("A3")
    replan = replan_resolved(project_root, fx)
    default = _BASE_RESOLVED(project_root, fx)
    assert operator._route_window(replan, placement=True, replan=True) == (SERVICE, FALLBACK)
    assert operator._replans_placement(replan) is True
    assert operator._replans_placement(default) is False
    assert operator._route_window(default, placement=True) == (SERVICE,)
