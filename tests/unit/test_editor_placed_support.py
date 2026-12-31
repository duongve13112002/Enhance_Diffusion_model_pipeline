"""R3-ADD-EDITOR-PLACED (decision 289a): support assembly of an editor-placed ADD plan.

Requirements: R-193, R-235, R-218 (route-bound evidence), R-050 (no false pass). Pre-mortem
rows (tasks/archive/closed-20261231/R3_ADD_EDITOR_PLACED_PREMORTEM_GEMINI.md) are named per test.
SAM is a labelled double that must stay unused: an editor-placed plan has no host to segment.
"""

from __future__ import annotations

import hashlib
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

import image_correction.support_assembly as assembly_module
from image_correction.candidate_coordinator import _may_advance
from image_correction.correction_pipeline import (
    CorrectionPipeline,
    PipelineStage,
    PipelineStatus,
    SupportStatus,
)
from image_correction.deterministic_composite import (
    EDITOR_PLACED_ROUTE_MASK_BOUND,
    NATIVE_ONLY_PRESERVATION,
)
from image_correction.editor_contracts import MaskTransport, RegionSupportKind
from image_correction.evaluation_replay import (
    PlannerEvidenceSource,
    ReviewedPlanProvenance,
    ReviewedPlanReplay,
    canonical_plan_sha256,
)
from image_correction.placement_authority import (
    _PLACEMENT_RESOLUTION_KEY,
    RegistryResolvedEditorPlacement,
    RegistryResolvedPlacement,
)
from image_correction.support_assembly import (
    SupportAssemblyEvidence,
    SupportAssemblyRequest,
    assemble_correction_pipeline_input,
)
from tests.unit.test_candidate_coordinator import route
from tests.unit.test_editor_placed_plan import cat_plan_payload, validate
from tests.unit.test_missing_object_placement import CAT_PROMPT, approved
from tests.unit.test_support_assembly import (
    CONFIG_SHA,
    SOURCE,
    SOURCE_SHA,
    SamExecutor,
    _capabilities,
    _sam_provenance,
)

REGION = "region_editor_placed_0"


def support_request(mask: MaskTransport) -> SupportAssemblyRequest:
    plan = validate(cat_plan_payload())
    policy = approved()
    provenance = ReviewedPlanProvenance(
        replay_id="replay-editor-placed",
        plan_id="plan-editor-placed",
        evidence_source=PlannerEvidenceSource.QWEN_LIVE,
        planner_provider_id="qwen-requirement-planner",
        planner_model_id="qwen3.5-2b",
        prompt_revision="V06",
        prompt_sha256=hashlib.sha256(CAT_PROMPT.encode()).hexdigest(),
        source_sha256=SOURCE_SHA,
        config_sha256=CONFIG_SHA,
        plan_sha256=canonical_plan_sha256(plan),
        reviewed=True,
        frozen=True,
        reviewed_by="automatic",
    )
    evidence = SupportAssemblyEvidence(
        evidence_id="support-evidence-editor-placed",
        plan_sha256=provenance.plan_sha256,
        source_image_id="source-1",
        source_sha256=SOURCE_SHA,
        config_sha256=CONFIG_SHA,
        policy_sha256=assembly_module.policy_sha256(policy),
        reviewed_by="automatic",
        reviewed=True,
        frozen=True,
        protected_evidence_complete=True,
        approved_placement_region_ids=frozenset({REGION}),
        approved_global_region_ids=frozenset(),
    )
    return SupportAssemblyRequest(
        job_id="job-editor-placed",
        source_image_id="source-1",
        source_bytes=SOURCE,
        reviewed_plan=ReviewedPlanReplay(plan=plan, provenance=provenance),
        capabilities=_capabilities(mask),
        policy=policy,
        evidence=evidence,
        expected_sam_provenance=_sam_provenance(),
        max_image_pixels=64,
        sam_timeout_seconds=120.0,
        sam_max_candidates=32,
    )


def editor_authority(request: SupportAssemblyRequest, **changes: Any) -> Any:
    """Labelled capability double; test_editor_placed_plan covers the predicate itself."""
    assert request.evidence is not None
    now = datetime.now(UTC)
    plan = request.reviewed_plan.plan
    values: dict[str, Any] = {
        "job_id": request.job_id,
        "actor_id": "automatic",
        "config_sha256": request.reviewed_plan.provenance.config_sha256,
        "policy_sha256": assembly_module.policy_sha256(request.policy),
        "plan_sha256": request.reviewed_plan.provenance.plan_sha256,
        "edit_ids": frozenset(edit.id for edit in plan.edits),
        "region_ids": request.evidence.approved_placement_region_ids,
        "deadline_at": now + timedelta(minutes=1),
        "evaluated_at": now,
        "_key": _PLACEMENT_RESOLUTION_KEY,
    }
    values.update(changes)
    return RegistryResolvedEditorPlacement(**values)


def assemble(request: SupportAssemblyRequest, authority: object) -> tuple[Any, SamExecutor]:
    executor = SamExecutor(())
    work = assemble_correction_pipeline_input(
        request,
        sam_executor=executor,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        min_host_contact_fraction=None,
        placement_authority=authority,
        host_contact_base_fraction=1.0,
    )
    return work, executor


def test_a_mask_free_route_gets_the_instruction_and_no_mask() -> None:
    request = support_request(MaskTransport.NONE)
    work, executor = assemble(request, editor_authority(request))
    assert work.support_status is SupportStatus.READY, work.support_reason_code
    assert executor.calls == 0
    edit = work.edit_request
    assert edit is not None
    assert edit.native_mask is None and edit.region_guide is None
    assert {item.region_id: item.support_kind for item in edit.regions} == {
        REGION: RegionSupportKind.EDITOR_PLACED
    }
    # A full-canvas stand-in is never support evidence (pre-mortem 4.1).
    assert work.diagnostic_support_mask_png is None


@pytest.mark.parametrize("bound", [MaskTransport.NATIVE_MASK, MaskTransport.VISUAL_HINT])
def test_a_mask_bound_route_is_refused(bound: MaskTransport) -> None:
    # Pre-mortem 3.1/3.2: dropping the mask would widen the edit to the whole canvas.
    request = support_request(bound)
    work, executor = assemble(request, editor_authority(request))
    assert work.support_status is SupportStatus.UNSUPPORTED
    assert work.support_reason_code == EDITOR_PLACED_ROUTE_MASK_BOUND
    assert work.edit_request is None and executor.calls == 0


def test_without_the_registry_authority_the_plan_is_not_permitted() -> None:
    request = support_request(MaskTransport.NONE)
    work, _ = assemble(request, None)
    assert work.support_status is SupportStatus.UNSUPPORTED
    assert work.support_reason_code == "placement_not_permitted"
    assert work.edit_request is None


def test_a_box_authority_never_authorizes_an_editor_placed_plan() -> None:
    request = support_request(MaskTransport.NONE)
    assert request.evidence is not None and request.capabilities is not None
    now = datetime.now(UTC)
    box = RegistryResolvedPlacement(
        job_id=request.job_id,
        actor_id="automatic",
        proposal_id="proposal-1",
        proposal_sha256="a" * 64,
        config_sha256=CONFIG_SHA,
        policy_sha256=assembly_module.policy_sha256(request.policy),
        plan_sha256=request.reviewed_plan.provenance.plan_sha256,
        edit_ids=frozenset(edit.id for edit in request.reviewed_plan.plan.edits),
        region_ids=request.evidence.approved_placement_region_ids,
        deadline_at=now + timedelta(minutes=1),
        evaluated_at=now,
        service_id="editor-1",
        capability_id=request.capabilities.capability_id,
        editor_seed=None,
        _key=_PLACEMENT_RESOLUTION_KEY,
    )
    work, _ = assemble(request, box)
    assert work.support_status is SupportStatus.UNSUPPORTED
    assert work.support_reason_code == "placement_not_permitted"


@pytest.mark.parametrize(
    "changes",
    [{"job_id": "job-other"}, {"config_sha256": "f" * 64}],
)
def test_a_stale_authority_routes_to_review(changes: dict[str, Any]) -> None:
    request = support_request(MaskTransport.NONE)
    work, _ = assemble(request, editor_authority(request, **changes))
    assert work.support_status is SupportStatus.NEEDS_REVIEW
    assert work.support_reason_code == "placement_authority_stale"


def test_unapproved_editor_placed_regions_need_evidence() -> None:
    request = support_request(MaskTransport.NONE)
    assert request.evidence is not None
    unapproved = replace(
        request,
        evidence=replace(request.evidence, approved_placement_region_ids=frozenset()),
    )
    work, _ = assemble(unapproved, editor_authority(request))
    assert work.support_status is SupportStatus.NEEDS_REVIEW
    assert work.support_reason_code == "placement_evidence_missing"


def _never_called(*_args: object) -> Any:
    raise AssertionError("a support-stage refusal reaches no editor or verifier")


@pytest.mark.parametrize(("mask_free", "advances"), [(False, True), (True, False)])
def test_the_support_backstop_advances_only_off_a_mask_bound_route(
    mask_free: bool, advances: bool
) -> None:
    # F1 (attempt 2): the coordinator's backstop confirms the refusal from the route's own
    # mask fact, as the shared predicate decides it; an extra code is never a route fact.
    request = support_request(MaskTransport.NATIVE_MASK)
    work, _ = assemble(request, editor_authority(request))
    result = CorrectionPipeline(
        editor=_never_called,
        technical_verifier=_never_called,
        visual_verifier=_never_called,
        preservation=NATIVE_ONLY_PRESERVATION,
    ).run(work)
    assert result.status is PipelineStatus.UNSUPPORTED
    assert result.terminal_stage is PipelineStage.SUPPORT
    assert result.reason_codes == (EDITOR_PLACED_ROUTE_MASK_BOUND,)
    candidate_route = route("flux", _never_called, _never_called, mask_free=mask_free)
    assert _may_advance(result, candidate_route) is advances
    extra = result.model_copy(
        update={"reason_codes": (EDITOR_PLACED_ROUTE_MASK_BOUND, "placement_not_permitted")}
    )
    assert _may_advance(extra, candidate_route) is False
