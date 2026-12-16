"""T-LANG-MODEL-FIRST part 6 step 3: a deterministic binding refusal is repairable.

Run 2 ended ``dev-ja-01`` and ``dev-ko-02`` on a ``binding_*`` refusal the application can name
exactly (a model validator has no item location, so the positions come from the previous reply's
items through ``planner_binding_failures``). The class rule: every one of the 32 schema labels is
repairable or final, once; a repaired reply is validated by the same model and held to the first
reply, which for a refused first reply bound nothing, so it can carry no edit flag; a refused
repair is final.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, get_args

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.generation_planning import is_trusted_generation_ledger
from image_correction.planner_schema_diagnostics import (
    FINAL_SCHEMA_CODES,
    MAX_REFUSAL_PROBLEMS,
    REPAIRABLE_SCHEMA_CODES,
    classify_planner_validation_error,
    planner_binding_problems,
    planner_field_problems,
    planner_field_problems_of_text,
    planner_refusal_repairable,
)
from image_correction.requirement_ledger import (
    NEGATIVE_TARGET_ERRORS,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    PlannerRequirementItem,
    PlannerSchemaCode,
    RequirementPlannerPayload,
    planner_binding_error,
    planner_binding_failures,
)
from image_correction.requirement_planner import (
    PlannerProviderError,
    PlannerServiceDecision,
)
from tests.unit.test_planner_wire_v9 import RecordingProvider, service
from tests.unit.test_requirement_planner import invocation

KINDS = ("entity", "attribute", "count", "identity", "relation", "event", "negative", "global")
DEPENDENT = ("attribute", "count", "identity", "relation", "event", "negative")


def _item(kind: str, excerpt: str, *, segment: int = 0, **extra: Any) -> dict[str, Any]:
    # Planner v4: every dependent item declares its negative scope; a non-negative states "none".
    declared = {"negative_target": "none"} if kind in DEPENDENT and kind != "negative" else {}
    return {"segment": segment, "kind": kind, "excerpt": excerpt, **declared, **extra}


def _reply(items: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "contract_version": "5",
        "source_selectors": [],
        "stage": "requirement_planning",
        "requirements": items,
        "non_visual": [],
    }


def _refusal(reply: dict[str, Any]) -> ValidationError:
    with pytest.raises(ValidationError) as raised:
        RequirementPlannerPayload.model_validate(reply)
    return raised.value


def test_every_schema_label_is_repairable_or_final_exactly_once() -> None:
    labels = set(get_args(PlannerSchemaCode))
    # v4 adds the one ``negative_target_binding`` label for all negative-target refusals.
    assert len(labels) == 33
    assert "negative_target_binding" in labels
    assert REPAIRABLE_SCHEMA_CODES.isdisjoint(FINAL_SCHEMA_CODES)
    assert labels == REPAIRABLE_SCHEMA_CODES | FINAL_SCHEMA_CODES


def test_the_binding_labels_are_repairable_except_the_version_gate() -> None:
    bindings = {code for code in get_args(PlannerSchemaCode) if code.startswith("binding_")}
    assert bindings - REPAIRABLE_SCHEMA_CODES == {"binding_version"}
    # Wrong shape, a lone surrogate and the catch-all stay refused as before. An extra key moved to
    # the one repair on decision 988 (named by its object's position, never by the key).
    for code in ("item_non_object", "string_not_unicode", "other_validation"):
        assert not planner_refusal_repairable("payload_validation", (code,))
    assert planner_refusal_repairable("payload_validation", ("field_extra",))
    assert planner_refusal_repairable("payload_validation", ("binding_cycle", "field_extra"))
    assert not planner_refusal_repairable("payload_validation", ("field_extra", "item_non_object"))


@pytest.mark.parametrize(
    ("items", "code", "problem"),
    [
        (
            [_item("entity", "fox"), _item("count", "two", depends_on=[0, 0])],
            "binding_duplicate",
            "requirements[1]: depends_on lists a position more than once",
        ),
        (
            [_item("entity", "fox"), _item("count", "two", depends_on=[1])],
            "binding_self",
            "requirements[1]: depends_on lists the item's own position (position 1)",
        ),
        (
            # The boundary: position 2 is one past the last item of a two-item list.
            [_item("entity", "fox"), _item("count", "two", depends_on=[2])],
            "binding_range",
            "requirements[1]: depends_on lists a position outside the requirements list",
        ),
        (
            [
                _item("entity", "fox"),
                _item("count", "two", depends_on=[2]),
                _item("count", "x", depends_on=[1]),
            ],
            "binding_cycle",
            "requirements[2]: depends_on lists a position that closes a cycle (position 1)",
        ),
        (
            [_item("entity", "fox"), _item("entity", "cat", depends_on=[0])],
            "binding_kind",
            "requirements[1]: depends_on is not allowed on this kind of item",
        ),
        (
            [
                _item("entity", "fox"),
                _item("attribute", "red"),
                _item("count", "two", depends_on=[1]),
            ],
            "binding_target_kind",
            "requirements[2]: depends_on lists an item that is not an entity (position 1)",
        ),
    ],
)
def test_a_binding_refusal_is_repairable_and_names_the_item_by_position(
    items: list[dict[str, Any]], code: str, problem: str
) -> None:
    reply = _reply(items)
    classified = classify_planner_validation_error(_refusal(reply))
    assert classified.codes == (code,)
    assert planner_refusal_repairable(classified.category, classified.codes)
    # The error carries no item location; the problems come from the reply's own items.
    assert planner_field_problems(_refusal(reply)) == ()
    # The rule that refused the reply comes first; a loop of non-entity items also breaks the
    # target-kind rule, and the repair is told every rule the reply breaks.
    problems = planner_field_problems_of_text(json.dumps(reply), 1_000_000)
    assert problems and problems[0] == problem


def test_an_explicit_cross_segment_participant_is_valid_without_a_repair():
    payload = RequirementPlannerPayload.model_validate(
        _reply(
            [
                _item("entity", "fox", atomic=True),
                _item("count", "two", segment=1, depends_on=[0], atomic=True),
            ]
        )
    )
    assert payload.requirements[1].depends_on == (0,)
    assert planner_binding_failures(payload.requirements, typed_negatives=True) == ()


def test_the_problem_text_never_carries_a_value_of_the_reply() -> None:
    secret = "zzprivatezz"
    reply = _reply([_item("entity", secret), _item("count", secret, depends_on=[0, 0])])
    for text in planner_field_problems_of_text(json.dumps(reply), 1_000_000):
        assert secret not in text


def test_the_custom_item_refusals_have_a_fixed_phrase_and_are_repairable() -> None:
    asked = _reply([_item("entity", "fox")])
    asked["clarification"] = {"interpretation": "usable", "question": "a\nb"}
    for reply, code, problem in (
        (
            _reply([_item("entity", "  ")]),
            "excerpt_blank",
            "requirements[0].excerpt: is blank; copy the real text of the prompt",
        ),
        (
            _reply([_item("entity", "fox", requested_edit=True)]),
            "requested_edit_not_negative",
            "requirements[0]: requested_edit is allowed only on a negative or an event item",
        ),
        (
            asked,
            "clarification_question_invalid",
            "clarification.question: must be one visible line",
        ),
    ):
        error = _refusal(reply)
        classified = classify_planner_validation_error(error)
        assert classified.codes == (code,)
        assert planner_refusal_repairable(classified.category, classified.codes)
        assert planner_field_problems(error) == (problem,)


@st.composite
def _binding_replies(draw: st.DrawFn) -> list[dict[str, Any]]:
    count = draw(st.integers(min_value=1, max_value=6))
    items: list[dict[str, Any]] = []
    for _ in range(count):
        item = _item(draw(st.sampled_from(KINDS)), "x", segment=draw(st.integers(0, 1)))
        if draw(st.booleans()):
            item["depends_on"] = draw(st.lists(st.integers(-1, count + 1), max_size=4))
        if item["kind"] in DEPENDENT and draw(st.booleans()):
            item["covered_by"] = draw(st.lists(st.integers(-1, count + 1), max_size=3))
            if item["kind"] == "event" and draw(st.booleans()):
                item["requested_edit"] = True
        items.append(item)
    return items


@settings(max_examples=300, deadline=None)
@given(_binding_replies())
def test_the_validator_and_the_repair_prompt_share_one_rule_source(
    items: list[dict[str, Any]],
) -> None:
    """The refusal is the first rule the shared function reports; with none, the reply is valid."""

    reply = _reply(items)
    parsed = tuple(PlannerRequirementItem.model_validate(item) for item in items)
    # The reply is v4, so the shared rules run with typed negatives (a negative must declare scope).
    failures = planner_binding_failures(parsed, typed_negatives=True)
    if not failures:
        RequirementPlannerPayload.model_validate(reply)
        assert planner_binding_problems(parsed, typed_negatives=True) == ()
        return
    error = _refusal(reply)
    first = failures[0][0]
    assert [str(entry["type"]) for entry in error.errors()] == [
        first if first in NEGATIVE_TARGET_ERRORS else planner_binding_error(first)[0]
    ]
    classified = classify_planner_validation_error(error)
    assert planner_refusal_repairable(classified.category, classified.codes)
    problems = planner_binding_problems(parsed, typed_negatives=True)
    assert 1 <= len(problems) <= MAX_REFUSAL_PROBLEMS
    assert len(set(problems)) == len(problems)
    # Every listed position is a real position of the reply, never a text.
    for entry in failures:
        for position in entry[1:]:
            assert position is None or 0 <= position < len(parsed)


# ---- the repair path (a labelled double of the provider) ---------------------------------------

PROMPT = "A red fox with exactly two tails and no hat."


def _refused(text: str) -> PlannerProviderError:
    classified = classify_planner_validation_error(_refusal(json.loads(text)))
    assert planner_refusal_repairable(classified.category, classified.codes)
    return PlannerProviderError(
        PlannerAttemptOutcome.RESPONSE_FAILURE,
        response_sha256=hashlib.sha256(text.encode()).hexdigest(),
        schema_classification=classified,
        refused_content=text,
    )


def _plan(*, depends: int, flag: bool) -> str:
    """The default fixture plan (it covers ``PROMPT``) with the count bound to item ``depends``."""

    items = [
        _item("entity", "fox", atomic=True),
        _item("attribute", "red fox", atomic=True, depends_on=[0]),
        _item("count", "exactly two tails", atomic=True, depends_on=[depends]),
        # A flagged negative keeps its flag on the ledger only with a removal-type change kind.
        _item(
            "negative",
            "no hat",
            atomic=True,
            # Planner v4: the negative excludes the hat entity contained in its own span.
            depends_on=[4],
            negative_target=4,
            **({"requested_edit": True, "change_kind": "object_remove"} if flag else {}),
        ),
        _item("entity", "hat", atomic=True),
    ]
    payload = _reply(items)
    payload["coverage_complete"] = True
    payload["non_visual"] = [{"segment": 0, "excerpt": "A"}, {"segment": 0, "excerpt": "with"}]
    return json.dumps(payload)


def _binding_refused(*, flag: bool = False) -> str:
    return _plan(depends=2, flag=flag)  # the count lists its own position


def _repaired(*, flag: bool = False) -> str:
    return _plan(depends=0, flag=flag)


@pytest.mark.asyncio
async def test_a_binding_refusal_is_repaired_once_with_the_position_in_the_prompt() -> None:
    text = _binding_refused()
    provider = RecordingProvider([_refused(text), _repaired()])
    result = await service(provider).plan(invocation(allow_cloud=True, raw=PROMPT))
    assert provider.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    first, repair = result.ledger.planner_attempts
    assert first.schema_error_codes == ("binding_self",)
    assert repair.outcome is PlannerAttemptOutcome.SUCCEEDED
    shown = json.loads(provider.prompts[1].user_text)
    assert shown["schema_validation_problems"][0] == (
        "requirements[2]: depends_on lists the item's own position (position 2)"
    )
    assert shown["schema_validation_codes"] == ["planner_binding_self"]
    assert "zero-based positions" in provider.prompts[1].system_text
    assert result.decision is PlannerServiceDecision.COMPLETE
    assert is_trusted_generation_ledger(result.ledger)


@pytest.mark.asyncio
async def test_a_repair_cannot_raise_an_edit_flag_the_refused_reply_could_not_bind() -> None:
    """The refused first reply bound nothing, so the repair may carry no ``requested_edit``."""

    # Contract (REQUIREMENT_PLANNER.md): a repair must preserve the first reply's declared edit
    # authority. Raising the flag changes the negative scope and is held for review; repeating the
    # flag the readable first reply already declared preserves it and stays trusted.
    provider = RecordingProvider([_refused(_binding_refused()), _repaired(flag=True)])
    result = await service(provider).plan(invocation(allow_cloud=True, raw=PROMPT))
    assert provider.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    assert not is_trusted_generation_ledger(result.ledger)
    codes = {item.code for item in result.ledger.diagnostics}
    assert "planner_repair_changed_negative_scope" in codes
    provider = RecordingProvider([_refused(_binding_refused(flag=True)), _repaired(flag=True)])
    result = await service(provider).plan(invocation(allow_cloud=True, raw=PROMPT))
    assert provider.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    assert is_trusted_generation_ledger(result.ledger)

    # Dropping the declared flag changes the edit authority the same way, so it is held too.
    provider = RecordingProvider([_refused(_binding_refused(flag=True)), _repaired()])
    result = await service(provider).plan(invocation(allow_cloud=True, raw=PROMPT))
    assert not is_trusted_generation_ledger(result.ledger)
    assert "planner_repair_changed_negative_scope" in {
        item.code for item in result.ledger.diagnostics
    }


@pytest.mark.asyncio
async def test_a_refused_binding_repair_is_final() -> None:
    provider = RecordingProvider([_refused(_binding_refused()), _refused(_binding_refused())])
    result = await service(provider).plan(invocation(allow_cloud=True, raw=PROMPT))
    assert provider.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    assert not provider.outputs
    assert not is_trusted_generation_ledger(result.ledger)
    outcomes = [item.outcome for item in result.ledger.planner_attempts]
    assert outcomes == [PlannerAttemptOutcome.RESPONSE_FAILURE] * 2


@pytest.mark.asyncio
async def test_a_repair_that_keeps_the_binding_error_is_a_schema_failure_not_trusted() -> None:
    provider = RecordingProvider([_refused(_binding_refused()), _binding_refused()])
    result = await service(provider).plan(invocation(allow_cloud=True, raw=PROMPT))
    assert provider.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    assert not is_trusted_generation_ledger(result.ledger)
