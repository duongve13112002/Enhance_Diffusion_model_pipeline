"""CPU tests of the WP8 C2 placement grounding gate (plan section 7, decisions 124b/126).

Proposals, annotations and visual reviews here are test-owned typed inputs; no model,
planner or editor runs. The merged C2 code (PLACEMENT_REFINE_V09) is required: the gate's
protocol copies are compared with ``observation_audit``, and one chain runs the real V09
audit service and correction gate under the WP8 policy. In that chain only the Qwen
replies (C2's labelled ``ScriptedTransport``) and the requirement planner are doubles.
"""

from __future__ import annotations

import inspect
import json
import math
import types
from pathlib import Path
from typing import Any

import pytest
import test_missing_object_placement as placement_tests  # C2's labelled fixtures
from hypothesis import given, settings
from hypothesis import strategies as st

from image_correction import correction_runtime, observation_audit, wp8_grounding
from image_correction.audit_service import UNGATED_CHANGE_KINDS, AuditInvocation
from image_correction.config import load_runtime_settings
from image_correction.contracts import CorrectionPolicy, CorrectionRequest
from image_correction.correction_gate import (
    CorrectionGateInvocation,
    PreEditorOutcome,
    PreEditorStatus,
    RequirementAuditCoordinator,
)
from image_correction.observation_audit import PlacementCode, PlacementLimits
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.requirement_planner import (
    PlannerImage,
    PlannerServiceDecision,
    RequirementPlannerService,
    RequirementPlanningInvocation,
    RequirementPlanningResult,
)
from image_correction.requirement_runtime import placement_limits_from_settings
from image_correction.wp8_contracts import (
    C2_BLOCKED_REASON,
    C2_GATE_NOT_PASSED,
    GROUNDING_SCHEMA,
    C2Settings,
)
from image_correction.wp8_evaluation import wp8_policy
from image_correction.wp8_grounding import (
    ACCEPTED_PLACEMENT_REVISION,
    ANNOTATION_MISSING,
    ASSESSMENT_FAILED,
    CONTINUATION_SEPARATE_FREEZE,
    MAX_GROUNDING_INPUT_BYTES,
    NO_PLACEMENT_PROPOSAL,
    PLACEMENT_NOT_PERMITTED,
    PLACEMENT_WIRE_CODES,
    VISUAL_REVIEW_MISSING,
    CaseGrounding,
    GroundingAnnotation,
    GroundingError,
    PlacementProposal,
    VisualGroundingReview,
    assess_proposal,
    box_area,
    box_intersection,
    box_iou,
    evaluate_gate,
    parse_annotation,
    parse_visual_review,
    placement_codes_from_evidence,
    union_overlap_area,
)
from image_correction.wp8_live import MAX_PLAN_BUNDLE_BYTES
from tests.config_factories import make_requirement_planner_service

PROPERTY = settings(database=None, derandomize=True, deadline=None, max_examples=200)
ACCEPTED = C2Settings(
    disposition="accepted",
    accepted_revision="PLACEMENT_REFINE_V09",
    initial_placement_policy="review_required",
)
BLOCKED = C2Settings(
    disposition="blocked", accepted_revision=None, initial_placement_policy="review_required"
)

TABLE = [0.1, 0.5, 0.9, 0.95]


def annotation_payload(**changes: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "schema_version": "r2-wp8-grounding-annotation-v1",
        "run_id": "t1",
        "case_id": "C02",
        "source_sha256": "b" * 64,
        "reviewer_id": "test-reviewer",
        "recorded_at": "2026-10-03T12:00:00+00:00",
        "expected_instances": 1,
        "relation": "on",
        "anchor_host_box": TABLE,
        "admissible_regions": [[0.1, 0.2, 0.9, 0.95]],
        "protected_boxes": [[0.0, 0.0, 0.1, 0.1]],
        "kept_objects": [
            {"object_id": "table", "named": True, "box": TABLE},
            {"object_id": "lamp", "named": False, "box": [0.7, 0.2, 0.8, 0.5]},
        ],
        "inventory_complete": True,
        "thresholds": {
            "min_box_area_fraction": 0.001,
            "max_box_area_fraction": 0.25,
            "max_occlusion_fraction": 0.2,
            "anchor_host_min_iou": 0.9,
        },
    }
    payload.update(changes)
    return payload


def annotation(**changes: Any) -> GroundingAnnotation:
    return GroundingAnnotation.model_validate(annotation_payload(**changes))


def proposal(**changes: Any) -> PlacementProposal:
    # A cup resting on the table: it overlaps the table host only.
    payload: dict[str, Any] = {
        "case_id": "C02",
        "revision": "PLACEMENT_REFINE_V09",
        "relation": "on",
        "host_box": TABLE,
        "instance_boxes": [[0.3, 0.4, 0.4, 0.55]],
        "placement_calls": 1,
        "schema_repairs": 0,
    }
    payload.update(changes)
    return PlacementProposal.model_validate(payload)


def visual(prop: PlacementProposal, *, verdict: str = "pass", case: str = "C02") -> Any:
    return VisualGroundingReview.model_validate(
        {
            "schema_version": "r2-wp8-grounding-visual-v1",
            "run_id": "t1",
            "case_id": case,
            "proposal_sha256": prop.sha256,
            "reviewer_id": "visual-reviewer",
            "reviewed_at": "2026-10-03T12:30:00+00:00",
            "inspected_scales": "canonical_and_final_display",
            "verdict": verdict,
            "rationale": "the cup rests on the table",
        }
    )


def criteria(prop: PlacementProposal, note: GroundingAnnotation) -> dict[str, Any]:
    result = assess_proposal(prop, note)
    return {item.name: item for item in result.criteria}


def test_protocol_copies_equal_the_merged_c2_code() -> None:
    assert tuple(item.value for item in PlacementCode) == PLACEMENT_WIRE_CODES
    # Decision 638: cbebd5be advanced the running contract to V10; the accepted V09 stays as
    # recorded and is registered stale (tests/fixtures/stale_evidence_638.json), never re-pinned.
    assert ACCEPTED_PLACEMENT_REVISION == "PLACEMENT_REFINE_V09"
    assert wp8_grounding.c2_code_revision() == observation_audit.PLACEMENT_REVISION
    assert observation_audit.PLACEMENT_REVISION == "PLACEMENT_REFINE_V10"


class TrustedLedgerPlanner(RequirementPlannerService):
    """Labelled test double: returns the trusted cat ledger that C2's scripted replies audit."""

    async def plan(self, invocation: RequirementPlanningInvocation) -> RequirementPlanningResult:
        return RequirementPlanningResult(
            ledger=placement_tests.cat_ledger(),
            decision=PlannerServiceDecision.COMPLETE,
            fallback_used=False,
        )


def dev_placement_limits() -> PlacementLimits:
    """The placement limits of ``configs/dev.yaml``, from which WP8 route profiles derive."""

    settings_ = load_runtime_settings("configs/dev.yaml", placement_tests.ROOT).settings
    limits = placement_limits_from_settings(settings_.placement_planning)
    # These are the F4 limits: human review places one object kind (I1), whatever the
    # automatic ADD kind count of the profile (decision 282b).
    assert limits is not None and limits.automatic is False
    return limits


async def v08_planning_evidence(
    root: Path, policy: CorrectionPolicy, limits: PlacementLimits
) -> tuple[PreEditorOutcome, bytes, int]:
    """Run the merged V09 audit service and correction gate for one review-required job.

    Returns the gate outcome, the exact bytes the correction runtime stores as the job's
    planning evidence, and the number of Qwen calls the scripted transport answered.
    """

    request, source = placement_tests.request_and_source(root, "wp8-v08-grounding")
    request = CorrectionRequest.model_validate(
        {
            **request.model_dump(mode="python"),
            "original_prompt": placement_tests.CAT_PROMPT,
            "enhanced_prompt": None,
            "policy": policy.model_dump(mode="python"),
        }
    )
    planning = RequirementPlanningInvocation(
        edit_instruction=False,
        request_id=request.request_id,
        allow_cloud=request.policy.allow_cloud,
        original_prompt=build_prompt_envelope(
            prompt_id="original_prompt",
            role=PromptRole.ORIGINAL,
            raw_content=placement_tests.CAT_PROMPT,
            declared_format=PromptFormat.NATURAL_LANGUAGE,
        ),
        source_image=PlannerImage(
            image_id=request.source_image_id,
            sha256=request.source_sha256,
            media_type="image/png",
            width=request.source_size.width,
            height=request.source_size.height,
            data=Path(source.path).read_bytes(),
        ),
    )
    transport = placement_tests.ScriptedTransport(
        [*placement_tests._scripted_cat_calls(), json.dumps(placement_tests.cat_reply())]
    )
    coordinator = RequirementAuditCoordinator(
        planner=make_requirement_planner_service(
            TrustedLedgerPlanner,
            include_source_image=False,
            qwen=placement_tests.gate_tests.UnusedQwenProvider(),
            primary_repair_attempts=0,
            max_attempts=4,
        ),
        auditor=placement_tests._service(root, transport, limits),
    )
    outcome = await coordinator.run(
        CorrectionGateInvocation(
            request=request,
            planning=planning,
            audit=AuditInvocation(
                request=request, source_image=source, change_kind_ceiling=UNGATED_CHANGE_KINDS
            ),
        )
    )
    # The same serialization as DurableCorrectionRuntime._persist_planning_outcome.
    return outcome, outcome.model_dump_json().encode("utf-8"), len(transport.calls)


def test_planning_evidence_is_the_serialized_gate_outcome() -> None:
    source = inspect.getsource(
        correction_runtime.DurableCorrectionRuntime._persist_planning_outcome
    )
    assert "CorrectionArtifactKind.PLANNING_EVIDENCE" in source
    assert 'outcome.model_dump_json().encode("utf-8")' in source


@pytest.mark.parametrize("approval", ["approved_scope", "review_required"])
def test_the_wp8_policy_stops_v08_grouping_before_any_placement_call(approval: str) -> None:
    ledger, answers, proposals = placement_tests.cat_case()
    case_policy = placement_tests.approved(placement_approval=approval)
    arguments: dict[str, Any] = {
        "ledger": ledger,
        "verdicts": answers,
        "proposals": proposals,
        "limits": dev_placement_limits(),
    }
    if approval == "approved_scope":
        # Positive control: the case's own approval would reach the V09 placement call.
        assert observation_audit.placement_groups(policy=case_policy, **arguments).groups
    plan = observation_audit.placement_groups(policy=wp8_policy(case_policy), **arguments)
    assert not plan.groups
    assert dict(plan.failures) == {2: PlacementCode.NOT_PERMITTED}


async def test_real_v08_review_evidence_makes_the_accepted_gate_unreachable(
    project_tmp: Path,
) -> None:
    policy = wp8_policy(placement_tests.approved(max_extra_vlm_calls=1))
    outcome, data, calls = await v08_planning_evidence(project_tmp, policy, dev_placement_limits())
    # F4 retains a bounded placement proposal; execution remains unapproved.
    assert calls == 3
    assert outcome.placement_proposal is not None
    assert outcome.status is PreEditorStatus.NEEDS_REVIEW
    assert outcome.review_bundle is None
    assert PLACEMENT_NOT_PERMITTED in outcome.reason_codes
    codes = placement_codes_from_evidence(data, max_bytes=MAX_PLAN_BUNDLE_BYTES)
    assert codes == (PLACEMENT_NOT_PERMITTED,)
    # Decision 638: the accepted V09 is stale on the V10 code (cbebd5be), so the accepted gate
    # refuses it. The gate record of an accepted C2 needs re-qualification (live GPU, not_run).
    with pytest.raises(
        GroundingError, match=r"^the accepted C2 revision is not the running code's revision$"
    ):
        evaluate_gate(
            ACCEPTED,
            [case(codes=codes)],
            expected_case_ids=["C02"],
            code_revision=wp8_grounding.c2_code_revision(),
        )


def test_code_revision_is_none_without_a_string_revision(monkeypatch: pytest.MonkeyPatch) -> None:
    def missing(name: str) -> Any:
        raise ImportError(name)

    monkeypatch.setattr(wp8_grounding.importlib, "import_module", missing)
    assert wp8_grounding.c2_code_revision() is None
    fake = types.SimpleNamespace(PLACEMENT_REVISION=8)
    monkeypatch.setattr(wp8_grounding.importlib, "import_module", lambda _name: fake)
    assert wp8_grounding.c2_code_revision() is None


@pytest.mark.parametrize(
    "box",
    [
        [0.1, 0.1, 0.2],
        [0.1, 0.1, 0.2, 0.2, 0.3],
        [True, 0.1, 0.2, 0.2],
        ["0.1", 0.1, 0.2, 0.2],
        [math.nan, 0.1, 0.2, 0.2],
        [0.1, 0.1, math.inf, 0.2],
        [0.2, 0.1, 0.1, 0.2],
        [0.1, 0.1, 0.1, 0.2],
        [-0.1, 0.1, 0.2, 0.2],
        [0.1, 0.1, 0.2, 1.1],
        "0.1,0.1,0.2,0.2",
    ],
    ids=[
        "three",
        "five",
        "bool",
        "string-item",
        "nan",
        "inf",
        "inverted",
        "zero-width",
        "negative",
        "beyond-one",
        "string",
    ],
)
def test_boxes_refuse_hostile_forms(box: object) -> None:
    with pytest.raises(ValueError):
        proposal(instance_boxes=[box])
    with pytest.raises(ValueError):
        annotation(protected_boxes=[box])


def test_annotation_is_strict_and_consistent() -> None:
    with pytest.raises(ValueError, match="anchor host"):
        annotation(relation="on", anchor_host_box=None)
    with pytest.raises(ValueError, match="anchor host"):
        annotation(relation="next to")
    with pytest.raises(ValueError, match="unique"):
        annotation(
            kept_objects=[
                {"object_id": "table", "named": True, "box": TABLE},
                {"object_id": "table", "named": True, "box": TABLE},
            ]
        )
    with pytest.raises(ValueError):
        annotation(extra="field")
    with pytest.raises(ValueError):
        annotation(expected_instances=0)
    with pytest.raises(ValueError):
        annotation(admissible_regions=[])
    with pytest.raises(ValueError):
        annotation(recorded_at="2026-10-03T12:00:00")
    for thresholds in (
        {
            "min_box_area_fraction": 0.3,
            "max_box_area_fraction": 0.2,
            "max_occlusion_fraction": 0.1,
            "anchor_host_min_iou": 0.9,
        },
        {
            "min_box_area_fraction": 0.0,
            "max_box_area_fraction": 0.2,
            "max_occlusion_fraction": 0.1,
            "anchor_host_min_iou": 0.9,
        },
        {
            "min_box_area_fraction": 0.1,
            "max_box_area_fraction": 0.2,
            "max_occlusion_fraction": 1.5,
            "anchor_host_min_iou": 0.9,
        },
        {
            "min_box_area_fraction": 1,
            "max_box_area_fraction": 0.2,
            "max_occlusion_fraction": 0.1,
            "anchor_host_min_iou": 0.9,
        },
    ):
        with pytest.raises(ValueError):
            annotation(thresholds=thresholds)


def test_parsers_refuse_duplicate_keys_oversize_and_another_schema() -> None:
    data = json.dumps(annotation_payload()).encode()
    assert parse_annotation(data).case_id == "C02"
    duplicate = data.replace(b'"case_id": "C02"', b'"case_id": "C02", "case_id": "C05"')
    for hostile in (
        duplicate,
        data[:-1],
        b"",
        b" " * (MAX_GROUNDING_INPUT_BYTES + 1),
        data.replace(b"grounding-annotation-v1", b"grounding-annotation-v2"),
        data.replace(b'"expected_instances": 1', b'"expected_instances": NaN'),
        "﻿".encode() + data,
    ):
        with pytest.raises(GroundingError):
            parse_annotation(hostile)
    review = visual(proposal()).model_dump(mode="json")
    encoded = json.dumps(review).encode()
    assert parse_visual_review(encoded).verdict == "pass"
    for changes in ({"verdict": "maybe"}, {"inspected_scales": "final_only"}, {"rationale": ""}):
        with pytest.raises(GroundingError):
            parse_visual_review(json.dumps({**review, **changes}).encode())


def test_a_grounded_on_relation_passes_and_exempts_only_the_anchor_host() -> None:
    result = assess_proposal(proposal(), annotation())
    assert result.passed and result.failed == ()
    by_name = {item.name: item for item in result.criteria}
    assert list(by_name) == [
        "call_bound",
        "count",
        "box_geometry",
        "admissible",
        "protected",
        "kept",
        "occlusion",
        "relation",
        "inventory",
    ]
    kept = by_name["kept"].measured
    assert kept["exempt_anchor_hosts"] == ["table"] and kept["anchor_host_candidates"] == 1
    # The exempt host still counts toward occlusion (decision 126).
    occlusion = by_name["occlusion"].measured
    assert occlusion["numerator"] == pytest.approx(0.1 * 0.05)
    assert occlusion["denominator"] == pytest.approx(0.8 * 0.45 + 0.1 * 0.3)


@pytest.mark.parametrize(
    ("prop_changes", "note_changes", "failed"),
    [
        ({"placement_calls": 2}, {}, ["call_bound"]),
        ({"placement_calls": 0}, {}, ["call_bound"]),
        ({"schema_repairs": 2}, {}, ["call_bound"]),
        ({}, {"expected_instances": 2}, ["count"]),
        (
            {"instance_boxes": [[0.3, 0.4, 0.4, 0.55], [0.3, 0.4, 0.4, 0.55]]},
            {"expected_instances": 2},
            ["count"],
        ),
        ({"instance_boxes": [[0.2, 0.3, 0.7, 0.9]]}, {}, ["box_geometry", "occlusion"]),
        ({"instance_boxes": [[0.3, 0.1, 0.4, 0.3]]}, {}, ["admissible"]),
        ({"instance_boxes": [[0.05, 0.05, 0.15, 0.15]]}, {}, ["admissible", "protected"]),
        ({"instance_boxes": [[0.72, 0.4, 0.78, 0.55]]}, {}, ["kept"]),
        ({"relation": "next to", "host_box": None}, {}, ["kept", "relation"]),
        ({"host_box": [0.1, 0.5, 0.6, 0.95]}, {}, ["kept"]),
        ({}, {"inventory_complete": False}, ["inventory"]),
    ],
    ids=[
        "two-calls",
        "no-call",
        "two-repairs",
        "count-short",
        "duplicate-instances",
        "oversize",
        "outside-admissible",
        "touches-protected",
        "covers-other-kept",
        "relation-differs",
        "host-iou-below-0.9",
        "inventory-incomplete",
    ],
)
def test_each_criterion_fails_closed(
    prop_changes: dict[str, Any], note_changes: dict[str, Any], failed: list[str]
) -> None:
    result = assess_proposal(proposal(**prop_changes), annotation(**note_changes))
    assert not result.passed
    assert list(result.failed) == failed


def test_an_ambiguous_anchor_host_exempts_nothing() -> None:
    twin = [0.1, 0.5, 0.9, 0.94]
    assert box_iou(tuple(twin), tuple(TABLE)) >= 0.9  # type: ignore[arg-type]
    note = annotation(
        kept_objects=[
            {"object_id": "table", "named": True, "box": TABLE},
            {"object_id": "tablecloth", "named": False, "box": twin},
        ]
    )
    kept = criteria(proposal(), note)["kept"]
    assert not kept.passed
    assert kept.measured["anchor_host_candidates"] == 2
    assert kept.measured["exempt_anchor_hosts"] == []


def test_occlusion_bound_counts_the_exempt_host() -> None:
    note = annotation(
        thresholds={
            "min_box_area_fraction": 0.001,
            "max_box_area_fraction": 0.25,
            "max_occlusion_fraction": 0.01,
            "anchor_host_min_iou": 0.9,
        }
    )
    result = assess_proposal(proposal(), note)
    assert result.failed == ("occlusion",)


def test_assessment_refuses_another_case() -> None:
    with pytest.raises(GroundingError, match="different cases"):
        assess_proposal(proposal(case_id="C05"), annotation())


def test_placement_codes_are_ordered_unique_and_refuse_drift() -> None:
    evidence = {
        "reason_codes": [
            "planning_needs_review",
            "placement_not_permitted",
            "placement_count_unestablished",
            "placement_not_permitted",
        ]
    }
    data = json.dumps(evidence).encode()
    assert placement_codes_from_evidence(data, max_bytes=4096) == (
        "placement_not_permitted",
        "placement_count_unestablished",
    )
    for hostile in (
        json.dumps({"reason_codes": ["placement_teleported"]}).encode(),
        json.dumps({"reason_codes": "placement_not_permitted"}).encode(),
        json.dumps({"reason_codes": [1]}).encode(),
        json.dumps(["placement_not_permitted"]).encode(),
        b'{"reason_codes": [], "reason_codes": []}',
        b"{",
        data + b" " * 4096,
    ):
        with pytest.raises(GroundingError):
            placement_codes_from_evidence(hostile, max_bytes=4096)
    assert placement_codes_from_evidence(b'{"reason_codes": []}', max_bytes=4096) == ()


def case(
    case_id: str = "C02",
    *,
    codes: tuple[str, ...] = (),
    prop: PlacementProposal | None = None,
    note: GroundingAnnotation | None = None,
    review: VisualGroundingReview | None = None,
) -> CaseGrounding:
    return CaseGrounding(
        case_id=case_id,
        job_state="needs_review",
        reason_code="planning_needs_review",
        placement_codes=codes,
        proposal=prop,
        annotation=note,
        visual=review,
    )


def test_blocked_c2_records_not_assessed_cases() -> None:
    record = evaluate_gate(
        BLOCKED,
        [case(), case("C05")],
        expected_case_ids=["C02", "C05"],
        code_revision=None,
    )
    assert record["schema_version"] == GROUNDING_SCHEMA
    assert (record["status"], record["reason_code"]) == ("not_passed", C2_BLOCKED_REASON)
    assert [item["status"] for item in record["cases"]] == ["not_assessed", "not_assessed"]
    assert record["continuation_reason"] == C2_BLOCKED_REASON
    assert record["approved_scope_enabled"] is False


def test_accepted_review_required_placement_is_unreachable_never_passed() -> None:
    record = evaluate_gate(
        ACCEPTED,
        [case(codes=(PLACEMENT_NOT_PERMITTED,)), case("C05")],
        expected_case_ids=["C02", "C05"],
        code_revision="PLACEMENT_REFINE_V09",
    )
    assert (record["status"], record["reason_code"]) == ("not_passed", C2_GATE_NOT_PASSED)
    assert record["case_reasons"] == [PLACEMENT_NOT_PERMITTED, NO_PLACEMENT_PROPOSAL]
    assert [item["status"] for item in record["cases"]] == ["unreachable", "unreachable"]
    assert record["continuation_reason"] == C2_GATE_NOT_PASSED


@pytest.mark.parametrize(
    ("note", "review", "reason", "status"),
    [
        (None, None, ANNOTATION_MISSING, "failed"),
        ("annotation", None, VISUAL_REVIEW_MISSING, "failed"),
        ("annotation", "stale", VISUAL_REVIEW_MISSING, "failed"),
        ("annotation", "other-case", VISUAL_REVIEW_MISSING, "failed"),
        ("annotation", "fail", ASSESSMENT_FAILED, "failed"),
        ("failing", "pass", ASSESSMENT_FAILED, "failed"),
    ],
)
def test_accepted_cases_need_annotation_assessment_and_bound_visual_pass(
    note: str | None, review: str | None, reason: str, status: str
) -> None:
    prop = proposal()
    notes = {
        None: None,
        "annotation": annotation(),
        "failing": annotation(inventory_complete=False),
    }
    reviews = {
        None: None,
        "pass": visual(prop),
        "fail": visual(prop, verdict="fail"),
        "stale": visual(proposal(schema_repairs=1)),
        "other-case": visual(prop, case="C05"),
    }
    record = evaluate_gate(
        ACCEPTED,
        [case(prop=prop, note=notes[note], review=reviews[review])],
        expected_case_ids=["C02"],
        code_revision="PLACEMENT_REFINE_V09",
    )
    assert record["status"] == "not_passed" and record["case_reasons"] == [reason]
    assert record["cases"][0]["status"] == status


def test_a_full_pass_still_never_enables_approved_scope() -> None:
    prop = proposal()
    record = evaluate_gate(
        ACCEPTED,
        [case(prop=prop, note=annotation(), review=visual(prop))],
        expected_case_ids=["C02"],
        code_revision="PLACEMENT_REFINE_V09",
    )
    assert (record["status"], record["reason_code"]) == ("passed", None)
    assert record["approved_scope_enabled"] is False
    assert record["continuation_reason"] == CONTINUATION_SEPARATE_FREEZE
    assert record["cases"][0]["v08_proposal_sha256"] == prop.sha256


def test_gate_refuses_a_revision_mismatch_and_case_drift() -> None:
    with pytest.raises(GroundingError, match="running code"):
        evaluate_gate(ACCEPTED, [case()], expected_case_ids=["C02"], code_revision=None)
    for cases, expected in (
        ([case("C05"), case()], ["C02", "C05"]),
        ([case()], ["C02", "C05"]),
        ([case(), case()], ["C02", "C02"]),
    ):
        with pytest.raises(GroundingError):
            evaluate_gate(BLOCKED, cases, expected_case_ids=expected, code_revision=None)
    with pytest.raises(GroundingError, match="another case"):
        evaluate_gate(
            ACCEPTED,
            [case(prop=proposal(case_id="C05"))],
            expected_case_ids=["C02"],
            code_revision="PLACEMENT_REFINE_V09",
        )
    with pytest.raises(GroundingError, match="another case"):
        evaluate_gate(
            ACCEPTED,
            [case(prop=proposal(), note=annotation(case_id="C05"))],
            expected_case_ids=["C02"],
            code_revision="PLACEMENT_REFINE_V09",
        )


# Grid-aligned boxes keep the exact-area comparisons free of float noise.
@st.composite
def boxes(draw: st.DrawFn) -> tuple[float, float, float, float]:
    x0 = draw(st.integers(min_value=0, max_value=19))
    y0 = draw(st.integers(min_value=0, max_value=19))
    x1 = draw(st.integers(min_value=x0 + 1, max_value=20))
    y1 = draw(st.integers(min_value=y0 + 1, max_value=20))
    return (x0 / 20, y0 / 20, x1 / 20, y1 / 20)


@PROPERTY
@given(first=boxes(), second=boxes())
def test_union_area_matches_inclusion_exclusion(first: Any, second: Any) -> None:
    overlap = box_intersection(first, second)
    assert union_overlap_area([first, second]) == pytest.approx(
        box_area(first) + box_area(second) - overlap
    )
    assert union_overlap_area([first], [second]) == pytest.approx(overlap)
    iou = box_iou(first, second)
    assert 0.0 <= iou <= 1.0 and iou == pytest.approx(box_iou(second, first))
    assert box_iou(first, first) == pytest.approx(1.0)


@PROPERTY
@given(items=st.lists(boxes(), min_size=1, max_size=6), mask=st.lists(boxes(), max_size=4))
def test_union_area_is_bounded_and_monotone(items: list[Any], mask: list[Any]) -> None:
    union = union_overlap_area(items)
    assert max(box_area(item) for item in items) - 1e-12 <= union
    assert union <= min(1.0, sum(box_area(item) for item in items)) + 1e-12
    clipped = union_overlap_area(items, mask) if mask else 0.0
    assert 0.0 <= clipped <= union + 1e-12
    # Adding a box never shrinks the union.
    assert union_overlap_area([*items, *mask]) + 1e-12 >= union


@PROPERTY
@given(prop_box=boxes(), kept_box=boxes())
def test_kept_criterion_fails_whenever_a_non_host_object_is_touched(
    prop_box: Any, kept_box: Any
) -> None:
    note = annotation(
        relation=None,
        anchor_host_box=None,
        admissible_regions=[[0.0, 0.0, 1.0, 1.0]],
        protected_boxes=[],
        kept_objects=[{"object_id": "vase", "named": True, "box": list(kept_box)}],
    )
    prop = proposal(relation=None, host_box=None, instance_boxes=[list(prop_box)])
    kept = criteria(prop, note)["kept"]
    assert kept.passed == (box_intersection(prop_box, kept_box) == 0.0)


@pytest.mark.parametrize("bad", [0.0, 1.5, -0.1, float("nan")])
def test_anchor_host_iou_bound_is_required_and_bounded(bad: float) -> None:
    payload = annotation_payload()
    payload["thresholds"]["anchor_host_min_iou"] = bad
    with pytest.raises(ValueError):
        parse_annotation(json.dumps(payload).encode())
    del payload["thresholds"]["anchor_host_min_iou"]
    with pytest.raises(ValueError):
        parse_annotation(json.dumps(payload).encode())


def test_recorded_anchor_host_iou_decides_the_exempt_host() -> None:
    twin = [0.1, 0.5, 0.9, 0.94]
    kept = [
        {"object_id": "table", "named": True, "box": TABLE},
        {"object_id": "tablecloth", "named": False, "box": twin},
    ]
    loose = criteria(proposal(), annotation(kept_objects=kept))["kept"]
    assert loose.measured["anchor_host_candidates"] == 2
    strict = annotation(
        kept_objects=kept,
        thresholds={
            "min_box_area_fraction": 0.001,
            "max_box_area_fraction": 0.25,
            "max_occlusion_fraction": 0.2,
            "anchor_host_min_iou": 0.99,
        },
    )
    tight = criteria(proposal(), strict)["kept"]
    assert tight.measured["anchor_host_candidates"] == 1
