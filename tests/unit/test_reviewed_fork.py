"""CPU-only reviewed-fork tests against real durable planning (WP8 W2).

No model, provider, GPU or network runs. A parent is planned once through the real
Qwen audit service with a test-owned fake OpenAI transport (or a labelled scripted
auditor); every child is imported through the runtime's create-only transitions.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import sys
from argparse import Namespace
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi import FastAPI
from test_correction_gate import ScriptedAuditor
from test_correction_review_operator import _resolved
from test_correction_runtime import (
    composed_runtime,
    gate_invocation,
    png_bytes,
    request,
    runtime_settings,
)
from test_reference_pipeline import _binding
from test_support_assembly import _capabilities, _png

import image_correction.cli as cli_module
import image_correction.correction_review_operator as operator_module
from image_correction.audit_service import QwenAuditService
from image_correction.config import (
    ResolvedRuntimeSettings,
    RuntimeSettings,
    resolve_runtime_settings,
)
from image_correction.contracts import CorrectionRequestV06
from image_correction.correction_jobs import (
    CorrectionArtifactKind,
    CorrectionJobState,
    CorrectionJobStoreError,
)
from image_correction.correction_production import CorrectionProductionComposition
from image_correction.correction_review_operator import (
    HumanPlanReview,
    OperatorReviewError,
    ReviewedForkPacketFile,
    ReviewedReferenceImage,
    _durable_review_bundle,
    _parent_failure_outcome,
    _reference_context,
    fork_reviewed_child,
    parse_operator_review_decision,
    parse_reviewed_fork_packet,
    register_human_reviewed_plan,
)
from image_correction.correction_runtime import (
    CorrectionRuntimeError,
    DurableCorrectionRuntime,
    planning_request,
)
from image_correction.editor_contracts import ReferenceSupport
from image_correction.evaluation_replay import PlannerEvidenceSource
from image_correction.model_text_contract import StoreTransferSetupError
from image_correction.paths import ProjectPaths
from image_correction.qwen_client import (
    LocalImageAttachment,
    QwenClient,
    qwen_client_config_from_settings,
)
from image_correction.reference_bundles import (
    BundleStatus,
    FrozenReferenceBundle,
    FrozenReferenceEntry,
)
from image_correction.reference_bundles import _digest as reference_bundle_digest
from image_correction.references import BindingStrength, ReferenceRole
from image_correction.requirement_ledger import (
    RequirementLedger,
)
from image_correction.requirement_runtime import configured_store_transfer_policy
from image_correction.reviewed_authorizations import (
    ReviewedExecutionRegistry,
    runtime_config_sha256,
)
from image_correction.reviewed_plan_lineage import (
    LINEAGE_MEDIA_TYPE,
    ReviewedPlanSource,
    decode_lineage,
)
from image_correction.sam3_contracts import SamProvenance
from image_correction.support_assembly import (
    CandidateApproval,
    ReferenceImageEvidence,
    SupportAssemblyEvidence,
    policy_sha256,
)
from image_correction.vlm_prompts import VlmPromptRenderer
from tests.support.model_ledger_fixtures import annotated_model_ledger
from tests.support.reviewed_fork_profile import judge_reader_fork_variant_test_only
from tests.support.store_transfer import stamp_fixture_binding
from tests.support.tracked_configs import copy_tracked_tree

ROUTE = "sdxl-images-edit"
# The reader gate's exact refusal (``model_text_contract.require_store_reader_policy``).
STALE_READER_MESSAGE = "store_transfer_reader_policy_stale: explicit re-stamp required"
# The wire alias (transport only) and the descriptor id (recorded planner identity, D-V1).
QWEN_ALIAS = "qwen-operator-test"
QWEN_MODEL_ID = "qwen35-2b"
SAM = SamProvenance(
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


@dataclass
class _Harness:
    root: Path
    resolved: ResolvedRuntimeSettings
    runtime: DurableCorrectionRuntime
    composition: CorrectionProductionComposition
    parent_id: str
    parent_request: CorrectionRequestV06
    evidence_sha256: str
    ledger: RequirementLedger
    plan_payload: dict[str, Any]
    source: bytes
    qwen_calls: list[str]
    run_root: str
    receipt_path: Path | None


def _qwen_auditor(root: Path, invocation: Any, calls: list[str]) -> QwenAuditService:
    """Real Qwen audit service over a labelled fake transport that counts calls."""

    ledger = annotated_model_ledger(invocation.planning.original_prompt)
    encoded = (
        ScriptedAuditor()
        .audit(replace(invocation.audit, trusted_requirement_ledger=ledger))
        .plan.model_dump_json()
    )

    class CountingTransport:
        def create_completion(self, **_kwargs: object) -> dict[str, object]:
            calls.append("audit")
            return {
                "id": "test-qwen-completion",
                "model": QWEN_ALIAS,
                "choices": [{"finish_reason": "stop", "message": {"content": encoded}}],
            }

        def close(self) -> None:
            pass

    def client_context() -> QwenClient:
        return QwenClient(
            project_root=root,
            config=qwen_client_config_from_settings(
                _resolved(root, language_fields=None), stage="audit"
            ),
            transport=CountingTransport(),
        )

    return QwenAuditService(
        paths=ProjectPaths(root),
        renderer=VlmPromptRenderer(root),
        client_context=client_context,
        protocol="full_audit_plan_v06",
    )


def _v06_request(source: bytes, *, output_dir: str) -> CorrectionRequestV06:
    base = request(source)
    payload = base.model_dump(mode="python")
    payload.update(
        schema_version="0.6",
        request_id="fork-parent",
        output_dir=output_dir,
        reference_bundle=None,
        prompt_evidence={
            "original": {
                # The gate's prompt envelope identity, so the ledger and child agree.
                "prompt_id": "original-prompt",
                "role": "original",
                "sha256": hashlib.sha256(base.original_prompt.encode("utf-8")).hexdigest(),
                "content_type": "text/plain",
                "declared_format": "tags",
                "detected_format": "tags",
                "parse_status": "parsed",
                "parser_name": "image_correction.safe_prompt_parser",
                "parser_revision": "prompt-envelope-v1",
                "source_locator_count": 1,
            }
        },
    )
    payload["policy"]["preservation_mode"] = "semantic"
    return CorrectionRequestV06.model_validate(payload)


# Test-only planning bound for ``_planned_parent`` (``runtime_settings()`` gives 5 s).
# Measured (CI 1125, Windows, ``-n 0``, bound lifted, cProfile): the planning pass of
# ``test_a_partial_grant_set_resumes_with_fresh_evidence_for_every_route`` takes 10.2 s, 9.0 s of
# it in the scripted auditor's ``client_context``, which re-resolves the whole profile
# (``yaml.load`` of the profile alone 4.1 s) inside the pass. It must stay above the shutdown
# timeout and below the job timeout (120 s below); the real planning bound has its own tests in
# test_correction_runtime.py.
_TEST_PLANNING_TIMEOUT_SECONDS = 60.0


async def _planned_parent(
    project_tmp: Path,
    project_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    mode: str = "qwen",
    user_mask: bytes | None = None,
    language_fields: dict[str, Any] | None = None,
    judge_store_reader: bool = False,
) -> _Harness:
    root = project_tmp / "fork-project"
    root.mkdir()
    for directory in ("configs", "prompts"):
        copy_tracked_tree(project_root, root, directory)

    def require_test_environment(_resolved: object) -> None:
        assert sys.prefix != sys.base_prefix

    monkeypatch.setattr(cli_module, "_require_project_environment", require_test_environment)
    resolved = _resolved(root, language_fields=language_fields)
    if judge_store_reader:
        # Labelled test-only variant (decision 638 finish, option A2): the reader that stamped
        # the fork fixtures; the committed profile's refusal is asserted separately.
        resolved = judge_reader_fork_variant_test_only(resolved, root)
    config_hash = runtime_config_sha256(resolved)
    source = png_bytes()
    run_root = f"runs/fork-tests/{project_tmp.name}"
    parent_request = _v06_request(source, output_dir=f"{run_root}/parent")
    invocation = gate_invocation(project_tmp, planning_request(parent_request), source)
    run_source = root / parent_request.output_dir / "source.png"
    run_source.parent.mkdir(parents=True)
    run_source.write_bytes(source)
    invocation = replace(
        invocation,
        audit=replace(
            invocation.audit,
            source_image=LocalImageAttachment(invocation.audit.source_image.manifest, run_source),
        ),
    )
    calls: list[str] = []
    auditor: object
    if mode == "qwen":
        auditor = _qwen_auditor(root, invocation, calls)
    else:
        auditor = ScriptedAuditor(mode="fail" if mode == "fail" else "edit")
    # The runtime expects the store reader its profile resolves (``None`` while every reader is
    # ``off``), as production composes it.
    runtime = composed_runtime(
        project_tmp,
        auditor=cast(ScriptedAuditor, auditor),
        transfer_reader_policy=configured_store_transfer_policy(resolved, index=False),
    )
    # Test-only: this fixture exercises many independent durable refusal probes.
    # Its lifetime must cover the whole scenario on a loaded CI worker; deadline
    # enforcement has its own focused runtime tests.
    runtime._settings = replace(
        runtime_settings(),
        config_sha256=config_hash,
        job_timeout_seconds=120.0,
        planning_timeout_seconds=_TEST_PLANNING_TIMEOUT_SECONDS,
    )
    submission = runtime.submit(
        parent_request,
        actor_id="actor-1",
        source_bytes=source,
        source_media_type="image/png",
        reference_bundle=None,
        user_mask=user_mask,
        idempotency_key="fork-parent-submit",
        evaluated_at=datetime.now(UTC),
    )
    planned, outcome = await runtime.execute_planning(submission, invocation)
    assert outcome is not None
    capability = _capabilities(references=ReferenceSupport.MULTIPLE)
    monkeypatch.setattr(operator_module, "_load_route_capabilities", lambda *_: capability)
    composition = CorrectionProductionComposition(
        app=cast(FastAPI, object()),
        runtime=runtime,
        # The registry rebinds stored references against the same profile's reader policy.
        registry=ReviewedExecutionRegistry(
            runtime.store, config_sha256=config_hash, resolved=resolved
        ),
        resolved=resolved,
        route_capability_ids={ROUTE: capability.capability_id},
    )
    records = runtime.store.artifacts_for_job(planned.job_id)
    receipt_path: Path | None = None
    if outcome.review_bundle is not None:
        assert planned.state is CorrectionJobState.AWAITING_PLAN_REVIEW
        evidence = next(i for i in records if i.kind is CorrectionArtifactKind.PLAN_REVIEW_BUNDLE)
        ledger = outcome.review_bundle.ledger
        plan_payload = outcome.review_bundle.audit_plan.model_dump(mode="json")
        receipt = outcome.review_bundle.qwen_live_receipt
        if receipt is not None:
            receipt_path = root / receipt.response_artifact_relative_path
    else:
        assert planned.state is CorrectionJobState.NEEDS_REVIEW, planned.reason_code
        evidence = next(i for i in records if i.kind is CorrectionArtifactKind.PLANNING_EVIDENCE)
        assert isinstance(outcome.ledger, RequirementLedger)
        ledger = outcome.ledger
        # The labelled stronger-model draft the reviewer imports after Qwen failed.
        plan_payload = (
            ScriptedAuditor()
            .audit(replace(invocation.audit, trusted_requirement_ledger=ledger))
            .plan.model_dump(mode="json")
        )
    return _Harness(
        root=root,
        resolved=resolved,
        runtime=runtime,
        composition=composition,
        parent_id=planned.job_id,
        parent_request=parent_request,
        evidence_sha256=evidence.sha256,
        ledger=ledger,
        plan_payload=plan_payload,
        source=source,
        qwen_calls=calls,
        run_root=run_root,
        receipt_path=receipt_path,
    )


def _packet(h: _Harness, name: str, **overrides: Any) -> ReviewedForkPacketFile:
    planner = h.resolved.settings.requirement_planner
    assert planner is not None
    parent = h.runtime.store.get_job(h.parent_id)
    assert parent is not None
    values: dict[str, Any] = {
        "schema_version": "correction-reviewed-fork-v1",
        "fork_confirmed": True,
        "reviewed_plan_confirmed": True,
        "rights_confirmed": True,
        "lineage_id": f"lineage-{name}",
        "parent_job_id": h.parent_id,
        "parent_actor_id": "actor-1",
        "parent_expected_etag": parent.etag,
        "parent_evidence_sha256": h.evidence_sha256,
        "child_job_id": f"fork-{name}",
        "child_output_dir": f"{h.run_root}/{name}",
        "child_idempotency_key": f"fork-{name}",
        "explicit_reference_ids": (),
        "reference_bundle_path": None,
        "service_id": ROUTE,
        "capability_id": "capability-1",
        "plan_source": ReviewedPlanSource.QWEN_LIVE_PARENT,
        "planner_provider_id": "qwen-requirement-planner",
        "planner_model_id": "qwen35-2b",
        "reviewer_id": "reviewer-1",
        "reviewed_at": datetime.now(UTC),
        "reviewed_plan": h.plan_payload,
    }
    values.update(overrides)
    return ReviewedForkPacketFile.model_validate(values)


def _reference_bundle(
    h: _Harness,
    reference: bytes,
    *,
    status: BundleStatus = BundleStatus.READY,
    ledger_id: str | None = None,
    expired: bool = False,
) -> FrozenReferenceBundle:
    now = datetime.now(UTC)
    requirement = h.ledger.requirements[0].id
    entry = FrozenReferenceEntry(
        requirement_id=requirement,
        binding_id="binding-w",
        reference_asset_id="asset-w",
        reference_version_id="version-w",
        reference_sha256=hashlib.sha256(reference).hexdigest(),
        reference_role=ReferenceRole.COMPONENT_EVIDENCE,
        binding_strength=BindingStrength.MUST_MATCH,
        allowed_transfers=frozenset({"geometry"}),
        source_assertion_id="assertion-w",
        selector="section=1",
        rights_policy_id="rights-w",
        rights_policy_version_id="rights-w-v1",
        rights_expires_at=None,
        granted_rights_actions=frozenset(),
        cloud_retention_allowed=None,
    )
    ready = status is BundleStatus.READY
    selected = (entry,) if ready else ()
    draft = FrozenReferenceBundle.model_construct(
        contract_version="reference_bundle_v1",
        bundle_id="bundle-pending",
        bundle_sha256="b" * 64,
        snapshot_id="snapshot-w",
        ledger_id=ledger_id or h.ledger.ledger_id,
        ledger_sha256=reference_bundle_digest(h.ledger.model_dump(mode="python")),
        frozen_at=now - timedelta(hours=2 if expired else 0, minutes=1),
        expires_at=now - timedelta(hours=1) if expired else now + timedelta(hours=1),
        cloud_retention_required=False,
        status=status,
        # The binding names transfer phrases, so it carries the labelled store reader's stamp
        # (test-built here, never frozen evidence); only a judge-reader profile accepts it.
        evaluated_bindings=(stamp_fixture_binding(_binding(entry)),),
        selected_entries=selected,
        editor_projection=selected,
        cloud_editor_projection=(),
        verifier_projection=selected,
        cloud_verifier_projection=(),
        unresolved_requirement_ids=() if ready else (requirement,),
    )
    return FrozenReferenceBundle.model_validate(
        draft.model_dump(mode="python")
        | {"bundle_id": draft.canonical_bundle_id, "bundle_sha256": draft.canonical_sha256}
    )


def _write(h: _Harness, name: str, payload: bytes) -> str:
    relative = f"{h.run_root}/{name}"
    path = h.root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    return relative


def _decision(
    h: _Harness,
    job_id: str,
    name: str,
    *,
    reviewer: str = "reviewer-1",
    reference_images: tuple[ReviewedReferenceImage, ...] = (),
    composition: CorrectionProductionComposition | None = None,
) -> HumanPlanReview:
    store = h.runtime.store
    job = store.get_job(job_id)
    assert job is not None
    record = next(
        i
        for i in store.artifacts_for_job(job_id)
        if i.kind is CorrectionArtifactKind.PLAN_REVIEW_BUNDLE
    )
    plan_sha = json.loads(store.read_artifact(record.artifact_id))["audit_plan_sha256"]
    resolved = (composition or h.composition).resolved
    assert isinstance(resolved, ResolvedRuntimeSettings)
    evidence = SupportAssemblyEvidence(
        evidence_id=f"support-{name}",
        plan_sha256=plan_sha,
        source_image_id=h.parent_request.source_image_id,
        source_sha256=h.parent_request.source_sha256,
        config_sha256=runtime_config_sha256(resolved),
        policy_sha256=policy_sha256(h.parent_request.policy),
        reviewed_by=reviewer,
        reviewed=True,
        frozen=True,
        accepted_candidates={"region-1": CandidateApproval("sam-candidate-1", "a" * 64)},
        protected_evidence_complete=True,
    )
    return HumanPlanReview(
        job_id=job_id,
        actor_id="actor-1",
        reviewer_id=reviewer,
        expected_job_etag=job.etag,
        expected_bundle_sha256=record.sha256,
        approved_plan_sha256=plan_sha,
        authorization_id=f"authorization-{name}",
        idempotency_key=f"register-{name}",
        service_id=ROUTE,
        capability_id="capability-1",
        reviewed_at=datetime.now(UTC),
        support_evidence=evidence,
        expected_sam_provenance=SAM,
        editor_seed=1729,
        reference_images=reference_images,
    )


def _artifact_identity(h: _Harness, job_id: str) -> tuple[tuple[str, str, str], ...]:
    return tuple(
        sorted(
            (item.kind.value, item.media_type, item.sha256)
            for item in h.runtime.store.artifacts_for_job(job_id)
        )
    )


def _refuse_fork(h: _Harness, packet: ReviewedForkPacketFile, match: str) -> None:
    """A refused fork raises before any child job or authorization exists."""

    with pytest.raises(OperatorReviewError, match=match):
        fork_reviewed_child(h.composition, packet, evaluated_at=datetime.now(UTC))
    assert h.runtime.store.get_job(packet.child_job_id) is None


def _register(h: _Harness, decision: HumanPlanReview, **kwargs: Any) -> tuple[str, bool]:
    return register_human_reviewed_plan(
        kwargs.get("composition", h.composition), decision, evaluated_at=datetime.now(UTC)
    )


@pytest.mark.asyncio
async def test_reviewed_forks_bind_route_and_reference_variants(
    project_tmp: Path,
    project_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Labelled test-only judge-reader variant: the W reference fixture is stamped by the
    # labelled store reader (the unchanged profile's refusal is the test below).
    h = await _planned_parent(project_tmp, project_root, monkeypatch, judge_store_reader=True)
    store = h.runtime.store
    try:
        assert h.qwen_calls == ["audit"]
        parent_before = _artifact_identity(h, h.parent_id)
        parent_etag = cast(Any, store.get_job(h.parent_id)).etag

        # N: unchanged Qwen plan forked to the route-specific child.
        packet_n = _packet(h, "child-n")
        n = fork_reviewed_child(h.composition, packet_n, evaluated_at=datetime.now(UTC))
        assert n.created is True
        assert n.child_state is CorrectionJobState.AWAITING_PLAN_REVIEW
        assert _artifact_identity(h, h.parent_id) == parent_before
        assert cast(Any, store.get_job(h.parent_id)).etag == parent_etag
        n_records = store.artifacts_for_job(n.child_job_id)
        planning = [i for i in n_records if i.kind is CorrectionArtifactKind.PLANNING_EVIDENCE]
        assert [i.media_type for i in planning] == [LINEAGE_MEDIA_TYPE]
        lineage_n = decode_lineage(store.read_artifact(planning[0].artifact_id))
        assert lineage_n.parent.evidence_sha256 == h.evidence_sha256
        assert lineage_n.parent.qwen_receipt is not None
        assert lineage_n.plan_sha256 == lineage_n.parent.plan_sha256 == n.plan_sha256
        bundle_n = next(i for i in n_records if i.kind is CorrectionArtifactKind.PLAN_REVIEW_BUNDLE)
        assert bundle_n.sha256 == n.review_bundle_sha256
        assert json.loads(store.read_artifact(bundle_n.artifact_id))["qwen_live_receipt"] is None
        # An identical replay returns the same child; any changed claim refuses.
        again = fork_reviewed_child(h.composition, packet_n, evaluated_at=datetime.now(UTC))
        assert (again.created, again.child_etag, again.lineage_sha256) == (
            False,
            n.child_etag,
            n.lineage_sha256,
        )
        with pytest.raises(OperatorReviewError, match="import was refused"):
            fork_reviewed_child(
                h.composition,
                packet_n.model_copy(update={"reviewer_id": "reviewer-2"}),
                evaluated_at=datetime.now(UTC),
            )

        # W: rights-reviewed reference admitted only through the child bundle.
        reference = _png((80, 90, 100))
        reference_path = _write(h, "reference-w.png", reference)
        frozen = _reference_bundle(h, reference)
        bundle_path = _write(h, "bundle-w.json", frozen.model_dump_json().encode("utf-8"))
        w_plan = json.loads(json.dumps(h.plan_payload))
        w_plan["edits"][0]["reference_ids"] = ["asset-w"]
        corrected = {
            "plan_source": ReviewedPlanSource.REVIEWER_CORRECTED,
            "planner_provider_id": "human-review",
            "planner_model_id": "reviewer-1",
            "reviewed_plan": w_plan,
            "explicit_reference_ids": ("asset-w",),
            "reference_bundle_path": bundle_path,
        }
        w = fork_reviewed_child(
            h.composition, _packet(h, "child-w", **corrected), evaluated_at=datetime.now(UTC)
        )
        assert w.created is True
        assert w.semantic_content_sha256 == n.semantic_content_sha256
        assert w.plan_sha256 != n.plan_sha256
        assert _artifact_identity(h, h.parent_id) == parent_before

        # Registration: N keeps Qwen provenance and no references; W carries exactly
        # the destination projection's bytes, and the observation audit never reran.
        assert _register(h, _decision(h, n.child_job_id, "n")) == ("authorization-n", True)
        image = ReviewedReferenceImage("asset-w", "reference-image-w", reference_path)
        decision_w = _decision(h, w.child_job_id, "w", reference_images=(image,))
        assert _register(h, decision_w) == ("authorization-w", True)
        assert _register(h, decision_w) == ("authorization-w", False)
        stored_n = h.composition.registry.resolve("authorization-n", actor_id="actor-1")
        stored_w = h.composition.registry.resolve("authorization-w", actor_id="actor-1")
        assert stored_n is not None and stored_w is not None
        provenance_n = stored_n.support_request.reviewed_plan.provenance
        provenance_w = stored_w.support_request.reviewed_plan.provenance
        assert provenance_n.evidence_source is PlannerEvidenceSource.QWEN_LIVE
        assert provenance_n.planner_model_id == "qwen35-2b"
        assert provenance_w.evidence_source is PlannerEvidenceSource.REVIEWER_CORRECTED
        assert (provenance_w.planner_provider_id, provenance_w.planner_model_id) == (
            "human-review",
            "reviewer-1",
        )
        evidence_n = stored_n.support_request.evidence
        evidence_w = stored_w.support_request.evidence
        assert evidence_n is not None and evidence_w is not None
        assert evidence_n.reference_bindings == () and evidence_n.reference_images == {}
        assert [b.reference_asset_id for b in evidence_w.reference_bindings] == ["asset-w"]
        assert evidence_w.reference_images == {
            "asset-w": ReferenceImageEvidence("asset-w", "reference-image-w", reference)
        }
        assert stored_w.expires_at == frozen.expires_at
        assert h.qwen_calls == ["audit"]

        # Registration refusals that bind the lineage, reviewer and reference bytes.
        with pytest.raises(OperatorReviewError, match="reviewer or review time changed"):
            _register(h, _decision(h, w.child_job_id, "w2", reviewer="reviewer-2"))
        with pytest.raises(OperatorReviewError, match="differ from the destination rights"):
            _register(h, _decision(h, w.child_job_id, "w3"))
        with pytest.raises(OperatorReviewError, match="differ from the destination rights"):
            _register(
                h,
                _decision(
                    h,
                    w.child_job_id,
                    "w4",
                    reference_images=(image, replace(image, reference_asset_id="asset-x")),
                ),
            )
        other_path = _write(h, "reference-other.png", _png((1, 2, 3)))
        with pytest.raises(OperatorReviewError, match="differs from its frozen hash"):
            _register(
                h,
                _decision(
                    h, w.child_job_id, "w5", reference_images=(replace(image, path=other_path),)
                ),
            )
        with pytest.raises(OperatorReviewError, match="reference image is unavailable"):
            _register(
                h,
                _decision(
                    h,
                    w.child_job_id,
                    "w6",
                    reference_images=(replace(image, path="configs/dev.yaml"),),
                ),
            )
        with pytest.raises(OperatorReviewError, match="differ from the destination rights"):
            _register(h, _decision(h, n.child_job_id, "n2", reference_images=(image,)))
        with pytest.raises(OperatorReviewError, match="requires a reviewed fork lineage"):
            _register(h, _decision(h, h.parent_id, "p1", reference_images=(image,)))
        prefilled = _decision(h, w.child_job_id, "w7", reference_images=(image,))
        prefilled = replace(
            prefilled,
            support_evidence=replace(
                prefilled.support_evidence,
                reference_bindings=evidence_w.reference_bindings,
            ),
        )
        with pytest.raises(OperatorReviewError, match="rebuilt only from durable rights"):
            _register(h, prefilled)
        changed_payload = h.resolved.settings.model_dump(mode="python")
        changed_payload["correction"]["service"]["max_image_pixels"] = 2_048
        changed = resolve_runtime_settings(RuntimeSettings.model_validate(changed_payload), h.root)
        assert runtime_config_sha256(changed) != runtime_config_sha256(h.resolved)
        changed_composition = replace(h.composition, resolved=changed)
        with pytest.raises(OperatorReviewError, match="does not bind this child route"):
            _register(
                h,
                _decision(h, n.child_job_id, "n3", composition=changed_composition),
                composition=changed_composition,
            )
        assert h.receipt_path is not None
        receipt_bytes = h.receipt_path.read_bytes()
        h.receipt_path.write_bytes(receipt_bytes + b"tampered")
        try:
            with pytest.raises(OperatorReviewError, match="artifact hash or size"):
                _register(h, _decision(h, n.child_job_id, "n4"))
            with pytest.raises(OperatorReviewError, match="artifact hash or size"):
                fork_reviewed_child(
                    h.composition, _packet(h, "child-t"), evaluated_at=datetime.now(UTC)
                )
        finally:
            h.receipt_path.write_bytes(receipt_bytes)

        # Fork refusals happen before any child job exists.
        parent_job = cast(Any, store.get_job(h.parent_id))
        _refuse_fork(h, _packet(h, "r1", parent_expected_etag="0" * 64), "state and ETag")
        _refuse_fork(h, _packet(h, "r2", parent_evidence_sha256="0" * 64), "missing or changed")
        _refuse_fork(h, _packet(h, "r3", parent_actor_id="actor-2"), "state and ETag")
        _refuse_fork(h, _packet(h, "r4", fork_confirmed=False), "complete fork scope")
        _refuse_fork(
            h,
            _packet(h, "r5", reviewed_at=datetime.now(UTC) + timedelta(hours=1)),
            "in the future",
        )
        _refuse_fork(h, _packet(h, "r6", planner_model_id="other-qwen"), "configured Qwen")
        changed_plan = json.loads(json.dumps(h.plan_payload))
        changed_plan["edits"][0]["change_instruction"] = "Correct a different attribute."
        _refuse_fork(h, _packet(h, "r7", reviewed_plan=changed_plan), "lineage is invalid")
        _refuse_fork(
            h,
            _packet(
                h,
                "r8",
                plan_source=ReviewedPlanSource.STRONGER_MODEL_SIMULATION,
                planner_provider_id="anthropic",
                planner_model_id="claude-opus-5-5",
                reviewed_plan=changed_plan,
            ),
            "lineage is invalid",
        )
        _refuse_fork(
            h,
            _packet(
                h,
                "r9",
                plan_source=ReviewedPlanSource.STRONGER_MODEL_SIMULATION,
                planner_provider_id="anthropic",
                reviewed_plan=changed_plan,
            ),
            "other than the configured Qwen",
        )
        _refuse_fork(
            h,
            _packet(
                h,
                "r10",
                plan_source=ReviewedPlanSource.REVIEWER_CORRECTED,
                planner_provider_id="codex",
                planner_model_id="gpt-5.6-luna",
                reviewed_plan=changed_plan,
            ),
            "lineage is invalid",
        )
        _refuse_fork(h, _packet(h, "r11", child_output_dir=h.parent_request.output_dir), "own job")
        _refuse_fork(h, _packet(h, "r12", service_id="flux2-klein-images-edit"), "not selected")
        _refuse_fork(h, _packet(h, "r13", capability_id="other"), "capability changed")
        review_bundle = _reference_bundle(h, reference, status=BundleStatus.NEEDS_REVIEW)
        expired_bundle = _reference_bundle(h, reference, expired=True)
        other_ledger = _reference_bundle(h, reference, ledger_id="other-ledger")
        for index, (bundle, match) in enumerate(
            (
                (review_bundle, "rights refused: reference_bundle_requires_review"),
                (expired_bundle, "rights refused: reference_bundle_rights_expired"),
                (other_ledger, "another requirement ledger"),
            )
        ):
            path = _write(h, f"bundle-r{index}.json", bundle.model_dump_json().encode("utf-8"))
            _refuse_fork(
                h,
                _packet(
                    h,
                    f"rb{index}",
                    **{**corrected, "reference_bundle_path": path, "explicit_reference_ids": ()},
                ),
                match,
            )
        _refuse_fork(
            h,
            _packet(h, "r14", **{**corrected, "reviewed_plan": changed_plan}),
            "references differ from destination rights",
        )
        _refuse_fork(
            h,
            _packet(h, "r15", **{**corrected, "reference_bundle_path": None}),
            "rights refused",
        )
        unknown = json.loads(json.dumps(w_plan))
        unknown["edits"][0]["reference_ids"] = ["asset-unknown"]
        _refuse_fork(
            h, _packet(h, "r16", **{**corrected, "reviewed_plan": unknown}), "invalid for the child"
        )
        _refuse_fork(h, _packet(h, "r17", reference_bundle_path="configs/dev.yaml"), "unavailable")
        # A reviewed child can never parent another fork.
        child_n = cast(Any, store.get_job(n.child_job_id))
        _refuse_fork(
            h,
            _packet(
                h,
                "r18",
                parent_job_id=n.child_job_id,
                parent_expected_etag=child_n.etag,
                parent_evidence_sha256=n.review_bundle_sha256,
            ),
            "cannot be the parent of another fork",
        )
        # A runtime whose configuration changed after the packet was bound refuses
        # before creating a child.
        settings = h.runtime._settings
        h.runtime._settings = replace(settings, config_sha256="d" * 64)
        try:
            _refuse_fork(h, _packet(h, "r19"), "import was refused")
        finally:
            h.runtime._settings = settings
        assert cast(Any, store.get_job(h.parent_id)).etag == parent_job.etag
        assert _artifact_identity(h, h.parent_id) == parent_before

        # Ambiguous child planning evidence refuses registration.
        assert (
            cast(Any, store.get_job(n.child_job_id)).state
            is CorrectionJobState.AWAITING_PLAN_REVIEW
        )
        store.add_artifact(
            n.child_job_id,
            CorrectionArtifactKind.PLANNING_EVIDENCE,
            "application/json",
            b"{}",
        )
        with pytest.raises(OperatorReviewError, match="planning evidence is ambiguous"):
            _register(h, _decision(h, n.child_job_id, "n5"))

        # The operator CLI imports one more child and reports no model or editor call.
        packet_cli = _packet(h, "child-cli")
        packet_path = _write(h, "fork-packet.json", packet_cli.model_dump_json().encode("utf-8"))
        assert (
            parse_reviewed_fork_packet((h.root / packet_path).read_bytes(), max_bytes=1_000_000)
            == packet_cli
        )
        monkeypatch.setattr(cli_module, "load_runtime_settings", lambda *_: h.resolved)
        monkeypatch.setattr(
            cli_module, "correction_production_from_settings", lambda *_: h.composition
        )
        args = Namespace(
            project_root=h.root,
            config=Path("configs/dev.yaml"),
            fork_packet=Path(packet_path),
            confirm_reviewed_fork=True,
        )
        capsys.readouterr()
        assert await asyncio.to_thread(cli_module._correction_review_fork, args) == 0
        printed = json.loads(capsys.readouterr().out)
        assert printed["status"] == "imported"
        assert printed["child_job_id"] == "fork-child-cli"
        assert printed["child_state"] == "awaiting_plan_review"
        assert printed["model_or_editor_invoked"] is False
        assert h.runtime._closed is True
        unconfirmed = Namespace(**{**vars(args), "confirm_reviewed_fork": False})
        assert await asyncio.to_thread(cli_module._correction_review_fork, unconfirmed) == 2
        outside = project_tmp / "outside-packet.json"
        outside.write_bytes((h.root / packet_path).read_bytes())
        outside_args = Namespace(**{**vars(args), "fork_packet": outside})
        assert await asyncio.to_thread(cli_module._correction_review_fork, outside_args) == 2
        assert h.qwen_calls == ["audit"]
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
async def test_the_committed_fork_profile_refuses_the_labelled_reader_stamp(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The unchanged fork profile (every reader ``off``) refuses the labelled stamp exactly."""

    h = await _planned_parent(project_tmp, project_root, monkeypatch)
    try:
        planner = h.resolved.settings.requirement_planner
        assert planner is not None and planner.language_fields.model_text_reader.mode == "off"
        reference = _png((80, 90, 100))
        bundle_path = _write(
            h, "bundle-w.json", _reference_bundle(h, reference).model_dump_json().encode("utf-8")
        )
        w_plan = json.loads(json.dumps(h.plan_payload))
        w_plan["edits"][0]["reference_ids"] = ["asset-w"]
        packet = _packet(
            h,
            "child-w",
            plan_source=ReviewedPlanSource.REVIEWER_CORRECTED,
            planner_provider_id="human-review",
            planner_model_id="reviewer-1",
            reviewed_plan=w_plan,
            explicit_reference_ids=("asset-w",),
            reference_bundle_path=bundle_path,
        )
        with pytest.raises(StoreTransferSetupError) as refused:
            fork_reviewed_child(h.composition, packet, evaluated_at=datetime.now(UTC))
        assert str(refused.value) == STALE_READER_MESSAGE
        assert h.runtime.store.get_job(packet.child_job_id) is None
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
async def test_simulation_fork_requires_a_failed_trusted_qwen_parent(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = await _planned_parent(project_tmp, project_root, monkeypatch, mode="fail")
    store = h.runtime.store
    try:
        parent = cast(Any, store.get_job(h.parent_id))
        assert parent.state is CorrectionJobState.NEEDS_REVIEW
        assert parent.reason_code == "planning_requires_review"
        simulated = {
            "plan_source": ReviewedPlanSource.STRONGER_MODEL_SIMULATION,
            "planner_provider_id": "anthropic",
            "planner_model_id": "claude-opus-5-5",
        }
        _refuse_fork(h, _packet(h, "s1"), "lineage is invalid")
        _refuse_fork(
            h,
            _packet(
                h,
                "s2",
                plan_source=ReviewedPlanSource.REVIEWER_CORRECTED,
                planner_provider_id="human-review",
                planner_model_id="reviewer-1",
            ),
            "lineage is invalid",
        )
        _refuse_fork(
            h, _packet(h, "s3", **{**simulated, "planner_model_id": QWEN_ALIAS}), "configured Qwen"
        )
        _refuse_fork(
            h,
            _packet(
                h,
                "s4",
                **{**simulated, "planner_provider_id": "codex", "planner_model_id": "gpt-5.6-luna"},
            ),
            "lineage is invalid",
        )
        _refuse_fork(
            h, _packet(h, "s5", **simulated, parent_evidence_sha256="0" * 64), "missing or changed"
        )

        result = fork_reviewed_child(
            h.composition, _packet(h, "child-sim", **simulated), evaluated_at=datetime.now(UTC)
        )
        assert result.created and result.child_state is CorrectionJobState.AWAITING_PLAN_REVIEW
        planning = [
            i
            for i in store.artifacts_for_job(result.child_job_id)
            if i.kind is CorrectionArtifactKind.PLANNING_EVIDENCE
        ]
        lineage = decode_lineage(store.read_artifact(planning[0].artifact_id))
        assert lineage.parent.state == "needs_review"
        assert lineage.parent.qwen_receipt is None
        assert lineage.parent.qwen_model_id == "qwen35-2b"
        assert "audit_execution_failed" in lineage.parent.failure_codes
        # The failed Qwen evidence stays with the parent, unchanged.
        assert cast(Any, store.get_job(h.parent_id)).etag == parent.etag
        assert _register(h, _decision(h, result.child_job_id, "sim")) == (
            "authorization-sim",
            True,
        )
        stored = h.composition.registry.resolve("authorization-sim", actor_id="actor-1")
        assert stored is not None
        provenance = stored.support_request.reviewed_plan.provenance
        assert provenance.evidence_source is PlannerEvidenceSource.AGENT_SIMULATION
        assert (provenance.planner_provider_id, provenance.planner_model_id) == (
            "anthropic",
            "claude-opus-5-5",
        )

        # Only a stopped, trusted, contract-2 ledger outcome can be forked.
        record = next(
            i
            for i in store.artifacts_for_job(h.parent_id)
            if i.kind is CorrectionArtifactKind.PLANNING_EVIDENCE
        )
        raw = json.loads(store.read_artifact(record.artifact_id))
        assert _parent_failure_outcome(json.dumps(raw).encode(), h.parent_id).ledger == h.ledger
        for changed, match in (
            ({**raw, "ledger": None, "ledger_sha256": None}, "without a trusted ledger"),
            ({**raw, "request_id": "other-job"}, "without a trusted ledger"),
            ({**raw, "status": "no_op"}, "without a trusted ledger"),
            ({**raw, "ledger_sha256": "0" * 64}, "planning evidence is invalid"),
        ):
            with pytest.raises(OperatorReviewError, match=match):
                _parent_failure_outcome(json.dumps(changed).encode(), h.parent_id)
        with pytest.raises(OperatorReviewError, match="duplicate keys"):
            _parent_failure_outcome(b'{"status":"a","status":"b"}', h.parent_id)
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
async def test_receipt_less_parent_cannot_be_forked(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = await _planned_parent(project_tmp, project_root, monkeypatch, mode="scripted")
    try:
        _refuse_fork(h, _packet(h, "x1"), "live audit receipt")
        changed_plan = json.loads(json.dumps(h.plan_payload))
        changed_plan["edits"][0]["change_instruction"] = "Correct a different attribute."
        _refuse_fork(
            h,
            _packet(
                h,
                "x2",
                plan_source=ReviewedPlanSource.REVIEWER_CORRECTED,
                planner_provider_id="human-review",
                planner_model_id="reviewer-1",
                reviewed_plan=changed_plan,
            ),
            "live audit receipt",
        )
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
async def test_runtime_import_settles_refused_or_partial_children_fail_closed(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = await _planned_parent(project_tmp, project_root, monkeypatch)
    store = h.runtime.store
    try:
        n = fork_reviewed_child(
            h.composition, _packet(h, "child-n"), evaluated_at=datetime.now(UTC)
        )
        records = store.artifacts_for_job(n.child_job_id)
        lineage_payload = store.read_artifact(
            next(
                i for i in records if i.kind is CorrectionArtifactKind.PLANNING_EVIDENCE
            ).artifact_id
        )
        bundle_raw = json.loads(
            store.read_artifact(
                next(
                    i for i in records if i.kind is CorrectionArtifactKind.PLAN_REVIEW_BUNDLE
                ).artifact_id
            )
        )
        lineage = decode_lineage(lineage_payload)
        _, review_bundle = _durable_review_bundle(
            h.composition,
            n.child_job_id,
            n.review_bundle_sha256,
            _reference_context(
                planning_request(h.parent_request),
                h.runtime.load_request_assets(
                    n.child_job_id, cloud_editor=False, evaluated_at=datetime.now(UTC)
                ).references,
            ),
        )
        assert review_bundle.audit_plan_sha256 == bundle_raw["audit_plan_sha256"]

        # A queued job the lineage does not name is settled FAILED, never planned later.
        other_request = planning_request(h.parent_request).model_copy(
            update={"request_id": "plain-child", "output_dir": f"{h.run_root}/plain"}
        )
        submitted = h.runtime.submit(
            other_request,
            actor_id="actor-1",
            source_bytes=h.source,
            source_media_type="image/png",
            reference_bundle=None,
            idempotency_key="plain-child",
            evaluated_at=datetime.now(UTC),
        )
        with pytest.raises(CorrectionRuntimeError, match="names another child job"):
            h.runtime.import_reviewed_fork(
                submitted.job.job_id,
                expected_etag=submitted.job.etag,
                lineage_payload=lineage_payload,
                review_bundle=review_bundle,
                evaluated_at=datetime.now(UTC),
            )
        failed = cast(Any, store.get_job("plain-child"))
        assert failed.state is CorrectionJobState.FAILED
        assert failed.reason_code == "reviewed_fork_binding_refused"
        assert not [
            i
            for i in store.artifacts_for_job("plain-child")
            if i.kind is CorrectionArtifactKind.PLANNING_EVIDENCE
        ]

        # Non-canonical or mismatched lineage refuses before a child job is created.
        pretty = json.dumps(json.loads(lineage_payload), indent=1).encode("utf-8")
        child_request = CorrectionRequestV06.model_validate(
            {
                **h.parent_request.model_dump(mode="python"),
                "request_id": n.child_job_id,
                "output_dir": f"{h.run_root}/child-n",
            }
        )
        fork_kwargs: dict[str, Any] = {
            "actor_id": "actor-1",
            "source_bytes": h.source,
            "source_media_type": "image/png",
            "reference_bundle": None,
            "idempotency_key": "fork-child-n",
            "evaluated_at": datetime.now(UTC),
            "review_bundle": review_bundle,
        }
        with pytest.raises(CorrectionRuntimeError, match="not canonical"):
            h.runtime.submit_reviewed_fork(child_request, lineage_payload=pretty, **fork_kwargs)
        with pytest.raises(CorrectionRuntimeError, match="does not bind this child request"):
            h.runtime.submit_reviewed_fork(
                child_request.model_copy(update={"request_id": "fork-unnamed"}),
                lineage_payload=lineage_payload,
                **fork_kwargs,
            )
        assert store.get_job("fork-unnamed") is None
        replayed, created = h.runtime.submit_reviewed_fork(
            child_request, lineage_payload=lineage_payload, **fork_kwargs
        )
        assert (replayed.job_id, created) == (n.child_job_id, False)
        assert lineage.child.job_id == n.child_job_id

        # A store failure after PLANNING settles the child FAILED and keeps evidence.
        original_add = store.add_artifact

        def failing_add(job_id: str, kind: CorrectionArtifactKind, *args: Any) -> Any:
            if kind is CorrectionArtifactKind.PLAN_REVIEW_BUNDLE and job_id == "fork-child-p":
                raise CorrectionJobStoreError("test-owned store refusal")
            return original_add(job_id, kind, *args)

        monkeypatch.setattr(store, "add_artifact", failing_add)
        with pytest.raises(OperatorReviewError, match="import was refused"):
            fork_reviewed_child(
                h.composition, _packet(h, "child-p"), evaluated_at=datetime.now(UTC)
            )
        partial = cast(Any, store.get_job("fork-child-p"))
        assert partial.state is CorrectionJobState.FAILED
        assert partial.reason_code == "reviewed_fork_import_failed"
        assert [
            i.media_type
            for i in store.artifacts_for_job("fork-child-p")
            if i.kind is CorrectionArtifactKind.PLANNING_EVIDENCE
        ] == [LINEAGE_MEDIA_TYPE]
    finally:
        await h.runtime.close()


LINEAGE_DIFFERS = "reviewed fork bundle differs from its lineage"
REQUEST_DIFFERS = "reviewed fork bundle differs from the child request"
REFERENCES_DIFFER = "reviewed fork references differ from the child request"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("target", "field", "message"),
    [
        ("lineage", "plan_sha256", LINEAGE_DIFFERS),
        ("lineage", "semantic_content_sha256", LINEAGE_DIFFERS),
        ("parent", "ledger_sha256", LINEAGE_DIFFERS),
        ("parent", "ledger_id", LINEAGE_DIFFERS),
        ("child", "reference_bundle_sha256", REFERENCES_DIFFER),
        ("child", "expires_at", REFERENCES_DIFFER),
        ("bundle", "source_image_id", REQUEST_DIFFERS),
        ("bundle", "source_sha256", REQUEST_DIFFERS),
        ("bundle", "original_prompt_sha256", REQUEST_DIFFERS),
        ("bundle", "policy_sha256", REQUEST_DIFFERS),
    ],
)
async def test_runtime_refuses_every_fork_binding_it_owns(
    project_tmp: Path,
    project_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    target: str,
    field: str,
    message: str,
) -> None:
    """Each identity the runtime re-checks at import refuses the child on its own.

    Labelled test seams alter one value after the operator built it: the decoded
    lineage (after its canonical check) or the review bundle handed to the runtime.
    Only the runtime's own import binding can then refuse, and it settles the child.
    """

    h = await _planned_parent(project_tmp, project_root, monkeypatch)
    runtime_type = type(h.runtime)
    decode = runtime_type._decode_fork_lineage
    submit = runtime_type.submit_reviewed_fork

    def other(value: object) -> object:
        if isinstance(value, datetime):
            return value + timedelta(days=1)
        return "0" * 64 if str(field).endswith("sha256") else "another-identity"

    def tampered(payload: bytes) -> Any:
        lineage = decode(payload)
        if target == "lineage":
            return lineage.model_copy(update={field: other(getattr(lineage, field))})
        if target in {"parent", "child"}:
            part = getattr(lineage, target)
            changed = part.model_copy(update={field: other(getattr(part, field))})
            return lineage.model_copy(update={target: changed})
        return lineage

    def submit_changed(self: Any, request: Any, **kwargs: Any) -> Any:
        if target == "bundle":
            bundle = kwargs["review_bundle"]
            kwargs["review_bundle"] = bundle.model_copy(
                update={field: other(getattr(bundle, field))}
            )
        return submit(self, request, **kwargs)

    monkeypatch.setattr(runtime_type, "_decode_fork_lineage", staticmethod(tampered))
    monkeypatch.setattr(runtime_type, "submit_reviewed_fork", submit_changed)
    try:
        with pytest.raises(OperatorReviewError, match="import was refused") as raised:
            fork_reviewed_child(
                h.composition, _packet(h, "child-t"), evaluated_at=datetime.now(UTC)
            )
        assert str(raised.value.__cause__) == message
        refused = cast(Any, h.runtime.store.get_job("fork-child-t"))
        assert refused.state is CorrectionJobState.FAILED
        assert refused.reason_code == "reviewed_fork_binding_refused"
        assert not [
            item
            for item in h.runtime.store.artifacts_for_job("fork-child-t")
            if item.kind
            in {CorrectionArtifactKind.PLANNING_EVIDENCE, CorrectionArtifactKind.PLAN_REVIEW_BUNDLE}
        ]
    finally:
        await h.runtime.close()


def test_review_decision_v2_carries_reference_locators_and_v1_refuses_them() -> None:
    base: dict[str, Any] = {
        "schema_version": "correction-operator-review-v2",
        "reviewed_plan_confirmed": True,
        "support_scope_confirmed": True,
        "rights_confirmed": True,
        "job_id": "job-1",
        "actor_id": "actor-1",
        "reviewer_id": "reviewer-1",
        "expected_job_etag": "a" * 64,
        "expected_bundle_sha256": "b" * 64,
        "approved_plan_sha256": "c" * 64,
        "authorization_id": "authorization-1",
        "idempotency_key": "register-1",
        "service_id": ROUTE,
        "capability_id": "capability-1",
        "reviewed_at": "2026-10-03T08:00:00+00:00",
        "support_evidence": {
            "evidence_id": "support-1",
            "plan_sha256": "c" * 64,
            "source_image_id": "source-1",
            "source_sha256": "d" * 64,
            "config_sha256": "e" * 64,
            "policy_sha256": "f" * 64,
            "reviewed_by": "reviewer-1",
            "reviewed": True,
            "frozen": True,
            "accepted_candidates": {},
            "approved_placement_region_ids": [],
            "approved_global_region_ids": [],
            "protected_masks": [],
            "protected_evidence_complete": True,
        },
        "expected_sam_provenance": None,
        "editor_seed": None,
        "reference_images": [
            {"reference_asset_id": "asset-w", "image_id": "image-w", "path": "runs/x/ref.png"}
        ],
    }
    decision = parse_operator_review_decision(json.dumps(base).encode(), max_bytes=10_000)
    assert decision.reference_images == (
        ReviewedReferenceImage("asset-w", "image-w", "runs/x/ref.png"),
    )
    v1 = {**base, "schema_version": "correction-operator-review-v1"}
    with pytest.raises(OperatorReviewError, match="operator decision is invalid"):
        parse_operator_review_decision(json.dumps(v1).encode(), max_bytes=10_000)
    v1.pop("reference_images")
    assert (
        parse_operator_review_decision(json.dumps(v1).encode(), max_bytes=10_000).reference_images
        == ()
    )


def test_fork_command_requires_explicit_operator_confirmation(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def unreachable(*_args: object) -> None:
        raise AssertionError("an unconfirmed fork must not load settings")

    monkeypatch.setattr(cli_module, "load_runtime_settings", unreachable)
    argv = ["correction-review-fork", "--project-root", str(project_tmp)]
    assert cli_module.main([*argv, "--fork-packet", "runs/fork.json"]) == 2
    assert json.loads(capsys.readouterr().out) == {
        "status": "failed",
        "reason": "correction_review_fork",
    }


def test_fork_packet_parser_is_bounded_strict_and_closed() -> None:
    packet = {
        "schema_version": "correction-reviewed-fork-v1",
        "fork_confirmed": True,
        "reviewed_plan_confirmed": True,
        "rights_confirmed": True,
        "lineage_id": "lineage-1",
        "parent_job_id": "parent-1",
        "parent_actor_id": "actor-1",
        "parent_expected_etag": "a" * 64,
        "parent_evidence_sha256": "b" * 64,
        "child_job_id": "child-1",
        "child_output_dir": "runs/child-1",
        "child_idempotency_key": "child-1",
        "explicit_reference_ids": [],
        "reference_bundle_path": None,
        "service_id": ROUTE,
        "capability_id": "capability-1",
        "plan_source": "stronger_model_simulation",
        "planner_provider_id": "anthropic",
        "planner_model_id": "claude-opus-5-5",
        "reviewer_id": "reviewer-1",
        "reviewed_at": "2026-10-03T08:00:00+00:00",
        "reviewed_plan": {"stage": "audit_plan"},
    }
    encoded = json.dumps(packet).encode()
    parsed = parse_reviewed_fork_packet(encoded, max_bytes=len(encoded))
    assert parsed.plan_source is ReviewedPlanSource.STRONGER_MODEL_SIMULATION
    with pytest.raises(OperatorReviewError, match="exceeds"):
        parse_reviewed_fork_packet(encoded, max_bytes=len(encoded) - 1)
    with pytest.raises(OperatorReviewError, match="duplicate keys"):
        parse_reviewed_fork_packet(b'{"lineage_id":"a","lineage_id":"b"}', max_bytes=100)
    for changed in (
        {**packet, "endpoint": "https://simulated.invalid"},
        {**packet, "plan_source": "luna_agent_simulation"},
        {**packet, "schema_version": "correction-reviewed-fork-v2"},
    ):
        with pytest.raises(OperatorReviewError, match="packet is invalid"):
            parse_reviewed_fork_packet(json.dumps(changed).encode(), max_bytes=10_000)
    with pytest.raises(ValueError, match="byte limit"):
        parse_reviewed_fork_packet(encoded, max_bytes=0)


@pytest.mark.asyncio
@pytest.mark.parametrize("provider", ["unknown-planner", "qwen-local", "qwen-primary"])
async def test_reviewed_fork_unknown_provider_refuses_at_admission(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch, provider: str
) -> None:
    h = await _planned_parent(project_tmp, project_root, monkeypatch)
    try:
        packet = _packet(
            h,
            "unknown-provider",
            plan_source=ReviewedPlanSource.REVIEWER_CORRECTED,
            planner_provider_id=provider,
        )

        def forbidden_parent_load(*args: Any, **kwargs: Any) -> Any:
            pytest.fail("unknown provider reached parent evidence load before refusal")

        monkeypatch.setattr(operator_module, "_load_parent_evidence", forbidden_parent_load)
        _refuse_fork(h, packet, "planner provider identity is not allowlisted")
        assert h.qwen_calls == ["audit"]
    finally:
        await h.runtime.close()
