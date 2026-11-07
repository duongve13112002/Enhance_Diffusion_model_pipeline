"""Real F4 proposal/store fixtures built from labeled CPU observation data."""

from __future__ import annotations

import hashlib
import io
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal

import yaml
from PIL import Image

from image_correction.audit_plan import AuditPlan, AuditPlanValidationContext
from image_correction.audit_service import QwenAuditExecutionReceipt
from image_correction.config import (
    PlacementPlanningSettings,
    PlacementSemanticGuardSettings,
    SemanticHypernymRelation,
)
from image_correction.contracts import CorrectionRequest, ImageSize
from image_correction.correction_gate import PreEditorOutcome, PreEditorStatus
from image_correction.correction_jobs import (
    CorrectionArtifactKind,
    CorrectionJobState,
    CorrectionJobStore,
    CorrectionStoreLimits,
    PlacementPublicationRecord,
)
from image_correction.correction_runtime import correction_request_sha256
from image_correction.evaluation_replay import canonical_plan_sha256
from image_correction.observation_audit import (
    PLACEMENT_REVISION,
    PlacementOutcome,
    PlacementProposalEvidence,
    assemble_audit_plan,
    finalize_placements,
    parse_placement_reply,
    placement_proposal_groups,
    validate_placement,
)
from image_correction.reviewed_placement import (
    COUNT_POLICY_ID,
    PLACEMENT_PROPOSAL_MEDIA_TYPE,
    SOURCE_ATTESTATION_SCHEMA,
    PendingPlacementEvidence,
    PlacementProposal,
    data_plan_sha256,
    encode_proposal,
    placement_clause_checklist,
    placement_implementation_sha256,
    proposal_sha256,
)
from tests.unit import test_missing_object_placement as fixture
from tests.unit.number_forms import ordinal_words

CPU_RESPONSE = b'{"label":"CPU synthetic Qwen response"}'
CPU_RESPONSE_SHA = hashlib.sha256(CPU_RESPONSE).hexdigest()
# Test-only guard: a small veto table that relates neither fixture target.
TEST_GUARD = PlacementSemanticGuardSettings(
    supported_languages=("en",),
    veto_hypernyms=(SemanticHypernymRelation(term="animal", covers=("dog", "cat")),),
    veto_synonyms=(("sofa", "couch"),),
)


@dataclass(frozen=True, slots=True)
class PlacementFixture:
    proposal: PlacementProposal
    source_bytes: bytes
    stopped_evidence_bytes: bytes


def placement_fixture(
    case: Literal["C02", "C05", "A3", "ORD"] = "C02",
    *,
    ordinal: int = 2,
    text: str | None = None,
    target: str | None = None,
) -> PlacementFixture:
    """Use C02/C05 requirement texts or a synthetic A3 hat; all evidence is CPU doubles.

    ``text``/``target`` override the A3 requirement text and VLM-named target (they may
    disagree on purpose: the automatic layer must read only the requirement text).
    ``ORD`` is the automatic ADD ordinal request "a <ordinal> hat": ``ordinal - 1`` hats are
    visible and one is added (the planner limits carry ``ordinal_requests``).

    Like the existing C2 regression, the natural-language prompt concatenates fixture
    requirements; this is not a replay of the original prompt/image or live evidence.
    """
    cases = yaml.safe_load(
        (fixture.ROOT / "configs/evaluation/sprint4-cases.yaml").read_text(encoding="utf-8")
    )
    if case == "A3":
        items = [("entity", "a hat" if text is None else text)]
    elif case == "ORD":
        items = [("entity", f"a {ordinal_words(ordinal)} hat")]
    else:
        case_data = next(item for item in cases["cases"] if item["case_id"] == case)
        items = [(item["kind"], item["text"]) for item in case_data["requirements"]]
    prompt = " ".join(text for _, text in items)
    ledger = fixture.make_ledger(prompt, items, max_excerpt_units=16)
    if case in ("A3", "ORD"):
        ledger = ledger.model_copy(
            update={"requirements": (ledger.requirements[0].model_copy(update={"id": "q1"}),)}
        )
        target = "hat" if target is None else target
        verdicts = fixture.verdicts(fixture.MISSING)
        from image_correction.audit_plan import EditOperationKind
        from image_correction.auto_reference_synthesis import instruction_for

        edits = {0: fixture.add(target, instruction_for(EditOperationKind.ADD, items[0][1]))}
        boxes = [[250, 250, 750, 750]]
        if case == "ORD":
            boxes = [[400, 400, 470, 470]]
    elif case == "C02":
        target = "balcony"
        verdicts = fixture.verdicts(fixture.MISSING, fixture.SAT, fixture.SAT)
        edits = {0: fixture.add(target)}
        boxes = [[100, 100, 200, 200]]
    else:
        target = "children"
        verdicts = fixture.verdicts(fixture.MISSING, fixture.MISSING, fixture.SAT)
        edits = {0: fixture.add(target), 1: fixture.add(target)}
        boxes = [[100, 100, 200, 200], [400, 100, 500, 200], [700, 100, 800, 200]]
    visible = ordinal - 1 if case == "ORD" else 0
    count_form, count_value, count_span = {
        "A3": ("unquantified", 1, items[0][1]),
        "ORD": ("ordinal", ordinal, items[0][1]),
        "C02": ("unquantified", 1, "a coherent balcony"),
        "C05": ("unquantified", 3, "three children"),
    }[case]
    reply_payload = {
        "object": target,
        "count_form": count_form,
        "count_value": count_value,
        "count_span": count_span,
        "visible_count": visible,
        "existing_boxes": [[i * 80, 0, i * 80 + 70, 70] for i in range(visible)],
        "scene_objects": [],
        "new_boxes": boxes,
        "status": "proposed",
    }
    if case == "C02":
        reply_payload["keep"] = {"k0": {"item": items[1][1], "boxes": [[0, 800, 1000, 1000]]}}
    limits = replace(
        fixture.LIMITS,
        max_placements_per_audit=1,
        ordinal_requests=case == "ORD",
    )
    policy = fixture.approved(placement_approval="review_required")
    groups = placement_proposal_groups(
        ledger=ledger, verdicts=verdicts, proposals=edits, policy=policy, limits=limits
    )
    (group,) = groups.groups
    parsed = parse_placement_reply(ledger, group, limits, reply_payload)
    decision = validate_placement(ledger, group, parsed, limits, original_prompt=prompt)
    assert decision.code is None
    candidate = assemble_audit_plan(
        ledger=ledger,
        verdicts=verdicts,
        proposals=edits,
        placements=finalize_placements(groups, (decision,), limits, original_prompt=prompt),
    )
    evidence = PendingPlacementEvidence.from_execution(
        PlacementProposalEvidence(verdicts, edits, (reply_payload,), candidate)
    )
    stopped = AuditPlan.validate_payload(
        assemble_audit_plan(
            ledger=ledger, verdicts=verdicts, proposals=edits, placements=PlacementOutcome()
        ),
        context=AuditPlanValidationContext(original_prompt=prompt, policy=policy),
    )
    image = io.BytesIO()
    Image.new("RGB", (8, 8), (20, 40, 60)).save(image, format="PNG")
    source = image.getvalue()
    request = CorrectionRequest(
        request_id="placement-parent",
        original_prompt=prompt,
        enhanced_prompt=None,
        source_image_id="placement-source",
        source_sha256=hashlib.sha256(source).hexdigest(),
        source_size=ImageSize(width=8, height=8),
        user_selections={},
        explicit_reference_ids=(),
        policy=policy,
        provider_profile_id="test-profile",
        output_dir="runs/placement-parent",
        upstream_metadata={"fixture": "CPU scripted placement"},
    )
    child = request.model_copy(
        update={"request_id": "placement-child", "output_dir": "runs/placement-parent/child"}
    )
    receipt = QwenAuditExecutionReceipt(
        request_id=request.request_id,
        source_sha256=request.source_sha256,
        original_prompt_sha256=hashlib.sha256(prompt.encode()).hexdigest(),
        plan_sha256=canonical_plan_sha256(stopped),
        model_id="qwen35-2b",
        response_stage="audit_plan",
        response_sha256=CPU_RESPONSE_SHA,
        response_artifact_relative_path="runs/placement-parent/cpu-scripted-reply.json",
    )
    stopped_bytes = (
        PreEditorOutcome(
            status=PreEditorStatus.NEEDS_REVIEW,
            reason_codes=("placement_acceptance_required",),
            request_id=request.request_id,
            ledger_sha256=ledger.sha256,
            ledger=ledger,
            audit_plan_sha256=canonical_plan_sha256(stopped),
            placement_proposal=evidence,
            placement_receipt=receipt,
            placement_prompt_sha256="b" * 64,
            placement_response_sha256s=(CPU_RESPONSE_SHA,),
        )
        .model_dump_json()
        .encode("utf-8")
    )
    now = datetime.now(UTC)
    # The human F4 path never carries ``ordinal_requests``, so it would refuse the ORD proposal
    # on revalidation; the automatic path reads only the stored evidence, hence the double.
    build = PlacementProposal.model_construct if case == "ORD" else PlacementProposal
    proposal = build(
        schema_version="placement-proposal-v3",
        proposal_id="placement-proposal",
        parent_job_id=request.request_id,
        parent_actor_id="placement-actor",
        parent_request_sha256=correction_request_sha256(
            request, source_bytes=source, reference_bundle=None
        ),
        planning_evidence_sha256=hashlib.sha256(stopped_bytes).hexdigest(),
        stopped_plan_sha256=canonical_plan_sha256(stopped),
        parent_request=request,
        child_request=child,
        child_request_sha256=correction_request_sha256(
            child, source_bytes=source, reference_bundle=None
        ),
        ledger=ledger,
        evidence=evidence,
        plan_payload=candidate,
        plan_sha256=data_plan_sha256(candidate),
        placement_settings=PlacementPlanningSettings(
            enabled=True,
            **{
                key: value
                for key, value in asdict(limits).items()
                if key
                not in {
                    "semantic_vetoes",
                    "ordinal_requests",
                    "automatic",
                    "planning_budget_seconds",
                }
            },
        ),
        semantic_guard=TEST_GUARD,
        config_sha256="a" * 64,
        implementation_sha256=placement_implementation_sha256(),
        service_id="sdxl",
        capability_id="test-sdxl-capability",
        editor_seed=None,
        expected_sam_provenance=None,
        planner_provider_id="qwen-requirement-planner",
        planner_model_id="qwen35-2b",
        prompt_revision=PLACEMENT_REVISION,
        prompt_sha256="b" * 64,
        response_sha256s=(CPU_RESPONSE_SHA,),
        response_artifact_ids=("cpu-response",),
        source_media_type="image/png",
        max_metadata_bytes=1_048_576,
        max_image_bytes=1_048_576,
        max_image_pixels=1024,
        created_at=now,
        deadline_at=now + timedelta(minutes=5),
    )
    return PlacementFixture(proposal, source, stopped_bytes)


def persist_placement_fixture(
    tmp_path: Path,
    value: PlacementFixture | None = None,
    *,
    mode_source: str | None = None,
    candidate_review_mode: str | None = None,
    user_mask: bytes | None = None,
) -> tuple[CorrectionJobStore, PlacementFixture]:
    """Publish actual encoded proposal bytes through the public store APIs.

    With ``user_mask`` the parent is a masked job: its request digest binds the mask bytes
    (labelled test bytes; the placement validator only compares digests) and the mask is
    stored as the parent's ``USER_MASK`` input.
    """
    value = value or placement_fixture()
    proposal = value.proposal
    if user_mask is not None:
        proposal = proposal.model_copy(
            update={
                "parent_request_sha256": correction_request_sha256(
                    proposal.parent_request,
                    source_bytes=value.source_bytes,
                    reference_bundle=None,
                    user_mask=user_mask,
                )
            }
        )
        value = replace(value, proposal=proposal)
    store = CorrectionJobStore(
        Path(__file__).resolve().parents[2],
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
    parent, _ = store.create_job(
        proposal.parent_job_id,
        actor_id=proposal.parent_actor_id,
        idempotency_key="placement-parent-submit",
        request_sha256=proposal.parent_request_sha256,
        effective_preservation_mode=proposal.parent_request.policy.preservation_mode
        if mode_source is not None
        else None,
        preservation_mode_source=mode_source,
        candidate_review_mode=candidate_review_mode,
        deadline_at=proposal.deadline_at,
    )
    for state in (
        CorrectionJobState.QUEUED,
        CorrectionJobState.PLANNING,
        CorrectionJobState.NEEDS_REVIEW,
    ):
        parent = store.transition(parent.job_id, state, expected_etag=parent.etag)
    proposal = proposal.model_copy(update={"created_at": parent.updated_at})
    value = replace(value, proposal=proposal)
    store.add_artifact(
        parent.job_id,
        CorrectionArtifactKind.REQUEST,
        "application/json",
        proposal.parent_request.model_dump_json().encode("utf-8"),
    )
    store.add_artifact(
        parent.job_id,
        CorrectionArtifactKind.SOURCE_IMAGE,
        proposal.source_media_type,
        value.source_bytes,
    )
    if user_mask is not None:
        store.add_artifact(parent.job_id, CorrectionArtifactKind.USER_MASK, "image/png", user_mask)
    evidence, _ = store.add_artifact(
        parent.job_id,
        CorrectionArtifactKind.PLANNING_EVIDENCE,
        "application/json",
        value.stopped_evidence_bytes,
    )
    response, _ = store.add_artifact(
        parent.job_id,
        CorrectionArtifactKind.PLACEMENT_RESPONSE,
        "text/plain;charset=utf-8",
        CPU_RESPONSE,
    )
    proposal = proposal.model_copy(update={"response_artifact_ids": (response.artifact_id,)})
    value = replace(value, proposal=proposal)
    artifact, _ = store.add_artifact(
        parent.job_id,
        CorrectionArtifactKind.PLACEMENT_PROPOSAL,
        PLACEMENT_PROPOSAL_MEDIA_TYPE,
        encode_proposal(proposal),
    )
    store.publish_placement_proposal(
        PlacementPublicationRecord(
            proposal.proposal_id,
            parent.job_id,
            parent.actor_id,
            parent.etag,
            artifact.artifact_id,
            proposal_sha256(proposal),
            evidence.sha256,
            proposal.child_request.request_id,
            proposal.child_request_sha256,
            proposal.config_sha256,
            proposal.deadline_at,
            proposal.created_at,
        )
    )
    return store, value


def valid_attestation(proposal: PlacementProposal, **changes: object) -> dict[str, object]:
    """A complete, test-owned human attestation of the frozen proposal (labelled double).

    It stands in for a reviewer's judgment in CPU tests only; it is not quality evidence.
    """
    reply = proposal.evidence.reply_payload
    visible, new_boxes = reply["visible_count"], reply["new_boxes"]
    assert isinstance(visible, int) and isinstance(new_boxes, list)
    attestation: dict[str, object] = {
        "schema_version": SOURCE_ATTESTATION_SCHEMA,
        "proposal_id": proposal.proposal_id,
        "proposal_sha256": proposal_sha256(proposal),
        "prompt_language": "en",
        "count_policy": COUNT_POLICY_ID,
        "required_total": visible + len(new_boxes),
        "clause_verdicts": [
            {
                "clause_id": clause.clause_id,
                "text_sha256": clause.text_sha256,
                "verdict": "compatible",
            }
            for clause in placement_clause_checklist(proposal)
        ],
        "source_instances": [
            {"existing_index": index, "verdict": "real_instance"} for index in range(visible)
        ],
        "unlisted_source_instances": 0,
    }
    attestation.update(changes)
    return attestation
