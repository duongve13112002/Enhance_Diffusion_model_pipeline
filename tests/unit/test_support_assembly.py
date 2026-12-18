"""CPU-only tests for reviewed-plan support assembly."""

from __future__ import annotations

import base64
import hashlib
import io
from collections.abc import Callable
from dataclasses import replace
from typing import Any, cast

import pytest
from PIL import Image

import image_correction.support_assembly as assembly_module
from image_correction.audit_plan import AuditPlan, AuditPlanValidationContext, EditOperationKind
from image_correction.concurrency import ServiceDeadlineError, WorkerStartupTimeoutError
from image_correction.config import SupportPreviewSettings
from image_correction.contracts import CorrectionPolicy
from image_correction.correction_composition import (
    CorrectionEditorRoute,
    ReviewedCorrectionComposer,
    TechnicalVerificationProfile,
    adapt_contract_editor,
    adapt_external_sam_executor,
)
from image_correction.correction_pipeline import (
    PipelineStage,
    PipelineStatus,
    SupportStatus,
    _request_binding_problem,
)
from image_correction.deterministic_composite import (
    NATIVE_ONLY_PRESERVATION,
)
from image_correction.editor_contracts import (
    CancellationSupport,
    CanvasMode,
    CapabilityEvidenceBinding,
    ConcurrencyMode,
    EditorCapabilities,
    EditorResult,
    EditorResultStatus,
    IdempotencySupport,
    ImageDescriptor,
    ImageMediaType,
    ImagePayload,
    ImageRole,
    MaskExecutionEvidence,
    MaskTransport,
    RawCandidateProvenance,
    ReferenceSupport,
    RegionSupportKind,
)
from image_correction.evaluation_replay import (
    PlannerEvidenceSource,
    ReviewedPlanProvenance,
    ReviewedPlanReplay,
    canonical_plan_sha256,
)
from image_correction.masking import encode_binary_mask, validate_mask_png
from image_correction.references import (
    BindingDecision,
    BindingStrength,
    ReferenceBinding,
    ReferenceRole,
)
from image_correction.sam3_contracts import (
    PixelBox,
    SamCandidate,
    SamProvenance,
    SamQueryResult,
    SamResponse,
)
from image_correction.support_assembly import (
    CandidateApproval,
    ReferenceImageEvidence,
    SupportAssemblyEvidence,
    SupportAssemblyRequest,
    assemble_correction_pipeline_input,
)
from image_correction.verification_contracts import (
    VerificationPayload,
    VerificationProvenance,
    VerificationReport,
    VerificationValidationContext,
)

PROMPT = "Fix item"
CONFIG_SHA = "c" * 64


def _png(color: tuple[int, int, int] = (10, 20, 30)) -> bytes:
    output = io.BytesIO()
    Image.new("RGB", (8, 8), color).save(output, format="PNG")
    return output.getvalue()


SOURCE = _png()
SOURCE_SHA = hashlib.sha256(SOURCE).hexdigest()


def _mask(box: tuple[int, int, int, int]) -> bytes:
    image = Image.new("L", (8, 8), 0)
    image.paste(255, box)
    return encode_binary_mask(image)


def _policy(kind: str = "visible") -> CorrectionPolicy:
    # ``footprint`` is a relation edit that moves an observed entity onto a reviewed
    # placement footprint, and ``host`` a relation edit inside an observed host's
    # subregion: the only non-introducing uses of those region families that R3
    # invariant I1 keeps (anything introducing content needs attested F4 authority).
    return CorrectionPolicy(
        allow_global_edit=kind == "global",
        allow_layout_change=kind in {"footprint", "host"},
        placement_approval=(
            "approved_scope" if kind in {"placement", "footprint"} else "review_required"
        ),
        preservation_mode="semantic",
        max_extra_vlm_calls=1,
    )


def _reviewed_plan(
    kind: str = "visible",
    *,
    selection: str = "one",
    recommendation: str = "edit",
    reference: bool = False,
    reference_subject: str | None = None,
    legacy_preservation: bool = False,
) -> ReviewedPlanReplay:
    # R3-A1: the editor prompt compiler names a reference only by the ENTITY text it
    # is bound to. A caller that sends the reference passes that noun; the default
    # keeps the attribute requirement every other fixture already binds.
    status = "satisfied" if recommendation == "unchanged" else "violated"
    observation = "visible"
    regions: list[dict[str, object]] = []
    entities: list[dict[str, object]] = []
    edits: list[dict[str, object]] = []
    if recommendation == "edit":
        if kind == "global":
            regions = [
                {
                    "id": "r-global",
                    "kind": "global",
                    "target_entity_ids": [],
                    "sam_text": None,
                    "selection": None,
                    "selector_box_xyxy_norm": None,
                    "parent_region_id": None,
                    "box_xyxy_norm": None,
                    "purpose": "The approved whole canvas.",
                }
            ]
            operation = "global"
            target_ids: list[str] = []
            region_ids = ["r-global"]
        else:
            footprint = kind in {"placement", "footprint"}
            # Only the ADD fixture targets content SOURCE does not show (R3 I1).
            unobserved = kind == "placement"
            entities = [
                {
                    "id": "e1",
                    "description": "The target item.",
                    "visibility": "not_observed" if unobserved else "visible",
                    "box_xyxy_norm": None if unobserved else [0.0, 0.0, 1.0, 1.0],
                }
            ]
            operation = {"placement": "add", "footprint": "relation", "host": "relation"}.get(
                kind, "attribute"
            )
            target_ids = ["e1"]
            if footprint:
                regions = [
                    {
                        "id": "r-placement",
                        "kind": "placement",
                        "target_entity_ids": ["e1"],
                        "sam_text": None,
                        "selection": None,
                        "selector_box_xyxy_norm": None,
                        "parent_region_id": None,
                        "box_xyxy_norm": [0.25, 0.25, 0.75, 0.75],
                        "purpose": "Approved future footprint.",
                    }
                ]
                region_ids = ["r-placement"]
            else:
                regions = [
                    {
                        "id": "r-host",
                        "kind": "existing",
                        "target_entity_ids": ["e1"],
                        "sam_text": "target item",
                        "selection": selection,
                        "selector_box_xyxy_norm": None,
                        "parent_region_id": None,
                        "box_xyxy_norm": None,
                        "purpose": "Ground the visible host.",
                    }
                ]
                region_ids = ["r-host"]
                if kind == "host":
                    regions.append(
                        {
                            "id": "r-sub",
                            "kind": "host_subregion",
                            "target_entity_ids": ["e1"],
                            "sam_text": None,
                            "selection": None,
                            "selector_box_xyxy_norm": None,
                            "parent_region_id": "r-host",
                            "box_xyxy_norm": [0.25, 0.25, 0.75, 0.75],
                            "purpose": "Only the reviewed host subregion.",
                        }
                    )
                    region_ids.append("r-sub")
        edits = [
            {
                "id": "ed1",
                "requirement_ids": ["q1"],
                "operation": operation,
                "target_entity_ids": target_ids,
                "region_ids": region_ids,
                "reference_ids": ["ref1"] if reference else [],
                "change_instruction": "Apply only the reviewed correction.",
                "preserve_content": ["Everything outside approved support."],
                **({} if legacy_preservation else {"preserve_requirement_ids": [[]]}),
            }
        ]
    payload = {
        "schema_version": "0.5",
        "stage": "audit_plan",
        "requirements": [
            {
                "id": "q1",
                "kind": ("global" if kind == "global" else "attribute")
                if reference_subject is None
                else "entity",
                "text": "Fix the target item." if reference_subject is None else reference_subject,
                "source": {
                    "kind": "user_prompt",
                    "ref": "original_prompt",
                    "span": "Fix item",
                },
                "depends_on": [],
                "status": status,
                "evidence": "The trusted review recorded this state.",
                "observation_type": observation,
            }
        ],
        "entities": entities,
        "knowledge_decisions": [],
        "regions": regions,
        "edits": edits,
        "retrieval_requests": [],
        "recommendation": recommendation,
        "open_questions": ["Manual decision required."] if recommendation == "review" else [],
        "coverage_notes": "The reviewed scope is complete.",
    }
    references = frozenset({"ref1"}) if reference else frozenset()
    context = AuditPlanValidationContext(
        original_prompt=PROMPT,
        reference_ids=references,
        reference_requirement_allowlist={"ref1": frozenset({"q1"})} if reference else {},
        policy=_policy(kind),
    )
    plan = AuditPlan.validate_payload(payload, context=context)
    plan_sha = canonical_plan_sha256(plan)
    provenance = ReviewedPlanProvenance(
        replay_id="replay-1",
        plan_id="plan-1",
        evidence_source=PlannerEvidenceSource.QWEN_LIVE,
        planner_provider_id="qwen-requirement-planner",
        planner_model_id="qwen3.5-2b",
        prompt_revision="V06",
        prompt_sha256=hashlib.sha256(PROMPT.encode()).hexdigest(),
        source_sha256=SOURCE_SHA,
        config_sha256=CONFIG_SHA,
        plan_sha256=plan_sha,
        reviewed=True,
        frozen=True,
        reviewed_by="reviewer-1",
    )
    return ReviewedPlanReplay(plan=plan, provenance=provenance)


def _capabilities(
    mask: MaskTransport = MaskTransport.NATIVE_MASK,
    references: ReferenceSupport = ReferenceSupport.NONE,
) -> EditorCapabilities:
    evidence = CapabilityEvidenceBinding(
        evidence_id="evidence-1",
        report_sha256="e" * 64,
        backend_id="backend-1",
        model_revision="model-revision-1",
        runtime_revision="runtime-revision-1",
    )
    return EditorCapabilities(
        reference_manifest_required=False,
        capability_id="capability-1",
        backend_id="backend-1",
        provider_id="provider-1",
        model_id="model-1",
        model_revision="model-revision-1",
        runtime_revision="runtime-revision-1",
        mask_transport=mask,
        reference_support=references,
        max_reference_images=0 if references is ReferenceSupport.NONE else 4,
        canvas_modes=frozenset({CanvasMode.SOURCE_SIZE}),
        cancellation=CancellationSupport.NONE,
        idempotency=IdempotencySupport.NONE,
        concurrency_mode=ConcurrencyMode.CAPACITY_ONE,
        max_concurrent_requests=1,
        raw_candidate_output=True,
        mask_execution_evidence=(
            MaskExecutionEvidence(
                binding=evidence,
                convention="white pixels identify editable source pixels",
                empty_full_partial_tested=True,
                source_canvas_tested=True,
            )
            if mask is MaskTransport.NATIVE_MASK
            else None
        ),
    )


def _request(
    kind: str = "visible",
    *,
    selection: str = "one",
    recommendation: str = "edit",
    reference: bool = False,
    evidence: SupportAssemblyEvidence | None = None,
    capabilities: EditorCapabilities | None = None,
    editor_seed: int | None = None,
    reference_subject: str | None = None,
    legacy_preservation: bool = False,
) -> SupportAssemblyRequest:
    approvals = {
        "approved_placement_region_ids": frozenset({"r-placement"})
        if kind in {"placement", "footprint"}
        else frozenset(),
        "approved_global_region_ids": frozenset({"r-global"}) if kind == "global" else frozenset(),
    }
    replay = _reviewed_plan(
        kind,
        selection=selection,
        recommendation=recommendation,
        reference=reference,
        reference_subject=reference_subject,
        legacy_preservation=legacy_preservation,
    )
    policy = _policy(kind)
    active_evidence = evidence or SupportAssemblyEvidence(
        evidence_id="support-evidence-1",
        plan_sha256=replay.provenance.plan_sha256,
        source_image_id="source-1",
        source_sha256=replay.provenance.source_sha256,
        config_sha256=replay.provenance.config_sha256,
        policy_sha256=assembly_module.policy_sha256(policy),
        reviewed_by=replay.provenance.reviewed_by,
        reviewed=True,
        frozen=True,
        protected_evidence_complete=True,
        **approvals,
    )
    return SupportAssemblyRequest(
        job_id="job-1",
        source_image_id="source-1",
        source_bytes=SOURCE,
        reviewed_plan=replay,
        capabilities=capabilities or _capabilities(),
        policy=policy,
        evidence=active_evidence,
        expected_sam_provenance=_sam_provenance(),
        max_image_pixels=64,
        sam_timeout_seconds=120.0,
        editor_seed=editor_seed,
        sam_max_candidates=32,
    )


class SamExecutor:
    def __init__(
        self,
        masks: tuple[bytes, ...],
        *,
        status: str = "detected",
        width: int = 8,
        height: int = 8,
    ) -> None:
        self.masks = masks
        self.status = status
        self.width = width
        self.height = height
        self.calls = 0

    def response_for(self, work_item):  # type: ignore[no-untyped-def]
        candidates = []
        for index, mask in enumerate(self.masks):
            validated = validate_mask_png(mask, width=self.width, height=self.height)
            candidates.append(
                SamCandidate(
                    candidate_id=f"candidate-{index + 1}",
                    query_id=work_item.request.queries[0].query_id,
                    score=0.9 - index * 0.1,
                    box=PixelBox(**validated.box.model_dump()),
                    area_pixels=validated.area_pixels,
                    mask_png_base64=base64.b64encode(mask).decode(),
                    mask_sha256=validated.sha256,
                )
            )
        return SamResponse(
            request_id=work_item.request.request_id,
            image_id=work_item.request.image_id,
            results=(
                SamQueryResult(
                    query_id=work_item.request.queries[0].query_id,
                    status=self.status,
                    candidates=tuple(candidates),
                ),
            ),
            provenance=_sam_provenance(),
        )

    def segment(self, work_item, *, timeout_seconds: float):  # type: ignore[no-untyped-def]
        assert 0 < timeout_seconds <= 120
        self.calls += 1
        return self.response_for(work_item)


def _sam_provenance() -> SamProvenance:
    return SamProvenance(
        tf32={
            "requested_allow_tf32": False,
            "cuda_matmul_allow_tf32": False,
            "cudnn_allow_tf32": False,
            "cuda_matmul_fp32_tf32": False,
            "cpu_mkldnn_untouched": True,
        },
        model_revision="3c879f39826c281e95690f02c7821c4de09afae7",
        transformers_version="5.17.0",
        device="cpu",
        dtype="float32",
    )


def _approved(
    request: SupportAssemblyRequest,
    executor: SamExecutor,
    candidate_id: str = "candidate-1",
) -> SupportAssemblyRequest:
    source = assembly_module._source_payload(request)
    regions = tuple(
        item for item in request.reviewed_plan.plan.regions if item.kind.value == "existing"
    )
    work_item = assembly_module._sam_work_item(request, source, regions)
    response = executor.response_for(work_item)
    assert request.evidence is not None
    evidence = replace(
        request.evidence,
        accepted_candidates={
            regions[0].id: CandidateApproval(
                candidate_id=candidate_id,
                sam_response_sha256=assembly_module._sam_response_sha256(response),
            )
        },
    )
    return replace(request, evidence=evidence)


def test_visible_support_builds_exact_capability_and_plan_bound_request() -> None:
    executor = SamExecutor((_mask((1, 1, 5, 6)),))
    request = _approved(_request(editor_seed=987_654_321), executor)
    work = assemble_correction_pipeline_input(
        request,
        sam_executor=executor,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )

    assert work.support_status is SupportStatus.READY and executor.calls == 1
    assert work.edit_request is not None and work.edit_request.native_mask is not None
    assert work.edit_request.plan_sha256 == work.reviewed_plan.provenance.plan_sha256
    assert work.edit_request.source.descriptor.sha256 == SOURCE_SHA
    assert work.edit_request.capabilities == _capabilities()
    assert work.edit_request.seed == 987_654_321
    assert work.edit_request.regions[0].support_kind is RegionSupportKind.VISIBLE
    assert work.edit_request.native_mask.image.data == _mask((1, 1, 5, 6))
    assert work.requirements[0].requirement_id == "q1"
    assert work.preservation_goals[0].preservation_id.startswith("preserve-")
    assert _request_binding_problem(work, work.edit_request) is None


@pytest.mark.parametrize("bounds,ready", [((1, 1, 5, 6), True), ((0, 0, 8, 8), False)])
def test_source_selector_support_keeps_only_grounded_instance(
    bounds: tuple[int, int, int, int], ready: bool
) -> None:
    request = _request()
    assert request.evidence is not None
    replay = request.reviewed_plan
    data = replay.plan.model_dump(mode="json")
    # The enclosing scene can contain the target box. It gives no extra mask authority.
    box = [0.125, 0.125, 0.625, 0.75]
    data["regions"][0].update(
        selection="roi",
        selector_box_xyxy_norm=box,
        source_selector_box_xyxy_norm=box,
    )
    plan = AuditPlan.validate_payload(
        data, context=AuditPlanValidationContext(original_prompt=PROMPT, policy=request.policy)
    )
    digest = canonical_plan_sha256(plan)
    request = replace(
        request,
        reviewed_plan=ReviewedPlanReplay(
            plan=plan, provenance=replay.provenance.model_copy(update={"plan_sha256": digest})
        ),
        evidence=replace(request.evidence, plan_sha256=digest),
    )
    sam = SamExecutor((_mask(bounds),))
    work = assemble_correction_pipeline_input(
        _approved(request, sam),
        sam_executor=sam,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    assert sam.calls == 1
    if ready:
        assert work.support_status is SupportStatus.READY
        assert work.edit_request is not None and work.edit_request.native_mask is not None
        assert work.edit_request.native_mask.image.data == _mask(bounds)
    else:
        assert work.support_status is SupportStatus.NEEDS_REVIEW
        assert work.support_reason_code == "source_selector_mask_scope"
        assert work.edit_request is None


def test_text_scope_is_the_admitted_rendered_rectangle_keyed_by_requirement_id() -> None:
    executor = SamExecutor((_mask((1, 1, 5, 6)),))
    request = _approved(_request(), executor)
    work = assemble_correction_pipeline_input(
        request,
        sam_executor=executor,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        text_plan_sha256="d" * 64,
        host_contact_base_fraction=1.0,
    )
    assert work.support_status is SupportStatus.READY
    assert work._text_regions == {"q1": (1, 1, 5, 6)}
    assert work._text_plan_sha256 == "d" * 64

    pixels = Image.new("L", (8, 8))
    pixels.paste(255, (1, 1, 5, 6))
    pixels.putpixel((3, 3), 0)
    executor = SamExecutor((encode_binary_mask(pixels),))
    work = assemble_correction_pipeline_input(
        _approved(_request(), executor),
        sam_executor=executor,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        text_plan_sha256="d" * 64,
        host_contact_base_fraction=1.0,
    )
    assert work.support_status is SupportStatus.READY
    assert work._text_regions == {}


def test_support_evidence_value_objects_reject_ambiguous_or_mutable_input() -> None:
    with pytest.raises(ValueError, match="approval identity"):
        CandidateApproval("", "a" * 64)
    with pytest.raises(ValueError, match="response hash"):
        CandidateApproval("candidate-1", "not-a-digest")
    with pytest.raises(ValueError, match="identities"):
        ReferenceImageEvidence("", "image-1", b"reference")
    with pytest.raises(ValueError, match="contain bytes"):
        ReferenceImageEvidence("reference-1", "image-1", b"")

    request = _request()
    assert request.evidence is not None
    evidence = request.evidence
    approval = CandidateApproval("candidate-1", "a" * 64)
    reference = ReferenceImageEvidence("reference-1", "image-1", b"reference")

    invalid_updates = (
        {"accepted_candidates": {"": approval}},
        {"reference_images": {"wrong-key": reference}},
        {"protected_evidence_complete": cast(bool, 1)},
        {"reviewed": False},
        {"plan_sha256": "not-a-digest"},
        {"protected_masks": (cast(bytes, "not-bytes"),)},
        {"approved_placement_region_ids": cast(frozenset[str], set())},
    )
    for update in invalid_updates:
        with pytest.raises(ValueError):
            replace(evidence, **update)


@pytest.mark.parametrize("seed", [True, -1, 0x8000_0000_0000_0000])
def test_support_request_rejects_invalid_editor_seed(seed: int) -> None:
    with pytest.raises(ValueError, match="editor seed"):
        replace(_request(), editor_seed=seed)


@pytest.mark.parametrize("timeout", [True, 0.0, float("nan"), float("inf")])
def test_support_request_rejects_invalid_sam_timeout(timeout: float) -> None:
    with pytest.raises(ValueError, match="SAM timeout"):
        replace(_request(), sam_timeout_seconds=timeout)


@pytest.mark.parametrize("timeout", [601.0, 1e9, 1e18])
def test_support_request_has_no_source_ceiling_on_the_sam_timeout(timeout: float) -> None:
    assert replace(_request(), sam_timeout_seconds=timeout).sam_timeout_seconds == timeout


def test_support_request_rejects_invalid_contract_inputs() -> None:
    request = _request()
    with pytest.raises(ValueError, match="identities"):
        replace(request, job_id="")
    with pytest.raises(ValueError, match="source bytes"):
        replace(request, source_bytes=b"")
    with pytest.raises(ValueError, match="reviewed plan"):
        replace(request, reviewed_plan=cast(ReviewedPlanReplay, object()))
    with pytest.raises(ValueError, match="capabilities"):
        replace(request, capabilities=cast(EditorCapabilities, object()))
    with pytest.raises(ValueError, match="policy"):
        replace(request, policy=cast(CorrectionPolicy, object()))
    with pytest.raises(ValueError, match="evidence"):
        replace(request, evidence=cast(SupportAssemblyEvidence, object()))
    with pytest.raises(ValueError, match="pixel bound"):
        replace(request, max_image_pixels=0)
    with pytest.raises(ValueError, match="deadline"):
        replace(request, deadline_monotonic=float("inf"))


def test_host_subregion_intersects_parent_and_excludes_parent_from_union() -> None:
    executor = SamExecutor((_mask((0, 0, 4, 8)),))
    work = assemble_correction_pipeline_input(
        _approved(_request("host"), executor),
        sam_executor=executor,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )

    assert work.edit_request is not None and work.edit_request.native_mask is not None
    support = validate_mask_png(work.edit_request.native_mask.image.data, width=8, height=8)
    assert support.area_pixels == 8
    assert work.edit_request.native_mask.region_ids == ("r-sub",)
    assert [item.support_kind for item in work.edit_request.regions] == [
        RegionSupportKind.VISIBLE,
        RegionSupportKind.HOST_SUBREGION,
    ]


def test_disjoint_host_subregion_requires_review() -> None:
    executor = SamExecutor((_mask((0, 0, 2, 8)),))
    work = assemble_correction_pipeline_input(
        _approved(_request("host"), executor),
        sam_executor=executor,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    assert work.support_status is SupportStatus.NEEDS_REVIEW
    assert work.support_reason_code == "support_empty_host_intersection"
    assert work.edit_request is None


def test_approved_scope_placement_without_registry_authority_is_refused() -> None:
    # R3 (decision 148): approved_scope no longer exempts placement support; only the
    # registry authority of an attested F4 decision can admit a placement region.
    executor = SamExecutor((_mask((0, 0, 8, 8)),))
    request = _request("placement")
    assert request.policy.placement_approval == "approved_scope"
    work = assemble_correction_pipeline_input(
        request,
        sam_executor=executor,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    assert executor.calls == 0 and work.edit_request is None
    assert work.support_status is SupportStatus.UNSUPPORTED
    assert work.support_reason_code == "placement_not_permitted"


def with_operation(
    request: SupportAssemblyRequest,
    operation: str,
    policy: CorrectionPolicy | None = None,
) -> SupportAssemblyRequest:
    """Test-only: the same reviewed plan with another edit operation, rebound by digest."""

    def relabel(payload: dict[str, Any]) -> None:
        payload["edits"][0]["operation"] = operation

    return with_plan(request, relabel, policy)


def with_plan(
    request: SupportAssemblyRequest,
    mutate: Callable[[dict[str, Any]], None],
    policy: CorrectionPolicy | None = None,
    *,
    approved_placement_region_ids: frozenset[str] | None = None,
) -> SupportAssemblyRequest:
    """Test-only: the reviewed plan after ``mutate`` edits its JSON, rebound by digest."""

    active_policy = policy or request.policy
    replay = request.reviewed_plan
    payload = replay.plan.model_dump(mode="json")
    mutate(payload)
    plan = AuditPlan.validate_payload(
        payload,
        context=AuditPlanValidationContext(original_prompt=PROMPT, policy=active_policy),
    )
    digest = canonical_plan_sha256(plan)
    rebound = replay.model_copy(
        update={
            "plan": plan,
            "provenance": replay.provenance.model_copy(update={"plan_sha256": digest}),
        }
    )
    assert request.evidence is not None
    evidence = replace(
        request.evidence,
        plan_sha256=digest,
        policy_sha256=assembly_module.policy_sha256(active_policy),
        approved_placement_region_ids=(
            request.evidence.approved_placement_region_ids
            if approved_placement_region_ids is None
            else approved_placement_region_ids
        ),
    )
    return replace(request, reviewed_plan=rebound, policy=active_policy, evidence=evidence)


@pytest.mark.parametrize("kind", ["visible", "host"])
def test_r3_addition_on_any_region_family_needs_attested_authority(kind: str) -> None:
    # R3 S1 (decision 148): the gate keys on the declared ADD, so an addition grounded
    # on an EXISTING or HOST_SUBREGION region (no placement region at all) is refused
    # before SAM, exactly like an unattested placement footprint.
    executor = SamExecutor((_mask((0, 0, 8, 8)),))
    request = with_operation(_approved(_request(kind), executor), "add")
    assert request.reviewed_plan.plan.edits[0].operation is EditOperationKind.ADD
    assert not any(
        region.kind.value == "placement" for region in request.reviewed_plan.plan.regions
    )
    work = assemble_correction_pipeline_input(
        request,
        sam_executor=executor,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    assert executor.calls == 0 and work.edit_request is None
    assert work.support_status is SupportStatus.UNSUPPORTED
    assert work.support_reason_code == "placement_not_permitted"
    # The same plan without the ADD operation still executes: the refusal is the ADD.
    control = assemble_correction_pipeline_input(
        _approved(_request(kind), executor),
        sam_executor=executor,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    assert control.support_status is SupportStatus.READY


@pytest.mark.parametrize("operation", ["reshape_pose", "relation", "interaction"])
def test_r3_observed_spatial_footprint_keeps_approved_scope(operation: str) -> None:
    # R3 invariant I1: a spatial edit that moves observed content onto a reviewed
    # placement footprint introduces nothing, so it keeps its pre-R3 ``approved_scope``
    # behaviour. The same labels on an unobserved entity are additions (attack table in
    # ``test_r3_content_predicate.py``).
    executor = SamExecutor((_mask((0, 0, 8, 8)),))
    policy = CorrectionPolicy(
        allow_pose_change=True,
        allow_layout_change=True,
        placement_approval="approved_scope",
        preservation_mode="semantic",
    )
    request = with_operation(_request("footprint"), operation, policy)
    assert {entity.visibility.value for entity in request.reviewed_plan.plan.entities} == {
        "visible"
    }
    work = assemble_correction_pipeline_input(
        request,
        sam_executor=executor,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    assert work.support_status is SupportStatus.READY, work.support_reason_code
    assert work.edit_request is not None and executor.calls == 0
    assert work.edit_request.regions[0].support_kind is RegionSupportKind.PLACEMENT
    # Under ``review_required`` the same footprint is not even a valid plan without
    # registry authority, and support assembly would refuse it as well.
    review_policy = CorrectionPolicy(
        allow_pose_change=True,
        allow_layout_change=True,
        placement_approval="review_required",
        preservation_mode="semantic",
    )
    with pytest.raises(ValueError, match="trusted placement approval"):
        with_operation(_request("footprint"), operation, review_policy)
    refused = assemble_correction_pipeline_input(
        replace(request, policy=review_policy),
        sam_executor=executor,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    assert refused.support_status is not SupportStatus.READY and refused.edit_request is None


@pytest.mark.parametrize("kind,expected_area", [("global", 64)])
def test_reviewed_placement_and_global_support_do_not_call_sam(
    kind: str, expected_area: int
) -> None:
    executor = SamExecutor((_mask((0, 0, 8, 8)),))
    work = assemble_correction_pipeline_input(
        _request(kind),
        sam_executor=executor,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )

    assert executor.calls == 0 and work.edit_request is not None
    assert work.edit_request.native_mask is not None
    assert (
        validate_mask_png(work.edit_request.native_mask.image.data, width=8, height=8).area_pixels
        == expected_area
    )


@pytest.mark.parametrize(
    "kind,field",
    [
        ("placement", "approved_placement_region_ids"),
        ("global", "approved_global_region_ids"),
    ],
)
def test_placement_and_global_require_exact_support_evidence(kind: str, field: str) -> None:
    request = _request(kind)
    assert request.evidence is not None
    work = assemble_correction_pipeline_input(
        replace(request, evidence=replace(request.evidence, **{field: frozenset()})),
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    assert work.support_status is SupportStatus.NEEDS_REVIEW
    assert work.edit_request is None


@pytest.mark.parametrize("recommendation", ["unchanged", "review"])
def test_no_op_and_review_routes_never_call_sam_or_build_edit(recommendation: str) -> None:
    executor = SamExecutor((_mask((0, 0, 8, 8)),))
    work = assemble_correction_pipeline_input(
        _request(recommendation=recommendation),
        sam_executor=executor,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )

    assert executor.calls == 0 and work.edit_request is None
    assert work.support_status is (
        SupportStatus.READY if recommendation == "unchanged" else SupportStatus.NEEDS_REVIEW
    )


def test_no_op_does_not_require_source_decode_capability_or_support_evidence() -> None:
    malformed = b"not-an-image"
    base = _request(recommendation="unchanged")
    provenance = base.reviewed_plan.provenance.model_copy(
        update={"source_sha256": hashlib.sha256(malformed).hexdigest()}
    )
    request = replace(
        base,
        source_bytes=malformed,
        reviewed_plan=base.reviewed_plan.model_copy(update={"provenance": provenance}),
        capabilities=None,
        evidence=None,
        expected_sam_provenance=None,
    )
    work = assemble_correction_pipeline_input(
        request, preservation_strategy=NATIVE_ONLY_PRESERVATION, host_contact_base_fraction=1.0
    )
    assert work.support_status is SupportStatus.READY and work.edit_request is None


def test_no_op_still_requires_the_reviewed_source_hash() -> None:
    request = replace(_request(recommendation="unchanged"), source_bytes=b"different-source")
    with pytest.raises(ValueError, match="source bytes"):
        assemble_correction_pipeline_input(
            request, preservation_strategy=NATIVE_ONLY_PRESERVATION, host_contact_base_fraction=1.0
        )


@pytest.mark.parametrize(
    "masks,accepted,status",
    [
        ((), {}, SupportStatus.NEEDS_REVIEW),
        ((_mask((0, 0, 3, 8)), _mask((5, 0, 8, 8))), {}, SupportStatus.NEEDS_REVIEW),
        (
            (_mask((0, 0, 3, 8)), _mask((5, 0, 8, 8))),
            {"r-host": "candidate-2"},
            SupportStatus.READY,
        ),
    ],
)
def test_empty_and_ambiguous_candidates_stop_until_explicit_selection(
    masks: tuple[bytes, ...], accepted: dict[str, str], status: SupportStatus
) -> None:
    executor = SamExecutor(masks, status="not_detected" if not masks else "detected")
    request = _request()
    if accepted:
        request = _approved(request, executor, next(iter(accepted.values())))
    work = assemble_correction_pipeline_input(
        request,
        sam_executor=executor,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    assert work.support_status is status


def test_all_selection_with_multiple_candidates_routes_to_review() -> None:
    executor = SamExecutor((_mask((0, 0, 2, 8)), _mask((6, 0, 8, 8))))
    work = assemble_correction_pipeline_input(
        _request(selection="all"),
        sam_executor=executor,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    assert work.support_status is SupportStatus.NEEDS_REVIEW
    assert work.support_reason_code == "sam_frozen_preview_missing"
    assert executor.calls == 0
    assert work.edit_request is None


def test_all_selection_without_frozen_preview_refuses_even_a_singleton() -> None:
    executor = SamExecutor((_mask((0, 0, 2, 8)),))
    work = assemble_correction_pipeline_input(
        _request(selection="all"),
        sam_executor=executor,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    assert work.edit_request is None
    assert work.support_reason_code == "sam_frozen_preview_missing"
    assert executor.calls == 0


def test_stale_evidence_stops_before_sam() -> None:
    executor = SamExecutor((_mask((0, 0, 8, 8)),))
    request = _request()
    assert request.evidence is not None
    request = replace(request, evidence=replace(request.evidence, plan_sha256="a" * 64))
    work = assemble_correction_pipeline_input(
        request,
        sam_executor=executor,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    assert work.support_reason_code == "support_evidence_stale"
    assert executor.calls == 0


@pytest.mark.parametrize("mutation", ["source_id", "policy"])
def test_substituted_source_identity_or_policy_invalidates_evidence(mutation: str) -> None:
    executor = SamExecutor((_mask((0, 0, 8, 8)),))
    request = _request()
    request = (
        replace(request, source_image_id="different-source")
        if mutation == "source_id"
        else replace(request, policy=request.policy.model_copy(update={"allow_global_edit": True}))
    )
    work = assemble_correction_pipeline_input(
        request,
        sam_executor=executor,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    assert work.support_reason_code == "support_evidence_stale"
    assert executor.calls == 0


class DetectorBoxSamExecutor(SamExecutor):
    """Report SAM 3's post-processed detector box, which differs from the mask bounds."""

    def __init__(self, masks: tuple[bytes, ...], *, mask_sha256: str | None = None) -> None:
        super().__init__(masks)
        self.mask_sha256 = mask_sha256

    def response_for(self, work_item):  # type: ignore[no-untyped-def]
        response = super().response_for(work_item)
        result = response.results[0]
        shifted = tuple(
            candidate.model_copy(
                update={
                    "box": PixelBox(x0=0, y0=0, x1=8, y1=8),
                    "mask_sha256": self.mask_sha256 or candidate.mask_sha256,
                }
            )
            for candidate in result.candidates
        )
        return response.model_copy(
            update={"results": (result.model_copy(update={"candidates": shifted}),)}
        )


def test_detector_box_may_differ_from_mask_bounds_but_mask_digest_may_not() -> None:
    executor = DetectorBoxSamExecutor((_mask((1, 1, 5, 6)),))
    work = assemble_correction_pipeline_input(
        _approved(_request(), executor),
        sam_executor=executor,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    assert work.support_status is SupportStatus.READY
    assert work.edit_request is not None and work.edit_request.native_mask is not None
    assert work.edit_request.native_mask.image.data == _mask((1, 1, 5, 6))

    tampered = DetectorBoxSamExecutor((_mask((1, 1, 5, 6)),), mask_sha256="0" * 64)
    rejected = assemble_correction_pipeline_input(
        _approved(_request(), tampered),
        sam_executor=tampered,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    assert rejected.support_reason_code == "sam_candidate_invalid"
    assert rejected.edit_request is None


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (WorkerStartupTimeoutError("test-owned cold start"), "sam_startup_timed_out"),
        (ServiceDeadlineError("test-owned inference deadline"), "sam_execution_failed"),
        (RuntimeError("test-owned runtime failure"), "sam_execution_failed"),
    ],
)
def test_sam_worker_startup_timeout_has_its_own_support_reason(
    error: Exception, reason: str
) -> None:
    class FailingSamExecutor(SamExecutor):
        def segment(self, work_item, *, timeout_seconds: float):  # type: ignore[no-untyped-def]
            self.calls += 1
            raise error

    executor = FailingSamExecutor((_mask((1, 1, 5, 6)),))
    work = assemble_correction_pipeline_input(
        _approved(_request(), SamExecutor((_mask((1, 1, 5, 6)),))),
        sam_executor=executor,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    assert executor.calls == 1
    assert work.support_status is SupportStatus.NEEDS_REVIEW
    assert work.support_reason_code == reason
    assert work.edit_request is None


def test_sam_provenance_mismatch_and_response_hash_mismatch_fail_closed() -> None:
    executor = SamExecutor((_mask((1, 1, 5, 6)),))
    request = _approved(_request(), executor)
    wrong_provenance = _sam_provenance().model_copy(update={"device": "cuda"})
    mismatch = assemble_correction_pipeline_input(
        replace(request, expected_sam_provenance=wrong_provenance),
        sam_executor=executor,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    assert mismatch.support_reason_code == "sam_provenance_mismatch"

    assert request.evidence is not None
    bad_approval = CandidateApproval(candidate_id="candidate-1", sam_response_sha256="f" * 64)
    wrong_hash = assemble_correction_pipeline_input(
        replace(
            request,
            evidence=replace(
                request.evidence,
                accepted_candidates={"r-host": bad_approval},
            ),
        ),
        sam_executor=executor,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    assert wrong_hash.support_status is SupportStatus.NEEDS_REVIEW
    assert wrong_hash.edit_request is None


@pytest.mark.parametrize("cancelled", [False, True])
def test_deadline_and_cancellation_stop_before_sam(cancelled: bool) -> None:
    executor = SamExecutor((_mask((1, 1, 5, 6)),))
    request = _approved(_request(), executor)
    request = replace(request, deadline_monotonic=5.0 if not cancelled else None)
    work = assemble_correction_pipeline_input(
        request,
        sam_executor=executor,
        cancel_requested=lambda: cancelled,
        monotonic=lambda: 5.0,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    assert work.support_status is SupportStatus.NEEDS_REVIEW
    assert executor.calls == 0


def test_sam_finishing_at_support_deadline_is_refused() -> None:
    """Real assembly, labelled SAM double and fake clock; candidate time is irrelevant."""
    now = [100.0]
    executor = SamExecutor((_mask((1, 1, 5, 6)),))
    request = replace(_approved(_request(), executor), deadline_monotonic=104.0)

    class SlowSam:
        def segment(self, work_item, *, timeout_seconds: float):  # type: ignore[no-untyped-def]
            assert work_item.deadline_monotonic == 104.0
            assert timeout_seconds == 4.0
            response = executor.segment(work_item, timeout_seconds=timeout_seconds)
            now[0] = 104.0
            return response

    work = assemble_correction_pipeline_input(
        request,
        sam_executor=SlowSam(),
        monotonic=lambda: now[0],
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    assert executor.calls == 1
    assert work.support_status is SupportStatus.NEEDS_REVIEW
    assert work.support_reason_code == "support_deadline_expired"
    assert work.edit_request is None


def test_protected_overlap_stops_as_conflict() -> None:
    executor = SamExecutor((_mask((0, 0, 8, 8)),))
    request = _approved(_request(), executor)
    assert request.evidence is not None
    evidence = replace(request.evidence, protected_masks=(_mask((2, 2, 4, 4)),))
    work = assemble_correction_pipeline_input(
        replace(request, evidence=evidence),
        sam_executor=executor,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    assert work.support_status is SupportStatus.CONFLICT
    assert work.support_reason_code == "protected_support_conflict"
    assert work.edit_request is None


def _reference_binding(decision: BindingDecision) -> ReferenceBinding:
    from tests.support.store_transfer import stamp_fixture_binding

    reference = _png((80, 90, 100))
    return stamp_fixture_binding(
        ReferenceBinding(
            binding_id="binding-1",
            requirement_id="q1",
            reference_asset_id="ref1",
            reference_version_id="ref-version-1",
            reference_sha256=hashlib.sha256(reference).hexdigest(),
            reference_role=ReferenceRole.IDENTITY_REFERENCE,
            binding_strength=BindingStrength.SHOULD_GUIDE,
            decision=decision,
            reason_codes=("accepted",),
            matched_facts=("target identity",),
            conflicting_facts=(),
            unknown_facts=(),
            allowed_transfers=frozenset({"identity geometry"})
            if decision is BindingDecision.ACCEPTED
            else frozenset(),
            prohibited_transfers=frozenset({"background"}),
            retrieval_scores={},
        )
    )


@pytest.mark.parametrize(
    "decision,expected",
    [
        (BindingDecision.REJECTED, SupportStatus.UNSUPPORTED),
        (BindingDecision.NEEDS_REVIEW, SupportStatus.NEEDS_REVIEW),
    ],
)
def test_reference_rights_gate_stops_before_sam(
    decision: BindingDecision, expected: SupportStatus
) -> None:
    reference = _png((80, 90, 100))
    evidence = SupportAssemblyEvidence(
        evidence_id="placeholder",
        plan_sha256="a" * 64,
        source_image_id="source-1",
        source_sha256=SOURCE_SHA,
        config_sha256=CONFIG_SHA,
        policy_sha256="b" * 64,
        reviewed_by="reviewer-1",
        reviewed=True,
        frozen=True,
        protected_evidence_complete=True,
        reference_bindings=(_reference_binding(decision),),
        reference_images={"ref1": ReferenceImageEvidence("ref1", "reference-image-1", reference)},
    )
    executor = SamExecutor((_mask((0, 0, 8, 8)),))
    request = _request(
        reference=True,
        capabilities=_capabilities(references=ReferenceSupport.MULTIPLE),
    )
    assert request.evidence is not None
    request = replace(
        request,
        evidence=replace(
            request.evidence,
            reference_bindings=evidence.reference_bindings,
            reference_images=evidence.reference_images,
        ),
    )
    work = assemble_correction_pipeline_input(
        request,
        sam_executor=executor,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    assert work.support_status is expected and executor.calls == 0


@pytest.mark.parametrize(
    ("role", "strength"),
    [
        (ReferenceRole.CONTEXT_REFERENCE, BindingStrength.CONTEXT_ONLY),
        (ReferenceRole.NEGATIVE_EXAMPLE, BindingStrength.MUST_NOT_MATCH),
        (ReferenceRole.VERIFICATION_ONLY, BindingStrength.VERIFY_ONLY),
    ],
)
def test_non_editor_reference_role_stops_before_sam(
    role: ReferenceRole, strength: BindingStrength
) -> None:
    reference = _png((80, 90, 100))
    executor = SamExecutor((_mask((0, 0, 8, 8)),))
    request = _request(
        reference=True,
        capabilities=_capabilities(references=ReferenceSupport.MULTIPLE),
    )
    assert request.evidence is not None
    binding = _reference_binding(BindingDecision.ACCEPTED).model_copy(
        update={"reference_role": role, "binding_strength": strength}
    )
    request = replace(
        request,
        evidence=replace(
            request.evidence,
            reference_bindings=(binding,),
            reference_images={
                "ref1": ReferenceImageEvidence("ref1", "reference-image-1", reference)
            },
        ),
    )

    work = assemble_correction_pipeline_input(
        request,
        sam_executor=executor,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )

    assert work.support_status is SupportStatus.UNSUPPORTED
    assert work.support_reason_code == "reference_role_unsupported"
    assert executor.calls == 0


def test_accepted_reference_bytes_and_visual_guide_are_bound() -> None:
    reference = _png((80, 90, 100))
    capabilities = _capabilities(MaskTransport.VISUAL_HINT, ReferenceSupport.MULTIPLE)
    executor = SamExecutor((_mask((1, 1, 7, 7)),))
    request = _request(reference=True, capabilities=capabilities)
    assert request.evidence is not None
    request = replace(
        request,
        evidence=replace(
            request.evidence,
            reference_bindings=(_reference_binding(BindingDecision.ACCEPTED),),
            reference_images={
                "ref1": ReferenceImageEvidence("ref1", "reference-image-1", reference)
            },
        ),
    )
    request = _approved(request, executor)
    work = assemble_correction_pipeline_input(
        request,
        sam_executor=executor,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )

    assert work.edit_request is not None and work.edit_request.region_guide is not None
    assert work.edit_request.native_mask is None
    bound = work.edit_request.references[0]
    assert bound.image.data == reference
    assert bound.reference_id == "ref1"
    assert bound.edit_ids == ("ed1",)
    assert bound.allowed_transfers == ("identity geometry",)
    assert "all properties not explicitly allowed" in bound.do_not_transfer


def test_the_request_reference_budget_refuses_a_plan_above_it_and_never_trims() -> None:
    # CorrectionPolicy.max_reference_images (from generation_pipeline.correction for a
    # generate-then-correct job) narrows the route's 4: one reference over it is refused.
    capabilities = _capabilities(MaskTransport.VISUAL_HINT, ReferenceSupport.MULTIPLE)
    request = _request(reference=True, capabilities=capabilities)
    assert request.evidence is not None
    request = replace(
        request,
        evidence=replace(
            request.evidence,
            reference_bindings=(_reference_binding(BindingDecision.ACCEPTED),),
            reference_images={
                "ref1": ReferenceImageEvidence("ref1", "reference-image-1", _png((80, 90, 100)))
            },
        ),
    )
    for budget, status in ((0, SupportStatus.UNSUPPORTED), (1, SupportStatus.READY)):
        executor = SamExecutor((_mask((1, 1, 7, 7)),))
        policy = request.policy.model_copy(update={"max_reference_images": budget})
        # The evidence binds the policy digest: rebind it, the reviewed plan stays the same.
        assert request.evidence is not None
        evidence = replace(request.evidence, policy_sha256=assembly_module.policy_sha256(policy))
        rebound = replace(request, policy=policy, evidence=evidence)
        work = assemble_correction_pipeline_input(
            _approved(rebound, executor),
            sam_executor=executor,
            preservation_strategy=NATIVE_ONLY_PRESERVATION,
            host_contact_base_fraction=1.0,
        )
        assert work.support_status is status, work.support_reason_code
        if budget == 0:
            assert work.support_reason_code == "reference_limit_exceeded"
            assert work.edit_request is None
        else:
            assert work.edit_request is not None and len(work.edit_request.references) == 1


def test_fixed_output_canvas_keeps_source_sized_visual_support() -> None:
    capabilities = _capabilities(MaskTransport.VISUAL_HINT).model_copy(
        update={"canvas_modes": frozenset({CanvasMode.FIXED_SIZE})}
    )
    executor = SamExecutor((_mask((1, 1, 7, 7)),))
    work = assemble_correction_pipeline_input(
        _approved(_request(capabilities=capabilities), executor),
        sam_executor=executor,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )

    assert work.edit_request is not None and work.edit_request.region_guide is not None
    assert work.edit_request.canvas.mode is CanvasMode.FIXED_SIZE
    assert work.edit_request.region_guide.image.descriptor.size.width == 8
    assert work.edit_request.region_guide.image.descriptor.size.height == 8


def test_instruction_only_capability_keeps_reviewed_regions_without_sending_a_guide() -> None:
    instruction_only = _capabilities(MaskTransport.NONE)
    executor = SamExecutor((_mask((0, 0, 8, 8)),))
    work = assemble_correction_pipeline_input(
        _approved(_request(capabilities=instruction_only), executor),
        sam_executor=executor,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    assert work.support_status is SupportStatus.READY
    assert work.edit_request is not None
    assert work.edit_request.selected_mask_transport is MaskTransport.NONE
    assert work.edit_request.region_guide is None
    assert work.edit_request.native_mask is None


def test_source_hash_mismatch_is_rejected_before_sam() -> None:
    executor = SamExecutor((_mask((0, 0, 8, 8)),))
    request = replace(_approved(_request(), executor), source_bytes=_png((1, 1, 1)))
    with pytest.raises(ValueError, match="source bytes"):
        assemble_correction_pipeline_input(
            request,
            sam_executor=executor,
            preservation_strategy=NATIVE_ONLY_PRESERVATION,
            host_contact_base_fraction=1.0,
        )
    assert executor.calls == 0


def test_composer_runs_assembly_editor_and_both_gates_with_exact_route() -> None:
    sam = SamExecutor((_mask((1, 1, 5, 6)),))
    assembly_request = _approved(_request(), sam)
    calls: list[str] = []

    def editor(request):  # type: ignore[no-untyped-def]
        calls.append("editor")
        with Image.open(io.BytesIO(request.source.data)) as opened:
            candidate_image = opened.convert("RGB")
        candidate_image.putpixel((2, 2), (90, 100, 110))
        output = io.BytesIO()
        candidate_image.save(output, format="PNG")
        candidate_bytes = output.getvalue()
        candidate_sha = hashlib.sha256(candidate_bytes).hexdigest()
        candidate = ImagePayload(
            descriptor=ImageDescriptor(
                image_id="candidate-1",
                role=ImageRole.CANDIDATE,
                sha256=candidate_sha,
                media_type=ImageMediaType.PNG,
                size={"width": 8, "height": 8},
                byte_count=len(candidate_bytes),
            ),
            data=candidate_bytes,
        )
        return EditorResult(
            request_id=request.request_id,
            capability_id=request.capabilities.capability_id,
            status=EditorResultStatus.COMPLETED,
            candidate=candidate,
            provenance=RawCandidateProvenance(
                provenance_id="candidate-provenance-1",
                request_id=request.request_id,
                capability_id=request.capabilities.capability_id,
                raw_candidate_image_id=candidate.descriptor.image_id,
                raw_candidate_sha256=candidate_sha,
                raw_candidate_byte_count=len(candidate_bytes),
                raw_candidate_retained=True,
            ),
        )

    def visual(request, result, technical):  # type: ignore[no-untyped-def]
        calls.append("visual")
        assert technical.outcome.value == "passed"
        context = VerificationValidationContext(
            requirements=tuple(
                {
                    "requirement_id": item.requirement_id,
                    "mandatory": item.mandatory,
                    "applicable": item.applicable,
                }
                for item in binding.work.requirements
            ),
            preservation_goals=tuple(
                {
                    "preservation_id": item.preservation_id,
                    "mandatory": item.mandatory,
                }
                for item in binding.work.preservation_goals
            ),
        )
        payload = VerificationPayload.validate_payload(
            {
                "schema_version": "0.5",
                "stage": "verify",
                "checks": [
                    {
                        "requirement_id": item.requirement_id,
                        "status": "satisfied",
                        "evidence": "The requested repair is visible.",
                    }
                    for item in binding.work.requirements
                ],
                "preservation_checks": [
                    {
                        "preservation_id": item.preservation_id,
                        "status": "passed",
                        "evidence": "The reviewed preservation goal remains satisfied.",
                    }
                    for item in binding.work.preservation_goals
                ],
                "new_issues": [],
                "uncertainties": [],
                "recommendation": "accept",
            },
            context=context,
        )
        assert result.candidate is not None
        return VerificationReport(
            payload=payload,
            provenance=VerificationProvenance(
                independence_scope="model",
                verifier_provider_id="gemini",
                verifier_model_id="verifier-model",
                planner_provider_id="qwen-requirement-planner",
                planner_model_id="qwen3.5-2b",
                evidence_source="live_service",
                prompt_revision="V06",
                prompt_sha256=assembly_request.reviewed_plan.provenance.prompt_sha256,
                source_sha256=request.source.descriptor.sha256,
                candidate_sha256=result.candidate.descriptor.sha256,
            ),
        )

    capability = _capabilities()
    route = CorrectionEditorRoute(
        verify_with_diagnostic_support=False,
        capabilities=capability,
        editor=adapt_contract_editor(editor),
        technical_profile=TechnicalVerificationProfile(
            preservation_metric=None,
            fixed_canvas_width=None,
            fixed_canvas_height=None,
            max_outside_support_change_ratio=0.0,
            max_protected_change_ratio=0.0,
            pixel_change_threshold=0,
            outside_support_mode="gate",
            max_candidate_bytes=1024 * 1024,
            max_image_pixels=64,
            preservation=NATIVE_ONLY_PRESERVATION,
        ),
        visual_verifier=visual,
        cancel_and_cleanup=lambda: calls.append("cleanup"),
    )
    binding = ReviewedCorrectionComposer(
        route_resolver=lambda requested: route if requested == capability else None,
        sam_executor=sam,
        host_contact_base_fraction=None,
    ).compose("execution-1", assembly_request)

    result = binding.runner(binding.work)

    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS
    assert result.terminal_stage is PipelineStage.RESULT_GATE
    assert calls == ["editor", "visual"]
    assert result.technical_report is not None
    assert result.visual_report is not None


def test_composer_missing_route_stops_before_any_editor_call() -> None:
    sam = SamExecutor((_mask((1, 1, 5, 6)),))
    binding = ReviewedCorrectionComposer(
        route_resolver=lambda _capabilities: None,
        sam_executor=sam,
        host_contact_base_fraction=None,
    ).compose("execution-no-route", _approved(_request(), sam))

    result = binding.runner(binding.work)

    assert result.status is PipelineStatus.UNSUPPORTED
    assert result.reason_codes == ("editor_route_unavailable",)
    assert binding.work.edit_request is None


def test_external_sam_adapter_applies_the_assembly_remaining_timeout() -> None:
    seen: list[float] = []

    def segment(work_item):  # type: ignore[no-untyped-def]
        seen.append(work_item.request.timeout_seconds)
        return SamExecutor((_mask((1, 1, 5, 6)),)).response_for(work_item)

    request = _request()
    source = assembly_module._source_payload(request)
    existing = tuple(request.reviewed_plan.plan.regions)
    work_item = assembly_module._sam_work_item(request, source, existing)

    adapt_external_sam_executor(segment).segment(work_item, timeout_seconds=2.5)

    assert seen == [2.5]


@pytest.mark.parametrize(
    ("scope", "expected_status", "expected_reason"),
    [
        ("all", SupportStatus.UNSUPPORTED, "placement_support_dilation_forbidden"),
        ("remove_only", SupportStatus.READY, None),
    ],
)
def test_placement_support_dilation_scope_admits_remove_only_and_refuses_all(
    scope: str,
    expected_status: SupportStatus,
    expected_reason: str | None,
) -> None:
    import hashlib
    from dataclasses import replace
    from datetime import UTC, datetime, timedelta

    from image_correction.audit_plan import (
        AuditPlan,
        AuditPlanValidationContext,
    )
    from image_correction.deterministic_composite import (
        CandidateColorMetadata,
        PreservationStrategy,
        PreservationStrategyName,
    )
    from image_correction.editor_contracts import MaskTransport as _MaskTransport
    from image_correction.evaluation_replay import (
        PlannerEvidenceSource,
        ReviewedPlanProvenance,
        ReviewedPlanReplay,
        canonical_plan_sha256,
    )
    from image_correction.placement_authority import (
        _PLACEMENT_RESOLUTION_KEY,
        RegistryResolvedPlacement,
    )
    from image_correction.support_assembly import (
        CorrectionPolicy,
        policy_sha256,
    )

    policy = CorrectionPolicy(
        allow_layout_change=False,
        allow_pose_change=False,
        allow_global_edit=False,
        preservation_mode="semantic",
        placement_approval="review_required",
        max_extra_vlm_calls=1,
    )
    plan_payload = {
        "schema_version": "0.5",
        "stage": "audit_plan",
        "requirements": [
            {
                "id": "q1",
                "kind": "entity",
                "text": "Add a small red cup on the table.",
                "source": {
                    "kind": "user_prompt",
                    "ref": "original_prompt",
                    "span": "a red cup",
                },
                "depends_on": [],
                "status": "violated",
                "evidence": "The cup is missing from the table.",
                "observation_type": "not_observed",
            }
        ],
        "entities": [
            {
                "id": "e1",
                "description": "The red cup.",
                "visibility": "not_observed",
                "box_xyxy_norm": None,
            }
        ],
        "knowledge_decisions": [],
        "regions": [
            {
                "id": "r1",
                "kind": "placement",
                "target_entity_ids": ["e1"],
                "sam_text": None,
                "selection": None,
                "selector_box_xyxy_norm": None,
                "parent_region_id": None,
                "box_xyxy_norm": [0.25, 0.25, 0.75, 0.75],
                "purpose": "Add the red cup on the free table area.",
            }
        ],
        "edits": [
            {
                "id": "ed1",
                "requirement_ids": ["q1"],
                "operation": "add",
                "target_entity_ids": ["e1"],
                "region_ids": ["r1"],
                "reference_ids": [],
                "change_instruction": "Add the red cup onto the approved footprint.",
                "preserve_content": ["The table and background."],
            }
        ],
        "retrieval_requests": [],
        "recommendation": "edit",
        "open_questions": [],
        "coverage_notes": "Placement add edit.",
    }
    seed_plan = AuditPlan.validate_payload(
        plan_payload,
        context=AuditPlanValidationContext(
            original_prompt="a table with a red cup",
            policy=policy.model_copy(update={"placement_approval": "approved_scope"}),
        ),
    )
    digest = canonical_plan_sha256(seed_plan)
    base_req = _request()
    caps = _capabilities(_MaskTransport.NATIVE_MASK)
    now = datetime.now(UTC)
    authority = RegistryResolvedPlacement(
        job_id=base_req.job_id,
        actor_id="reviewer-1",
        proposal_id="proposal-1",
        proposal_sha256="b" * 64,
        config_sha256=base_req.evidence.config_sha256,
        policy_sha256=policy_sha256(policy),
        plan_sha256=digest,
        edit_ids=frozenset({"ed1"}),
        region_ids=frozenset({"r1"}),
        deadline_at=now + timedelta(minutes=5),
        evaluated_at=now,
        service_id="correction",
        capability_id=caps.capability_id,
        editor_seed=base_req.editor_seed,
        _key=_PLACEMENT_RESOLUTION_KEY,
    )
    validated = AuditPlan.validate_payload(
        plan_payload,
        context=AuditPlanValidationContext(
            original_prompt="a table with a red cup",
            policy=policy,
        ),
        placement_authority=authority,
    )
    source_sha = hashlib.sha256(base_req.source_bytes).hexdigest()
    replay = ReviewedPlanReplay(
        plan=validated,
        provenance=ReviewedPlanProvenance(
            replay_id="replay-placement-1",
            plan_id="plan-placement-1",
            evidence_source=PlannerEvidenceSource.QWEN_LIVE,
            planner_provider_id="qwen",
            planner_model_id="qwen3.5-2b",
            prompt_revision="V06",
            prompt_sha256="a" * 64,
            source_sha256=source_sha,
            config_sha256=base_req.evidence.config_sha256,
            plan_sha256=digest,
            reviewed=True,
            frozen=True,
            reviewed_by="reviewer-1",
        ),
    )
    request = replace(
        base_req,
        reviewed_plan=replay,
        capabilities=caps,
        policy=policy,
        evidence=replace(
            base_req.evidence,
            plan_sha256=digest,
            policy_sha256=policy_sha256(policy),
            approved_placement_region_ids=frozenset({"r1"}),
        ),
    )
    sam = SamExecutor(())
    strategy = PreservationStrategy(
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
        mask_dilation_scope=scope,  # type: ignore[arg-type]
    )
    work = assemble_correction_pipeline_input(
        replace(request),
        sam_executor=sam,
        preservation_strategy=strategy,
        placement_authority=authority,
        host_contact_base_fraction=1.0,
    )
    assert work.support_status is expected_status
    assert work.support_reason_code == expected_reason
    assert sam.calls == 0


@pytest.mark.parametrize(
    ("scope", "expected_status", "expected_reason"),
    [
        ("all", SupportStatus.UNSUPPORTED, "object_fit_dilation_forbidden"),
        ("remove_only", SupportStatus.READY, None),
    ],
)
def test_object_fit_dilation_scope_admits_remove_only_and_refuses_all(
    scope: str,
    expected_status: SupportStatus,
    expected_reason: str | None,
) -> None:
    from dataclasses import replace

    from image_correction.config import ObjectFitSettings
    from image_correction.deterministic_composite import (
        CandidateColorMetadata,
        PreservationStrategy,
        PreservationStrategyName,
    )

    sam = SamExecutor((_mask((3, 3, 5, 5)),))
    request = _approved(with_operation(_request(), "replace"), sam)
    request = replace(
        request,
        object_fit_settings=ObjectFitSettings(
            enabled=True, factor=2.0, per_side_cap_px=2, keep_aspect=True
        ),
    )
    strategy = PreservationStrategy(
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
        mask_dilation_scope=scope,  # type: ignore[arg-type]
    )
    work = assemble_correction_pipeline_input(
        request, sam_executor=sam, preservation_strategy=strategy, host_contact_base_fraction=1.0
    )
    assert work.support_status is expected_status
    assert work.support_reason_code == expected_reason
    if expected_status is SupportStatus.READY:
        assert work.edit_request is not None and work.edit_request.native_mask is not None
        assert work.edit_request.native_mask.image.data == _mask((2, 2, 6, 6))


def _make_candidate_result(
    request: Any,
    candidate_image: Image.Image,
    *,
    image_id: str = "candidate-1",
) -> EditorResult:
    output = io.BytesIO()
    candidate_image.save(output, format="PNG")
    candidate_bytes = output.getvalue()
    candidate_sha = hashlib.sha256(candidate_bytes).hexdigest()
    candidate = ImagePayload(
        descriptor=ImageDescriptor(
            image_id=image_id,
            role=ImageRole.CANDIDATE,
            sha256=candidate_sha,
            media_type=ImageMediaType.PNG,
            size={
                "width": candidate_image.width,
                "height": candidate_image.height,
            },
            byte_count=len(candidate_bytes),
        ),
        data=candidate_bytes,
    )
    return EditorResult(
        request_id=request.request_id,
        capability_id=request.capabilities.capability_id,
        status=EditorResultStatus.COMPLETED,
        candidate=candidate,
        provenance=RawCandidateProvenance(
            provenance_id="candidate-provenance-1",
            request_id=request.request_id,
            capability_id=request.capabilities.capability_id,
            raw_candidate_image_id=candidate.descriptor.image_id,
            raw_candidate_sha256=candidate_sha,
            raw_candidate_byte_count=len(candidate_bytes),
            raw_candidate_retained=True,
        ),
    )


def _passing_visual_report(
    binding: Any,
    assembly_request: SupportAssemblyRequest,
    request: Any,
    result: EditorResult,
    *,
    final_candidate: ImagePayload | None = None,
) -> VerificationReport:
    context = VerificationValidationContext(
        requirements=tuple(
            {
                "requirement_id": item.requirement_id,
                "mandatory": item.mandatory,
                "applicable": item.applicable,
            }
            for item in binding.work.requirements
        ),
        preservation_goals=tuple(
            {
                "preservation_id": item.preservation_id,
                "mandatory": item.mandatory,
            }
            for item in binding.work.preservation_goals
        ),
    )
    payload = VerificationPayload.validate_payload(
        {
            "schema_version": "0.5",
            "stage": "verify",
            "checks": [
                {
                    "requirement_id": item.requirement_id,
                    "status": "satisfied",
                    "evidence": "The requested repair is visible.",
                }
                for item in binding.work.requirements
            ],
            "preservation_checks": [
                {
                    "preservation_id": item.preservation_id,
                    "status": "passed",
                    "evidence": "The reviewed preservation goal remains satisfied.",
                }
                for item in binding.work.preservation_goals
            ],
            "new_issues": [],
            "uncertainties": [],
            "recommendation": "accept",
        },
        context=context,
    )
    candidate = final_candidate if final_candidate is not None else result.candidate
    assert candidate is not None
    return VerificationReport(
        payload=payload,
        provenance=VerificationProvenance(
            independence_scope="model",
            verifier_provider_id="gemini",
            verifier_model_id="verifier-model",
            planner_provider_id="qwen-requirement-planner",
            planner_model_id="qwen3.5-2b",
            evidence_source="live_service",
            prompt_revision="V06",
            prompt_sha256=assembly_request.reviewed_plan.provenance.prompt_sha256,
            source_sha256=request.source.descriptor.sha256,
            candidate_sha256=candidate.descriptor.sha256,
        ),
    )


@pytest.mark.parametrize("mode", ["violate", "clean", "unprotected"])
def test_composer_populates_protected_mask_for_technical_verification(mode: str) -> None:
    """R-261 C1: protected_masks populate TechnicalVerificationProfile.protected_mask_png."""
    from image_correction.technical_verifier import TechnicalCheckId, TechnicalCheckStatus

    sam = SamExecutor((_mask((4, 4, 7, 7)),))
    base_request = _approved(_request(), sam)
    assert base_request.evidence is not None
    protected_masks = () if mode == "unprotected" else (_mask((0, 0, 2, 2)),)
    assembly_request = replace(
        base_request,
        evidence=replace(base_request.evidence, protected_masks=protected_masks),
    )

    def editor(request: Any) -> EditorResult:
        with Image.open(io.BytesIO(request.source.data)) as opened:
            candidate_image = opened.convert("RGB")
        candidate_image.putpixel((5, 5), (90, 100, 110))
        if mode == "violate":
            candidate_image.putpixel((1, 1), (220, 40, 40))
        return _make_candidate_result(request, candidate_image)

    capability = _capabilities()
    route = CorrectionEditorRoute(
        verify_with_diagnostic_support=False,
        capabilities=capability,
        editor=adapt_contract_editor(editor),
        technical_profile=TechnicalVerificationProfile(
            preservation_metric=None,
            fixed_canvas_width=None,
            fixed_canvas_height=None,
            max_outside_support_change_ratio=0.0,
            max_protected_change_ratio=0.0,
            pixel_change_threshold=0,
            outside_support_mode="report",
            max_candidate_bytes=1024 * 1024,
            max_image_pixels=64,
            preservation=NATIVE_ONLY_PRESERVATION,
        ),
        visual_verifier=lambda request, result, _tech, **kwargs: _passing_visual_report(
            binding,
            assembly_request,
            request,
            result,
            final_candidate=kwargs.get("final_candidate"),
        ),
        cancel_and_cleanup=lambda: None,
    )
    binding = ReviewedCorrectionComposer(
        route_resolver=lambda requested: route if requested == capability else None,
        sam_executor=sam,
        host_contact_base_fraction=None,
    ).compose("execution-protected", assembly_request)

    result = binding.runner(binding.work)
    assert result.technical_report is not None
    by_id = {item.check_id: item.status for item in result.technical_report.checks}
    if mode == "violate":
        assert by_id[TechnicalCheckId.PROTECTED_REGION_CHANGES] is TechnicalCheckStatus.FAILED
        assert result.technical_report.pixel_metrics is not None
        assert result.technical_report.pixel_metrics.protected_changed_pixels == 1
        assert result.status is PipelineStatus.NOT_COMPLETED
    elif mode == "clean":
        assert by_id[TechnicalCheckId.PROTECTED_REGION_CHANGES] is TechnicalCheckStatus.PASSED
        assert result.technical_report.pixel_metrics is not None
        assert result.technical_report.pixel_metrics.protected_changed_pixels == 0
        assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS
    else:
        assert (
            by_id[TechnicalCheckId.PROTECTED_REGION_CHANGES] is TechnicalCheckStatus.NOT_APPLICABLE
        )
        assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS


@pytest.mark.parametrize("max_resolution", [None, 8])
def test_composer_dilated_composite_clips_protected_masks_with_optional_downscale(
    max_resolution: int | None,
) -> None:
    """R-261 C1: dilated composite clips protected_masks even if raw touches protected pixels."""
    from image_correction.correction_pipeline import _support_identity_sha256
    from image_correction.deterministic_composite import (
        CandidateColorMetadata,
        PreservationStrategy,
        PreservationStrategyName,
    )
    from image_correction.technical_verifier import TechnicalCheckId, TechnicalCheckStatus

    side = 16 if max_resolution is not None else 8
    src_img = Image.new("RGB", (side, side), (10, 20, 30))
    buf = io.BytesIO()
    src_img.save(buf, format="PNG")
    src_bytes = buf.getvalue()
    src_sha = hashlib.sha256(src_bytes).hexdigest()

    def sized_mask(box: tuple[int, int, int, int]) -> bytes:
        mask_img = Image.new("L", (side, side), 0)
        mask_img.paste(255, box)
        return encode_binary_mask(mask_img)

    support_box = (6, 6, 12, 12) if side == 16 else (3, 3, 6, 6)
    prot_box = (2, 6, 6, 12) if side == 16 else (1, 3, 3, 6)
    prot_mask = sized_mask(prot_box)

    sam = SamExecutor((sized_mask(support_box),))

    # Override SamExecutor.response_for width/height check for 16x16 case cleanly.
    def segment_sized(work_item: Any, *, timeout_seconds: float) -> SamResponse:
        assert 0 < timeout_seconds <= 120
        sam.calls += 1
        validated = validate_mask_png(sized_mask(support_box), width=side, height=side)
        return SamResponse(
            request_id=work_item.request.request_id,
            image_id=work_item.request.image_id,
            results=(
                SamQueryResult(
                    query_id=work_item.request.queries[0].query_id,
                    status="detected",
                    candidates=(
                        SamCandidate(
                            candidate_id="candidate-1",
                            query_id=work_item.request.queries[0].query_id,
                            score=0.9,
                            box=PixelBox(**validated.box.model_dump()),
                            area_pixels=validated.area_pixels,
                            mask_png_base64=base64.b64encode(sized_mask(support_box)).decode(),
                            mask_sha256=validated.sha256,
                        ),
                    ),
                ),
            ),
            provenance=_sam_provenance(),
        )

    sam.segment = segment_sized  # type: ignore[method-assign]
    base_req = _request()
    replay = ReviewedPlanReplay(
        plan=base_req.reviewed_plan.plan,
        provenance=base_req.reviewed_plan.provenance.model_copy(update={"source_sha256": src_sha}),
    )
    work_item_init = assembly_module._sam_work_item(
        replace(
            base_req, source_bytes=src_bytes, reviewed_plan=replay, max_image_pixels=side * side
        ),
        assembly_module._source_payload(
            replace(
                base_req, source_bytes=src_bytes, reviewed_plan=replay, max_image_pixels=side * side
            )
        ),
        tuple(item for item in replay.plan.regions if item.kind.value == "existing"),
    )
    resp = segment_sized(work_item_init, timeout_seconds=10.0)
    sam.calls = 0
    assert base_req.evidence is not None
    unprotected_req = replace(
        base_req,
        source_bytes=src_bytes,
        reviewed_plan=replay,
        max_image_pixels=side * side,
        evidence=replace(
            base_req.evidence,
            source_sha256=src_sha,
            accepted_candidates={
                replay.plan.regions[0].id: CandidateApproval(
                    candidate_id="candidate-1",
                    sam_response_sha256=assembly_module._sam_response_sha256(resp),
                )
            },
            protected_masks=(),
        ),
    )
    protected_req = replace(
        unprotected_req,
        evidence=replace(unprotected_req.evidence, protected_masks=(prot_mask,)),
    )

    strategy = PreservationStrategy(
        name=PreservationStrategyName.DETERMINISTIC_COMPOSITE,
        inner_feather_px=0,
        png_compress_level=6,
        max_final_bytes=1024 * 1024,
        max_image_pixels=side * side,
        max_feather_pixel_passes=1 << 30,
        candidate_color_metadata=CandidateColorMetadata.UNDECLARED,
        restore_resample="bicubic",
        source_resample="bicubic",
        mask_dilation_px=2,
        max_resolution=max_resolution,
        mask_dilation_scope="all",
    )

    def editor(request: Any) -> EditorResult:
        size = request.source.descriptor.size
        # Paint every pixel on the sent canvas to test composite clipping vs protected pixels.
        return _make_candidate_result(
            request, Image.new("RGB", (size.width, size.height), (220, 40, 40))
        )

    capability = _capabilities()
    route = CorrectionEditorRoute(
        verify_with_diagnostic_support=False,
        capabilities=capability,
        editor=adapt_contract_editor(editor),
        technical_profile=TechnicalVerificationProfile(
            preservation_metric=None,
            fixed_canvas_width=None,
            fixed_canvas_height=None,
            max_outside_support_change_ratio=0.0,
            max_protected_change_ratio=0.0,
            pixel_change_threshold=0,
            outside_support_mode="report",
            max_candidate_bytes=1024 * 1024,
            max_image_pixels=side * side,
            preservation=strategy,
        ),
        visual_verifier=lambda request, result, _tech, **kwargs: _passing_visual_report(
            binding, protected_req, request, result, final_candidate=kwargs.get("final_candidate")
        ),
        cancel_and_cleanup=lambda: None,
    )
    composer = ReviewedCorrectionComposer(
        route_resolver=lambda requested: route if requested == capability else None,
        sam_executor=sam,
        host_contact_base_fraction=None,
    )
    unprotected_binding = composer.compose("exec-unprot", unprotected_req)
    binding = composer.compose("exec-prot", protected_req)
    assert unprotected_binding.work.protected_mask_png is None
    assert binding.work.protected_mask_png == prot_mask
    assert _support_identity_sha256(binding.work) != _support_identity_sha256(
        unprotected_binding.work
    )

    result = binding.runner(binding.work)
    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS
    assert result.composite is not None
    # Raw candidate violation inside protected mask was recorded prior to deterministic composite.
    raw_checks = {
        item.check_id: item.status for item in result.composite.raw_technical_report.checks
    }
    assert raw_checks[TechnicalCheckId.PROTECTED_REGION_CHANGES] is TechnicalCheckStatus.FAILED
    # Composite support mask stays disjoint from prot_mask and changes 0 protected pixels.
    assert not assembly_module.masks_overlap(
        result.composite.support_mask_png, prot_mask, width=side, height=side
    )
    assert result.technical_report is not None
    final_checks = {item.check_id: item.status for item in result.technical_report.checks}
    assert final_checks[TechnicalCheckId.PROTECTED_REGION_CHANGES] is TechnicalCheckStatus.PASSED
    assert result.technical_report.pixel_metrics is not None
    assert result.technical_report.pixel_metrics.protected_changed_pixels == 0


def _run_hosted_placement_contact_check(
    *,
    host_box_px: tuple[int, int, int, int],
    placement_box_px: tuple[int, int, int, int],
    host_relation: str | None,
    min_host_contact_fraction: float,
    host_contact_base_fraction: float,
) -> Any:
    """Assemble support on a 1000x1000 canvas for a hosted ADD placement plan."""
    from datetime import UTC, datetime, timedelta

    from image_correction.deterministic_composite import (
        CandidateColorMetadata,
        PreservationStrategy,
        PreservationStrategyName,
    )
    from image_correction.placement_authority import (
        _PLACEMENT_RESOLUTION_KEY,
        RegistryResolvedPlacement,
    )

    side = 1000
    src_img = Image.new("RGB", (side, side), (10, 20, 30))
    buf = io.BytesIO()
    src_img.save(buf, format="PNG")
    src_bytes = buf.getvalue()
    src_sha = hashlib.sha256(src_bytes).hexdigest()

    host_mask_img = Image.new("L", (side, side), 0)
    host_mask_img.paste(255, host_box_px)
    host_mask_png = encode_binary_mask(host_mask_img)

    def _norm(box: tuple[int, int, int, int]) -> list[float]:
        return [coord / side for coord in box]

    policy = CorrectionPolicy(
        allow_layout_change=False,
        allow_pose_change=False,
        allow_global_edit=False,
        preservation_mode="semantic",
        placement_approval="review_required",
        max_extra_vlm_calls=1,
    )
    place_region: dict[str, Any] = {
        "id": "r-place",
        "kind": "placement",
        "target_entity_ids": ["e-add"],
        "sam_text": None,
        "selection": None,
        "selector_box_xyxy_norm": None,
        "parent_region_id": "r-host",
        "box_xyxy_norm": _norm(placement_box_px),
        "purpose": "Add object on host.",
    }
    if host_relation is not None:
        place_region["host_relation"] = host_relation

    plan_payload: dict[str, Any] = {
        "schema_version": "0.5",
        "stage": "audit_plan",
        "requirements": [
            {
                "id": "q1",
                "kind": "entity",
                "text": "Add the missing object.",
                "source": {
                    "kind": "user_prompt",
                    "ref": "original_prompt",
                    "span": PROMPT,
                },
                "depends_on": [],
                "status": "violated",
                "evidence": "The object is missing.",
                "observation_type": "not_observed",
            }
        ],
        "entities": [
            {
                "id": "e-host",
                "description": "The visible host.",
                "visibility": "visible",
                "box_xyxy_norm": _norm(host_box_px),
            },
            {
                "id": "e-add",
                "description": "The added object.",
                "visibility": "not_observed",
                "box_xyxy_norm": None,
            },
        ],
        "knowledge_decisions": [],
        "regions": [
            {
                "id": "r-host",
                "kind": "existing",
                "target_entity_ids": ["e-host"],
                "sam_text": "host",
                "selection": "one",
                "selector_box_xyxy_norm": None,
                "parent_region_id": None,
                "box_xyxy_norm": None,
                "purpose": "Segment host.",
            },
            place_region,
        ],
        "edits": [
            {
                "id": "ed1",
                "requirement_ids": ["q1"],
                "operation": "add",
                "target_entity_ids": ["e-add"],
                "region_ids": ["r-host", "r-place"],
                "reference_ids": [],
                "change_instruction": "Add the missing object.",
                "preserve_content": ["Keep host intact."],
                "preserve_requirement_ids": [[]],
            }
        ],
        "retrieval_requests": [],
        "recommendation": "edit",
        "open_questions": [],
        "coverage_notes": "Hosted placement coverage.",
    }
    seed_plan = AuditPlan.validate_payload(
        plan_payload,
        context=AuditPlanValidationContext(
            original_prompt=PROMPT,
            policy=policy.model_copy(update={"placement_approval": "approved_scope"}),
        ),
    )
    digest = canonical_plan_sha256(seed_plan)
    base_req = _request()
    caps = _capabilities(MaskTransport.NATIVE_MASK)
    now = datetime.now(UTC)
    assert base_req.evidence is not None
    authority = RegistryResolvedPlacement(
        job_id=base_req.job_id,
        actor_id="reviewer-1",
        proposal_id="proposal-1",
        proposal_sha256="b" * 64,
        config_sha256=base_req.evidence.config_sha256,
        policy_sha256=assembly_module.policy_sha256(policy),
        plan_sha256=digest,
        edit_ids=frozenset({"ed1"}),
        region_ids=frozenset({"r-place"}),
        deadline_at=now + timedelta(minutes=5),
        evaluated_at=now,
        service_id="correction",
        capability_id=caps.capability_id,
        editor_seed=base_req.editor_seed,
        _key=_PLACEMENT_RESOLUTION_KEY,
    )
    validated = AuditPlan.validate_payload(
        plan_payload,
        context=AuditPlanValidationContext(original_prompt=PROMPT, policy=policy),
        placement_authority=authority,
    )
    replay = ReviewedPlanReplay(
        plan=validated,
        provenance=ReviewedPlanProvenance(
            replay_id="replay-hosted-1",
            plan_id="plan-hosted-1",
            evidence_source=PlannerEvidenceSource.QWEN_LIVE,
            planner_provider_id="qwen",
            planner_model_id="qwen3.5-2b",
            prompt_revision="V06",
            prompt_sha256="a" * 64,
            source_sha256=src_sha,
            config_sha256=base_req.evidence.config_sha256,
            plan_sha256=digest,
            reviewed=True,
            frozen=True,
            reviewed_by="reviewer-1",
        ),
    )
    sam = SamExecutor((host_mask_png,))

    def segment_sized(work_item: Any, *, timeout_seconds: float) -> SamResponse:
        assert 0 < timeout_seconds <= 120
        sam.calls += 1
        validated_mask = validate_mask_png(host_mask_png, width=side, height=side)
        return SamResponse(
            request_id=work_item.request.request_id,
            image_id=work_item.request.image_id,
            results=(
                SamQueryResult(
                    query_id=work_item.request.queries[0].query_id,
                    status="detected",
                    candidates=(
                        SamCandidate(
                            candidate_id="candidate-1",
                            query_id=work_item.request.queries[0].query_id,
                            score=0.95,
                            box=PixelBox(**validated_mask.box.model_dump()),
                            area_pixels=validated_mask.area_pixels,
                            mask_png_base64=base64.b64encode(host_mask_png).decode(),
                            mask_sha256=validated_mask.sha256,
                        ),
                    ),
                ),
            ),
            provenance=_sam_provenance(),
        )

    sam.segment = segment_sized  # type: ignore[method-assign]
    seed_req = replace(
        base_req,
        source_bytes=src_bytes,
        reviewed_plan=replay,
        capabilities=caps,
        policy=policy,
        max_image_pixels=side * side,
    )
    work_item_init = assembly_module._sam_work_item(
        seed_req,
        assembly_module._source_payload(seed_req),
        tuple(item for item in replay.plan.regions if item.kind.value == "existing"),
    )
    frozen_resp = segment_sized(work_item_init, timeout_seconds=10.0)
    sam.calls = 0
    request = replace(
        seed_req,
        evidence=replace(
            base_req.evidence,
            plan_sha256=digest,
            source_sha256=src_sha,
            policy_sha256=assembly_module.policy_sha256(policy),
            accepted_candidates={
                "r-host": CandidateApproval(
                    candidate_id="candidate-1",
                    sam_response_sha256=assembly_module._sam_response_sha256(frozen_resp),
                )
            },
            approved_placement_region_ids=frozenset({"r-place"}),
        ),
    )
    strategy = PreservationStrategy(
        name=PreservationStrategyName.DETERMINISTIC_COMPOSITE,
        inner_feather_px=0,
        png_compress_level=6,
        max_final_bytes=1 << 22,
        max_image_pixels=side * side,
        max_feather_pixel_passes=1 << 30,
        candidate_color_metadata=CandidateColorMetadata.UNDECLARED,
        restore_resample="bicubic",
        source_resample="bicubic",
        mask_dilation_px=0,
        max_resolution=None,
        mask_dilation_scope="remove_only",
    )
    return assemble_correction_pipeline_input(
        request,
        sam_executor=sam,
        preservation_strategy=strategy,
        placement_authority=authority,
        min_host_contact_fraction=min_host_contact_fraction,
        host_contact_base_fraction=host_contact_base_fraction,
    )


def test_support_assembly_hosted_placement_base_strip_host_contact() -> None:
    """edit-obj-01 r19: support assembly checks bottom base strip only for 'on' relations."""
    sill = (215, 440, 890, 500)
    plant = (225, 370, 295, 455)

    ready = _run_hosted_placement_contact_check(
        host_box_px=sill,
        placement_box_px=plant,
        host_relation="on",
        min_host_contact_fraction=0.2,
        host_contact_base_fraction=0.25,
    )
    assert ready.support_status is SupportStatus.READY
    assert ready.support_reason_code is None

    legacy_default = _run_hosted_placement_contact_check(
        host_box_px=sill,
        placement_box_px=plant,
        host_relation="on",
        min_host_contact_fraction=0.2,
        host_contact_base_fraction=1.0,
    )
    assert legacy_default.support_status is SupportStatus.NEEDS_REVIEW
    assert legacy_default.support_reason_code == "support_insufficient_host_contact"

    floating = _run_hosted_placement_contact_check(
        host_box_px=sill,
        placement_box_px=(225, 300, 295, 435),
        host_relation="on",
        min_host_contact_fraction=0.2,
        host_contact_base_fraction=0.25,
    )
    assert floating.support_status is SupportStatus.NEEDS_REVIEW
    assert floating.support_reason_code == "support_empty_host_intersection"

    overhang_base_ok_full = _run_hosted_placement_contact_check(
        host_box_px=sill,
        placement_box_px=(225, 440, 295, 580),
        host_relation="on",
        min_host_contact_fraction=0.2,
        host_contact_base_fraction=1.0,
    )
    assert overhang_base_ok_full.support_status is SupportStatus.READY
    overhang_base_rejected = _run_hosted_placement_contact_check(
        host_box_px=sill,
        placement_box_px=(225, 440, 295, 580),
        host_relation="on",
        min_host_contact_fraction=0.2,
        host_contact_base_fraction=0.25,
    )
    assert overhang_base_rejected.support_status is SupportStatus.NEEDS_REVIEW
    assert overhang_base_rejected.support_reason_code == "support_insufficient_host_contact"

    # 'in' relation retains full-box contact even when host_contact_base_fraction is narrowed.
    frame = (250, 250, 500, 500)
    painting = (300, 100, 400, 420)
    in_rejected = _run_hosted_placement_contact_check(
        host_box_px=frame,
        placement_box_px=painting,
        host_relation="in",
        min_host_contact_fraction=0.6,
        host_contact_base_fraction=0.25,
    )
    assert in_rejected.support_status is SupportStatus.NEEDS_REVIEW
    assert in_rejected.support_reason_code == "support_insufficient_host_contact"

    in_ready = _run_hosted_placement_contact_check(
        host_box_px=frame,
        placement_box_px=painting,
        host_relation="in",
        min_host_contact_fraction=0.5,
        host_contact_base_fraction=0.25,
    )
    assert in_ready.support_status is SupportStatus.READY

    # Legacy plan with host_relation=None conservatively uses full-box (1.0).
    legacy_none = _run_hosted_placement_contact_check(
        host_box_px=sill,
        placement_box_px=plant,
        host_relation=None,
        min_host_contact_fraction=0.2,
        host_contact_base_fraction=0.25,
    )
    assert legacy_none.support_status is SupportStatus.NEEDS_REVIEW
    assert legacy_none.support_reason_code == "support_insufficient_host_contact"


@pytest.mark.parametrize(
    "bad_fraction",
    [0.0, -0.1, 1.1, float("nan"), float("inf"), True],
)
def test_support_assembly_rejects_invalid_host_contact_base_fraction(
    bad_fraction: Any,
) -> None:
    """Out-of-domain host_contact_base_fraction values fail validation explicitly."""
    with pytest.raises(ValueError, match="host contact base fraction"):
        assemble_correction_pipeline_input(
            _request("unchanged"),
            sam_executor=SamExecutor(()),
            preservation_strategy=NATIVE_ONLY_PRESERVATION,
            host_contact_base_fraction=bad_fraction,
        )


def _selector_preview_settings(
    *, margin_fraction: float = 0.1, min_inside_fraction: float = 0.85
) -> SupportPreviewSettings:
    return SupportPreviewSettings(
        envelope_dilation_px=0,
        max_envelope_fraction=0.4,
        max_plural_candidates=8,
        preview_max_side=128,
        expected_external_sam_provenance=None,
        relation_envelope_mode="disabled",
        same_instance_min_overlap=0.5,
        relation_envelope_fraction_ceiling=0.4,
        source_selector_box_margin_fraction=margin_fraction,
        source_selector_min_mask_inside_fraction=min_inside_fraction,
    )


def _sized_mask(box: tuple[int, int, int, int], width: int, height: int) -> bytes:
    image = Image.new("L", (width, height), 0)
    image.paste(255, box)
    return encode_binary_mask(image)


def _roi_selector_request(
    box: tuple[float, float, float, float],
    *,
    width: int = 100,
    height: int = 100,
    support_preview_settings: SupportPreviewSettings | None = None,
) -> SupportAssemblyRequest:
    output = io.BytesIO()
    Image.new("RGB", (width, height), (10, 20, 30)).save(output, format="PNG")
    source_bytes = output.getvalue()
    source_sha = hashlib.sha256(source_bytes).hexdigest()
    base = _request()
    assert base.evidence is not None
    data = base.reviewed_plan.plan.model_dump(mode="json")
    data["regions"][0].update(
        selection="roi",
        selector_box_xyxy_norm=list(box),
        source_selector_box_xyxy_norm=list(box),
    )
    plan = AuditPlan.validate_payload(
        data, context=AuditPlanValidationContext(original_prompt=PROMPT, policy=base.policy)
    )
    digest = canonical_plan_sha256(plan)
    replay = ReviewedPlanReplay(
        plan=plan,
        provenance=base.reviewed_plan.provenance.model_copy(
            update={"plan_sha256": digest, "source_sha256": source_sha}
        ),
    )
    return replace(
        base,
        source_bytes=source_bytes,
        reviewed_plan=replay,
        evidence=replace(base.evidence, plan_sha256=digest, source_sha256=source_sha),
        max_image_pixels=width * height,
        support_preview_settings=support_preview_settings,
    )


def test_source_selector_scope_allows_configured_boundary_overhang() -> None:
    box = (0.20, 0.20, 0.50, 0.50)
    overhanging = _sized_mask((18, 20, 50, 50), 100, 100)
    sam = SamExecutor((overhanging,), width=100, height=100)

    # Without preview settings, strict unpadded bounds reject overhang.
    strict_req = _approved(_roi_selector_request(box, support_preview_settings=None), sam)
    strict_work = assemble_correction_pipeline_input(
        strict_req,
        sam_executor=sam,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    assert strict_work.support_status is SupportStatus.NEEDS_REVIEW
    assert strict_work.support_reason_code == "source_selector_mask_scope"

    # Configured margin 0.1 (3px on 30px box) + inside 0.85 (900/960=0.9375) admits overhang.
    configured_req = _approved(
        _roi_selector_request(
            box,
            support_preview_settings=_selector_preview_settings(
                margin_fraction=0.1, min_inside_fraction=0.85
            ),
        ),
        sam,
    )
    configured_work = assemble_correction_pipeline_input(
        configured_req,
        sam_executor=sam,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    assert configured_work.support_status is SupportStatus.READY
    assert configured_work.edit_request is not None
    assert configured_work.edit_request.native_mask is not None
    assert configured_work.edit_request.native_mask.image.data == overhanging

    # Tightening either margin (0.03 -> 1px) or inside fraction (0.95 > 0.9375) refuses it.
    for tight_settings in (
        _selector_preview_settings(margin_fraction=0.03, min_inside_fraction=0.85),
        _selector_preview_settings(margin_fraction=0.1, min_inside_fraction=0.95),
    ):
        tight_req = _approved(
            _roi_selector_request(box, support_preview_settings=tight_settings), sam
        )
        tight_work = assemble_correction_pipeline_input(
            tight_req,
            sam_executor=sam,
            preservation_strategy=NATIVE_ONLY_PRESERVATION,
            host_contact_base_fraction=1.0,
        )
        assert tight_work.support_status is SupportStatus.NEEDS_REVIEW
        assert tight_work.support_reason_code == "source_selector_mask_scope"

    # Widening margin (0.2 -> 6px) admits a 4px overhang that 0.1 refuses (inside 900/1020=0.882).
    wider_mask = _sized_mask((16, 20, 50, 50), 100, 100)
    wider_sam = SamExecutor((wider_mask,), width=100, height=100)
    default_refused = assemble_correction_pipeline_input(
        _approved(
            _roi_selector_request(
                box,
                support_preview_settings=_selector_preview_settings(
                    margin_fraction=0.1, min_inside_fraction=0.85
                ),
            ),
            wider_sam,
        ),
        sam_executor=wider_sam,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    assert default_refused.support_reason_code == "source_selector_mask_scope"
    widened_ready = assemble_correction_pipeline_input(
        _approved(
            _roi_selector_request(
                box,
                support_preview_settings=_selector_preview_settings(
                    margin_fraction=0.2, min_inside_fraction=0.85
                ),
            ),
            wider_sam,
        ),
        sam_executor=wider_sam,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    assert widened_ready.support_status is SupportStatus.READY

    # Realistic edit-neg-03 canvas (1536x1024, [0.093, 0.252, 0.3125, 0.915]) with overhang.
    r13_box = (0.093, 0.252, 0.3125, 0.915)
    # strict pixels ~ (142, 258, 480, 937); 15px left overhang and 18px bottom overhang stay < 10%
    # of (338x679) box size with ~93.2% pixels inside strict box.
    r13_mask = _sized_mask((127, 258, 480, 955), 1536, 1024)
    r13_sam = SamExecutor((r13_mask,), width=1536, height=1024)
    r13_work = assemble_correction_pipeline_input(
        _approved(
            _roi_selector_request(
                r13_box,
                width=1536,
                height=1024,
                support_preview_settings=_selector_preview_settings(),
            ),
            r13_sam,
        ),
        sam_executor=r13_sam,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    assert r13_work.support_status is SupportStatus.READY


@pytest.mark.parametrize(
    "mask_box",
    [
        (15, 20, 50, 50),  # exceeds 10% margin (margin x0 = 17)
        (17, 20, 20, 50),  # inside padded box but 0% inside strict box
        (17, 20, 22, 50),  # inside padded box, only 40% (< 85%) inside strict box
    ],
)
def test_source_selector_scope_refuses_external_and_low_inside_masks(
    mask_box: tuple[int, int, int, int],
) -> None:
    box = (0.20, 0.20, 0.50, 0.50)
    sam = SamExecutor((_sized_mask(mask_box, 100, 100),), width=100, height=100)
    request = _approved(
        _roi_selector_request(box, support_preview_settings=_selector_preview_settings()),
        sam,
    )
    work = assemble_correction_pipeline_input(
        request,
        sam_executor=sam,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    assert work.support_status is SupportStatus.NEEDS_REVIEW
    assert work.support_reason_code == "source_selector_mask_scope"


def test_source_selector_roi_selects_trusted_candidate_among_multiple_in_box() -> None:
    box = (0.20, 0.20, 0.50, 0.50)
    primary = _sized_mask((18, 20, 50, 50), 100, 100)
    fragment = _sized_mask((25, 25, 40, 40), 100, 100)
    outside = _sized_mask((0, 0, 15, 15), 100, 100)

    # Two in-box candidates select the approved candidate rather than failing scope.
    sam_both_in = SamExecutor((primary, fragment), width=100, height=100)
    ready_work = assemble_correction_pipeline_input(
        _approved(
            _roi_selector_request(box, support_preview_settings=_selector_preview_settings()),
            sam_both_in,
            candidate_id="candidate-1",
        ),
        sam_executor=sam_both_in,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    assert ready_work.support_status is SupportStatus.READY
    assert ready_work.edit_request is not None
    assert ready_work.edit_request.native_mask is not None
    assert ready_work.edit_request.native_mask.image.data == primary

    # Approved out-of-scope candidate is rejected even when another untrusted candidate fits.
    sam_mixed = SamExecutor((outside, fragment), width=100, height=100)
    unverified_work = assemble_correction_pipeline_input(
        _approved(
            _roi_selector_request(box, support_preview_settings=_selector_preview_settings()),
            sam_mixed,
            candidate_id="candidate-1",
        ),
        sam_executor=sam_mixed,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    assert unverified_work.support_status is SupportStatus.NEEDS_REVIEW
    assert unverified_work.support_reason_code == "source_selector_unverified"

    # Zero in-box candidates always fail closed with source_selector_mask_scope.
    sam_none_in = SamExecutor((outside,), width=100, height=100)
    scope_work = assemble_correction_pipeline_input(
        _approved(
            _roi_selector_request(box, support_preview_settings=_selector_preview_settings()),
            sam_none_in,
        ),
        sam_executor=sam_none_in,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    assert scope_work.support_status is SupportStatus.NEEDS_REVIEW
    assert scope_work.support_reason_code == "source_selector_mask_scope"


@pytest.mark.parametrize("bad_margin", [-0.1, 1.1, float("nan"), float("inf"), True])
def test_within_selector_box_rejects_invalid_margin_fraction(bad_margin: Any) -> None:
    validated = validate_mask_png(_mask((1, 1, 5, 6)), width=8, height=8)
    with pytest.raises(ValueError, match="source selector box margin fraction"):
        assembly_module._within_selector_box(
            validated, (0.125, 0.125, 0.625, 0.75), box_margin_fraction=bad_margin
        )


@pytest.mark.parametrize("bad_inside", [0.0, -0.1, 1.1, float("nan"), float("inf"), True])
def test_within_selector_box_rejects_invalid_inside_fraction(bad_inside: Any) -> None:
    validated = validate_mask_png(_mask((1, 1, 5, 6)), width=8, height=8)
    with pytest.raises(ValueError, match="source selector minimum inside fraction"):
        assembly_module._within_selector_box(
            validated, (0.125, 0.125, 0.625, 0.75), min_mask_inside_fraction=bad_inside
        )
