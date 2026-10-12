"""Decision 282b: one automatic ADD audit places several object kinds (``count_reading``).

Every placement reply here is a labelled CPU double of the placement VLM; nothing here is
live VLM, SAM or editor evidence.
"""

from __future__ import annotations

import json
from dataclasses import asdict, replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.add_counts import CountForm, CountReading
from image_correction.audit_plan import AuditPlanValidationContext, PlacementPlanData
from image_correction.audit_service import QwenAuditService
from image_correction.automatic_placement import (
    REASON_BOXES_OVERLAP,
    REASON_PROPOSAL_INVALID,
    AutomaticPlacementError,
    AutomaticPlacementKind,
    decode_record,
    derive_selection,
    encode_record,
)
from image_correction.config import PlacementPlanningSettings
from image_correction.contracts import ImageSize
from image_correction.observation_audit import (
    MAX_PLACEMENT_GROUPS,
    PLACEMENT_COORDINATE_SCALE,
    PlacementCode,
    PlacementDecision,
    PlacementLimits,
    PlacementProposalEvidence,
    assemble_audit_plan,
    finalize_placements,
    parse_placement_reply,
    placement_proposal_groups,
    render_placement_prompt,
    validate_placement,
)
from image_correction.paths import ProjectPaths
from image_correction.qwen_client import QwenClientError
from image_correction.reviewed_placement import PendingPlacementEvidence, revalidate_proposal
from image_correction.vlm_prompts import VlmPromptRenderer
from tests.unit import test_missing_object_placement as c2
from tests.unit.reviewed_placement_fixtures import TEST_GUARD, placement_fixture
from tests.unit.test_automatic_add_record import automatic_job, stored_record
from tests.unit.test_fix282_count_reading import AUTOMATIC, READING, reading_reply

MULTI = replace(READING, max_placements_per_audit=3)
CLOSED_MULTI = replace(MULTI, count_reading=False, max_context_bytes=None)
ITEMS = [("entity", "add 2 cups"), ("entity", "add a bowl")]
TARGETS = {0: "cups", 1: "bowl"}
# Each kind lists the other kind's requirement as a keep item; it is not visible yet.
CUPS = {
    **reading_reply("delta", 2, "2 cups", target="cups", new=2),
    "keep": {"k0": {"item": "add a bowl", "boxes": []}},
}
BOWL = {
    **reading_reply("delta", 1, "a bowl", target="bowl", new=1),
    "new_boxes": [[600, 600, 760, 760]],
    "keep": {"k0": {"item": "add 2 cups", "boxes": []}},
}


def plan_for(
    items: list[tuple[str, str]] = ITEMS,
    targets: dict[int, str] = TARGETS,
    *,
    limits: PlacementLimits = MULTI,
) -> tuple[str, Any, Any, Any, dict[int, Any]]:
    prompt = " ".join(text for _, text in items)
    ledger = c2.make_ledger(prompt, items, max_excerpt_units=16)
    verdicts = c2.verdicts(
        *(c2.MISSING if index in targets else c2.SAT for index in range(len(items)))
    )
    proposals = {index: c2.add(target) for index, target in targets.items()}
    plan = placement_proposal_groups(
        ledger=ledger,
        verdicts=verdicts,
        proposals=proposals,
        policy=c2.approved(placement_approval="review_required"),
        limits=limits,
    )
    return prompt, ledger, verdicts, plan, proposals


def decisions_for(
    replies: tuple[dict[str, Any], ...] = (CUPS, BOWL), *, limits: PlacementLimits = MULTI
) -> tuple[str, Any, Any, Any, dict[int, Any], tuple[PlacementDecision, ...]]:
    prompt, ledger, verdicts, plan, proposals = plan_for(limits=limits)
    decisions = tuple(
        validate_placement(
            ledger,
            group,
            parse_placement_reply(ledger, group, limits, reply),
            limits,
            original_prompt=prompt,
        )
        for group, reply in zip(plan.groups, replies, strict=True)
    )
    return prompt, ledger, verdicts, plan, proposals, decisions


# Pre-mortem class "negation/quantity": I1 still holds for the closed grammar; only the
# reading planner groups several kinds, and only up to its configured number.
def test_reading_plans_one_group_per_kind_and_the_closed_grammar_keeps_i1() -> None:
    _, _, _, plan, _ = plan_for()
    assert [group.target for group in plan.groups] == ["cups", "bowl"]
    assert [group.slot for group in plan.groups] == [0, 1] and not plan.failures
    closed_items = [("entity", "two cups"), ("entity", "one bowl")]
    _, _, _, closed, _ = plan_for(closed_items, limits=CLOSED_MULTI)
    assert not closed.groups
    assert set(closed.failures.values()) == {PlacementCode.TARGET_AMBIGUOUS}
    _, _, _, limited, _ = plan_for(limits=replace(MULTI, max_placements_per_audit=1))
    assert not limited.groups
    assert set(limited.failures.values()) == {PlacementCode.LIMIT_EXCEEDED}
    assert limited.details[0] == "1 object kinds per audit; 2 kinds requested"


def test_one_unbound_kind_places_no_kind() -> None:
    _, _, _, plan, _ = plan_for(targets={0: "cups", 1: "plate"})
    assert not plan.groups
    assert plan.failures == {0: PlacementCode.NOT_ATTEMPTED, 1: PlacementCode.TARGET_UNBOUND}


class _RefusingClient:
    """Labelled double: every placement reply fails validation; calls are counted."""

    def __init__(self) -> None:
        self.calls = 0

    def request_validated(self, **_: Any) -> Any:
        self.calls += 1
        raise QwenClientError("response_validation_failed", "labelled refusal double")


def test_a_refused_kind_ends_the_placement_calls() -> None:
    prompt, ledger, verdicts, _, proposals = plan_for()
    client = _RefusingClient()
    service = QwenAuditService(
        paths=ProjectPaths(c2.ROOT),
        renderer=VlmPromptRenderer(c2.ROOT),
        client_context=cast(Any, None),
        protocol="observation_first_v1",
        placement=MULTI,
    )
    request = SimpleNamespace(
        policy=c2.approved(placement_approval="review_required", max_extra_vlm_calls=0),
        original_prompt=prompt,
        request_id="fix282-refused-kind",
    )
    outcome, _, evidence = service._place_missing_objects(
        cast(Any, client),
        cast(
            Any,
            SimpleNamespace(request=request, source_image=SimpleNamespace(manifest=c2._manifest())),
        ),
        ledger=ledger,
        verdicts=verdicts,
        proposals=proposals,
        responses=[],
        prompt=cast(Any, None),
    )
    # Kinds are accepted only together, so the second kind is never sent to the VLM.
    assert client.calls == 1 and evidence is None
    assert [item.code for item in outcome.decisions] == [
        PlacementCode.RESPONSE_INVALID,
        PlacementCode.NOT_ATTEMPTED,
    ]


def test_disjoint_kinds_with_their_own_count_phrases_are_accepted_together() -> None:
    _, ledger, verdicts, plan, proposals, decisions = decisions_for()
    assert all(item.code is None for item in decisions)
    outcome = finalize_placements(plan, decisions, MULTI)
    assert len(outcome.accepted()) == 2
    candidate = assemble_audit_plan(
        ledger=ledger, verdicts=verdicts, proposals=proposals, placements=outcome
    )
    assert [edit["operation"] for edit in candidate["edits"]] == ["add", "add"]


@pytest.mark.parametrize(
    ("bowl", "code"),
    [
        # The bowl footprint overlaps a cup footprint.
        ({"new_boxes": [[150, 420, 300, 560]]}, PlacementCode.BOXES_OVERLAP),
        # Both kinds cite one count phrase, so one count would be applied twice.
        (
            {
                "count_value": 2,
                "count_span": "add 2 cups",
                "new_boxes": [[600, 600, 700, 700], [800, 800, 900, 900]],
            },
            PlacementCode.TARGET_AMBIGUOUS,
        ),
    ],
)
def test_cross_kind_refusal_refuses_every_kind(bowl: dict[str, Any], code: PlacementCode) -> None:
    _, _, _, plan, _, decisions = decisions_for((CUPS, {**BOWL, **bowl}))
    if code is PlacementCode.TARGET_AMBIGUOUS:
        # The reading binder never checks that the span names the bowl; the cross-kind
        # check is what catches two kinds reading one phrase.
        assert decisions[1].code is None
    outcome = finalize_placements(plan, decisions, MULTI)
    assert not outcome.accepted()
    assert {item.code for item in outcome.decisions} == {code}


def test_a_hand_built_plan_above_the_configured_number_is_refused() -> None:
    _, _, _, plan, _, decisions = decisions_for()
    narrow = replace(MULTI, max_placements_per_audit=1)
    outcome = finalize_placements(plan, decisions, narrow)
    assert {item.code for item in outcome.decisions} == {PlacementCode.LIMIT_EXCEEDED}
    duplicated = (decisions[0], decisions[0])
    outcome = finalize_placements(plan, duplicated, MULTI)
    assert {item.code for item in outcome.decisions} == {PlacementCode.TARGET_AMBIGUOUS}
    # Closed limits keep I1 for hand-built decisions as well.
    outcome = finalize_placements(plan, decisions, CLOSED_MULTI)
    assert {item.code for item in outcome.decisions} == {PlacementCode.TARGET_AMBIGUOUS}


def test_a_kind_without_a_reading_is_refused_together_with_the_others() -> None:
    _, _, _, plan, _, decisions = decisions_for()
    forged = (decisions[0], replace(decisions[1], reading=None))
    outcome = finalize_placements(plan, forged, MULTI)
    assert {item.code for item in outcome.decisions} == {PlacementCode.TARGET_AMBIGUOUS}


_GRID = st.integers(0, 10)


@st.composite
def _box(draw: st.DrawFn) -> tuple[float, float, float, float]:
    x0, y0 = draw(_GRID), draw(_GRID)
    x1, y1 = draw(st.integers(x0 + 1, 11)), draw(st.integers(y0 + 1, 11))
    return (x0 / 11, y0 / 11, x1 / 11, y1 / 11)


def _overlaps(left: tuple[float, ...], right: tuple[float, ...]) -> bool:
    return min(left[2], right[2]) > max(left[0], right[0]) and min(left[3], right[3]) > max(
        left[1], right[1]
    )


# Property (fail-closed allowlist): kinds are accepted together exactly when no new
# footprint overlaps another kind's new or protected box; otherwise none is accepted.
@settings(max_examples=120, deadline=None)
@given(
    first=st.lists(_box(), min_size=1, max_size=3),
    second=st.lists(_box(), min_size=1, max_size=3),
    protected=st.lists(_box(), max_size=2),
)
def test_kinds_are_accepted_only_with_disjoint_footprints_property(
    first: list[tuple[float, ...]],
    second: list[tuple[float, ...]],
    protected: list[tuple[float, ...]],
) -> None:
    _, _, _, plan, _, decisions = _DECISIONS
    left = replace(decisions[0], new_boxes=tuple(first), protected=())
    right = replace(decisions[1], new_boxes=tuple(second), protected=tuple(protected))
    outcome = finalize_placements(plan, (left, right), MULTI)
    clash = any(_overlaps(new, other) for new in first for other in (*second, *protected)) or any(
        _overlaps(new, other) for new in second for other in first
    )
    if clash:
        assert {item.code for item in outcome.decisions} == {PlacementCode.BOXES_OVERLAP}
    else:
        assert len(outcome.accepted()) == 2


_DECISIONS = decisions_for()


def test_the_context_byte_bound_refuses_every_kind_by_name() -> None:
    items = [*ITEMS, ("entity", "a long wooden table " * 6), ("negative", "no spoons at all")]
    _, _, _, fits, _ = plan_for(items)
    assert len(fits.groups) == 2
    _, _, _, tight, _ = plan_for(items, limits=replace(MULTI, max_context_bytes=64))
    assert not tight.groups
    assert set(tight.failures.values()) == {PlacementCode.CONTEXT_LIMIT_EXCEEDED}
    assert tight.details[0].endswith("bytes of keep and must-not-appear context; 64 allowed")
    # The human F4 limits keep the frozen item caps and carry no byte bound.
    with pytest.raises(ValueError, match="context byte bound"):
        replace(MULTI, max_context_bytes=None)
    with pytest.raises(ValueError, match="context byte bound"):
        replace(MULTI, max_context_bytes=0)


def test_reserved_boxes_travel_only_when_present_and_only_in_reading_plans() -> None:
    prompt, ledger, verdicts, plan, proposals = plan_for()
    bowl = plan.groups[1]

    def payload(reserved: tuple[Any, ...], group: Any = bowl, limits: Any = MULTI) -> Any:
        rendered, _ = render_placement_prompt(
            ledger=ledger,
            verdicts=verdicts,
            proposals=proposals,
            group=group,
            limits=limits,
            original_prompt=prompt,
            source=c2._manifest(),
            reserved_boxes=reserved,
        )
        return json.loads(rendered.user_text)

    assert "reserved_boxes" not in payload(())
    reserved = ((0.1, 0.4, 0.2, 0.5), (0.21, 0.4, 0.31, 0.5))
    scale = PLACEMENT_COORDINATE_SCALE
    assert payload(reserved)["reserved_boxes"] == [
        [round(value * scale) for value in box] for box in reserved
    ]
    _, closed_ledger, closed_verdicts, closed_plan, closed_proposals = plan_for(
        [("entity", "one bowl")],
        {0: "bowl"},
        limits=replace(CLOSED_MULTI, max_placements_per_audit=1),
    )
    (closed,) = closed_plan.groups
    with pytest.raises(ValueError, match="count-reading placement only"):
        render_placement_prompt(
            ledger=closed_ledger,
            verdicts=closed_verdicts,
            proposals=closed_proposals,
            group=closed,
            limits=replace(CLOSED_MULTI, max_placements_per_audit=1),
            original_prompt="one bowl",
            source=c2._manifest(),
            reserved_boxes=reserved,
        )


def _evidence() -> tuple[str, Any, Any, PendingPlacementEvidence]:
    prompt, ledger, verdicts, plan, proposals, decisions = decisions_for()
    candidate = assemble_audit_plan(
        ledger=ledger,
        verdicts=verdicts,
        proposals=proposals,
        placements=finalize_placements(plan, decisions, MULTI),
    )
    evidence = PendingPlacementEvidence.from_execution(
        PlacementProposalEvidence(verdicts, proposals, (CUPS, BOWL), candidate)
    )
    return prompt, ledger, verdicts, evidence


def test_pending_evidence_keeps_every_reply_and_single_kind_bytes() -> None:
    _, _, _, evidence = _evidence()
    assert evidence.reply_payloads == (CUPS, BOWL)
    assert evidence.model_dump(mode="json")["additional_reply_payloads"] == [BOWL]
    single = placement_fixture("A3").proposal.evidence
    assert single.additional_reply_payloads == ()
    assert "additional_reply_payloads" not in single.model_dump(mode="json")
    with pytest.raises(ValidationError):
        evidence.model_validate(
            evidence.model_dump(mode="json")
            | {"additional_reply_payloads": [BOWL] * MAX_PLACEMENT_GROUPS}
        )


def test_human_f4_revalidation_refuses_multi_kind_evidence() -> None:
    fx = placement_fixture("A3")
    proposal = fx.proposal
    extra = proposal.evidence.model_copy(
        update={"additional_reply_payloads": (dict(proposal.evidence.reply_payload),)}
    )
    with pytest.raises(ValueError, match="more than one group"):
        revalidate_proposal(proposal.model_copy(update={"evidence": extra}))


def test_placement_plan_data_accepts_add_groups_only() -> None:
    prompt, _, _, evidence = _evidence()
    context = AuditPlanValidationContext(
        original_prompt=prompt, policy=c2.approved(placement_approval="review_required")
    )
    payload = evidence.candidate_plan_payload
    data = PlacementPlanData.validate_payload(payload, context=context)
    assert len(data.edits) == 2
    attribute = json.loads(json.dumps(payload))
    attribute["edits"][1]["operation"] = "attribute"
    with pytest.raises((ValidationError, ValueError), match="ADD groups only"):
        PlacementPlanData.validate_payload(attribute, context=context)
    shared = json.loads(json.dumps(payload))
    placement_ids = [region["id"] for region in shared["regions"] if region["kind"] == "placement"]
    shared["edits"][1]["region_ids"] = [
        *shared["edits"][1]["region_ids"],
        placement_ids[0],
    ]
    with pytest.raises((ValidationError, ValueError), match="ADD groups only"):
        PlacementPlanData.validate_payload(shared, context=context)


def _derive(evidence: PendingPlacementEvidence, prompt: str, ledger: Any) -> Any:
    request = placement_fixture("A3").proposal.parent_request.model_copy(
        update={
            "original_prompt": prompt,
            "policy": c2.approved(placement_approval="review_required"),
            "source_size": ImageSize(width=64, height=64),
        }
    )
    planning = PlacementPlanningSettings(
        enabled=True,
        **{
            key: value
            for key, value in asdict(MULTI).items()
            if key
            not in {"semantic_vetoes", "ordinal_requests", "count_reading", "max_context_bytes"}
        },
    )
    return derive_selection(
        request=request,
        ledger=ledger,
        evidence=evidence,
        stopped_plan_sha256="0" * 64,
        planning=planning,
        guard=TEST_GUARD,
        limits=AUTOMATIC,
    )


def test_automatic_selection_derives_every_kind_and_records_them_in_order() -> None:
    prompt, ledger, _, evidence = _evidence()
    derived = _derive(evidence, prompt, ledger)
    assert derived.box_counts == (2, 1) and derived.expected_count == 3
    assert len(derived.reply_sha256s) == len(derived.host_region_ids) == 2
    assert len(derived.boxes) == 3
    # One reply missing, or one too many, never derives a subset.
    for replies in ((), (BOWL, BOWL)):
        broken = evidence.model_copy(update={"additional_reply_payloads": replies})
        with pytest.raises(AutomaticPlacementError) as caught:
            _derive(broken, prompt, ledger)
        assert caught.value.reason_code == REASON_PROPOSAL_INVALID
    # A later kind whose footprint overlaps an earlier one is refused by name.
    overlapping = {**BOWL, "new_boxes": [[150, 420, 300, 560]]}
    clash = evidence.model_copy(update={"additional_reply_payloads": (overlapping,)})
    with pytest.raises(AutomaticPlacementError) as caught:
        _derive(clash, prompt, ledger)
    assert caught.value.reason_code == REASON_BOXES_OVERLAP


def test_automatic_selection_refuses_more_kinds_than_configured() -> None:
    prompt, ledger, _, evidence = _evidence()
    request_limits = replace(MULTI, max_placements_per_audit=1)
    planning = PlacementPlanningSettings(
        enabled=True,
        **{
            key: value
            for key, value in asdict(request_limits).items()
            if key
            not in {"semantic_vetoes", "ordinal_requests", "count_reading", "max_context_bytes"}
        },
    )
    request = placement_fixture("A3").proposal.parent_request.model_copy(
        update={"original_prompt": prompt}
    )
    with pytest.raises(AutomaticPlacementError) as caught:
        derive_selection(
            request=request,
            ledger=ledger,
            evidence=evidence,
            stopped_plan_sha256="0" * 64,
            planning=planning,
            guard=TEST_GUARD,
            limits=AUTOMATIC,
        )
    # Planning already stopped such a request with ``placement_limit_exceeded``; the
    # re-derivation fails closed without a finer reason.
    assert caught.value.reason_code == REASON_PROPOSAL_INVALID


def test_record_round_trip_keeps_single_kind_bytes(tmp_path: Path) -> None:
    value = automatic_job(tmp_path)
    value.accept()
    _, stored = stored_record(value)
    record = decode_record(stored)
    assert record.additional_kinds == () and b"additional_kinds" not in stored
    kind = AutomaticPlacementKind(reply_sha256="c" * 64, host_region_id=None, box_count=1)
    multi = record.model_copy(
        update={"additional_kinds": (kind,), "boxes": (*record.boxes, (600, 600, 760, 760))}
    )
    encoded = encode_record(multi)
    assert b"additional_kinds" in encoded and decode_record(encoded) == multi
    with pytest.raises(ValidationError):
        AutomaticPlacementKind(reply_sha256="c" * 64, host_region_id=None, box_count=0)
    too_many = multi.model_dump(mode="json") | {
        "additional_kinds": [kind.model_dump(mode="json")] * MAX_PLACEMENT_GROUPS
    }
    with pytest.raises(ValidationError):
        type(record).model_validate(too_many)


def test_count_reading_holds_for_every_kind() -> None:
    reading = CountReading(CountForm.DELTA, 2, "2 cups")
    _, _, _, _, _, decisions = decisions_for()
    assert decisions[0].reading == reading
    assert decisions[1].reading == CountReading(CountForm.DELTA, 1, "a bowl")
