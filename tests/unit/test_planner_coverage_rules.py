"""Every binding rule (depends_on and covered_by) is reachable by position and phrase, stated in the
planner system text, and exactly as strict as the validator (fail-closed, class A of 712)."""

from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from image_correction.planner_schema_diagnostics import (
    _PROBLEM_PHRASES,
    planner_binding_problems,
)
from image_correction.requirement_ledger import (
    _BINDING_MESSAGES,
    _COVERAGE_ERRORS,
    NEGATIVE_TARGET_ERRORS,
    PlannerRequirementItem,
    RequirementPlannerPayload,
    planner_binding_error,
    planner_binding_failures,
)
from image_correction.requirement_planner import _PLANNER_SYSTEM_TEXT

ROOT = Path(__file__).resolve().parents[2]


def _item(kind: str, **extra: Any) -> dict[str, Any]:
    return {"segment": 0, "kind": kind, "excerpt": "x", **extra}


def _command(**extra: Any) -> dict[str, Any]:
    return _item("event", requested_edit=True, depends_on=[0], **extra)


def _payload(items: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "contract_version": "3",
        "stage": "requirement_planning",
        "requirements": items,
        "non_visual": [],
    }


# (rule code, items, position of the failing item)
CASES = [
    ("planner_binding_duplicate", [_item("entity"), _item("attribute", depends_on=[0, 0])], 1),
    ("planner_binding_self", [_item("entity"), _item("attribute", depends_on=[1])], 1),
    ("planner_binding_range", [_item("entity"), _item("attribute", depends_on=[5])], 1),
    (
        "planner_binding_cycle",
        [
            _item("entity"),
            _item("attribute", depends_on=[2]),
            _item("attribute", depends_on=[1]),
        ],
        2,  # the edge that closes the cycle: row 2 lists position 1
    ),
    ("planner_binding_kind", [_item("entity"), _item("global", depends_on=[0])], 1),
    (
        "planner_binding_target_kind",
        [_item("entity"), _item("attribute", depends_on=[0]), _item("count", depends_on=[1])],
        2,
    ),
    (
        "planner_coverage_kind",
        [_item("entity"), _item("attribute", depends_on=[0], covered_by=[])],
        1,
    ),
    ("planner_coverage_duplicate", [_item("entity"), _command(covered_by=[0, 0])], 1),
    ("planner_coverage_self", [_item("entity"), _command(covered_by=[1])], 1),
    ("planner_coverage_range", [_item("entity"), _command(covered_by=[7])], 1),
    (
        "planner_coverage_target_kind",
        [_item("entity"), _command(covered_by=[0]), _command(covered_by=[1])],
        2,
    ),
]

TYPED_CASES = [
    ("missing", [_item("negative", depends_on=[])], 0),
    ("kind", [_item("entity", negative_target="none")], 0),
    ("self", [_item("negative", negative_target=0, depends_on=[])], 0),
    ("range", [_item("negative", negative_target=2, depends_on=[])], 0),
    ("entity", [_item("entity"), _item("negative", negative_target=0, depends_on=[0])], 1),
    (
        "dependency",
        [_item("entity", atomic=True), _item("negative", negative_target=0, depends_on=[])],
        1,
    ),
    ("participants", [_item("negative", negative_target="predicate", depends_on=[])], 0),
    ("edit", [_item("negative", negative_target="text", depends_on=[])], 0),
]


@pytest.mark.parametrize(
    ("rule", "items", "position"), TYPED_CASES, ids=[case[0] for case in TYPED_CASES]
)
def test_each_typed_negative_rule_has_a_code_a_position_and_a_repair_phrase(
    rule: str, items: list[dict[str, Any]], position: int
) -> None:
    code = f"planner_negative_target_{rule}"
    parsed = tuple(PlannerRequirementItem.model_validate(item) for item in items)
    failures = planner_binding_failures(parsed, typed_negatives=True)
    assert (code, position) in {(entry[0], entry[1]) for entry in failures}
    with pytest.raises(ValidationError) as raised:
        RequirementPlannerPayload.model_validate({**_payload(items), "contract_version": "4"})
    error_type, _message = planner_binding_error(failures[0][0])
    assert [str(error["type"]) for error in raised.value.errors()] == [error_type]
    assert any(
        text.startswith(f"requirements[{position}].negative_target: {NEGATIVE_TARGET_ERRORS[code]}")
        for text in planner_binding_problems(parsed, typed_negatives=True)
    )


@pytest.mark.parametrize(("code", "items", "position"), CASES, ids=[case[0] for case in CASES])
def test_each_rule_has_a_code_a_position_a_phrase_and_the_same_refusal(
    code: str, items: list[dict[str, Any]], position: int | None
) -> None:
    parsed = tuple(PlannerRequirementItem.model_validate(item) for item in items)
    failures = planner_binding_failures(parsed)
    assert (code, position) in {(entry[0], entry[1]) for entry in failures}
    with pytest.raises(ValidationError) as raised:
        RequirementPlannerPayload.model_validate(_payload(items))
    error_type, _message = planner_binding_error(failures[0][0])
    assert [str(e["type"]) for e in raised.value.errors()] == [error_type]
    problems = planner_binding_problems(parsed)
    assert problems
    if position is not None:
        assert any(f"requirements[{position}]" in text for text in problems)
    assert any(_PROBLEM_PHRASES[code] in text for text in problems)


@pytest.mark.parametrize("target", [-1, 2])
def test_coverage_range_is_refused_exactly_at_both_edges(target: int) -> None:
    items = [_item("entity"), _command(covered_by=[target])]
    parsed = tuple(PlannerRequirementItem.model_validate(item) for item in items)
    assert ("planner_coverage_range", 1, None) in planner_binding_failures(parsed)
    with pytest.raises(ValidationError):
        RequirementPlannerPayload.model_validate(_payload(items))


def test_every_reachable_failure_code_has_a_repair_phrase() -> None:
    codes = set(_BINDING_MESSAGES) | set(_COVERAGE_ERRORS)
    phrases = set(_PROBLEM_PHRASES) | set(NEGATIVE_TARGET_ERRORS)
    assert codes <= phrases, sorted(codes - phrases)
    assert {case[0] for case in CASES} | {
        f"planner_negative_target_{rule}" for rule, _, _ in TYPED_CASES
    } == codes


def test_a_command_with_valid_coverage_is_accepted_and_empty_coverage_on_a_plain_item_is_not() -> (
    None
):
    RequirementPlannerPayload.model_validate(
        _payload([_item("entity"), _item("attribute", depends_on=[0]), _command(covered_by=[0, 1])])
    )
    with pytest.raises(ValidationError):
        RequirementPlannerPayload.model_validate(
            _payload([_item("entity"), _item("attribute", depends_on=[0], covered_by=[])])
        )


@pytest.mark.parametrize(
    "fragment",
    [
        "Entity/global omit depends_on, negative_target, covered_by.",
        "no self, non-entity, out-of-range or cycles.",
        "distinct zero-based depends_on entity indexes (any segment)",
        "covered_by only for flagged command events",
        "distinct retained non-command indexes covering it",
        "Nonnegative dependents set negative_target: none.",
        "One negative per excluded entity",
    ],
)
def test_the_system_text_states_each_binding_rule(fragment: str) -> None:
    assert fragment in _PLANNER_SYSTEM_TEXT
    document = (ROOT / "prompts" / "vlm" / "requirement-planner.md").read_text(encoding="utf-8")
    assert "covered_by" in document
