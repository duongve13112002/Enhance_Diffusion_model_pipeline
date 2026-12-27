"""Synthetic free-region planner, SOURCE observation and placement wire checks (R-261)."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

import image_correction
from image_correction.audit_receipt import (
    AuditAnchorObservationCall,
    AuditAnchorPlacementCall,
    ConfiguredAuditIdentity,
    audit_artifact_name,
    audit_receipt_view,
)
from image_correction.audit_service import QwenAuditExecutionReceipt
from image_correction.automatic_placement import (
    AutomaticPlacementError,
    verify_placement_anchor_source,
)
from image_correction.claude_schema import (
    compact_claude_planner_schema,
    project_claude_response_schema,
    simplify_claude_v16_planner_schema,
    validate_claude_schema_budget,
)
from image_correction.contracts import PlannerWireRevision
from image_correction.language_fields import attach_language_record, ledger_relation_readings
from image_correction.observation_audit import (
    ANCHOR_OBSERVE_REVISION,
    ANCHOR_ROLE_PLACEMENT_REVISION,
    AnchorObservationEvidence,
    EditProposal,
    ObservationAuditError,
    PlacementCode,
    PlacementGroup,
    capture_anchor_observation_evidence,
    observation_anchor_ids,
    parse_observations,
    parse_placement_reply,
    render_observation_prompt,
    render_placement_prompt,
    validate_placement,
    verify_anchor_observation_evidence,
)
from image_correction.paths import ProjectPaths
from image_correction.requirement_ledger import (
    ExtractionMethod,
    PlannerAttemptKind,
    RequirementLedger,
    analyse_planner_reply,
    decode_planner_reply,
    ledger_from_planner_payload,
)
from image_correction.requirement_planner import (
    PlannerImage,
    RequirementPlanningInvocation,
    _hold_anchor_roles,
    render_requirement_planner_prompt,
)
from image_correction.reviewed_placement import (
    PendingPlacementEvidence,
    PlacementEdit,
    PlacementObservation,
)
from image_correction.vlm_prompts import ImageManifestEntry
from tests.support.audit_kinds import COMMITTED_AUDIT_NA_KINDS
from tests.support.planner_payload import prompt_envelope
from tests.unit.reviewed_placement_fixtures import placement_fixture
from tests.unit.test_missing_object_placement import LIMITS, _vacant_region_case

ORIGINAL = prompt_envelope("Add a bowl on the empty right area.")
SOURCE = ImageManifestEntry("SOURCE", "source", "f" * 64, 1000, 1000)
ANCHOR_BOX = [560, 450, 960, 900]


def planner_payload(
    wire: PlannerWireRevision = "v15",
    role: str | None = "free_region",
    *,
    relation_change_kind: str = "layout",
) -> dict[str, Any]:
    rows = [
        {"kind": "entity", "change_kind": "object_add", "excerpt": "bowl"},
        {
            "kind": "relation",
            "change_kind": relation_change_kind,
            "excerpt": "on the empty right area",
            "depends_on": [0, 2],
            "negative_target": "none",
            "requested_edit": False,
            "relation_type": "on",
            "relation_anchor": 2,
        },
        {"kind": "entity", "change_kind": "layout", "excerpt": "empty right area"},
    ]
    if role is not None:
        rows[1]["relation_anchor_role"] = role
    non_visual = [{"segment": 0, "excerpt": "Add a"}]
    for row in rows:
        row.update(segment=0, atomic=True, polarity="affirmative")
    if wire == "v16":
        for row, row_role in zip(rows, ("final", "final", "retained"), strict=True):
            row.update(role=row_role, left_context="", right_context="")
        non_visual[0].update(left_context="", right_context="")
    return {
        "contract_version": "6" if wire == "v16" else "5",
        "stage": "requirement_planning",
        "requirements": rows,
        "non_visual": non_visual,
        "coverage_complete": True,
        "source_selectors": [],
    }


def placed_ledger(
    role: str | None = "free_region", *, relation_change_kind: str = "layout"
) -> RequirementLedger:
    payload = decode_planner_reply(
        planner_payload(role=role, relation_change_kind=relation_change_kind),
        "v15",
        anchor_roles=role is not None,
    )
    analysis = analyse_planner_reply(ORIGINAL, payload, edit_instruction=True)
    ledger = ledger_from_planner_payload(
        original=ORIGINAL,
        enhanced=None,
        payload=payload,
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="offline-fixture",
        attempts=(),
        order_verdicts=None,
        edit_instruction=True,
        analysis=analysis,
    )
    return attach_language_record(
        ledger, payload, ORIGINAL, max_quote_characters=256, source_spans=analysis.source_spans
    )


def test_worktree_import() -> None:
    assert (
        Path(image_correction.__file__)
        .resolve()
        .is_relative_to(Path(__file__).resolve().parents[2] / "src")
    )


@pytest.mark.parametrize("wire", ["v15", "v16"])
def test_typed_reading_is_conditional_on_the_planner_request(wire: PlannerWireRevision) -> None:
    with_role = planner_payload(wire)
    without_role = planner_payload(wire, role=None)
    assert (
        decode_planner_reply(with_role, wire, anchor_roles=True)
        .requirements[1]
        .relation_anchor_role
        == "free_region"
    )
    assert decode_planner_reply(without_role, wire).requirements[1].relation_anchor_role is None
    with pytest.raises(ValidationError, match="relation_anchor_role"):
        decode_planner_reply(without_role, wire, anchor_roles=True)
    with pytest.raises(ValidationError, match="relation_anchor_role"):
        decode_planner_reply(with_role, wire)


@given(
    st.one_of(st.booleans(), st.integers(), st.none(), st.text()).filter(
        lambda value: value not in ("free_region", "physical", "uncertain")
    )
)
def test_planner_role_rejects_values_outside_the_closed_enum(value: object) -> None:
    raw = planner_payload()
    raw["requirements"][1]["relation_anchor_role"] = value
    with pytest.raises(ValidationError, match="relation_anchor_role"):
        decode_planner_reply(raw, "v15", anchor_roles=True)


@pytest.mark.parametrize(
    "updates",
    [
        {"relation_type": "above"},
        {"relation_type": None},
        {"relation_anchor": None},
        {"polarity": "unknown"},
        {"relation_anchor": 0},
    ],
)
def test_planner_refuses_an_orphan_role(updates: dict[str, object]) -> None:
    raw = planner_payload()
    raw["requirements"][1].update(updates)
    with pytest.raises(ValidationError, match="relation_anchor_role"):
        decode_planner_reply(raw, "v15", anchor_roles=True)


def test_repair_cannot_change_or_supply_an_anchor_vote() -> None:
    initial = placed_ledger()
    physical = placed_ledger("physical")
    assert initial.sha256 != physical.sha256
    assert _hold_anchor_roles(initial, initial) == (initial, False)
    repaired, changed = _hold_anchor_roles(physical, initial)
    assert changed
    assert all(item.anchor_role is None for item in ledger_relation_readings(repaired).values())
    repaired, changed = _hold_anchor_roles(initial, placed_ledger(None))
    assert not changed
    assert all(item.anchor_role is None for item in ledger_relation_readings(repaired).values())


@pytest.mark.parametrize("wire", ["v15", "v16"])
@pytest.mark.parametrize("retag", [False, True])
def test_revision_and_claude_projection_for_edit_anchor_roles(
    wire: PlannerWireRevision, retag: bool
) -> None:
    invocation = RequirementPlanningInvocation(
        request_id="anchor-test",
        original_prompt=ORIGINAL,
        enhanced_prompt=None,
        source_image=PlannerImage(
            image_id=SOURCE.image_id,
            label=SOURCE.label,
            media_type="image/png",
            width=SOURCE.width,
            height=SOURCE.height,
            sha256=hashlib.sha256(b"synthetic source").hexdigest(),
            data=b"synthetic source",
        ),
        edit_instruction=True,
        allow_cloud=False,
    )
    kwargs: dict[str, Any] = {
        "attempt": PlannerAttemptKind.REPAIR if retag else PlannerAttemptKind.NORMAL,
        "previous_content": "{}" if retag else None,
        "include_source_image": False,
        "language_fields": True,
        "count_noun": True,
        "relation": True,
        "operation_retag_allowed": retag,
        "wire_revision": wire,
    }
    new = render_requirement_planner_prompt(invocation, **kwargs)
    old = render_requirement_planner_prompt(invocation, anchor_roles=False, **kwargs)
    expected = "V61" if wire == "v16" else "V60"
    assert new.prompt_revision == f"REQUIREMENT_LEDGER_{'RETAG_REPAIR_' if retag else ''}{expected}"
    assert new.anchor_roles and not old.anchor_roles
    assert json.loads(new.user_text)["output_schema_revision"] == (
        "requirement-planner-wire-v16.2" if wire == "v16" else "requirement-planner-wire-v15.1"
    )
    assert "relation_anchor_role" not in old.user_text
    projected = project_claude_response_schema(new.response_schema)
    if wire == "v16":
        simplify_claude_v16_planner_schema(projected)
    else:
        compact_claude_planner_schema(projected)
    validate_claude_schema_budget(projected)
    fields = projected["properties"]["requirements"]["items"]["properties"]
    assert fields["relation_anchor_role"]["type"] == "string"
    assert (
        old.sha256
        == {
            ("v15", False): "bab458eb1a8a755424db0ff28076937ba59073cf9839723ab9f0c82221a0fe10",
            ("v16", False): "4607b39ff4039b598096a58c3c9616d671cd8e2b3b1bcd3bd68996a62c0c78e8",
            ("v15", True): "9df03252e2a36d3e4e5e8b5646629f82d19271f41a518323d43cf66f5f375b3b",
            ("v16", True): "d4b0a6b5c09449649d8f96642ddb7319a222701b149b6c8aad71d1475dace083",
        }[(wire, retag)]
    )


def observation_reply(ledger: RequirementLedger) -> tuple[Any, dict[str, Any]]:
    prompt, schema = render_observation_prompt(
        ledger=ledger,
        original_prompt=ORIGINAL.raw_content,
        source=SOURCE,
        not_applicable_kinds=COMMITTED_AUDIT_NA_KINDS,
    )
    payload = {}
    for key, row in schema["properties"].items():
        payload[key] = {
            "requirement": row["properties"]["requirement"]["const"],
            "evidence": "Identified in the source image",
            "answer": "yes - clearly shown",
        }
        if "anchor_observation" in row["required"]:
            payload[key]["anchor_observation"] = {
                "role": "vacant_region",
                "box_xyxy_1000": ANCHOR_BOX,
            }
    return prompt, payload


@pytest.mark.parametrize("role", ["free_region", "physical", "uncertain"])
def test_source_observation_has_independent_roles_and_bound_coordinates(role: str) -> None:
    ledger = placed_ledger(role)
    (anchor_id,) = observation_anchor_ids(ledger)
    prompt, payload = observation_reply(ledger)
    rendered = json.loads(prompt.user_text)
    assert rendered["protocol_revision"] == ANCHOR_OBSERVE_REVISION
    assert rendered["placement_anchor_ids"] == [anchor_id]
    assert "relation_anchor_role" not in prompt.user_text
    verdicts = parse_observations(
        ledger,
        payload,
        not_applicable_kinds=COMMITTED_AUDIT_NA_KINDS,
        anchor_source_sha256=SOURCE.sha256,
    )
    (witness,) = (row.anchor_observation for row in verdicts if row.anchor_observation is not None)
    assert (witness.requirement_id, witness.role, witness.box) == (
        anchor_id,
        "vacant_region",
        tuple(ANCHOR_BOX),
    )
    assert (witness.source_sha256, witness.ledger_sha256) == (SOURCE.sha256, ledger.sha256)
    with pytest.raises(ObservationAuditError):
        parse_observations(ledger, payload, not_applicable_kinds=COMMITTED_AUDIT_NA_KINDS)


@pytest.mark.parametrize(
    "role, box",
    [
        ("vacant_region", [True, 10, 20, 20]),
        ("vacant_region", [0.0, 10, 20, 20]),
        ("vacant_region", [0, 10, 20]),
        ("vacant_region", [10, 10, 10, 20]),
        ("vacant_region", [0, 10, 20, 1001]),
        ("occupied", [0, 10, 20, 20]),
        ("free_region", []),
    ],
)
def test_source_observation_refuses_malformed_role_or_grid(role: str, box: list[Any]) -> None:
    ledger = placed_ledger()
    _, payload = observation_reply(ledger)
    row = next(item for item in payload.values() if "anchor_observation" in item)
    row["anchor_observation"] = {"role": role, "box_xyxy_1000": box}
    with pytest.raises((ObservationAuditError, ValidationError)):
        parse_observations(
            ledger,
            payload,
            not_applicable_kinds=COMMITTED_AUDIT_NA_KINDS,
            anchor_source_sha256=SOURCE.sha256,
        )


def test_placement_v13_binds_role_without_exposing_other_votes() -> None:
    ledger = placed_ledger()
    (anchor_id,) = observation_anchor_ids(ledger)
    anchor = next(i for i, row in enumerate(ledger.requirements) if row.id == anchor_id)
    subject = next(i for i, row in enumerate(ledger.requirements) if row.text == "bowl")
    group = PlacementGroup(
        0,
        "bowl",
        (subject,),
        (anchor,),
        (),
        "on",
        ledger.requirements[anchor].text,
        (anchor,),
        anchor_id,
    )
    _, observed = observation_reply(ledger)
    verdicts = parse_observations(
        ledger,
        observed,
        not_applicable_kinds=COMMITTED_AUDIT_NA_KINDS,
        anchor_source_sha256=SOURCE.sha256,
    )
    proposals = {subject: EditProposal("add_missing_object", "bowl", None, "Place the bowl.")}
    prompt, schema = render_placement_prompt(
        ledger=ledger,
        verdicts=verdicts,
        proposals=proposals,
        group=group,
        limits=LIMITS,
        original_prompt=ORIGINAL.raw_content,
        source=SOURCE,
    )
    assert json.loads(prompt.user_text)["protocol_revision"] == ANCHOR_ROLE_PLACEMENT_REVISION
    assert "role" in schema["properties"]["anchor"]["required"]
    assert "box_xyxy_1000" not in prompt.user_text
    assert "vacant_region" not in prompt.system_text + prompt.user_text
    assert "Place the bowl." not in prompt.user_text
    assert len(prompt.system_text + prompt.user_text) == 5765
    raw = {
        "object": "bowl",
        "count_form": "unquantified",
        "count_value": 1,
        "count_span": "bowl",
        "existing_boxes": [],
        "visible_count": 0,
        "scene_objects": [],
        "anchor": {
            "name": group.anchor_name,
            "relation": "on",
            "keep_item": "k0",
            "box": ANCHOR_BOX,
        },
        "keep": {"k0": {"item": group.anchor_name, "boxes": [ANCHOR_BOX]}},
        "new_boxes": [[600, 520, 900, 700]],
        "status": "proposed",
    }
    with pytest.raises(ValidationError, match=r"anchor\.role"):
        parse_placement_reply(ledger, group, LIMITS, raw)
    for invalid in ("vacant_region", ["free_region"], None):
        raw["anchor"]["role"] = invalid
        with pytest.raises(ValidationError, match=r"anchor\.role"):
            parse_placement_reply(ledger, group, LIMITS, raw)
    raw["anchor"]["role"] = "free_region"
    parsed = parse_placement_reply(ledger, group, LIMITS, raw)
    assert parsed.anchor is not None
    assert parsed.anchor.role == "free_region" and parsed.anchor.grid_box == tuple(ANCHOR_BOX)
    assert parsed.new_grid_boxes == ((600, 520, 900, 700),)
    with pytest.raises(ValidationError, match=r"anchor\.role"):
        parse_placement_reply(ledger, group, LIMITS, raw, anchor_roles=False)

    legacy = placed_ledger(None)
    legacy_observe, old_payload = observation_reply(legacy)
    old_verdicts = parse_observations(
        legacy,
        old_payload,
        not_applicable_kinds=COMMITTED_AUDIT_NA_KINDS,
    )
    legacy_place, _ = render_placement_prompt(
        ledger=legacy,
        verdicts=old_verdicts,
        proposals=proposals,
        group=group,
        limits=LIMITS,
        original_prompt=ORIGINAL.raw_content,
        source=SOURCE,
    )
    for old, digest in (
        (legacy_observe, "b5a6a3e52877db59beadebd93715f89313d89dc3486ccaabb60d1b179a4b5920"),
        (legacy_place, "9ee39dec143c19e9c2b69730b71f8f72c29a8caefdf7578282aab20002fc0522"),
    ):
        assert (
            hashlib.sha256((old.system_text + "\n" + old.user_text).encode()).hexdigest() == digest
        )
    assert legacy.sha256 == "11d854027d187f2c7c4a9f142da2b7df6f37e874a35c5b5b23898dc05a9c8b03"
    del raw["anchor"]["role"]
    legacy_reply = parse_placement_reply(legacy, group, LIMITS, raw)
    legacy_result = validate_placement(
        legacy,
        group,
        legacy_reply,
        replace(LIMITS, max_occlusion_fraction=0.2),
        original_prompt=ORIGINAL.raw_content,
    )
    assert legacy_result.code is PlacementCode.OCCLUSION_EXCEEDED


def test_anchor_evidence_replay_requires_the_original_reply_and_matching_receipt() -> None:
    ledger = placed_ledger()
    _, payload = observation_reply(ledger)
    raw = json.dumps(payload).encode()
    digest = hashlib.sha256(raw).hexdigest()
    verdicts = parse_observations(
        ledger,
        payload,
        not_applicable_kinds=COMMITTED_AUDIT_NA_KINDS,
        anchor_source_sha256=SOURCE.sha256,
    )
    evidence = capture_anchor_observation_evidence(
        verdicts,
        source_sha256=SOURCE.sha256,
        ledger_sha256=ledger.sha256,
        observation_reply_sha256=digest,
    )
    assert evidence is not None
    assert AnchorObservationEvidence.model_validate_json(evidence.model_dump_json()) == evidence
    receipt = QwenAuditExecutionReceipt(
        request_id="anchor-test",
        source_sha256=SOURCE.sha256,
        original_prompt_sha256=ledger.original_prompt_sha256,
        plan_sha256="b" * 64,
        model_id="fixture",
        response_stage="audit_plan",
        response_sha256="a" * 64,
        response_artifact_relative_path="runs/anchor/vlm/audit_plan-03-aaaaaaaaaaaaaaaa.txt",
        anchor_observation=AuditAnchorObservationCall(
            prompt_revision=ANCHOR_OBSERVE_REVISION,
            ledger_sha256=ledger.sha256,
            response_sha256=digest,
            response_artifact_relative_path=f"runs/anchor/vlm/audit_plan-01-{digest[:16]}.txt",
            placement_calls=(
                AuditAnchorPlacementCall(
                    prompt_revision=ANCHOR_ROLE_PLACEMENT_REVISION,
                    response_call_index=3,
                    response_sha256="a" * 64,
                    response_artifact_relative_path="runs/anchor/vlm/audit_plan-03-aaaaaaaaaaaaaaaa.txt",
                ),
            ),
        ),
    )

    def verify(
        stored: AnchorObservationEvidence, receipt_value: QwenAuditExecutionReceipt, data: bytes
    ):
        return verify_anchor_observation_evidence(
            stored,
            ledger,
            audit_receipt_view(receipt_value),
            data,
            not_applicable_kinds=COMMITTED_AUDIT_NA_KINDS,
            reference_comparison=False,
            max_response_bytes=len(data),
        )

    assert verify(evidence, receipt, raw) == tuple(
        row.anchor_observation for row in verdicts if row.anchor_observation is not None
    )
    for altered, receipt_value, data in (
        (evidence, receipt, raw + b" "),
        (evidence, receipt.model_copy(update={"anchor_observation": None}), raw),
        (evidence.model_copy(update={"source_sha256": "e" * 64}), receipt, raw),
        (evidence.model_copy(update={"ledger_sha256": "d" * 64}), receipt, raw),
        (
            evidence.model_copy(
                update={
                    "observations": (
                        evidence.observations[0].model_copy(
                            update={
                                "box_xyxy_1000": (0, 0, 1000, 1000),
                            }
                        ),
                    ),
                }
            ),
            receipt,
            raw,
        ),
    ):
        with pytest.raises(ObservationAuditError):
            verify(altered, receipt_value, data)


def test_automatic_anchor_replay_checks_original_files_and_call_revision(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ledger, group, placement, _ = _vacant_region_case()
    _, observed = observation_reply(ledger)
    original_observation = json.dumps(observed).encode()
    original_placement = json.dumps(placement).encode()
    observation_sha256 = hashlib.sha256(original_observation).hexdigest()
    placement_sha256 = hashlib.sha256(original_placement).hexdigest()
    observation_file = "runs/anchor/vlm/" + audit_artifact_name("audit_plan", 1, observation_sha256)
    placement_file = "runs/anchor/vlm/" + audit_artifact_name("audit_plan", 3, placement_sha256)
    (project_tmp / "runs/anchor/vlm").mkdir(parents=True)
    (project_tmp / observation_file).write_bytes(original_observation)
    (project_tmp / placement_file).write_bytes(original_placement)
    verdicts = parse_observations(
        ledger,
        observed,
        not_applicable_kinds=COMMITTED_AUDIT_NA_KINDS,
        anchor_source_sha256=SOURCE.sha256,
    )
    stored = capture_anchor_observation_evidence(
        verdicts,
        source_sha256=SOURCE.sha256,
        ledger_sha256=ledger.sha256,
        observation_reply_sha256=observation_sha256,
    )
    evidence = PendingPlacementEvidence(
        observations=tuple(
            PlacementObservation(
                status=item.status,
                observation_type=item.observation_type,
                evidence=item.evidence,
            )
            for item in verdicts
        ),
        edits=(
            PlacementEdit(
                index=group.indices[0],
                scope="add_missing_object",
                target="bowl",
                operation=None,
                instruction="Place the bowl.",
            ),
        ),
        reply_payload=placement,
        candidate_plan_payload={},
        anchor_observation_evidence=stored,
    )
    request = placement_fixture("A3").proposal.parent_request.model_copy(
        update={
            "output_dir": "runs/anchor",
            "source_sha256": SOURCE.sha256,
            "original_prompt": ORIGINAL.raw_content,
        }
    )
    receipt = QwenAuditExecutionReceipt(
        request_id=request.request_id,
        source_sha256=SOURCE.sha256,
        original_prompt_sha256=ledger.original_prompt_sha256,
        plan_sha256="b" * 64,
        model_id="fixture",
        response_stage="audit_plan",
        response_sha256=placement_sha256,
        response_artifact_relative_path=placement_file,
        anchor_observation=AuditAnchorObservationCall(
            prompt_revision=ANCHOR_OBSERVE_REVISION,
            ledger_sha256=ledger.sha256,
            response_sha256=observation_sha256,
            response_artifact_relative_path=observation_file,
            placement_calls=(
                AuditAnchorPlacementCall(
                    prompt_revision=ANCHOR_ROLE_PLACEMENT_REVISION,
                    response_call_index=3,
                    response_sha256=placement_sha256,
                    response_artifact_relative_path=placement_file,
                ),
            ),
        ),
    )
    resolved = SimpleNamespace(
        settings=SimpleNamespace(
            requirement_planner=SimpleNamespace(
                audit_not_applicable_kinds=COMMITTED_AUDIT_NA_KINDS
            ),
        ),
        project_paths=ProjectPaths(project_tmp),
    )
    monkeypatch.setattr(
        "image_correction.automatic_placement.configured_audit_identity",
        lambda _: ConfiguredAuditIdentity("local", "local_live", "fixture", 65_536),
    )
    planned = json.dumps(
        {
            "status": "needs_review",
            "placement_receipt": receipt.model_dump(mode="json"),
        }
    ).encode()
    proved = verify_placement_anchor_source(
        resolved,
        request,
        ledger,
        evidence,
        receipt.plan_sha256,
        planned,
    )
    assert proved is not None
    assert proved.placement_revisions == (ANCHOR_ROLE_PLACEMENT_REVISION,)
    limits = replace(LIMITS, max_occlusion_fraction=0.2)
    reply = parse_placement_reply(ledger, group, limits, placement)
    assert (
        validate_placement(
            ledger,
            group,
            reply,
            limits,
            original_prompt=ORIGINAL.raw_content,
        ).code
        is PlacementCode.OCCLUSION_EXCEEDED
    )
    assert (
        validate_placement(
            ledger,
            group,
            reply,
            limits,
            original_prompt=ORIGINAL.raw_content,
            anchor_observations=proved.observations,
            source_sha256=SOURCE.sha256,
        ).code
        is None
    )
    altered = evidence.model_copy(
        update={
            "reply_payload": {**placement, "new_boxes": [[600, 520, 899, 700]]},
        }
    )
    with pytest.raises(AutomaticPlacementError):
        verify_placement_anchor_source(
            resolved, request, ledger, altered, receipt.plan_sha256, planned
        )
    (project_tmp / observation_file).write_bytes(original_observation + b" ")
    with pytest.raises(AutomaticPlacementError):
        verify_placement_anchor_source(
            resolved, request, ledger, evidence, receipt.plan_sha256, planned
        )
