"""R-193/R-194: the operator-level automatic mint of an ADD job (labelled CPU doubles).

The job store, runtime settle path, registry and ``register_automatic_plan`` are the real
implementations; the stopped planning evidence is a labelled fixture and SAM is a labelled
double.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI

import image_correction.correction_review_operator as operator
from image_correction import automatic_placement
from image_correction.audit_plan import AuditPlanValidationContext, PlacementPlanData
from image_correction.audit_receipt import (
    STAGE_PLACEMENT,
    AuditCallRecord,
    AuditExecutionReceiptV2,
    AuditImageTransfer,
    audit_picture_proof,
    audit_receipt_view,
    stored_reply_locator,
)
from image_correction.audit_service import QwenAuditExecutionReceipt
from image_correction.auto_reference_artifacts import StoredReply, purge_and_report, store_replies
from image_correction.auto_reference_evidence import AutoReferenceEvidence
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
    ReviewedAuthorizationError,
    ReviewedExecutionRegistry,
    runtime_config_sha256,
)
from tests.support.model_text import enable_fixture_reader, fixture_plan_reading
from tests.support.vlm_backend_profiles import bind_role_to_cloud, bind_used_roles
from tests.unit.auto_reference_doubles import Ref, build_bundle
from tests.unit.claude_fixtures import profile as claude_profile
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
        "automatic_plural_approval",
        "automatic_add",
    ):
        review[key] = declared[key]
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
                handoff_max_attempts=3,
                handoff_retry_backoff_seconds=0.05,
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
        return self.runtime._settle_planning_outcome(
            self.job_id, self.outcome, generation_leg=False
        )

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
        assert settled.state is CorrectionJobState.AWAITING_PLAN_REVIEW, (
            f"reason={settled.reason_code}"
        )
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
        # Test-only: the settlement refuses this receipt first (next test). Skip that check, so
        # that the mint has to refuse on its own.
        monkeypatch.setattr(automatic_placement, "verify_placement_anchor_source", lambda *_: None)
        minted.settle()
        with pytest.raises(AutomaticRefusal) as raised:
            minted.mint(SamDouble(count=1))
        assert raised.value.reason_code == "automatic_authorization_refused"
        assert minted.verified == []
        assert CorrectionArtifactKind.REVIEWED_AUTHORIZATION not in minted.kinds()
    finally:
        await minted.runtime.close()


@pytest.mark.asyncio
async def test_a_receipt_for_another_stopped_plan_never_waits_for_authorization(
    tmp_path: Path, project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    minted = Minted(tmp_path, project_tmp, project_root, monkeypatch, stopped_plan_sha256="0" * 64)
    try:
        settled = minted.settle()
        # An automatic placement that is refused has no human exit (decision 148).
        assert settled.state is CorrectionJobState.FAILED
        assert settled.reason_code == automatic_placement.REASON_PROPOSAL_INVALID
        assert CorrectionArtifactKind.PLAN_REVIEW_BUNDLE not in minted.kinds()
    finally:
        await minted.runtime.close()


def _setup_auto_reference_minted(
    tmp_path: Path,
    project_tmp: Path,
    project_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    provider: str = "local",
    store_reply: bool = True,
    locator_override: str | None = None,
    picture_record: str = "proven",
    include_auto_references: bool = True,
    store_bundle_artifacts: bool = True,
) -> tuple[Minted, Any]:
    minted = Minted(tmp_path, project_tmp, project_root, monkeypatch)
    fx = minted.fx
    request = fx.proposal.parent_request
    payload = minted.resolved.settings.model_dump(mode="python")
    enable_fixture_reader(payload)
    if provider == "claude":
        claude = claude_profile()
        claude["enabled"] = True
        claude["roles"]["planner_primary"]["enabled"] = False
        claude["roles"]["audit"]["enabled"] = True
        claude["roles"]["verification"]["enabled"] = False
        payload["claude"] = claude
        payload["requirement_planner"]["audit_provider_id"] = "claude"
        bind_role_to_cloud(payload, "audit", "claude")
        payload["correction"]["review"]["automatic_add"]["post_edit_verification"]["verifiers"] = [
            {"provider_id": "local", "model_id": payload["verification"]["model_id"]}
        ]
        payload["policy"]["allow_cloud"] = True
        request = request.model_copy(
            update={"policy": request.policy.model_copy(update={"allow_cloud": True})}
        )
    resolved = resolve_runtime_settings(
        RuntimeSettings.model_validate(bind_used_roles(payload)), project_root
    )
    config_sha = runtime_config_sha256(resolved)
    minted.resolved = resolved
    minted.config = config_sha
    minted.registry = ReviewedExecutionRegistry(
        minted.store, config_sha256=config_sha, resolved=resolved
    )
    minted.composition = CorrectionProductionComposition(
        FastAPI(),
        minted.runtime,
        minted.registry,
        resolved,
        {SERVICE: _capabilities().capability_id},
    )
    new_job_id = f"{minted.job_id}-auto-{provider}"
    request = request.model_copy(update={"request_id": new_job_id})
    req_sha = correction_request_sha256(
        request, source_bytes=fx.source_bytes, reference_bundle=None
    )
    fresh_job, _ = minted.store.create_job(
        new_job_id,
        actor_id=fx.proposal.parent_actor_id,
        idempotency_key=f"auto-mint-{new_job_id}",
        request_sha256=req_sha,
        candidate_review_mode="automatic",
        deadline_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    for state in (CorrectionJobState.QUEUED, CorrectionJobState.PLANNING):
        fresh_job = minted.store.transition(fresh_job.job_id, state, expected_etag=fresh_job.etag)
    minted.job_id = fresh_job.job_id
    minted.store.add_artifact(
        minted.job_id,
        CorrectionArtifactKind.REQUEST,
        "application/json",
        request.model_dump_json().encode("utf-8"),
    )
    minted.store.add_artifact(
        minted.job_id,
        CorrectionArtifactKind.SOURCE_IMAGE,
        fx.proposal.source_media_type,
        fx.source_bytes,
    )
    raw = json.loads(fx.stopped_evidence_bytes)
    evidence = fx.proposal.evidence
    ledger = fx.proposal.ledger
    req_id = ledger.requirements[0].id
    data = PlacementPlanData.validate_payload(
        evidence.candidate_plan_payload,
        context=AuditPlanValidationContext(
            original_prompt=request.original_prompt, policy=request.policy
        ),
    )
    edit_id = data.edits[0].id
    built = build_bundle(
        [(req_id, "a hat", [Ref("hat-1", raw=0.9)])],
        job_id=minted.job_id,
        ledger_sha256=ledger.sha256,
        frozen_at=datetime.now(UTC),
        max_age_seconds=3600,
        destination="local",
    )
    if store_bundle_artifacts:
        minted.store.add_artifact(
            minted.job_id,
            CorrectionArtifactKind.AUTO_REFERENCE_BUNDLE,
            "application/json",
            built.bundle_bytes,
        )
        for blob_bytes in built.blobs.values():
            minted.store.add_artifact(
                minted.job_id,
                CorrectionArtifactKind.AUTO_REFERENCE_IMAGE,
                "image/png",
                blob_bytes,
            )
    reply_content = json.dumps(evidence.reply_payload)
    reply_sha = hashlib.sha256(reply_content.encode("utf-8")).hexdigest()
    picture = AuditImageTransfer(
        label="SOURCE",
        image_id="source",
        original_sha256=request.source_sha256,
        transfer_sha256=request.source_sha256,
        **{
            f"{side}_{size}": value
            for side in ("original", "transfer")
            for size, value in (("bytes", len(fx.source_bytes)), ("width", 8), ("height", 8))
        },
    )
    proof = (
        audit_picture_proof(
            provider_id="claude",
            stage=STAGE_PLACEMENT,
            index=1,
            call_id_sha256="1" * 64,
            request_sha256="2" * 64,
            response_sha256=reply_sha,
            image_transfers=(picture,),
        )
        if provider == "claude"
        else None
    )
    if picture_record == "older":
        proof = None
    elif picture_record == "changed":
        picture = picture.model_copy(update={"transfer_sha256": "9" * 64})
    if store_reply:
        stored_proof = None if picture_record == "unproven-reply" else proof
        reply = StoredReply("placement", reply_sha, reply_content, picture_proof=stored_proof)
        store_replies(minted.store, minted.job_id, (reply,))
    roster = (request.source_sha256, *built.blobs.keys())
    if provider == "claude":
        from image_correction.auto_reference_synthesis import read_plan_texts
        from image_correction.model_text_reader import bound_model_text_job
        from image_correction.reader_judges import ReaderIdentity
        from tests.support.model_text import configured_clear_reader

        model_id = resolved.settings.claude.model_id  # type: ignore[union-attr]
        with bound_model_text_job(
            request_id=request.request_id,
            request_sha256=hashlib.sha256(request.original_prompt.encode("utf-8")).hexdigest(),
            allow_cloud=True,
            cancelled=lambda: False,
            remaining_seconds=lambda: 30.0,
            replay=False,
        ):
            reading = read_plan_texts(
                data,
                {edit_id: [(req_id, None)]},
                model_text_reader=configured_clear_reader(resolved),
                model_writer=ReaderIdentity("claude", model_id),
                reference_roster=roster,
            )
        locator = locator_override or stored_reply_locator(1, reply_sha, proof)
        receipt_obj: Any = AuditExecutionReceiptV2(
            provider_id="claude",
            evidence_source="claude_live",
            request_id=request.request_id,
            source_sha256=request.source_sha256,
            original_prompt_sha256=ledger.original_prompt_sha256,
            plan_sha256=raw["audit_plan_sha256"],
            model_id=model_id,
            protocol="observation_first_v1",
            calls=(
                AuditCallRecord(
                    stage=STAGE_PLACEMENT,
                    prompt_revision="PLACEMENT_V1",
                    call_id_sha256="1" * 64,
                    request_sha256="2" * 64,
                    response_sha256=reply_sha,
                    response_artifact_relative_path=locator,
                    answering_model_id=model_id,
                    identity_verified=True,
                    image_transfers=(picture,),
                ),
            ),
        )
    else:
        reading = fixture_plan_reading(
            data,
            {edit_id: [req_id]},
            original=request.original_prompt,
            roster=roster,
            resolved=resolved,
            allow_cloud=False,
        )
        model_id = "qwen35-2b"
        locator = locator_override or f"auto-reference-reply/{reply_sha}"
        receipt_obj = QwenAuditExecutionReceipt(
            request_id=request.request_id,
            source_sha256=request.source_sha256,
            original_prompt_sha256=ledger.original_prompt_sha256,
            plan_sha256=raw["audit_plan_sha256"],
            model_id=model_id,
            response_stage="audit_plan",
            response_sha256=reply_sha,
            response_artifact_relative_path=locator,
        )
    auto_ev: AutoReferenceEvidence | None = None
    if include_auto_references:
        auto_ev = AutoReferenceEvidence.model_validate(
            {
                "schema_version": "auto-reference-evidence-v1",
                "trigger": "on_vlm_mismatch",
                "ledger_sha256": ledger.sha256,
                "destination": "local",
                "bundle_id": built.bundle.bundle_id,
                "bundle_sha256": built.bundle.bundle_sha256,
                "threshold_set_digest": built.bundle.threshold_set_digest,
                "request_sha256": built.bundle.request_sha256,
                "keywords": [
                    {
                        "keyword_id": "K1",
                        "requirement_id": req_id,
                        "query": "a hat",
                        "stated_attributes": (),
                        "stated_facets": (),
                        "facet_constraint": "facet_unconstrained",
                        "resolution": "matched",
                        "audit_verdict": "absent",
                        "reference_consistency": "consistent",
                        "decision": "reference_edit",
                        "decision_reason": "covered_edit",
                        "edit_ids": (edit_id,),
                    }
                ],
                "excluded": (),
                "retrieval_failure": None,
                "audit_calls": 0,
                "audit_response_sha256s": (),
                "placement_response_sha256s": (reply_sha,),
                "plan_synthesis": None,
                "model_text_reading": reading.model_dump(mode="python"),
                "cap_reasons": (),
            }
        )
        raw["auto_references"] = auto_ev.model_dump(mode="json")
    raw["placement_receipt"] = receipt_obj.model_dump(mode="json")
    raw["placement_response_sha256s"] = [reply_sha]
    raw["placement_answerers"] = [model_id]
    minted.store.add_artifact(
        minted.job_id,
        CorrectionArtifactKind.PLANNING_EVIDENCE,
        "application/json",
        json.dumps(raw, separators=(",", ":"), ensure_ascii=False).encode("utf-8"),
    )
    minted.outcome = PreEditorOutcome.model_construct(
        status=PreEditorStatus.NEEDS_REVIEW,
        placement_proposal=evidence,
        ledger=ledger,
        auto_references=auto_ev,
        review_bundle=None,
        reason_codes=(),
        placement_receipt=receipt_obj,
        placement_answerers=(model_id,),
        placement_response_sha256s=(reply_sha,),
    )
    correction = resolved.settings.correction
    assert correction is not None
    minted.runtime._automatic_placement_acceptor = lambda settled, stopped: (
        accept_automatic_placement(
            store=minted.store,
            registry=minted.registry,
            request=request,
            job=settled,
            outcome=stopped,
            planning=resolved.settings.placement_planning,
            guard=resolved.settings.placement_semantic_guard,
            limits=correction.review.automatic_add,
            config_sha256=config_sha,
            service_id=SERVICE,
            capability_id=_capabilities().capability_id,
            editor_seed=correction.review.placement_editor_seed,
        )
    )
    return minted, built


@pytest.mark.asyncio
@pytest.mark.parametrize("provider", ["local", "claude"])
async def test_path_b_auto_reference_mint_and_material_resolution_succeed(
    tmp_path: Path,
    project_tmp: Path,
    project_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    provider: str,
) -> None:
    minted, built = _setup_auto_reference_minted(
        tmp_path, project_tmp, project_root, monkeypatch, provider=provider
    )
    try:
        settled = minted.settle()
        assert settled.state is CorrectionJobState.AWAITING_PLAN_REVIEW, (
            f"reason={settled.reason_code}"
        )
        result = minted.mint(SamDouble(count=1))
        assert result.service_ids == (SERVICE,)
        auth = minted.registry.resolve(
            result.authorization_ids[0], actor_id=minted.fx.proposal.parent_actor_id
        )
        material = minted.registry.auto_reference_material(auth)
        assert material is not None and material.bundle is not None
        assert material.bundle.bundle_sha256 == built.bundle.bundle_sha256
        assert set(material.blobs) == set(built.blobs)
    finally:
        await minted.runtime.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("picture_record", ["older", "changed", "unproven-reply"])
async def test_a_cloud_placement_without_proven_pictures_is_not_selected(
    tmp_path: Path,
    project_tmp: Path,
    project_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    picture_record: str,
) -> None:
    minted, _ = _setup_auto_reference_minted(
        tmp_path,
        project_tmp,
        project_root,
        monkeypatch,
        provider="claude",
        picture_record=picture_record,
    )
    try:
        settled = minted.settle()
        assert settled.state is CorrectionJobState.FAILED
        assert settled.reason_code == "automatic_add_proposal_invalid"
    finally:
        await minted.runtime.close()


@pytest.mark.asyncio
async def test_the_mint_itself_refuses_a_stored_reply_without_its_picture_proof(
    tmp_path: Path, project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    minted, _ = _setup_auto_reference_minted(
        tmp_path,
        project_tmp,
        project_root,
        monkeypatch,
        provider="claude",
        picture_record="unproven-reply",
    )
    try:
        with monkeypatch.context() as selection:
            # Lifted while the job settles only, so the refusal below comes from the mint.
            for earlier in ("automatic_placement", "reviewed_authorizations"):
                selection.setattr(
                    f"image_correction.{earlier}.verify_placement_pictures", lambda *_: None
                )
            assert minted.settle().state is CorrectionJobState.AWAITING_PLAN_REVIEW
        with pytest.raises(AutomaticRefusal) as raised:
            minted.mint(SamDouble(count=1))
        assert raised.value.gate_id == "G36"
    finally:
        await minted.runtime.close()


@pytest.mark.asyncio
async def test_attack_04_missing_or_purged_auto_ref_artifacts_refuse_mint_and_material(
    tmp_path: Path, project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    missing_reply, _ = _setup_auto_reference_minted(
        tmp_path / "missing-reply",
        project_tmp,
        project_root,
        monkeypatch,
        store_reply=False,
    )
    try:
        settled = missing_reply.settle()
        assert settled.state is CorrectionJobState.FAILED
        assert settled.reason_code == "automatic_add_proposal_invalid"
    finally:
        await missing_reply.runtime.close()

    # An auto-reference-reply/ locator without auto_references in PLANNING_EVIDENCE refuses G36.
    no_auto_ref, _ = _setup_auto_reference_minted(
        tmp_path / "no-auto-ref",
        project_tmp,
        project_root,
        monkeypatch,
        include_auto_references=False,
    )
    try:
        no_auto_ref.settle()
        with pytest.raises(AutomaticRefusal) as raised_plain:
            no_auto_ref.mint(SamDouble(count=1))
        assert raised_plain.value.gate_id == "G36"
    finally:
        await no_auto_ref.runtime.close()

    oversized_reply, _ = _setup_auto_reference_minted(
        tmp_path / "oversized-reply",
        project_tmp,
        project_root,
        monkeypatch,
    )
    try:
        oversized_reply.settle()
        payload = oversized_reply.resolved.settings.model_dump(mode="python")
        payload["vision"]["max_response_bytes"] = 8
        tighter = resolve_runtime_settings(RuntimeSettings.model_validate(payload), project_root)
        oversized_reply.composition = CorrectionProductionComposition(
            FastAPI(),
            oversized_reply.runtime,
            ReviewedExecutionRegistry(
                oversized_reply.store, config_sha256=oversized_reply.config, resolved=tighter
            ),
            tighter,
            {SERVICE: _capabilities().capability_id},
        )
        with pytest.raises(AutomaticRefusal) as raised:
            oversized_reply.mint(SamDouble(count=1))
        assert raised.value.gate_id == "G36"
    finally:
        await oversized_reply.runtime.close()

    purged_job, _ = _setup_auto_reference_minted(
        tmp_path / "purged",
        project_tmp,
        project_root,
        monkeypatch,
    )
    try:
        purged_job.settle()
        result = purged_job.mint(SamDouble(count=1))
        auth = purged_job.registry.resolve(
            result.authorization_ids[0], actor_id=purged_job.fx.proposal.parent_actor_id
        )
        purge_and_report(purged_job.store, purged_job.job_id, reason="job_ended")
        with pytest.raises(ReviewedAuthorizationError):
            purged_job.registry.auto_reference_material(auth)
    finally:
        await purged_job.runtime.close()

    missing_bundle, _ = _setup_auto_reference_minted(
        tmp_path / "missing-bundle",
        project_tmp,
        project_root,
        monkeypatch,
        store_bundle_artifacts=False,
    )
    try:
        missing_bundle.settle()
        result = missing_bundle.mint(SamDouble(count=1))
        auth = missing_bundle.registry.resolve(
            result.authorization_ids[0], actor_id=missing_bundle.fx.proposal.parent_actor_id
        )
        with pytest.raises(ReviewedAuthorizationError):
            missing_bundle.registry.auto_reference_material(auth)
    finally:
        await missing_bundle.runtime.close()

    f4_job, _ = _setup_auto_reference_minted(
        tmp_path / "f4-isolation",
        project_tmp,
        project_root,
        monkeypatch,
    )
    try:
        f4_job.settle()
        f4_job.mint(SamDouble(count=1))
        assert f4_job.store.placement_for_child(f4_job.job_id) is None
        kinds = f4_job.kinds()
        assert CorrectionArtifactKind.PLACEMENT_PROPOSAL not in kinds
        assert CorrectionArtifactKind.PLACEMENT_ATTESTATION not in kinds
        person = object.__new__(HumanPlanReview)
        for name, value in (
            ("reviewer_id", "human-operator"),
            ("authorization_id", "human-auth-1"),
            ("job_id", f4_job.job_id),
        ):
            object.__setattr__(person, name, value)
        with pytest.raises(OperatorReviewError, match="accepts only the automatic mint"):
            register_human_reviewed_plan(f4_job.composition, person, evaluated_at=datetime.now(UTC))
    finally:
        await f4_job.runtime.close()
