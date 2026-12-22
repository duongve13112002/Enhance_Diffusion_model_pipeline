"""R-193/R-190/R-163: how the runtime and coordinator treat an automatic ADD job.

The acceptor is a labelled double (its real behaviour is tested in
``test_automatic_add_record.py``); the job store, runtime settle path and candidate
coordinator are the real implementations.
"""

from __future__ import annotations

import hashlib
import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from image_correction.automatic_placement import REASON_COUNT_MISMATCH, REASON_PROTECTED_OVERLAP
from image_correction.automatic_review import AutomaticRefusal
from image_correction.candidate_coordinator import (
    PLACEMENT_FALLBACK_NOT_APPLICABLE,
    PLACEMENT_FINAL_COUNT_REQUIRED,
)
from image_correction.correction_gate import PreEditorStatus
from image_correction.correction_jobs import CorrectionArtifactKind, CorrectionJobState
from image_correction.correction_runtime import CorrectionRuntimeError
from tests.unit import test_missing_object_placement as mp
from tests.unit.test_automatic_add_record import automatic_job
from tests.unit.test_automatic_coordinator import build
from tests.unit.test_automatic_dispatch import automatic_runtime
from tests.unit.test_automatic_mode import disposition
from tests.unit.test_candidate_coordinator import job_store
from tests.unit.test_correction_runtime import png_bytes, request

HUMAN_STATES = frozenset(
    {
        CorrectionJobState.NEEDS_REVIEW,
        CorrectionJobState.AWAITING_ROUTE_AUTHORIZATION,
        CorrectionJobState.AWAITING_CANDIDATE_REVIEW,
    }
)


def planning_job(runtime: Any, key: str) -> Any:
    source = png_bytes()
    submission = runtime.submit(
        request(source),
        actor_id="actor-1",
        source_bytes=source,
        source_media_type="image/png",
        reference_bundle=None,
        idempotency_key=key,
        evaluated_at=datetime.now(UTC),
    )
    return runtime.store.transition(
        submission.job.job_id,
        CorrectionJobState.PLANNING,
        expected_etag=submission.job.etag,
    )


def needs_review_outcome() -> Any:
    return SimpleNamespace(
        status=PreEditorStatus.NEEDS_REVIEW,
        placement_proposal=object(),
        review_bundle=None,
        reason_codes=(),
    )


@pytest.mark.asyncio
async def test_a_refused_selection_ends_terminal_with_its_own_reason(project_tmp: Path) -> None:
    runtime = automatic_runtime(project_tmp, [])

    def refuse(_job: Any, _outcome: Any) -> Any:
        raise AutomaticRefusal("G02", REASON_COUNT_MISMATCH)

    runtime._automatic_placement_acceptor = refuse
    job = planning_job(runtime, "add-refused")
    settled = runtime._settle_planning_outcome(
        job.job_id, needs_review_outcome(), generation_leg=False
    )
    assert settled.state is CorrectionJobState.FAILED
    assert settled.reason_code == REASON_COUNT_MISMATCH
    assert disposition(runtime.store, job.job_id)["gate_id"] == "G02"
    assert settled.state not in HUMAN_STATES
    await runtime.close()


@pytest.mark.asyncio
async def test_an_accepted_selection_stores_the_bundle_and_awaits_the_mint(
    project_tmp: Path, tmp_path: Path
) -> None:
    runtime = automatic_runtime(project_tmp, [])
    bundle = automatic_job(tmp_path).accept()
    runtime._automatic_placement_acceptor = lambda _job, _outcome: bundle
    job = planning_job(runtime, "add-accepted")
    settled = runtime._settle_planning_outcome(
        job.job_id, needs_review_outcome(), generation_leg=False
    )
    assert settled.state is CorrectionJobState.AWAITING_PLAN_REVIEW
    stored = [
        item
        for item in runtime.store.artifacts_for_job(job.job_id)
        if item.kind is CorrectionArtifactKind.PLAN_REVIEW_BUNDLE
    ]
    assert len(stored) == 1
    assert stored[0].sha256 == hashlib.sha256(bundle.model_dump_json().encode()).hexdigest()
    await runtime.close()


@pytest.mark.asyncio
async def test_an_acceptor_that_returns_something_else_is_a_runtime_error(
    project_tmp: Path,
) -> None:
    runtime = automatic_runtime(project_tmp, [])
    runtime._automatic_placement_acceptor = lambda _job, _outcome: object()
    job = planning_job(runtime, "add-invalid")
    with pytest.raises(CorrectionRuntimeError):
        runtime._settle_planning_outcome(job.job_id, needs_review_outcome(), generation_leg=False)
    await runtime.close()


@pytest.mark.asyncio
async def test_a_stop_without_a_proposal_keeps_the_planner_reason(project_tmp: Path) -> None:
    runtime = automatic_runtime(project_tmp, [])
    runtime._automatic_placement_acceptor = lambda _job, _outcome: pytest.fail("no proposal")
    job = planning_job(runtime, "add-no-proposal")
    outcome = SimpleNamespace(
        status=PreEditorStatus.NEEDS_REVIEW,
        placement_proposal=None,
        review_bundle=None,
        reason_codes=(REASON_PROTECTED_OVERLAP,),
        ledger=None,
        # Decision 1048: the in-process path A refusal (none: the key is off here).
        dispatch_refusal=None,
    )
    settled = runtime._settle_planning_outcome(job.job_id, outcome, generation_leg=False)
    assert settled.state is CorrectionJobState.FAILED
    assert disposition(runtime.store, job.job_id)["gate_id"] == "G01"
    await runtime.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("state", "observed"),
    [(CorrectionJobState.COMPLETED_UNVERIFIED, 1), (CorrectionJobState.COMPLETED, 0)],
)
async def test_the_terminal_observer_sees_only_unverified_completions(
    project_tmp: Path, state: CorrectionJobState, observed: int
) -> None:
    runtime = automatic_runtime(project_tmp, [])
    seen: list[str] = []
    runtime._terminal_observer = lambda job: seen.append(job.job_id)
    fake = SimpleNamespace(job_id="job-1", state=state)

    async def done(_job_id: str, *, expected_etag: str) -> Any:
        return fake

    runtime._run_candidates = done
    result = await runtime.run_candidates("job-1", expected_etag="etag")
    assert result is fake
    assert len(seen) == observed
    await runtime.close()


@pytest.mark.asyncio
async def test_a_failing_observer_never_changes_the_settled_job(
    project_tmp: Path, caplog: pytest.LogCaptureFixture
) -> None:
    runtime = automatic_runtime(project_tmp, [])

    def broken(_job: Any) -> None:
        raise OSError("disk gone")

    runtime._terminal_observer = broken
    fake = SimpleNamespace(job_id="job-1", state=CorrectionJobState.COMPLETED_UNVERIFIED)

    async def done(_job_id: str, *, expected_etag: str) -> Any:
        return fake

    runtime._run_candidates = done
    with caplog.at_level(logging.ERROR):
        result = await runtime.run_candidates("job-1", expected_etag="etag")
    assert result is fake
    assert any(r.getMessage() == "terminal_observer_failed" for r in caplog.records)
    await runtime.close()


def add_placement_record(store: Any, job_id: str) -> None:
    store.add_artifact(
        job_id,
        CorrectionArtifactKind.AUTOMATIC_PLACEMENT,
        "application/json",
        b"{}",
    )


@pytest.mark.asyncio
async def test_an_automatic_placement_job_runs_one_route_and_ends_unverified(
    project_tmp: Path,
) -> None:
    store = job_store(project_tmp)
    job, coordinator, calls = build(store, "auto-add-two-routes", ("passed", "passed"))
    add_placement_record(store, job.job_id)
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert final.state is CorrectionJobState.COMPLETED_UNVERIFIED
    assert final.reason_code == PLACEMENT_FINAL_COUNT_REQUIRED
    assert calls == ["route0"]
    assert disposition(store, job.job_id)["passed_automated_checks"] is False


@pytest.mark.asyncio
async def test_the_same_job_without_a_placement_record_may_pass(project_tmp: Path) -> None:
    store = job_store(project_tmp)
    job, coordinator, calls = build(store, "auto-plain", ("passed",))
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert final.state is CorrectionJobState.COMPLETED
    assert calls == ["route0"]


@pytest.mark.asyncio
async def test_a_placement_job_exhausting_its_route_ends_terminal_not_in_review(
    project_tmp: Path,
) -> None:
    store = job_store(project_tmp)
    job, coordinator, calls = build(store, "auto-add-technical", ("technical_failure", "passed"))
    add_placement_record(store, job.job_id)
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert final.state is CorrectionJobState.FAILED
    assert calls == ["route0"]
    assert final.state not in HUMAN_STATES


def event_reasons(store: Any, job_id: str, to_state: CorrectionJobState) -> list[str | None]:
    """Reason codes of one state's timeline events (test-only SQL read)."""

    with store._connection() as connection:
        rows = connection.execute(
            "SELECT reason_code FROM correction_events WHERE job_id = ? AND to_state = ? "
            "ORDER BY job_version",
            (job_id, to_state.value),
        ).fetchall()
    return [row[0] for row in rows]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("kinds", "state"),
    [
        (("technical_failure", "passed"), CorrectionJobState.FAILED),
        (("passed", "passed", "passed"), CorrectionJobState.COMPLETED_UNVERIFIED),
        (("unsupported", "passed"), CorrectionJobState.FAILED),
    ],
)
async def test_a_configured_fallback_on_a_placement_job_is_skipped_by_name(
    project_tmp: Path, kinds: tuple[str, ...], state: CorrectionJobState
) -> None:
    # RR1: the fallback routes never run, and the timeline and disposition both say why.
    store = job_store(project_tmp)
    job, coordinator, calls = build(store, f"auto-add-fallback-{len(kinds)}-{kinds[0]}", kinds)
    add_placement_record(store, job.job_id)
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert final.state is state
    assert calls == ([] if kinds[0] == "unsupported" else ["route0"])
    assert event_reasons(store, job.job_id, CorrectionJobState.CANDIDATE_RUNNING) == [
        PLACEMENT_FALLBACK_NOT_APPLICABLE
    ]
    assert PLACEMENT_FALLBACK_NOT_APPLICABLE in disposition(store, job.job_id)["reason_codes"]


@pytest.mark.asyncio
@pytest.mark.parametrize("placement", [True, False])
async def test_no_fallback_note_without_a_fallback_or_a_placement(
    project_tmp: Path, placement: bool
) -> None:
    # One configured route has nothing to skip; a plain job may use every fallback.
    store = job_store(project_tmp)
    kinds = ("technical_failure",) if placement else ("technical_failure", "technical_failure")
    job, coordinator, calls = build(store, f"auto-no-note-{placement}", kinds)
    if placement:
        add_placement_record(store, job.job_id)
    await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert calls == [f"route{index}" for index in range(len(kinds))]
    assert set(event_reasons(store, job.job_id, CorrectionJobState.CANDIDATE_RUNNING)) == {None}
    assert PLACEMENT_FALLBACK_NOT_APPLICABLE not in disposition(store, job.job_id)["reason_codes"]


def _tagged_a3_fixture() -> Any:
    """Copy ``placement_fixture('A3')`` with ``change_kind='object_add'`` for gated runtimes."""
    import json
    from dataclasses import replace

    from image_correction.audit_plan import AuditPlan, AuditPlanValidationContext
    from image_correction.audit_service import QwenAuditExecutionReceipt
    from image_correction.automatic_placement import planning_readings
    from image_correction.change_kinds import ChangeKind
    from image_correction.correction_gate import PreEditorOutcome, PreEditorStatus
    from image_correction.evaluation_replay import canonical_plan_sha256
    from image_correction.observation_audit import (
        PlacementOutcome,
        PlacementProposalEvidence,
        assemble_audit_plan,
        finalize_placements,
        parse_placement_reply,
        placement_proposal_groups,
        validate_placement,
    )
    from image_correction.reviewed_placement import PendingPlacementEvidence, data_plan_sha256
    from tests.unit.reviewed_placement_fixtures import placement_fixture

    fx = placement_fixture("A3")
    req0 = fx.proposal.ledger.requirements[0].model_copy(
        update={"change_kind": ChangeKind.OBJECT_ADD}
    )
    ledger = fx.proposal.ledger.model_copy(update={"requirements": (req0,)})
    verdicts, edits = planning_readings(fx.proposal.ledger, fx.proposal.evidence)
    reply_payload = dict(fx.proposal.evidence.reply_payload)
    limits = replace(mp.LIMITS, max_placements_per_audit=1)
    groups = placement_proposal_groups(
        ledger=ledger,
        verdicts=verdicts,
        proposals=edits,
        policy=fx.proposal.parent_request.policy,
        limits=limits,
    )
    (group,) = groups.groups
    parsed = parse_placement_reply(ledger, group, limits, dict(reply_payload))
    decision = validate_placement(
        ledger, group, parsed, limits, original_prompt=fx.proposal.parent_request.original_prompt
    )
    candidate = assemble_audit_plan(
        ledger=ledger,
        verdicts=verdicts,
        proposals=edits,
        placements=finalize_placements(
            groups, (decision,), limits, original_prompt=fx.proposal.parent_request.original_prompt
        ),
    )
    evidence = PendingPlacementEvidence.from_execution(
        PlacementProposalEvidence(verdicts, edits, (dict(reply_payload),), candidate)
    )
    stopped = AuditPlan.validate_payload(
        assemble_audit_plan(
            ledger=ledger, verdicts=verdicts, proposals=edits, placements=PlacementOutcome()
        ),
        context=AuditPlanValidationContext(
            original_prompt=fx.proposal.parent_request.original_prompt,
            policy=fx.proposal.parent_request.policy,
        ),
    )
    raw = json.loads(fx.stopped_evidence_bytes)
    receipt = QwenAuditExecutionReceipt.model_validate(raw["placement_receipt"]).model_copy(
        update={"plan_sha256": canonical_plan_sha256(stopped)}
    )
    stopped_bytes = (
        PreEditorOutcome(
            status=PreEditorStatus.NEEDS_REVIEW,
            reason_codes=("placement_acceptance_required",),
            request_id=fx.proposal.parent_request.request_id,
            ledger_sha256=ledger.sha256,
            ledger=ledger,
            audit_plan_sha256=canonical_plan_sha256(stopped),
            placement_proposal=evidence,
            placement_receipt=receipt,
            placement_prompt_sha256="b" * 64,
            placement_response_sha256s=(raw["placement_response_sha256s"][0],),
        )
        .model_dump_json()
        .encode("utf-8")
    )
    proposal = fx.proposal.model_copy(
        update={
            "planning_evidence_sha256": hashlib.sha256(stopped_bytes).hexdigest(),
            "stopped_plan_sha256": canonical_plan_sha256(stopped),
            "ledger": ledger,
            "evidence": evidence,
            "plan_payload": candidate,
            "plan_sha256": data_plan_sha256(candidate),
        }
    )
    return replace(fx, proposal=proposal, stopped_evidence_bytes=stopped_bytes)


@pytest.mark.asyncio
async def test_attack_06_replan_route_k_preserves_auto_references_and_rereads_boxes(
    project_tmp: Path, project_root: Path
) -> None:
    import json
    from contextlib import contextmanager
    from dataclasses import replace

    from image_correction.audit_plan import AuditPlanValidationContext, PlacementPlanData
    from image_correction.audit_service import QwenAuditExecutionReceipt, QwenAuditService
    from image_correction.auto_reference_artifacts import StoredReply, store_replies
    from image_correction.auto_reference_evidence import AutoReferenceEvidence
    from image_correction.auto_reference_synthesis import canonical_sha256
    from image_correction.automatic_placement import (
        REASON_PROPOSAL_INVALID,
        accept_automatic_placement,
        decode_record,
        replan_artifacts,
    )
    from image_correction.config import (
        RuntimeSettings,
        load_runtime_settings,
        resolve_runtime_settings,
    )
    from image_correction.correction_gate import PreEditorOutcome, PreEditorStatus
    from image_correction.correction_production import _replan_automatic_placement
    from image_correction.correction_runtime import correction_request_sha256
    from image_correction.qwen_client import OwnedRawResponse, QwenValidatedResult
    from image_correction.reviewed_authorizations import (
        ReviewedExecutionRegistry,
        runtime_config_sha256,
    )
    from image_correction.vlm_prompts import VlmPromptRenderer
    from tests.support.model_text import (
        configured_clear_reader,
        enable_fixture_reader,
        fixture_plan_reading,
    )
    from tests.unit.auto_reference_doubles import Ref, build_bundle
    from tests.unit.reviewed_placement_fixtures import TEST_GUARD

    fx = _tagged_a3_fixture()
    raw_cfg = load_runtime_settings("configs/dev.yaml", project_root).settings.model_dump(
        mode="python"
    )
    raw_cfg["placement_planning"] = fx.proposal.placement_settings.model_dump(mode="python")
    raw_cfg["placement_semantic_guard"] = TEST_GUARD.model_dump(mode="python")
    raw_cfg["correction"]["candidate_policy"]["fallback_service_ids"] = ["sdxl-images-edit"]
    raw_cfg["correction"]["review"]["automatic_add"]["placement_fallback"] = "replan"
    enable_fixture_reader(raw_cfg)
    routes = [
        *raw_cfg["correction"]["candidate_policy"]["ordered_service_ids"],
        *raw_cfg["correction"]["candidate_policy"]["fallback_service_ids"],
    ]
    assert len(routes) >= 2
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(raw_cfg), project_tmp)
    correction = resolved.settings.correction
    assert correction is not None
    review = correction.review
    assert review is not None
    planner_cfg = resolved.settings.requirement_planner
    assert planner_cfg is not None
    config_sha = runtime_config_sha256(resolved)
    runtime = automatic_runtime(project_tmp, [])
    runtime.change_kind_ceiling = resolved.settings.policy.change_kind_ceiling
    try:
        store = runtime.store
        registry = ReviewedExecutionRegistry(store, config_sha256=config_sha, resolved=resolved)

        def setup_replan_job(suffix: str) -> tuple[Any, Any, Any]:
            job_id = f"{fx.proposal.parent_job_id}-{suffix}"
            request_obj = fx.proposal.parent_request.model_copy(
                update={"request_id": job_id, "output_dir": f"runs/{job_id}"}
            )
            req_sha = correction_request_sha256(
                request_obj, source_bytes=fx.source_bytes, reference_bundle=None
            )
            job, _ = store.create_job(
                job_id,
                actor_id=fx.proposal.parent_actor_id,
                idempotency_key=f"atk-06-{suffix}",
                request_sha256=req_sha,
                candidate_review_mode="automatic",
                deadline_at=datetime.now(UTC) + timedelta(minutes=5),
            )
            for state in (CorrectionJobState.QUEUED, CorrectionJobState.PLANNING):
                job = store.transition(job.job_id, state, expected_etag=job.etag)
            run_dir = project_tmp / request_obj.output_dir
            run_dir.mkdir(parents=True, exist_ok=True)
            (run_dir / "source.png").write_bytes(fx.source_bytes)
            store.add_artifact(
                job.job_id,
                CorrectionArtifactKind.REQUEST,
                "application/json",
                request_obj.model_dump_json().encode("utf-8"),
            )
            store.add_artifact(
                job.job_id,
                CorrectionArtifactKind.SOURCE_IMAGE,
                fx.proposal.source_media_type,
                fx.source_bytes,
            )
            evidence = fx.proposal.evidence
            ledger = fx.proposal.ledger
            req_id = ledger.requirements[0].id
            built = build_bundle(
                [(req_id, "a hat", [Ref("hat-1", raw=0.9)])],
                job_id=job.job_id,
                ledger_sha256=ledger.sha256,
                frozen_at=datetime.now(UTC),
                max_age_seconds=3600,
            )
            store.add_artifact(
                job.job_id,
                CorrectionArtifactKind.AUTO_REFERENCE_BUNDLE,
                "application/json",
                built.bundle_bytes,
            )
            for blob in built.blobs.values():
                store.add_artifact(
                    job.job_id, CorrectionArtifactKind.AUTO_REFERENCE_IMAGE, "image/png", blob
                )
            reply_text = json.dumps(evidence.reply_payload)
            reply_sha = hashlib.sha256(reply_text.encode("utf-8")).hexdigest()
            store_replies(store, job.job_id, (StoredReply("placement", reply_sha, reply_text),))
            data0 = PlacementPlanData.validate_payload(
                evidence.candidate_plan_payload,
                context=AuditPlanValidationContext(
                    original_prompt=request_obj.original_prompt, policy=request_obj.policy
                ),
            )
            reading0 = fixture_plan_reading(
                data0,
                {data0.edits[0].id: [req_id]},
                original=request_obj.original_prompt,
                roster=(request_obj.source_sha256, *built.blobs.keys()),
                resolved=resolved,
                allow_cloud=False,
            )
            raw0 = json.loads(fx.stopped_evidence_bytes)
            receipt0 = QwenAuditExecutionReceipt.model_validate(
                raw0["placement_receipt"]
            ).model_copy(update={"request_id": job.job_id})
            raw0["placement_receipt"] = receipt0.model_dump(mode="json")
            auto0 = AutoReferenceEvidence.model_validate(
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
                            "edit_ids": (data0.edits[0].id,),
                        }
                    ],
                    "excluded": (),
                    "retrieval_failure": None,
                    "audit_calls": 0,
                    "audit_response_sha256s": (),
                    "placement_response_sha256s": (reply_sha,),
                    "plan_synthesis": None,
                    "model_text_reading": reading0.model_dump(mode="python"),
                    "cap_reasons": (),
                }
            )
            raw0["auto_references"] = auto0.model_dump(mode="json")
            raw0["placement_answerers"] = ["qwen35-2b"]
            raw0_bytes = json.dumps(raw0, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
            store.add_artifact(
                job.job_id,
                CorrectionArtifactKind.PLANNING_EVIDENCE,
                "application/json",
                raw0_bytes,
            )
            bundle0 = accept_automatic_placement(
                store=store,
                registry=registry,
                request=request_obj,
                job=job,
                outcome=PreEditorOutcome.model_construct(
                    status=PreEditorStatus.NEEDS_REVIEW,
                    placement_proposal=evidence,
                    ledger=ledger,
                    auto_references=auto0,
                    placement_receipt=receipt0,
                    placement_answerers=("qwen35-2b",),
                ),
                planning=resolved.settings.placement_planning,
                guard=resolved.settings.placement_semantic_guard,
                limits=review.automatic_add,
                config_sha256=config_sha,
                service_id=routes[0],
                capability_id="cap-0",
                editor_seed=review.placement_editor_seed,
            )
            store.add_artifact(
                job.job_id,
                CorrectionArtifactKind.PLAN_REVIEW_BUNDLE,
                "application/json",
                bundle0.model_dump_json().encode("utf-8"),
            )
            job = store.transition(
                job.job_id, CorrectionJobState.AWAITING_PLAN_REVIEW, expected_etag=job.etag
            )
            job = store.transition(
                job.job_id, CorrectionJobState.CANDIDATE_QUEUED, expected_etag=job.etag
            )
            job = store.transition(
                job.job_id,
                CorrectionJobState.CANDIDATE_RUNNING,
                expected_etag=job.etag,
                candidate_index=0,
            )
            job = store.transition(
                job.job_id,
                CorrectionJobState.CANDIDATE_QUEUED,
                expected_etag=job.etag,
                candidate_index=1,
            )
            job = store.transition(
                job.job_id,
                CorrectionJobState.AWAITING_ROUTE_AUTHORIZATION,
                expected_etag=job.etag,
                reason_code="placement_replan_required",
                candidate_index=1,
            )
            return job, request_obj, reading0

        evidence = fx.proposal.evidence
        # Fake QwenClient returns route-1 boxes at a new position so plan_sha256 differs.
        route1_reply = {**dict(evidence.reply_payload), "new_boxes": [[100, 100, 400, 400]]}
        route1_content = json.dumps(route1_reply)
        route1_sha = hashlib.sha256(route1_content.encode("utf-8")).hexdigest()

        class FakeQwenClient:
            def request_validated(self, **kwargs: Any) -> Any:
                parsed = kwargs["validator"](route1_reply)
                return QwenValidatedResult(
                    value=parsed,
                    repaired=False,
                    raw_responses=(
                        OwnedRawResponse(
                            owner_run_id=kwargs["owner_run_id"],
                            stage=kwargs["prompt"].stage,
                            content=route1_content,
                            sha256=route1_sha,
                            utf8_bytes=len(route1_content.encode("utf-8")),
                            response_id=None,
                            model="qwen35-2b",
                            model_identity="qwen35-2b",
                            finish_reason="stop",
                        ),
                    ),
                )

        @contextmanager
        def fake_ctx() -> Any:
            yield FakeQwenClient()

        from image_correction.automatic_placement import placement_limits

        auditor = QwenAuditService(
            paths=resolved.project_paths,
            renderer=VlmPromptRenderer(project_root),
            client_context=fake_ctx,
            protocol="observation_first_v1",
            not_applicable_kinds=planner_cfg.audit_not_applicable_kinds,
            placement=replace(
                placement_limits(
                    resolved.settings.placement_planning,
                    resolved.settings.placement_semantic_guard,
                    automatic=True,
                ),
                planning_budget_seconds=120.0,
            ),
        )
        # Missing model_text_reader must refuse closed (G25) when route 1 boxes differ.
        job_fail, _, _ = setup_replan_job("no-reader")
        with pytest.raises(AutomaticRefusal) as no_reader_err:
            _replan_automatic_placement(
                resolved,
                runtime,
                registry,
                SimpleNamespace(auditor=auditor, model_text_reader=None),  # type: ignore[arg-type]
                config_sha,
                {routes[0]: "cap-0", routes[1]: "cap-1"},
                job_fail,
            )
        assert no_reader_err.value.gate_id == "G25"
        assert no_reader_err.value.reason_code == REASON_PROPOSAL_INVALID

        # Clean replan job with reader present:
        job_ok, request_ok, reading0 = setup_replan_job("ok")
        ok_runtime: Any = SimpleNamespace(
            auditor=auditor, model_text_reader=configured_clear_reader(resolved)
        )
        bundle1 = _replan_automatic_placement(
            resolved,
            runtime,
            registry,
            ok_runtime,
            config_sha,
            {routes[0]: "cap-0", routes[1]: "cap-1"},
            job_ok,
        )
        assert bundle1.auto_references is not None
        assert bundle1.auto_references.model_text_reading is not None
        assert bundle1.auto_references.model_text_reading.plan_sha256 != reading0.plan_sha256
        _, replan_rec_bytes = replan_artifacts(
            store, job_ok.job_id, route_index=1, service_id=routes[1]
        )
        rec1 = decode_record(replan_rec_bytes)
        assert rec1.auto_references_sha256 == canonical_sha256(
            bundle1.auto_references.model_dump(mode="json")
        )
        resolved1 = registry.resolve_placement(job_ok.job_id, actor_id=job_ok.actor_id)
        assert resolved1 is not None and resolved1.service_id == routes[1]
        binding1 = registry._stored_review_binding(
            job_ok.job_id,
            AuditPlanValidationContext(
                original_prompt=request_ok.original_prompt, policy=request_ok.policy
            ),
        )
        assert binding1["auto_references"] == bundle1.auto_references
    finally:
        await runtime.close()


@pytest.mark.asyncio
async def test_route_zero_reply_digest_mismatch_rejected_while_replan_route_k_passes(
    project_tmp: Path, project_root: Path
) -> None:
    """F3 regression: route-0 store receipt enforces digest equality while replan route 1 passes."""
    import json
    from contextlib import contextmanager
    from dataclasses import replace

    from image_correction.audit_plan import AuditPlanValidationContext, PlacementPlanData
    from image_correction.audit_service import QwenAuditExecutionReceipt, QwenAuditService
    from image_correction.auto_reference_artifacts import StoredReply, store_replies
    from image_correction.auto_reference_evidence import AutoReferenceEvidence
    from image_correction.automatic_placement import (
        REASON_PROPOSAL_INVALID,
        AutomaticPlacementError,
        AutomaticRefusal,
        _verify_auto_reference_placement_binding,
        accept_automatic_placement,
        decode_record,
        replan_artifacts,
    )
    from image_correction.config import (
        RuntimeSettings,
        load_runtime_settings,
        resolve_runtime_settings,
    )
    from image_correction.correction_gate import PreEditorOutcome, PreEditorStatus
    from image_correction.correction_production import _replan_automatic_placement
    from image_correction.correction_runtime import correction_request_sha256
    from image_correction.qwen_client import OwnedRawResponse, QwenValidatedResult
    from image_correction.reviewed_authorizations import (
        ReviewedExecutionRegistry,
        runtime_config_sha256,
    )
    from image_correction.vlm_prompts import VlmPromptRenderer
    from tests.support.model_text import (
        configured_clear_reader,
        enable_fixture_reader,
        fixture_plan_reading,
    )
    from tests.unit.auto_reference_doubles import Ref, build_bundle
    from tests.unit.reviewed_placement_fixtures import TEST_GUARD

    fx = _tagged_a3_fixture()
    raw_cfg = load_runtime_settings("configs/dev.yaml", project_root).settings.model_dump(
        mode="python"
    )
    raw_cfg["placement_planning"] = fx.proposal.placement_settings.model_dump(mode="python")
    raw_cfg["placement_semantic_guard"] = TEST_GUARD.model_dump(mode="python")
    raw_cfg["correction"]["candidate_policy"]["fallback_service_ids"] = ["sdxl-images-edit"]
    raw_cfg["correction"]["review"]["automatic_add"]["placement_fallback"] = "replan"
    enable_fixture_reader(raw_cfg)
    routes = [
        *raw_cfg["correction"]["candidate_policy"]["ordered_service_ids"],
        *raw_cfg["correction"]["candidate_policy"]["fallback_service_ids"],
    ]
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(raw_cfg), project_tmp)
    correction = resolved.settings.correction
    assert correction is not None
    review = correction.review
    assert review is not None
    planner_cfg = resolved.settings.requirement_planner
    assert planner_cfg is not None
    config_sha = runtime_config_sha256(resolved)
    runtime = automatic_runtime(project_tmp, [])
    runtime.change_kind_ceiling = resolved.settings.policy.change_kind_ceiling
    try:
        store = runtime.store
        registry = ReviewedExecutionRegistry(store, config_sha256=config_sha, resolved=resolved)
        evidence = fx.proposal.evidence
        ledger = fx.proposal.ledger
        req_id = ledger.requirements[0].id
        reply_text = json.dumps(evidence.reply_payload)
        reply_sha = hashlib.sha256(reply_text.encode("utf-8")).hexdigest()

        def make_job(
            suffix: str,
            *,
            auto_digests: tuple[str, ...],
            raw_digests: list[str],
        ) -> tuple[Any, Any, Any, Any, Any, Any]:
            job_id = f"{fx.proposal.parent_job_id}-f3-{suffix}"
            request_obj = fx.proposal.parent_request.model_copy(
                update={"request_id": job_id, "output_dir": f"runs/{job_id}"}
            )
            req_sha = correction_request_sha256(
                request_obj, source_bytes=fx.source_bytes, reference_bundle=None
            )
            job, _ = store.create_job(
                job_id,
                actor_id=fx.proposal.parent_actor_id,
                idempotency_key=f"f3-{suffix}",
                request_sha256=req_sha,
                candidate_review_mode="automatic",
                deadline_at=datetime.now(UTC) + timedelta(minutes=5),
            )
            for state in (CorrectionJobState.QUEUED, CorrectionJobState.PLANNING):
                job = store.transition(job.job_id, state, expected_etag=job.etag)
            run_dir = project_tmp / request_obj.output_dir
            run_dir.mkdir(parents=True, exist_ok=True)
            (run_dir / "source.png").write_bytes(fx.source_bytes)
            store.add_artifact(
                job.job_id,
                CorrectionArtifactKind.REQUEST,
                "application/json",
                request_obj.model_dump_json().encode("utf-8"),
            )
            store.add_artifact(
                job.job_id,
                CorrectionArtifactKind.SOURCE_IMAGE,
                fx.proposal.source_media_type,
                fx.source_bytes,
            )
            built = build_bundle(
                [(req_id, "a hat", [Ref("hat-1", raw=0.9)])],
                job_id=job.job_id,
                ledger_sha256=ledger.sha256,
                frozen_at=datetime.now(UTC),
                max_age_seconds=3600,
            )
            store.add_artifact(
                job.job_id,
                CorrectionArtifactKind.AUTO_REFERENCE_BUNDLE,
                "application/json",
                built.bundle_bytes,
            )
            for blob in built.blobs.values():
                store.add_artifact(
                    job.job_id, CorrectionArtifactKind.AUTO_REFERENCE_IMAGE, "image/png", blob
                )
            store_replies(store, job.job_id, (StoredReply("placement", reply_sha, reply_text),))
            data0 = PlacementPlanData.validate_payload(
                evidence.candidate_plan_payload,
                context=AuditPlanValidationContext(
                    original_prompt=request_obj.original_prompt, policy=request_obj.policy
                ),
            )
            reading0 = fixture_plan_reading(
                data0,
                {data0.edits[0].id: [req_id]},
                original=request_obj.original_prompt,
                roster=(request_obj.source_sha256, *built.blobs.keys()),
                resolved=resolved,
                allow_cloud=False,
            )
            raw0 = json.loads(fx.stopped_evidence_bytes)
            receipt0 = QwenAuditExecutionReceipt(
                request_id=job.job_id,
                source_sha256=request_obj.source_sha256,
                original_prompt_sha256=ledger.original_prompt_sha256,
                plan_sha256=fx.proposal.stopped_plan_sha256,
                model_id="qwen35-2b",
                response_stage="audit_plan",
                response_sha256=reply_sha,
                response_artifact_relative_path="auto-reference-reply/" + reply_sha,
            )
            raw0["placement_receipt"] = receipt0.model_dump(mode="json")
            raw0["placement_response_sha256s"] = list(raw_digests)
            raw0["placement_answerers"] = ["qwen35-2b"]
            auto0 = AutoReferenceEvidence.model_validate(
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
                            "edit_ids": (data0.edits[0].id,),
                        }
                    ],
                    "excluded": (),
                    "retrieval_failure": None,
                    "audit_calls": 0,
                    "audit_response_sha256s": (),
                    "placement_response_sha256s": auto_digests,
                    "plan_synthesis": None,
                    "model_text_reading": reading0.model_dump(mode="python"),
                    "cap_reasons": (),
                }
            )
            raw0["auto_references"] = auto0.model_dump(mode="json")
            raw0_bytes = json.dumps(raw0, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
            store.add_artifact(
                job.job_id,
                CorrectionArtifactKind.PLANNING_EVIDENCE,
                "application/json",
                raw0_bytes,
            )
            outcome0 = PreEditorOutcome.model_construct(
                status=PreEditorStatus.NEEDS_REVIEW,
                placement_proposal=evidence,
                ledger=ledger,
                auto_references=auto0,
                placement_receipt=receipt0,
                placement_answerers=("qwen35-2b",),
                placement_response_sha256s=tuple(raw_digests),
            )
            return job, request_obj, raw0, raw0_bytes, auto0, outcome0

        # Case 2 first produces a real validated CorrectionReviewBundle for Case 1 receipt checks.
        ok_job, ok_req, _, _, ok_auto, ok_outcome = make_job(
            "valid-replan", auto_digests=(reply_sha,), raw_digests=[reply_sha]
        )
        bundle0 = accept_automatic_placement(
            store=store,
            registry=registry,
            request=ok_req,
            job=ok_job,
            outcome=ok_outcome,
            planning=resolved.settings.placement_planning,
            guard=resolved.settings.placement_semantic_guard,
            limits=review.automatic_add,
            config_sha256=config_sha,
            service_id=routes[0],
            capability_id="cap-0",
            editor_seed=review.placement_editor_seed,
        )
        assert bundle0.auto_references == ok_auto
        assert registry.resolve_placement(ok_job.job_id, actor_id=ok_job.actor_id) is not None

        # Case 1: probe_01c (auto_references.placement_response_sha256s == ()) & mismatch rejected.
        for label, auto_digests, raw_digests in (
            ("empty-auto-digests", (), [reply_sha]),
            ("mismatched-digest", (reply_sha,), ["f" * 64]),
        ):
            bad_job, bad_req, _bad_raw, bad_bytes, bad_auto, bad_outcome = make_job(
                label, auto_digests=auto_digests, raw_digests=raw_digests
            )
            with pytest.raises(AutomaticPlacementError) as bind_err:
                _verify_auto_reference_placement_binding(
                    planning_bytes=bad_bytes,
                    request=bad_req,
                    ledger=ledger,
                    stopped_plan_sha256=fx.proposal.stopped_plan_sha256,
                    auto_references=bad_auto,
                )
            assert bind_err.value.reason_code == REASON_PROPOSAL_INVALID

            with pytest.raises(AutomaticRefusal) as accept_err:
                accept_automatic_placement(
                    store=store,
                    registry=registry,
                    request=bad_req,
                    job=bad_job,
                    outcome=bad_outcome,
                    planning=resolved.settings.placement_planning,
                    guard=resolved.settings.placement_semantic_guard,
                    limits=review.automatic_add,
                    config_sha256=config_sha,
                    service_id=routes[0],
                    capability_id="cap-0",
                    editor_seed=review.placement_editor_seed,
                )
            assert (accept_err.value.gate_id, accept_err.value.reason_code) == (
                "G02",
                REASON_PROPOSAL_INVALID,
            )
        store.add_artifact(
            ok_job.job_id,
            CorrectionArtifactKind.PLAN_REVIEW_BUNDLE,
            "application/json",
            bundle0.model_dump_json().encode("utf-8"),
        )
        ok_job = store.transition(
            ok_job.job_id, CorrectionJobState.AWAITING_PLAN_REVIEW, expected_etag=ok_job.etag
        )
        ok_job = store.transition(
            ok_job.job_id, CorrectionJobState.CANDIDATE_QUEUED, expected_etag=ok_job.etag
        )
        ok_job = store.transition(
            ok_job.job_id,
            CorrectionJobState.CANDIDATE_RUNNING,
            expected_etag=ok_job.etag,
            candidate_index=0,
        )
        ok_job = store.transition(
            ok_job.job_id,
            CorrectionJobState.CANDIDATE_QUEUED,
            expected_etag=ok_job.etag,
            candidate_index=1,
        )
        ok_job = store.transition(
            ok_job.job_id,
            CorrectionJobState.AWAITING_ROUTE_AUTHORIZATION,
            expected_etag=ok_job.etag,
            reason_code="placement_replan_required",
            candidate_index=1,
        )

        route1_reply = {**dict(evidence.reply_payload), "new_boxes": [[100, 100, 400, 400]]}
        route1_content = json.dumps(route1_reply)
        route1_sha = hashlib.sha256(route1_content.encode("utf-8")).hexdigest()

        class FakeRoute1Client:
            def request_validated(self, **kwargs: Any) -> Any:
                parsed = kwargs["validator"](route1_reply)
                return QwenValidatedResult(
                    value=parsed,
                    repaired=False,
                    raw_responses=(
                        OwnedRawResponse(
                            owner_run_id=kwargs["owner_run_id"],
                            stage=kwargs["prompt"].stage,
                            content=route1_content,
                            sha256=route1_sha,
                            utf8_bytes=len(route1_content.encode("utf-8")),
                            response_id=None,
                            model="qwen35-2b",
                            model_identity="qwen35-2b",
                            finish_reason="stop",
                        ),
                    ),
                )

        @contextmanager
        def fake_ctx() -> Any:
            yield FakeRoute1Client()

        from image_correction.automatic_placement import placement_limits

        auditor = QwenAuditService(
            paths=resolved.project_paths,
            renderer=VlmPromptRenderer(project_root),
            client_context=fake_ctx,
            protocol="observation_first_v1",
            not_applicable_kinds=planner_cfg.audit_not_applicable_kinds,
            placement=replace(
                placement_limits(
                    resolved.settings.placement_planning,
                    resolved.settings.placement_semantic_guard,
                    automatic=True,
                ),
                planning_budget_seconds=120.0,
            ),
        )
        req_runtime = SimpleNamespace(
            auditor=auditor,
            auto_references=None,
            model_text_reader=configured_clear_reader(resolved),
        )
        _replan_automatic_placement(
            resolved,
            runtime,
            registry,
            req_runtime,  # type: ignore[arg-type]
            config_sha,
            {service_id: f"cap-{index}" for index, service_id in enumerate(routes)},
            ok_job,
        )
        replan_bytes, replan_rec_bytes = replan_artifacts(
            store, ok_job.job_id, route_index=1, service_id=routes[1]
        )
        replan_raw = json.loads(replan_bytes)
        assert replan_raw["placement_response_sha256s"] == [route1_sha]
        assert replan_raw["auto_references"]["placement_response_sha256s"] == [reply_sha]
        assert route1_sha != reply_sha
        resolved1 = registry.resolve_placement(ok_job.job_id, actor_id=ok_job.actor_id)
        assert resolved1 is not None and resolved1.service_id == routes[1]
        assert resolved1.plan_sha256 != bundle0.audit_plan_sha256
        from image_correction.auto_reference_synthesis import canonical_sha256

        assert bundle0.auto_references is not None
        assert decode_record(replan_rec_bytes).auto_references_sha256 == canonical_sha256(
            replan_raw["auto_references"]
        )
    finally:
        await runtime.close()
