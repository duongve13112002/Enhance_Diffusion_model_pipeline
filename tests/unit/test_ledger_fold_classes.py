"""T-LEDGER-FOLD pre-mortem classes (decision 559): kind scope, transitivity, parity, refusals.

Each test names the pre-mortem probe it closes (``tasks/R3_LEDGER_FOLD_PREMORTEM.md``). Shapes on
the English prompts are labelled generated stand-ins, never live planner evidence.
"""

from __future__ import annotations

import ast
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from image_correction.audit_plan import (
    EditOperationKind,
    ObservationType,
    RegionSelection,
    RequirementKind,
    RequirementStatus,
)
from image_correction.auto_reference_synthesis import _preserve_list
from image_correction.observation_audit import (
    EditProposal,
    ObservationVerdict,
    assemble_audit_plan,
)
from image_correction.observation_verify import _answers_for
from image_correction.requirement_ledger import (
    ExtractionMethod,
    FoldedFragment,
    RequirementLedger,
    ledger_from_planner_payload,
)
from image_correction.requirement_reconciliation import (
    ReconciliationOutcome,
    pending_recheck_ids,
    reconcile_qwen_observations,
)
from tests.unit import ledger_fold_shapes as shapes
from tests.unit.test_ledger_fold import (
    PHO,
    REMOVAL,
    UNCLEAR,
    WRONG,
    _bindings,
    default_state,
    index_of,
    reconciliation_ledger,
    texts,
)

SRC = Path(__file__).resolve().parents[2] / "src" / "image_correction"
V = RequirementStatus


def on(prompt: str, *rows: tuple[str, str, str, bool, tuple[int, ...] | None]) -> RequirementLedger:
    out = []
    for excerpt, kind, change, flagged, deps in rows:
        start = prompt.index(excerpt)
        out.append((kind, start, start + len(excerpt), change, flagged, deps))
    return shapes.ledger(prompt, tuple(out), edit_instruction=True)


# --- B10/B11: the event drop keeps what it can prove, and pins what it cannot. -----------------

DOG = "Add a dog catching a ball"
DOG_ROWS = (
    ("a dog", "entity", "object_add", False, None),
    ("a ball", "entity", "object_add", False, None),
)


def test_event_overlapping_an_entity_is_kept_on_an_edit_job() -> None:
    # "catching a ball" overlaps the entity "a ball" without containing it; any overlap keeps it.
    folded = on(DOG, *DOG_ROWS, ("catching a", "event", "object_add", True, (0, 1)))
    assert ("event", "catching a") not in texts(folded)
    assert ("entity", "a ball") in texts(folded)


def test_event_contained_by_or_equal_to_an_entity_is_kept_on_an_edit_job() -> None:
    folded = on(DOG, *DOG_ROWS, ("ball", "event", "object_add", True, (0, 1)))
    assert ("event", "ball") not in texts(folded)
    assert ("entity", "a ball") in texts(folded)


def test_a_depicted_action_between_two_entities_is_kept_on_an_edit_job() -> None:
    # B10/B11 closed (decision 561): the bare action word "catching" has the structure of the
    # demo-2 verb "thanh" (between two entities, bound to both); only the planner's V22 flag tells
    # them apart. Unflagged, it is a depicted action and stays on an edit job too.
    folded = on(DOG, *DOG_ROWS, ("catching", "event", "object_add", False, (0, 1)))
    assert ("event", "catching") in texts(folded)
    assert folded.folded_fragments == ()


def test_the_flagged_command_event_is_dropped_on_an_edit_job_only() -> None:
    # The same structure with the (SIMULATED) V22 flag is the edit command: dropped, its words
    # stay covered; a job that is not typed as an edit job keeps it and the same ledger digest.
    rows = (*DOG_ROWS, ("catching", "event", "object_add", True, (0, 1)))
    folded = on(DOG, *rows)
    assert ("event", "catching") not in texts(folded)
    assert [f.reason for f in folded.folded_fragments] == ["edit_verb_event"]
    items = tuple(
        (r[1], DOG.index(r[0]), DOG.index(r[0]) + len(r[0]), r[2], r[3], r[4]) for r in rows
    )
    kept = shapes.ledger(DOG, items, edit_instruction=False)
    unflagged = shapes.ledger(
        DOG, tuple((*i[:4], False, i[5]) for i in items), edit_instruction=False
    )
    assert ("event", "catching") in texts(kept)
    assert kept.coverage_verdict is folded.coverage_verdict  # the dropped words stay covered
    assert kept.folded_fragments == ()
    # The event's flag never reaches a ledger requirement: the digest is the unflagged one.
    assert kept.model_dump_json() == unflagged.model_dump_json()
    assert not any(item.requested_edit for item in kept.requirements)


# --- B2: a negative that qualifies its object keeps its span. ----------------------------------

TWO = "Remove two dogs"


@pytest.mark.parametrize(
    "qualifier",
    [
        ("two", "count", "count", False, (0,)),
        ("two", "attribute", "attribute", False, (0,)),
        ("two", "identity", "identity", False, (0,)),
    ],
)
def test_a_negative_holding_a_qualifier_keeps_its_span(qualifier: tuple[Any, ...]) -> None:
    folded = on(
        TWO,
        ("dogs", "entity", "object_remove", False, None),
        qualifier,
        ("Remove two dogs", "negative", "object_remove", True, None),
    )
    assert ("negative", "Remove two dogs") in texts(folded)
    assert folded.folded_fragments == ()


def test_the_same_negative_without_a_qualifier_is_narrowed() -> None:
    folded = on(
        "Remove dogs",
        ("dogs", "entity", "object_remove", False, None),
        ("Remove", "event", "object_remove", True, (0,)),
        ("Remove dogs", "negative", "object_remove", True, None),
    )
    assert ("negative", "Remove dogs") in texts(folded)
    assert [f.reason for f in folded.folded_fragments] == [
        "edit_verb_event",
    ]


def test_a_qualifier_alone_keeps_the_span_when_the_verb_is_a_flagged_event() -> None:
    # Only the qualifier guard can stop this one: the residue "Remove" is a flagged event.
    prompt = "Remove red dogs"
    folded = on(
        prompt,
        ("red dogs", "entity", "object_remove", False, None),
        ("red", "attribute", "attribute", False, (0,)),
        ("Remove", "event", "object_remove", True, (0,)),
        ("Remove red dogs", "negative", "object_remove", True, None),
    )
    assert ("negative", "Remove red dogs") in texts(folded)
    assert all(f.reason != "requested_edit_negative_respan" for f in folded.folded_fragments)


def test_a_qualifier_in_another_segment_or_outside_the_span_does_not_block() -> None:
    prompt = "Remove dogs, keep two cats"
    folded = on(
        prompt,
        ("dogs", "entity", "object_remove", False, None),
        ("cats", "entity", "layout", False, None),
        ("two", "count", "count", False, (1,)),
        ("Remove", "event", "object_remove", True, (0,)),
        ("Remove dogs", "negative", "object_remove", True, None),
    )
    assert ("negative", "Remove dogs") in texts(folded)


# --- B8/D6/D5/D7: the pending rule's kind scope, closure and totality. -------------------------


def chain(*specs: tuple[str, RequirementKind, tuple[str, ...]]) -> Any:
    return SimpleNamespace(
        requirements=tuple(
            SimpleNamespace(id=name, kind=kind, depends_on=deps) for name, kind, deps in specs
        )
    )


E, C, A, N = (
    RequirementKind.ENTITY,
    RequirementKind.COUNT,
    RequirementKind.ATTRIBUTE,
    RequirementKind.NEGATIVE,
)


def test_a_negative_is_never_pending() -> None:
    ledger = chain(("e", E, ()), ("n", N, ("e",)))
    statuses = {"e": V.VIOLATED, "n": V.SATISFIED}
    assert pending_recheck_ids(ledger, statuses, {"e"}) == frozenset()


def test_a_satisfied_negative_over_a_violated_slated_dependency_is_still_a_conflict() -> None:
    # The ledger keeps the negative bound to its entity: the negative reads "satisfied"
    # (absent) while that entity is violated and slated, which a negative must not turn into a
    # pending re-check.
    ledger = reconciliation_ledger()
    entity = ("entity", "bát mì")
    negative = ledger.requirements[index_of(ledger, *REMOVAL)]
    entity_id = ledger.requirements[index_of(ledger, *entity)].id
    assert entity_id in negative.depends_on
    result = reconcile_qwen_observations(ledger, _bindings(ledger, {entity: WRONG}, (entity,)))
    assert result.outcome is ReconciliationOutcome.NEEDS_REVIEW
    assert "observation_dependency_conflict" in result.reason_codes


def test_pending_is_transitive_through_a_satisfied_chain() -> None:
    ledger = chain(("c", E, ()), ("b", C, ("c",)), ("a", A, ("b",)))
    statuses = {"c": V.VIOLATED, "b": V.SATISFIED, "a": V.SATISFIED}
    assert pending_recheck_ids(ledger, statuses, {"c"}) == {"a", "b"}
    assert pending_recheck_ids(ledger, statuses, set()) == frozenset()


def test_a_chain_member_with_another_unclear_dependency_is_not_pending() -> None:
    ledger = chain(("c", E, ()), ("u", E, ()), ("b", C, ("c",)), ("a", A, ("b", "u")))
    statuses = {"c": V.VIOLATED, "u": V.UNVERIFIABLE, "b": V.SATISFIED, "a": V.SATISFIED}
    assert pending_recheck_ids(ledger, statuses, {"c"}) == {"b"}


def test_cycles_and_self_dependencies_terminate_and_are_never_pending_alone() -> None:
    cyclic = chain(("a", A, ("b",)), ("b", A, ("a",)), ("s", A, ("s",)))
    every = {"a": V.SATISFIED, "b": V.SATISFIED, "s": V.SATISFIED}
    assert pending_recheck_ids(cyclic, every, set()) == frozenset()
    assert pending_recheck_ids(cyclic, every, {"a", "b", "s"}) == frozenset()
    seeded = chain(("c", E, ()), ("a", A, ("b", "c")), ("b", A, ("a",)))
    statuses = {"c": V.VIOLATED, "a": V.SATISFIED, "b": V.SATISFIED}
    assert pending_recheck_ids(seeded, statuses, {"c"}) == {"a", "b"}


def test_a_missing_status_is_unresolved_never_a_key_error() -> None:
    ledger = chain(("c", E, ()), ("b", C, ("c",)))
    assert pending_recheck_ids(ledger, {"b": V.SATISFIED}, {"c"}) == frozenset()
    assert pending_recheck_ids(ledger, {"c": V.VIOLATED}, {"c"}) == frozenset()
    assert pending_recheck_ids(ledger, {}, {"c"}) == frozenset()


# --- D2/B6: assembly and reconciliation agree, and a pending item is never preserved. ----------


COUNTED_ENTITY = ("entity", "dogs")
KEPT_ENTITY = ("entity", "table")
INDEPENDENT_EDIT = ("entity", "bench")


def assembled(
    answers: dict[tuple[str, str], tuple[V, ObservationType]],
) -> tuple[Any, dict[str, Any]]:
    prompt = "Two dogs with collars, a bench and a table."
    rows = shapes.spans(
        prompt,
        ("dogs", "entity", "attribute", None),
        ("Two", "count", "count", (0,)),
        ("bench", "entity", "attribute", None),
        ("table", "entity", "layout", None),
    )
    ledger = shapes.ledger(prompt, rows, edit_instruction=True)
    states = [answers.get((i.kind.value, i.text), default_state(i)) for i in ledger.requirements]
    verdicts = tuple(ObservationVerdict(s, o, "Seen.") for s, o in states)
    proposals = {
        n: EditProposal(
            "existing_object",
            ledger.requirements[n].text,
            EditOperationKind.ATTRIBUTE,
            "Edit it.",
            selection=RegionSelection.ONE,
        )
        for n, (s, _) in enumerate(states)
        if s is V.VIOLATED
    }
    return ledger, assemble_audit_plan(ledger=ledger, verdicts=verdicts, proposals=proposals)


@pytest.mark.parametrize(
    ("answers", "route", "count_pending"),
    [
        ({COUNTED_ENTITY: WRONG}, "edit", True),
        ({INDEPENDENT_EDIT: WRONG}, "edit", False),
        ({COUNTED_ENTITY: UNCLEAR}, "review", False),
        ({}, "unchanged", False),
    ],
)
def test_assembly_preserves_exactly_the_satisfied_rows_that_are_not_pending(
    answers: dict[tuple[str, str], tuple[V, ObservationType]],
    route: str,
    count_pending: bool,
) -> None:
    ledger, payload = assembled(answers)
    assert payload["recommendation"] == route
    statuses = {row["id"]: V(row["status"]) for row in payload["requirements"]}
    edited = {i for edit in payload["edits"] for i in edit["requirement_ids"]}
    pending = pending_recheck_ids(ledger, statuses, edited)
    count = ledger.requirements[index_of(ledger, "count", "Two")]
    assert (count.id in pending) == count_pending
    if route == "edit":
        (edit,) = payload["edits"]
        kept_texts = ("bench", "table") if count_pending else ("Two", "dogs", "table")
        expected = {
            text: [item.id for item in ledger.requirements if item.text == text]
            for text in kept_texts
        }
        goals = _preserve_list(payload)
        assert list(goals) == edit["preserve_content"] == list(kept_texts)
        assert goals == expected
        assert edit["preserve_requirement_ids"] == list(expected.values())
        assert KEPT_ENTITY[1] in edit["preserve_content"]
        assert (count.text in edit["preserve_content"]) == (count.id not in pending)
    else:
        assert not payload["edits"]


def test_violated_with_no_edit_is_review_on_both_sides() -> None:
    ledger = reconciliation_ledger()
    report = _bindings(ledger, {PHO: WRONG}, ())
    result = reconcile_qwen_observations(ledger, report)
    assert result.outcome is ReconciliationOutcome.NEEDS_REVIEW
    assert "observation_dependency_conflict" in result.reason_codes


def test_a_pending_count_is_re_judged_after_the_edit_and_never_not_applicable() -> None:
    # B6/D8 (the cheap, CPU-checkable part): the post-edit answer set for a count row has no
    # not-applicable answer, so the pending count can only pass by being seen in the candidate.
    answers = _answers_for(RequirementKind.COUNT)
    assert V.NOT_APPLICABLE not in set(answers.values())
    assert V.SATISFIED in set(answers.values())


# --- F5: the audit record validates itself. ----------------------------------------------------


def test_a_folded_fragment_must_match_its_reason() -> None:
    event = {"reason": "edit_verb_event", "kind": "event", "start": 0, "end": 3}
    FoldedFragment.model_validate({**event, "change_kind": "object_add"})
    for bad in (
        {**event, "kind": "negative", "change_kind": "object_add"},
        {**event, "kept_start": 0, "kept_end": 1, "change_kind": "object_add"},
        {**event, "start": 3, "end": 3, "change_kind": "object_add"},
        {
            "reason": "requested_edit_negative_respan",
            "kind": "negative",
            "start": 0,
            "end": 10,
            "kept_start": 0,
            "kept_end": 11,
            "change_kind": "object_remove",
        },
        {
            "reason": "requested_edit_negative_respan",
            "kind": "negative",
            "start": 0,
            "end": 10,
            "change_kind": "object_remove",
        },
    ):
        with pytest.raises(ValueError):
            FoldedFragment.model_validate(bad)


# --- A/E/C: structure, not words; the keyword is explicit at every caller. ---------------------


# Decision 561 (C6): the callers that know the job kind pass it through; every other caller says
# False in a literal. No caller passes a literal True.
LITERAL_FALSE = {
    ("prompt_enhancement.py", "ledger_from_planner_payload"),
    ("vlm_diagnostic.py", "RequirementPlanningInvocation"),
    ("generation_planning.py", "RequirementPlanningInvocation"),
    # C11 split-repair splitter (63789d52): a generation job's planner call is never an edit.
    ("generation_pipeline_runtime.py", "RequirementPlanningInvocation"),
    ("merged_vlm_generation.py", "MergedStep"),
}
CALLEES = {
    "ledger_from_planner_payload",
    "bind_merged_plan",
    "MergedStep",
    "RequirementPlanningInvocation",
}


def _edit_instruction_arguments() -> list[tuple[str, str, ast.expr]]:
    found = []
    for path in sorted(SRC.rglob("*.py")):
        tree = ast.parse(path.read_text("utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") in CALLEES:
                keywords = {k.arg: k.value for k in node.keywords}
                assert "edit_instruction" in keywords, (path.name, node.lineno)
                func_id = node.func.id  # type: ignore[attr-defined]
                found.append((path.name, func_id, keywords["edit_instruction"]))
    return found


def test_every_caller_passes_the_job_kind_through_or_a_literal_false() -> None:
    seen = _edit_instruction_arguments()
    assert len(seen) >= 11
    passed: dict[tuple[str, str], list[str]] = {}
    for name, callee, value in seen:
        assert not (isinstance(value, ast.Constant) and value.value is True), (name, callee)
        if isinstance(value, ast.Constant):
            assert value.value is False and (name, callee) in LITERAL_FALSE, (name, callee)
        else:
            passed.setdefault((name, callee), []).append(ast.unparse(value))
    flat = {(n, c): set(v) for (n, c), v in passed.items()}
    expected = {
        ("requirement_planner.py", "ledger_from_planner_payload"): {
            "invocation.edit_instruction",
            "edit_instruction",
        },
        ("merged_vlm_service.py", "bind_merged_plan"): {"step.edit_instruction"},
        ("merged_vlm_edit.py", "MergedStep"): {"planning.edit_instruction"},
        ("correction_production.py", "RequirementPlanningInvocation"): {"request.edit_instruction"},
        ("reviewed_ledger.py", "ledger_from_planner_payload"): {"edit_selector_plan"},
        ("vlm_diagnostic.py", "ledger_from_planner_payload"): {"invocation.edit_instruction"},
    }
    assert flat == expected


def test_only_the_reconciliation_module_names_the_conflict_code() -> None:
    owners = [
        p.name
        for p in sorted(SRC.rglob("*.py"))
        if "observation_dependency_conflict" in p.read_text("utf-8")
    ]
    assert owners == ["requirement_reconciliation.py"]


def test_numpy_style_and_integer_flags_are_refused() -> None:
    class Truthy:
        def __bool__(self) -> bool:
            return True

    arguments: dict[str, Any] = {
        "original": shapes.envelope(shapes.GENERATION_PROMPT),
        "enhanced": None,
        "payload": shapes.payload(shapes.GENERATION_PROMPT, shapes.GENERATION),
        "extraction_method": ExtractionMethod.LOCAL,
        "provider_id": "qwen-requirement-planner",
        "attempts": (),
        "order_verdicts": None,
    }
    wrongs: tuple[Any, ...] = (Truthy(), 1, 0, "", b"")
    for wrong in wrongs:
        with pytest.raises(ValueError, match="edit_instruction must be a boolean"):
            ledger_from_planner_payload(**arguments, edit_instruction=wrong)
