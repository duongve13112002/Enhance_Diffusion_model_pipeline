"""N055 reviewed relation envelope: the pre-mortem attack table and its invariants.

Evidence class: unit and contract. Every image, mask and SAM response is a tiny
synthetic raster from a labelled CPU double; nothing here is live model, provider or
quality evidence.

Fail-closed invariant under test (N055, user decision 148, C07 attempt 2): relation
support beyond both participant masks exists only when the profile selects
``reviewed_hull`` with a cap at most 0.4 and a v4 certificate names exactly one
existing-holder/existing-object group, relocated to an ``approved_scope`` footprint,
as the job's only edit, whose ledger identities, kinds, negative scope, candidates,
frozen response and recomputed hull digests all match, and the hull touches no
unselected candidate and no protected mask. Such a candidate is never accepted
automatically: acceptance needs the reviewer's strict attestations. A replay never
crosses a support change. Every other input refuses; nothing is subtracted, widened
or substituted.

Tracked attack table (pre-mortem ID, class: attack -> expected; tests):

- B1 identity: tampered edit, entity, region, footprint, candidate, response or
  digest -> refusal; test_binding_tamper_table,
  test_property_single_field_tamper_never_ready.
- B2 binding: inconsistent roles, third participant, child region, non-relation kind,
  dependency or kind mismatch, ALL selection, unsupported operation -> refusal;
  test_plan_shape_tamper_table, test_inconsistent_roles_are_refused,
  test_selection_shape_is_closed.
- B2 binding: role swap would relocate the person -> refusal;
  test_role_swap_cannot_move_the_holder_onto_the_object_footprint.
- B2 mixing (T4): any second edit (disjoint, shared region, shared requirement, child
  region, participant attribute) or plural/global support -> UNSUPPORTED;
  test_mixed_edit_job_is_refused, test_mixed_support_kinds_are_refused,
  test_out_of_group_region_inventory_is_complete.
- B3 exclusion: hull encloses an unselected candidate of either query (C07-like), a
  dilated hull reaches a bystander, or a protected mask -> CONFLICT;
  test_exclusion_and_protection_table, test_protected_mask_inside_hull_conflicts,
  test_dilation_reaches_a_bystander_that_the_undilated_hull_clears.
- B4 permission: pose off, downstream dilation, relocation without approved_scope,
  footprint outside hull -> refusal; test_permission_and_transform_table,
  test_relocation_footprint_containment.
- B4 motion (T3): ``fixed_footprint`` on the same geometry -> UNSUPPORTED, at
  assembly and proposal; test_motion_label_cannot_buy_authority. Holder pose,
  identity, view, clothing and footprint landing -> reviewer attestations, never
  automatic acceptance; test_candidate_attestations_are_strict_true,
  test_relation_candidate_is_never_auto_accepted.
- C1 replay (T1, U1): a replay record from another relation, plural, mask, region
  guide or diagnostic support condition, on every mask transport -> miss and
  recompute; test_replay_never_borrows_support_from_another_approval,
  test_replay_key_binds_every_support_fact,
  test_replay_misses_when_the_reviewed_sam_support_changes.
- B1 authority by type (U2, U3): an exact-class attestation or approval built by
  ``model_copy`` or ``model_construct`` with a false, coerced or missing field ->
  refusal with no durable change, on the runtime, dispatcher and HTTP paths; a valid
  attestation is forwarded end to end;
  test_unvalidated_attestation_never_accepts_through_runtime_or_dispatcher,
  test_jobs_api_forwards_the_relation_attestation,
  test_approvals_are_revalidated_by_content_not_type.
- B1 ownership (V1): evidence stores and reads only its rebuilt approval copies; a
  caller mutating the original after construction, or a hostile ``str`` subclass
  value or key, never changes authority;
  test_relation_evidence_owns_its_validated_approval,
  test_hostile_str_subclass_cannot_change_relation_or_plural_authority,
  test_plural_evidence_owns_its_validated_decline.
- U1 spelling: case, whitespace, hyphen and confusable enum tokens; truthy strings
  for confirmations -> parse refusal; test_property_enum_tokens_are_exact,
  test_confirmations_are_strict_true, test_config_mode_is_a_closed_required_token.
- N1 negation: group requirement inside the recomputed negative scope; ledger and
  plan mismatch -> refusal; test_negative_scope_gate.
- C1 lifecycle: approval replayed after a settings, preview or response change ->
  refusal; test_binding_tamper_table, test_changed_settings_after_approval_refuse.
- P1 protocol: v1-v3 documents carrying the field (even empty or null), v4 without
  it, duplicate keys, parser ceiling -> parse refusal; test_operator_decision_versions,
  test_v2_and_v3_authorization_codec,
  test_proposal_request_refuses_approval_fields_and_missing_preview.
- P2 protocol: per-group cap and final combined-support cap -> NEEDS_REVIEW;
  test_area_caps.
- P2 ceiling (T2): a cap above 0.4 -> configuration error or UNSUPPORTED; a lower cap
  from a profile is applied; test_relation_cap_is_lowered_never_raised,
  test_relation_cap_override_from_a_profile.
- P3 import (T5): an imported relation manifest whose prompt evidence fails the
  negative-scope check -> registry refusal, no durable change;
  test_imported_relation_manifest_refuses_at_the_registry_gate.
- P3 paths (T6): proposal request or output outside ``runs/`` -> exit 2, nothing
  written; test_proposal_cli_refuses_paths_outside_runs.
- F1 failure: mode disabled or unconfigured, decline, missing preview, two groups,
  certifier mismatch -> refusal; test_gate_order_table,
  test_relation_evidence_requires_preview_and_unique_groups.
- F2 failure: proposal refused when disabled or ledger-mismatched, registration
  refused, no durable change; test_proposal_refuses_without_durable_change.
- F3 failure: the positive path keeps per-region masks and reports the envelope ->
  READY plus evidence; test_positive_envelope_is_added_and_reported,
  test_composite_restricts_final_to_envelope, test_wp8_decision_binds_relation_to_the_row_preview.
"""

from __future__ import annotations

import base64
import copy
import hashlib
import io
import json
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from functools import cache
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image
from pydantic import ValidationError

import image_correction
import image_correction.support_assembly as assembly_module
from image_correction.audit_plan import (
    AuditPlan,
    AuditPlanValidationContext,
    EditOperationKind,
    RequirementKind,
)
from image_correction.config import SupportPreviewSettings, load_runtime_settings
from image_correction.contracts import CorrectionPolicy
from image_correction.correction_pipeline import CorrectionPipeline, SupportStatus
from image_correction.correction_review_operator import (
    HumanPlanReview,
    OperatorReviewError,
    RelationProposalRefusedError,
    parse_operator_review_decision,
    parse_relation_proposal_request,
    propose_relation_envelope,
    register_human_reviewed_plan,
)
from image_correction.deterministic_composite import NATIVE_ONLY_PRESERVATION
from image_correction.editor_contracts import (
    CanvasMode,
    CanvasRequest,
    MaskTransport,
    PreservationMode,
    RegionGuideBinding,
)
from image_correction.evaluation_replay import (
    PlannerEvidenceSource,
    ReviewedPlanProvenance,
    ReviewedPlanReplay,
    canonical_plan_sha256,
)
from image_correction.masking import combine_masks, validate_mask_png
from image_correction.reviewed_authorizations import (
    ReviewedAuthorizationError,
    ReviewedExecutionAuthorization,
    decode_reviewed_execution_authorization,
    encode_reviewed_execution_authorization,
    runtime_config_sha256,
)
from image_correction.reviewed_ledger import (
    ReviewedLedgerError,
    relation_reader_authority,
    require_affirmative_relation_group,
)
from image_correction.sam3_contracts import (
    PixelBox,
    SamCandidate,
    SamQueryResult,
    SamResponse,
)
from image_correction.support_assembly import (
    CandidateApproval,
    SupportAssemblyEvidence,
    SupportAssemblyRequest,
    assemble_correction_pipeline_input,
    policy_sha256,
)
from image_correction.support_preview import (
    FrozenSupportPreview,
    PluralCandidateApproval,
    RelationEnvelopeApproval,
    RelationEnvelopeGeometry,
    RelationEnvelopeSelection,
    SupportPreviewError,
    create_support_preview,
    relation_envelope_geometry,
)
from image_correction.visual_composition import ReviewedVisualContext
from image_correction.wp8_evaluation import (
    WP8EvaluationError,
    comparison_identity,
    validate_plan_decision,
)
from tests.registry_authority_fixtures import review_registry
from tests.support.profile_identity_history import pre_n7gen1_authorization
from tests.support.repin_638 import FIXTURE as REPIN_638
from tests.support.repin_638 import pre_638_authorization
from tests.support.reviewed_fork_profile import affirmative_items
from tests.support.tracked_configs import copy_tracked_tree, tracked_configs
from tests.support.vlm_backend_profiles import bind_used_roles
from tests.unit import test_support_preview as plural_fixtures
from tests.unit.test_deterministic_composite import _inputs, _rgba, _strategy
from tests.unit.test_language_fields_runtime import Judge
from tests.unit.test_plural_decision_codec import decision_document
from tests.unit.test_relation_reader import _settings as reader_settings
from tests.unit.test_reviewed_ledger_simulation import _attempts as reader_attempts
from tests.unit.test_reviewed_ledger_simulation import _build, _envelope
from tests.unit.test_support_assembly import (
    PROMPT as VISIBLE_PROMPT,
)
from tests.unit.test_support_assembly import (
    SOURCE,
    SOURCE_SHA,
    _capabilities,
    _mask,
    _policy,
    _sam_provenance,
)
from tests.unit.test_support_assembly import (
    _request as visible_request,
)

PROMPT = "man holding cup"
CONFIG_SHA = "c" * 64
HOLDER = (0, 0, 2, 2)
CUP = (6, 6, 8, 8)
OTHER = (0, 6, 2, 8)
# Unselected candidates of the holder query: one clear of the hull, one inside it.
CLEAR_BYSTANDER = (6, 0, 8, 2)
ENCLOSED_PEDESTRIAN = (3, 3, 5, 5)
# One pixel inside the hull but outside both participants and the (3, 3) footprint.
HULL_ONLY = (5, 4, 6, 5)


@pytest.fixture
def project_tmp(tmp_path: Path) -> Path:
    """Keep the durable harness inside this run's explicit basetemp."""
    return tmp_path


def test_relation_import_origin_is_the_selected_source_tree(pytestconfig: pytest.Config) -> None:
    expected = Path(pytestconfig.getini("pythonpath")[0]) / "image_correction" / "__init__.py"
    assert Path(image_correction.__file__).resolve() == expected.resolve()


def preview_settings(**values: Any) -> SupportPreviewSettings:
    return SupportPreviewSettings(
        **{
            "envelope_dilation_px": 0,
            "max_envelope_fraction": 0.4,
            "max_plural_candidates": 8,
            "preview_max_side": 8,
            "expected_external_sam_provenance": None,
            "relation_envelope_mode": "reviewed_hull",
            "same_instance_min_overlap": 0.5,
            "relation_envelope_fraction_ceiling": 0.4,
            "source_selector_box_margin_fraction": 0.1,
            "source_selector_min_mask_inside_fraction": 0.85,
        }
        | values
    )


class RelationSam:
    """Labelled CPU double: real SAM wire shapes, synthetic per-query masks."""

    def __init__(self, boxes: dict[str, tuple[tuple[int, int, int, int], ...]]) -> None:
        self.boxes = boxes
        self.calls = 0

    def segment(self, work_item: Any, *, timeout_seconds: float) -> SamResponse:
        assert 0 < timeout_seconds <= 120
        self.calls += 1
        results = []
        for query in work_item.request.queries:
            candidates = []
            for index, box in enumerate(self.boxes[query.query_id]):
                mask = _mask(box)
                validated = validate_mask_png(mask, width=8, height=8)
                candidates.append(
                    SamCandidate(
                        candidate_id=f"candidate-{index + 1}",
                        query_id=query.query_id,
                        score=0.9 - index * 0.1,
                        box=PixelBox(**validated.box.model_dump()),
                        area_pixels=validated.area_pixels,
                        mask_png_base64=base64.b64encode(mask).decode(),
                        mask_sha256=validated.sha256,
                    )
                )
            results.append(
                SamQueryResult(
                    query_id=query.query_id, status="detected", candidates=tuple(candidates)
                )
            )
        return SamResponse(
            request_id=work_item.request.request_id,
            image_id=work_item.request.image_id,
            results=tuple(results),
            provenance=_sam_provenance(),
        )


def _requirement(
    rid: str, kind: str, span: str, status: str, depends_on: tuple[str, ...] = ()
) -> dict[str, Any]:
    return {
        "id": rid,
        "kind": kind,
        "text": f"The reviewed {span} requirement.",
        "source": {"kind": "user_prompt", "ref": "original_prompt", "span": span},
        "depends_on": list(depends_on),
        "status": status,
        "evidence": "The trusted review recorded this state.",
        "observation_type": "visible",
    }


def _region(rid: str, entity: str, text: str) -> dict[str, Any]:
    return {
        "id": rid,
        "kind": "existing",
        "target_entity_ids": [entity],
        "sam_text": text,
        "selection": "one",
        "selector_box_xyxy_norm": None,
        "parent_region_id": None,
        "box_xyxy_norm": None,
        "purpose": f"Ground the {text}.",
    }


def base_payload(*, relocate: bool = True, footprint: tuple[float, ...] | None = None) -> dict:
    """One man holding one cup moved to an approved footprint; the only edit (T4)."""
    regions = [
        _region("r-man", "e-man", "man"),
        _region("r-cup", "e-cup", "cup"),
    ]
    hold_regions = ["r-man", "r-cup"]
    if relocate:
        regions.append(
            {
                "id": "r-spot",
                "kind": "placement",
                "target_entity_ids": ["e-cup"],
                "sam_text": None,
                "selection": None,
                "selector_box_xyxy_norm": None,
                "parent_region_id": None,
                "box_xyxy_norm": list(footprint or (0.375, 0.375, 0.5, 0.5)),
                "purpose": "Approved future cup footprint.",
            }
        )
        hold_regions.append("r-spot")
    preserve = ["Everything outside approved support."]
    return {
        "schema_version": "0.5",
        "stage": "audit_plan",
        "requirements": [
            _requirement("q-man", "entity", "man", "satisfied"),
            _requirement("q-cup", "entity", "cup", "satisfied"),
            _requirement("q-hold", "relation", PROMPT, "violated", ("q-man", "q-cup")),
        ],
        "entities": [
            {
                "id": "e-man",
                "description": "The man.",
                "visibility": "visible",
                "box_xyxy_norm": [0.0, 0.0, 0.25, 0.25],
            },
            {
                "id": "e-cup",
                "description": "The cup.",
                "visibility": "visible",
                "box_xyxy_norm": [0.75, 0.75, 1.0, 1.0],
            },
        ],
        "knowledge_decisions": [],
        "regions": regions,
        "edits": [
            {
                "id": "ed-hold",
                "requirement_ids": ["q-hold"],
                "operation": "interaction",
                "target_entity_ids": ["e-man", "e-cup"],
                "region_ids": hold_regions,
                "reference_ids": [],
                "change_instruction": "Make the man hold the cup.",
                "preserve_content": preserve,
            },
        ],
        "retrieval_requests": [],
        "recommendation": "edit",
        "open_questions": [],
        "coverage_notes": "The reviewed scope is complete.",
    }


def relation_policy(**updates: Any) -> CorrectionPolicy:
    return CorrectionPolicy(
        **{
            "allow_layout_change": True,
            "allow_pose_change": True,
            "placement_approval": "review_required",
            "preservation_mode": "semantic",
            "max_extra_vlm_calls": 1,
        }
        | updates
    )


def replay_for(payload: dict, policy: CorrectionPolicy) -> ReviewedPlanReplay:
    plan = AuditPlan.validate_payload(
        payload,
        context=AuditPlanValidationContext(original_prompt=PROMPT, policy=policy),
    )
    return ReviewedPlanReplay(
        plan=plan,
        provenance=ReviewedPlanProvenance(
            replay_id="replay-1",
            plan_id="plan-1",
            evidence_source=PlannerEvidenceSource.QWEN_LIVE,
            planner_provider_id="qwen-requirement-planner",
            planner_model_id="qwen3.5-2b",
            prompt_revision="V06",
            prompt_sha256=hashlib.sha256(PROMPT.encode()).hexdigest(),
            source_sha256=SOURCE_SHA,
            config_sha256=CONFIG_SHA,
            plan_sha256=canonical_plan_sha256(plan),
            reviewed=True,
            frozen=True,
            reviewed_by="reviewer-1",
        ),
    )


@dataclass(frozen=True)
class Case:
    request: SupportAssemblyRequest
    selection: RelationEnvelopeSelection
    approval: RelationEnvelopeApproval
    geometry: RelationEnvelopeGeometry
    payload: dict


def build_case(
    *,
    holder_boxes: tuple[tuple[int, int, int, int], ...] = (HOLDER, CLEAR_BYSTANDER),
    cup_boxes: tuple[tuple[int, int, int, int], ...] = (CUP,),
    settings: SupportPreviewSettings | None = None,
    relocate: bool = True,
    footprint: tuple[float, ...] | None = None,
) -> Case:
    """Freeze one preview, select the group and certify the recomputed proposal."""
    settings = settings or preview_settings()
    policy = relation_policy(placement_approval="approved_scope" if relocate else "review_required")
    payload = base_payload(relocate=relocate, footprint=footprint)
    replay = replay_for(payload, policy)
    evidence = SupportAssemblyEvidence(
        evidence_id="support-evidence-1",
        plan_sha256=replay.provenance.plan_sha256,
        source_image_id="source-1",
        source_sha256=SOURCE_SHA,
        config_sha256=CONFIG_SHA,
        policy_sha256=policy_sha256(policy),
        reviewed_by="reviewer-1",
        reviewed=True,
        frozen=True,
        protected_evidence_complete=True,
        approved_placement_region_ids=frozenset({"r-spot"}) if relocate else frozenset(),
    )
    request = SupportAssemblyRequest(
        job_id="job-1",
        source_image_id="source-1",
        source_bytes=SOURCE,
        reviewed_plan=replay,
        capabilities=_capabilities(),
        policy=policy,
        evidence=evidence,
        expected_sam_provenance=_sam_provenance(),
        max_image_pixels=64,
        sam_timeout_seconds=120.0,
        sam_max_candidates=32,
        support_preview_settings=settings,
    )
    executor = RelationSam({"r-man": holder_boxes, "r-cup": cup_boxes})
    frozen = create_support_preview(request, executor, max_bytes=1_000_000)
    response_sha = FrozenSupportPreview.model_validate_json(frozen, strict=True).sam_response_sha256
    evidence = replace(
        evidence,
        accepted_candidates={
            region: CandidateApproval("candidate-1", response_sha) for region in ("r-man", "r-cup")
        },
        preview_artifact_id="preview-1",
        preview_sha256=hashlib.sha256(frozen).hexdigest(),
    )
    request = replace(request, evidence=evidence, frozen_support_preview=frozen)
    selection = RelationEnvelopeSelection(
        group_id="group-1",
        relation_type="manual_hold",
        method="hull",
        edit_id="ed-hold",
        holder_region_id="r-man",
        holder_entity_id="e-man",
        holder_candidate_id="candidate-1",
        held_object_region_id="r-cup",
        held_object_entity_id="e-cup",
        held_object_candidate_id="candidate-1",
        relation_requirement_ids=("q-hold",),
        role_requirement_bindings=(
            {"requirement_id": "q-man", "role": "holder"},
            {"requirement_id": "q-cup", "role": "held_object"},
        ),
        held_object_motion="relocate" if relocate else "fixed_footprint",
        future_footprint_region_id="r-spot" if relocate else None,
        sam_response_sha256=response_sha,
    )
    resolved = assembly_module._resolve_regions(
        request,
        assembly_module._source_payload(request),
        None,
        cancel_requested=lambda: False,
        monotonic=lambda: 0.0,
        min_host_contact_fraction=None,
        host_contact_base_fraction=1.0,
    )
    assert isinstance(resolved, tuple), resolved
    masks, response = resolved
    assert response is not None
    geometry = assembly_module.relation_geometry(replay.plan, selection, response, masks, settings)
    approval = RelationEnvelopeApproval(
        **selection.model_dump(),
        envelope_sha256=geometry.envelope.sha256,
        envelope_area_pixels=geometry.envelope.area_pixels,
        added_area_pixels=geometry.added_area_pixels,
        exclusion_set_sha256=geometry.exclusion_set_sha256,
        decision="approve",
        certifier_id="reviewer-1",
        native_resolution_reviewed=True,
        unqueried_objects_absent_confirmed=True,
    )
    request = replace(request, evidence=replace(evidence, relation_envelopes=(approval,)))
    return Case(request, selection, approval, geometry, payload)


@cache
def base_case() -> Case:
    return build_case()


def assemble(request: SupportAssemblyRequest, strategy: Any = NATIVE_ONLY_PRESERVATION) -> Any:
    return assemble_correction_pipeline_input(
        request, preservation_strategy=strategy, host_contact_base_fraction=1.0
    )


def with_approval(case: Case, **updates: Any) -> SupportAssemblyRequest:
    approval = RelationEnvelopeApproval.model_validate(
        case.approval.model_dump() | updates, strict=False
    )
    assert case.request.evidence is not None
    return replace(
        case.request, evidence=replace(case.request.evidence, relation_envelopes=(approval,))
    )


def with_plan(case: Case, mutate: Any, *, policy: CorrectionPolicy | None = None) -> Any:
    """Re-sign a mutated reviewed plan; refusal must come from the relation gates."""
    payload = copy.deepcopy(case.payload)
    mutate(payload)
    policy = policy or case.request.policy
    replay = replay_for(payload, policy)
    assert case.request.evidence is not None
    evidence = replace(
        case.request.evidence,
        plan_sha256=replay.provenance.plan_sha256,
        policy_sha256=policy_sha256(policy),
    )
    return replace(case.request, reviewed_plan=replay, policy=policy, evidence=evidence)


# F3: the positive path.


def test_positive_envelope_is_added_and_reported() -> None:
    case = base_case()
    work = assemble(case.request)
    assert work.support_status is SupportStatus.READY, work.support_reason_code
    # Both participants and the approved footprint lie inside E, so the support is E.
    expected = combine_masks((case.geometry.envelope.png,), width=8, height=8)
    assert work.edit_request.native_mask.image.descriptor.sha256 == expected.sha256
    assert work.edit_request.native_mask.edit_ids == ("ed-hold",)
    assert hashlib.sha256(work.diagnostic_support_mask_png).hexdigest() == expected.sha256
    (record,) = work.relation_envelopes
    assert record.envelope_sha256 == case.approval.envelope_sha256
    assert record.exclusion_set_sha256 == case.approval.exclusion_set_sha256
    assert record.added_area_pixels == case.geometry.added_area_pixels > 0
    assert record.held_object_motion == "relocate"
    assert {item.exclusion_id for item in case.geometry.exclusions} == {
        "candidate:r-man/candidate-2",
    }
    # The result and the durable summary carry the evidence even after a later stop.
    from image_correction.candidate_coordinator import _result_summary

    pipeline = CorrectionPipeline(
        editor=lambda *_: None,
        technical_verifier=lambda *_: None,
        visual_verifier=lambda *_: None,
        preservation=NATIVE_ONLY_PRESERVATION,
    )
    stopped = work.model_copy(
        update={
            "support_status": SupportStatus.NEEDS_REVIEW,
            "support_reason_code": "test_stop",
            "edit_request": None,
        }
    )
    summary = _result_summary(pipeline.run(stopped), composite_artifact_id=None)
    assert summary["relation_envelopes"][0]["envelope_sha256"] == case.approval.envelope_sha256
    # Without a relation the summary keeps its earlier keys exactly.
    plain = assemble(visible_request(selection="one"))
    plain_summary = _result_summary(
        pipeline.run(plain.model_copy(update={"edit_request": None})), composite_artifact_id=None
    )
    assert "relation_envelopes" not in plain_summary


def test_composite_restricts_final_to_envelope() -> None:
    from image_correction.deterministic_composite import deterministic_composite
    from tests.unit.test_support_assembly import _png

    case = base_case()
    work = assemble(case.request, _strategy())
    assert work.support_status is SupportStatus.READY, work.support_reason_code
    candidate = _png((220, 30, 80))
    outcome = deterministic_composite(
        _inputs(case.request.source_bytes, candidate, work.diagnostic_support_mask_png), _strategy()
    )
    final, original, raw = _rgba(outcome.final_png), _rgba(SOURCE), _rgba(candidate)
    with Image.open(io.BytesIO(work.diagnostic_support_mask_png)) as support:
        for y in range(8):
            for x in range(8):
                source = raw if support.getpixel((x, y)) else original
                assert final.getpixel((x, y)) == source.getpixel((x, y))
    # A hull-only pixel between the participants is editable; a far corner is not.
    assert final.getpixel((3, 3)) == raw.getpixel((3, 3))
    assert final.getpixel((7, 0)) == original.getpixel((7, 0))
    assert outcome.provenance.outside_mismatch_pixels == 0


def test_role_swap_cannot_move_the_holder_onto_the_object_footprint() -> None:
    """Directed roles are certified; a swap would relocate the person, so it refuses."""
    case = base_case()
    swapped = with_approval(
        case,
        holder_region_id="r-cup",
        holder_entity_id="e-cup",
        held_object_region_id="r-man",
        held_object_entity_id="e-man",
        role_requirement_bindings=(
            {"requirement_id": "q-cup", "role": "holder"},
            {"requirement_id": "q-man", "role": "held_object"},
        ),
    )
    work = assemble(swapped)
    assert (work.support_status, work.support_reason_code) == (
        SupportStatus.NEEDS_REVIEW,
        "relation_envelope_footprint_mismatch",
    )
    assert work.edit_request is None and not work.relation_envelopes


# F1: mode, decline, preview, group count and certifier gates.


@pytest.mark.parametrize(
    ("mutate", "status", "reason"),
    [
        (
            lambda c: replace(
                c.request,
                support_preview_settings=preview_settings(relation_envelope_mode="disabled"),
            ),
            SupportStatus.UNSUPPORTED,
            "relation_envelope_mode_disabled",
        ),
        (
            lambda c: replace(c.request, support_preview_settings=None),
            SupportStatus.NEEDS_REVIEW,
            "support_preview_unconfigured",
        ),
        (
            lambda c: with_approval(c, decision="decline"),
            SupportStatus.NEEDS_REVIEW,
            "relation_envelope_declined",
        ),
        (
            lambda c: with_approval(c, certifier_id="reviewer-2"),
            SupportStatus.NEEDS_REVIEW,
            "relation_envelope_certifier_mismatch",
        ),
        (
            lambda c: replace(
                c.request,
                evidence=replace(
                    c.request.evidence,
                    relation_envelopes=(
                        c.approval,
                        c.approval.model_copy(update={"group_id": "group-2"}),
                    ),
                ),
            ),
            SupportStatus.UNSUPPORTED,
            "relation_envelope_group_limit_exceeded",
        ),
    ],
    ids=["mode-disabled", "unconfigured", "declined", "certifier", "two-groups"],
)
def test_gate_order_table(mutate: Any, status: SupportStatus, reason: str) -> None:
    work = assemble(mutate(base_case()))
    assert (work.support_status, work.support_reason_code) == (status, reason)
    assert work.edit_request is None and not work.relation_envelopes


def test_relation_evidence_requires_preview_and_unique_groups() -> None:
    case = base_case()
    evidence = case.request.evidence
    assert evidence is not None
    with pytest.raises(ValueError, match="frozen preview"):
        replace(evidence, preview_artifact_id=None, preview_sha256=None)
    with pytest.raises(ValueError, match="unique"):
        replace(evidence, relation_envelopes=(case.approval, case.approval))
    with pytest.raises(ValueError, match="invalid"):
        replace(evidence, relation_envelopes=[case.approval])  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="invalid"):
        replace(evidence, relation_envelopes=(case.selection,))  # type: ignore[arg-type]


# B1/C1: identity, candidate, response and digest tampering.


@pytest.mark.parametrize(
    ("updates", "reason"),
    [
        ({"edit_id": "ed-other"}, "relation_envelope_edit_mismatch"),
        ({"future_footprint_region_id": "r-elsewhere"}, "relation_envelope_region_mismatch"),
        ({"holder_entity_id": "e-other"}, "relation_envelope_participant_mismatch"),
        ({"holder_region_id": "r-other"}, "relation_envelope_region_mismatch"),
        ({"holder_candidate_id": "candidate-2"}, "relation_envelope_candidate_mismatch"),
        ({"sam_response_sha256": "0" * 64}, "relation_envelope_candidate_mismatch"),
        ({"relation_requirement_ids": ("q-other",)}, "relation_envelope_requirement_mismatch"),
        (
            {
                "role_requirement_bindings": (
                    {"requirement_id": "q-man", "role": "holder"},
                    {"requirement_id": "q-other", "role": "held_object"},
                )
            },
            "relation_envelope_dependency_mismatch",
        ),
        ({"envelope_sha256": "0" * 64}, "relation_envelope_digest_mismatch"),
        ({"envelope_area_pixels": 1}, "relation_envelope_digest_mismatch"),
        ({"added_area_pixels": 0}, "relation_envelope_digest_mismatch"),
        ({"exclusion_set_sha256": "0" * 64}, "relation_envelope_digest_mismatch"),
    ],
)
def test_binding_tamper_table(updates: dict[str, Any], reason: str) -> None:
    work = assemble(with_approval(base_case(), **updates))
    assert work.support_reason_code == reason
    assert work.support_status is not SupportStatus.READY and work.edit_request is None


def test_changed_settings_after_approval_refuse() -> None:
    """C1: a certificate never transfers to another dilation or a lower cap.

    On this 8x8 canvas any dilated hull exceeds the 0.4 ceiling, so the recomputation
    refuses on area before the digest comparison; the digest path is covered by the
    tamper table above.
    """
    case = base_case()
    for settings in (
        preview_settings(envelope_dilation_px=1),
        preview_settings(max_envelope_fraction=0.3),
    ):
        work = assemble(replace(case.request, support_preview_settings=settings))
        assert (work.support_status, work.support_reason_code) == (
            SupportStatus.NEEDS_REVIEW,
            "envelope_area_fraction_exceeded",
        )
        assert work.edit_request is None and not work.relation_envelopes


_TAMPER_IDS = (
    "r-man",
    "r-cup",
    "r-spot",
    "r-other",
    "e-man",
    "e-cup",
    "e-other",
    "candidate-1",
    "candidate-2",
    "ed-hold",
    "ed-other",
    "q-hold",
    "q-other",
    "reviewer-2",
)
_TAMPER_FIELDS = (
    "edit_id",
    "holder_region_id",
    "holder_entity_id",
    "holder_candidate_id",
    "held_object_region_id",
    "held_object_entity_id",
    "held_object_candidate_id",
    "future_footprint_region_id",
    "certifier_id",
)


@given(
    field=st.sampled_from(
        (
            *_TAMPER_FIELDS,
            "relation_requirement_ids",
            "sam_response_sha256",
            "envelope_sha256",
            "exclusion_set_sha256",
            "envelope_area_pixels",
            "added_area_pixels",
        )
    ),
    identifier=st.sampled_from(_TAMPER_IDS),
    digest=st.sampled_from(("0" * 64, "f" * 64)),
    number=st.integers(min_value=1, max_value=64),
)
def test_property_single_field_tamper_never_ready(
    field: str, identifier: str, digest: str, number: int
) -> None:
    """B1 invariant: any changed identity, response or digest field is refused."""
    case = base_case()
    value: Any
    if field in _TAMPER_FIELDS:
        value = identifier
    elif field == "relation_requirement_ids":
        value = (identifier,)
    elif field in {"envelope_area_pixels", "added_area_pixels"}:
        value = number
    else:
        value = digest
    original = case.approval.model_dump()[field]
    if value == original or (isinstance(original, tuple) and tuple(original) == value):
        return
    try:
        request = with_approval(case, **{field: value})
    except ValidationError:
        return  # Refused at the certificate boundary.
    work = assemble(request)
    assert work.support_status is not SupportStatus.READY, (field, value)
    assert work.edit_request is None


# B2: plan-shape tampering; every mutated plan is a valid AuditPlan.


def _other_entity(payload: dict) -> None:
    payload["entities"].append(
        {
            "id": "e-other",
            "description": "The sign.",
            "visibility": "visible",
            "box_xyxy_norm": [0.0, 0.75, 0.25, 1.0],
        }
    )


def _other_requirement(payload: dict, status: str = "violated") -> None:
    payload["requirements"].append(_requirement("q-other", "attribute", "man", status))


def _other_edit(payload: dict, *, regions: list[str], targets: list[str]) -> None:
    payload["edits"].append(
        {
            "id": "ed-other",
            "requirement_ids": ["q-other"],
            "operation": "attribute",
            "target_entity_ids": targets,
            "region_ids": regions,
            "reference_ids": [],
            "change_instruction": "Fix only the sign.",
            "preserve_content": ["Everything outside approved support."],
        }
    )


def _rim_region(payload: dict) -> None:
    payload["regions"].append(
        {
            "id": "r-cup-rim",
            "kind": "host_subregion",
            "target_entity_ids": ["e-cup"],
            "sam_text": None,
            "selection": None,
            "selector_box_xyxy_norm": None,
            "parent_region_id": "r-cup",
            "box_xyxy_norm": [0.75, 0.75, 1.0, 0.875],
            "purpose": "Only the cup rim.",
        }
    )


def _add_third_participant(payload: dict) -> None:
    _other_entity(payload)
    payload["regions"].append(_region("r-other", "e-other", "sign"))
    payload["edits"][0]["region_ids"].append("r-other")
    payload["edits"][0]["target_entity_ids"].append("e-other")


def _child_region_in_group(payload: dict) -> None:
    _rim_region(payload)
    payload["edits"][0]["region_ids"].append("r-cup-rim")


def _relation_kind(payload: dict) -> None:
    payload["requirements"][2]["kind"] = "attribute"


def _dependency_kind(payload: dict) -> None:
    payload["requirements"][1]["kind"] = "attribute"


def _extra_dependency(payload: dict) -> None:
    _other_requirement(payload, "satisfied")
    payload["requirements"][2]["depends_on"] = ["q-man", "q-cup", "q-other"]


def _operation(payload: dict) -> None:
    payload["edits"][0]["operation"] = "attribute"


def _all_selection(payload: dict) -> None:
    payload["regions"][1]["selection"] = "all"


def _edit_targets(payload: dict) -> None:
    _other_entity(payload)
    payload["edits"][0]["target_entity_ids"] = ["e-man", "e-cup", "e-other"]


@pytest.mark.parametrize(
    ("mutate", "reason"),
    [
        (_add_third_participant, "relation_envelope_region_mismatch"),
        (_child_region_in_group, "relation_envelope_region_mismatch"),
        (_relation_kind, "relation_envelope_requirement_kind"),
        (_dependency_kind, "relation_envelope_requirement_kind"),
        (_extra_dependency, "relation_envelope_dependency_mismatch"),
        (_operation, "relation_envelope_operation_unsupported"),
        (_all_selection, "relation_envelope_participant_mismatch"),
        (_edit_targets, "relation_envelope_participant_mismatch"),
    ],
)
def test_plan_shape_tamper_table(mutate: Any, reason: str) -> None:
    work = assemble(with_plan(base_case(), mutate))
    assert work.support_reason_code == reason
    assert work.support_status is SupportStatus.NEEDS_REVIEW and work.edit_request is None


def _disjoint_edit(payload: dict) -> None:
    _other_entity(payload)
    _other_requirement(payload)
    payload["regions"].append(_region("r-other", "e-other", "sign"))
    _other_edit(payload, regions=["r-other"], targets=["e-other"])


def _shared_region_edit(payload: dict) -> None:
    _disjoint_edit(payload)
    payload["edits"][1]["region_ids"] = ["r-other", "r-cup"]


def _shared_requirement_edit(payload: dict) -> None:
    _disjoint_edit(payload)
    payload["edits"][1]["requirement_ids"] = ["q-other", "q-hold"]


def _child_region_edit(payload: dict) -> None:
    _disjoint_edit(payload)
    _rim_region(payload)
    payload["edits"][1]["region_ids"] = ["r-other", "r-cup-rim"]
    payload["edits"][1]["target_entity_ids"] = ["e-other", "e-cup"]


def _participant_attribute_edit(payload: dict) -> None:
    _other_requirement(payload)
    _other_edit(payload, regions=["r-cup"], targets=["e-cup"])


@pytest.mark.parametrize(
    "mutate",
    [
        _disjoint_edit,
        _shared_region_edit,
        _shared_requirement_edit,
        _child_region_edit,
        _participant_attribute_edit,
    ],
)
def test_mixed_edit_job_is_refused(mutate: Any) -> None:
    """T4 (N055 gate 3): no other edit may share the envelope, related or not."""
    case = base_case()
    work = assemble(with_plan(case, mutate))
    assert (work.support_status, work.support_reason_code) == (
        SupportStatus.UNSUPPORTED,
        "relation_envelope_mixed_edit",
    )
    assert work.edit_request is None and not work.relation_envelopes
    # The proposal shares the gate, so a mixed job is never offered for approval.
    refused = assembly_module.relation_selection_preflight(
        with_plan(case, mutate), case.selection, None
    )
    assert refused is not None and refused.reason == "relation_envelope_mixed_edit"


def test_mixed_support_kinds_are_refused() -> None:
    """T4 sibling: plural or global support never travels with a relation envelope."""
    from image_correction.support_preview import PluralCandidateApproval

    case = base_case()
    evidence = case.request.evidence
    assert evidence is not None
    plural = PluralCandidateApproval(
        region_id="r-cup",
        candidate_ids=("candidate-1",),
        sam_response_sha256=case.selection.sam_response_sha256,
        approve_envelope=False,
    )
    for mixed in (
        replace(evidence, plural_candidates={"r-cup": plural}),
        replace(evidence, approved_global_region_ids=frozenset({"r-global"})),
    ):
        work = assemble(replace(case.request, evidence=mixed))
        assert (work.support_status, work.support_reason_code) == (
            SupportStatus.UNSUPPORTED,
            "relation_envelope_mixed_edit",
        )


def test_out_of_group_region_inventory_is_complete() -> None:
    """Defence in depth: the exclusion inventory still lists every out-of-group region.

    v1 refuses a mixed job before geometry (T4), so this calls the inventory directly
    on a two-edit plan to keep the out-of-group branch checked.
    """
    case = base_case()
    mixed = with_plan(case, _disjoint_edit)
    resolved = {
        region_id: validate_mask_png(_mask(box), width=8, height=8)
        for region_id, box in (("r-man", HOLDER), ("r-cup", CUP), ("r-other", OTHER))
    }
    resolved["r-spot"] = validate_mask_png(_mask((3, 3, 4, 4)), width=8, height=8)
    assert case.request.frozen_support_preview is not None
    response = FrozenSupportPreview.model_validate_json(
        case.request.frozen_support_preview, strict=True
    ).response
    assert response is not None
    items = assembly_module.relation_exclusion_masks(
        mixed.reviewed_plan.plan, case.selection, response, resolved
    )
    assert [name for name, _ in items] == ["candidate:r-man/candidate-2", "region:r-other"]


def test_inconsistent_roles_are_refused() -> None:
    work = assemble(
        with_approval(base_case(), holder_entity_id="e-cup", held_object_entity_id="e-man")
    )
    assert work.support_reason_code == "relation_envelope_participant_mismatch"


# B3: exclusions and protection.


@pytest.mark.parametrize(
    ("kwargs", "status", "reason"),
    [
        (
            {"holder_boxes": (HOLDER, ENCLOSED_PEDESTRIAN)},
            SupportStatus.CONFLICT,
            "relation_envelope_exclusion_overlap",
        ),
        (
            {"cup_boxes": (CUP, HULL_ONLY)},
            SupportStatus.CONFLICT,
            "relation_envelope_exclusion_overlap",
        ),
    ],
    ids=["c07-like-unselected-candidate", "held-object-query-candidate"],
)
def test_exclusion_and_protection_table(
    kwargs: dict[str, Any], status: SupportStatus, reason: str
) -> None:
    case = build_case(**kwargs)
    assert case.geometry.overlapping
    work = assemble(case.request)
    assert (work.support_status, work.support_reason_code) == (status, reason)
    assert work.edit_request is None and not work.relation_envelopes


def test_protected_mask_inside_hull_conflicts() -> None:
    case = base_case()
    assert case.request.evidence is not None
    # A hull-only pixel: outside every region mask, so only the envelope reaches it.
    protected = replace(case.request.evidence, protected_masks=(_mask(HULL_ONLY),))
    work = assemble(replace(case.request, evidence=protected))
    assert (work.support_status, work.support_reason_code) == (
        SupportStatus.CONFLICT,
        "protected_support_conflict",
    )


def test_dilation_reaches_a_bystander_that_the_undilated_hull_clears() -> None:
    """B3 sibling: overlap is measured on the dilated proposal, never the union."""
    clear = build_case(holder_boxes=(HOLDER, (3, 0, 4, 1)))
    assert not clear.geometry.overlapping
    assert assemble(clear.request).support_status is SupportStatus.READY
    # The geometry function itself (no profile cap) shows the dilated touch; under
    # the 0.4 ceiling this 8x8 hull cannot be dilated at all (see the C1 test).
    dilated = relation_envelope_geometry(
        validate_mask_png(_mask(HOLDER), width=8, height=8),
        validate_mask_png(_mask(CUP), width=8, height=8),
        (("candidate:r-man/candidate-2", _mask((3, 0, 4, 1))),),
        dilation_px=1,
        max_fraction=1.0,
    )
    assert [item.exclusion_id for item in dilated.overlapping] == ["candidate:r-man/candidate-2"]


# B4: permission, transform and relocation gates.


def test_permission_and_transform_table() -> None:
    case = base_case()
    pose_off = relation_policy(allow_pose_change=False, placement_approval="approved_scope")
    work = assemble(with_plan(case, lambda payload: None, policy=pose_off))
    assert work.support_reason_code == "relation_envelope_permission_missing"
    assert work.support_status is SupportStatus.UNSUPPORTED
    work = assemble(case.request, replace(_strategy(), mask_dilation_px=1))
    assert work.support_reason_code == "relation_envelope_transform_unqualified"
    # Registry F4 placement (review_required) is never relocation authority. The plan
    # itself only validates under F4 authority, so only the request policy changes.
    review_required = relation_policy(placement_approval="review_required")
    assert case.request.evidence is not None
    work = assemble(
        replace(
            case.request,
            policy=review_required,
            evidence=replace(case.request.evidence, policy_sha256=policy_sha256(review_required)),
        )
    )
    assert (work.support_status, work.support_reason_code) == (
        SupportStatus.UNSUPPORTED,
        "relation_relocation_unsupported",
    )


def test_motion_label_cannot_buy_authority() -> None:
    """T3 (Opus O1): the same participants yield E only through enforced relocation.

    ``fixed_footprint`` is refused on the identical geometry, at assembly and at the
    proposal gate, so no unverifiable motion claim grants the envelope.
    """
    relocated = base_case()
    fixed = build_case(relocate=False)
    assert fixed.geometry.envelope.sha256 == relocated.geometry.envelope.sha256
    assert assemble(relocated.request).support_status is SupportStatus.READY
    work = assemble(fixed.request)
    assert (work.support_status, work.support_reason_code) == (
        SupportStatus.UNSUPPORTED,
        "relation_motion_unverifiable",
    )
    assert work.edit_request is None and not work.relation_envelopes
    # Relabelling the relocation certificate refuses the same way.
    relabelled = with_approval(
        relocated, held_object_motion="fixed_footprint", future_footprint_region_id=None
    )
    assert assemble(relabelled).support_reason_code == "relation_motion_unverifiable"
    refused = assembly_module.relation_selection_preflight(fixed.request, fixed.selection, None)
    assert refused is not None and refused.reason == "relation_motion_unverifiable"


def test_relocation_footprint_containment() -> None:
    inside = base_case()
    work = assemble(inside.request)
    assert work.support_status is SupportStatus.READY, work.support_reason_code
    assert work.relation_envelopes[0].future_footprint_region_id == "r-spot"
    outside = build_case(footprint=(0.75, 0.0, 1.0, 0.125))
    work = assemble(outside.request)
    assert work.support_reason_code == "relation_footprint_outside_envelope"
    assert work.edit_request is None


def test_selection_shape_is_closed() -> None:
    values = base_case().selection.model_dump()
    for updates in (
        {"held_object_motion": "fixed_footprint"},
        {"future_footprint_region_id": None},
        {"future_footprint_region_id": "r-man"},
        {"held_object_region_id": "r-man"},
        {"held_object_entity_id": "e-man"},
        {"relation_requirement_ids": ("q-hold", "q-hold")},
        {"relation_requirement_ids": ("q-man",)},
        {"role_requirement_bindings": ({"requirement_id": "q-man", "role": "holder"},) * 2},
        {
            "role_requirement_bindings": (
                {"requirement_id": "q-man", "role": "holder"},
                {"requirement_id": "q-cup", "role": "holder"},
            )
        },
        {"extra": "field"},
    ):
        with pytest.raises(ValidationError):
            RelationEnvelopeSelection.model_validate(values | updates, strict=False)


# U1: exact protocol tokens.


@given(
    field=st.sampled_from(("relation_type", "method", "decision", "held_object_motion")),
    token=st.one_of(
        st.text(max_size=16),
        st.sampled_from(
            (
                "Manual_hold",
                "manual_hold ",
                "manual-hold",
                "manual" + chr(0x2011) + "hold",
                chr(0xFF4D) + "anual_hold",
                "HULL",
                "hull" + chr(0x200B),
                "Approve",
                "approve\n",
                "fixed-footprint",
            )
        ),
    ),
)
def test_property_enum_tokens_are_exact(field: str, token: str) -> None:
    allowed = {
        "relation_type": {"manual_hold"},
        "method": {"hull"},
        "decision": {"approve", "decline"},
        "held_object_motion": {"fixed_footprint", "relocate"},
    }[field]
    values = base_case().approval.model_dump() | {field: token}
    if token in allowed:
        return
    with pytest.raises(ValidationError):
        RelationEnvelopeApproval.model_validate(values, strict=False)


@pytest.mark.parametrize("value", [False, "true", 1, None])
@pytest.mark.parametrize(
    "field", ["native_resolution_reviewed", "unqueried_objects_absent_confirmed"]
)
def test_confirmations_are_strict_true(field: str, value: object) -> None:
    values = base_case().approval.model_dump() | {field: value}
    with pytest.raises(ValidationError):
        RelationEnvelopeApproval.model_validate(values)


@pytest.mark.parametrize("mode", ["Reviewed_Hull", "reviewed-hull", "enabled", "", True, None])
def test_config_mode_is_a_closed_required_token(mode: object) -> None:
    raw = preview_settings().model_dump(mode="python") | {"relation_envelope_mode": mode}
    with pytest.raises(ValidationError):
        SupportPreviewSettings.model_validate(raw)
    missing = preview_settings().model_dump(mode="python")
    missing.pop("relation_envelope_mode")
    with pytest.raises(ValidationError):
        SupportPreviewSettings.model_validate(missing)


# Hypothesis geometry invariants.

_box = st.tuples(st.integers(0, 6), st.integers(0, 6), st.integers(1, 2), st.integers(1, 2)).map(
    lambda v: (v[0], v[1], min(8, v[0] + v[2]), min(8, v[1] + v[3]))
)


def _pixels(png: bytes) -> set[tuple[int, int]]:
    with Image.open(io.BytesIO(png)) as image:
        binary = image.convert("L")
        return {(x, y) for y in range(8) for x in range(8) if binary.getpixel((x, y))}


@given(holder=_box, held=_box, exclusion=_box, dilation=st.integers(0, 2))
def test_property_envelope_contains_union_and_counts_overlap(
    holder: tuple[int, int, int, int],
    held: tuple[int, int, int, int],
    exclusion: tuple[int, int, int, int],
    dilation: int,
) -> None:
    def geometry(px: int) -> RelationEnvelopeGeometry:
        return relation_envelope_geometry(
            validate_mask_png(_mask(holder), width=8, height=8),
            validate_mask_png(_mask(held), width=8, height=8),
            (("candidate:q/x", _mask(exclusion)),),
            dilation_px=px,
            max_fraction=1.0,
        )

    narrow, wide = geometry(dilation), geometry(dilation + 1)
    union, envelope = _pixels(narrow.union.png), _pixels(narrow.envelope.png)
    assert union <= envelope
    assert narrow.added_area_pixels == len(envelope) - len(union)
    expected = len(envelope & _pixels(_mask(exclusion)))
    assert narrow.exclusions[0].overlap_pixels == expected
    assert bool(narrow.overlapping) == bool(expected)
    # Overlap is monotonic in the dilation: a wider proposal never hides a touch.
    assert wide.exclusions[0].overlap_pixels >= narrow.exclusions[0].overlap_pixels


def test_geometry_refuses_duplicate_or_mismatched_inventory() -> None:
    holder = validate_mask_png(_mask(HOLDER), width=8, height=8)
    held = validate_mask_png(_mask(CUP), width=8, height=8)
    with pytest.raises(SupportPreviewError, match="relation_envelope_binding_invalid"):
        relation_envelope_geometry(
            holder,
            held,
            (("region:x", _mask(OTHER)), ("region:x", _mask(OTHER))),
            dilation_px=0,
            max_fraction=1.0,
        )
    image = Image.new("L", (4, 4), 255)
    small = io.BytesIO()
    image.save(small, format="PNG")
    with pytest.raises(SupportPreviewError, match="relation_envelope_binding_invalid"):
        relation_envelope_geometry(
            holder,
            validate_mask_png(small.getvalue(), width=4, height=4),
            (),
            dilation_px=0,
            max_fraction=1.0,
        )


# P2: per-group and final combined-support caps.


def test_area_caps(monkeypatch: pytest.MonkeyPatch) -> None:
    case = base_case()
    area = case.geometry.envelope.area_pixels
    with pytest.raises(SupportPreviewError, match="envelope_area_fraction_exceeded"):
        build_case(settings=preview_settings(max_envelope_fraction=(area - 1) / 64))
    exact = replace(
        case.request, support_preview_settings=preview_settings(max_envelope_fraction=area / 64)
    )
    assert assemble(exact).support_status is SupportStatus.READY
    tight = replace(
        case.request,
        support_preview_settings=preview_settings(max_envelope_fraction=(area - 1) / 64),
    )
    assert assemble(tight).support_reason_code == "envelope_area_fraction_exceeded"
    # Final combined cap. In v1 every group region lies inside E (T4 and footprint
    # containment), so final support equals E; a labelled seam substitutes a smaller
    # relation mask to keep the final-support check itself under test.
    ready = assemble(case.request)
    small = validate_mask_png(_mask(CUP), width=8, height=8)
    monkeypatch.setattr(
        assembly_module,
        "_relation_support",
        lambda *_args: ((ready.relation_envelopes[0], small),),
    )
    union = 4 + 4 + 1  # holder, cup and the one-pixel footprint
    for fraction, expected in (
        ((union - 1) / 64, "relation_support_area_exceeded"),
        (union / 64, None),
    ):
        seam = replace(
            case.request,
            support_preview_settings=preview_settings(max_envelope_fraction=fraction),
        )
        assert assemble(seam).support_reason_code == expected


# N1: negative-scope gate over a real admitted ledger.


def _ledger(prompt: str, items: list[dict[str, Any]]) -> Any:
    # Migrated for T-LANG-MODEL-FIRST: the gate reads model-typed fields, so the ledger is built
    # under the required profile with a listed planner identity (a planner-made ledger).
    planner = reader_settings()
    original = _envelope(prompt)
    ledger = _build(original, affirmative_items(items), settings=planner).model_copy(
        update={"planner_attempts": reader_attempts()}
    )
    return original, ledger, planner


def _plan_double(ledger: Any, hold_id: str) -> AuditPlan:
    # Labelled narrow double: only requirement identities/kinds and edit operations.
    return cast(
        AuditPlan,
        SimpleNamespace(
            requirements=tuple(
                SimpleNamespace(id=item.id, kind=item.kind) for item in ledger.requirements
            ),
            edits=(
                SimpleNamespace(
                    requirement_ids=(hold_id,), operation=EditOperationKind.INTERACTION
                ),
            ),
        ),
    )


def test_negative_scope_gate() -> None:

    affirmative = [
        {"segment": 0, "kind": "entity", "excerpt": "man"},
        {"segment": 0, "kind": "entity", "excerpt": "cup"},
        {"segment": 0, "kind": "relation", "excerpt": "holding", "depends_on": [0, 1]},
    ]
    original, ledger, planner = _ledger("man holding cup", affirmative)
    by_kind = {item.kind: item for item in ledger.requirements}
    hold = by_kind[RequirementKind.RELATION]
    group = (hold.id, *hold.depends_on)
    plan = _plan_double(ledger, hold.id)
    # The configured second reader's verdict, bound to this ledger digest, is the authority.
    reader = relation_reader_authority(ledger, None, (ledger.sha256,))
    require_affirmative_relation_group(
        ledger, plan, group, original=original, settings=planner, authority=reader
    )
    # Without that verdict the same affirmative group stays removal-only (retired capability).
    for none in (None, relation_reader_authority(ledger, None, ())):
        with pytest.raises(ReviewedLedgerError, match="relation_envelope_negative_scope"):
            require_affirmative_relation_group(
                ledger, plan, group, original=original, settings=planner, authority=none
            )
    for bad_group in ((), (*group, "unknown")):
        with pytest.raises(ReviewedLedgerError, match="relation_envelope_ledger_mismatch"):
            require_affirmative_relation_group(
                ledger, plan, bad_group, original=original, settings=planner, authority=reader
            )
    mismatched = cast(
        AuditPlan,
        SimpleNamespace(requirements=plan.requirements[:-1], edits=plan.edits),
    )
    with pytest.raises(ReviewedLedgerError, match="relation_envelope_ledger_mismatch"):
        require_affirmative_relation_group(
            ledger, mismatched, group, original=original, settings=planner, authority=reader
        )
    negated = [
        *affirmative[:2],
        {**affirmative[2], "polarity": "negative", "negation_quote": "not holding"},
        {
            "segment": 0,
            "kind": "negative",
            "excerpt": "not blue",
            "polarity": "negative",
            "negation_quote": "not blue",
            "depends_on": [1],
            "negative_target": "predicate",
        },
    ]
    original, ledger, planner = _ledger("man not holding cup not blue", negated)
    hold = next(item for item in ledger.requirements if item.kind is RequirementKind.RELATION)
    with pytest.raises(ReviewedLedgerError, match="relation_envelope_negative_scope"):
        require_affirmative_relation_group(
            ledger,
            _plan_double(ledger, hold.id),
            (hold.id, *hold.depends_on),
            original=original,
            settings=planner,
            # The relation itself has checked negative polarity; no reader can affirm it away.
            authority=relation_reader_authority(ledger, None, (ledger.sha256,)),
        )


def test_a_person_written_reader_stamp_is_refused_at_the_decision_file() -> None:
    approval = base_case().approval.model_dump(mode="json")
    stamped = approval | {"second_reader_ledger_sha256": "a" * 64}
    with pytest.raises((ValueError, OperatorReviewError)):
        parse_operator_review_decision(_encoded(_decision_document(4, [stamped])), max_bytes=65_536)
    # The unstamped certificate still parses (the application stamps it later).
    parsed = parse_operator_review_decision(
        _encoded(_decision_document(4, [approval])), max_bytes=65_536
    )
    assert parsed.support_evidence.relation_envelopes[0].second_reader_ledger_sha256 is None


# P1: operator decision and authorization codecs.


def _decision_document(version: int, relation: object = ...) -> dict[str, Any]:

    document = decision_document(version=version)
    if relation is not ...:
        document["support_evidence"]["relation_envelopes"] = relation
    return document


def _encoded(value: dict[str, Any]) -> bytes:
    return json.dumps(value, ensure_ascii=False).encode("utf-8")


def test_operator_decision_versions() -> None:
    approval = base_case().approval.model_dump(mode="json")
    review = parse_operator_review_decision(
        _encoded(_decision_document(4, [approval])), max_bytes=65_536
    )
    assert review.support_evidence.relation_envelopes == (base_case().approval,)
    # v3 without the field keeps its exact earlier meaning.
    plain = parse_operator_review_decision(_encoded(_decision_document(3)), max_bytes=65_536)
    assert plain.support_evidence.relation_envelopes == ()
    refused: list[dict[str, Any]] = [
        _decision_document(4),
        _decision_document(4, []),
        _decision_document(4, None),
        _decision_document(4, [approval] * 9),
        *(_decision_document(version, []) for version in (1, 2, 3)),
        *(_decision_document(version, None) for version in (1, 2, 3)),
        *(_decision_document(version, [approval]) for version in (1, 2, 3)),
    ]
    for document in refused:
        with pytest.raises((ValueError, OperatorReviewError)):
            parse_operator_review_decision(_encoded(document), max_bytes=65_536)
    # Duplicate keys inside a certificate are refused before any model sees them.
    text = _encoded(_decision_document(4, [approval])).decode()
    duplicated = text.replace('"group_id": "group-1"', '"group_id": "group-1", "group_id": "g2"')
    assert duplicated != text
    with pytest.raises((ValueError, OperatorReviewError)):
        parse_operator_review_decision(duplicated.encode(), max_bytes=65_536)
    # Two well-formed groups parse, but assembly allows exactly one (decision 148).
    second = approval | {"group_id": "group-2"}
    two = parse_operator_review_decision(
        _encoded(_decision_document(4, [approval, second])), max_bytes=65_536
    )
    assert len(two.support_evidence.relation_envelopes) == 2


def _authorization(tmp_path: Path, relation: bool) -> ReviewedExecutionAuthorization:
    # These records model legacy bytes, which omit preservation provenance.
    support = visible_request(legacy_preservation=True)
    tmp_path.mkdir(parents=True)
    _, authority = review_registry(tmp_path, support.reviewed_plan)
    if relation:
        assert support.evidence is not None
        support = replace(
            support,
            evidence=replace(
                support.evidence,
                preview_artifact_id="preview-1",
                preview_sha256="f" * 64,
                relation_envelopes=(base_case().approval,),
            ),
        )
    return ReviewedExecutionAuthorization(
        authorization_id="authorization-1",
        actor_id="reviewer",
        job_id="job-1",
        request_sha256="d" * 64,
        review_bundle_sha256="e" * 64,
        config_sha256=support.reviewed_plan.provenance.config_sha256,
        service_id="sdxl",
        capability_id="capability-1",
        expires_at=None,
        support_request=support,
        visual_context=ReviewedVisualContext.from_reviewed_plan(
            support.reviewed_plan, authority=authority, original_prompt=VISIBLE_PROMPT
        ),
        audit_context=AuditPlanValidationContext(
            original_prompt=VISIBLE_PROMPT, policy=_policy("visible")
        ),
        created_at=datetime(2026, 10, 5, tzinfo=UTC),
    )


def test_v2_and_v3_authorization_codec(tmp_path: Path) -> None:
    plain = _authorization(tmp_path / "plain", relation=False)
    encoded = encode_reviewed_execution_authorization(plain)
    assert b"relation_envelopes" not in encoded
    wire = json.loads(encoded)
    assert wire["schema_version"] == "reviewed-execution-authorization-v2"
    assert set(wire["support_request"]["evidence"]) == {
        name
        for name in SupportAssemblyEvidence.__dataclass_fields__
        # Omitted when empty so the v2 bytes stay unchanged (decision 304; the count-reading
        # carrier fields of G2d follow the same rule).
        if name
        not in {
            "relation_envelopes",
            "count_sources",
            "count_readings",
            "count_languages",
            "count_readings_sha256",
        }
    }
    assert decode_reviewed_execution_authorization(encoded) == plain

    related = _authorization(tmp_path / "related", relation=True)
    encoded_v3 = encode_reviewed_execution_authorization(related)
    wire_v3 = json.loads(encoded_v3)
    assert wire_v3["schema_version"] == "reviewed-execution-authorization-v3"
    assert decode_reviewed_execution_authorization(encoded_v3) == related

    def refuse(value: dict[str, Any]) -> None:
        with pytest.raises(ReviewedAuthorizationError, match="invalid"):
            decode_reviewed_execution_authorization(json.dumps(value).encode())

    for version in ("v1", "v2"):
        for field in ([], None, wire_v3["support_request"]["evidence"]["relation_envelopes"]):
            forged = copy.deepcopy(wire)
            forged["schema_version"] = f"reviewed-execution-authorization-{version}"
            forged["support_request"]["evidence"]["relation_envelopes"] = field
            refuse(forged)
    for field in ([], None):
        forged = copy.deepcopy(wire_v3)
        forged["support_request"]["evidence"]["relation_envelopes"] = field
        refuse(forged)
    missing = copy.deepcopy(wire_v3)
    del missing["support_request"]["evidence"]["relation_envelopes"]
    refuse(missing)
    upgraded = copy.deepcopy(wire_v3)
    upgraded["upgraded_from_version"] = "1"
    refuse(upgraded)


def test_legacy_authorization_bytes_are_unchanged_by_the_reader_stamp(tmp_path: Path) -> None:
    # Golden: these digests were computed by the encoder before the reader stamp existed (the
    # commit that added `second_reader_ledger_sha256` to the approval), over the same fixtures.
    # Decision 638: both pins predate the two cd343b60 support leaves; deleting exactly those
    # (values checked) and re-encoding canonically reproduces them from today's bytes.
    plain = encode_reviewed_execution_authorization(
        _authorization(tmp_path / "plain", relation=False)
    )
    (row,) = (item for item in REPIN_638["authorizations"] if item["name"] == "relation-plain")
    assert hashlib.sha256(plain).hexdigest() == row["new"]
    # n7gen1 (decision 994) renamed the prompt-contract capability keys: the pin of the tree
    # before it is reproduced by restoring exactly those keys (values checked by the restorer).
    before_n7gen1 = pre_n7gen1_authorization(plain)
    assert hashlib.sha256(before_n7gen1).hexdigest() == row["pre_n7gen1"]
    assert hashlib.sha256(pre_638_authorization(before_n7gen1)).hexdigest() == row["old"]
    related = _authorization(tmp_path / "related", relation=True)
    legacy = encode_reviewed_execution_authorization(related)
    assert (
        hashlib.sha256(pre_638_authorization(pre_n7gen1_authorization(legacy))).hexdigest()
        == "50af0134637c5bd0db5e406231d27e6e1e8406ddc94e68ff033d3b3680cb3e3f"
    )
    assert b"second_reader_ledger_sha256" not in legacy
    assert decode_reviewed_execution_authorization(legacy) == related
    # A bundle stored before n7gen1 (retired per-family capability keys) is read, not rewritten.
    stored_before_n7gen1 = pre_n7gen1_authorization(legacy)
    assert b"flux_prompt_contract" in stored_before_n7gen1
    assert decode_reviewed_execution_authorization(stored_before_n7gen1) == related
    # A null stamp is a second byte form of "no stamp": refused, never normalized.
    forged = json.loads(legacy)
    for approval in forged["support_request"]["evidence"]["relation_envelopes"]:
        approval["second_reader_ledger_sha256"] = None
    with pytest.raises(ReviewedAuthorizationError, match="invalid"):
        decode_reviewed_execution_authorization(json.dumps(forged).encode())
    # A stamped approval carries the key, round-trips, and moves the digest.
    assert related.support_request.evidence is not None
    stamped_approval = related.support_request.evidence.relation_envelopes[0].model_copy(
        update={"second_reader_ledger_sha256": "a" * 64}
    )
    stamped = replace(
        related,
        support_request=replace(
            related.support_request,
            evidence=replace(
                related.support_request.evidence, relation_envelopes=(stamped_approval,)
            ),
        ),
    )
    stamped_bytes = encode_reviewed_execution_authorization(stamped)
    assert b'"second_reader_ledger_sha256":"' + b"a" * 64 in stamped_bytes.replace(b" ", b"")
    assert decode_reviewed_execution_authorization(stamped_bytes) == stamped
    assert hashlib.sha256(stamped_bytes).hexdigest() != hashlib.sha256(legacy).hexdigest()


def test_jobs_api_accepts_the_v3_authorization_media_type() -> None:
    import image_correction.correction_jobs_api as api

    source = Path(api.__file__).read_text(encoding="utf-8")
    assert "reviewed-authorization+json;version=3" in source


# WP8 plumbing.


def _review(evidence: SupportAssemblyEvidence) -> HumanPlanReview:
    return HumanPlanReview(
        job_id="job-1",
        actor_id="actor-1",
        reviewer_id="reviewer-1",
        expected_job_etag="a" * 64,
        expected_bundle_sha256="b" * 64,
        approved_plan_sha256=evidence.plan_sha256,
        authorization_id="authorization-1",
        idempotency_key="register-1",
        service_id="editor-1",
        capability_id="capability-1",
        reviewed_at=datetime(2026, 10, 5, tzinfo=UTC),
        support_evidence=evidence,
        expected_sam_provenance=_sam_provenance(),
        editor_seed=1729,
    )


def test_wp8_decision_binds_relation_to_the_row_preview() -> None:
    case = base_case()
    assert case.request.evidence is not None
    review = _review(case.request.evidence)
    regions = [
        {"region_id": region, "sam_response_sha256": case.selection.sam_response_sha256}
        for region in ("r-man", "r-cup")
    ]
    expectation: dict[str, Any] = {
        name: getattr(review, name)
        for name in (
            "job_id",
            "actor_id",
            "expected_job_etag",
            "expected_bundle_sha256",
            "approved_plan_sha256",
            "authorization_id",
            "idempotency_key",
            "service_id",
            "capability_id",
            "editor_seed",
        )
    } | {
        "config_sha256": CONFIG_SHA,
        "reference_asset_ids": [],
        "support_preview": {
            "preview_artifact_id": "preview-1",
            "preview_sha256": case.request.evidence.preview_sha256,
            "regions": regions,
        },
    }
    validate_plan_decision(review, expectation)
    missing = copy.deepcopy(expectation)
    del missing["support_preview"]["regions"]
    with pytest.raises(WP8EvaluationError, match="frozen preview"):
        validate_plan_decision(review, missing)
    other = copy.deepcopy(expectation)
    other["support_preview"]["regions"][1]["sam_response_sha256"] = "0" * 64
    with pytest.raises(WP8EvaluationError, match="another frozen response"):
        validate_plan_decision(review, other)
    no_preview = {key: value for key, value in expectation.items() if key != "support_preview"}
    with pytest.raises(WP8EvaluationError, match="frozen preview"):
        validate_plan_decision(review, no_preview)

    # Comparison identity: the relation joins support; review facts do not.
    # Labelled narrow doubles: comparison_identity reads only these attributes.
    slot: Any = SimpleNamespace(seed=1729)
    fork: Any = SimpleNamespace(semantic_content_sha256="a" * 64)
    packet: Any = SimpleNamespace(reviewed_plan=case.payload)
    identity = comparison_identity(slot, fork, review, packet, [])
    (entry,) = identity["support"]["relation_envelopes"]
    assert entry["envelope_sha256"] == case.approval.envelope_sha256
    assert "certifier_id" not in entry and "native_resolution_reviewed" not in entry
    recertified = replace(
        case.request.evidence,
        reviewed_by="reviewer-2",
        relation_envelopes=(case.approval.model_copy(update={"certifier_id": "reviewer-2"}),),
    )
    again = comparison_identity(slot, fork, _review(recertified), packet, [])
    assert again["support"]["relation_envelopes"] == identity["support"]["relation_envelopes"]
    plain = replace(case.request.evidence, relation_envelopes=())
    plain_identity = comparison_identity(slot, fork, _review(plain), packet, [])
    assert "relation_envelopes" not in plain_identity["support"]


# Configuration: every tracked profile declares the safe default; overrides load.


def test_every_tracked_profile_declares_relation_mode_disabled(project_root: Path) -> None:
    import yaml

    profiles = [project_root / "configs" / "dev.yaml", project_root / "configs" / "linux-h200.yaml"]
    profiles += list(tracked_configs(project_root, "*.example.yaml", recursive=False))
    profiles += tracked_configs(
        project_root, "*.example.yaml", subdir="configs/services", recursive=False
    )
    declared = []
    for profile in profiles:
        raw = yaml.safe_load(profile.read_text(encoding="utf-8"))
        if raw.get("correction") is not None:
            declared.append(raw["correction"]["support_preview"]["relation_envelope_mode"])
    assert declared == ["disabled"] * 10


@pytest.mark.parametrize("mode", ["reviewed_hull", "Reviewed_Hull", None])
def test_relation_mode_override_loads_from_a_profile(
    project_tmp: Path, project_root: Path, mode: str | None
) -> None:
    from image_correction.config import ConfigurationError

    root = project_tmp / "relation-config"
    copy_tracked_tree(project_root, root)
    text = (root / "configs" / "dev.yaml").read_text(encoding="utf-8")
    marker = "    relation_envelope_mode: disabled\n"
    assert text.count(marker) == 1
    replacement = "" if mode is None else f"    relation_envelope_mode: {mode}\n"
    (root / "configs" / "relation-dev.yaml").write_bytes(
        text.replace(marker, replacement).encode("utf-8")
    )
    if mode != "reviewed_hull":
        with pytest.raises(ConfigurationError):
            load_runtime_settings("configs/relation-dev.yaml", root)
        return
    enabled = load_runtime_settings("configs/relation-dev.yaml", root)
    disabled = load_runtime_settings("configs/dev.yaml", root)
    assert enabled.settings.correction is not None
    assert enabled.settings.correction.support_preview.relation_envelope_mode == "reviewed_hull"
    assert runtime_config_sha256(enabled) != runtime_config_sha256(disabled)


# F2: the durable proposal and registration boundaries refuse without side effects.


def _proposal_packet(decision: HumanPlanReview, config_sha256: str) -> bytes:

    support = decision_document(decision, version=3)["support_evidence"]
    support |= {
        "config_sha256": config_sha256,
        "preview_artifact_id": "preview-1",
        "preview_sha256": "f" * 64,
    }
    return _encoded(
        {
            "schema_version": "correction-relation-envelope-proposal-request-v1",
            "job_id": decision.job_id,
            "actor_id": decision.actor_id,
            "expected_job_etag": decision.expected_job_etag,
            "expected_bundle_sha256": decision.expected_bundle_sha256,
            "support_evidence": support,
            "selection": base_case().selection.model_dump(mode="json"),
        }
    )


@pytest.mark.asyncio
async def test_proposal_refuses_without_durable_change(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.unit.test_support_preview_operator import child

    h, decision, _ = await child(project_tmp, project_root, monkeypatch)
    try:
        store = h.runtime.store
        before = (store.get_job(decision.job_id), store.artifacts_for_job(decision.job_id))
        disabled_packet = parse_relation_proposal_request(
            _proposal_packet(decision, runtime_config_sha256(h.resolved)), max_bytes=65_536
        )
        with pytest.raises(RelationProposalRefusedError) as refused:
            propose_relation_envelope(
                h.composition, disabled_packet, evaluated_at=datetime.now(UTC)
            )
        assert refused.value.code == "relation_envelope_mode_disabled"

        correction = h.resolved.settings.correction
        enabled_settings = h.resolved.settings.model_copy(
            update={
                "correction": correction.model_copy(
                    update={
                        "support_preview": correction.support_preview.model_copy(
                            update={"relation_envelope_mode": "reviewed_hull"}
                        )
                    }
                )
            }
        )
        enabled = replace(h.resolved, settings=enabled_settings)
        composition = replace(h.composition, resolved=enabled)
        packet = parse_relation_proposal_request(
            _proposal_packet(decision, runtime_config_sha256(enabled)), max_bytes=65_536
        )
        # The child's ledger has no relation group: the negative/ledger gate refuses
        # before any preview is read or any envelope is drawn.
        with pytest.raises(OperatorReviewError, match="relation_envelope_ledger_mismatch"):
            propose_relation_envelope(composition, packet, evaluated_at=datetime.now(UTC))
        # A relation-bearing registration refuses at the same gate and reserves nothing.
        relation_evidence = replace(
            decision.support_evidence,
            preview_artifact_id="preview-1",
            preview_sha256="f" * 64,
            relation_envelopes=(base_case().approval,),
        )
        with pytest.raises(OperatorReviewError):
            register_human_reviewed_plan(
                h.composition,
                replace(decision, support_evidence=relation_evidence),
                evaluated_at=datetime.now(UTC),
            )
        assert (store.get_job(decision.job_id), store.artifacts_for_job(decision.job_id)) == before
        assert store.authorization_for_job_route(decision.job_id, decision.service_id) is None
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
async def test_proposal_cli_refuses_with_fixed_code_closes_runtime_and_writes_nothing(
    project_tmp: Path,
    project_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    import asyncio
    from argparse import Namespace

    from image_correction import cli
    from tests.unit.test_support_preview_operator import child

    h, decision, _ = await child(project_tmp, project_root, monkeypatch)
    calls: list[str] = []
    original_close = h.runtime.close

    async def close_runtime() -> None:
        calls.append("runtime-close")
        await original_close()

    monkeypatch.setattr(h.runtime, "close", close_runtime)
    monkeypatch.setattr(cli, "load_runtime_settings", lambda *_: h.resolved)
    monkeypatch.setattr(cli, "correction_production_from_settings", lambda *_: h.composition)
    request_path = h.root / "runs" / "relation-proposal-request.json"
    request_path.parent.mkdir(exist_ok=True)
    request_path.write_bytes(_proposal_packet(decision, runtime_config_sha256(h.resolved)))
    output_dir = h.root / "runs" / "relation-proposal"
    args = Namespace(
        confirm_relation_proposal=True,
        config="configs/dev.yaml",
        project_root=h.root,
        proposal_request=request_path,
        output_dir=output_dir,
    )
    try:
        code = await asyncio.to_thread(cli._correction_relation_envelope_proposal, args)
        printed = json.loads(capsys.readouterr().out)
        assert code == 2
        assert printed == {
            "status": "failed",
            "reason": "correction_relation_envelope_proposal",
            "reason_code": "relation_envelope_mode_disabled",
        }
        assert calls == ["runtime-close"] and not output_dir.exists()
        unconfirmed = Namespace(**{**vars(args), "confirm_relation_proposal": False})
        code = await asyncio.to_thread(cli._correction_relation_envelope_proposal, unconfirmed)
        assert code == 2
        assert json.loads(capsys.readouterr().out) == {
            "status": "failed",
            "reason": "correction_relation_envelope_proposal",
        }
        assert calls == ["runtime-close"] and not output_dir.exists()
    finally:
        await original_close()


def test_proposal_request_refuses_approval_fields_and_missing_preview() -> None:
    selection = base_case().selection.model_dump(mode="json")

    support = decision_document(version=3)["support_evidence"]
    base = {
        "schema_version": "correction-relation-envelope-proposal-request-v1",
        "job_id": "job-1",
        "actor_id": "actor-1",
        "expected_job_etag": "a" * 64,
        "expected_bundle_sha256": "b" * 64,
        "support_evidence": support,
        "selection": selection,
    }
    assert parse_relation_proposal_request(_encoded(base), max_bytes=65_536)
    for forged in (
        base | {"support_evidence": support | {"relation_envelopes": []}},
        base
        | {"support_evidence": support | {"preview_artifact_id": None, "preview_sha256": None}},
        base | {"schema_version": "correction-relation-envelope-proposal-request-v2"},
        base | {"selection": selection | {"relation_type": "Manual_hold"}},
    ):
        with pytest.raises((ValueError, OperatorReviewError)):
            parse_relation_proposal_request(_encoded(forged), max_bytes=65_536)
    with pytest.raises(OperatorReviewError):
        parse_relation_proposal_request(_encoded(base), max_bytes=16)


# T1 (Sol F1): replay never borrows the support of another approval.


def _replay_pipeline(strategy: Any, work: Any) -> tuple[Any, Any, Any]:
    from image_correction.correction_composition import (
        PipelineTechnicalVerifier,
        adapt_contract_editor,
    )
    from tests.unit.test_composite_pipeline import Editor, Visual, _profile

    editor, visual = Editor(), Visual(work)
    pipeline = CorrectionPipeline(
        editor=adapt_contract_editor(editor),
        technical_verifier=PipelineTechnicalVerifier(_profile(strategy)),
        visual_verifier=visual,
        preservation=strategy,
    )
    return pipeline, editor, visual


def _final_pixel(result: Any, xy: tuple[int, int]) -> Any:
    assert result.composite is not None
    with Image.open(io.BytesIO(result.composite.final.data)) as image:
        return image.convert("RGBA").getpixel(xy)


@pytest.mark.parametrize("direction", ["relation-to-plain", "plain-to-relation"])
def test_replay_never_borrows_support_from_another_approval(direction: str) -> None:
    from image_correction.correction_pipeline import (
        PipelineReplayRecord,
        PipelineStatus,
        ReplayDisposition,
    )
    from tests.unit.test_composite_pipeline import _strategy

    case = base_case()
    assert case.request.evidence is not None
    strategy = _strategy()
    related = assemble(case.request, strategy)
    plain = assemble(
        replace(case.request, evidence=replace(case.request.evidence, relation_envelopes=())),
        strategy,
    )
    assert related.support_status is plain.support_status is SupportStatus.READY
    recorded, current = (related, plain) if direction == "relation-to-plain" else (plain, related)
    pipeline, editor, visual = _replay_pipeline(strategy, recorded)
    first = pipeline.run(recorded)
    assert first.status is PipelineStatus.PASSED_AUTOMATED_CHECKS, first.reason_codes
    record = PipelineReplayRecord(key=first.replay_key, result=first)
    # The identical condition still replays exactly.
    assert pipeline.run(recorded, replay=record).replay_disposition is ReplayDisposition.HIT
    assert editor.calls == 1
    visual.work = current
    second = pipeline.run(current, replay=record)
    assert second.replay_disposition is ReplayDisposition.INVALIDATED
    assert editor.calls == 2
    assert second.relation_envelopes == current.relation_envelopes
    assert second.replay_key.support_identity_sha256 != first.replay_key.support_identity_sha256
    # The hull-only pixel follows the current support, never the recorded one.
    with Image.open(io.BytesIO(SOURCE)) as source:
        original = source.convert("RGBA").getpixel(HULL_ONLY[:2])
    edited = _final_pixel(second, HULL_ONLY[:2]) != original
    assert edited is bool(current.relation_envelopes)


def test_replay_key_binds_every_support_fact() -> None:
    """T1 sibling sweep at the key: each support change alone misses the replay."""
    from image_correction.correction_pipeline import _replay_key
    from image_correction.support_preview import EnvelopeSupportEvidence

    case = base_case()
    assert case.request.evidence is not None
    related = assemble(case.request)
    plain = assemble(
        replace(case.request, evidence=replace(case.request.evidence, relation_envelopes=()))
    )
    plural = EnvelopeSupportEvidence(
        region_id="r-cup", envelope_sha256="a" * 64, area_pixels=4, box_xyxy=(6, 6, 8, 8)
    )
    record = related.relation_envelopes[0]
    request = related.edit_request
    other = plain.edit_request
    assert request is not None and other is not None
    assert request.native_mask is not None and other.native_mask is not None

    def with_request(**updates: Any) -> Any:
        return related.model_copy(update={"edit_request": request.model_copy(update=updates)})

    def guide(source: Any, edit_ids: tuple[str, ...] = ("ed-hold",)) -> Any:
        # Labelled double: an unvalidated guide binding; only the key reads it.
        return RegionGuideBinding.model_construct(
            image=source.image, region_ids=source.region_ids, edit_ids=edit_ids
        )

    swapped_bytes = request.native_mask.model_copy(
        update={"image": request.native_mask.image.model_copy(update={"data": SOURCE})}
    )
    variants = {
        "relation-removed": related.model_copy(update={"relation_envelopes": ()}),
        "relation-changed": related.model_copy(
            update={"relation_envelopes": (record.model_copy(update={"area_pixels": 21}),)}
        ),
        "plural-added": related.model_copy(update={"support_envelopes": (plural,)}),
        "mask-changed": related.model_copy(update={"edit_request": plain.edit_request}),
        # U1 (Opus R2-1): the composite and verifier support on every transport.
        "diagnostic-mask-changed": related.model_copy(
            update={"diagnostic_support_mask_png": plain.diagnostic_support_mask_png}
        ),
        "native-mask-bytes-changed": with_request(native_mask=swapped_bytes),
        "region-guide-added": with_request(region_guide=guide(request.native_mask)),
        "region-guide-changed": with_request(region_guide=guide(other.native_mask)),
        "region-guide-edits-changed": with_request(
            region_guide=guide(request.native_mask, ("ed-hold", "ed-other"))
        ),
        "preservation-mode-changed": with_request(preservation_mode=PreservationMode.PIXEL_EXACT),
        # V2 (Opus R3-2): a same-sized explicit canvas still names a different request.
        "canvas-changed": with_request(
            canvas=CanvasRequest(mode=CanvasMode.EXPLICIT_SIZE, size=request.source.descriptor.size)
        ),
        "requested-mode-changed": related.model_copy(
            update={"requested_preservation_mode": "pixel_exact"}
        ),
    }
    base = _replay_key(related)
    keys = {name: _replay_key(work) for name, work in variants.items()}
    for name, key in keys.items():
        assert key != base, name
        assert key.support_identity_sha256 != base.support_identity_sha256, name
    assert len({key.support_identity_sha256 for key in keys.values()}) == len(keys)
    assert _replay_key(related) == base
    with pytest.raises(ValidationError):
        type(base).model_validate(base.model_dump(exclude={"support_identity_sha256"}))


# T2: the relation cap may be lowered, never raised past the decision-148 ceiling.


def test_relation_cap_is_lowered_never_raised() -> None:
    assert preview_settings(max_envelope_fraction=0.3).max_envelope_fraction == 0.3
    for value in (0.41, 0.5, 1.0):
        with pytest.raises(ValidationError, match="relation envelope ceiling"):
            preview_settings(max_envelope_fraction=value)
    # Disabled mode keeps the earlier plural range unchanged.
    legacy = preview_settings(relation_envelope_mode="disabled", max_envelope_fraction=1.0)
    assert legacy.max_envelope_fraction == 1.0
    # Applied: the 22/64 hull fits 0.4 and is refused under a lowered 0.3 cap.
    case = base_case()
    assert case.geometry.envelope.area_pixels == 22
    lowered = replace(
        case.request, support_preview_settings=preview_settings(max_envelope_fraction=0.3)
    )
    assert assemble(lowered).support_reason_code == "envelope_area_fraction_exceeded"
    # An unvalidated copy cannot widen the ceiling either.
    widened = SupportPreviewSettings.model_construct(
        **preview_settings().model_dump() | {"max_envelope_fraction": 0.5}
    )
    work = assemble(replace(case.request, support_preview_settings=widened))
    assert (work.support_status, work.support_reason_code) == (
        SupportStatus.UNSUPPORTED,
        "relation_envelope_cap_exceeded",
    )


@pytest.mark.parametrize("fraction", ["0.3", "0.41"])
def test_relation_cap_override_from_a_profile(
    project_tmp: Path, project_root: Path, fraction: str
) -> None:
    from image_correction.config import ConfigurationError

    root = project_tmp / "relation-cap-config"
    copy_tracked_tree(project_root, root)
    text = (root / "configs" / "dev.yaml").read_text(encoding="utf-8")
    mode = "    relation_envelope_mode: disabled\n"
    cap = "    max_envelope_fraction: 0.4\n"
    assert text.count(mode) == 1 and text.count(cap) == 1
    enabled = text.replace(mode, "    relation_envelope_mode: reviewed_hull\n")
    (root / "configs" / "relation-base.yaml").write_bytes(enabled.encode("utf-8"))
    (root / "configs" / "relation-cap.yaml").write_bytes(
        enabled.replace(cap, f"    max_envelope_fraction: {fraction}\n").encode("utf-8")
    )
    base = load_runtime_settings("configs/relation-base.yaml", root)
    if fraction == "0.41":
        with pytest.raises(ConfigurationError):
            load_runtime_settings("configs/relation-cap.yaml", root)
        return
    lowered = load_runtime_settings("configs/relation-cap.yaml", root)
    assert lowered.settings.correction is not None
    assert lowered.settings.correction.support_preview.max_envelope_fraction == 0.3
    assert runtime_config_sha256(lowered) != runtime_config_sha256(base)


def test_relation_ceiling_is_configured_and_required() -> None:
    # R3-EXPLICIT-CONFIG: a non-default ceiling raises the allowed cap; 0 and null refuse.
    raised = preview_settings(max_envelope_fraction=0.5, relation_envelope_fraction_ceiling=0.6)
    assert raised.max_envelope_fraction == 0.5
    with pytest.raises(ValidationError, match=r"relation envelope ceiling 0\.6"):
        preview_settings(max_envelope_fraction=0.7, relation_envelope_fraction_ceiling=0.6)
    for bad in (0.0, 1.5, float("nan"), None):
        with pytest.raises(ValidationError):
            preview_settings(relation_envelope_fraction_ceiling=bad)
    values = preview_settings().model_dump()
    del values["relation_envelope_fraction_ceiling"]
    with pytest.raises(ValidationError, match="relation_envelope_fraction_ceiling"):
        SupportPreviewSettings(**values)
    # The applied clamp follows the configured ceiling, not a source constant.
    case = base_case()
    widened = SupportPreviewSettings.model_construct(
        **preview_settings().model_dump()
        | {"max_envelope_fraction": 0.5, "relation_envelope_fraction_ceiling": 0.6}
    )
    assert assemble(
        replace(case.request, support_preview_settings=widened)
    ).support_reason_code != ("relation_envelope_cap_exceeded")


# T3 (Opus O1): relation candidates need the reviewer's strict attestations.


def _attestation(**updates: Any) -> Any:
    from image_correction.candidate_coordinator import RelationCandidateAttestation

    values: dict[str, Any] = {
        "holder_position_preserved": True,
        "holder_identity_preserved": True,
        "holder_view_preserved": True,
        "holder_clothing_preserved": True,
        "held_object_on_approved_footprint": True,
    } | updates
    return RelationCandidateAttestation.model_validate(values)


@pytest.mark.parametrize("value", [False, "true", 1, None])
@pytest.mark.parametrize(
    "field",
    [
        "holder_position_preserved",
        "holder_identity_preserved",
        "holder_view_preserved",
        "holder_clothing_preserved",
        "held_object_on_approved_footprint",
    ],
)
def test_candidate_attestations_are_strict_true(field: str, value: object) -> None:
    from image_correction.correction_jobs_api import CorrectionCandidateReviewRequest

    with pytest.raises(ValidationError):
        _attestation(**{field: value})
    document = {
        "decision": "accept",
        "expected_etag": "a" * 64,
        "relation_attestation": _attestation().model_dump() | {field: value},
    }
    with pytest.raises(ValidationError):
        CorrectionCandidateReviewRequest.model_validate_json(json.dumps(document))
    missing = _attestation().model_dump()
    del missing[field]
    with pytest.raises(ValidationError):
        CorrectionCandidateReviewRequest.model_validate_json(
            json.dumps(document | {"relation_attestation": missing})
        )
    accepted = CorrectionCandidateReviewRequest.model_validate_json(
        json.dumps(document | {"relation_attestation": _attestation().model_dump()})
    )
    assert accepted.relation_attestation == _attestation()


@pytest.mark.asyncio
async def test_relation_candidate_is_never_auto_accepted(tmp_path: Path) -> None:
    from image_correction.candidate_coordinator import (
        RELATION_ATTESTATION_REQUIRED,
        RELATION_ATTESTATION_UNEXPECTED,
        RELATION_CANDIDATE_REVIEW_REQUIRED,
        CandidateCoordinator,
        CandidateCoordinatorError,
        CandidateReviewDecision,
        CandidateReviewMode,
    )
    from image_correction.correction_jobs import (
        CorrectionJobState,
        CorrectionJobStore,
        CorrectionStoreLimits,
    )
    from tests.unit.test_candidate_coordinator import (
        passed_result,
        queue_candidate,
        route,
        settings,
    )

    store = CorrectionJobStore(
        tmp_path,
        tmp_path / "store" / "relation-jobs.sqlite3",
        tmp_path / "store" / "relation-artifacts",
        CorrectionStoreLimits(
            busy_timeout_ms=500,
            handoff_max_attempts=3,
            handoff_retry_backoff_seconds=0.05,
            max_transaction_records=3,
            max_recovery_jobs=20,
            retention_seconds=60,
        ),
    )
    (evidence,) = assemble(base_case().request).relation_envelopes

    def relation_result(context: Any) -> Any:
        return passed_result(context.job_id).model_copy(update={"relation_envelopes": (evidence,)})

    coordinator = CandidateCoordinator(
        store=store,
        routes=(route("sdxl", relation_result, lambda: None),),
        settings=settings("sdxl", review_mode=CandidateReviewMode.AUTOMATIC),
    )
    job = queue_candidate(store, "relation-job")
    paused = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    # A production route in automatic mode would complete a plain passed candidate.
    assert (paused.state, paused.reason_code) == (
        CorrectionJobState.AWAITING_CANDIDATE_REVIEW,
        RELATION_CANDIDATE_REVIEW_REQUIRED,
    )
    summary = json.loads(
        store.read_artifact(store.candidates_for_job(job.job_id)[0].result_artifact_id)
    )
    assert summary["relation_envelopes"][0]["envelope_sha256"] == evidence.envelope_sha256
    for kwargs, code in (
        ({"decision": CandidateReviewDecision.ACCEPT}, RELATION_ATTESTATION_REQUIRED),
        (
            {"decision": CandidateReviewDecision.REJECT, "relation_attestation": _attestation()},
            RELATION_ATTESTATION_UNEXPECTED,
        ),
        (
            {
                "decision": CandidateReviewDecision.ACCEPT,
                "relation_attestation": SimpleNamespace(**_attestation().model_dump()),
            },
            RELATION_ATTESTATION_UNEXPECTED,
        ),
    ):
        with pytest.raises(CandidateCoordinatorError, match=code):
            coordinator.review_candidate(job.job_id, expected_etag=paused.etag, **kwargs)
        assert store.get_job(job.job_id) == paused
    accepted = coordinator.review_candidate(
        job.job_id,
        decision=CandidateReviewDecision.ACCEPT,
        expected_etag=paused.etag,
        relation_attestation=_attestation(),
    )
    assert (accepted.state, accepted.reason_code) == (
        CorrectionJobState.COMPLETED,
        "candidate_accepted_by_review",
    )
    # A plain candidate refuses a stray attestation and keeps its earlier meaning.
    plain_coordinator = CandidateCoordinator(
        store=store,
        routes=(route("sdxl", lambda context: passed_result(context.job_id), lambda: None),),
        settings=settings("sdxl"),
    )
    plain_job = queue_candidate(store, "plain-job")
    plain_paused = await plain_coordinator.run_until_pause(
        plain_job.job_id, expected_etag=plain_job.etag
    )
    with pytest.raises(CandidateCoordinatorError, match=RELATION_ATTESTATION_UNEXPECTED):
        plain_coordinator.review_candidate(
            plain_job.job_id,
            decision=CandidateReviewDecision.ACCEPT,
            expected_etag=plain_paused.etag,
            relation_attestation=_attestation(),
        )
    plain_accepted = plain_coordinator.review_candidate(
        plain_job.job_id, decision=CandidateReviewDecision.ACCEPT, expected_etag=plain_paused.etag
    )
    assert plain_accepted.state is CorrectionJobState.COMPLETED


# T5 (Opus O3): the registry gate is the only negative-scope check on import.

REGISTRY_RELATION_REFUSAL = "relation envelope negative scope refused"


@pytest.mark.asyncio
async def test_imported_relation_manifest_refuses_at_the_registry_gate(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from image_correction.correction_review_operator import preview_reviewed_support
    from tests.unit.test_support_preview_operator import SamDouble, child, reviewed_decision

    h, decision, packet = await child(project_tmp, project_root, monkeypatch)
    try:
        receipt = preview_reviewed_support(
            h.composition, packet, evaluated_at=datetime.now(UTC), sam_executor=SamDouble()
        )
        decision = reviewed_decision(h, decision, receipt)
        auth_id, _ = register_human_reviewed_plan(
            h.composition, decision, evaluated_at=datetime.now(UTC)
        )
        registry = h.composition.registry
        authorization = registry.resolve(auth_id, actor_id=decision.actor_id)
        support = authorization.support_request
        assert support.evidence is not None and support.evidence.preview_artifact_id
        related = replace(
            authorization,
            authorization_id="authorization-relation",
            support_request=replace(
                support,
                evidence=replace(support.evidence, relation_envelopes=(base_case().approval,)),
            ),
        )
        manifest = encode_reviewed_execution_authorization(related)
        assert json.loads(manifest)["schema_version"] == "reviewed-execution-authorization-v3"
        assets = h.runtime.load_request_assets(
            decision.job_id, cloud_editor=False, evaluated_at=datetime.now(UTC)
        )
        store = h.runtime.store
        before = (store.get_job(decision.job_id), store.artifacts_for_job(decision.job_id))
        # Operator registration never ran for this manifest: only the registry's own
        # recomputation of the ledger group and negative scope can refuse it here.

        def import_relation() -> ReviewedAuthorizationError:
            with pytest.raises(
                ReviewedAuthorizationError, match=REGISTRY_RELATION_REFUSAL
            ) as error:
                registry.import_manifest(
                    manifest,
                    idempotency_key="relation-import",
                    destination_references=assets.references,
                )
            return error.value

        # The harness's stored 0.6 prompt evidence predates the current tags parser
        # revision; the gate refuses it as unverifiable instead of crashing.
        stale = import_relation()
        assert isinstance(stale.__cause__, ValueError)
        # Labelled seam: re-derive the prompt without that stale evidence so the gate
        # reaches the ledger-group and negative-scope recomputation itself.
        import image_correction.reviewed_ledger as ledger_module

        derive = ledger_module.request_prompt_envelopes
        monkeypatch.setattr(
            ledger_module,
            "request_prompt_envelopes",
            lambda request: derive(request.model_copy(update={"prompt_evidence": None})),
        )
        recomputed = import_relation()
        assert isinstance(recomputed.__cause__, ReviewedLedgerError)
        assert "relation_envelope_ledger_mismatch" in str(recomputed.__cause__)
        assert (store.get_job(decision.job_id), store.artifacts_for_job(decision.job_id)) == before
        assert registry.resolve(auth_id, actor_id=decision.actor_id) == authorization
    finally:
        await h.runtime.close()


# T6: the proposal CLI reads and writes only under ``runs/``.


@pytest.mark.asyncio
@pytest.mark.parametrize("outside", ["request", "output"])
async def test_proposal_cli_refuses_paths_outside_runs(
    project_tmp: Path,
    project_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    outside: str,
) -> None:
    import asyncio
    from argparse import Namespace

    from image_correction import cli
    from tests.unit.test_support_preview_operator import child

    h, decision, _ = await child(project_tmp, project_root, monkeypatch)
    built: list[str] = []

    def composition(*_args: Any) -> Any:
        built.append("composition")
        return h.composition

    monkeypatch.setattr(cli, "load_runtime_settings", lambda *_: h.resolved)
    monkeypatch.setattr(cli, "correction_production_from_settings", composition)
    packet = _proposal_packet(decision, runtime_config_sha256(h.resolved))
    inside_request = h.root / "runs" / "relation-proposal-request.json"
    outside_request = h.root / "configs" / "relation-proposal-request.json"
    for path in (inside_request, outside_request):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(packet)
    inside_output = h.root / "runs" / "relation-proposal"
    outside_output = h.root / "configs" / "relation-proposal"
    args = Namespace(
        confirm_relation_proposal=True,
        config="configs/dev.yaml",
        project_root=h.root,
        proposal_request=outside_request if outside == "request" else inside_request,
        output_dir=outside_output if outside == "output" else inside_output,
    )
    try:
        code = await asyncio.to_thread(cli._correction_relation_envelope_proposal, args)
        assert code == 2
        assert json.loads(capsys.readouterr().out) == {
            "status": "failed",
            "reason": "correction_relation_envelope_proposal",
        }
        assert built == []
        assert not inside_output.exists() and not outside_output.exists()
    finally:
        await h.runtime.close()


# C07 attempt 3, U1 (Opus R2-1): replay never crosses a SAM support change on any transport.


@pytest.mark.parametrize("transport", ["none", "visual_hint", "native_mask"])
def test_replay_misses_when_the_reviewed_sam_support_changes(transport: str) -> None:
    """A narrower reviewed mask recomputes; the recorded wider final never returns."""
    from image_correction.correction_pipeline import (
        PipelineReplayRecord,
        PipelineStatus,
        ReplayDisposition,
    )
    from tests.unit.test_composite_pipeline import _compose, _strategy

    capability = _capabilities(MaskTransport(transport))
    wide, wide_editor, _ = _compose(_strategy(), capabilities=capability)
    first = wide.runner(wide.work)
    assert first.status is PipelineStatus.PASSED_AUTOMATED_CHECKS, first.reason_codes
    record = PipelineReplayRecord(key=first.replay_key, result=first)
    assert wide.runner(wide.work, replay=record).replay_disposition is ReplayDisposition.HIT
    assert wide_editor.calls == 1
    narrow, narrow_editor, _ = _compose(_strategy(), mask_box=(1, 1, 3, 3), capabilities=capability)
    request = narrow.work.edit_request
    assert request is not None
    assert request.selected_mask_transport is MaskTransport(transport)
    assert narrow.work.diagnostic_support_mask_png != wide.work.diagnostic_support_mask_png
    second = narrow.runner(narrow.work, replay=record)
    assert second.replay_disposition is ReplayDisposition.INVALIDATED
    assert narrow_editor.calls == 1
    assert second.replay_key.support_identity_sha256 != first.replay_key.support_identity_sha256
    # (4, 4) lies only inside the recorded support: the current final keeps the source.
    with Image.open(io.BytesIO(SOURCE)) as source:
        original = source.convert("RGBA").getpixel((4, 4))
    assert _final_pixel(first, (4, 4)) != original
    assert _final_pixel(second, (4, 4)) == original


# C07 attempt 3, U2 (Sol R2-F1, Opus R2-2): authority is revalidated by content, never
# trusted by type; U3 (Opus R2-3): the jobs API, dispatcher and runtime forward it.

_ATTESTATION_FIELDS = (
    "holder_position_preserved",
    "holder_identity_preserved",
    "holder_view_preserved",
    "holder_clothing_preserved",
    "held_object_on_approved_footprint",
)


def _unvalidated_attestations() -> dict[str, Any]:
    """Exact-class attestations built without validation (labelled test doubles)."""
    from image_correction.candidate_coordinator import RelationCandidateAttestation

    valid = _attestation()
    forged: dict[str, Any] = {
        f"copy-{name}-false": valid.model_copy(update={name: False}) for name in _ATTESTATION_FIELDS
    }
    forged["construct-empty"] = RelationCandidateAttestation.model_construct()
    forged["construct-truthy-int"] = RelationCandidateAttestation.model_construct(
        **dict.fromkeys(_ATTESTATION_FIELDS, 1)
    )
    forged["construct-four-fields"] = RelationCandidateAttestation.model_construct(
        **dict.fromkeys(_ATTESTATION_FIELDS[:-1], True)
    )
    return forged


def _relation_runtime(project_tmp: Path) -> Any:
    from image_correction.candidate_coordinator import CandidateCoordinator
    from tests.unit.test_candidate_coordinator import passed_result, route, settings
    from tests.unit.test_correction_runtime import composed_runtime

    # The composed harness treats ``parents[2]`` as the project root and keeps its
    # ledgers under that root's ``.tmp``; build that shape inside this test's basetemp.
    case = project_tmp / "root" / ".tmp" / "runtime" / "case"
    case.mkdir(parents=True)
    runtime = composed_runtime(case)
    (evidence,) = assemble(base_case().request).relation_envelopes

    def relation_result(context: Any) -> Any:
        return passed_result(context.job_id).model_copy(update={"relation_envelopes": (evidence,)})

    runtime._candidates = CandidateCoordinator(
        store=runtime.store,
        routes=(route("sdxl", relation_result, lambda: None),),
        settings=settings("sdxl"),
    )
    return runtime


async def _paused_relation_job(runtime: Any, job_id: str) -> Any:
    from image_correction.candidate_coordinator import RELATION_CANDIDATE_REVIEW_REQUIRED
    from tests.unit.test_candidate_coordinator import queue_candidate

    job = queue_candidate(runtime.store, job_id)
    paused = await runtime._candidates.run_until_pause(job.job_id, expected_etag=job.etag)
    assert paused.reason_code == RELATION_CANDIDATE_REVIEW_REQUIRED
    return paused


@pytest.mark.asyncio
async def test_unvalidated_attestation_never_accepts_through_runtime_or_dispatcher(
    project_tmp: Path,
) -> None:
    from image_correction.candidate_coordinator import (
        RELATION_ATTESTATION_INVALID,
        CandidateCoordinatorError,
        CandidateReviewDecision,
    )
    from image_correction.correction_jobs import CorrectionJobState
    from tests.unit.test_correction_jobs_api import reviewed_dispatcher

    runtime = _relation_runtime(project_tmp)
    dispatcher = reviewed_dispatcher(runtime, project_tmp)
    try:
        paused = await _paused_relation_job(runtime, "relation-unvalidated")
        accept = {"decision": CandidateReviewDecision.ACCEPT, "expected_etag": paused.etag}
        for name, forged in _unvalidated_attestations().items():
            with pytest.raises(CandidateCoordinatorError, match=RELATION_ATTESTATION_INVALID):
                runtime.review_candidate(paused.job_id, relation_attestation=forged, **accept)
            assert runtime.store.get_job(paused.job_id) == paused, name
            with pytest.raises(CandidateCoordinatorError, match=RELATION_ATTESTATION_INVALID):
                await dispatcher.review_candidate(
                    paused.job_id, actor_id="actor-1", relation_attestation=forged, **accept
                )
            assert runtime.store.get_job(paused.job_id) == paused, name
        # The dispatcher forwards a validated attestation through the runtime.
        accepted = await dispatcher.review_candidate(
            paused.job_id, actor_id="actor-1", relation_attestation=_attestation(), **accept
        )
        assert (accepted.state, accepted.reason_code) == (
            CorrectionJobState.COMPLETED,
            "candidate_accepted_by_review",
        )
    finally:
        await dispatcher.close()
        await runtime.close()


@pytest.mark.asyncio
async def test_jobs_api_forwards_the_relation_attestation(project_tmp: Path) -> None:
    import httpx

    from image_correction.correction_jobs_api import create_correction_jobs_app
    from tests.unit.test_correction_jobs_api import api_limits, authorize

    runtime = _relation_runtime(project_tmp)
    app = create_correction_jobs_app(
        runtime=runtime,
        limits=api_limits(),
        planning_factory=lambda _submission, _source: None,  # type: ignore[arg-type,return-value]
        review_resolver=lambda _authorization_id, _actor_id: None,
        review_importer=lambda *_args: ("unused", False),
        authorize_request=authorize,
    )
    url = "/v1/correction/jobs/relation-api/candidate-review"
    headers = {"x-actor": "actor-1"}
    valid = _attestation().model_dump()
    try:
        paused = await _paused_relation_job(runtime, "relation-api")
        body = {"decision": "accept", "expected_etag": paused.etag}
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client,
        ):
            for refused in (
                body,
                body | {"relation_attestation": valid | {"holder_view_preserved": False}},
                body | {"relation_attestation": {}},
            ):
                response = await client.post(url, json=refused, headers=headers)
                assert response.status_code == 422, response.text
                assert response.json() == {"error": "candidate_review_invalid"}
                assert runtime.store.get_job(paused.job_id) == paused
            response = await client.post(
                url, json=body | {"relation_attestation": valid}, headers=headers
            )
            assert response.status_code == 200, response.text
            assert response.json()["state"] == "completed"
            assert response.json()["reason_code"] == "candidate_accepted_by_review"
    finally:
        await runtime.close()


def test_approvals_are_revalidated_by_content_not_type() -> None:
    """U2 sibling sweep: relation and plural approvals in support evidence."""
    from image_correction.support_preview import (
        PluralCandidateApproval,
        RelationEnvelopeApproval,
    )

    evidence = base_case().request.evidence
    assert evidence is not None
    (approval,) = evidence.relation_envelopes
    forged_relations = {
        "native-review-false": approval.model_copy(update={"native_resolution_reviewed": False}),
        "unqueried-false": approval.model_copy(
            update={"unqueried_objects_absent_confirmed": False}
        ),
        "motion-token": approval.model_copy(update={"held_object_motion": "teleport"}),
        "decision-token": approval.model_copy(update={"decision": "APPROVE"}),
        # Serializes to valid JSON, but the object itself is not the validated shape.
        "requirements-as-list": approval.model_copy(
            update={"relation_requirement_ids": list(approval.relation_requirement_ids)}
        ),
        "construct-empty": RelationEnvelopeApproval.model_construct(),
    }
    for forged in forged_relations.values():
        with pytest.raises(ValueError, match="relation envelope approvals are invalid"):
            replace(evidence, relation_envelopes=(forged,))
    plural = PluralCandidateApproval(
        region_id="r-cup",
        candidate_ids=("candidate-1",),
        sam_response_sha256="a" * 64,
        approve_envelope=False,
    )
    forged_plural = {
        "approve-truthy-int": plural.model_copy(update={"approve_envelope": 1}),
        "duplicate-candidates": plural.model_copy(
            update={"candidate_ids": ("candidate-1", "candidate-1")}
        ),
        "construct-partial": PluralCandidateApproval.model_construct(region_id="r-cup"),
        "candidates-as-list": plural.model_copy(update={"candidate_ids": ["candidate-1"]}),
    }
    for forged in forged_plural.values():
        with pytest.raises(ValueError, match="plural approval region binding is invalid"):
            replace(evidence, relation_envelopes=(), plural_candidates={"r-cup": forged})
    # Validated objects and exact copies keep their meaning.
    assert replace(evidence, relation_envelopes=(approval.model_copy(),)).relation_envelopes
    kept = replace(evidence, relation_envelopes=(), plural_candidates={"r-cup": plural})
    assert kept.plural_candidates["r-cup"] == plural


# C07 attempt 4, V1 (Sol R3-F1, Opus R3-1): evidence owns its validated approvals.


class _AlwaysEqual(str):
    """Labelled adversarial double: a ``str`` subclass that claims equality to anything."""

    __hash__ = str.__hash__

    def __eq__(self, other: object) -> bool:
        return True

    def __ne__(self, other: object) -> bool:
        return False


def test_relation_evidence_owns_its_validated_approval() -> None:
    """Mutating the caller's object after construction never changes the authority."""
    case = base_case()
    assert case.request.evidence is not None
    declined = case.approval.model_copy(update={"decision": "decline"})
    request = replace(
        case.request, evidence=replace(case.request.evidence, relation_envelopes=(declined,))
    )
    assert request.evidence is not None
    (owned,) = request.evidence.relation_envelopes
    assert owned is not declined and owned == declined
    assert assemble(request).support_reason_code == "relation_envelope_declined"
    # Labelled hostile in-process mutation of the caller's frozen object.
    declined.__dict__["decision"] = "approve"
    work = assemble(request)
    assert (work.support_status, work.support_reason_code) == (
        SupportStatus.NEEDS_REVIEW,
        "relation_envelope_declined",
    )
    assert not work.relation_envelopes
    # The same holds for a validated approval whose original loses a confirmation.
    approved = case.approval.model_copy()
    kept = replace(
        case.request, evidence=replace(case.request.evidence, relation_envelopes=(approved,))
    )
    approved.__dict__["native_resolution_reviewed"] = False
    assert kept.evidence is not None
    assert kept.evidence.relation_envelopes[0].native_resolution_reviewed is True


def test_hostile_str_subclass_cannot_change_relation_or_plural_authority() -> None:
    case = base_case()
    assert case.request.evidence is not None
    hostile = case.approval.model_copy(update={"decision": _AlwaysEqual("decline")})
    request = replace(
        case.request, evidence=replace(case.request.evidence, relation_envelopes=(hostile,))
    )
    assert request.evidence is not None
    (owned,) = request.evidence.relation_envelopes
    assert type(owned.decision) is str and owned.decision == "decline"
    assert assemble(request).support_reason_code == "relation_envelope_declined"
    # Plural: a hostile key refuses; a hostile field value is replaced by a plain copy.
    plural = PluralCandidateApproval(
        region_id="r-cup",
        candidate_ids=("candidate-1",),
        sam_response_sha256="a" * 64,
        approve_envelope=False,
    )
    with pytest.raises(ValueError, match="plural approval region binding is invalid"):
        replace(
            case.request.evidence,
            relation_envelopes=(),
            plural_candidates={_AlwaysEqual("r-cup"): plural},
        )
    disguised = plural.model_copy(update={"region_id": _AlwaysEqual("r-cup")})
    evidence = replace(
        case.request.evidence, relation_envelopes=(), plural_candidates={"r-cup": disguised}
    )
    stored = evidence.plural_candidates["r-cup"]
    assert stored is not disguised and type(stored.region_id) is str
    assert all(type(key) is str for key in evidence.plural_candidates)


def test_plural_evidence_owns_its_validated_decline() -> None:
    """Sol R3-F1 plural reproduction as a tracked regression."""
    from image_correction.audit_plan import EditOperationKind

    request, _, _ = plural_fixtures.frozen_request(operation=EditOperationKind.INTERACTION)
    assert request.evidence is not None
    declined = request.evidence.plural_candidates["r-host"].model_copy(
        update={"approve_envelope": False}
    )
    request = replace(
        request, evidence=replace(request.evidence, plural_candidates={"r-host": declined})
    )
    assert plural_fixtures.assemble(request).support_reason_code == (
        "interaction_envelope_not_approved"
    )
    # Labelled hostile in-process mutation of the caller's frozen object.
    declined.__dict__["approve_envelope"] = 1
    work = plural_fixtures.assemble(request)
    assert work.support_reason_code == "interaction_envelope_not_approved"
    assert not work.support_envelopes


def test_envelope_dilation_scope_admits_remove_only_and_refuses_all() -> None:
    from image_correction.audit_plan import EditOperationKind
    from image_correction.deterministic_composite import (
        CandidateColorMetadata,
        PreservationStrategy,
        PreservationStrategyName,
    )
    from image_correction.support_assembly import (
        SupportStatus,
        assemble_correction_pipeline_input,
    )

    all_scope = PreservationStrategy(
        name=PreservationStrategyName.DETERMINISTIC_COMPOSITE,
        inner_feather_px=0,
        png_compress_level=6,
        max_final_bytes=1 << 20,
        max_image_pixels=1 << 20,
        max_feather_pixel_passes=1 << 30,
        candidate_color_metadata=CandidateColorMetadata.UNDECLARED,
        restore_resample="bicubic",
        source_resample="bicubic",
        mask_dilation_px=16,
        max_resolution=None,
        mask_dilation_scope="all",
    )
    remove_only = replace(all_scope, mask_dilation_scope="remove_only")

    case = base_case()
    refused_rel = assemble_correction_pipeline_input(
        case.request, preservation_strategy=all_scope, host_contact_base_fraction=1.0
    )
    assert (refused_rel.support_status, refused_rel.support_reason_code) == (
        SupportStatus.UNSUPPORTED,
        "relation_envelope_transform_unqualified",
    )
    admitted_rel = assemble_correction_pipeline_input(
        case.request, preservation_strategy=remove_only, host_contact_base_fraction=1.0
    )
    assert admitted_rel.support_status is SupportStatus.READY
    assert admitted_rel.support_reason_code is None

    plural_request, plural_sam, _ = plural_fixtures.frozen_request(
        operation=EditOperationKind.INTERACTION
    )
    refused_plural = assemble_correction_pipeline_input(
        plural_request,
        sam_executor=plural_sam,
        preservation_strategy=all_scope,
        host_contact_base_fraction=1.0,
    )
    assert (refused_plural.support_status, refused_plural.support_reason_code) == (
        SupportStatus.UNSUPPORTED,
        "envelope_transform_unqualified",
    )
    admitted_plural = assemble_correction_pipeline_input(
        plural_request,
        sam_executor=plural_sam,
        preservation_strategy=remove_only,
        host_contact_base_fraction=1.0,
    )
    assert admitted_plural.support_status is SupportStatus.READY
    assert admitted_plural.support_reason_code is None


def test_propose_relation_envelope_forwards_host_contact_base_fraction(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F1: propose_relation_envelope forwards placement_planning.host_contact_base_fraction."""
    from datetime import timedelta

    from fastapi import FastAPI

    import image_correction.correction_review_operator as operator_module
    from image_correction.config import RuntimeSettings, resolve_runtime_settings
    from image_correction.contracts import CorrectionRequest, ImageSize
    from image_correction.correction_gate import CorrectionReviewBundle
    from image_correction.correction_jobs import (
        CorrectionArtifactKind,
        CorrectionJobState,
        CorrectionJobStore,
        CorrectionStoreLimits,
        correction_request_digest,
    )
    from image_correction.correction_production import CorrectionProductionComposition
    from image_correction.correction_review_operator import (
        RelationEnvelopeProposalRequestFile,
        SupportPreviewRequestFile,
        preview_reviewed_support,
    )
    from image_correction.editor_contracts import ReferenceSupport
    from image_correction.language_fields import attach_language_record
    from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
    from image_correction.requirement_ledger import (
        LOCAL_PLANNER_PROVIDER_ID,
        ExtractionMethod,
        RequirementPlannerPayload,
        ledger_from_planner_payload,
    )
    from image_correction.requirement_reconciliation import reconcile_audit_plan
    from image_correction.reviewed_authorizations import ReviewedExecutionRegistry
    from tests.unit.test_correction_runtime import composed_runtime

    img_buf = io.BytesIO()
    Image.new("RGB", (8, 8), (10, 10, 10)).save(img_buf, format="PNG")
    source_bytes = img_buf.getvalue()
    source_sha = hashlib.sha256(source_bytes).hexdigest()

    def _run_proposal(fraction: float) -> tuple[dict[str, object], list[float]]:
        root = project_tmp / f"proposal-{fraction}"
        root.mkdir(parents=True, exist_ok=True)
        for directory in ("configs", "prompts"):
            copy_tracked_tree(project_root, root, directory)
        raw_cfg = load_runtime_settings("configs/dev.yaml", root).settings.model_dump(mode="python")
        raw_cfg["correction"]["support_preview"]["relation_envelope_mode"] = "reviewed_hull"
        raw_cfg["correction"]["support_preview"]["envelope_dilation_px"] = 0
        raw_cfg["correction"]["support_preview"]["max_envelope_fraction"] = 0.4
        raw_cfg["correction"]["support_preview"]["relation_envelope_fraction_ceiling"] = 0.4
        raw_cfg["policy"]["placement_approval"] = "approved_scope"
        raw_cfg["placement_planning"]["host_contact_base_fraction"] = fraction
        raw_cfg["requirement_planner"] = reader_settings().model_dump(mode="python")
        bind_used_roles(raw_cfg)
        resolved = resolve_runtime_settings(RuntimeSettings.model_validate(raw_cfg), root)
        config_sha = runtime_config_sha256(resolved)

        affirmative = [
            {"segment": 0, "kind": "entity", "excerpt": "man", "atomic": True},
            {"segment": 0, "kind": "entity", "excerpt": "cup", "atomic": True},
            {
                "segment": 0,
                "kind": "relation",
                "excerpt": "holding",
                "atomic": True,
                "depends_on": [0, 1],
                "negative_target": "none",
            },
        ]
        original = build_prompt_envelope(
            prompt_id="original-prompt",
            role=PromptRole.ORIGINAL,
            raw_content=PROMPT,
            declared_format=PromptFormat.NATURAL_LANGUAGE,
        )
        planner_payload = RequirementPlannerPayload.model_validate(
            {
                "contract_version": "4",
                "coverage_complete": True,
                "requirements": affirmative_items(affirmative),
            }
        )
        assert resolved.settings.requirement_planner is not None
        built_ledger = ledger_from_planner_payload(
            original=original,
            enhanced=None,
            payload=planner_payload,
            extraction_method=ExtractionMethod.LOCAL,
            provider_id=LOCAL_PLANNER_PROVIDER_ID,
            attempts=reader_attempts(),
            edit_instruction=False,
            order_verdicts=None,
        )
        ledger = attach_language_record(
            built_ledger,
            planner_payload,
            original,
            max_quote_characters=(
                resolved.settings.requirement_planner.language_fields.max_quote_characters or 64
            ),
        )
        by_kind = {item.kind: item for item in ledger.requirements}
        man_id = next(item.id for item in ledger.requirements if item.text == "man")
        cup_id = next(item.id for item in ledger.requirements if item.text == "cup")
        hold_id = by_kind[RequirementKind.RELATION].id

        policy = relation_policy(placement_approval="approved_scope")
        payload = base_payload(relocate=True, footprint=(0.25, 0.0, 0.375, 0.25))
        payload["requirements"] = [
            {
                "id": item.id,
                "kind": item.kind.value,
                "text": item.text,
                "source": {
                    "kind": "user_prompt",
                    "ref": "original_prompt",
                    "span": item.source.excerpt,
                },
                "depends_on": list(item.depends_on),
                "status": "violated" if item.kind is RequirementKind.RELATION else "satisfied",
                "evidence": "The trusted review recorded this state.",
                "observation_type": "visible",
            }
            for item in ledger.requirements
        ]
        payload["edits"][0]["requirement_ids"] = [hold_id]
        plan = AuditPlan.validate_payload(
            payload,
            context=AuditPlanValidationContext(original_prompt=PROMPT, policy=policy),
        )
        plan_sha = canonical_plan_sha256(plan)

        request = CorrectionRequest(
            request_id=f"job-prop-{fraction}".replace(".", "-"),
            original_prompt=PROMPT,
            enhanced_prompt=None,
            source_image_id="source-1",
            source_sha256=source_sha,
            source_size=ImageSize(width=8, height=8),
            user_selections={},
            explicit_reference_ids=(),
            policy=policy,
            provider_profile_id="test-profile",
            output_dir="runs/relation-proposal",
            upstream_metadata={"fixture": "relation-proposal"},
        )
        bundle = CorrectionReviewBundle(
            request_id=request.request_id,
            original_prompt_id=ledger.original_prompt_id,
            original_prompt_sha256=ledger.original_prompt_sha256,
            enhanced_prompt_id=ledger.enhanced_prompt_id,
            enhanced_prompt_sha256=ledger.enhanced_prompt_sha256,
            source_image_id=request.source_image_id,
            source_sha256=request.source_sha256,
            policy_sha256=policy_sha256(policy),
            ledger_sha256=ledger.sha256,
            ledger=ledger,
            audit_plan_sha256=plan_sha,
            audit_plan=plan,
            reconciliation=reconcile_audit_plan(ledger, plan),
        )

        store_dir = root / "runs" / "store"
        store_dir.mkdir(parents=True, exist_ok=True)
        store = CorrectionJobStore(
            root,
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
        request_bytes = request.model_dump_json().encode("utf-8")
        job, _ = store.create_job(
            request.request_id,
            actor_id="actor-1",
            idempotency_key=f"rel-prop-{fraction}",
            request_sha256=correction_request_digest(request_bytes, source_bytes, b"", b""),
            candidate_review_mode="policy_selectable",
            deadline_at=datetime.now(UTC) + timedelta(minutes=5),
        )
        for state in (CorrectionJobState.QUEUED, CorrectionJobState.PLANNING):
            job = store.transition(job.job_id, state, expected_etag=job.etag)
        store.add_artifact(
            job.job_id,
            CorrectionArtifactKind.REQUEST,
            "application/json",
            request_bytes,
        )
        store.add_artifact(
            job.job_id, CorrectionArtifactKind.SOURCE_IMAGE, "image/png", source_bytes
        )
        bundle_record, _ = store.add_artifact(
            job.job_id,
            CorrectionArtifactKind.PLAN_REVIEW_BUNDLE,
            "application/json",
            bundle.model_dump_json().encode("utf-8"),
        )
        job = store.transition(
            job.job_id,
            CorrectionJobState.AWAITING_PLAN_REVIEW,
            expected_etag=job.etag,
            reason_code="reviewed_replay_required",
        )
        runtime = composed_runtime(root)
        runtime._store = store
        runtime._settings = replace(runtime._settings, config_sha256=config_sha)
        registry = ReviewedExecutionRegistry(store, config_sha256=config_sha, resolved=resolved)
        assert resolved.settings.correction is not None
        route_id = resolved.settings.correction.candidate_policy.ordered_service_ids[0]
        capability = _capabilities(references=ReferenceSupport.MULTIPLE)
        composition = CorrectionProductionComposition(
            app=cast(FastAPI, object()),
            runtime=runtime,
            registry=registry,
            resolved=resolved,
            route_capability_ids={route_id: capability.capability_id},
        )
        try:
            expected_sam = operator_module._preview_sam_provenance(
                resolved.settings.require_segmentation(),
                resolved.settings.correction.support_preview,
            )

            class LocalRelationSam(RelationSam):
                def segment(self, work_item: Any, *, timeout_seconds: float) -> SamResponse:
                    return (
                        super()
                        .segment(work_item, timeout_seconds=min(timeout_seconds, 120.0))
                        .model_copy(update={"provenance": expected_sam})
                    )

            sam = LocalRelationSam({"r-man": (HOLDER,), "r-cup": ((2, 0, 4, 2),)})
            preview_packet = SupportPreviewRequestFile(
                schema_version="correction-support-preview-request-v1",
                job_id=job.job_id,
                actor_id=job.actor_id,
                expected_job_etag=job.etag,
                expected_bundle_sha256=bundle_record.sha256,
            )
            previewed = preview_reviewed_support(
                composition,
                preview_packet,
                evaluated_at=datetime.now(UTC),
                sam_executor=sam,
                report_path=False,
            )
            frozen_preview = FrozenSupportPreview.model_validate_json(
                store.read_artifact(str(previewed["preview_artifact_id"])), strict=True
            )
            sam_response_sha = frozen_preview.sam_response_sha256
            proposal_packet = RelationEnvelopeProposalRequestFile.model_validate_json(
                json.dumps(
                    {
                        "schema_version": "correction-relation-envelope-proposal-request-v1",
                        "job_id": job.job_id,
                        "actor_id": job.actor_id,
                        "expected_job_etag": job.etag,
                        "expected_bundle_sha256": bundle_record.sha256,
                        "support_evidence": {
                            "evidence_id": "evidence-rel-1",
                            "plan_sha256": plan_sha,
                            "source_image_id": request.source_image_id,
                            "source_sha256": bundle.source_sha256,
                            "config_sha256": config_sha,
                            "policy_sha256": bundle.policy_sha256,
                            "reviewed_by": "reviewer-1",
                            "reviewed": True,
                            "frozen": True,
                            "accepted_candidates": {
                                "r-man": {
                                    "candidate_id": "candidate-1",
                                    "sam_response_sha256": sam_response_sha,
                                },
                                "r-cup": {
                                    "candidate_id": "candidate-1",
                                    "sam_response_sha256": sam_response_sha,
                                },
                            },
                            "approved_placement_region_ids": [],
                            "approved_global_region_ids": [],
                            "protected_masks": [],
                            "protected_evidence_complete": True,
                            "preview_artifact_id": previewed["preview_artifact_id"],
                            "preview_sha256": previewed["preview_sha256"],
                        },
                        "selection": {
                            "group_id": "group-hold",
                            "relation_type": "manual_hold",
                            "method": "hull",
                            "edit_id": "ed-hold",
                            "holder_region_id": "r-man",
                            "holder_entity_id": "e-man",
                            "holder_candidate_id": "candidate-1",
                            "held_object_region_id": "r-cup",
                            "held_object_entity_id": "e-cup",
                            "held_object_candidate_id": "candidate-1",
                            "relation_requirement_ids": [hold_id],
                            "role_requirement_bindings": [
                                {"requirement_id": man_id, "role": "holder"},
                                {"requirement_id": cup_id, "role": "held_object"},
                            ],
                            "held_object_motion": "relocate",
                            "future_footprint_region_id": "r-spot",
                            "sam_response_sha256": sam_response_sha,
                        },
                    }
                )
            )

            seen_fractions: list[float] = []
            real_resolve = operator_module._resolve_regions

            def spy_resolve(*args: object, **kwargs: object) -> Any:
                seen_fractions.append(float(cast(float, kwargs["host_contact_base_fraction"])))
                return real_resolve(*args, **kwargs)  # type: ignore[arg-type]

            monkeypatch.setattr(operator_module, "_resolve_regions", spy_resolve)
            proposal = propose_relation_envelope(
                composition,
                proposal_packet,
                evaluated_at=datetime.now(UTC),
                second_reader=Judge(),
            )
            return proposal.report, seen_fractions
        finally:
            import asyncio

            asyncio.run(runtime.close())

    report_025, seen_025 = _run_proposal(0.25)
    assert report_025["status"] == "proposed"
    assert seen_025 == [0.25]

    report_100, seen_100 = _run_proposal(1.0)
    assert report_100["status"] == "proposed"
    assert seen_100 == [1.0]
