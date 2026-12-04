"""Two-edit masked-job fixtures for the B4a out-of-region drop tests (decisions 375-378, 384).

The plan has two independent visible edits, ``ed1`` on region ``r-a`` (top-left) and ``ed2`` on
region ``r-b`` (bottom-right) of an 8x8 canvas. A user mask over ``r-a`` only leaves ``ed2``
outside the mask, so ``ed2`` and its requirement ``q2`` are the dropped ones.
"""

from __future__ import annotations

import base64
import hashlib
from dataclasses import replace

from test_support_assembly import (
    CONFIG_SHA,
    SOURCE,
    SOURCE_SHA,
    SamExecutor,
    _capabilities,
    _mask,
    _policy,
    _sam_provenance,
)

import image_correction.support_assembly as assembly_module
from image_correction.audit_plan import AuditPlan, AuditPlanValidationContext
from image_correction.evaluation_replay import (
    PlannerEvidenceSource,
    ReviewedPlanProvenance,
    ReviewedPlanReplay,
    canonical_plan_sha256,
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
)

# The registry fixtures (tests/registry_authority_fixtures.py) bind this prompt.
PROMPT = "Fix item"
BOX_A = (0, 0, 3, 3)
BOX_B = (5, 5, 8, 8)
# Instruction, requirement and preservation texts that only the second edit carries: none of
# them may ever appear in what the editor sees once ``ed2`` is dropped.
DROPPED_TEXTS = (
    "Make the second item blue.",
    "Fix the second item.",
    "Keep the second background.",
)
KEPT_TEXTS = (
    "Make the first item red.",
    "Fix the first item.",
    "Keep the first background.",
)


BOX_C = (0, 5, 3, 8)
_THIRD = ("third", "r-c", "Make the third item green.", "Keep the third background.")


def two_edit_plan(
    count: int = 2, *, legacy_preservation: bool = False, preserve_withheld: bool = False
) -> ReviewedPlanReplay:
    """The reviewed plan: ``ed1``/``ed2`` (and an independent ``ed3`` when ``count`` is 3)."""

    names = ("first", "second", "third")[:count]
    regions = (
        ("r-a", "e1", "first item"),
        ("r-b", "e2", "second item"),
        ("r-c", "e3", "third item"),
    )
    edits = (
        ("r-a", KEPT_TEXTS[0], KEPT_TEXTS[2]),
        ("r-b", DROPPED_TEXTS[0], DROPPED_TEXTS[2]),
        (_THIRD[1], _THIRD[2], _THIRD[3]),
    )
    payload = {
        "schema_version": "0.5",
        "stage": "audit_plan",
        "requirements": [
            {
                "id": f"q{index}",
                "kind": "attribute",
                "text": f"Fix the {name} item.",
                "source": {"kind": "user_prompt", "ref": "original_prompt", "span": span},
                "depends_on": [],
                "status": "violated",
                "evidence": "The trusted review recorded this state.",
                "observation_type": "visible",
            }
            for index, (name, span) in enumerate(((name, "Fix item") for name in names), start=1)
        ],
        "entities": [
            {
                "id": f"e{index}",
                "description": f"The {name} item.",
                "visibility": "visible",
                "box_xyxy_norm": [0.0, 0.0, 1.0, 1.0],
            }
            for index, name in enumerate(names, start=1)
        ],
        "knowledge_decisions": [],
        "regions": [
            {
                "id": region_id,
                "kind": "existing",
                "target_entity_ids": [entity],
                "sam_text": text,
                "selection": "one",
                "selector_box_xyxy_norm": None,
                "parent_region_id": None,
                "box_xyxy_norm": None,
                "purpose": f"Ground the {text}.",
            }
            for region_id, entity, text in regions[:count]
        ],
        "edits": [
            {
                "id": f"ed{index}",
                "requirement_ids": [f"q{index}"],
                "operation": "attribute",
                "target_entity_ids": [f"e{index}"],
                "region_ids": [region],
                "reference_ids": [],
                "change_instruction": instruction,
                "preserve_content": [preserve],
                # Each background goal is independent of the fixture's repair requirements.
                **({} if legacy_preservation else {"preserve_requirement_ids": [[]]}),
            }
            for index, (region, instruction, preserve) in enumerate(edits[:count], start=1)
        ],
        "retrieval_requests": [],
        "recommendation": "edit",
        "open_questions": [],
        "coverage_notes": "The reviewed scope is complete.",
    }
    if preserve_withheld:
        kept = payload["edits"][0]
        kept["preserve_content"].append(DROPPED_TEXTS[1])
        kept["preserve_requirement_ids"].append(["q2"])
    plan = AuditPlan.validate_payload(
        payload,
        context=AuditPlanValidationContext(
            original_prompt=PROMPT,
            reference_ids=frozenset(),
            reference_requirement_allowlist={},
            policy=_policy("visible"),
        ),
    )
    provenance = ReviewedPlanProvenance(
        replay_id="replay-2",
        plan_id="plan-2",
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
    )
    return ReviewedPlanReplay(plan=plan, provenance=provenance)


class TwoRegionSam(SamExecutor):
    """A labelled SAM double answering one mask per region, keyed by the query id."""

    def __init__(self, boxes: dict[str, tuple[int, int, int, int]]) -> None:
        super().__init__(())
        self.boxes = boxes

    def response_for(self, work_item):  # type: ignore[no-untyped-def]
        results = []
        for query in work_item.request.queries:
            mask = _mask(self.boxes[query.query_id])
            validated = assembly_module.validate_mask_png(mask, width=8, height=8)
            results.append(
                SamQueryResult(
                    query_id=query.query_id,
                    status="detected",
                    candidates=(
                        SamCandidate(
                            candidate_id=f"candidate-{query.query_id}",
                            query_id=query.query_id,
                            score=0.9,
                            box=PixelBox(**validated.box.model_dump()),
                            area_pixels=validated.area_pixels,
                            mask_png_base64=base64.b64encode(mask).decode(),
                            mask_sha256=validated.sha256,
                        ),
                    ),
                )
            )
        return SamResponse(
            request_id=work_item.request.request_id,
            image_id=work_item.request.image_id,
            results=tuple(results),
            provenance=_sam_provenance(),
        )


def masked_request(
    user_mask: bytes | None,
    *,
    boxes: dict[str, tuple[int, int, int, int]] | None = None,
    dropped: tuple[str, ...] | None = None,
    capabilities=None,  # type: ignore[no-untyped-def]
    count: int = 2,
    legacy_preservation: bool = False,
    preserve_withheld: bool = False,
) -> tuple[SupportAssemblyRequest, TwoRegionSam]:
    sam = TwoRegionSam(boxes or {"r-a": BOX_A, "r-b": BOX_B, "r-c": BOX_C})
    replay = two_edit_plan(
        count, legacy_preservation=legacy_preservation, preserve_withheld=preserve_withheld
    )
    policy = _policy("visible")
    evidence = SupportAssemblyEvidence(
        evidence_id="support-evidence-2",
        plan_sha256=replay.provenance.plan_sha256,
        source_image_id="source-1",
        source_sha256=replay.provenance.source_sha256,
        config_sha256=replay.provenance.config_sha256,
        policy_sha256=assembly_module.policy_sha256(policy),
        reviewed_by=replay.provenance.reviewed_by,
        reviewed=True,
        frozen=True,
        protected_evidence_complete=True,
        approved_placement_region_ids=frozenset(),
        approved_global_region_ids=frozenset(),
    )
    request = SupportAssemblyRequest(
        job_id="job-1",
        source_image_id="source-1",
        source_bytes=SOURCE,
        reviewed_plan=replay,
        capabilities=capabilities or _capabilities(),
        policy=policy,
        evidence=evidence,
        expected_sam_provenance=_sam_provenance(),
        max_image_pixels=64,
        sam_timeout_seconds=120.0,
        sam_max_candidates=32,
    )
    source = assembly_module._source_payload(request)
    regions = tuple(item for item in replay.plan.regions if item.kind.value == "existing")
    response = sam.response_for(assembly_module._sam_work_item(request, source, regions))
    digest = assembly_module._sam_response_sha256(response)
    request = replace(
        request,
        evidence=replace(
            evidence,
            accepted_candidates={
                region.id: CandidateApproval(
                    candidate_id=f"candidate-{region.id}", sam_response_sha256=digest
                )
                for region in regions
            },
        ),
        user_mask=user_mask,
        dropped_edit_ids=dropped,
    )
    return request, sam
