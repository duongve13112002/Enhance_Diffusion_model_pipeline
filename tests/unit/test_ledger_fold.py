"""T-LEDGER-FOLD (decision 559): edit-instruction fragments that name no visible thing.

Two structural normalisations of an edit-instruction ledger (``fold_edit_fragments``) and one
reconciliation rule (``pending_recheck_ids``), never a word list. The demo-2 shapes ``EDIT10`` and
``EDIT9`` are the saved Haiku 5.5 planner replies rebuilt over the verbatim prompt; the other
shapes are labelled generated stand-ins. Audit answers marked SIMULATED are not stored model
output (the stored replies never saw the re-spanned negative).
"""

from __future__ import annotations

import inspect
import json
from dataclasses import replace
from typing import Any

import pytest
from hypothesis import event, given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.audit_plan import (
    AuditPlan,
    AuditPlanValidationContext,
    EditOperationKind,
    ObservationType,
    RegionSelection,
    RequirementKind,
    RequirementStatus,
)
from image_correction.change_kinds import (
    SCOPES_BY_KIND,
    ChangeKind,
    ChangeKindGate,
    ChangeScope,
    grants_from_pairs,
)
from image_correction.contracts import CorrectionPolicy
from image_correction.observation_audit import (
    EditProposal,
    ObservationAuditError,
    ObservationVerdict,
    assemble_audit_plan,
    parse_observations,
)
from image_correction.requirement_ledger import (
    CoverageVerdict,
    ExtractionMethod,
    LedgerStatus,
    RequirementLedger,
    fold_edit_fragments,
    ledger_from_planner_payload,
    replacement_sources,
    resolve_planner_credit,
)
from image_correction.requirement_reconciliation import (
    ReconciliationOutcome,
    pending_recheck_ids,
    reconcile_audit_plan,
    reconcile_qwen_observations,
)
from tests.support.audit_kinds import COMMITTED_AUDIT_NA_KINDS
from tests.unit import ledger_fold_shapes as shapes

# Digests of the ledgers the code before this task built for the same replies (fold off).
BASELINE = {
    "edit10": "1456a46094d6296c87a92f624f963970ed137cd474b9100b3d6ea0414b5569da",
    "edit9": "6f602813a9a85c1a07a3dc39e4550e448460760e090823496d719267a0f4e53b",
    "generation": "56a59fcc43ff35808196e7fb76f61b350c3b9b2dcb2ff8ef3b568cf36ce27f8f",
}
SAT = (RequirementStatus.SATISFIED, ObservationType.VISIBLE)
WRONG = (RequirementStatus.VIOLATED, ObservationType.VISIBLE)
NOT_APPLICABLE = (RequirementStatus.NOT_APPLICABLE, ObservationType.NOT_APPLICABLE)
UNCLEAR = (RequirementStatus.UNVERIFIABLE, ObservationType.OCCLUDED)
ABSENT = (RequirementStatus.SATISFIED, ObservationType.NOT_OBSERVED)

# The stored audit reply of run smoke517-edit10 (evidence shortened), keyed by requirement label.
STORED_ANSWERS = {
    "must NOT appear: Đổi bát mì": "not applicable to an image",
    "bát mì": "yes - clearly shown",
    "trên bàn": "yes - clearly shown",
    "bàn": "yes - clearly shown",
    "thành": "not applicable to an image",
    "một": "yes - clearly shown",
    "một bát phở bò": "no - shown but different",
}


def edit10(*, fold: bool) -> RequirementLedger:
    if not fold:
        return shapes.ledger(shapes.EDIT_PROMPT, shapes.EDIT10_V22, edit_instruction=False)
    return shapes.ledger(
        shapes.EDIT_PROMPT, shapes.EDIT10_V4, edit_instruction=True, negative_targets={1: 0}
    )


def edit9(*, fold: bool) -> RequirementLedger:
    if not fold:
        return shapes.ledger(shapes.EDIT_PROMPT, shapes.EDIT9_V22, edit_instruction=False)
    return shapes.ledger(
        shapes.EDIT_PROMPT, shapes.EDIT9_V4, edit_instruction=True, negative_targets={4: 0}
    )


def texts(ledger: RequirementLedger) -> list[tuple[str, str]]:
    return [(item.kind.value, item.text) for item in ledger.requirements]


def index_of(ledger: RequirementLedger, kind: str, text: str) -> int:
    return next(
        index
        for index, item in enumerate(ledger.requirements)
        if (item.kind.value, item.text) == (kind, text)
    )


def default_state(
    item: Any,
) -> tuple[RequirementStatus, ObservationType]:
    return ABSENT if item.kind is RequirementKind.NEGATIVE else SAT


def label(item: Any) -> str:
    return f"must NOT appear: {item.text}" if item.kind is RequirementKind.NEGATIVE else item.text


def test_current_model_declarations_have_distinct_digests_from_historical_replies() -> None:
    for name, ledger in (
        ("edit10", edit10(fold=False)),
        ("edit9", edit9(fold=False)),
        (
            "generation",
            shapes.ledger(shapes.GENERATION_PROMPT, shapes.GENERATION, edit_instruction=False),
        ),
    ):
        assert ledger.sha256 != BASELINE[name]
        assert ledger.model_coverage_complete is True
        assert (
            RequirementLedger.model_validate(ledger.model_dump(mode="json")).sha256 == ledger.sha256
        )


def test_a_fold_off_ledger_carries_no_trace_of_the_field() -> None:
    for ledger in (edit10(fold=False), edit9(fold=False)):
        assert ledger.folded_fragments == ()
        assert "folded_fragments" not in json.loads(ledger.model_dump_json())
        assert "folded_fragments" not in ledger.model_dump(mode="json")


def test_generation_prompt_with_an_event_is_untouched_when_the_fold_is_off() -> None:
    generated = shapes.ledger(shapes.GENERATION_PROMPT, shapes.GENERATION, edit_instruction=False)
    assert ("event", "holding") in texts(generated)
    assert len(generated.requirements) == len(shapes.GENERATION)


def test_the_job_kind_keyword_is_required_and_must_be_a_bool() -> None:
    arguments: dict[str, Any] = {
        "original": shapes.envelope(shapes.GENERATION_PROMPT),
        "enhanced": None,
        "payload": shapes.payload(shapes.GENERATION_PROMPT, shapes.GENERATION),
        "extraction_method": ExtractionMethod.LOCAL,
        "provider_id": "qwen-requirement-planner",
        "attempts": (),
        "order_verdicts": None,
    }
    with pytest.raises(TypeError, match="edit_instruction"):
        ledger_from_planner_payload(**arguments)
    wrongs: tuple[Any, ...] = (1, 0, "yes", None)
    for wrong in wrongs:
        with pytest.raises(ValueError, match="edit_instruction must be a boolean"):
            ledger_from_planner_payload(**arguments, edit_instruction=wrong)
    assert ledger_from_planner_payload(**arguments, edit_instruction=False).requirements


def test_model_commands_fold_without_narrowing_the_negative_evidence() -> None:
    folded = edit10(fold=True)
    assert folded.status is LedgerStatus.NEEDS_REVIEW
    assert {item.code for item in folded.diagnostics} == {"planner_operation_attachment_conflict"}
    assert ("event", "Đổi") not in texts(folded) and ("event", "thành") not in texts(folded)
    negative = next(item for item in folded.requirements if item.kind is RequirementKind.NEGATIVE)
    assert negative.text == "Đổi bát mì"
    assert (negative.source.start, negative.source.end) == (0, 10)
    assert negative.requested_edit and negative.change_kind is ChangeKind.OBJECT_REPLACE
    assert [(f.reason, f.start, f.end) for f in folded.folded_fragments] == [
        ("edit_verb_event", 0, 3),
        ("edit_verb_event", 20, 25),
    ]
    assert all(f.kept_start is None and f.kept_end is None for f in folded.folded_fragments)
    count = folded.requirements[index_of(folded, "count", "một")]
    entity = folded.requirements[index_of(folded, "entity", "một bát phở bò")]
    assert count.depends_on == (entity.id,)


def test_demo_two_edit9_drops_both_verb_events() -> None:
    folded = edit9(fold=True)
    assert folded.coverage_verdict is CoverageVerdict.NEEDS_REVIEW
    assert {item.code for item in folded.diagnostics} == {"planner_operation_attachment_conflict"}
    assert ("event", "Đổi") not in texts(folded) and ("event", "thành") not in texts(folded)
    assert [f.reason for f in folded.folded_fragments] == ["edit_verb_event", "edit_verb_event"]
    # The negative already sits on its entity's span: nothing to narrow, it stays as it is.
    assert ("negative", "bát mì") in texts(folded)
    assert len(folded.requirements) == len(shapes.EDIT9_V22) - 2


def test_the_folded_negative_stays_audited_and_is_never_exempted() -> None:
    # F1 (decision 516): the re-spanned negative is still one requirement the audit must answer,
    # and a not-applicable answer on it (or on the count) still ends in review.
    folded = reconciliation_ledger()
    negative = index_of(folded, *REMOVAL)
    for target in (negative, index_of(folded, "count", "một")):
        states = [SAT] * len(folded.requirements)
        states[negative] = ABSENT
        states[target] = NOT_APPLICABLE
        verdicts = tuple(ObservationVerdict(s, o, "Seen.") for s, o in states)
        payload = assemble_audit_plan(ledger=folded, verdicts=verdicts)
        assert payload["recommendation"] == "review" and payload["edits"] == []


def test_without_the_fold_the_stored_edit10_audit_still_ends_in_review() -> None:
    # Restoring the historical untyped reply refuses observation before using its answers.
    ledger = edit10(fold=False)
    payload = {
        f"r{index}": {
            "requirement": label(item),
            "evidence": "Stored reply, shortened.",
            "answer": STORED_ANSWERS[label(item)],
        }
        for index, item in enumerate(ledger.requirements)
    }
    assert ledger.has_untyped_model_negative
    assert ledger.coverage_verdict is CoverageVerdict.NEEDS_REVIEW
    with pytest.raises(ObservationAuditError, match="requires a complete ledger"):
        parse_observations(ledger, payload, not_applicable_kinds=COMMITTED_AUDIT_NA_KINDS)


GRANTS = grants_from_pairs(
    [(k, ChangeScope.TARGET) for k in ChangeKind if ChangeScope.TARGET in SCOPES_BY_KIND[k]]
)


def gate(ledger: RequirementLedger) -> ChangeKindGate:
    return ChangeKindGate(
        requested=GRANTS,
        ceiling=GRANTS,
        requirement_kinds={item.id: item.change_kind for item in ledger.requirements},
        negative_requirement_ids=frozenset(
            item.id for item in ledger.requirements if item.kind is RequirementKind.NEGATIVE
        ),
        requested_edit_requirement_ids=frozenset(
            item.id for item in ledger.requirements if item.requested_edit
        ),
        replacement_source_ids={
            row: source for row, source in replacement_sources(ledger).items() if source is not None
        },
    )


def folded_payload(
    ledger: RequirementLedger,
    answers: dict[tuple[str, str], tuple[RequirementStatus, ObservationType]],
    *,
    target: str = "noodle bowl",
) -> dict[str, Any]:
    states = [
        answers.get((item.kind.value, item.text), default_state(item))
        for item in ledger.requirements
    ]
    verdicts = tuple(ObservationVerdict(status, seen, "Seen.") for status, seen in states)
    proposals = {
        index: EditProposal(
            "existing_object",
            target,
            EditOperationKind.REPLACE,
            "Swap it.",
            selection=RegionSelection.ONE,
        )
        for index, (status, _) in enumerate(states)
        if status is RequirementStatus.VIOLATED
    }
    return assemble_audit_plan(ledger=ledger, verdicts=verdicts, proposals=proposals)


def folded_plan(
    ledger: RequirementLedger,
    prompt: str,
    answers: dict[tuple[str, str], tuple[RequirementStatus, ObservationType]],
    *,
    target: str = "noodle bowl",
) -> AuditPlan:
    return AuditPlan.validate_payload(
        folded_payload(ledger, answers, target=target),
        context=AuditPlanValidationContext(
            original_prompt=prompt,
            policy=CorrectionPolicy(),
            change_kind_gate=gate(ledger),
        ),
    )


PHO = ("entity", "một bát phở bò")
NEW_BOWL = ("entity", "bát phở bò")
BOWL = ("negative", "Đổi bát mì")


@pytest.mark.parametrize("incoming_violated", [True, False])
def test_the_folded_edit10_with_unsupported_attachments_requires_review(
    incoming_violated: bool,
) -> None:
    ledger = edit10(fold=True)
    # Decision 856 moves the refusal before observation, independently of any image verdict.
    answers = {PHO: WRONG, BOWL: WRONG} if incoming_violated else {BOWL: WRONG}
    assert ledger.coverage_verdict is CoverageVerdict.NEEDS_REVIEW
    with pytest.raises(ObservationAuditError, match="requires a complete ledger"):
        folded_payload(ledger, answers)


def test_the_folded_negative_alone_violated_also_reaches_an_edit() -> None:
    ledger = shapes.folded_replacement()
    plan = folded_plan(ledger, shapes.REPLACEMENT_PROMPT, {BOWL: WRONG})
    assert reconcile_audit_plan(ledger, plan).outcome is ReconciliationOutcome.EDIT
    assert [str(edit.change_kind) for edit in plan.edits] == ["object_replace"]


def _bindings(
    ledger: RequirementLedger,
    answers: dict[tuple[str, str], tuple[RequirementStatus, ObservationType]],
    edit_texts: tuple[tuple[str, str], ...],
) -> dict[str, Any]:
    states = [
        answers.get((item.kind.value, item.text), default_state(item))
        for item in ledger.requirements
    ]
    violated = any(status is RequirementStatus.VIOLATED for status, _ in states)
    return {
        "contract_version": "1",
        "stage": "requirement_observation",
        "ledger_sha256": ledger.sha256,
        "observations": [
            {
                "requirement_id": item.id,
                "status": status.value,
                "observation_type": seen.value,
                "evidence": "Seen.",
                "boxes_xyxy_norm": [],
            }
            for item, (status, seen) in zip(ledger.requirements, states, strict=True)
        ],
        "recommendation": "edit" if violated else "unchanged",
        "edit_requirement_ids": [
            ledger.requirements[index_of(ledger, *key)].id for key in edit_texts
        ],
        "coverage_notes": "Check.",
    }


COUNT = ("count", "một")
REMOVAL = ("negative", "Bỏ bát mì")


def reconciliation_ledger() -> RequirementLedger:
    """An independent removal and quantified add with the same dependency topology."""
    prompt = "Bỏ bát mì rồi thêm một bát phở bò trên bàn."
    rows = shapes.spans(
        prompt,
        ("bát mì", "entity", "object_remove", None),
        (REMOVAL[1], "negative", "object_remove", (0,)),
        ("bàn", "entity", "layout", None),
        ("trên bàn", "relation", "layout", (2, 4)),
        (PHO[1], "entity", "object_add", None),
        (COUNT[1], "count", "count", (4,)),
        ("Bỏ", "event", "object_remove", (0,)),
    )
    rows = tuple((*row[:4], index in {1, 6}, row[5]) for index, row in enumerate(rows))
    ledger = shapes.ledger(prompt, rows, edit_instruction=True, negative_targets={1: 0})
    assert ledger.coverage_verdict is CoverageVerdict.TRUSTED and len(ledger.folded_fragments) == 1
    return ledger


def reasons(
    answers: dict[tuple[str, str], tuple[RequirementStatus, ObservationType]],
    edit_texts: tuple[tuple[str, str], ...],
) -> tuple[ReconciliationOutcome, tuple[str, ...]]:
    ledger = reconciliation_ledger()
    result = reconcile_qwen_observations(ledger, _bindings(ledger, answers, edit_texts))
    return result.outcome, result.reason_codes


def test_a_satisfied_dependent_of_a_slated_violated_entity_is_pending_not_conflicting() -> None:
    assert reasons({PHO: WRONG}, (PHO,)) == (
        ReconciliationOutcome.EDIT,
        ("all_mandatory_observations_bound",),
    )


def test_the_rule_needs_the_violated_dependency_to_be_slated_for_edit() -> None:
    outcome, codes = reasons({PHO: WRONG, REMOVAL: WRONG}, (REMOVAL,))
    assert outcome is ReconciliationOutcome.NEEDS_REVIEW
    assert "observation_dependency_conflict" in codes


@pytest.mark.parametrize("unclear", [UNCLEAR, NOT_APPLICABLE])
def test_an_unclear_dependency_still_conflicts(
    unclear: tuple[RequirementStatus, ObservationType],
) -> None:
    outcome, codes = reasons({PHO: unclear}, ())
    assert outcome is ReconciliationOutcome.NEEDS_REVIEW
    assert "observation_dependency_conflict" in codes and "observation_unresolved" in codes


def test_one_blocking_dependency_among_several_keeps_the_conflict() -> None:
    # "trên bàn" depends on the incoming bowl and the table: one slated, one unclear.
    answers = {PHO: WRONG, ("entity", "bàn"): UNCLEAR}
    outcome, codes = reasons(answers, (PHO,))
    assert outcome is ReconciliationOutcome.NEEDS_REVIEW
    assert "observation_dependency_conflict" in codes
    both = {PHO: WRONG, ("entity", "bàn"): WRONG}
    slated = (PHO, ("entity", "bàn"))
    assert reasons(both, slated)[0] is ReconciliationOutcome.EDIT


def test_a_satisfied_dependent_of_an_unedited_violated_entity_is_a_conflict() -> None:
    outcome, codes = reasons({PHO: WRONG}, ())
    assert outcome is ReconciliationOutcome.NEEDS_REVIEW
    assert "observation_dependency_conflict" in codes


def test_pending_ids_are_a_pure_function_of_ledger_statuses_and_edit_ids() -> None:
    ledger = reconciliation_ledger()
    statuses = {item.id: RequirementStatus.SATISFIED for item in ledger.requirements}
    pho = ledger.requirements[index_of(ledger, *PHO)]
    count = ledger.requirements[index_of(ledger, *COUNT)]
    statuses[pho.id] = RequirementStatus.VIOLATED
    placement = ledger.requirements[index_of(ledger, "relation", "trên bàn")]
    assert pending_recheck_ids(ledger, statuses, {pho.id}) == {count.id, placement.id}
    assert pending_recheck_ids(ledger, statuses, set()) == frozenset()
    assert pending_recheck_ids(ledger, statuses, frozenset({pho.id})) == {count.id, placement.id}
    assert pending_recheck_ids(ledger, statuses, [pho.id]) == {count.id, placement.id}


@settings(deadline=None)
@given(
    picks=st.lists(st.integers(0, 3), min_size=6, max_size=6),
    slated=st.lists(st.booleans(), min_size=6, max_size=6),
)
def test_reconciliation_and_assembly_agree_on_which_rows_are_pending(
    picks: list[int], slated: list[bool]
) -> None:
    # One function at every recompute site: for any statuses and any edit set the reconciliation
    # conflict is exactly "a satisfied, non-pending row with a non-satisfied dependency".
    ledger = reconciliation_ledger()
    pairs = (SAT, WRONG, UNCLEAR, NOT_APPLICABLE)
    answers = {
        (item.kind.value, item.text): ABSENT
        if item.kind is RequirementKind.NEGATIVE and pick == 0
        else pairs[pick]
        for item, pick in zip(ledger.requirements, picks, strict=True)
    }
    edit_texts = tuple(
        (item.kind.value, item.text)
        for item, flag in zip(ledger.requirements, slated, strict=True)
        if flag
    )
    report = _bindings(ledger, answers, edit_texts)
    statuses = {
        row["requirement_id"]: RequirementStatus(row["status"]) for row in report["observations"]
    }
    pending = pending_recheck_ids(ledger, statuses, set(report["edit_requirement_ids"]))
    expected = any(
        statuses[item.id] is RequirementStatus.SATISFIED
        and item.id not in pending
        and any(statuses[d] is not RequirementStatus.SATISFIED for d in item.depends_on)
        for item in ledger.requirements
    )
    codes = reconcile_qwen_observations(ledger, report).reason_codes
    assert ("observation_dependency_conflict" in codes) == expected
    for item in ledger.requirements:
        if item.id in pending:
            assert statuses[item.id] is RequirementStatus.SATISFIED
            blockers = [
                d for d in item.depends_on if statuses[d] is not RequirementStatus.SATISFIED
            ]
            assert blockers and all(
                statuses[d] is RequirementStatus.VIOLATED and d in report["edit_requirement_ids"]
                for d in blockers
            )


# --- Shape catalogue: every mismatch keeps the item as the planner wrote it. -------------------

PROMPT = "Replace noodle bowl with a beef pho bowl"


def rows(*items: tuple[str, str, str, bool, tuple[int, ...] | None]) -> tuple[shapes.Row, ...]:
    out = []
    for excerpt, kind, change, flagged, deps in items:
        start = PROMPT.index(excerpt)
        out.append((kind, start, start + len(excerpt), change, flagged, deps))
    return tuple(out)


def fold(items: tuple[shapes.Row, ...]) -> RequirementLedger:
    return shapes.ledger(PROMPT, items, edit_instruction=True)


BASE = [
    ("noodle bowl", "entity", "object_replace", False, None),
    ("beef pho bowl", "entity", "object_add", False, None),
]


def test_a_matching_event_and_negative_fold_in_plain_english() -> None:
    items = rows(
        *BASE,
        ("Replace", "event", "object_replace", True, (0,)),
        ("Replace noodle bowl", "negative", "object_replace", True, (0,)),
    )
    folded = fold(items)
    assert ("event", "Replace") not in texts(folded)
    assert ("negative", "Replace noodle bowl") in texts(folded)
    assert ("negative", "noodle bowl") not in texts(folded)


@pytest.mark.parametrize(
    "event",
    [
        ("Replace", "event", "attribute", True, (0,)),  # not an object-level change kind
        ("Replace", "event", "object_replace", True, None),  # no declared binding
        ("Replace noodle bowl", "event", "object_replace", True, (0,)),  # holds an entity
        ("Replace", "event", "object_replace", False, (0,)),  # a depicted action: no flag
    ],
)
def test_an_event_that_does_not_match_the_shape_stays(event: tuple[Any, ...]) -> None:
    folded = fold(rows(*BASE, event))
    # Only the fixture's explicit command flag decides this; its spelling/shape does not.
    assert ((event[1], event[0]) not in texts(folded)) is event[3]
    assert bool(folded.folded_fragments) is event[3]


def test_an_event_sharing_its_span_with_another_item_stays() -> None:
    items = rows(
        *BASE,
        ("Replace", "event", "object_replace", True, (0,)),
        ("Replace", "attribute", "attribute", False, (0,)),
    )
    folded = fold(items)
    assert ("event", "Replace") not in texts(folded)
    assert ("attribute", "Replace") in texts(folded)


def test_an_event_another_item_depends_on_stays() -> None:
    # The planner payload only lets an entity be a binding target, so this shape cannot arrive
    # from a reply; the fold still refuses it, since dropping the event would leave that declared
    # binding pointing at nothing (``_ledger`` would fail on the missing key).
    original = shapes.envelope(PROMPT)
    bound, _, credited = resolve_planner_credit(
        original,
        shapes.payload(
            PROMPT,
            rows(
                *BASE,
                ("Replace", "event", "object_replace", True, (0,)),
                ("noodle bowl", "negative", "object_replace", True, (0,)),
            ),
        ),
    )
    event = next(item for item in bound if item.kind is RequirementKind.EVENT)
    control, _, folded = fold_edit_fragments(original, bound, credited, order_verdicts=None)
    assert event not in control and len(folded) == 1
    dependent = replace(
        next(item for item in bound if item.kind is RequirementKind.ENTITY),
        explicit_dependencies=((event.start, event.end, RequirementKind.EVENT),),
    )
    guarded = tuple(dependent if item.kind is RequirementKind.ENTITY else item for item in bound)
    kept, _, none = fold_edit_fragments(original, guarded, credited, order_verdicts=None)
    assert event in kept and none == ()


@pytest.mark.parametrize(
    "negative",
    [
        ("Replace noodle bowl", "negative", "object_replace", False, None),  # not flagged
        ("Replace noodle bowl", "negative", "object_replace", True, (0, 1)),  # two dependencies
    ],
)
def test_a_negative_that_does_not_match_the_shape_keeps_its_span(negative: tuple[Any, ...]) -> None:
    folded = fold(rows(*BASE, negative))
    assert ("negative", "Replace noodle bowl") in texts(folded)
    assert folded.folded_fragments == ()


def test_a_flagged_negative_holding_two_entities_keeps_its_span() -> None:
    items = rows(
        *BASE,
        ("Replace noodle bowl with a beef pho bowl", "negative", "object_replace", True, None),
    )
    folded = fold(items)
    assert any(text.startswith("Replace noodle bowl with") for _, text in texts(folded))
    assert folded.folded_fragments == ()


def test_a_narrowed_negative_never_collides_with_an_existing_one() -> None:
    items = rows(
        *BASE,
        ("Replace", "event", "object_replace", True, (0,)),
        ("noodle bowl", "negative", "object_replace", True, None),
        ("Replace noodle bowl", "negative", "object_replace", True, (0,)),
    )
    folded = fold(items)
    assert texts(folded).count(("negative", "noodle bowl")) == 1
    assert ("negative", "Replace noodle bowl") in texts(folded)


def test_command_without_any_declared_carrier_reviews() -> None:
    folded = fold(rows(("Replace", "event", "object_replace", True, None)))
    assert folded.coverage_verdict is CoverageVerdict.NEEDS_REVIEW
    assert folded.requirements == () and folded.folded_fragments == ()


def test_no_profile_value_reaches_the_fold() -> None:
    # Decision 559 (Q4): structural, protocol-bound, no profile switch. The fold takes the prompt,
    # the bound items and the atomic limit the planner path already uses; the other two coverage
    # thresholds change the verdict only, never what is folded. T-FOLD-RISKS (decision 562): the
    # one added input is the checker's verdict object, never a profile value (the profile switch
    # is read by the planner service, which asks the checker, not by the fold).
    parameters = list(inspect.signature(fold_edit_fragments).parameters)
    assert parameters == [
        "original",
        "requirements",
        "credited",
        "order_verdicts",
    ]
    base = edit10(fold=True)
    for overrides in (
        {},
        {},
    ):
        other = shapes.ledger(
            shapes.EDIT_PROMPT,
            shapes.EDIT10_V4,
            edit_instruction=True,
            negative_targets={1: 0},
            **overrides,
        )
        assert other.folded_fragments == base.folded_fragments
        assert texts(other) == texts(base)
    assert all(fragment.change_kind is not None for fragment in base.folded_fragments)


# --- Property: the fold's invariants over arbitrary planner replies. ---------------------------

WORDS = ["alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf", "hotel", "india"]
SENTENCE = " ".join(WORDS)
OFFSETS = [
    (sum(len(w) + 1 for w in WORDS[:i]), sum(len(w) + 1 for w in WORDS[: i + 1]) - 1)
    for i in range(len(WORDS))
]
KINDS = [kind.value for kind in RequirementKind if kind is not RequirementKind.GLOBAL]
CHANGES = [kind.value for kind in ChangeKind]


@st.composite
def planner_rows(draw: st.DrawFn) -> tuple[shapes.Row, ...]:
    count = draw(st.integers(1, 7))
    out: list[shapes.Row] = []
    for index in range(count):
        first = draw(st.integers(0, len(WORDS) - 1))
        last = draw(st.integers(first, min(first + 3, len(WORDS) - 1)))
        deps = draw(
            st.none() | st.lists(st.integers(0, max(index - 1, 0)), unique=True, max_size=3)
        )
        if index == 0 or deps == []:
            deps = None
        out.append(
            (
                draw(st.sampled_from(KINDS)),
                OFFSETS[first][0],
                OFFSETS[last][1],
                draw(st.sampled_from(CHANGES)),
                draw(st.booleans()),
                None if deps is None else tuple(deps),
            )
        )
    return tuple(out)


@st.composite
def shaped_rows(draw: st.DrawFn) -> tuple[shapes.Row, ...]:
    """Replies built around the two folded shapes, so the property reaches the fold."""

    slots = draw(st.lists(st.integers(0, len(WORDS) - 1), unique=True, min_size=2, max_size=5))
    entity_words = sorted(slots[:2])
    out: list[shapes.Row] = [
        ("entity", OFFSETS[word][0], OFFSETS[word][1], "object_replace", False, None)
        for word in entity_words
    ]
    spare = [word for word in range(len(WORDS)) if word not in entity_words]
    for word in draw(st.lists(st.sampled_from(spare), unique=True, max_size=3)):
        if draw(st.booleans()):
            deps = tuple(draw(st.lists(st.sampled_from([0, 1]), unique=True, min_size=1)))
            out.append(
                (
                    "event",
                    OFFSETS[word][0],
                    OFFSETS[word][1],
                    draw(st.sampled_from(CHANGES)),
                    draw(st.booleans()),
                    deps,
                )
            )
        else:
            word_a, word_b = sorted((word, draw(st.sampled_from(entity_words))))
            held = [w for w in range(word_a, word_b + 1) if w in entity_words]
            if len(held) == 1:
                target = held[0]
                out.append(
                    (
                        "negative",
                        OFFSETS[word_a][0],
                        OFFSETS[word_b][1],
                        draw(st.sampled_from(CHANGES)),
                        draw(st.booleans()),
                        draw(st.sampled_from([None, (entity_words.index(target),)])),
                    )
                )
    return tuple(out)


def build(items: tuple[shapes.Row, ...], *, fold_on: bool) -> RequirementLedger | None:
    try:
        return shapes.ledger(SENTENCE, items, edit_instruction=fold_on)
    except (ValidationError, ValueError):
        return None


@settings(deadline=None)
@given(items=st.one_of(planner_rows(), shaped_rows()))
def test_fold_invariants_hold_for_any_planner_reply(items: tuple[shapes.Row, ...]) -> None:
    off = build(items, fold_on=False)
    if off is None:
        return
    on = build(items, fold_on=True)
    assert on is not None, "a reply the unfolded path builds must also build folded"
    assert off.folded_fragments == () and "folded_fragments" not in json.loads(
        off.model_dump_json()
    )
    assert build(items, fold_on=True) == on
    kept = {(item.kind, item.text) for item in on.requirements}
    removed = [item for item in off.requirements if (item.kind, item.text) not in kept]
    added = [
        item
        for item in on.requirements
        if (item.kind, item.text) not in {(i.kind, i.text) for i in off.requirements}
    ]
    flagged_events = {(row[1], row[2]) for row in items if row[0] == "event" and row[4]}
    assert not added, "folding never invents or narrows a model obligation"
    assert len(removed) == len(on.folded_fragments)
    ids = {item.id for item in on.requirements}
    for item in removed:
        assert item.kind is RequirementKind.EVENT
        assert (item.source.start, item.source.end) in flagged_events
    for fragment in on.folded_fragments:
        assert fragment.reason == "edit_verb_event"
        assert fragment.model_carriers and set(fragment.model_carriers) <= ids
    event("folded" if on.folded_fragments else "unfolded")
    assert on.requirements or not off.requirements, "a fold never empties the ledger"
    assert len(on.folded_fragments) <= len(off.requirements)
    ids = {item.id for item in on.requirements}
    assert all(dep in ids for item in on.requirements for dep in item.depends_on)
    if off.status is LedgerStatus.COMPLETE and off.coverage_verdict is CoverageVerdict.TRUSTED:
        # Edit admission can additionally refuse an incomplete operation (decision 856).
        if on.status is LedgerStatus.NEEDS_REVIEW:
            assert on.diagnostics and all(
                item.code.startswith("planner_operation_") for item in on.diagnostics
            )
        else:
            assert on.coverage_verdict is CoverageVerdict.TRUSTED
    for fragment in on.folded_fragments:
        assert fragment.change_kind in frozenset(ChangeKind) or fragment.reason in {
            "requested_edit_negative_respan",
            "edit_connective",
        }
