"""T-FOLD-RELATION (decision 568): the connective of a flagged replacement.

The live Haiku V22 reply for demo 2 flags the verb "Đổi" but types "thành" as an unflagged
relation; ``_edit_connectives`` folds exactly that link, structure only (no word list). Rows are
labelled generated stand-ins; ``tests/fixtures/fold_relation_live_v22_reply.json`` is the one real
model output. Audit answers marked SIMULATED are not model output.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import event, given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

import image_correction.requirement_ledger as ledger_module
from image_correction.audit_plan import (
    AuditPlan,
    AuditPlanValidationContext,
    EditOperationKind,
    RequirementKind,
    RequirementStatus,
)
from image_correction.change_kinds import ChangeKind
from image_correction.contracts import CorrectionPolicy, CorrectionRequest
from image_correction.merged_vlm_repair import REPAIR_RAISED_EDIT_FLAG, repair_flag_refusal
from image_correction.observation_audit import EditProposal, ObservationVerdict, assemble_audit_plan
from image_correction.requirement_ledger import (
    FoldedFragment,
    RequirementLedger,
    fold_edit_fragments,
    repair_raises_edit_command,
    resolve_planner_credit,
)
from image_correction.requirement_planner import (
    REPAIR_DROPPED_REQUIREMENT_CODE,
    FirstReplyBindings,
    PlannerProviderKind,
    RequirementPlannerService,
    RequirementPlanningInvocation,
    _hold_repair_to_first_reply,
    _trusted,
)
from image_correction.requirement_reconciliation import (
    ReconciliationOutcome,
    reconcile_audit_plan,
)
from tests.config_factories import make_requirement_planner_service
from tests.unit import ledger_fold_shapes as shapes
from tests.unit.test_contracts import valid_request
from tests.unit.test_ledger_fold import ABSENT, NOT_APPLICABLE, SAT, WRONG, gate
from tests.unit.test_requirement_planner import ScriptedProvider

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "fold_relation_live_v22_reply.json"
Row = shapes.Row


def texts(ledger: RequirementLedger) -> list[tuple[str, str]]:
    return [(item.kind.value, item.text) for item in ledger.requirements]


def reasons(ledger: RequirementLedger) -> list[str]:
    return [fragment.reason for fragment in ledger.folded_fragments]


# --- The live reply -------------------------------------------------------------------------


def live_ledger() -> RequirementLedger:
    """The real planner service over the stored live V22 reply (scripted transport only)."""

    reply = json.dumps(json.loads(FIXTURE.read_text(encoding="utf-8"))["planner_payload"])
    request = CorrectionRequest.model_validate(valid_request(edit_job="edit-v1"))
    service: RequirementPlannerService = make_requirement_planner_service(
        qwen=ScriptedProvider(PlannerProviderKind.LOCAL, [reply]),
        fallback=None,
        fallback_enabled=False,
        include_source_image=False,
        max_atomic_excerpt_units=4,
        min_blocking_uncovered_run_units=1,
        max_uncovered_unit_fraction=0.34,
        primary_repair_attempts=0,
        max_attempts=1,
    )
    work = RequirementPlanningInvocation(
        edit_instruction=request.edit_instruction,
        request_id="t-fold-relation",
        allow_cloud=False,
        original_prompt=shapes.envelope(shapes.EDIT_PROMPT),
        source_image=None,
    )
    result = asyncio.run(service.plan(work))
    assert result.ledger is not None
    return result.ledger


def plan_for(
    ledger: RequirementLedger, answers: dict[tuple[str, str], tuple[Any, Any]]
) -> tuple[AuditPlan, ReconciliationOutcome, tuple[str, ...]]:
    """Assembly, the real AuditPlan gate and reconciliation for one set of audit answers."""

    states = [
        answers.get((item.kind.value, item.text), ABSENT if item.kind.value == "negative" else SAT)
        for item in ledger.requirements
    ]
    verdicts = tuple(ObservationVerdict(status, seen, "Seen.") for status, seen in states)
    proposals = {
        index: EditProposal("existing_object", "noodle bowl", EditOperationKind.REPLACE, "Swap it.")
        for index, (status, _) in enumerate(states)
        if status is RequirementStatus.VIOLATED
    }
    payload = assemble_audit_plan(ledger=ledger, verdicts=verdicts, proposals=proposals)
    plan = AuditPlan.validate_payload(
        payload,
        context=AuditPlanValidationContext(
            original_prompt=shapes.EDIT_PROMPT,
            policy=CorrectionPolicy(),
            change_kind_gate=gate(ledger),
        ),
    )
    result = reconcile_audit_plan(ledger, plan)
    return plan, result.outcome, tuple(result.reason_codes)


# SIMULATED audit answers (the live reply was never audited): the noodle bowl is there and the
# pho is not; "thành" reads "not applicable to an image" as the stored edit10 audit did.
NOODLES = ("negative", "bát mì")
PHO = ("entity", "bát phở bò")
CONNECTIVE = ("relation", "thành")


def test_the_live_reply_is_the_stored_haiku_v22_output() -> None:
    stored = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert stored["prompt_revision"] == "REQUIREMENT_LEDGER_V22" and stored["calls"] == 1
    assert stored["model"] == "claude-haiku-5-5" and "LIVE" in stored["_label"]
    content = json.loads(stored["replies"][0]["content"])
    rows = [
        (r["kind"], r["excerpt"], r.get("requested_edit", False))
        for r in stored["planner_payload"]["requirements"]
    ]
    assert rows == [
        (r["kind"], r["excerpt"], r.get("requested_edit", False))
        for r in content["plan"]["requirements"]
    ]
    # The live model flagged the verb and left the connective an unflagged relation.
    assert ("relation", "thành", False) in rows and ("event", "Đổi", True) in rows


def test_the_live_reply_folds_the_verb_and_its_connective() -> None:
    ledger = live_ledger()
    assert sorted(reasons(ledger)) == ["edit_connective", "edit_verb_event"]
    assert CONNECTIVE not in texts(ledger) and ("event", "Đổi") not in texts(ledger)
    # Everything else the model said stays an audited requirement; the order keeps its carriers.
    assert set(texts(ledger)) == {
        NOODLES,
        ("entity", "bát mì"),
        PHO,
        ("entity", "bàn"),
        ("relation", "trên bàn"),
        ("count", "một"),
    }
    connective = next(f for f in ledger.folded_fragments if f.reason == "edit_connective")
    assert (connective.kind, connective.start, connective.end) == (RequirementKind.RELATION, 20, 25)
    assert connective.change_kind is ChangeKind.OBJECT_REPLACE
    assert ledger.coverage_verdict.value == "trusted"


def test_the_live_reply_reaches_reconcile_edit() -> None:
    ledger = live_ledger()
    plan, outcome, codes = plan_for(ledger, {NOODLES: WRONG, PHO: WRONG})
    assert plan.recommendation.value == "edit"
    assert outcome is ReconciliationOutcome.EDIT
    assert codes == ("all_mandatory_observations_bound",)


def test_without_the_connective_fold_the_live_reply_ends_in_review(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The bug itself: the same reply with the new class switched off keeps "thành", the audit
    # finds it "not applicable", and reconcile cannot bind every mandatory observation.
    monkeypatch.setattr(ledger_module, "_edit_connectives", lambda requirements: [])
    ledger = live_ledger()
    assert CONNECTIVE in texts(ledger) and reasons(ledger) == ["edit_verb_event"]
    _, outcome, codes = plan_for(ledger, {NOODLES: WRONG, PHO: WRONG, CONNECTIVE: NOT_APPLICABLE})
    assert outcome is ReconciliationOutcome.NEEDS_REVIEW
    assert "observation_unresolved" in codes


# The unfaithful variants of the replay stay failing at planning: no flag or no order carrier.
UNFAITHFUL = {
    "the stored V21 edit10 (no flags)": (shapes.EDIT10, False),
    "the stored V21 edit9 (no flags)": (shapes.EDIT9, False),
}


@pytest.mark.parametrize("name", sorted(UNFAITHFUL))
def test_the_stored_unflagged_replies_still_fold_nothing(name: str) -> None:
    rows, _ = UNFAITHFUL[name]
    ledger = shapes.ledger(shapes.EDIT_PROMPT, rows, edit_instruction=True)
    assert ledger.folded_fragments == ()
    assert CONNECTIVE in texts(ledger) or ("event", "thành") in texts(ledger)


def test_the_noodle_bowl_kept_after_the_edit_is_still_a_failed_requirement() -> None:
    # Candidate side of the replay (SIMULATED answers): with the connective folded the negative
    # alone still fails a candidate that keeps the noodles.
    ledger = live_ledger()
    plan, outcome, _ = plan_for(ledger, {NOODLES: WRONG})
    assert outcome is ReconciliationOutcome.EDIT
    assert plan.recommendation.value == "edit"
    plan, outcome, _ = plan_for(ledger, {NOODLES: ABSENT, PHO: SAT})
    assert plan.recommendation.value == "unchanged" and outcome is not ReconciliationOutcome.EDIT


# --- The sibling catalogue ------------------------------------------------------------------

# (verb, taken, connective, added) in each language; the connective sits where the language puts
# it: between the objects, or after the added one (ja). No word list reaches the fold, so every
# row must behave alike.
ORDERS = {
    "vi-thanh": ("Đổi", "bát mì", "thành", "bát phở"),
    "vi-bang": ("Thay", "bát mì", "bằng", "bát phở"),
    "en-into": ("Change", "cup", "into", "vase"),
    "en-with": ("Replace", "cup", "with", "vase"),
    "en-for": ("Exchange", "cup", "for", "vase"),
    "de-durch": ("Ersetze", "Tasse", "durch", "Vase"),
    "es-por": ("Reemplaza", "taza", "por", "jarrón"),
    "ar-ila": ("غيّر", "الكوب", "إلى", "مزهرية"),
    "ja-ni": ("変える", "カップ", "に", "花瓶"),
}


def order_prompt(key: str) -> str:
    verb, taken, connective, added = ORDERS[key]
    if key == "ja-ni":  # X wo Y ni kaeru: the connective follows the added object
        return f"{taken}を{added}{connective}{verb}"
    return f"{verb} {taken} {connective} {added}"


def order_rows(
    key: str,
    *,
    connective: tuple[str, bool, str, tuple[int, ...] | None] = (
        "relation",
        False,
        "object_replace",
        (0, 1),
    ),
    added_change: str = "object_add",
    verb_flagged: bool = True,
    verb_change: str = "object_replace",
    verb_deps: tuple[int, ...] | None = (0,),
    negative_flagged: bool = True,
) -> tuple[str, tuple[Row, ...]]:
    prompt = order_prompt(key)
    verb, taken, word, added = ORDERS[key]

    def span(text: str) -> tuple[int, int]:
        start = prompt.index(text)
        return start, start + len(text)

    kind, flagged, change, deps = connective
    negative_change = "object_replace"
    rows: tuple[Row, ...] = (
        ("entity", *span(taken), "object_replace", False, None),
        ("entity", *span(added), added_change, False, None),
        ("negative", *span(taken), negative_change, negative_flagged, None),
        ("event", *span(verb), verb_change, verb_flagged, verb_deps),
        (kind, *span(word), change, flagged, deps),
    )
    return prompt, rows


def build_order(key: str, **overrides: Any) -> RequirementLedger:
    prompt, rows = order_rows(key, **overrides)
    return shapes.ledger(prompt, rows, edit_instruction=True)


def connective_text(key: str) -> str:
    return ORDERS[key][2]


@pytest.mark.parametrize("key", sorted(ORDERS))
@pytest.mark.parametrize("kind", ["relation", "event"])
def test_the_connective_folds_in_every_language_as_a_relation_or_an_event(
    key: str, kind: str
) -> None:
    ledger = build_order(key, connective=(kind, False, "object_replace", (0, 1)))
    assert sorted(reasons(ledger)) == ["edit_connective", "edit_verb_event"]
    assert (kind, connective_text(key)) not in texts(ledger)
    assert any(
        item.kind is RequirementKind.NEGATIVE and item.requested_edit
        for item in ledger.requirements
    )
    fragment = next(f for f in ledger.folded_fragments if f.reason == "edit_connective")
    assert fragment.kind.value == kind


@pytest.mark.parametrize("key", sorted(ORDERS))
def test_the_reversed_dependency_order_folds_the_same(key: str) -> None:
    ledger = build_order(key, connective=("relation", False, "object_replace", (1, 0)))
    assert "edit_connective" in reasons(ledger)


@pytest.mark.parametrize("key", sorted(ORDERS))
def test_a_replace_without_a_connective_item_folds_only_the_verb(key: str) -> None:
    prompt, rows = order_rows(key)
    ledger = shapes.ledger(prompt, rows[:-1], edit_instruction=True)
    assert reasons(ledger) == ["edit_verb_event"]


def not_folded(ledger: RequirementLedger) -> None:
    # A shape the binding refuses leaves no requirement and would pass vacuously.
    assert ledger.requirements, "the binding refused this shape, so the test proves nothing"
    assert "edit_connective" not in reasons(ledger)


def kept(ledger: RequirementLedger, kind: str, key: str = "en-into") -> bool:
    return (kind, connective_text(key)) in texts(ledger) and "edit_connective" not in reasons(
        ledger
    )


@pytest.mark.parametrize(
    "deps",
    [(0,), (1,), None, (0, 1, 4), (1, 4), (0, 4)],
    ids=["X-only", "Y-only", "neither", "X+Y+third", "Y+third", "X+third"],
)
def test_the_dependencies_must_be_exactly_the_taken_and_the_added_object(
    deps: tuple[int, ...] | None,
) -> None:
    prompt = "Replace cup with vase on table"
    start = prompt.index("table")
    rows: tuple[Row, ...] = (
        ("entity", 8, 11, "object_replace", False, None),
        ("entity", 17, 21, "object_add", False, None),
        ("negative", 8, 11, "object_replace", True, None),
        ("event", 0, 7, "object_replace", True, (0,)),
        ("entity", start, start + 5, "layout", False, None),
        ("relation", 12, 16, "object_replace", False, deps),
    )
    try:
        ledger = shapes.ledger(prompt, rows, edit_instruction=True)
    except (ValidationError, ValueError):
        pytest.skip("the wire refuses this shape before the fold")
    assert ("relation", "with") in texts(ledger) and "edit_connective" not in reasons(ledger)


@pytest.mark.parametrize("deps", [(0, 1), (1,), None], ids=["both", "added-only", "none"])
@pytest.mark.parametrize("kind", ["entity", "attribute", "count", "identity", "global", "negative"])
def test_only_a_relation_or_an_event_is_ever_a_connective(
    kind: str, deps: tuple[int, ...] | None
) -> None:
    try:
        ledger = build_order("en-into", connective=(kind, False, "object_replace", deps))
    except (ValidationError, ValueError):
        return  # the wire refuses it: nothing to fold
    if not ledger.requirements:
        return  # the binding refuses it (a count or attribute names one entity): nothing to fold
    assert "edit_connective" not in reasons(ledger)
    assert (kind, "into") in texts(ledger)


def test_the_binding_refuses_a_two_entity_attribute_or_count_so_it_cannot_arrive() -> None:
    for kind in ("attribute", "count"):
        ledger = build_order("en-into", connective=(kind, False, "object_replace", (0, 1)))
        assert not ledger.requirements and ledger.folded_fragments == ()


def test_a_flagged_relation_is_refused_by_the_wire() -> None:
    with pytest.raises((ValidationError, ValueError)):
        build_order("en-into", connective=("relation", True, "object_replace", (0, 1)))


def test_a_flagged_connective_event_is_dropped_once_as_the_flagged_event() -> None:
    ledger = build_order("en-into", connective=("event", True, "object_replace", (0, 1)))
    assert reasons(ledger).count("edit_connective") == 0
    assert reasons(ledger) == ["edit_verb_event", "edit_verb_event"]


@pytest.mark.parametrize(
    "change", ["layout", "attribute", "object_add", "object_remove", "count", "identity", "style"]
)
def test_a_connective_of_another_change_kind_stays(change: str) -> None:
    ledger = build_order("en-into", connective=("relation", False, change, (0, 1)))
    assert kept(ledger, "relation")


@pytest.mark.parametrize(
    "overrides",
    [
        {"verb_flagged": False},
        {"verb_change": "object_add"},
        {"verb_change": "layout"},
        {"verb_deps": None},
        {"negative_flagged": False},
        {"added_change": "object_replace"},
        {"added_change": "layout"},
    ],
    ids=[
        "no-flagged-event",
        "event-add",
        "event-layout",
        "event-binds-nothing",
        "no-flagged-negative",
        "added-is-replace",
        "added-is-layout",
    ],
)
def test_a_connective_without_its_flagged_order_or_added_object_stays(
    overrides: dict[str, Any],
) -> None:
    try:
        ledger = build_order("en-into", **overrides)
    except (ValidationError, ValueError):
        return
    assert "edit_connective" not in reasons(ledger)
    assert ("relation", "into") in texts(ledger)


def test_the_flagged_event_must_name_the_taken_or_the_added_object() -> None:
    prompt = "Replace cup with vase on table"
    rows: tuple[Row, ...] = (
        ("entity", 8, 11, "object_replace", False, None),
        ("entity", 17, 21, "object_add", False, None),
        ("negative", 8, 11, "object_replace", True, None),
        ("entity", 25, 30, "layout", False, None),
        ("event", 0, 7, "object_replace", True, (3,)),  # the order names only the table
        ("relation", 12, 16, "object_replace", False, (0, 1)),
    )
    ledger = shapes.ledger(prompt, rows, edit_instruction=True)
    assert "edit_connective" not in reasons(ledger)
    named_added = tuple((*row[:5], (1,)) if row[0] == "event" else row for row in rows)
    assert "edit_connective" in reasons(
        shapes.ledger(prompt, named_added, edit_instruction=True)
    )  # naming Y alone is enough: the order concerns the pair


def test_a_negative_that_takes_the_added_object_stays_a_real_requirement() -> None:
    # Y is itself taken by a flagged negative, so nothing is added and nothing links X to Y.
    prompt = "Replace cup with vase"
    rows: tuple[Row, ...] = (
        ("entity", 8, 11, "object_replace", False, None),
        ("entity", 17, 21, "object_add", False, None),
        ("negative", 8, 11, "object_replace", True, None),
        ("negative", 17, 21, "object_replace", True, None),
        ("event", 0, 7, "object_replace", True, (0,)),
        ("relation", 12, 16, "object_replace", False, (0, 1)),
    )
    ledger = shapes.ledger(prompt, rows, edit_instruction=True)
    not_folded(ledger)
    assert ("relation", "with") in texts(ledger)


@pytest.mark.parametrize(
    ("decoy", "change", "deps"),
    [("attribute", "attribute", (1,)), ("count", "count", (1,))],
)
def test_a_connective_sharing_or_overlapping_a_span_stays(
    decoy: str, change: str, deps: tuple[int, ...] | None
) -> None:
    prompt, rows = order_rows("en-into")
    start = prompt.index("into")
    shared = (decoy, start, start + 4, change, False, deps)
    wider = (decoy, start, start + 9, change, False, deps)
    for extra in (shared, wider):
        try:
            ledger = shapes.ledger(prompt, (*rows, extra), edit_instruction=True)
        except (ValidationError, ValueError):
            continue
        not_folded(ledger)


def test_a_connective_that_holds_an_entity_stays() -> None:
    prompt = "Replace cup with a vase"
    rows: tuple[Row, ...] = (
        ("entity", 8, 11, "object_replace", False, None),
        ("entity", 19, 23, "object_add", False, None),
        ("negative", 8, 11, "object_replace", True, None),
        ("event", 0, 7, "object_replace", True, (0,)),
        ("relation", 12, 23, "object_replace", False, (0, 1)),  # "with a vase" holds Y
    )
    ledger = shapes.ledger(prompt, rows, edit_instruction=True)
    not_folded(ledger)


def test_a_connective_another_item_depends_on_stays() -> None:
    # The planner wire only lets an entity be a binding target, so this shape cannot arrive from a
    # reply; the fold still refuses it (dropping it would leave that binding pointing at nothing).
    prompt, rows = order_rows("en-into")
    original = shapes.envelope(prompt)
    bound, _, credited = resolve_planner_credit(
        original, shapes.payload(prompt, rows), max_atomic_excerpt_units=4
    )
    connective = next(item for item in bound if item.kind is RequirementKind.RELATION)
    control, _, folded = fold_edit_fragments(original, bound, credited, max_atomic_excerpt_units=4)
    assert connective not in control and {f.reason for f in folded} == {
        "edit_verb_event",
        "edit_connective",
    }
    key = (connective.start, connective.end, RequirementKind.RELATION)
    dependent = replace(
        next(item for item in bound if item.kind is RequirementKind.ENTITY),
        explicit_dependencies=(key,),
    )
    guarded = tuple(
        dependent if item.kind is RequirementKind.ENTITY and item.start == dependent.start else item
        for item in bound
    )
    kept_items, _, fragments = fold_edit_fragments(
        original, guarded, credited, max_atomic_excerpt_units=4
    )
    assert connective in kept_items and "edit_connective" not in {f.reason for f in fragments}


def test_a_second_order_keeps_its_own_unflagged_connective() -> None:
    # "Replace cup with vase and hat into cap": the order names only the first pair, so the second
    # connective has no flagged event of its own and stays (fail closed, the job goes to review).
    prompt = "Replace cup with vase and hat into cap"
    rows: tuple[Row, ...] = (
        ("entity", 8, 11, "object_replace", False, None),
        ("entity", 17, 21, "object_add", False, None),
        ("negative", 8, 11, "object_replace", True, None),
        ("event", 0, 7, "object_replace", True, (0,)),
        ("relation", 12, 16, "object_replace", False, (0, 1)),
        ("entity", 26, 29, "object_replace", False, None),
        ("entity", 35, 38, "object_add", False, None),
        ("negative", 26, 29, "object_replace", True, None),
        ("relation", 30, 34, "object_replace", False, (5, 6)),
    )
    ledger = shapes.ledger(prompt, rows, edit_instruction=True)
    folded = [(f.start, f.end) for f in ledger.folded_fragments if f.reason == "edit_connective"]
    assert folded == [(12, 16)] and ("relation", "into") in texts(ledger)


# --- Real relation requirements are never folded --------------------------------------------


def relation_ledger(prompt: str, rows: tuple[Row, ...]) -> RequirementLedger:
    return shapes.ledger(prompt, rows, edit_instruction=True)


def test_a_placement_relation_in_an_edit_is_a_real_requirement_vi() -> None:
    prompt = "Đặt bát phở lên bàn"
    rows: tuple[Row, ...] = (
        ("entity", 4, 11, "object_add", False, None),
        ("entity", 16, 19, "layout", False, None),
        ("relation", 12, 19, "layout", False, (0, 1)),
        ("event", 0, 3, "object_add", True, (0,)),
    )
    ledger = relation_ledger(prompt, rows)
    assert ("relation", "lên bàn") in texts(ledger) and "edit_connective" not in reasons(ledger)


def test_next_to_between_the_taken_and_the_added_object_is_real() -> None:
    # Even between exactly {X, Y} of a flagged replace, a spatial relation is never object_replace.
    prompt = "Replace cup with vase next to"
    rows: tuple[Row, ...] = (
        ("entity", 8, 11, "object_replace", False, None),
        ("entity", 17, 21, "object_add", False, None),
        ("negative", 8, 11, "object_replace", True, None),
        ("event", 0, 7, "object_replace", True, (0,)),
        ("relation", 22, 29, "layout", False, (0, 1)),
    )
    ledger = relation_ledger(prompt, rows)
    assert ("relation", "next to") in texts(ledger)
    assert "edit_connective" not in reasons(ledger)


def test_the_added_object_path_keeps_its_with_relation() -> None:
    prompt = "Add dog with ball"
    rows: tuple[Row, ...] = (
        ("entity", 4, 7, "object_add", False, None),
        ("entity", 13, 17, "object_add", False, None),
        ("event", 0, 3, "object_add", True, (0,)),
        ("relation", 8, 12, "object_add", False, (0, 1)),
    )
    assert reasons(relation_ledger(prompt, rows)) == ["edit_verb_event"]
    replaced = tuple(
        (*row[:3], "object_replace", *row[4:]) if row[0] == "relation" else row for row in rows
    )
    not_folded(relation_ledger(prompt, replaced))  # no taken object


def test_a_plain_removal_has_no_connective_to_fold() -> None:
    prompt = "Remove hat from table"
    rows: tuple[Row, ...] = (
        ("entity", 7, 10, "object_remove", False, None),
        ("negative", 7, 10, "object_remove", True, None),
        ("event", 0, 6, "object_remove", True, (0,)),
        ("entity", 16, 21, "layout", False, None),
        ("relation", 11, 15, "object_remove", False, (0, 3)),
    )
    ledger = relation_ledger(prompt, rows)
    assert reasons(ledger) == ["edit_verb_event"]
    assert ("relation", "from") in texts(ledger)


def test_a_participle_order_folds_its_connective() -> None:
    # Decision 569: "cup, changed into vase": the flagged event is the participle.
    prompt = "Cup changed into vase"
    rows: tuple[Row, ...] = (
        ("entity", 0, 3, "object_replace", False, None),
        ("entity", 17, 21, "object_add", False, None),
        ("negative", 0, 3, "object_replace", True, None),
        ("event", 4, 11, "object_replace", True, (0,)),
        ("relation", 12, 16, "object_replace", False, (0, 1)),
    )
    ledger = relation_ledger(prompt, rows)
    assert sorted(reasons(ledger)) == ["edit_connective", "edit_verb_event"]


def test_a_participle_that_swallows_the_connective_leaves_nothing_to_fold() -> None:
    prompt = "Cup changed into vase"
    rows: tuple[Row, ...] = (
        ("entity", 0, 3, "object_replace", False, None),
        ("entity", 17, 21, "object_add", False, None),
        ("negative", 0, 3, "object_replace", True, None),
        ("event", 4, 16, "object_replace", True, (0, 1)),
    )
    ledger = relation_ledger(prompt, rows)
    not_folded(ledger)


def test_a_generation_ledger_never_folds_a_connective() -> None:
    prompt, rows = order_rows("en-into")
    ledger = shapes.ledger(prompt, rows, edit_instruction=False)
    assert ledger.folded_fragments == ()
    assert ("relation", "into") in texts(ledger)


# --- Wire ------------------------------------------------------------------------------------


def test_a_connective_fragment_round_trips_and_other_reasons_keep_their_kind() -> None:
    ledger = build_order("en-into")
    again = RequirementLedger.model_validate_json(ledger.model_dump_json())
    assert again.folded_fragments == ledger.folded_fragments and again.sha256 == ledger.sha256
    base = {"start": 0, "end": 3, "change_kind": "object_replace"}
    FoldedFragment.model_validate({"reason": "edit_connective", "kind": "relation", **base})
    FoldedFragment.model_validate({"reason": "edit_connective", "kind": "event", **base})
    for reason, kind in (
        ("edit_connective", "entity"),
        ("edit_connective", "negative"),
        ("edit_verb_event", "relation"),
        ("requested_edit_negative_respan", "relation"),
    ):
        with pytest.raises(ValidationError):
            FoldedFragment.model_validate({"reason": reason, "kind": kind, **base})


def test_the_fold_stays_free_of_profile_values() -> None:
    # Structural and protocol-bound (decision 559, Q4): the helper takes the bound items only.
    import inspect

    assert list(inspect.signature(ledger_module._edit_connectives).parameters) == ["requirements"]


# --- Property: the connective class over arbitrary reply shapes ------------------------------

SENTENCE = "Replace cup with vase on table"
KIND_CHOICES = ["relation", "event", "attribute", "count", "identity", "entity"]
CHANGE_CHOICES = ["object_replace", "object_replace", "layout", "object_add", "attribute"]
DEPENDENCY_CHOICES = [(0, 1), (1, 0), (0,), (1,), (0, 4), (1, 4), (0, 1, 4), None]


@st.composite
def reply_shapes(draw: st.DrawFn) -> tuple[tuple[Row, ...], bool]:
    """A replace order whose connective, order and objects vary; returns the rows and the oracle."""

    # Each field is the folded shape most of the time, so the property reaches the fold.
    def pick(good: Any, bad: list[Any]) -> Any:
        return draw(st.sampled_from([good] * 8 + bad))

    added_change = pick("object_add", ["object_replace", "layout"])
    negative_flagged = pick(True, [False])
    verb_flagged = pick(True, [False])
    verb_change = pick("object_replace", ["object_add", "layout"])
    verb_deps = pick((0,), [(1,), (0, 1), (4,), None])
    kind = pick("relation", [k for k in KIND_CHOICES if k != "relation"])
    change = pick("object_replace", [c for c in CHANGE_CHOICES if c != "object_replace"])
    deps = pick((0, 1), [d for d in DEPENDENCY_CHOICES if d != (0, 1)])
    decoy = pick(False, [True])  # another item sharing the connective's span
    rows: list[Row] = [
        ("entity", 8, 11, "object_replace", False, None),
        ("entity", 17, 21, added_change, False, None),
        ("negative", 8, 11, "object_replace", negative_flagged, None),
        ("event", 0, 7, verb_change, verb_flagged, verb_deps),
        ("entity", 25, 30, "layout", False, None),
        (kind, 12, 16, change, False, deps),
        ("relation", 22, 24, "layout", False, (1, 4)),
    ]
    if decoy:
        rows.append(("attribute", 12, 16, "attribute", False, (1,)))
    expected = (
        kind in {"relation", "event"}
        and change == "object_replace"
        and deps is not None
        and set(deps) == {0, 1}
        and negative_flagged
        and added_change == "object_add"
        and verb_flagged
        and verb_change == "object_replace"
        and verb_deps is not None
        and bool(set(verb_deps) & {0, 1})
        and not decoy
    )
    return tuple(rows), expected


@settings(deadline=None)
@given(shape=reply_shapes())
def test_the_connective_is_folded_exactly_when_the_structure_says_so(
    shape: tuple[tuple[Row, ...], bool],
) -> None:
    rows, expected = shape
    try:
        on = shapes.ledger(SENTENCE, rows, edit_instruction=True)
    except (ValidationError, ValueError):
        event("wire refused")
        return
    if not on.requirements:
        event("binding refused")
        return
    off = shapes.ledger(SENTENCE, rows, edit_instruction=False)
    assert shapes.ledger(SENTENCE, rows, edit_instruction=True) == on  # deterministic
    folded = [f for f in on.folded_fragments if f.reason == "edit_connective"]
    event("folded" if folded else "kept")
    assert (len(folded) == 1) == expected
    kept = {(item.kind, item.text) for item in on.requirements}
    # A real relation ("on table", layout) and every entity and negative always survive.
    assert (RequirementKind.RELATION, "on") in kept
    for item in off.requirements:
        if item.kind in {
            RequirementKind.ENTITY,
            RequirementKind.NEGATIVE,
            RequirementKind.RELATION,
        } and (item.text != "with" or not folded):
            assert (item.kind, item.text) in kept
    for fragment in folded:
        assert fragment.kind in {RequirementKind.RELATION, RequirementKind.EVENT}
        assert fragment.change_kind is ChangeKind.OBJECT_REPLACE
        assert (fragment.start, fragment.end) == (12, 16)
        assert fragment.kept_start is None
    # Nothing but the connective, the flagged verb and a re-spanned negative ever leaves.
    removed = {(item.kind, item.text) for item in off.requirements} - kept
    assert removed <= {
        (RequirementKind.RELATION, "with"),
        (RequirementKind.EVENT, "with"),
        (RequirementKind.EVENT, "Replace"),
    }
    assert on.status is off.status


# --- Fix round 1 (decision 568): the repair hold and one connective per pair ------------------

CAT = "Replace the cat with a dog."


def cat_rows(*, verb_flagged: bool) -> tuple[Row, ...]:
    """Review A's F1 shape: the flagged verb cannot fold (an attribute shares its span)."""

    return (
        ("entity", 8, 15, "object_replace", False, None),
        ("entity", 21, 26, "object_add", False, None),
        ("negative", 8, 15, "object_replace", True, None),
        ("event", 0, 7, "object_replace", verb_flagged, (0,)),
        ("attribute", 0, 7, "attribute", False, (0,)),
        ("relation", 16, 20, "object_replace", False, (0, 1)),
    )


def cat_ledger() -> RequirementLedger:
    return shapes.ledger(CAT, cat_rows(verb_flagged=True), edit_instruction=True)


def test_review_a_f1_only_the_connective_folds_and_the_hold_sees_it() -> None:
    ledger = cat_ledger()
    assert [(f.reason, f.start, f.end) for f in ledger.folded_fragments] == [
        ("edit_connective", 16, 20)
    ]
    assert repair_raises_edit_command(frozenset(), ledger.folded_fragments) is True
    assert repair_raises_edit_command(frozenset({(0, 7)}), ledger.folded_fragments) is False


def test_the_planner_hold_refuses_a_repair_that_only_the_connective_fold_reveals() -> None:
    repaired = cat_ledger()
    original = shapes.envelope(CAT)

    def bindings(events: frozenset[tuple[int, int]]) -> FirstReplyBindings:
        return FirstReplyBindings(
            obligations=frozenset(),
            entity_kinds=frozenset(),
            flagged_negatives=frozenset({(8, 15)}),
            text_carriers=None,
            flagged_events=events,
        )

    assert _trusted(repaired)
    held = _hold_repair_to_first_reply(repaired, bindings(frozenset()), (), original)
    assert not _trusted(held) and REPAIR_DROPPED_REQUIREMENT_CODE in {
        item.code for item in held.diagnostics
    }
    kept = _hold_repair_to_first_reply(repaired, bindings(frozenset({(0, 7)})), (), original)
    assert kept == repaired


@pytest.mark.parametrize(("first_flagged", "refused"), [(None, True), (False, True), (True, False)])
def test_the_merged_hold_refuses_a_connective_fold_the_first_reply_did_not_flag(
    first_flagged: bool | None, refused: bool
) -> None:
    first = (
        None
        if first_flagged is None
        else SimpleNamespace(plan=shapes.payload(CAT, cat_rows(verb_flagged=first_flagged)))
    )
    verdict = repair_flag_refusal(
        shapes.envelope(CAT),
        first,  # type: ignore[arg-type]
        cat_ledger(),
        max_atomic_excerpt_units=4,
    )
    assert verdict == (REPAIR_RAISED_EDIT_FLAG if refused else None)


def test_the_hold_reads_the_connective_reason_not_only_the_verb_reason() -> None:
    connective = FoldedFragment(
        reason="edit_connective",
        kind=RequirementKind.RELATION,
        start=12,
        end=16,
        change_kind=ChangeKind.OBJECT_REPLACE,
    )
    assert repair_raises_edit_command(frozenset(), [connective])
    # Kept: the first reply flagged an order, so the connective that rests on it may fold.
    assert not repair_raises_edit_command(frozenset({(0, 7)}), [connective])
    assert not repair_raises_edit_command(frozenset(), [])


# (prompt, connective, extra constraint, taken, added) in three languages.
SECOND_ITEMS = {
    "en": ("Replace cup with vase in the same pose", "with", "in the same pose", "cup", "vase"),
    "vi": (
        "Đổi bát mì thành bát phở giữ nguyên tư thế",
        "thành",
        "giữ nguyên tư thế",
        "bát mì",
        "bát phở",
    ),
    "de": (
        "Ersetze Tasse durch Vase in derselben Pose",
        "durch",
        "in derselben Pose",
        "Tasse",
        "Vase",
    ),
}


def two_candidate_ledger(
    key: str, *, second_kind: str = "relation", second_deps: tuple[int, ...] = (0, 1)
) -> RequirementLedger:
    prompt, connective, extra, taken, added = SECOND_ITEMS[key]
    verb = prompt.split(" ", 1)[0]

    def span(text: str) -> tuple[int, int]:
        start = prompt.index(text)
        return start, start + len(text)

    rows: tuple[Row, ...] = (
        ("entity", *span(taken), "object_replace", False, None),
        ("entity", *span(added), "object_add", False, None),
        ("negative", *span(taken), "object_replace", True, None),
        ("event", *span(verb), "object_replace", True, (0,)),
        ("relation", *span(connective), "object_replace", False, (0, 1)),
        (second_kind, *span(extra), "object_replace", False, second_deps),
    )
    return shapes.ledger(prompt, rows, edit_instruction=True)


@pytest.mark.parametrize("key", sorted(SECOND_ITEMS))
@pytest.mark.parametrize("second_kind", ["relation", "event"])
@pytest.mark.parametrize("second_deps", [(0, 1), (1, 0)])
def test_two_connective_candidates_over_one_pair_fold_neither(
    key: str, second_kind: str, second_deps: tuple[int, ...]
) -> None:
    ledger = two_candidate_ledger(key, second_kind=second_kind, second_deps=second_deps)
    assert ledger.requirements, "the binding refused this shape, so the test proves nothing"
    _, connective, extra, _, _ = SECOND_ITEMS[key]
    assert reasons(ledger) == ["edit_verb_event"]
    assert ("relation", connective) in texts(ledger) and (second_kind, extra) in texts(ledger)


def test_a_second_item_that_is_not_a_candidate_does_not_block_the_connective() -> None:
    prompt, connective, extra, _, _ = SECOND_ITEMS["en"]
    extra_start = prompt.index(extra)
    start = prompt.index(connective)
    rows: tuple[Row, ...] = (
        ("entity", 8, 11, "object_replace", False, None),
        ("entity", 17, 21, "object_add", False, None),
        ("negative", 8, 11, "object_replace", True, None),
        ("event", 0, 7, "object_replace", True, (0,)),
        ("relation", start, start + len(connective), "object_replace", False, (0, 1)),
        ("relation", extra_start, extra_start + len(extra), "layout", False, (0, 1)),
    )
    ledger = shapes.ledger(prompt, rows, edit_instruction=True)
    assert sorted(reasons(ledger)) == ["edit_connective", "edit_verb_event"]
    assert ("relation", extra) in texts(ledger)


def test_two_orders_with_their_own_pairs_fold_one_connective_each() -> None:
    # The uniqueness is per (taken, added) pair: another order's connective still folds.
    prompt = "Replace cup with vase and swap hat for cap"

    def span(text: str) -> tuple[int, int]:
        return prompt.index(text), prompt.index(text) + len(text)

    rows: tuple[Row, ...] = (
        ("entity", *span("cup"), "object_replace", False, None),
        ("entity", *span("vase"), "object_add", False, None),
        ("negative", *span("cup"), "object_replace", True, None),
        ("event", *span("Replace"), "object_replace", True, (0,)),
        ("entity", *span("hat"), "object_replace", False, None),
        ("entity", *span("cap"), "object_add", False, None),
        ("negative", *span("hat"), "object_replace", True, None),
        ("event", *span("swap"), "object_replace", True, (4,)),
        ("relation", *span("with"), "object_replace", False, (0, 1)),
        ("relation", *span("for"), "object_replace", False, (4, 5)),
    )
    ledger = shapes.ledger(prompt, rows, edit_instruction=True)
    assert sorted(reasons(ledger)) == ["edit_connective"] * 2 + ["edit_verb_event"] * 2


@settings(deadline=None, max_examples=60)
@given(
    kinds=st.lists(st.sampled_from(["relation", "event"]), min_size=1, max_size=3),
    reverse=st.lists(st.booleans(), min_size=3, max_size=3),
)
def test_a_fold_never_removes_two_items_over_the_same_order_and_pair(
    kinds: list[str], reverse: list[bool]
) -> None:
    # Up to three unflagged object_replace items over one {cup, vase} pair behind one flagged order.
    prompt = "Replace cup with vase into x by y"
    spans_ = [
        (prompt.index(word), prompt.index(word) + len(word)) for word in ("with", "into", "by")
    ]
    rows: list[Row] = [
        ("entity", 8, 11, "object_replace", False, None),
        ("entity", 17, 21, "object_add", False, None),
        ("negative", 8, 11, "object_replace", True, None),
        ("event", 0, 7, "object_replace", True, (0,)),
    ]
    for (start, end), kind, flip in zip(spans_, kinds, reverse, strict=False):
        rows.append((kind, start, end, "object_replace", False, (1, 0) if flip else (0, 1)))
    try:
        ledger = shapes.ledger(prompt, tuple(rows), edit_instruction=True)
    except (ValidationError, ValueError):
        event("wire refused")
        return
    if not ledger.requirements:
        event("binding refused")
        return
    folded = [f for f in ledger.folded_fragments if f.reason == "edit_connective"]
    event(f"{len(kinds)} candidates")
    assert len(folded) == (1 if len(kinds) == 1 else 0)
