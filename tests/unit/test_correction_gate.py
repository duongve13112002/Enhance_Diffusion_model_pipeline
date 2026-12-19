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
    PromptPreflightEvidence,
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
from tests.support.vlm_backend_profiles import bind_used_roles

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
        super().__init__(route_resolver=lambda _capability: None, host_contact_base_fraction=None)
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
        # n7gen1: a raised error is a compile failure, not a budget failure, names its class
        # and shares the one model-neutral reason-code family.
        assert outcome.reason_codes == ("prompt_compile_failed",)
        assert outcome.prompt_preflight is not None
        assert outcome.prompt_preflight.outcome == "compile_failed"
        assert outcome.prompt_preflight.error_class == type(error).__name__
        assert outcome.review_bundle is None


@pytest.mark.asyncio
async def test_pre_review_plain_false_keeps_the_generic_budget_code(tmp_path: Path) -> None:
    coordinator = _coordinator(ScriptedAuditor(mode="edit"))
    coordinator._pre_review_check = lambda _plan, _invocation: False
    outcome = await coordinator.run(_gate_invocation(tmp_path))
    assert outcome.reason_codes == ("prompt_budget_unsupported",)
    assert outcome.prompt_preflight is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "evidence",
    [
        PromptPreflightEvidence(
            outcome="characters_exceeded",
            route_id="route-a",
            model_family="flux2-klein",
            prompt_characters=20000,
            max_prompt_characters=16384,
            max_tokens=512,
        ),
        PromptPreflightEvidence(
            outcome="tokens_exceeded",
            route_id="route-a",
            prompt_characters=1538,
            max_prompt_characters=16384,
            prompt_tokens=600,
            max_tokens=512,
        ),
        PromptPreflightEvidence(
            outcome="compile_failed",
            route_id="route-a",
            prompt_characters=900,
            max_prompt_characters=16384,
            max_tokens=512,
            error_class="FluxPromptTokenizerError",
        ),
    ],
)
async def test_pre_review_refusal_persists_its_measurement_under_its_own_code(
    tmp_path: Path, evidence: PromptPreflightEvidence
) -> None:
    coordinator = _coordinator(ScriptedAuditor(mode="edit"))
    coordinator._pre_review_check = lambda _plan, _invocation: evidence
    outcome = await coordinator.run(_gate_invocation(tmp_path))
    assert outcome.status is PreEditorStatus.NEEDS_REVIEW
    assert outcome.reason_codes == (f"prompt_{evidence.outcome}",)
    assert outcome.prompt_preflight == evidence
    assert outcome.review_bundle is None
    # The measurement is part of the persisted outcome bytes (``outcome.model_dump_json``).
    stored = json.loads(outcome.model_dump_json())["prompt_preflight"]
    assert stored["outcome"] == evidence.outcome
    assert stored["max_tokens"] == 512
    assert "prompt_text" not in stored


@pytest.mark.parametrize(
    "fields",
    [
        {"outcome": "characters_exceeded", "prompt_characters": 10, "max_prompt_characters": 10},
        {"outcome": "characters_exceeded"},
        {
            "outcome": "tokens_exceeded",
            "prompt_characters": 5,
            "max_prompt_characters": 10,
            "prompt_tokens": 512,
            "max_tokens": 512,
        },
        {
            "outcome": "tokens_exceeded",
            "prompt_characters": 50,
            "max_prompt_characters": 10,
            "prompt_tokens": 600,
            "max_tokens": 512,
        },
        {"outcome": "compile_failed"},
        {"outcome": "compile_failed", "error_class": "ValueError", "prompt_tokens": 3},
        {"outcome": "compile_failed", "error_class": "bad class name"},
    ],
)
def test_prompt_preflight_evidence_refuses_inconsistent_measurements(
    fields: dict[str, Any],
) -> None:
    with pytest.raises(ValueError):
        PromptPreflightEvidence(**fields)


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
    assert outcome.reason_codes == (compiler_code or "prompt_budget_unsupported",)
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


def _real_png_bytes(width: int = 8, height: int = 8) -> bytes:
    import io

    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (width, height), (30, 60, 90)).save(buf, format="PNG")
    return buf.getvalue()


def test_validate_bundle_integrity_checks_placement_receipt_writers(tmp_path: Path) -> None:
    from image_correction.correction_gate import BundleRefusalError, _validate_bundle_integrity
    from tests.unit.test_automatic_add_record import _auto_reference_job

    value, auto_ev = _auto_reference_job(tmp_path)
    bundle = value.accept()
    receipt = value.outcome.placement_receipt
    assert receipt is not None and auto_ev.model_text_reading is not None
    bundle = bundle.model_copy(update={"placement_receipt": receipt})
    _validate_bundle_integrity(bundle)

    # Mismatched placement_receipt.model_id (while auto_references is signed) fails writer check.
    with pytest.raises(BundleRefusalError, match="model-text reading writer differs"):
        _validate_bundle_integrity(
            bundle.model_copy(
                update={"placement_receipt": receipt.model_copy(update={"model_id": "other-model"})}
            )
        )

    with pytest.raises(BundleRefusalError, match="audit receipt does not match"):
        _validate_bundle_integrity(
            bundle.model_copy(
                update={"placement_receipt": receipt.model_copy(update={"request_id": "other"})}
            )
        )

    with pytest.raises(BundleRefusalError, match="two audit receipts"):
        _validate_bundle_integrity(bundle.model_copy(update={"qwen_live_receipt": receipt}))


@pytest.mark.asyncio
async def test_path_b_automatic_placement_review_forwards_placement_answerers(
    tmp_path: Path,
) -> None:
    from image_correction.audit_service import QwenAuditExecutionReceipt
    from image_correction.auto_reference_evidence import AutoReferenceEvidence
    from image_correction.auto_reference_stage import AutoReferenceStage, AutoReferenceStageResult
    from image_correction.config import load_runtime_settings
    from tests.unit.reviewed_placement_fixtures import placement_fixture

    root = Path(__file__).resolve().parents[2]
    fx = placement_fixture("A3")
    raw = json.loads(fx.stopped_evidence_bytes)
    dev = load_runtime_settings("configs/dev.yaml", root).settings
    assert dev.correction is not None
    receipt = QwenAuditExecutionReceipt.model_validate(raw["placement_receipt"])

    class StubPlacementStage(AutoReferenceStage):
        def run(self, **kwargs: Any) -> AutoReferenceStageResult:
            ledger = kwargs["ledger"]
            stopped_sha = canonical_plan_sha256(kwargs["plan"])
            bound_receipt = receipt.model_copy(
                update={
                    "request_id": "gate-job",
                    "source_sha256": SOURCE_SHA,
                    "original_prompt_sha256": ledger.original_prompt_sha256,
                    "plan_sha256": stopped_sha,
                }
            )
            ev = AutoReferenceEvidence.model_validate(
                {
                    "schema_version": "auto-reference-evidence-v1",
                    "trigger": "on_vlm_mismatch",
                    "ledger_sha256": ledger.sha256,
                    "destination": "local",
                    "bundle_id": None,
                    "bundle_sha256": None,
                    "threshold_set_digest": None,
                    "request_sha256": None,
                    "keywords": (),
                    "excluded": (),
                    "retrieval_failure": None,
                    "audit_calls": 0,
                    "audit_response_sha256s": (),
                    "placement_response_sha256s": (bound_receipt.response_sha256,),
                    "plan_synthesis": None,
                    "model_text_reading": None,
                    "cap_reasons": (),
                }
            )
            return AutoReferenceStageResult(
                evidence=ev,
                plan=kwargs["plan"],
                placement_proposal=fx.proposal.evidence.model_copy(
                    update={"stopped_plan_sha256": stopped_sha}
                ),
                placement_receipt=bound_receipt,
                placement_answerers=("qwen35-2b", "qwen35-2b-repair"),
                placement_prompt_sha256="1" * 64,
            )

    stub_stage = object.__new__(StubPlacementStage)
    coordinator = RequirementAuditCoordinator(
        planner=make_requirement_planner_service(
            include_source_image=False,
            qwen=UnusedQwenProvider(),
            primary_repair_attempts=0,
            max_attempts=4,
        ),
        auditor=ScriptedAuditor(mode="no_op"),
        auto_references=stub_stage,
    )
    outcome = await coordinator.run(_gate_invocation(tmp_path))
    assert outcome.status is PreEditorStatus.NEEDS_REVIEW
    assert outcome.reason_codes == ("placement_attestation_required",)
    assert outcome.placement_answerers == ("qwen35-2b", "qwen35-2b-repair")


@pytest.mark.asyncio
@pytest.mark.parametrize("retrieval_unavailable", [False, True])
async def test_path_a_placement_with_auto_references_rewrites_and_settles(
    tmp_path: Path, project_tmp: Path, project_root: Path, retrieval_unavailable: bool
) -> None:
    import time
    from contextlib import contextmanager
    from datetime import UTC, datetime, timedelta

    import httpx

    from image_correction.audit_plan import EditOperationKind
    from image_correction.audit_service import QwenAuditService
    from image_correction.auto_reference_artifacts import store_replies
    from image_correction.auto_reference_stage import AutoReferenceStage
    from image_correction.auto_reference_synthesis import canonical_sha256, edit_instruction
    from image_correction.automatic_placement import (
        accept_automatic_placement,
        decode_record,
        placement_limits,
    )
    from image_correction.config import (
        RuntimeSettings,
        load_runtime_settings,
        resolve_runtime_settings,
    )
    from image_correction.correction_jobs import (
        CorrectionArtifactKind,
        CorrectionJobState,
        CorrectionJobStore,
        CorrectionStoreLimits,
    )
    from image_correction.correction_runtime import correction_request_sha256
    from image_correction.paths import ProjectPaths
    from image_correction.qwen_client import QwenClient
    from image_correction.reviewed_authorizations import (
        ReviewedExecutionRegistry,
        runtime_config_sha256,
    )
    from image_correction.vlm_prompts import VlmPromptRenderer
    from tests.config_factories import TestQwenClientConfig as QwenClientConfig
    from tests.integration.test_qwen_audit_service import response as qwen_response
    from tests.support.audit_kinds import COMMITTED_AUDIT_NA_KINDS
    from tests.support.generation_polarity import stated_ledger
    from tests.support.model_ledger_fixtures import annotated_model_ledger
    from tests.support.model_text import configured_clear_reader, enable_fixture_reader
    from tests.unit.auto_reference_doubles import Ref, ScriptedJudge, build_bundle
    from tests.unit.reviewed_placement_fixtures import TEST_GUARD
    from tests.unit.test_auto_reference_client import Service
    from tests.unit.test_auto_reference_client import _client as knowledge_client
    from tests.unit.test_auto_reference_stage import Harness

    png = _real_png_bytes(8, 8)
    png_sha = hashlib.sha256(png).hexdigest()
    runs_dir = project_tmp / "runs" / "path-a-gate"
    runs_dir.mkdir(parents=True, exist_ok=True)
    source_path = runs_dir / "source.png"
    source_path.write_bytes(png)

    prompt_text = "entity:a hat, entity:a cat"
    original = build_prompt_envelope(
        prompt_id="original-prompt",
        role=PromptRole.ORIGINAL,
        raw_content=prompt_text,
        declared_format=PromptFormat.TAGS,
    )
    raw_ledger = annotated_model_ledger(original)
    ledger = stated_ledger(
        raw_ledger.model_copy(
            update={
                "requirements": tuple(
                    item.model_copy(
                        update={"source": item.source.model_copy(update={"provider_id": "local"})}
                    )
                    for item in raw_ledger.requirements
                )
            }
        )
    )
    req_id = ledger.requirements[0].id
    cat_req_id = ledger.requirements[1].id

    class ExactLedgerPlanner(RequirementPlannerService):
        async def plan(
            self, _invocation: RequirementPlanningInvocation
        ) -> RequirementPlanningResult:
            return RequirementPlanningResult(
                ledger=ledger, decision=PlannerServiceDecision.COMPLETE, fallback_used=False
            )

    policy = CorrectionPolicy(
        allow_global_edit=True,
        placement_approval="review_required",
        preservation_mode="semantic",
        max_extra_vlm_calls=1,
    )
    request = CorrectionRequest(
        request_id="path-a-gate-job",
        original_prompt=prompt_text,
        enhanced_prompt=None,
        source_image_id="source-1",
        source_sha256=png_sha,
        source_size=ImageSize(width=8, height=8),
        user_selections={},
        explicit_reference_ids=(),
        policy=policy,
        provider_profile_id="test-profile",
        output_dir="runs/path-a-gate",
        upstream_metadata={"fixture": "path-a-gate"},
    )
    attachment = LocalImageAttachment(
        ImageManifestEntry(label="SOURCE", image_id="source-1", sha256=png_sha, width=8, height=8),
        source_path,
    )
    invocation = CorrectionGateInvocation(
        request=request,
        planning=RequirementPlanningInvocation(
            edit_instruction=False,
            request_id=request.request_id,
            allow_cloud=False,
            original_prompt=original,
            source_image=PlannerImage(
                image_id="source-1",
                sha256=png_sha,
                media_type="image/png",
                width=8,
                height=8,
                data=png,
            ),
        ),
        audit=AuditInvocation(
            request=request,
            source_image=attachment,
            change_kind_ceiling=UNGATED_CHANGE_KINDS,
        ),
        deadline_monotonic=time.monotonic() + 60.0,
    )

    class GateScriptedTransport:
        def __init__(self) -> None:
            self.replies = [
                json.dumps(
                    {
                        "r0": {
                            "requirement": ledger.requirements[0].text,
                            "evidence": "The hat is missing.",
                            "answer": "no - missing",
                        },
                        "r1": {
                            "requirement": ledger.requirements[1].text,
                            "evidence": "The cat is visible.",
                            "answer": "yes - clearly shown",
                        },
                    }
                ),
                json.dumps(
                    {
                        "r0": {
                            "requirement": ledger.requirements[0].text,
                            "instruction": "Initial vague add hat instruction.",
                            "action": "add_missing_object",
                            "target": "hat",
                            "selection": "one",
                        }
                    }
                ),
                json.dumps(
                    {
                        "object": "hat",
                        "count_form": "unquantified",
                        "count_value": 1,
                        "count_span": "a hat",
                        "existing_boxes": [],
                        "visible_count": 0,
                        "keep": {
                            "k0": {
                                "item": ledger.requirements[1].text,
                                "boxes": [[700, 700, 900, 900]],
                            }
                        },
                        "scene_objects": [],
                        "new_boxes": [[100, 100, 400, 400]],
                        "status": "proposed",
                    }
                ),
            ]
            self.index = 0

        def create_completion(self, **_kwargs: Any) -> dict[str, Any]:
            content = self.replies[self.index]
            self.index += 1
            return qwen_response(content)

        def close(self) -> None:
            return None

    transport = GateScriptedTransport()

    @contextmanager
    def qwen_client_context() -> Any:
        with QwenClient(
            project_root=project_tmp,
            config=QwenClientConfig(
                base_url="http://127.0.0.1:8080/v1", expected_model="qwen35-2b"
            ),
            transport=transport,
        ) as client:
            yield client

    raw_cfg = load_runtime_settings("configs/dev.yaml", project_root).settings.model_dump(
        mode="python"
    )
    raw_cfg["placement_semantic_guard"] = TEST_GUARD.model_dump(mode="python")
    raw_cfg["correction"]["review"]["automatic_add"]["placement_fallback"] = "primary_only"
    enable_fixture_reader(raw_cfg)
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(raw_cfg), project_tmp)

    auditor = QwenAuditService(
        paths=ProjectPaths(project_tmp),
        renderer=VlmPromptRenderer(project_root),
        client_context=qwen_client_context,
        protocol="observation_first_v1",
        not_applicable_kinds=COMMITTED_AUDIT_NA_KINDS,
        placement=replace(
            placement_limits(
                resolved.settings.placement_planning,
                resolved.settings.placement_semantic_guard,
                automatic=True,
            ),
            planning_budget_seconds=600.0,
        ),
    )

    harness = Harness(project_tmp, ledger)
    built = build_bundle(
        [
            (req_id, "a hat", [Ref("hat-1", raw=0.9)]),
            (cat_req_id, "a cat", [Ref("cat-1", raw=0.2)]),
        ],
        job_id=request.request_id,
        ledger_sha256=ledger.sha256,
        request_k=2,
        frozen_at=harness.stage._clock(),
        max_age_seconds=3600,
    )
    service = Service(built)
    if retrieval_unavailable:
        service.override = lambda _req: httpx.Response(503)

    stage_kwargs: dict[str, Any] = {
        "settings": harness.stage._settings,
        "planner_settings": harness.stage._planner_settings,
        "client_factory": lambda: knowledge_client(service),
        "judge": ScriptedJudge(default="absent"),
        "model_text_reader": configured_clear_reader(resolved),
        "project_root": project_tmp,
        "max_source_bytes": 16_777_216,
        "clock": harness.stage._clock,
    }
    stage = AutoReferenceStage(**stage_kwargs)

    coordinator = RequirementAuditCoordinator(
        planner=make_requirement_planner_service(
            ExactLedgerPlanner,
            qwen=UnusedQwenProvider(),
            include_source_image=False,
            primary_repair_attempts=0,
            max_attempts=4,
        ),
        auditor=auditor,
        auto_references=stage,
    )
    outcome = await coordinator.run(invocation)
    assert outcome.status is PreEditorStatus.NEEDS_REVIEW
    assert outcome.reason_codes == ("placement_not_permitted",)
    assert outcome.placement_proposal is not None
    assert outcome.auto_references is not None
    assert outcome.placement_answerers == ("qwen35-2b",)
    if retrieval_unavailable:
        assert outcome.auto_references.cap_reasons == ("auto_reference_retrieval_unavailable",)
        assert (
            outcome.placement_proposal.edits[0].instruction == "Initial vague add hat instruction."
        )
        assert outcome.auto_references.model_text_reading is None
    else:
        assert outcome.auto_references.cap_reasons == ()
        assert outcome.placement_proposal.edits[0].instruction == edit_instruction(
            EditOperationKind.ADD, ("a hat",)
        )
        assert outcome.auto_references.model_text_reading is not None
        assert outcome.auto_references.model_text_reading.writers

    # End-to-end settlement through accept_automatic_placement and registry lookup.
    store_dir = runs_dir / "store"
    store_dir.mkdir(parents=True, exist_ok=True)
    store = CorrectionJobStore(
        project_tmp,
        store_dir / "jobs.sqlite3",
        store_dir / "artifacts",
        CorrectionStoreLimits(
            busy_timeout_ms=1000,
            handoff_max_attempts=3,
            handoff_retry_backoff_seconds=0.05,
            max_transaction_records=3,
            max_recovery_jobs=10,
            retention_seconds=0,
        ),
    )
    job, _ = store.create_job(
        request.request_id,
        actor_id="actor-1",
        idempotency_key="path-a-gate",
        request_sha256=correction_request_sha256(request, source_bytes=png, reference_bundle=None),
        candidate_review_mode="automatic",
        deadline_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    for st_val in (CorrectionJobState.QUEUED, CorrectionJobState.PLANNING):
        job = store.transition(job.job_id, st_val, expected_etag=job.etag)
    store.add_artifact(
        job.job_id,
        CorrectionArtifactKind.REQUEST,
        "application/json",
        request.model_dump_json().encode("utf-8"),
    )
    store.add_artifact(job.job_id, CorrectionArtifactKind.SOURCE_IMAGE, "image/png", png)
    assert outcome.placement_receipt is not None and outcome.auto_reference_payload is not None
    if outcome.auto_reference_payload.replies:
        store_replies(store, job.job_id, outcome.auto_reference_payload.replies)
    if outcome.auto_reference_payload.bundle_bytes is not None:
        store.add_artifact(
            job.job_id,
            CorrectionArtifactKind.AUTO_REFERENCE_BUNDLE,
            "application/json",
            outcome.auto_reference_payload.bundle_bytes,
        )
        for blob_id in sorted(outcome.auto_reference_payload.blobs):
            media_type, blob_bytes = outcome.auto_reference_payload.blobs[blob_id]
            store.add_artifact(
                job.job_id, CorrectionArtifactKind.AUTO_REFERENCE_IMAGE, media_type, blob_bytes
            )
    store.add_artifact(
        job.job_id,
        CorrectionArtifactKind.PLANNING_EVIDENCE,
        "application/json",
        outcome.model_dump_json().encode("utf-8"),
    )
    config_sha = runtime_config_sha256(resolved)
    registry = ReviewedExecutionRegistry(store, config_sha256=config_sha, resolved=resolved)
    correction = resolved.settings.correction
    assert correction is not None
    bundle = accept_automatic_placement(
        store=store,
        registry=registry,
        request=request,
        job=job,
        outcome=outcome,
        planning=resolved.settings.placement_planning,
        guard=resolved.settings.placement_semantic_guard,
        limits=correction.review.automatic_add,  # type: ignore[arg-type]
        config_sha256=config_sha,
        service_id=correction.candidate_policy.ordered_service_ids[0],
        capability_id="cap-path-a",
        editor_seed=correction.review.placement_editor_seed,
    )
    assert bundle.auto_references == outcome.auto_references
    rec_bytes = next(
        store.read_artifact(item.artifact_id)
        for item in store.artifacts_for_job(job.job_id)
        if item.kind is CorrectionArtifactKind.AUTOMATIC_PLACEMENT
    )
    assert decode_record(rec_bytes).auto_references_sha256 == canonical_sha256(
        outcome.auto_references.model_dump(mode="json")
    )
    assert registry.resolve_placement(job.job_id, actor_id=job.actor_id) is not None


def test_auto_reference_configuration_override_and_refusals(project_root: Path) -> None:
    from pydantic import ValidationError

    from image_correction.config import RuntimeSettings, load_runtime_settings
    from image_correction.requirement_runtime import auto_reference_stage_from_settings
    from tests.support.model_text import enable_fixture_reader

    base = load_runtime_settings("configs/dev.yaml", project_root)
    raw = base.settings.model_dump(mode="python")
    enable_fixture_reader(raw)
    knowledge_cfg = {
        "base_url": "http://127.0.0.1:8095",
        "allow_remote_endpoint": False,
        "api_key_file": ".secrets/correction-retrieval.key",
        "tls_ca_bundle_file": None,
        "connect_timeout_seconds": 5.0,
        "read_timeout_seconds": 30.0,
        "total_deadline_seconds": 120.0,
        "max_attempts": 3,
        "retry_backoff_seconds": 0.5,
        "cancel_poll_interval_seconds": 0.05,
        "max_bundle_bytes": 8388608,
        "max_blob_bytes": 16777216,
        "max_total_blob_bytes": 67108864,
        "allowed_media_types": ["image/png", "image/jpeg", "image/webp"],
    }
    raw["correction"]["references"]["mode"] = "auto"
    raw["correction"]["references"]["knowledge"] = knowledge_cfg
    raw["correction"]["references"]["negation_judgement"] = {"mode": "vlm", "timeout_seconds": 30}
    raw["correction"]["references"]["total_reference_limit"] = 4
    overridden = RuntimeSettings.model_validate(bind_used_roles(raw))
    assert overridden.correction is not None
    assert overridden.correction.references.mode == "auto"
    assert overridden.correction.references.total_reference_limit == 4

    # Refusal 1a: mode auto + negation_judgement ledger without authority or vlm refused.
    bad_ledger = load_runtime_settings("configs/dev.yaml", project_root).settings.model_dump(
        mode="python"
    )
    enable_fixture_reader(bad_ledger)
    bad_ledger["correction"]["references"]["mode"] = "auto"
    bad_ledger["correction"]["references"]["knowledge"] = knowledge_cfg
    bad_ledger["correction"]["references"]["negation_judgement"] = {
        "mode": "ledger",
        "timeout_seconds": None,
    }
    with pytest.raises(ValidationError, match="frozen_reuse_unproven_negation refuse"):
        RuntimeSettings.model_validate(bad_ledger)

    # Refusal 1b: mode auto + negation_judgement ledger + listed planner authority refused.
    planner_role = bad_ledger["vlm"]["roles"]["planner"]
    bad_ledger["requirement_planner"]["language_fields"]["authority"] = [
        {
            "provider_id": "local",
            "model": bad_ledger["vlm"]["providers"][planner_role]["model_id"],
            "report_path": "runs/double.json",
            "report_sha256": "0" * 64,
        }
    ]
    with pytest.raises(ValidationError, match=r"language_fields\.authority must be empty"):
        RuntimeSettings.model_validate(bad_ledger)

    # Refusal 2: mode auto without knowledge block refused.
    bad_knowledge = dict(raw)
    bad_knowledge["correction"] = {
        **raw["correction"],
        "references": {**raw["correction"]["references"], "knowledge": None},
    }
    with pytest.raises(ValidationError, match="knowledge"):
        RuntimeSettings.model_validate(bad_knowledge)

    # Refusal 3: placement_fallback replan without fallback_service_ids refused.
    bad_replan = load_runtime_settings("configs/dev.yaml", project_root).settings.model_dump(
        mode="python"
    )
    bad_replan["correction"]["review"]["automatic_add"]["placement_fallback"] = "replan"
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(bad_replan)
    assert auto_reference_stage_from_settings is not None
