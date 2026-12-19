"""CPU-only review registration against a real durable planning test fixture."""

from __future__ import annotations

import asyncio
import json
import shutil
import sys
from argparse import Namespace
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import FrameType
from typing import Any, cast

import pytest
from fastapi import FastAPI
from test_correction_gate import ScriptedAuditor
from test_correction_runtime import (
    composed_runtime,
    gate_invocation,
    png_bytes,
    request,
    runtime_settings,
)
from test_support_assembly import _capabilities, _reference_binding

import image_correction.cli as cli_module
import image_correction.correction_review_operator as operator_module
from image_correction.audit_service import QwenAuditService
from image_correction.config import RuntimeSettings, load_runtime_settings, resolve_runtime_settings
from image_correction.correction_gate import CorrectionGateInvocation, CorrectionReviewBundle
from image_correction.correction_jobs import (
    CorrectionArtifactKind,
    CorrectionJobConflictError,
    CorrectionJobState,
)
from image_correction.correction_production import CorrectionProductionComposition
from image_correction.correction_review_operator import (
    HumanPlanReview,
    OperatorReviewError,
    parse_operator_review_decision,
    register_human_reviewed_plan,
)
from image_correction.paths import ProjectPaths
from image_correction.qwen_client import (
    LocalImageAttachment,
    QwenClient,
    qwen_client_config_from_settings,
)
from image_correction.references import BindingDecision
from image_correction.reviewed_authorizations import (
    ReviewedAuthorizationError,
    ReviewedExecutionRegistry,
    decode_reviewed_execution_authorization,
    encode_reviewed_execution_authorization,
    runtime_config_sha256,
)
from image_correction.sam3_contracts import SamProvenance
from image_correction.support_assembly import (
    CandidateApproval,
    SupportAssemblyEvidence,
    policy_sha256,
)
from image_correction.vlm_prompts import VlmPromptRenderer
from tests.conftest import _project_tmp_scope, _remove_project_tmp
from tests.support.model_ledger_fixtures import annotated_model_ledger
from tests.support.partial_off import without_partial_results
from tests.support.reviewed_fork_profile import bind_judge_readers
from tests.support.tracked_configs import copy_tracked_tree


def test_project_tmp_cleanup_is_deterministic_and_idempotent(tmp_path: Path) -> None:
    owned = tmp_path / "operator-scratch"
    owned.mkdir()
    (owned / "fixture.json").write_text("test-owned", encoding="utf-8")

    _remove_project_tmp(owned)
    _remove_project_tmp(owned)

    assert not owned.exists()


def test_project_tmp_scope_removes_its_directory_on_success_and_failure(tmp_path: Path) -> None:
    with _project_tmp_scope(tmp_path, "tests/unit/example.py::success") as owned:
        (owned / "fixture.json").write_text("test-owned", encoding="utf-8")
        assert owned.is_dir()
    assert not owned.exists()

    with (
        pytest.raises(RuntimeError, match="test body failed"),
        _project_tmp_scope(tmp_path, "tests/unit/example.py::failure") as failed,
    ):
        raise RuntimeError("test body failed")
    assert not failed.exists()
    assert list(tmp_path.iterdir()) == []


def _remove_test_run(run_dir: Path, expected_parent: Path) -> None:
    """Retain a test's primary failure while still reporting failed cleanup."""

    original_error = sys.exception()
    assert run_dir.parent == expected_parent
    try:
        shutil.rmtree(run_dir)
    except OSError as cleanup_error:
        if original_error is None:
            raise
        original_error.add_note(f"Test run cleanup failed: {type(cleanup_error).__name__}")


def _register_with_exception_location(args: Namespace) -> tuple[int, str | None]:
    """Observe exceptions swallowed by the CLI on this test's worker thread."""
    handler = cli_module._correction_review_register
    failure = None

    def trace(frame: FrameType, event: str, details: Any) -> Any:
        nonlocal failure
        if frame.f_code is not handler.__code__:
            return None
        if event == "exception":
            error_type, _, traceback = details
            while traceback.tb_next is not None:
                traceback = traceback.tb_next
            failure = (
                f"{error_type.__name__} at "
                f"{traceback.tb_frame.f_code.co_filename}:{traceback.tb_lineno}"
            )
        return trace

    previous = sys.gettrace()
    try:
        sys.settrace(trace)
        return handler(args), failure
    finally:
        sys.settrace(previous)


@pytest.mark.parametrize("primary_failure", [False, True])
def test_run_cleanup_preserves_the_primary_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, primary_failure: bool
) -> None:
    primary = AssertionError("test-owned primary assertion")
    cleanup = OSError("test-owned cleanup refusal")
    calls: list[Path] = []

    def denied(path: Path) -> None:
        calls.append(path)
        raise cleanup

    monkeypatch.setattr(shutil, "rmtree", denied)
    with pytest.raises(AssertionError if primary_failure else OSError) as caught:
        try:
            if primary_failure:
                raise primary
        finally:
            _remove_test_run(tmp_path / "owned-run", tmp_path)
    assert caught.value is (primary if primary_failure else cleanup)
    assert calls == [tmp_path / "owned-run"]
    if primary_failure:
        assert primary.__notes__ == ["Test run cleanup failed: OSError"]


def _resolved(project_root: Path, *, language_fields: dict[str, Any] | None = None):
    payload = load_runtime_settings("configs/dev.yaml", project_root).settings.model_dump(
        mode="python"
    )
    if language_fields is not None:
        # T-LANG-MODEL-FIRST: a labelled override of the planner's language-field profile (the
        # committed profiles keep ``off``); see ``tests/support/reviewed_fork_profile.py``.
        payload["requirement_planner"]["language_fields"] = language_fields
        bind_judge_readers(payload)
    payload["correction"]["service"]["support_timeout_seconds"] = 320.0
    # Decision 301d: the 20 s longer support stage comes out of the batched chain's passes
    # (2 passes x 2 windows x 5 s), so the dev candidate deadline still fits.
    payload["correction"]["edit_batching"]["pass_timeout_seconds"] = 265.0
    payload["correction"]["service"]["max_image_pixels"] = 1_024
    payload["correction"]["service"]["development_actor_id"] = "actor-1"
    # Operator review is exercised on the SDXL route; dev.yaml orders FLUX first (R2 WP3).
    payload["correction"]["candidate_policy"]["ordered_service_ids"] = ["sdxl-images-edit"]
    payload["vision"]["model_alias"] = "qwen-operator-test"
    # These tests exercise the person-reviewed operator path (reviewed forks, plan
    # registration); the committed dev profile is automatic, which refuses reviewed forks.
    review = payload["correction"]["review"]
    review["mode"] = "always_review"
    without_partial_results(payload)
    review.pop("automatic_protected_evidence", None)
    review.pop("automatic_global_pass", None)
    review.pop("automatic_plural_approval", None)
    review.pop("automatic_add", None)
    review.pop("automatic_count_removal", None)
    # Without automatic count reading one object kind is placed (I1, decision 282b).
    payload["placement_planning"]["max_placements_per_audit"] = 1
    return resolve_runtime_settings(RuntimeSettings.model_validate(payload), project_root)


def _test_qwen_auditor(
    project_root: Path,
    invocation: CorrectionGateInvocation,
    mutate: Callable[[dict[str, Any]], None] | None = None,
) -> QwenAuditService:
    ledger = annotated_model_ledger(invocation.planning.original_prompt)
    reviewed_fixture = ScriptedAuditor().audit(
        replace(invocation.audit, trusted_requirement_ledger=ledger)
    )
    encoded_plan = reviewed_fixture.plan.model_dump_json()
    if mutate is not None:
        # Test-only: a labelled variant of the scripted plan for the R3 I1 rows.
        variant = reviewed_fixture.plan.model_dump(mode="json")
        mutate(variant)
        encoded_plan = json.dumps(variant)

    class FakeTransport:
        def create_completion(self, **_kwargs: object) -> dict[str, object]:
            return {
                "id": "test-qwen-completion",
                "model": "qwen-operator-test",
                "choices": [{"finish_reason": "stop", "message": {"content": encoded_plan}}],
            }

        def close(self) -> None:
            pass

    def client_context() -> QwenClient:
        return QwenClient(
            project_root=project_root,
            config=qwen_client_config_from_settings(_resolved(project_root), stage="audit"),
            transport=FakeTransport(),
        )

    return QwenAuditService(
        paths=ProjectPaths(project_root),
        renderer=VlmPromptRenderer(project_root),
        client_context=client_context,
        protocol="full_audit_plan_v06",
    )


@pytest.mark.asyncio
async def test_operator_review_registers_only_current_exact_evidence(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Own every synthetic run in scratch; never mutate repository evidence.
    original_root = project_root
    project_root = project_tmp / "operator-project"
    project_root.mkdir()
    for directory in ("configs", "prompts"):
        copy_tracked_tree(original_root, project_root, directory)

    # The scratch project has no environment of its own. This test covers review
    # registration; the CLI's project-environment gate has separate contract tests.
    def require_test_environment(_resolved) -> None:
        assert sys.prefix != sys.base_prefix

    monkeypatch.setattr(cli_module, "_require_project_environment", require_test_environment)
    resolved = _resolved(project_root)
    config_hash = runtime_config_sha256(resolved)
    source = png_bytes()
    initial_request = request(source)
    correction_request = initial_request.model_copy(
        update={
            "policy": initial_request.policy.model_copy(update={"preservation_mode": "semantic"}),
            "output_dir": f"runs/operator-tests/{project_tmp.name}",
        }
    )
    invocation = gate_invocation(project_tmp, correction_request, source)
    run_source = project_root / correction_request.output_dir / "source.png"
    run_source.parent.mkdir(parents=True, exist_ok=True)
    run_source.write_bytes(source)
    invocation = replace(
        invocation,
        audit=replace(
            invocation.audit,
            source_image=LocalImageAttachment(
                invocation.audit.source_image.manifest,
                run_source,
            ),
        ),
    )
    auditor = _test_qwen_auditor(project_root, invocation)
    runtime = composed_runtime(project_tmp, auditor=cast(ScriptedAuditor, auditor))
    runtime._settings = replace(runtime_settings(), config_sha256=config_hash)
    submission = runtime.submit(
        correction_request,
        actor_id="actor-1",
        source_bytes=source,
        source_media_type="image/png",
        reference_bundle=None,
        idempotency_key="operator-submit",
        evaluated_at=datetime.now(UTC),
    )
    planned, outcome = await runtime.execute_planning(
        submission,
        invocation,
    )
    assert planned.state is CorrectionJobState.AWAITING_PLAN_REVIEW
    assert outcome is not None and isinstance(outcome.review_bundle, CorrectionReviewBundle)
    assert outcome.review_bundle.qwen_live_receipt is not None
    review = next(
        item
        for item in runtime.store.artifacts_for_job(planned.job_id)
        if item.kind is CorrectionArtifactKind.PLAN_REVIEW_BUNDLE
    )
    capability = _capabilities()
    monkeypatch.setattr(operator_module, "_load_route_capabilities", lambda *_: capability)
    registry = ReviewedExecutionRegistry(runtime.store, config_sha256=config_hash)
    composition = CorrectionProductionComposition(
        app=cast(FastAPI, object()),
        runtime=runtime,
        registry=registry,
        resolved=resolved,
        route_capability_ids={"sdxl-images-edit": capability.capability_id},
    )
    evidence = SupportAssemblyEvidence(
        evidence_id="operator-support-1",
        plan_sha256=outcome.review_bundle.audit_plan_sha256,
        source_image_id=correction_request.source_image_id,
        source_sha256=correction_request.source_sha256,
        config_sha256=config_hash,
        policy_sha256=policy_sha256(correction_request.policy),
        reviewed_by="reviewer-1",
        reviewed=True,
        frozen=True,
        accepted_candidates={
            "region-1": CandidateApproval(
                candidate_id="sam-candidate-1", sam_response_sha256="a" * 64
            )
        },
        protected_evidence_complete=True,
    )
    sam_identity = SamProvenance(
        tf32={
            "requested_allow_tf32": False,
            "cuda_matmul_allow_tf32": False,
            "cudnn_allow_tf32": False,
            "cuda_matmul_fp32_tf32": False,
            "cpu_mkldnn_untouched": True,
        },
        model_revision="3c879f39826c281e95690f02c7821c4de09afae7",
        transformers_version="5.17.0",
        device="cuda",
        dtype="bfloat16",
    )
    decision = HumanPlanReview(
        job_id=planned.job_id,
        actor_id="actor-1",
        reviewer_id="reviewer-1",
        expected_job_etag=planned.etag,
        expected_bundle_sha256=review.sha256,
        approved_plan_sha256=outcome.review_bundle.audit_plan_sha256,
        authorization_id="reviewed-operator-1",
        idempotency_key="register-operator-1",
        service_id="sdxl-images-edit",
        capability_id=capability.capability_id,
        reviewed_at=datetime.now(UTC),
        support_evidence=evidence,
        expected_sam_provenance=sam_identity,
        editor_seed=1729,
    )
    try:
        assert register_human_reviewed_plan(
            composition, decision, evaluated_at=datetime.now(UTC)
        ) == ("reviewed-operator-1", True)
        assert register_human_reviewed_plan(
            composition, decision, evaluated_at=datetime.now(UTC)
        ) == ("reviewed-operator-1", False)
        stored = registry.resolve(decision.authorization_id, actor_id=decision.actor_id)
        assert stored.visual_context.planner_provider_id == "local"
        assert stored is not None
        assert stored.support_request.editor_seed == 1729
        assert stored.support_request.sam_timeout_seconds == 320.0
        assert stored.support_request.max_image_pixels == 1_024
        assert stored.support_request.source_bytes == source
        assert stored.support_request.evidence is not None
        assert isinstance(
            stored.support_request.evidence.accepted_candidates["region-1"],
            CandidateApproval,
        )
        encoded = encode_reviewed_execution_authorization(stored)
        assert decode_reviewed_execution_authorization(encoded) == stored
        tampered = json.loads(encoded)
        candidates = tampered["support_request"]["evidence"]["accepted_candidates"]
        candidates["region-1"]["sam_response_sha256"] = "invalid"
        with pytest.raises(ReviewedAuthorizationError):
            decode_reviewed_execution_authorization(json.dumps(tampered).encode())

        altered = [
            replace(decision, expected_job_etag="a" * 64),
            replace(decision, expected_bundle_sha256="b" * 64),
            replace(decision, reviewed_at=review.created_at - timedelta(seconds=1)),
            replace(decision, approved_plan_sha256="b" * 64),
            replace(decision, actor_id="outsider"),
            replace(decision, service_id="other"),
            replace(decision, capability_id="other-capability"),
            replace(decision, expected_sam_provenance=None),
            replace(decision, support_evidence=replace(evidence, accepted_candidates={})),
            replace(
                decision,
                support_evidence=replace(evidence, config_sha256="b" * 64),
            ),
            replace(decision, support_evidence=replace(evidence, reviewed_by="outsider")),
            replace(
                decision,
                support_evidence=replace(evidence, protected_evidence_complete=False),
            ),
        ]
        for changed in altered:
            with pytest.raises(OperatorReviewError):
                register_human_reviewed_plan(composition, changed, evaluated_at=datetime.now(UTC))
        with pytest.raises(CorrectionJobConflictError, match="idempotency key"):
            register_human_reviewed_plan(
                composition,
                replace(decision, editor_seed=1730),
                evaluated_at=datetime.now(UTC),
            )
        decision_file_payload = {
            "schema_version": "correction-operator-review-v1",
            "reviewed_plan_confirmed": True,
            "support_scope_confirmed": True,
            "rights_confirmed": True,
            "job_id": decision.job_id,
            "actor_id": decision.actor_id,
            "reviewer_id": decision.reviewer_id,
            "expected_job_etag": decision.expected_job_etag,
            "expected_bundle_sha256": decision.expected_bundle_sha256,
            "approved_plan_sha256": decision.approved_plan_sha256,
            "authorization_id": decision.authorization_id,
            "idempotency_key": decision.idempotency_key,
            "service_id": decision.service_id,
            "capability_id": decision.capability_id,
            "reviewed_at": decision.reviewed_at.isoformat(),
            "support_evidence": {
                "evidence_id": evidence.evidence_id,
                "plan_sha256": evidence.plan_sha256,
                "source_image_id": evidence.source_image_id,
                "source_sha256": evidence.source_sha256,
                "config_sha256": evidence.config_sha256,
                "policy_sha256": evidence.policy_sha256,
                "reviewed_by": evidence.reviewed_by,
                "reviewed": True,
                "frozen": True,
                "accepted_candidates": {
                    "region-1": {
                        "candidate_id": "sam-candidate-1",
                        "sam_response_sha256": "a" * 64,
                    }
                },
                "approved_placement_region_ids": [],
                "approved_global_region_ids": [],
                "protected_masks": [],
                "protected_evidence_complete": True,
            },
            "expected_sam_provenance": sam_identity.model_dump(mode="json"),
            "editor_seed": 1729,
        }
        decision_bytes = json.dumps(decision_file_payload).encode()
        assert (
            parse_operator_review_decision(decision_bytes, max_bytes=len(decision_bytes))
            == decision
        )
        with pytest.raises(OperatorReviewError):
            parse_operator_review_decision(decision_bytes, max_bytes=len(decision_bytes) - 1)
        with pytest.raises(OperatorReviewError):
            parse_operator_review_decision(
                json.dumps({**decision_file_payload, "rights_confirmed": False}).encode(),
                max_bytes=10_000,
            )
        with pytest.raises(OperatorReviewError):
            parse_operator_review_decision(
                json.dumps(
                    {
                        **decision_file_payload,
                        "support_evidence": {
                            **decision_file_payload["support_evidence"],
                            "protected_masks": ["runs/fake-mask.png"],
                        },
                    }
                ).encode(),
                max_bytes=10_000,
            )

        operator_dir = project_root / "runs" / "operator-tests"
        operator_dir.mkdir(parents=True, exist_ok=True)
        decision_path = operator_dir / f"{project_tmp.name}-review.json"
        decision_path.write_bytes(decision_bytes)
        monkeypatch.setattr(cli_module, "load_runtime_settings", lambda *_: resolved)
        monkeypatch.setattr(
            cli_module, "correction_production_from_settings", lambda *_: composition
        )
        try:
            args = Namespace(
                project_root=project_root,
                config=Path("configs/dev.yaml"),
                review_decision=decision_path,
                confirm_reviewed_plan=True,
            )
            status, failure = await asyncio.to_thread(_register_with_exception_location, args)
            assert status == 0, failure
            assert runtime._closed is True
            status, failure = await asyncio.to_thread(
                _register_with_exception_location,
                Namespace(**{**vars(args), "confirm_reviewed_plan": False}),
            )
            assert status == 2
            assert failure is not None and failure.startswith("OperatorReviewError at ")
            assert "cli.py:" in failure
            correction = resolved.settings.correction
            assert correction is not None
            oversized = decision_bytes + b" " * correction.service.max_metadata_bytes
            decision_path.write_bytes(oversized)
            assert await asyncio.to_thread(cli_module._correction_review_register, args) == 2
            decision_path.write_bytes(decision_bytes)
            outside_decision = project_tmp / "outside-decision.json"
            outside_decision.write_bytes(decision_bytes)
            assert (
                await asyncio.to_thread(
                    cli_module._correction_review_register,
                    Namespace(**{**vars(args), "review_decision": outside_decision}),
                )
                == 2
            )
        finally:
            decision_path.unlink()
        receipt = outcome.review_bundle.qwen_live_receipt
        assert receipt is not None
        response_path = project_root / receipt.response_artifact_relative_path
        response_bytes = response_path.read_bytes()
        response_path.write_bytes(response_bytes + b"tampered")
        try:
            with pytest.raises(OperatorReviewError, match="artifact hash or size"):
                register_human_reviewed_plan(composition, decision, evaluated_at=datetime.now(UTC))
        finally:
            response_path.write_bytes(response_bytes)
        original_loader = runtime.load_request_assets

        def altered_rights(*args: object, **kwargs: object):
            loaded = original_loader(*args, **kwargs)  # type: ignore[arg-type]
            return replace(
                loaded,
                references=replace(
                    loaded.references,
                    destination_bindings=(_reference_binding(BindingDecision.ACCEPTED),),
                ),
            )

        monkeypatch.setattr(runtime, "load_request_assets", altered_rights)
        with pytest.raises(OperatorReviewError, match="reference provenance"):
            register_human_reviewed_plan(composition, decision, evaluated_at=datetime.now(UTC))
        monkeypatch.setattr(runtime, "load_request_assets", original_loader)

        runtime.store.transition(
            planned.job_id,
            CorrectionJobState.CANDIDATE_QUEUED,
            expected_etag=planned.etag,
        )
        with pytest.raises(OperatorReviewError, match="state and ETag"):
            register_human_reviewed_plan(composition, decision, evaluated_at=datetime.now(UTC))
        assert (
            len(
                [
                    item
                    for item in runtime.store.artifacts_for_job(planned.job_id)
                    if item.kind is CorrectionArtifactKind.REVIEWED_AUTHORIZATION
                ]
            )
            == 1
        )
    finally:
        await runtime.close()
        # Remove the owned synthetic run; fixture scratch is cleaned at handoff.
        run_dir = run_source.parent
        _remove_test_run(run_dir, project_root / "runs" / "operator-tests")


@pytest.mark.asyncio
async def test_scripted_auditor_cannot_register_qwen_live_authorization(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolved = _resolved(project_root)
    config_hash = runtime_config_sha256(resolved)
    runtime = composed_runtime(project_tmp)
    runtime._settings = replace(runtime_settings(), config_sha256=config_hash)
    source = png_bytes()
    base_request = request(source)
    correction_request = base_request.model_copy(
        update={"policy": base_request.policy.model_copy(update={"preservation_mode": "semantic"})}
    )
    submission = runtime.submit(
        correction_request,
        actor_id="actor-1",
        source_bytes=source,
        source_media_type="image/png",
        reference_bundle=None,
        idempotency_key="scripted-submit",
        evaluated_at=datetime.now(UTC),
    )
    planned, outcome = await runtime.execute_planning(
        submission,
        gate_invocation(project_tmp, correction_request, source),
    )
    assert outcome is not None and outcome.review_bundle is not None
    assert outcome.review_bundle.qwen_live_receipt is None
    review = next(
        item
        for item in runtime.store.artifacts_for_job(planned.job_id)
        if item.kind is CorrectionArtifactKind.PLAN_REVIEW_BUNDLE
    )
    capability = _capabilities()
    monkeypatch.setattr(operator_module, "_load_route_capabilities", lambda *_: capability)
    registry = ReviewedExecutionRegistry(runtime.store, config_sha256=config_hash)
    composition = CorrectionProductionComposition(
        app=cast(FastAPI, object()),
        runtime=runtime,
        registry=registry,
        resolved=resolved,
        route_capability_ids={"sdxl-images-edit": capability.capability_id},
    )
    evidence = SupportAssemblyEvidence(
        evidence_id="scripted-support",
        plan_sha256=outcome.review_bundle.audit_plan_sha256,
        source_image_id=correction_request.source_image_id,
        source_sha256=correction_request.source_sha256,
        config_sha256=config_hash,
        policy_sha256=policy_sha256(correction_request.policy),
        reviewed_by="reviewer-1",
        reviewed=True,
        frozen=True,
        accepted_candidates={"region-1": CandidateApproval("test-candidate", "a" * 64)},
        protected_evidence_complete=True,
    )
    decision = HumanPlanReview(
        job_id=planned.job_id,
        actor_id="actor-1",
        reviewer_id="reviewer-1",
        expected_job_etag=planned.etag,
        expected_bundle_sha256=review.sha256,
        approved_plan_sha256=outcome.review_bundle.audit_plan_sha256,
        authorization_id="scripted-authorization",
        idempotency_key="scripted-register",
        service_id="sdxl-images-edit",
        capability_id=capability.capability_id,
        reviewed_at=datetime.now(UTC),
        support_evidence=evidence,
        expected_sam_provenance=SamProvenance(
            tf32={
                "requested_allow_tf32": False,
                "cuda_matmul_allow_tf32": False,
                "cudnn_allow_tf32": False,
                "cuda_matmul_fp32_tf32": False,
                "cpu_mkldnn_untouched": True,
            },
            model_revision="3c879f39826c281e95690f02c7821c4de09afae7",
            transformers_version="5.17.0",
            device="cuda",
            dtype="bfloat16",
        ),
        editor_seed=1729,
    )
    try:
        with pytest.raises(OperatorReviewError, match="live audit receipt"):
            register_human_reviewed_plan(composition, decision, evaluated_at=datetime.now(UTC))
        assert runtime.store.get_authorization(decision.authorization_id) is None
    finally:
        await runtime.close()


_EXTRA_OBJECT_INSTRUCTION = "Keep the visible cat and introduce one new dog inside the region."


def _r3_operator_variant(variant: str) -> Callable[[dict[str, Any]], None]:
    """Test-only plan relabels from Sol's round-2 operator rows (R2-F1)."""

    def mutate(plan: dict[str, Any]) -> None:
        edit = plan["edits"][0]
        edit["operation"] = "replace"
        edit["change_instruction"] = _EXTRA_OBJECT_INSTRUCTION
        if variant == "unobserved_target":
            plan["entities"].append(
                {
                    "id": "entity-2",
                    "description": "One new dog absent from SOURCE.",
                    "visibility": "not_observed",
                    "box_xyxy_norm": None,
                }
            )
            edit["target_entity_ids"] = ["entity-2"]

    return mutate


def _decision_file(decision: HumanPlanReview) -> bytes:
    evidence = decision.support_evidence
    assert decision.expected_sam_provenance is not None
    return json.dumps(
        {
            "schema_version": "correction-operator-review-v1",
            "reviewed_plan_confirmed": True,
            "support_scope_confirmed": True,
            "rights_confirmed": True,
            "job_id": decision.job_id,
            "actor_id": decision.actor_id,
            "reviewer_id": decision.reviewer_id,
            "expected_job_etag": decision.expected_job_etag,
            "expected_bundle_sha256": decision.expected_bundle_sha256,
            "approved_plan_sha256": decision.approved_plan_sha256,
            "authorization_id": decision.authorization_id,
            "idempotency_key": decision.idempotency_key,
            "service_id": decision.service_id,
            "capability_id": decision.capability_id,
            "reviewed_at": decision.reviewed_at.isoformat(),
            "support_evidence": {
                "evidence_id": evidence.evidence_id,
                "plan_sha256": evidence.plan_sha256,
                "source_image_id": evidence.source_image_id,
                "source_sha256": evidence.source_sha256,
                "config_sha256": evidence.config_sha256,
                "policy_sha256": evidence.policy_sha256,
                "reviewed_by": evidence.reviewed_by,
                "reviewed": True,
                "frozen": True,
                "accepted_candidates": {
                    region: {
                        "candidate_id": approval.candidate_id,
                        "sam_response_sha256": approval.sam_response_sha256,
                    }
                    for region, approval in evidence.accepted_candidates.items()
                },
                "approved_placement_region_ids": [],
                "approved_global_region_ids": [],
                "protected_masks": [],
                "protected_evidence_complete": True,
            },
            "expected_sam_provenance": decision.expected_sam_provenance.model_dump(mode="json"),
            "editor_seed": decision.editor_seed,
        }
    ).encode()


@pytest.mark.parametrize("variant", ["unobserved_target", "accepted_free_text_residual"])
@pytest.mark.asyncio
async def test_r3_operator_and_cli_registration_apply_the_content_predicate(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch, variant: str
) -> None:
    """R3 invariant I1 at the operator and CLI registration entry points (Sol R2-F1).

    A ``replace`` whose target is absent from SOURCE introduces content, so neither the
    operator call nor the CLI handler registers it without attested F4 authority. The
    same label on the observed, existing cat with free text asking for an extra dog is
    the accepted, recorded residual: the predicate never reads instruction text, so it
    registers, and the human plan review and candidate review remain the control.
    """

    original_root = project_root
    project_root = project_tmp / "operator-project"
    project_root.mkdir()
    for directory in ("configs", "prompts"):
        copy_tracked_tree(original_root, project_root, directory)

    def require_test_environment(_resolved) -> None:
        assert sys.prefix != sys.base_prefix

    monkeypatch.setattr(cli_module, "_require_project_environment", require_test_environment)
    resolved = _resolved(project_root)
    config_hash = runtime_config_sha256(resolved)
    source = png_bytes()
    initial_request = request(source)
    correction_request = initial_request.model_copy(
        update={
            "policy": initial_request.policy.model_copy(update={"preservation_mode": "semantic"}),
            "output_dir": f"runs/operator-tests/{project_tmp.name}",
        }
    )
    invocation = gate_invocation(project_tmp, correction_request, source)
    run_source = project_root / correction_request.output_dir / "source.png"
    run_source.parent.mkdir(parents=True, exist_ok=True)
    run_source.write_bytes(source)
    invocation = replace(
        invocation,
        audit=replace(
            invocation.audit,
            source_image=LocalImageAttachment(invocation.audit.source_image.manifest, run_source),
        ),
    )
    auditor = _test_qwen_auditor(project_root, invocation, _r3_operator_variant(variant))
    runtime = composed_runtime(project_tmp, auditor=cast(ScriptedAuditor, auditor))
    runtime._settings = replace(runtime_settings(), config_sha256=config_hash)
    submission = runtime.submit(
        correction_request,
        actor_id="actor-1",
        source_bytes=source,
        source_media_type="image/png",
        reference_bundle=None,
        idempotency_key=f"operator-r3-{variant}",
        evaluated_at=datetime.now(UTC),
    )
    try:
        planned, outcome = await runtime.execute_planning(submission, invocation)
        assert planned.state is CorrectionJobState.AWAITING_PLAN_REVIEW
        assert outcome is not None and isinstance(outcome.review_bundle, CorrectionReviewBundle)
        edit = outcome.review_bundle.audit_plan.edits[0]
        assert edit.operation.value == "replace"
        assert edit.change_instruction == _EXTRA_OBJECT_INSTRUCTION
        review = next(
            item
            for item in runtime.store.artifacts_for_job(planned.job_id)
            if item.kind is CorrectionArtifactKind.PLAN_REVIEW_BUNDLE
        )
        capability = _capabilities()
        monkeypatch.setattr(operator_module, "_load_route_capabilities", lambda *_: capability)
        registry = ReviewedExecutionRegistry(runtime.store, config_sha256=config_hash)
        composition = CorrectionProductionComposition(
            app=cast(FastAPI, object()),
            runtime=runtime,
            registry=registry,
            resolved=resolved,
            route_capability_ids={"sdxl-images-edit": capability.capability_id},
        )
        decision = HumanPlanReview(
            job_id=planned.job_id,
            actor_id="actor-1",
            reviewer_id="reviewer-1",
            expected_job_etag=planned.etag,
            expected_bundle_sha256=review.sha256,
            approved_plan_sha256=outcome.review_bundle.audit_plan_sha256,
            authorization_id=f"reviewed-r3-{variant}",
            idempotency_key=f"register-r3-{variant}",
            service_id="sdxl-images-edit",
            capability_id=capability.capability_id,
            reviewed_at=datetime.now(UTC),
            support_evidence=SupportAssemblyEvidence(
                evidence_id="operator-support-r3",
                plan_sha256=outcome.review_bundle.audit_plan_sha256,
                source_image_id=correction_request.source_image_id,
                source_sha256=correction_request.source_sha256,
                config_sha256=config_hash,
                policy_sha256=policy_sha256(correction_request.policy),
                reviewed_by="reviewer-1",
                reviewed=True,
                frozen=True,
                accepted_candidates={
                    "region-1": CandidateApproval(
                        candidate_id="sam-candidate-1", sam_response_sha256="a" * 64
                    )
                },
                protected_evidence_complete=True,
            ),
            expected_sam_provenance=SamProvenance(
                tf32={
                    "requested_allow_tf32": False,
                    "cuda_matmul_allow_tf32": False,
                    "cudnn_allow_tf32": False,
                    "cuda_matmul_fp32_tf32": False,
                    "cpu_mkldnn_untouched": True,
                },
                model_revision="3c879f39826c281e95690f02c7821c4de09afae7",
                transformers_version="5.17.0",
                device="cuda",
                dtype="bfloat16",
            ),
            editor_seed=1729,
        )
        if variant == "accepted_free_text_residual":
            assert register_human_reviewed_plan(
                composition, decision, evaluated_at=datetime.now(UTC)
            ) == (decision.authorization_id, True)
            return
        with pytest.raises(OperatorReviewError, match="placement_not_permitted"):
            register_human_reviewed_plan(composition, decision, evaluated_at=datetime.now(UTC))
        operator_dir = project_root / "runs" / "operator-tests"
        decision_path = operator_dir / f"{project_tmp.name}-r3-review.json"
        decision_path.write_bytes(_decision_file(decision))
        monkeypatch.setattr(cli_module, "load_runtime_settings", lambda *_: resolved)
        monkeypatch.setattr(
            cli_module, "correction_production_from_settings", lambda *_: composition
        )
        refusals: list[str] = []

        def observed_registration(*args: Any, **kwargs: Any) -> tuple[str, bool]:
            # Test-only spy: the CLI prints a generic failure, so record why it refused.
            try:
                return register_human_reviewed_plan(*args, **kwargs)
            except OperatorReviewError as error:
                refusals.append(str(error))
                raise

        monkeypatch.setattr(cli_module, "register_human_reviewed_plan", observed_registration)
        try:
            args = Namespace(
                project_root=project_root,
                config=Path("configs/dev.yaml"),
                review_decision=decision_path,
                confirm_reviewed_plan=True,
            )
            assert await asyncio.to_thread(cli_module._correction_review_register, args) == 2
        finally:
            decision_path.unlink()
        assert len(refusals) == 1 and "placement_not_permitted" in refusals[0]
        assert runtime.store.get_authorization(decision.authorization_id) is None
    finally:
        await runtime.close()
        _remove_test_run(run_source.parent, project_root / "runs" / "operator-tests")
