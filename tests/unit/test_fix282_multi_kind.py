"""Decision 282b: one automatic ADD audit places several object kinds (``automatic`` limits).

Every placement reply here is a labelled CPU double of the placement VLM; nothing here is
live VLM, SAM or editor evidence.
"""

from __future__ import annotations

import json
import time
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
    MAX_PLACEMENT_CALLS,
    MAX_PLAN_KINDS,
    PLACEMENT_COORDINATE_SCALE,
    PlacementCode,
    PlacementDecision,
    PlacementLimits,
    PlacementProposalEvidence,
    PlacementSession,
    _context_size,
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
from tests.support.audit_kinds import COMMITTED_AUDIT_NA_KINDS
from tests.unit import test_missing_object_placement as c2
from tests.unit.reviewed_placement_fixtures import TEST_GUARD, placement_fixture
from tests.unit.test_automatic_add_record import automatic_job, stored_record
from tests.unit.test_fix282_count_reading import AUTOMATIC, READING, reading_reply

# A count-reading planner has no kind count (F5): ``max_placements_per_audit`` stays 1.
MULTI = replace(READING, planning_budget_seconds=720.0)
HUMAN_F4 = replace(MULTI, ordinal_requests=False, automatic=False)
ITEMS = [("entity", "add 2 cups"), ("entity", "add a bowl")]
TARGETS = {0: "cups", 1: "bowl"}
# Each kind lists the other kind's requirement as a keep item; it is not visible yet. The
# bowl's count is a word, so it is read as unquantified (F1); the cups span covers the
# prompt's only numeral, so that digit-free reading may stand.
CUPS = {
    **reading_reply("delta", 2, "2 cups", target="cups", new=2),
    "keep": {"k0": {"item": "add a bowl", "boxes": []}},
}
BOWL = {
    **reading_reply("unquantified", 1, "a bowl", target="bowl", new=1),
    "new_boxes": [[600, 600, 760, 760]],
    "keep": {"k0": {"item": "add 2 cups", "boxes": []}},
}


def batch(*replies: dict[str, Any]) -> dict[str, Any]:
    """One batched call reply: an entry per kind key, in slot order."""

    return {f"kind_{slot}": reply for slot, reply in enumerate(replies)}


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


# Pre-mortem class "negation/quantity": I1 still holds for human F4; the automatic planner
# groups every kind and has no kind count (decision 278, F5).
def test_automatic_plans_one_group_per_kind_and_the_human_path_keeps_i1() -> None:
    _, _, _, plan, _ = plan_for()
    assert [group.target for group in plan.groups] == ["cups", "bowl"]
    assert [group.slot for group in plan.groups] == [0, 1] and not plan.failures
    _, _, _, human, _ = plan_for(limits=HUMAN_F4)
    assert not human.groups
    assert set(human.failures.values()) == {PlacementCode.LIMIT_EXCEEDED}
    assert human.details[0] == "2 object kinds requested; at most 1 per audit"
    # ``max_placements_per_audit`` is pinned to 1 and bounds no automatic plan.
    assert MULTI.max_placements_per_audit == 1
    # No source ceiling (decision 315): a value above the old wire bound of 8 is the profile's
    # choice here; only a non-integer or a value below 1 is refused.
    assert replace(MULTI, max_placements_per_audit=9).max_placements_per_audit == 9
    for bad in (0, -1, True, 1.5):
        with pytest.raises(ValueError, match="integer of at least 1"):
            replace(MULTI, max_placements_per_audit=bad)


def _noun(index: int) -> str:
    # Distinct letter-only nouns: widgetaa, widgetab, ...
    return "widget" + chr(97 + index // 26) + chr(97 + index % 26)


def _many(count: int) -> tuple[list[tuple[str, str]], dict[int, str]]:
    items = [("entity", f"add {index + 2} {_noun(index)}") for index in range(count)]
    return items, {index: _noun(index) for index in range(count)}


def test_a_reading_plan_has_no_kind_cap_below_the_evidence_bound() -> None:
    # F5: more kinds than the old wire ceiling all plan; only the stored-evidence bound
    # ``MAX_PLAN_KINDS`` is refused, by name.
    items, targets = _many(12)
    wide = replace(MULTI, max_placement_context_bytes=1 << 20)
    _, _, _, plan, _ = plan_for(items, targets, limits=wide)
    assert len(plan.groups) == 12 and not plan.failures
    items, targets = _many(MAX_PLAN_KINDS + 1)
    _, _, _, over, _ = plan_for(items, targets, limits=wide)
    assert not over.groups
    assert set(over.failures.values()) == {PlacementCode.LIMIT_EXCEEDED}
    assert next(iter(over.details.values())).endswith(f"at most {MAX_PLAN_KINDS} per audit")


def test_one_unbound_kind_places_no_kind() -> None:
    # ``cbebd5be`` / decisions 630-631: a label binds by the model's proposal, not by prompt
    # prose, so "plate" binds; a label that is not a valid label (a control character) is the
    # unbound kind and the other kind is not placed either.
    _, _, _, plan, _ = plan_for(targets={0: "cups", 1: "plate\u0000"})
    assert not plan.groups
    assert plan.failures == {0: PlacementCode.NOT_ATTEMPTED, 1: PlacementCode.TARGET_UNBOUND}
    _, _, _, bound, _ = plan_for(targets={0: "cups", 1: "plate"})
    assert len(bound.groups) == 2 and not bound.failures


def test_kinds_share_one_call_while_their_context_fits() -> None:
    prompt, ledger, _, plan, _ = plan_for()
    session = PlacementSession(ledger=ledger, plan=plan, limits=MULTI, original_prompt=prompt)
    call = session.next_call()
    assert call is not None and [group.slot for group in call.groups] == [0, 1]
    session.record(call, session.parse(call, batch(CUPS, BOWL)))
    assert session.next_call() is None and session.calls == 1
    assert len(session.outcome().accepted()) == 2
    # A batched reply must carry exactly the call's kind keys.
    fresh = PlacementSession(ledger=ledger, plan=plan, limits=MULTI, original_prompt=prompt)
    first = fresh.next_call()
    assert first is not None
    for broken in (batch(CUPS), {**batch(CUPS, BOWL), "kind_2": BOWL}, CUPS):
        with pytest.raises(ValidationError):
            fresh.parse(first, broken)


def _split_limits(ledger: Any, plan: Any) -> PlacementLimits:
    # Each kind's context fits alone, both together do not: one call per kind.
    sizes = [_context_size(ledger, g.keep_indices, g.forbidden_indices) for g in plan.groups]
    assert all(size > 0 for size in sizes)
    return replace(MULTI, max_placement_context_bytes=max(sizes))


class _RefusingClient:
    """Labelled double: every placement reply fails validation; calls are counted."""

    def __init__(self) -> None:
        self.calls = 0

    def request_validated(self, **_: Any) -> Any:
        self.calls += 1
        raise QwenClientError("response_validation_failed", "labelled refusal double")


def _service(limits: PlacementLimits) -> QwenAuditService:
    return QwenAuditService(
        paths=ProjectPaths(c2.ROOT),
        renderer=VlmPromptRenderer(c2.ROOT),
        client_context=cast(Any, None),
        protocol="observation_first_v1",
        not_applicable_kinds=COMMITTED_AUDIT_NA_KINDS,
        placement=limits,
    )


def _place(
    limits: PlacementLimits, client: Any, *, started: float | None = None
) -> tuple[Any, Any]:
    prompt, ledger, verdicts, _, proposals = plan_for(limits=limits)
    request = SimpleNamespace(
        policy=c2.approved(placement_approval="review_required", max_extra_vlm_calls=0),
        original_prompt=prompt,
        request_id="fix282-placement",
        source_sha256=c2._manifest().sha256,
    )
    outcome, _, evidence = _service(limits)._place_missing_objects(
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
        started=time.monotonic() if started is None else started,
        extra_call_budget=request.policy.max_extra_vlm_calls,
    )
    return outcome, evidence


def test_a_refused_kind_ends_the_placement_calls() -> None:
    _, ledger, _, plan, _ = plan_for()
    split = _split_limits(ledger, plan)
    client = _RefusingClient()
    outcome, evidence = _place(split, client)
    # Kinds are accepted only together, so the second call is never sent to the VLM.
    assert client.calls == 1 and evidence is None
    assert [item.code for item in outcome.decisions] == [
        PlacementCode.RESPONSE_INVALID,
        PlacementCode.NOT_ATTEMPTED,
    ]


# Q4: each further call is admitted only while its worst case fits the planning budget.
def test_a_call_that_cannot_fit_the_planning_budget_is_refused_by_name() -> None:
    client = _RefusingClient()
    budget = MULTI.planning_budget_seconds
    assert budget is not None
    late = time.monotonic() - budget + MULTI.request_timeout_seconds / 2
    outcome, evidence = _place(MULTI, client, started=late)
    assert client.calls == 0 and evidence is None
    assert {item.code for item in outcome.decisions} == {PlacementCode.DEADLINE_EXCEEDED}
    assert "planning budget" in outcome.decisions[0].detail
    with pytest.raises(ValueError, match="requires a planning budget"):
        _service(replace(MULTI, planning_budget_seconds=None))
    for invalid in (0.0, -1.0, float("nan"), float("inf"), True):
        with pytest.raises(ValueError, match="planning budget is invalid"):
            replace(MULTI, planning_budget_seconds=invalid)
    # Decision 315: a budget above the former one-hour source ceiling is the profile's choice.
    assert replace(MULTI, planning_budget_seconds=7_200.0).planning_budget_seconds == 7_200.0


def test_disjoint_kinds_with_their_own_count_phrases_are_accepted_together() -> None:
    prompt, ledger, verdicts, plan, proposals, decisions = decisions_for()
    assert all(item.code is None for item in decisions)
    outcome = finalize_placements(plan, decisions, MULTI, original_prompt=prompt)
    assert len(outcome.accepted()) == 2
    candidate = assemble_audit_plan(
        ledger=ledger, verdicts=verdicts, proposals=proposals, placements=outcome
    )
    assert [edit["operation"] for edit in candidate["edits"]] == ["add", "add"]


# ``cbebd5be`` / decision 630: ``prompt_numerals_covered`` no longer reads numerals; it checks
# that every reading has a structurally valid exact-NFC quote. A digit-free quote whose value (2)
# agrees with the prompt's numeral is accepted for both kinds; a reading without a valid quote is
# still refused for every kind.
def test_a_digit_free_reading_next_to_an_uncovered_numeral_is_structurally_accepted() -> None:
    prompt, _, _, plan, _, decisions = decisions_for()
    unquantified = replace(decisions[0], reading=CountReading(CountForm.UNQUANTIFIED, 2, "cups"))
    forged = (unquantified, decisions[1])
    outcome = finalize_placements(plan, forged, MULTI, original_prompt=prompt)
    assert {item.code for item in outcome.decisions} == {None}
    unquoted = replace(decisions[0], reading=CountReading(CountForm.UNQUANTIFIED, 2, "mugs"))
    refused = finalize_placements(plan, (unquoted, decisions[1]), MULTI, original_prompt=prompt)
    assert {item.code for item in refused.decisions} == {PlacementCode.COUNT_UNESTABLISHED}


@pytest.mark.parametrize(
    ("bowl", "code"),
    [
        # The bowl footprint overlaps a cup footprint.
        ({"new_boxes": [[150, 420, 300, 560]]}, PlacementCode.BOXES_OVERLAP),
    ],
)
def test_cross_kind_refusal_refuses_every_kind(bowl: dict[str, Any], code: PlacementCode) -> None:
    prompt, _, _, plan, _, decisions = decisions_for((CUPS, {**BOWL, **bowl}))
    outcome = finalize_placements(plan, decisions, MULTI, original_prompt=prompt)
    assert not outcome.accepted()
    assert {item.code for item in outcome.decisions} == {code}


def test_two_kinds_citing_one_count_phrase_are_no_longer_refused_for_the_span() -> None:
    # ``cbebd5be`` (audit fix A2; ``tasks/archive/closed-20261231/R3_AUDIT_FIX_A2_TASK.md:182``:
    # "numeral parsers and overlapping-phrase heuristic removed"; decisions 630-631) dropped
    # ``spans_overlap`` from ``_cross_kind_refusal``: the count is the model's reading of each kind,
    # and the checks that remain are distinct groups, a bound reading and box overlap. Both kinds
    # are accepted here (accepted risk under decision 630: the value is the model's reading).
    bowl = {
        "count_form": "delta",
        "count_value": 2,
        "count_span": "add 2 cups",
        "new_boxes": [[600, 600, 700, 700], [800, 800, 900, 900]],
    }
    prompt, _, _, plan, _, decisions = decisions_for((CUPS, {**BOWL, **bowl}))
    assert decisions[1].code is None
    outcome = finalize_placements(plan, decisions, MULTI, original_prompt=prompt)
    assert len(outcome.accepted()) == 2
    # The box-overlap refusal of the same plan is unchanged (row above).


def test_a_hand_built_duplicate_or_human_multi_kind_plan_is_refused() -> None:
    prompt, _, _, plan, _, decisions = decisions_for()
    duplicated = (decisions[0], decisions[0])
    outcome = finalize_placements(plan, duplicated, MULTI, original_prompt=prompt)
    assert {item.code for item in outcome.decisions} == {PlacementCode.TARGET_AMBIGUOUS}
    # Human limits keep I1 for hand-built decisions as well.
    outcome = finalize_placements(plan, decisions, HUMAN_F4, original_prompt=prompt)
    assert {item.code for item in outcome.decisions} == {PlacementCode.TARGET_AMBIGUOUS}


def test_a_kind_without_a_reading_is_refused_together_with_the_others() -> None:
    prompt, _, _, plan, _, decisions = decisions_for()
    forged = (decisions[0], replace(decisions[1], reading=None))
    outcome = finalize_placements(plan, forged, MULTI, original_prompt=prompt)
    assert {item.code for item in outcome.decisions} == {PlacementCode.COUNT_UNESTABLISHED}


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
    prompt, _, _, plan, _, decisions = _DECISIONS
    left = replace(decisions[0], new_boxes=tuple(first), protected=())
    right = replace(decisions[1], new_boxes=tuple(second), protected=tuple(protected))
    outcome = finalize_placements(plan, (left, right), MULTI, original_prompt=prompt)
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
    _, _, _, tight, _ = plan_for(items, limits=replace(MULTI, max_placement_context_bytes=64))
    assert not tight.groups
    assert set(tight.failures.values()) == {PlacementCode.CONTEXT_LIMIT_EXCEEDED}
    assert tight.details[0].endswith("bytes of keep and must-not-appear context; 64 allowed")
    with pytest.raises(ValueError, match="context byte bound"):
        replace(MULTI, max_placement_context_bytes=cast(int, None))
    with pytest.raises(ValueError, match="context byte bound"):
        replace(MULTI, max_placement_context_bytes=0)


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
    _, human_ledger, human_verdicts, human_plan, human_proposals = plan_for(
        [("entity", "one bowl")], {0: "bowl"}, limits=HUMAN_F4
    )
    (human,) = human_plan.groups
    with pytest.raises(ValueError, match="automatic only"):
        render_placement_prompt(
            ledger=human_ledger,
            verdicts=human_verdicts,
            proposals=human_proposals,
            group=human,
            limits=HUMAN_F4,
            original_prompt="one bowl",
            source=c2._manifest(),
            reserved_boxes=reserved,
        )


def _evidence(
    replies: tuple[dict[str, Any], ...] = (CUPS, BOWL),
) -> tuple[str, Any, Any, PendingPlacementEvidence]:
    prompt, ledger, verdicts, plan, proposals, decisions = decisions_for(replies)
    candidate = assemble_audit_plan(
        ledger=ledger,
        verdicts=verdicts,
        proposals=proposals,
        placements=finalize_placements(plan, decisions, MULTI, original_prompt=prompt),
    )
    evidence = PendingPlacementEvidence.from_execution(
        PlacementProposalEvidence(verdicts, proposals, (batch(*replies),), candidate)
    )
    return prompt, ledger, verdicts, evidence


def test_pending_evidence_keeps_every_call_reply_and_single_kind_bytes() -> None:
    _, _, _, evidence = _evidence()
    assert evidence.reply_payloads == (batch(CUPS, BOWL),)
    assert "additional_reply_payloads" not in evidence.model_dump(mode="json")
    two_calls = evidence.model_copy(update={"additional_reply_payloads": (BOWL,)})
    assert two_calls.model_dump(mode="json")["additional_reply_payloads"] == [BOWL]
    single = placement_fixture("A3").proposal.evidence
    assert single.additional_reply_payloads == ()
    assert "additional_reply_payloads" not in single.model_dump(mode="json")
    with pytest.raises(ValidationError):
        evidence.model_validate(
            evidence.model_dump(mode="json")
            | {"additional_reply_payloads": [BOWL] * MAX_PLACEMENT_CALLS}
        )


def test_human_f4_revalidation_refuses_multi_call_evidence() -> None:
    fx = placement_fixture("A3")
    proposal = fx.proposal
    extra = proposal.evidence.model_copy(
        update={"additional_reply_payloads": (dict(proposal.evidence.reply_payload),)}
    )
    with pytest.raises(ValueError, match="more than one call"):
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


def _planning(limits: PlacementLimits) -> PlacementPlanningSettings:
    return PlacementPlanningSettings(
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
    )


def _derive(evidence: PendingPlacementEvidence, prompt: str, ledger: Any) -> Any:
    request = placement_fixture("A3").proposal.parent_request.model_copy(
        update={
            "original_prompt": prompt,
            "policy": c2.approved(placement_approval="review_required"),
            "source_size": ImageSize(width=64, height=64),
        }
    )
    return derive_selection(
        request=request,
        ledger=ledger,
        evidence=evidence,
        stopped_plan_sha256="0" * 64,
        planning=_planning(MULTI),
        guard=TEST_GUARD,
        limits=AUTOMATIC,
    )


def test_automatic_selection_derives_every_kind_and_records_them_in_order() -> None:
    prompt, ledger, _, evidence = _evidence()
    # F5: ``max_placements_per_audit: 1`` does not bound the kinds a reading plan derives.
    derived = _derive(evidence, prompt, ledger)
    assert derived.box_counts == (2, 1) and derived.expected_count == 3
    assert len(derived.reply_sha256s) == len(derived.host_region_ids) == 2
    # Both kinds came from the one batched call, so they bind the same reply.
    assert derived.reply_sha256s[0] == derived.reply_sha256s[1]
    assert len(derived.boxes) == 3
    # One kind missing from the batched reply, or one reply too many, never derives a subset.
    missing = evidence.model_copy(update={"reply_payload": batch(CUPS)})
    extra = evidence.model_copy(update={"additional_reply_payloads": (batch(CUPS, BOWL),)})
    for broken in (missing, extra):
        with pytest.raises(AutomaticPlacementError) as caught:
            _derive(broken, prompt, ledger)
        assert caught.value.reason_code == REASON_PROPOSAL_INVALID
    # A later kind whose footprint overlaps an earlier one is refused by name.
    overlapping = {**BOWL, "new_boxes": [[150, 420, 300, 560]]}
    clash = evidence.model_copy(update={"reply_payload": batch(CUPS, overlapping)})
    with pytest.raises(AutomaticPlacementError) as caught:
        _derive(clash, prompt, ledger)
    assert caught.value.reason_code == REASON_BOXES_OVERLAP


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
        "additional_kinds": [kind.model_dump(mode="json")] * MAX_PLAN_KINDS
    }
    with pytest.raises(ValidationError):
        type(record).model_validate(too_many)


def test_count_reading_holds_for_every_kind() -> None:
    _, _, _, _, _, decisions = decisions_for()
    assert decisions[0].reading == CountReading(CountForm.DELTA, 2, "2 cups")
    assert decisions[1].reading == CountReading(CountForm.UNQUANTIFIED, 1, "a bowl")
