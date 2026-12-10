"""CPU regressions for verifier projections of planner-typed negative spans."""

from __future__ import annotations

from functools import partial
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.audit_plan import (
    AuditPlan,
    AuditPlanValidationContext,
    RequirementKind,
    RequirementStatus,
)
from image_correction.contracts import CorrectionPolicy
from image_correction.generation_acceptance import (
    build_generation_verification_request,
    judge_candidate,
)
from image_correction.observation_audit import assemble_audit_plan, preservation_goals
from image_correction.observation_audit import observation_schema as _observation_schema
from image_correction.observation_audit import parse_observations as _parse_observations
from image_correction.requirement_ledger import (
    CarrierRow,
    RequirementLedger,
    negative_carrier_rows,
)
from image_correction.requirement_reconciliation import (
    NEGATIVE_CARRIER_EVIDENCE,
    NEGATIVE_EDIT_CARRIER_PREFIX,
    ReconciliationOutcome,
    plan_inapplicable_requirement_ids,
    reconcile_audit_plan,
)
from image_correction.support_assembly import frozen_requirements
from image_correction.vlm_diagnostic import verification_requirements
from tests.support.audit_kinds import COMMITTED_AUDIT_NA_KINDS
from tests.support.planner_payload import model_item, model_ledger
from tests.unit.generation_acceptance_doubles import (
    JOB_ID,
    LISTED_GATE,
    generation_candidate,
    report_for_request,
)

# Decision 930: the verdict call names the committed N/A kinds.
observation_schema = partial(_observation_schema, not_applicable_kinds=COMMITTED_AUDIT_NA_KINDS)
parse_observations = partial(_parse_observations, not_applicable_kinds=COMMITTED_AUDIT_NA_KINDS)

_VIETNAMESE = "Cô gái mặc áo dài đỏ, không đội nón lá"


@pytest.mark.parametrize("garment_end", [20, 17], ids=["retry1", "retry2"])
def test_r6e_hat_carrier_binds_the_negative_without_a_positive_check(garment_end: int) -> None:
    # Planner detail rows from the two saved r6e job records (one synthetic candidate).
    spans = [(0, 6), (11, garment_end), (18, 20), (7, 10), (32, 38), (22, 38)]
    kinds = ["entity", "entity", "attribute", "event", "entity", "negative"]
    changes = ["object_add", "object_add", "attribute", "object_add", "object_add", "object_add"]
    dependencies = {2: [1], 3: [0, 1], 5: [0, 4]}
    items = []
    for index, ((start, end), kind, change) in enumerate(zip(spans, kinds, changes, strict=True)):
        args = (_VIETNAMESE, _VIETNAMESE[start:end], kind)
        if kind == "negative":
            items.append(
                model_item(*args, change_kind=change, depends_on=[0, 4], negative_target=4)
            )
        elif index in dependencies:
            items.append(model_item(*args, change_kind=change, depends_on=dependencies[index]))
        else:
            items.append(model_item(*args, change_kind=change))
    ledger = model_ledger(_VIETNAMESE, items, provider_id="claude")
    assert {(item.source.start, item.source.end) for item in ledger.requirements} == set(spans)
    hat = next(item for item in ledger.requirements if item.text == "nón lá")
    negative = next(item for item in ledger.requirements if item.kind is RequirementKind.NEGATIVE)
    assert hat.id in negative.depends_on
    candidate = generation_candidate(0)
    request = build_generation_verification_request(
        job_id=JOB_ID,
        candidate=candidate,
        ledger=ledger,
        original_prompt=_VIETNAMESE,
        references=(),
        planner_provider_id="claude",
        planner_model_id="claude-haiku-5-5",
    )
    assert [row.requirement_id for row in request.requirements] == [
        item.id for item in ledger.requirements if item.id != hat.id
    ]
    label = next(row.text for row in request.requirements if row.requirement_id == negative.id)
    assert "Excluded entity:" in label and "(nón lá)" in label
    assert "Required visible context:" in label and "(Cô gái)" in label
    verdict = judge_candidate(
        job_id=JOB_ID,
        candidate=candidate,
        ledger=ledger,
        report=report_for_request(request),
        count_gate=LISTED_GATE,
    )
    assert verdict.passed and verdict.mandatory_satisfied == 5


def _english_ledger(
    noun: str, *, independent: bool, edit: bool = False
) -> tuple[str, RequirementLedger]:
    carrier = f"any {noun}"
    negative = f"without {carrier}"
    positive = f"{noun} on the table"
    prompt = f"{positive}, portrait {negative}" if independent else f"portrait {negative}"
    items = [
        model_item(prompt, "portrait", "entity"),
        model_item(prompt, carrier, "entity"),
        model_item(prompt, negative, "negative", depends_on=[1], negative_target=1),
    ]
    if independent:
        items.append(model_item(prompt, positive, "entity"))
    return prompt, model_ledger(prompt, items, edit_instruction=edit)


@given(noun=st.text(alphabet="bdfgjkmqvz", min_size=1, max_size=12), independent=st.booleans())
def test_only_independently_typed_mentions_become_positive_checks(
    noun: str, independent: bool
) -> None:
    prompt, ledger = _english_ledger(noun, independent=independent)
    request = build_generation_verification_request(
        job_id=JOB_ID,
        candidate=generation_candidate(0),
        ledger=ledger,
        original_prompt=prompt,
        references=(),
        planner_provider_id="local",
        planner_model_id="planner-double",
    )
    expected = {"portrait", f"{noun} on the table"} if independent else {"portrait"}
    assert {
        row.text for row in request.requirements if row.kind is RequirementKind.ENTITY
    } == expected
    assert any(row.kind is RequirementKind.NEGATIVE for row in request.requirements)


@pytest.mark.parametrize("edit", [True, False], ids=["edit", "generate-then-edit"])
def test_correction_never_judges_or_reopens_the_negative_carrier(edit: bool) -> None:
    prompt, ledger = _english_ledger("hat", independent=True, edit=edit)
    carrier_index, carrier = next(
        (index, item) for index, item in enumerate(ledger.requirements) if item.text == "any hat"
    )
    schema = observation_schema(ledger)
    assert f"r{carrier_index}" not in schema["required"]
    reply = {
        key: {
            "requirement": schema["properties"][key]["properties"]["requirement"]["const"],
            "evidence": "Test observation.",
            "answer": schema["properties"][key]["properties"]["answer"]["enum"][0],
        }
        for key in schema["required"]
    }
    verdicts = parse_observations(ledger, reply)
    assert verdicts[carrier_index].status is RequirementStatus.NOT_APPLICABLE
    policy = CorrectionPolicy()
    assembled = assemble_audit_plan(ledger=ledger, verdicts=verdicts)
    plan = AuditPlan.validate_payload(
        assembled, context=AuditPlanValidationContext(original_prompt=prompt, policy=policy)
    )
    assert reconcile_audit_plan(ledger, plan).outcome is ReconciliationOutcome.NO_OP
    for automatic_boxes in (False, True):
        rows = {
            row.requirement_id: row
            for row in frozen_requirements(plan, automatic_boxes=automatic_boxes)
        }
        assert not rows[carrier.id].applicable
        assert not rows[carrier.id].placer_not_applicable
        assert all(row.applicable for key, row in rows.items() if key != carrier.id)


def test_explicit_removal_target_is_located_on_source_and_closed_on_candidate() -> None:
    prompt = "Remove any hat"
    ledger = model_ledger(
        prompt,
        [
            model_item(prompt, "any hat", "entity", change_kind="object_remove"),
            model_item(
                prompt,
                prompt,
                "negative",
                change_kind="object_remove",
                requested_edit=True,
                depends_on=[0],
                negative_target=0,
            ),
        ],
        edit_instruction=True,
    )
    schema = observation_schema(ledger)
    assert len(schema["required"]) == 2
    reply = {}
    for key in schema["required"]:
        item = schema["properties"][key]["properties"]
        label = item["requirement"]["const"]
        reply[key] = {
            "requirement": label,
            "evidence": "The hat is visible in SOURCE.",
            "answer": "no - it is present" if label != "any hat" else "yes - clearly shown",
        }
    verdicts = parse_observations(ledger, reply)
    assert {verdict.status for verdict in verdicts} == {
        RequirementStatus.SATISFIED,
        RequirementStatus.VIOLATED,
    }
    plan = AuditPlan.validate_payload(
        assemble_audit_plan(ledger=ledger, verdicts=verdicts),
        context=AuditPlanValidationContext(original_prompt=prompt, policy=CorrectionPolicy()),
    )
    carrier = next(item.id for item in ledger.requirements if item.kind is RequirementKind.ENTITY)
    assert plan_inapplicable_requirement_ids(plan) == (carrier,)
    assert (
        next(
            row
            for row in frozen_requirements(plan, automatic_boxes=True)
            if row.requirement_id == carrier
        ).applicable
        is False
    )


def _request(prompt: str, ledger: RequirementLedger) -> list[tuple[RequirementKind, str]]:
    request = build_generation_verification_request(
        job_id=JOB_ID,
        candidate=generation_candidate(0),
        ledger=ledger,
        original_prompt=prompt,
        references=(),
        planner_provider_id="local",
        planner_model_id="planner-double",
    )
    return [(row.kind, row.text) for row in request.requirements]


def _first_answers(schema: dict[str, Any]) -> dict[str, dict[str, str]]:
    properties = schema["properties"]
    return {
        key: {
            "requirement": properties[key]["properties"]["requirement"]["const"],
            "evidence": "Test observation.",
            "answer": properties[key]["properties"]["answer"]["enum"][0],
        }
        for key in schema["required"]
    }


@pytest.mark.parametrize(
    ("prompt", "clause", "entities", "depends_on", "positive"),
    [
        (
            "a red boat on the sea, no people",
            "no people",
            ["a red boat", "the sea", "people"],
            [2],
            {"a red boat", "the sea"},
        ),
        (
            "a man with a dog but without a hat",
            "without a hat",
            ["a man", "a dog", "a hat"],
            [2],
            {"a man", "a dog"},
        ),
        # Target unclear (subject and object both inside): nothing folds, nothing is dropped.
        (
            "a man with a dog but without a hat",
            "a man with a dog but without a hat",
            ["a man", "a dog", "a hat"],
            [0, 2],
            {"a man", "a dog", "a hat"},
        ),
    ],
    ids=["boat-sea", "man-dog", "ambiguous-target"],
)
def test_a_wide_negative_span_folds_only_its_typed_target(
    prompt: str, clause: str, entities: list[str], depends_on: list[int], positive: set[str]
) -> None:
    items = [model_item(prompt, text, "entity") for text in entities]
    items.append(model_item(prompt, clause, "negative", depends_on=depends_on, negative_target=2))
    ledger = model_ledger(prompt, items)
    if clause == prompt:
        assert ledger.coverage_verdict.value == "needs_review"
        assert not ledger.negative_carrier_ids()
        return
    rows = _request(prompt, ledger)
    assert {text for kind, text in rows if kind is RequirementKind.ENTITY} == positive
    assert sum(kind is RequirementKind.NEGATIVE for kind, _ in rows) == 1
    texts = {item.id: item.text for item in ledger.requirements}
    assert {texts[i] for i in ledger.negative_carrier_ids()} == set(entities) - positive
    assert {text for _, text in verification_requirements(ledger)} >= positive


@pytest.mark.parametrize(
    ("prompt", "rows", "folded"),
    [
        (
            "Cô gái, không đội nón lá đỏ",
            [
                ("Cô gái", "entity", None),
                ("nón lá", "entity", None),
                ("đỏ", "attribute", [1]),
                ("không đội nón lá đỏ", "negative", [0, 1]),
            ],
            {"nón lá", "đỏ"},
        ),
        (
            "Một cô gái, không có hai con mèo",
            [
                ("cô gái", "entity", None),
                ("con mèo", "entity", None),
                ("hai con mèo", "count", [1]),
                ("không có hai con mèo", "negative", [1]),
            ],
            {"con mèo", "hai con mèo"},
        ),
    ],
    ids=["attribute", "count"],
)
def test_rows_about_the_negated_target_fold_into_the_negative(
    prompt: str, rows: list[tuple[str, str, list[int] | None]], folded: set[str]
) -> None:
    def items() -> list[dict[str, Any]]:
        return [
            model_item(prompt, text, kind)
            if deps is None
            else model_item(
                prompt,
                text,
                kind,
                depends_on=deps,
                negative_target=1 if kind == "negative" else "none",
            )
            for text, kind, deps in rows
        ]

    ledger = model_ledger(prompt, items(), provider_id="claude")
    texts = {item.id: item.text for item in ledger.requirements}
    assert {texts[i] for i in ledger.negative_carrier_ids()} == folded
    judged = _request(prompt, ledger)
    assert [kind for kind, _ in judged] == [RequirementKind.ENTITY, RequirementKind.NEGATIVE]
    request = build_generation_verification_request(
        job_id=JOB_ID,
        candidate=generation_candidate(0),
        ledger=ledger,
        original_prompt=prompt,
        references=(),
        planner_provider_id="claude",
        planner_model_id="claude-haiku-5-5",
    )
    verdict = judge_candidate(
        job_id=JOB_ID,
        candidate=generation_candidate(0),
        ledger=ledger,
        report=report_for_request(request),
        count_gate=LISTED_GATE,
    )
    assert verdict.passed and verdict.mandatory_satisfied == 2
    assert verdict.count_basis == "no_count_requirement"

    # Edit path: folded rows are never asked, reconcile without a dependency conflict and stay
    # closed after the edit.
    edit = model_ledger(prompt, items(), provider_id="claude", edit_instruction=True)
    schema = observation_schema(edit)
    assert len(schema["required"]) == 2
    verdicts = parse_observations(edit, _first_answers(schema))
    plan = AuditPlan.validate_payload(
        assemble_audit_plan(ledger=edit, verdicts=verdicts),
        context=AuditPlanValidationContext(original_prompt=prompt, policy=CorrectionPolicy()),
    )
    assert reconcile_audit_plan(edit, plan).outcome is ReconciliationOutcome.NO_OP
    edit_texts = {item.id: item.text for item in edit.requirements}
    closed = {
        edit_texts[row.requirement_id]
        for row in frozen_requirements(plan, automatic_boxes=True)
        if not row.applicable
    }
    assert closed == folded


@pytest.mark.parametrize(
    ("depends_on", "removed"), [([0], {"the hat"}), ([0, 1], set())], ids=["one", "both"]
)
def test_an_edit_removal_never_drops_the_kept_entity(
    depends_on: list[int], removed: set[str]
) -> None:
    prompt = "Remove the hat and keep the dog"
    ledger = model_ledger(
        prompt,
        [
            model_item(prompt, "the hat", "entity", change_kind="object_remove"),
            model_item(prompt, "the dog", "entity"),
            model_item(
                prompt,
                "Remove the hat" if removed else prompt,
                "negative",
                change_kind="object_remove",
                requested_edit=True,
                depends_on=depends_on,
                negative_target=0,
            ),
        ],
        edit_instruction=True,
    )
    texts = {item.id: item.text for item in ledger.requirements}
    assert {texts[i] for i in ledger.negative_carrier_ids()} == removed
    assert not ledger.negative_carrier_ids(include_edit_targets=False)
    assert "the dog" in {text for _, text in verification_requirements(ledger)}
    if not removed:
        assert ledger.coverage_verdict.value == "needs_review"
        return
    schema = observation_schema(ledger)
    reply = {}
    for key in schema["required"]:
        label = schema["properties"][key]["properties"]["requirement"]["const"]
        shown = label in {"the hat", "the dog"}
        reply[key] = {
            "requirement": label,
            "evidence": "Seen in SOURCE.",
            "answer": "yes - clearly shown" if shown else "no - it is present",
        }
    goals = preservation_goals(ledger, parse_observations(ledger, reply))
    assert "the dog" in goals
    assert ("the hat" in goals) is not bool(removed)


@pytest.mark.parametrize(
    ("span", "carrier"),
    [
        ((10, 20), True),
        ((12, 18), True),
        ((5, 15), False),
        ((15, 25), False),
        ((5, 10), False),
        ((20, 25), False),
    ],
    ids=["equal", "inside", "straddles-start", "straddles-end", "abuts-start", "abuts-end"],
)
def test_carrier_needs_containment_not_overlap(span: tuple[int, int], carrier: bool) -> None:
    rows = (
        CarrierRow("q0", RequirementKind.ENTITY, *span, (), False),
        CarrierRow("q1", RequirementKind.NEGATIVE, 10, 20, ("q0",), False, "q0"),
    )
    expected = frozenset({"q0"}) if carrier else frozenset()
    assert negative_carrier_rows(rows, include_edit_targets=True) == expected


@pytest.mark.parametrize(
    ("negative_end", "red_span", "expected"),
    [(15, (17, 20), frozenset()), (20, (16, 19), frozenset({"hat", "red"}))],
    ids=["positive-dependent-outside-unfolds", "dependent-inside-folds"],
)
def test_a_folded_target_a_positive_row_needs_is_unfolded(
    negative_end: int, red_span: tuple[int, int], expected: frozenset[str]
) -> None:
    # "a girl, no hat, red": a positive ``red`` outside the negative span rests on ``hat``, so
    # the hat is ambiguous and keeps its positive check; inside the span ``red`` folds with it.
    rows = (
        CarrierRow("girl", RequirementKind.ENTITY, 0, 6, (), False),
        CarrierRow("hat", RequirementKind.ENTITY, 12, 15, (), False),
        CarrierRow("no", RequirementKind.NEGATIVE, 9, negative_end, ("hat",), False, "hat"),
        CarrierRow("red", RequirementKind.ATTRIBUTE, *red_span, ("hat",), False),
    )
    for include_edit_targets in (True, False):
        assert negative_carrier_rows(rows, include_edit_targets=include_edit_targets) == expected


@pytest.mark.parametrize("forgery", ["edit-prefix", "not-applicable"])
def test_a_forged_carrier_marker_on_a_positive_row_goes_to_review(forgery: str) -> None:
    prompt, ledger = _english_ledger("hat", independent=True, edit=True)
    verdicts = parse_observations(ledger, _first_answers(observation_schema(ledger)))
    assembled = assemble_audit_plan(ledger=ledger, verdicts=verdicts)
    row = next(item for item in assembled["requirements"] if item["text"] == "hat on the table")
    if forgery == "edit-prefix":
        row["evidence"] = NEGATIVE_EDIT_CARRIER_PREFIX + row["evidence"]
    else:
        row.update(
            status="not_applicable",
            observation_type="not_applicable",
            evidence=NEGATIVE_CARRIER_EVIDENCE,
        )
    context = AuditPlanValidationContext(original_prompt=prompt, policy=CorrectionPolicy())
    result = reconcile_audit_plan(ledger, AuditPlan.validate_payload(assembled, context=context))
    assert result.outcome is ReconciliationOutcome.NEEDS_REVIEW
    assert result.reason_codes == ("audit_requirement_semantics_changed",)


@st.composite
def _carrier_ledgers(draw: st.DrawFn) -> tuple[CarrierRow, ...]:
    rows: list[CarrierRow] = []
    for index in range(draw(st.integers(1, 7))):
        kind = draw(st.sampled_from(tuple(RequirementKind)))
        start = draw(st.none() | st.integers(0, 20))
        end = None if start is None else start + draw(st.integers(1, 10))
        deps = draw(st.sets(st.integers(0, index - 1), max_size=3)) if index else set()
        edit = kind is RequirementKind.NEGATIVE and draw(st.booleans())
        dependencies = tuple(f"q{dependency}" for dependency in sorted(deps))
        rows.append(CarrierRow(f"q{index}", kind, start, end, dependencies, edit))
    return tuple(rows)


def _within(row: CarrierRow, negative: CarrierRow) -> bool:
    if None in (row.start, row.end, negative.start, negative.end):
        return False
    assert row.start is not None and row.end is not None
    assert negative.start is not None and negative.end is not None
    return negative.start <= row.start and row.end <= negative.end


@given(rows=_carrier_ledgers(), include_edit_targets=st.booleans(), data=st.data())
def test_carrier_invariant_over_random_ledgers(
    rows: tuple[CarrierRow, ...], include_edit_targets: bool, data: st.DataObject
) -> None:
    carriers = negative_carrier_rows(rows, include_edit_targets=include_edit_targets)
    by_id = {row.id: row for row in rows}
    negatives = [
        row
        for row in rows
        if row.kind is RequirementKind.NEGATIVE and (include_edit_targets or not row.requested_edit)
    ]
    for identifier in carriers:
        row = by_id[identifier]
        assert row.kind is not RequirementKind.NEGATIVE
        # Inside a negative and either its typed target or about a row folded inside it.
        assert any(
            _within(row, negative)
            and (identifier in negative.depends_on or not carriers.isdisjoint(row.depends_on))
            for negative in negatives
        )
    # No positive row that stays judged rests on a folded row.
    for row in rows:
        if row.kind is not RequirementKind.NEGATIVE and row.id not in carriers:
            assert carriers.isdisjoint(row.depends_on)
    # A clear single entity target that no positive row needs always folds.
    needed = {d for row in rows if row.kind is not RequirementKind.NEGATIVE for d in row.depends_on}
    for negative in negatives:
        inside = [
            d
            for d in negative.depends_on
            if by_id[d].kind is not RequirementKind.NEGATIVE and _within(by_id[d], negative)
        ]
        if (
            len(inside) == 1
            and by_id[inside[0]].kind is RequirementKind.ENTITY
            and inside[0] not in needed
        ):
            assert inside[0] in carriers
    shuffled = data.draw(st.permutations(rows))
    assert negative_carrier_rows(shuffled, include_edit_targets=include_edit_targets) == carriers
