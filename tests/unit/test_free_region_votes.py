"""Offline regression tests for free-region vote isolation and replay (R-261)."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import image_correction
from image_correction import automatic_placement as ap
from image_correction.audit_receipt import (
    AuditExecutionReceiptV2,
    ConfiguredAuditIdentity,
    verify_audit_receipt,
)
from image_correction.audit_service import (
    UNGATED_CHANGE_KINDS,
    AuditInvocation,
    execution_audit_receipt,
)
from image_correction.auto_reference_evidence import (
    AUTO_REFERENCE_EVIDENCE_VERSION,
    AutoReferenceEvidence,
)
from image_correction.language_fields import attach_language_record
from image_correction.observation_audit import (
    AnchorObservation,
    PlacementCode,
    PlacementGroup,
    _placement_keep_indices,
    _placement_negative_indices,
    observation_anchor_ids,
    parse_placement_reply,
    validate_placement,
)
from image_correction.paths import ProjectPaths
from image_correction.requirement_ledger import (
    ExtractionMethod,
    RequirementKind,
    RequirementLedger,
    analyse_planner_reply,
    decode_planner_reply,
    ledger_from_planner_payload,
)
from image_correction.reviewed_placement import PendingPlacementEvidence
from tests.integration.test_qwen_audit_service import request_and_source
from tests.support.audit_kinds import COMMITTED_AUDIT_NA_KINDS
from tests.support.count_model_context import explicit_count_models  # noqa: F401
from tests.support.free_region_fixtures import ANCHOR_BOX, ORIGINAL, SOURCE, planner_payload
from tests.support.network_guard import no_network  # noqa: F401
from tests.support.planner_payload import prompt_envelope
from tests.unit import test_cloud_audit_features as cloud
from tests.unit import test_missing_object_placement as placement
from tests.unit.audit_provider_rig import PROVIDERS, cloud_invocation
from tests.unit.reviewed_placement_fixtures import placement_fixture
from tests.unit.test_automatic_add_selection import LIMITS as AUTO_LIMITS
from tests.unit.test_free_region_wire import observation_reply
from tests.unit.test_observation_audit import ScriptedTransport

pytestmark = [
    pytest.mark.usefixtures("no_network"),
    pytest.mark.usefixtures("explicit_count_models"),
]

OCCLUSION_CAP = 0.2
X01_BOX = (600, 520, 900, 700)
VOTE_LIMITS = replace(placement.LIMITS, max_occlusion_fraction=OCCLUSION_CAP)
type CloudReplay = tuple[
    dict[str, Any], Callable[[dict[str, Any]], ap.DerivedSelection], ConfiguredAuditIdentity, str
]


def test_worktree_import() -> None:
    assert (
        Path(image_correction.__file__)
        .resolve()
        .is_relative_to(Path(__file__).resolve().parents[2] / "src")
    )


def test_source_only_audit_and_automatic_replay_agree_on_x01_geometry(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ledger, group, wire, _ = placement._vacant_region_case(relation_change_kind="object_add")
    _, observed = observation_reply(ledger)
    subject = ledger.requirements[group.indices[0]]
    draft = {}
    for index, requirement in enumerate(ledger.requirements):
        if requirement.kind is RequirementKind.RELATION or requirement.id == subject.id:
            observed[f"r{index}"]["answer"] = "no - missing"
            draft[f"r{index}"] = {
                "requirement": requirement.text,
                "instruction": "Place the bowl in the requested position.",
                "action": "add_missing_object",
                "target": "bowl",
                "target_requirement_id": subject.id,
            }
    transport = ScriptedTransport([json.dumps(observed), json.dumps(draft), json.dumps(wire)])
    request, source = request_and_source(project_tmp, "free-region-x01")
    request = request.model_copy(
        update={
            "original_prompt": ORIGINAL.raw_content,
            "enhanced_prompt": None,
            "policy": placement.reviewed(max_extra_vlm_calls=1),
        }
    )
    execution = placement._service(
        project_tmp,
        transport,
        replace(
            placement.LIMITS,
            max_occlusion_fraction=0.2,
            automatic=True,
            planning_budget_seconds=120.0,
        ),
    ).audit(
        AuditInvocation(
            request=request,
            source_image=source,
            change_kind_ceiling=UNGATED_CHANGE_KINDS,
            trusted_requirement_ledger=ledger,
        )
    )
    assert len(transport.calls) == 3
    assert execution.review_reason_codes == (PlacementCode.NOT_PERMITTED.value,)
    proposal = execution.placement_proposal
    receipt = execution.qwen_live_receipt
    assert proposal is not None and receipt is not None and receipt.anchor_observation is not None
    evidence = PendingPlacementEvidence.from_execution(proposal)
    planning_bytes = json.dumps(
        {
            "status": "needs_review",
            "placement_receipt": receipt.model_dump(mode="json"),
        }
    ).encode()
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
        lambda _: ConfiguredAuditIdentity("local", "local_live", receipt.model_id, 65_536),
    )
    replay = ap.verify_placement_anchor_source(
        resolved,
        request,
        ledger,
        evidence,
        receipt.plan_sha256,
        planning_bytes,
    )
    profile = placement_fixture("A3").proposal.placement_settings.model_copy(
        update={"max_occlusion_fraction": 0.2}
    )
    derived = ap.derive_selection(
        request=request,
        ledger=ledger,
        evidence=evidence,
        stopped_plan_sha256=receipt.plan_sha256,
        planning=profile,
        guard=None,
        limits=AUTO_LIMITS,
        anchor_replay=replay,
    )
    assert derived.boxes == ((600, 520, 900, 700),)


@pytest.fixture(params=PROVIDERS)
def cloud_replay(
    request: pytest.FixtureRequest, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> CloudReplay:
    provider = request.param
    ledger, group, wire, _ = placement._vacant_region_case(relation_change_kind="object_add")
    _, observed = observation_reply(ledger)
    subject = ledger.requirements[group.indices[0]]
    draft: dict[str, Any] = {}
    for index, row in enumerate(ledger.requirements):
        if row.kind is RequirementKind.RELATION or row.id == subject.id:
            observed[f"r{index}"]["answer"] = "no - missing"
            draft[f"r{index}"] = {
                "requirement": row.text,
                "instruction": "Place the bowl in the requested position.",
                "action": "add_missing_object",
                "target": "bowl",
                "target_requirement_id": subject.id,
            }
    invoked = cloud._with(
        cloud_invocation(project_tmp),
        prompt=ORIGINAL.raw_content,
        ledger=ledger,
        policy=placement.reviewed(max_extra_vlm_calls=1),
    )
    invoked = replace(invoked, request=invoked.request.model_copy(update={"enhanced_prompt": None}))
    audit = cloud.build(
        provider,
        project_tmp,
        invoked,
        [json.dumps(observed), json.dumps(draft), json.dumps(wire)],
        placement=replace(VOTE_LIMITS, automatic=True, planning_budget_seconds=120.0),
    )
    execution = audit.service.audit(invoked)
    assert len(audit.sdk_calls()) == 3
    assert execution.placement_proposal is not None
    receipt = execution_audit_receipt(execution)
    assert isinstance(receipt, AuditExecutionReceiptV2)
    assert receipt.provider_id == provider
    assert receipt.anchor_observation is not None
    evidence = PendingPlacementEvidence.from_execution(execution.placement_proposal)
    assert evidence.anchor_observation_evidence is not None

    identity = cloud.identity(audit)
    monkeypatch.setattr(ap, "configured_audit_identity", lambda _: identity)
    resolved = SimpleNamespace(
        settings=SimpleNamespace(
            requirement_planner=SimpleNamespace(audit_not_applicable_kinds=COMMITTED_AUDIT_NA_KINDS)
        ),
        project_paths=ProjectPaths(project_tmp),
    )
    planning = placement_fixture("A3").proposal.placement_settings.model_copy(
        update={"max_occlusion_fraction": OCCLUSION_CAP}
    )

    def replay(raw: dict[str, Any]) -> ap.DerivedSelection:
        anchor_replay = ap.verify_placement_anchor_source(
            resolved,
            invoked.request,
            ledger,
            evidence,
            receipt.plan_sha256,
            json.dumps(raw).encode(),
        )
        return ap.derive_selection(
            request=invoked.request,
            ledger=ledger,
            evidence=evidence,
            stopped_plan_sha256=receipt.plan_sha256,
            planning=planning,
            guard=None,
            limits=AUTO_LIMITS,
            anchor_replay=anchor_replay,
        )

    raw = {"status": "needs_review", "placement_receipt": receipt.model_dump(mode="json")}
    return raw, replay, identity, invoked.request.output_dir


def test_cloud_v2_receipt_replays_anchor_observation(cloud_replay: CloudReplay) -> None:
    raw, replay, _, _ = cloud_replay
    assert replay(raw).boxes == (X01_BOX,)


@pytest.mark.parametrize(
    "change", ["missing_anchor", "foreign_job", "changed_reply", "doubled_call"]
)
def test_cloud_anchor_replay_refuses_invalid_provenance(
    cloud_replay: CloudReplay, project_tmp: Path, change: str
) -> None:
    raw, replay, _, _ = cloud_replay
    receipt = raw["placement_receipt"]
    anchor = receipt["anchor_observation"]
    if change == "missing_anchor":
        del receipt["anchor_observation"]
    elif change == "foreign_job":
        receipt["request_id"] = "other-job"
    elif change == "changed_reply":
        path = project_tmp / anchor["response_artifact_relative_path"]
        path.write_bytes(path.read_bytes() + b" ")
    else:
        calls = anchor["placement_calls"]
        calls.insert(0, dict(calls[0]))
    with pytest.raises(ap.AutomaticPlacementError) as refused:
        replay(raw)
    assert refused.value.reason_code == "automatic_add_proposal_invalid"


def test_cloud_anchor_replay_refuses_coherently_rehashed_source(
    cloud_replay: CloudReplay, project_tmp: Path
) -> None:
    raw, replay, identity, output_dir = cloud_replay
    receipt = raw["placement_receipt"]
    anchor = receipt["anchor_observation"]
    relative = anchor["response_artifact_relative_path"]
    source_call = next(
        call for call in receipt["calls"] if call["response_artifact_relative_path"] == relative
    )
    path = project_tmp / relative
    payload = json.loads(path.read_bytes())
    row = next(item for item in payload.values() if "anchor_observation" in item)
    row["anchor_observation"]["box_xyxy_1000"][0] -= 1
    data = json.dumps(payload).encode()
    digest = hashlib.sha256(data).hexdigest()
    changed_relative = relative.replace(anchor["response_sha256"][:16], digest[:16])
    (project_tmp / changed_relative).write_bytes(data)
    for record in (anchor, source_call):
        record.update(response_sha256=digest, response_artifact_relative_path=changed_relative)

    # The rewritten reply and both receipt records agree. The stopped evidence still binds
    # the original reply, which must prevent the replacement from gaining authority.
    parsed = AuditExecutionReceiptV2.model_validate(receipt)
    verify_audit_receipt(ProjectPaths(project_tmp), parsed, output_dir, expected=identity)
    with pytest.raises(ap.AutomaticPlacementError) as refused:
        replay(raw)
    assert refused.value.reason_code == "automatic_add_proposal_invalid"


def test_known_limit_auto_reference_stage_keeps_strict_occlusion_cap(
    cloud_replay: CloudReplay,
) -> None:
    raw, replay, _, _ = cloud_replay
    assert replay(raw).boxes == (X01_BOX,)
    stage = AutoReferenceEvidence(
        schema_version=AUTO_REFERENCE_EVIDENCE_VERSION,
        trigger="on_vlm_mismatch",
        ledger_sha256=raw["placement_receipt"]["anchor_observation"]["ledger_sha256"],
        destination="local",
        keywords=(),
        excluded=(),
        audit_calls=0,
        cap_reasons=(),
    )
    raw["auto_references"] = stage.model_dump(mode="json")
    with pytest.raises(ap.AutomaticPlacementError) as refused:
        replay(raw)
    assert refused.value.reason_code == "automatic_add_occlusion_exceeded"


@pytest.mark.parametrize(
    "change", ["second_keep", "duplicate_keep", "duplicate_witness", "foreign_ledger"]
)
def test_anchor_exemption_requires_one_keep_and_one_owned_witness(change: str) -> None:
    ledger, group, wire, witness = placement._vacant_region_case()
    witnesses = (witness,)
    if change == "second_keep":
        wire["keep"]["k0"]["boxes"].append([100, 100, 200, 300])
    elif change == "duplicate_keep":
        wire["keep"]["k0"]["boxes"].append(ANCHOR_BOX.copy())
    elif change == "duplicate_witness":
        witnesses = (witness, witness)
    else:
        other_ledger, _, _, _ = placement._vacant_region_case("physical")
        assert other_ledger.sha256 != ledger.sha256
        witnesses = (replace(witness, ledger_sha256=other_ledger.sha256),)
    result = validate_placement(
        ledger,
        group,
        parse_placement_reply(ledger, group, VOTE_LIMITS, wire),
        VOTE_LIMITS,
        original_prompt=ORIGINAL.raw_content,
        anchor_observations=witnesses,
        source_sha256=witness.source_sha256,
    )
    assert result.code is PlacementCode.OCCLUSION_EXCEEDED


TWO_ADD_PROMPT = prompt_envelope(
    "Add a bowl on the empty right area and a cup on the empty left area."
)
LEFT_BOX = (40, 450, 440, 900)
CUP_BOX = (80, 520, 380, 700)


def _two_add_ledger(left_role: str) -> RequirementLedger:
    raw = planner_payload()
    added, relation, anchor = planner_payload(role=left_role)["requirements"]
    added["excerpt"] = "cup"
    relation.update(excerpt="on the empty left area", depends_on=[3, 5], relation_anchor=5)
    anchor["excerpt"] = "empty left area"
    raw["requirements"].extend((added, relation, anchor))
    raw["non_visual"].append({"segment": 0, "excerpt": "and a"})
    payload = decode_planner_reply(raw, "v15", anchor_roles=True)
    analysis = analyse_planner_reply(TWO_ADD_PROMPT, payload, edit_instruction=True)
    ledger = ledger_from_planner_payload(
        original=TWO_ADD_PROMPT,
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
        ledger,
        payload,
        TWO_ADD_PROMPT,
        max_quote_characters=256,
        source_spans=analysis.source_spans,
    )


@pytest.mark.parametrize(
    ("case", "expected"),
    [
        ("bound", (None, None)),
        ("swapped", (PlacementCode.OCCLUSION_EXCEEDED, PlacementCode.OCCLUSION_EXCEEDED)),
        ("left_occupied", (None, PlacementCode.OCCLUSION_EXCEEDED)),
        ("left_physical", (None, PlacementCode.OCCLUSION_EXCEEDED)),
        ("borrowed_anchor", (PlacementCode.OCCLUSION_EXCEEDED, None)),
    ],
)
def test_two_added_objects_cannot_exchange_anchor_votes(
    case: str, expected: tuple[PlacementCode | None, PlacementCode | None]
) -> None:
    ledger = _two_add_ledger("physical" if case == "left_physical" else "free_region")
    rows = ledger.requirements
    indices = {item.text: index for index, item in enumerate(rows)}
    right = indices["empty right area"]
    left = indices["empty left area"]
    regions = {right: tuple(ANCHOR_BOX), left: LEFT_BOX}
    assert set(observation_anchor_ids(ledger)) == {rows[right].id, rows[left].id}
    right_box, left_box = (
        (LEFT_BOX, regions[right]) if case == "swapped" else (regions[right], LEFT_BOX)
    )
    witnesses = (
        AnchorObservation(rows[right].id, "vacant_region", right_box, SOURCE.sha256, ledger.sha256),
        AnchorObservation(
            rows[left].id,
            "occupied" if case == "left_occupied" else "vacant_region",
            None if case == "left_occupied" else left_box,
            SOURCE.sha256,
            ledger.sha256,
        ),
    )
    for slot, (noun, anchor, footprint, code) in enumerate(
        (("bowl", right, X01_BOX, expected[0]), ("cup", left, CUP_BOX, expected[1]))
    ):
        added = indices[noun]
        keeps = _placement_keep_indices(ledger, (added,))
        shown = dict(regions)
        if case == "borrowed_anchor" and anchor == right:
            # Keep the left region as a separate SOURCE witness, but propose its geometry
            # under the right anchor's ID. The geometry alone cannot lend the left vote.
            shown = {right: LEFT_BOX}
            footprint = CUP_BOX
        group = PlacementGroup(
            slot,
            noun,
            (added,),
            keeps,
            _placement_negative_indices(ledger),
            "on",
            rows[anchor].text,
            tuple(index for index in keeps if index in shown),
            rows[anchor].id,
        )
        _, _, wire, _ = placement._vacant_region_case()
        wire.update(
            object=noun,
            count_span=noun,
            new_boxes=[list(footprint)],
            keep={
                f"k{index}": {
                    "item": rows[keep].text,
                    "boxes": [list(shown[keep])] if keep in shown else [],
                }
                for index, keep in enumerate(keeps)
            },
        )
        wire["anchor"].update(
            name=rows[anchor].text,
            box=list(shown[anchor]),
            keep_item=f"k{keeps.index(anchor)}",
        )
        result = validate_placement(
            ledger,
            group,
            parse_placement_reply(ledger, group, VOTE_LIMITS, wire),
            VOTE_LIMITS,
            original_prompt=TWO_ADD_PROMPT.raw_content,
            anchor_observations=witnesses,
            source_sha256=SOURCE.sha256,
        )
        assert result.code is code
