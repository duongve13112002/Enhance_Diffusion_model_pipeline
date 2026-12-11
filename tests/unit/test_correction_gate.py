"""Fail-closed planner-to-reviewed-composer integration tests."""

from __future__ import annotations

import asyncio
import hashlib
import json
import threading
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

import pytest

from image_correction.audit_plan import AuditPlan
from image_correction.audit_service import (
    UNGATED_CHANGE_KINDS,
    AuditExecution,
    AuditExecutionError,
    AuditInvocation,
)
from image_correction.contracts import CorrectionPolicy, CorrectionRequest, ImageSize
from image_correction.correction_api import ReviewedCorrectionBinding
from image_correction.correction_composition import ReviewedCorrectionComposer
from image_correction.correction_gate import (
    CorrectionGateInvocation,
    CorrectionReviewBundle,
    GatedReviewedCorrectionComposer,
    PreEditorOutcome,
    PreEditorStatus,
    RequirementAuditCoordinator,
)
from image_correction.evaluation_replay import (
    PlannerEvidenceSource,
    ReviewedPlanProvenance,
    ReviewedPlanReplay,
    canonical_plan_sha256,
)
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.qwen_client import LocalImageAttachment
from image_correction.requirement_ledger import (
    CoverageVerdict,
    LedgerStatus,
    PlannerAttemptEvidence,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    RequirementLedger,
    build_structured_requirement_ledger,
)
from image_correction.requirement_planner import (
    PlannerDeploymentMode,
    PlannerImage,
    PlannerProviderCompletion,
    PlannerProviderDescriptor,
    PlannerProviderKind,
    PlannerServiceDecision,
    RequirementPlannerService,
    RequirementPlanningInvocation,
    RequirementPlanningResult,
)
from image_correction.requirement_reconciliation import reconcile_audit_plan
from image_correction.support_assembly import SupportAssemblyRequest
from image_correction.vlm_prompts import ImageManifestEntry, RenderedVlmPrompt
from tests.config_factories import make_requirement_planner_service
from tests.support.planner_payload import (
    current_planner_reply,
    model_item,
    model_ledger,
    model_payload,
)

SOURCE = b"gate-source-bytes"
SOURCE_SHA = hashlib.sha256(SOURCE).hexdigest()
PROMPT = "entity:cat"
PROMPT_SHA = hashlib.sha256(PROMPT.encode()).hexdigest()
CONFIG_SHA = "c" * 64


def _tag_prompt(raw: str) -> Any:
    return build_prompt_envelope(
        prompt_id="original-prompt",
        role=PromptRole.ORIGINAL,
        raw_content=raw,
        declared_format=PromptFormat.TAGS,
    )


def _model_read_ledger(prompt: Any, quote: str) -> RequirementLedger:
    """The ledger the application binds from a model reply with one independent entity item.

    A tag-format prompt is no longer read structurally (cbebd5be), so every ledger of this module
    comes from a model-authored reply; ``depends_on`` is stated empty because an entity depends
    on nothing. A labelled double, not live evidence.
    """

    return model_ledger(prompt, [model_item(prompt, quote, "entity", depends_on=[])])


class UnusedQwenProvider:
    """Labelled planner double: the fixture's model declares the cat obligation."""

    descriptor = PlannerProviderDescriptor(
        provider_id="qwen-requirement-planner",
        provider_kind=PlannerProviderKind.LOCAL,
        model_id="qwen35-2b",
        deployment_mode=PlannerDeploymentMode.MANAGED_LOCAL,
        production_eligible=True,
        structured_repair=False,
        cloud_first=False,
        local_runtime=True,
    )

    async def complete(self, **_kwargs: object) -> PlannerProviderCompletion:
        prompt = _tag_prompt(PROMPT)
        content = json.dumps(
            current_planner_reply(model_payload(prompt, [model_item(prompt, "cat", "entity")]))
        )
        return PlannerProviderCompletion(
            provider_id=self.descriptor.provider_id,
            model_id=self.descriptor.model_id,
            content=content,
            sha256=hashlib.sha256(content.encode()).hexdigest(),
        )


class ScriptedAuditor:
    def __init__(self, *, mode: str = "edit") -> None:
        self.mode = mode
        self.calls = 0
        self.bound_ledgers: list[RequirementLedger] = []

    def audit(self, invocation: AuditInvocation) -> AuditExecution:
        self.calls += 1
        ledger = invocation.trusted_requirement_ledger
        assert ledger is not None
        self.bound_ledgers.append(ledger)
        if self.mode == "fail":
            raise AuditExecutionError("response_validation_failed")
        requirement = ledger.requirements[0]
        status = "satisfied" if self.mode == "no_op" else "violated"
        payload: dict[str, object] = {
            "schema_version": "0.5",
            "stage": "audit_plan",
            "requirements": [
                {
                    "id": requirement.id,
                    "kind": requirement.kind.value,
                    "text": requirement.text,
                    "source": {
                        "kind": "user_prompt",
                        "ref": "original_prompt",
                        "span": requirement.source.excerpt,
                    },
                    "depends_on": [],
                    "status": status,
                    "evidence": "The audited item is visible.",
                    "observation_type": "visible",
                }
            ],
            "entities": [],
            "knowledge_decisions": [],
            "regions": [],
            "edits": [],
            "retrieval_requests": [],
            "recommendation": "unchanged" if self.mode == "no_op" else "edit",
            "open_questions": [],
            "coverage_notes": "Every mandatory item was observed exactly once.",
        }
        if self.mode == "edit":
            payload.update(
                {
                    "entities": [
                        {
                            "id": "entity-1",
                            "description": "The visible cat.",
                            "visibility": "visible",
                            "box_xyxy_norm": [0.0, 0.0, 1.0, 1.0],
                        }
                    ],
                    "regions": [
                        {
                            "id": "region-1",
                            "kind": "existing",
                            "target_entity_ids": ["entity-1"],
                            "sam_text": "cat",
                            "selection": "one",
                            "selector_box_xyxy_norm": None,
                            "parent_region_id": None,
                            "box_xyxy_norm": None,
                            "purpose": "The visible target.",
                        }
                    ],
                    "edits": [
                        {
                            "id": "edit-1",
                            "requirement_ids": [requirement.id],
                            "operation": "attribute",
                            "target_entity_ids": ["entity-1"],
                            "region_ids": ["region-1"],
                            "reference_ids": [],
                            "change_instruction": "Correct only the audited attribute.",
                            "preserve_content": ["Everything outside the selected support."],
                        }
                    ],
                }
            )
        plan = AuditPlan.validate_payload(payload, context=invocation.validation_context())
        return AuditExecution(
            plan=plan,
            raw_response_artifacts=(),
            prompt=cast(RenderedVlmPrompt, object()),
            repaired=False,
            reconciliation=reconcile_audit_plan(ledger, plan),
        )


class MissingReconciliationAuditor(ScriptedAuditor):
    def audit(self, invocation: AuditInvocation) -> AuditExecution:
        result = super().audit(invocation)
        return replace(result, reconciliation=None)


@pytest.mark.asyncio
async def test_fake_receipt_from_non_qwen_auditor_cannot_publish_placement(tmp_path: Path) -> None:
    class ForgedProposalAuditor(ScriptedAuditor):
        """Labelled malicious double; neither field is real live evidence."""

        def audit(self, invocation: AuditInvocation) -> AuditExecution:
            result = super().audit(invocation)
            payload = result.plan.model_dump(mode="json")
            payload.update(recommendation="review", edits=[], entities=[], regions=[])
            plan = AuditPlan.validate_payload(payload, context=invocation.validation_context())
            assert invocation.trusted_requirement_ledger is not None
            return replace(
                result,
                plan=plan,
                reconciliation=reconcile_audit_plan(invocation.trusted_requirement_ledger, plan),
                placement_proposal=cast(Any, object()),
                qwen_live_receipt=cast(Any, object()),
            )

    outcome = await _coordinator(ForgedProposalAuditor()).run(_gate_invocation(tmp_path))
    assert outcome.status is PreEditorStatus.NEEDS_REVIEW
    assert outcome.reason_codes == ("placement_provenance_missing",)
    assert outcome.placement_proposal is None
    assert outcome.review_bundle is None


class IncompletePlanner(RequirementPlannerService):
    async def plan(self, invocation: RequirementPlanningInvocation) -> RequirementPlanningResult:
        initial_ledger = build_structured_requirement_ledger(
            build_prompt_envelope(
                prompt_id=invocation.original_prompt.prompt_id,
                role=PromptRole.ORIGINAL,
                raw_content="A cat with uncertain details",
                declared_format=PromptFormat.NATURAL_LANGUAGE,
            ),
        )
        ledger = RequirementLedger.model_validate(
            {
                **initial_ledger.model_dump(mode="python"),
                "planner_attempts": (
                    PlannerAttemptEvidence(
                        provider_id="qwen-requirement-planner",
                        model_id="qwen35-2b",
                        attempt=PlannerAttemptKind.NORMAL,
                        outcome=PlannerAttemptOutcome.SCHEMA_FAILURE,
                        response_sha256="a" * 64,
                    ),
                ),
            }
        )
        return RequirementPlanningResult(
            ledger=ledger,
            decision=PlannerServiceDecision.NEEDS_REVIEW,
            fallback_used=False,
        )


class MismatchedLedgerPlanner(RequirementPlannerService):
    async def plan(self, invocation: RequirementPlanningInvocation) -> RequirementPlanningResult:
        ledger = _model_read_ledger(_tag_prompt("entity:dog"), "dog")
        return RequirementPlanningResult(
            ledger=ledger,
            decision=PlannerServiceDecision.COMPLETE,
            fallback_used=False,
        )


class UntrustedCoveragePlanner(RequirementPlannerService):
    async def plan(self, invocation: RequirementPlanningInvocation) -> RequirementPlanningResult:
        ledger = _model_read_ledger(invocation.original_prompt, "cat").model_copy(
            update={"coverage_verdict": CoverageVerdict.NEEDS_REVIEW}
        )
        return RequirementPlanningResult(
            ledger=ledger, decision=PlannerServiceDecision.COMPLETE, fallback_used=False
        )


class RecordingComposer(ReviewedCorrectionComposer):
    def __init__(self) -> None:
        super().__init__(route_resolver=lambda _capability: None)
        self.calls = 0

    def compose(
        self,
        execution_id: str,
        request: SupportAssemblyRequest,
    ) -> ReviewedCorrectionBinding:
        self.calls += 1
        return cast(ReviewedCorrectionBinding, (execution_id, request))


def _request() -> CorrectionRequest:
    return CorrectionRequest(
        request_id="gate-job",
        original_prompt=PROMPT,
        enhanced_prompt=None,
        source_image_id="source-1",
        source_sha256=SOURCE_SHA,
        source_size=ImageSize(width=8, height=8),
        user_selections={},
        explicit_reference_ids=(),
        policy=CorrectionPolicy(preservation_mode="pixel_exact", max_extra_vlm_calls=0),
        provider_profile_id="test-profile",
        output_dir="runs/gate-job",
        upstream_metadata={"fixture": "gate"},
    )


def _gate_invocation(tmp_path: Path) -> CorrectionGateInvocation:
    request = _request()
    source_path = tmp_path / "source.png"
    source_path.write_bytes(SOURCE)
    attachment = LocalImageAttachment(
        ImageManifestEntry(
            label="SOURCE",
            image_id=request.source_image_id,
            sha256=request.source_sha256,
            width=8,
            height=8,
        ),
        source_path,
    )
    original = build_prompt_envelope(
        prompt_id="original-prompt",
        role=PromptRole.ORIGINAL,
        raw_content=request.original_prompt,
        declared_format=PromptFormat.TAGS,
    )
    planning = RequirementPlanningInvocation(
        edit_instruction=False,
        request_id=request.request_id,
        allow_cloud=request.policy.allow_cloud,
        original_prompt=original,
        source_image=PlannerImage(
            image_id=request.source_image_id,
            sha256=request.source_sha256,
            media_type="image/png",
            width=8,
            height=8,
            data=SOURCE,
        ),
    )
    return CorrectionGateInvocation(
        request=request,
        planning=planning,
        audit=AuditInvocation(
            request=request, source_image=attachment, change_kind_ceiling=UNGATED_CHANGE_KINDS
        ),
    )


def _coordinator(auditor: ScriptedAuditor) -> RequirementAuditCoordinator:
    return RequirementAuditCoordinator(
        planner=make_requirement_planner_service(
            include_source_image=False,
            qwen=UnusedQwenProvider(),
            primary_repair_attempts=0,
            max_attempts=4,
        ),
        auditor=auditor,
    )


@pytest.mark.asyncio
async def test_spent_transfer_window_refuses_edit_before_planning(tmp_path, monkeypatch) -> None:
    from image_correction.best_effort_edit import planning_trigger
    from image_correction.claude_call_ledger import StoreTransferWindowError

    def spent_window_double() -> None:
        raise StoreTransferWindowError("store_transfer_window_spent")

    auditor = ScriptedAuditor(mode="no_op")
    coordinator = _coordinator(auditor)
    monkeypatch.setattr(coordinator, "_transfer_window_check", spent_window_double)
    outcome = await coordinator.run(_gate_invocation(tmp_path))
    assert outcome.status is PreEditorStatus.NEEDS_REVIEW
    assert outcome.reason_codes == ("store_transfer_window_spent",)
    assert planning_trigger(outcome.reason_codes) is None
    assert outcome.review_bundle is None
    assert auditor.calls == 0


@pytest.mark.asyncio
async def test_no_op_is_terminal_before_sam_or_editor_construction(tmp_path: Path) -> None:
    auditor = ScriptedAuditor(mode="no_op")

    outcome = await _coordinator(auditor).run(_gate_invocation(tmp_path))

    assert outcome.status is PreEditorStatus.NO_OP
    assert outcome.review_bundle is None
    assert auditor.calls == 1


@pytest.mark.asyncio
async def test_structurally_complete_untrusted_coverage_blocks_no_op(tmp_path: Path) -> None:
    auditor = ScriptedAuditor(mode="no_op")
    coordinator = RequirementAuditCoordinator(
        planner=make_requirement_planner_service(
            UntrustedCoveragePlanner,
            qwen=UnusedQwenProvider(),
            include_source_image=False,
            primary_repair_attempts=0,
            max_attempts=4,
        ),
        auditor=auditor,
    )
    result = await coordinator.run(_gate_invocation(tmp_path))
    assert result.status is PreEditorStatus.NEEDS_REVIEW
    assert result.reason_codes == ("planner_incomplete",)
    assert auditor.calls == 0


@pytest.mark.asyncio
async def test_a_model_reply_that_does_not_claim_complete_coverage_blocks_the_audit(
    tmp_path: Path,
) -> None:
    """Refusal test: the model's own ``coverage_complete`` false stops the gate before the audit."""

    class IncompleteCoverageProvider(UnusedQwenProvider):
        async def complete(self, **_kwargs: object) -> PlannerProviderCompletion:
            prompt = _tag_prompt(PROMPT)
            content = json.dumps(
                model_payload(
                    prompt,
                    [model_item(prompt, "cat", "entity", depends_on=[])],
                    coverage_complete=False,
                )
            )
            return PlannerProviderCompletion(
                provider_id=self.descriptor.provider_id,
                model_id=self.descriptor.model_id,
                content=content,
                sha256=hashlib.sha256(content.encode()).hexdigest(),
            )

    auditor = ScriptedAuditor(mode="edit")
    coordinator = RequirementAuditCoordinator(
        planner=make_requirement_planner_service(
            qwen=IncompleteCoverageProvider(),
            include_source_image=False,
            primary_repair_attempts=0,
            max_attempts=4,
        ),
        auditor=auditor,
    )

    result = await coordinator.run(_gate_invocation(tmp_path))

    assert result.status is PreEditorStatus.NEEDS_REVIEW
    assert result.review_bundle is None
    assert auditor.calls == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["programming", "unexpected", "type", "value", "qwen", "flux"])
async def test_pre_review_budget_input_errors_refuse_and_programming_errors_propagate(
    tmp_path: Path, failure: str
) -> None:
    from image_correction.flux_prompt_tokens import FluxPromptTokenizerError
    from image_correction.qwen_prompt_tokens import QwenPromptError

    error = {
        "programming": AttributeError("test-owned programming defect"),
        "unexpected": RuntimeError("test-owned unexpected defect"),
        "type": TypeError("test-owned invalid input"),
        "value": ValueError("test-owned invalid input"),
        "qwen": QwenPromptError("test_owned", "test-owned prompt refusal"),
        "flux": FluxPromptTokenizerError("test-owned prompt refusal"),
    }[failure]

    def check(_plan, _invocation):
        raise error

    coordinator = _coordinator(ScriptedAuditor(mode="edit"))
    coordinator._pre_review_check = check
    if failure in {"programming", "unexpected"}:
        with pytest.raises(type(error)) as raised:
            await coordinator.run(_gate_invocation(tmp_path))
        assert raised.value is error
    else:
        outcome = await coordinator.run(_gate_invocation(tmp_path))
        assert outcome.status is PreEditorStatus.NEEDS_REVIEW
        assert outcome.reason_codes == ("flux_prompt_budget_unsupported",)
        assert outcome.review_bundle is None


@pytest.mark.asyncio
async def test_incomplete_planner_and_audit_failure_fail_closed(tmp_path: Path) -> None:
    invocation = _gate_invocation(tmp_path)
    failed_auditor = ScriptedAuditor(mode="fail")

    outcome = await _coordinator(failed_auditor).run(invocation)

    assert outcome.status is PreEditorStatus.NEEDS_REVIEW
    assert outcome.reason_codes == (
        "audit_execution_failed",
        "audit_error:response_validation_failed",
    )
    assert outcome.review_bundle is None

    incomplete = RequirementAuditCoordinator(
        planner=make_requirement_planner_service(
            IncompletePlanner,
            qwen=UnusedQwenProvider(),
            include_source_image=False,
            primary_repair_attempts=0,
            max_attempts=4,
        ),
        auditor=ScriptedAuditor(mode="edit"),
    )
    incomplete_outcome = await incomplete.run(invocation)
    assert incomplete_outcome.status is PreEditorStatus.NEEDS_REVIEW
    assert incomplete_outcome.reason_codes == ("planner_incomplete",)
    assert incomplete_outcome.ledger is not None
    assert incomplete_outcome.ledger_sha256 == incomplete_outcome.ledger.sha256
    assert incomplete_outcome.ledger.planner_attempts == (
        PlannerAttemptEvidence(
            provider_id="qwen-requirement-planner",
            model_id="qwen35-2b",
            attempt=PlannerAttemptKind.NORMAL,
            outcome=PlannerAttemptOutcome.SCHEMA_FAILURE,
            response_sha256="a" * 64,
        ),
    )


@pytest.mark.asyncio
async def test_missing_reconciliation_fails_closed_before_review_handoff(tmp_path: Path) -> None:
    outcome = await _coordinator(MissingReconciliationAuditor(mode="edit")).run(
        _gate_invocation(tmp_path)
    )

    assert outcome.status is PreEditorStatus.NEEDS_REVIEW
    assert outcome.reason_codes == ("reconciliation_missing",)
    assert outcome.review_bundle is None


@pytest.mark.asyncio
async def test_mismatched_complete_ledger_is_rejected_before_audit(tmp_path: Path) -> None:
    auditor = ScriptedAuditor(mode="edit")
    coordinator = RequirementAuditCoordinator(
        planner=make_requirement_planner_service(
            MismatchedLedgerPlanner,
            qwen=UnusedQwenProvider(),
            include_source_image=False,
            primary_repair_attempts=0,
            max_attempts=4,
        ),
        auditor=auditor,
    )

    outcome = await coordinator.run(_gate_invocation(tmp_path))

    assert outcome.status is PreEditorStatus.NEEDS_REVIEW
    assert outcome.reason_codes == ("planner_identity_mismatch",)
    assert auditor.calls == 0


@pytest.mark.asyncio
async def test_edit_can_only_produce_non_executable_review_bundle(tmp_path: Path) -> None:
    auditor = ScriptedAuditor(mode="edit")

    outcome = await _coordinator(auditor).run(_gate_invocation(tmp_path))

    assert outcome.status is PreEditorStatus.AWAITING_REVIEW
    assert outcome.review_bundle is not None
    assert outcome.review_bundle.reconciliation.edit_authorized is True
    assert auditor.bound_ledgers[0].status.value == "complete"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "compiler_code",
    [
        None,
        "prompt_index_token_in_plan_text",
        "reference_subject_missing",
        "reference_discriminator_unavailable",
    ],
)
async def test_flux_prompt_budget_refuses_before_a_review_bundle_exists(
    tmp_path: Path, compiler_code: str | None
) -> None:
    from prompt_token_fakes import fake_counter

    from image_correction.flux_correction_prompt import compile_flux_correction_plan

    auditor = ScriptedAuditor(mode="edit")
    base = _coordinator(auditor)
    counter = fake_counter(limit=4)
    coordinator = RequirementAuditCoordinator(
        planner=base._planner,
        auditor=auditor,
        pre_review_check=lambda plan, _invocation: (
            compiler_code
            if compiler_code is not None
            else counter.fits(compile_flux_correction_plan(plan))
        ),
    )
    outcome = await coordinator.run(_gate_invocation(tmp_path))
    assert outcome.status is PreEditorStatus.NEEDS_REVIEW
    assert outcome.reason_codes == (compiler_code or "flux_prompt_budget_unsupported",)
    assert outcome.review_bundle is None


def _reviewed_request(bundle) -> SupportAssemblyRequest:  # type: ignore[no-untyped-def]
    plan = bundle.audit_plan
    replay = ReviewedPlanReplay(
        plan=plan,
        provenance=ReviewedPlanProvenance(
            replay_id="replay-1",
            plan_id="plan-1",
            evidence_source=PlannerEvidenceSource.QWEN_LIVE,
            planner_provider_id="qwen-requirement-planner",
            planner_model_id="qwen35-2b",
            prompt_revision="V06",
            prompt_sha256=bundle.original_prompt_sha256,
            source_sha256=bundle.source_sha256,
            config_sha256=CONFIG_SHA,
            plan_sha256=canonical_plan_sha256(plan),
            reviewed=True,
            frozen=True,
            reviewed_by="reviewer-1",
        ),
    )
    return SupportAssemblyRequest(
        job_id=bundle.request_id,
        source_image_id=bundle.source_image_id,
        source_bytes=SOURCE,
        reviewed_plan=replay,
        capabilities=None,
        policy=CorrectionPolicy(preservation_mode="pixel_exact", max_extra_vlm_calls=0),
        evidence=None,
        expected_sam_provenance=None,
        max_image_pixels=64,
        sam_timeout_seconds=120.0,
        sam_max_candidates=32,
    )


@pytest.mark.asyncio
async def test_gate_rejects_replay_or_source_mismatch_before_composer(tmp_path: Path) -> None:
    outcome = await _coordinator(ScriptedAuditor(mode="edit")).run(_gate_invocation(tmp_path))
    assert outcome.review_bundle is not None
    request = _reviewed_request(outcome.review_bundle)
    composer = RecordingComposer()
    gate = GatedReviewedCorrectionComposer(composer)

    with pytest.raises(ValueError, match="source image identity"):
        gate.compose(
            "execution-1",
            bundle=outcome.review_bundle,
            request=replace(request, source_image_id="other-source"),
        )
    assert composer.calls == 0

    mismatched_provenance = request.reviewed_plan.provenance.model_copy(
        update={"plan_sha256": "f" * 64}
    )
    mismatched_replay = request.reviewed_plan.model_copy(
        update={"provenance": mismatched_provenance}
    )
    with pytest.raises(ValueError, match="plan hash"):
        gate.compose(
            "execution-1",
            bundle=outcome.review_bundle,
            request=replace(request, reviewed_plan=mismatched_replay),
        )
    assert composer.calls == 0


@pytest.mark.asyncio
async def test_forged_bundle_ledger_reconciliation_or_policy_cannot_reach_composer(
    tmp_path: Path,
) -> None:
    outcome = await _coordinator(ScriptedAuditor(mode="edit")).run(_gate_invocation(tmp_path))
    assert outcome.review_bundle is not None
    bundle = outcome.review_bundle
    request = _reviewed_request(bundle)
    composer = RecordingComposer()
    gate = GatedReviewedCorrectionComposer(composer)

    forged_ledger = _model_read_ledger(_tag_prompt("entity:dog"), "dog")
    with pytest.raises(ValueError, match="ledger hash"):
        gate.compose(
            "execution-1",
            bundle=bundle.model_copy(update={"ledger": forged_ledger}),
            request=request,
        )
    assert composer.calls == 0

    forged_reconciliation = bundle.reconciliation.model_copy(
        update={"reason_codes": ("forged_reconciliation",)}
    )
    with pytest.raises(ValueError, match="reconciliation"):
        gate.compose(
            "execution-1",
            bundle=bundle.model_copy(update={"reconciliation": forged_reconciliation}),
            request=request,
        )
    assert composer.calls == 0

    with pytest.raises(ValueError, match="policy"):
        gate.compose(
            "execution-1",
            bundle=bundle,
            request=replace(
                request,
                policy=CorrectionPolicy(preservation_mode="pixel_exact", max_extra_vlm_calls=1),
            ),
        )
    assert composer.calls == 0


@pytest.mark.asyncio
async def test_exact_reviewed_plan_reaches_composer_only_after_hash_checks(tmp_path: Path) -> None:
    outcome = await _coordinator(ScriptedAuditor(mode="edit")).run(_gate_invocation(tmp_path))
    assert outcome.review_bundle is not None
    request = _reviewed_request(outcome.review_bundle)
    composer = RecordingComposer()

    result = GatedReviewedCorrectionComposer(composer).compose(
        "execution-1",
        bundle=outcome.review_bundle,
        request=request,
    )

    assert composer.calls == 1
    assert cast(object, result) == ("execution-1", request)


def test_gate_invocation_rejects_prompt_and_image_identity_mismatch(tmp_path: Path) -> None:
    invocation = _gate_invocation(tmp_path)
    wrong_planning = invocation.planning.model_copy(update={"request_id": "other-job"})

    with pytest.raises(ValueError, match="another correction request"):
        CorrectionGateInvocation(
            request=invocation.request,
            planning=wrong_planning,
            audit=invocation.audit,
        )


@pytest.mark.asyncio
async def test_gate_maps_unexpected_planner_and_auditor_failures_to_review(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    class FailingPlanner(RequirementPlannerService):
        async def plan(
            self, _invocation: RequirementPlanningInvocation
        ) -> RequirementPlanningResult:
            raise RuntimeError("fixture planner failure")

    class FailingAuditor:
        def audit(self, _invocation: AuditInvocation) -> AuditExecution:
            raise RuntimeError("fixture auditor failure")

    invocation = _gate_invocation(tmp_path)
    planner_failure = RequirementAuditCoordinator(
        planner=make_requirement_planner_service(
            FailingPlanner,
            qwen=UnusedQwenProvider(),
            include_source_image=False,
            primary_repair_attempts=0,
            max_attempts=4,
        ),
        auditor=ScriptedAuditor(),
    )
    audit_failure = RequirementAuditCoordinator(
        planner=make_requirement_planner_service(
            include_source_image=False,
            qwen=UnusedQwenProvider(),
            primary_repair_attempts=0,
            max_attempts=4,
        ),
        auditor=FailingAuditor(),
    )

    assert (await planner_failure.run(invocation)).reason_codes == ("planner_execution_failed",)
    assert [record.getMessage() for record in caplog.records] == ["planner_unexpected_error"]
    # The unexpected audit failure names its closed class (the type alone, never the message).
    assert (await audit_failure.run(invocation)).reason_codes == (
        "audit_execution_failed",
        "audit_error_class:runtime_error",
    )


@pytest.mark.asyncio
async def test_gate_cancellation_waits_for_auditor_thread_to_finish(tmp_path: Path) -> None:
    entered = threading.Event()
    release = threading.Event()
    finished = threading.Event()

    class BlockingAuditor(ScriptedAuditor):
        def audit(self, invocation: AuditInvocation) -> AuditExecution:
            entered.set()
            assert release.wait(timeout=1.0)
            try:
                raise RuntimeError("drained fixture failure")
            finally:
                finished.set()

    task = asyncio.create_task(
        _coordinator(BlockingAuditor(mode="edit")).run(_gate_invocation(tmp_path))
    )
    assert await asyncio.to_thread(entered.wait, 1.0)

    task.cancel()
    await asyncio.sleep(0.02)
    assert not task.done()
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert finished.is_set()


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["execution", "plan", "reconciliation"])
async def test_gate_rejects_invalid_audit_execution_shapes(tmp_path: Path, mode: str) -> None:
    class InvalidAuditor(ScriptedAuditor):
        def audit(self, invocation: AuditInvocation) -> AuditExecution:
            if mode == "execution":
                return cast(AuditExecution, object())
            execution = super().audit(invocation)
            if mode == "plan":
                return replace(execution, plan=cast(AuditPlan, object()))
            assert execution.reconciliation is not None
            forged = execution.reconciliation.model_copy(
                update={"reason_codes": ("fixture-mismatch",)}
            )
            return replace(execution, reconciliation=forged)

    outcome = await _coordinator(InvalidAuditor()).run(_gate_invocation(tmp_path))

    expected = {
        "execution": "audit_execution_invalid",
        "plan": "audit_plan_invalid",
        "reconciliation": "reconciliation_mismatch",
    }
    assert outcome.status is PreEditorStatus.NEEDS_REVIEW
    assert outcome.reason_codes == (expected[mode],)


@pytest.mark.asyncio
async def test_pre_editor_outcome_rejects_inconsistent_terminal_evidence(
    tmp_path: Path,
) -> None:
    outcome = await _coordinator(ScriptedAuditor(mode="edit")).run(_gate_invocation(tmp_path))
    assert outcome.review_bundle is not None
    bundle = outcome.review_bundle

    invalid_payloads = (
        {
            "status": PreEditorStatus.NEEDS_REVIEW,
            "reason_codes": ("duplicate", "duplicate"),
            "request_id": bundle.request_id,
        },
        {
            "status": PreEditorStatus.NEEDS_REVIEW,
            "reason_codes": ("digest-without-ledger",),
            "request_id": bundle.request_id,
            "ledger_sha256": bundle.ledger_sha256,
        },
        {
            "status": PreEditorStatus.NEEDS_REVIEW,
            "reason_codes": ("wrong-ledger-digest",),
            "request_id": bundle.request_id,
            "ledger": bundle.ledger,
            "ledger_sha256": "f" * 64,
        },
        {
            "status": PreEditorStatus.AWAITING_REVIEW,
            "reason_codes": ("missing-bundle",),
            "request_id": bundle.request_id,
        },
        {
            "status": PreEditorStatus.NEEDS_REVIEW,
            "reason_codes": ("terminal-with-bundle",),
            "request_id": bundle.request_id,
            "ledger": bundle.ledger,
            "ledger_sha256": bundle.ledger_sha256,
            "audit_plan_sha256": bundle.audit_plan_sha256,
            "review_bundle": bundle,
        },
    )
    for payload in invalid_payloads:
        with pytest.raises(ValueError):
            PreEditorOutcome.model_validate(payload)


def test_gate_type_guards_reject_non_contract_objects() -> None:
    with pytest.raises(TypeError, match="planner"):
        RequirementAuditCoordinator(
            planner=cast(RequirementPlannerService, object()),
            auditor=ScriptedAuditor(),
        )
    with pytest.raises(TypeError, match="auditor"):
        RequirementAuditCoordinator(
            planner=make_requirement_planner_service(
                include_source_image=False,
                qwen=UnusedQwenProvider(),
                primary_repair_attempts=0,
                max_attempts=4,
            ),
            auditor=cast(ScriptedAuditor, object()),
        )
    with pytest.raises(TypeError, match="composer"):
        GatedReviewedCorrectionComposer(cast(ReviewedCorrectionComposer, object()))


def test_gate_invocation_rejects_invalid_types_and_audit_ownership(tmp_path: Path) -> None:
    invocation = _gate_invocation(tmp_path)
    with pytest.raises(TypeError, match="request"):
        CorrectionGateInvocation(
            request=cast(CorrectionRequest, object()),
            planning=invocation.planning,
            audit=invocation.audit,
        )
    with pytest.raises(TypeError, match="planning"):
        CorrectionGateInvocation(
            request=invocation.request,
            planning=cast(RequirementPlanningInvocation, object()),
            audit=invocation.audit,
        )
    with pytest.raises(TypeError, match="audit"):
        CorrectionGateInvocation(
            request=invocation.request,
            planning=invocation.planning,
            audit=cast(AuditInvocation, object()),
        )

    other_request = invocation.request.model_copy(update={"request_id": "other-job"})
    with pytest.raises(ValueError, match="another correction request"):
        CorrectionGateInvocation(
            request=invocation.request,
            planning=invocation.planning,
            audit=replace(invocation.audit, request=other_request),
        )

    ledger = _model_read_ledger(invocation.planning.original_prompt, "cat")
    with pytest.raises(ValueError, match="owns the audit requirement ledger"):
        CorrectionGateInvocation(
            request=invocation.request,
            planning=invocation.planning,
            audit=replace(invocation.audit, trusted_requirement_ledger=ledger),
        )


@pytest.mark.asyncio
async def test_gate_rejects_invalid_run_and_compose_argument_types(tmp_path: Path) -> None:
    coordinator = _coordinator(ScriptedAuditor())
    with pytest.raises(TypeError, match="gate invocation"):
        await coordinator.run(cast(CorrectionGateInvocation, object()))

    outcome = await coordinator.run(_gate_invocation(tmp_path))
    assert outcome.review_bundle is not None
    composer = GatedReviewedCorrectionComposer(RecordingComposer())
    request = _reviewed_request(outcome.review_bundle)
    with pytest.raises(TypeError, match="review bundle"):
        composer.compose(
            "execution-1",
            bundle=cast(CorrectionReviewBundle, object()),
            request=request,
        )
    with pytest.raises(TypeError, match="support request"):
        composer.compose(
            "execution-1",
            bundle=outcome.review_bundle,
            request=cast(SupportAssemblyRequest, object()),
        )


def test_gate_planning_identity_rejects_prompt_provenance_and_image_changes(
    tmp_path: Path,
) -> None:
    invocation = _gate_invocation(tmp_path)
    original = invocation.planning.original_prompt
    enhanced = build_prompt_envelope(
        prompt_id="enhanced-prompt",
        role=PromptRole.ENHANCED,
        raw_content="Add dramatic lighting.",
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )
    mutations = (
        invocation.planning.model_copy(
            update={"original_prompt": original.model_copy(update={"raw_content": "cat"})}
        ),
        invocation.planning.model_copy(
            update={"original_prompt": original.model_copy(update={"sha256": "f" * 64})}
        ),
        invocation.planning.model_copy(update={"enhanced_prompt": enhanced}),
        invocation.planning.model_copy(
            update={
                "source_image": invocation.planning.source_image.model_copy(update={"width": 7})
            }
        ),
    )
    for planning in mutations:
        with pytest.raises(ValueError):
            CorrectionGateInvocation(
                request=invocation.request,
                planning=planning,
                audit=invocation.audit,
            )

    with pytest.raises(ValueError, match="cloud consent"):
        CorrectionGateInvocation(
            request=invocation.request,
            planning=invocation.planning.model_copy(update={"allow_cloud": True}),
            audit=invocation.audit,
        )

    request_with_enhanced = invocation.request.model_copy(
        update={"enhanced_prompt": enhanced.raw_content}
    )
    with pytest.raises(ValueError, match="enhanced prompt"):
        CorrectionGateInvocation(
            request=request_with_enhanced,
            planning=invocation.planning,
            audit=replace(invocation.audit, request=request_with_enhanced),
        )


@pytest.mark.asyncio
async def test_review_bundle_integrity_rejects_forged_typed_claims(tmp_path: Path) -> None:
    outcome = await _coordinator(ScriptedAuditor(mode="edit")).run(_gate_invocation(tmp_path))
    assert outcome.review_bundle is not None
    bundle = outcome.review_bundle
    request = _reviewed_request(bundle)
    composer = GatedReviewedCorrectionComposer(RecordingComposer())
    incomplete = bundle.ledger.model_copy(update={"status": LedgerStatus.NEEDS_REVIEW})
    forged = (
        bundle.model_copy(update={"ledger": object()}),
        bundle.model_copy(update={"ledger": incomplete, "ledger_sha256": incomplete.sha256}),
        bundle.model_copy(update={"original_prompt_id": "other-prompt"}),
        bundle.model_copy(update={"audit_plan": object()}),
        bundle.model_copy(update={"audit_plan_sha256": "f" * 64}),
        bundle.model_copy(update={"reconciliation": object()}),
    )
    for invalid_bundle in forged:
        with pytest.raises(ValueError):
            composer.compose(
                "execution-1",
                bundle=invalid_bundle,
                request=request,
            )
