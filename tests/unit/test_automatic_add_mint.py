"""R-193/R-194: the operator-level automatic mint of an ADD job (labelled CPU doubles).

The job store, runtime settle path, registry and ``register_automatic_plan`` are the real
implementations; the stopped planning evidence is a labelled fixture and SAM is a labelled
double.
"""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI

import image_correction.correction_review_operator as operator
from image_correction.audit_receipt import audit_receipt_view
from image_correction.automatic_placement import accept_automatic_placement, planning_inputs
from image_correction.automatic_review import AutomaticRefusal
from image_correction.config import (
    RuntimeSettings,
    load_runtime_settings,
    resolve_runtime_settings,
)
from image_correction.correction_gate import PreEditorOutcome, PreEditorStatus
from image_correction.correction_jobs import (
    CorrectionArtifactKind,
    CorrectionJobState,
    CorrectionJobStore,
    CorrectionStoreLimits,
)
from image_correction.correction_production import CorrectionProductionComposition
from image_correction.correction_review_operator import (
    HumanPlanReview,
    OperatorReviewError,
    register_automatic_plan,
    register_human_reviewed_plan,
)
from image_correction.correction_runtime import correction_request_sha256
from image_correction.reviewed_authorizations import (
    ReviewedExecutionRegistry,
    runtime_config_sha256,
)
from tests.unit.reviewed_placement_fixtures import TEST_GUARD, placement_fixture
from tests.unit.test_automatic_dispatch import automatic_runtime
from tests.unit.test_correction_review_operator import _resolved
from tests.unit.test_support_assembly import _capabilities
from tests.unit.test_support_preview_operator import SamDouble

ROOT = Path(__file__).resolve().parents[2]
SERVICE = "sdxl-images-edit"


def automatic_resolved(project_root: Path, fx: Any) -> Any:
    payload = _resolved(project_root).settings.model_dump(mode="python")
    committed = load_runtime_settings("configs/dev.yaml", project_root).settings
    assert committed.correction is not None
    review = payload["correction"]["review"]
    declared = committed.correction.review.model_dump(mode="python")
    for key in (
        "mode",
        "automatic_protected_evidence",
        "automatic_global_pass",
        "automatic_add",
    ):
        review[key] = declared[key]
    # The stored fixture replies use the closed English count grammar (decision 282d reading
    # is covered by ``test_fix282_count_reading``).
    review["automatic_add"]["count_reading"] = "closed_grammar"
    review["automatic_add"]["max_placement_context_bytes"] = None
    payload["placement_planning"] = fx.proposal.placement_settings.model_dump(mode="python")
    payload["placement_semantic_guard"] = TEST_GUARD.model_dump(mode="python")
    return resolve_runtime_settings(RuntimeSettings.model_validate(payload), project_root)


class Minted:
    """A job that rests at plan review with a stored automatic ADD selection."""

    def __init__(
        self,
        tmp_path: Path,
        project_tmp: Path,
        project_root: Path,
        monkeypatch: pytest.MonkeyPatch,
        *,
        stopped_plan_sha256: str | None = None,
        user_mask: bytes | None = None,
    ) -> None:
        self.fx = placement_fixture("A3")
        self.resolved = automatic_resolved(project_root, self.fx)
        self.config = runtime_config_sha256(self.resolved)
        capability = _capabilities()
        proposal = self.fx.proposal
        store = CorrectionJobStore(
            project_root,
            tmp_path / "jobs.sqlite3",
            tmp_path / "artifacts",
            CorrectionStoreLimits(
                busy_timeout_ms=1000,
                max_transaction_records=3,
                max_recovery_jobs=10,
                retention_seconds=0,
            ),
        )
        self.store = store
        job, _ = store.create_job(
            proposal.parent_job_id,
            actor_id=proposal.parent_actor_id,
            idempotency_key="automatic-add-mint",
            request_sha256=proposal.parent_request_sha256
            if user_mask is None
            else correction_request_sha256(
                proposal.parent_request,
                source_bytes=self.fx.source_bytes,
                reference_bundle=None,
                user_mask=user_mask,
            ),
            candidate_review_mode="automatic",
            deadline_at=datetime.now(UTC) + timedelta(minutes=5),
        )
        for state in (CorrectionJobState.QUEUED, CorrectionJobState.PLANNING):
            job = store.transition(job.job_id, state, expected_etag=job.etag)
        self.job_id = job.job_id
        if user_mask is not None:
            store.add_artifact(job.job_id, CorrectionArtifactKind.USER_MASK, "image/png", user_mask)
        stored_evidence = self.fx.stopped_evidence_bytes
        if stopped_plan_sha256 is not None:
            tampered = json.loads(stored_evidence)
            tampered["audit_plan_sha256"] = stopped_plan_sha256
            stored_evidence = json.dumps(tampered).encode("utf-8")
        store.add_artifact(
            job.job_id,
            CorrectionArtifactKind.REQUEST,
            "application/json",
            proposal.parent_request.model_dump_json().encode("utf-8"),
        )
        store.add_artifact(
            job.job_id,
            CorrectionArtifactKind.SOURCE_IMAGE,
            proposal.source_media_type,
            self.fx.source_bytes,
        )
        store.add_artifact(
            job.job_id,
            CorrectionArtifactKind.PLANNING_EVIDENCE,
            "application/json",
            stored_evidence,
        )
        self.registry = ReviewedExecutionRegistry(
            store, config_sha256=self.config, resolved=self.resolved
        )
        self.runtime = automatic_runtime(project_tmp, [])
        self.runtime._store = store
        correction = self.resolved.settings.correction
        assert correction is not None
        ledger, evidence, _ = planning_inputs(self.fx.stopped_evidence_bytes)
        raw = json.loads(self.fx.stopped_evidence_bytes)
        from image_correction.audit_service import QwenAuditExecutionReceipt

        outcome = PreEditorOutcome.model_construct(
            status=PreEditorStatus.NEEDS_REVIEW,
            placement_proposal=evidence,
            ledger=ledger,
            auto_references=None,
            review_bundle=None,
            reason_codes=(),
            placement_receipt=QwenAuditExecutionReceipt.model_validate(raw["placement_receipt"]),
        )
        self.outcome = outcome
        self.runtime._automatic_placement_acceptor = lambda settled, stopped: (
            accept_automatic_placement(
                store=store,
                registry=self.registry,
                request=proposal.parent_request,
                job=settled,
                outcome=stopped,
                planning=self.resolved.settings.placement_planning,
                guard=self.resolved.settings.placement_semantic_guard,
                limits=correction.review.automatic_add,
                config_sha256=self.config,
                service_id=SERVICE,
                capability_id=capability.capability_id,
                editor_seed=correction.review.placement_editor_seed,
            )
        )
        self.composition = CorrectionProductionComposition(
            FastAPI(),
            self.runtime,
            self.registry,
            self.resolved,
            {SERVICE: capability.capability_id},
        )
        monkeypatch.setattr(operator, "_load_route_capabilities", lambda *_: capability)
        self.verified: list[Any] = []
        self.monkeypatch = monkeypatch

    def stub_receipt_reread(self) -> None:
        """Labelled double of the on-disk response re-read (the fixture has no artifact)."""

        def record(_resolved: Any, receipt: Any, _output_dir: str) -> Any:
            self.verified.append(receipt)
            return audit_receipt_view(receipt)  # what the real verifier returns

        self.monkeypatch.setattr(operator, "_verify_planner_receipt", record)

    def settle(self) -> Any:
        planning = self.store.get_job(self.job_id)
        assert planning is not None
        return self.runtime._settle_planning_outcome(self.job_id, self.outcome)

    def mint(self, sam: Any) -> Any:
        return register_automatic_plan(
            self.composition, self.job_id, evaluated_at=datetime.now(UTC), sam_executor=sam
        )

    def kinds(self) -> set[CorrectionArtifactKind]:
        return {item.kind for item in self.store.artifacts_for_job(self.job_id)}


@pytest.mark.asyncio
async def test_the_mint_authorizes_one_route_for_an_automatic_add(
    tmp_path: Path, project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    minted = Minted(tmp_path, project_tmp, project_root, monkeypatch)
    try:
        minted.stub_receipt_reread()
        settled = minted.settle()
        assert settled.state is CorrectionJobState.AWAITING_PLAN_REVIEW
        result = minted.mint(SamDouble(count=1))
        assert len(minted.verified) == 1 and minted.verified[0].model_id
        assert result.service_ids == (SERVICE,)
        assert result.authorization_ids[0].startswith("auto-")
        kinds = minted.kinds()
        assert CorrectionArtifactKind.AUTOMATIC_PLACEMENT in kinds
        assert CorrectionArtifactKind.PLACEMENT_ATTESTATION not in kinds
        assert CorrectionArtifactKind.PLACEMENT_FINAL_ATTESTATION not in kinds
        assert minted.store.placement_for_child(minted.job_id) is None
        stored = minted.registry.resolve(
            result.authorization_ids[0], actor_id=minted.fx.proposal.parent_actor_id
        )
        assert stored.job_id == minted.job_id
        placement = minted.registry.resolve_placement(
            minted.job_id, actor_id=minted.fx.proposal.parent_actor_id
        )
        assert placement is not None and placement.proposal_id.startswith("automatic-")
    finally:
        await minted.runtime.close()


@pytest.mark.asyncio
async def test_the_mint_is_idempotent_for_an_automatic_add(
    tmp_path: Path, project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    minted = Minted(tmp_path, project_tmp, project_root, monkeypatch)
    try:
        minted.stub_receipt_reread()
        minted.settle()
        first = minted.mint(SamDouble(count=1))
        second = minted.mint(SamDouble(count=1))
        assert first.authorization_ids == second.authorization_ids
    finally:
        await minted.runtime.close()


@pytest.mark.asyncio
async def test_a_person_cannot_register_a_plan_for_an_automatic_add(
    tmp_path: Path, project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    minted = Minted(tmp_path, project_tmp, project_root, monkeypatch)
    try:
        minted.stub_receipt_reread()
        minted.settle()
        before = minted.kinds()
        # Only the identity fields are read before the refusal, so a bare instance suffices.
        person = object.__new__(HumanPlanReview)
        for name, value in (
            ("reviewer_id", "human-operator"),
            ("authorization_id", "human-auth-1"),
            ("job_id", minted.job_id),
        ):
            object.__setattr__(person, name, value)
        with pytest.raises(OperatorReviewError, match="accepts only the automatic mint"):
            register_human_reviewed_plan(minted.composition, person, evaluated_at=datetime.now(UTC))
        assert minted.kinds() == before
    finally:
        await minted.runtime.close()


@pytest.mark.asyncio
async def test_a_missing_planner_response_artifact_refuses_the_mint(
    tmp_path: Path, project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    minted = Minted(tmp_path, project_tmp, project_root, monkeypatch)
    try:
        minted.settle()
        with pytest.raises(AutomaticRefusal) as raised:
            minted.mint(SamDouble(count=1))
        assert raised.value.reason_code == "automatic_authorization_refused"
        assert CorrectionArtifactKind.REVIEWED_AUTHORIZATION not in minted.kinds()
    finally:
        await minted.runtime.close()


@pytest.mark.asyncio
async def test_a_job_that_never_reached_plan_review_is_not_minted(
    tmp_path: Path, project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    minted = Minted(tmp_path, project_tmp, project_root, monkeypatch)
    try:
        minted.stub_receipt_reread()
        with pytest.raises(OperatorReviewError, match="not at the automatic authorization state"):
            minted.mint(SamDouble(count=1))
    finally:
        await minted.runtime.close()


@pytest.mark.asyncio
async def test_the_real_mint_chains_to_a_queued_candidate_without_a_person(
    tmp_path: Path, project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    minted = Minted(tmp_path, project_tmp, project_root, monkeypatch)
    try:
        minted.stub_receipt_reread()
        minted.settle()
        coordinator = minted.runtime._candidates
        # Test-only: the coordinator was built on the shared fixture's store, not the minted one.
        coordinator._store = minted.store
        # Test-only: align the shared runtime fixture's placeholder route with the composed one.
        coordinator._routes = tuple(
            replace(
                route,
                service_id=SERVICE,
                capability_id=minted.composition.route_capability_ids[SERVICE],
            )
            for route in coordinator._routes
        )
        minted.runtime._automatic_authorizer = lambda job: register_automatic_plan(
            minted.composition,
            job.job_id,
            evaluated_at=datetime.now(UTC),
            sam_executor=SamDouble(count=1),
        )
        # Test-only: the shared runtime fixture's settings carry a placeholder config digest.
        minted.runtime._settings = replace(minted.runtime._settings, config_sha256=minted.config)
        queued = minted.runtime.authorize_automatically(minted.job_id)
        assert queued.state is CorrectionJobState.CANDIDATE_QUEUED, queued.reason_code
        assert queued.candidate_review_mode == "automatic"
        assert CorrectionArtifactKind.AUTOMATIC_PLACEMENT in minted.kinds()
        assert minted.store.placement_for_child(minted.job_id) is None
    finally:
        await minted.runtime.close()


@pytest.mark.asyncio
async def test_a_receipt_for_another_stopped_plan_refuses_the_mint(
    tmp_path: Path, project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    minted = Minted(tmp_path, project_tmp, project_root, monkeypatch, stopped_plan_sha256="0" * 64)
    try:
        minted.stub_receipt_reread()
        minted.settle()
        with pytest.raises(AutomaticRefusal) as raised:
            minted.mint(SamDouble(count=1))
        assert raised.value.reason_code == "automatic_authorization_refused"
        assert minted.verified == []
        assert CorrectionArtifactKind.REVIEWED_AUTHORIZATION not in minted.kinds()
    finally:
        await minted.runtime.close()
