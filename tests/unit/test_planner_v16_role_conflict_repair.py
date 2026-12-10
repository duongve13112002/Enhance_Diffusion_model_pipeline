"""A role-only v6 conflict must not disable the single planner repair (pfix).

Capture: a Haiku reply to a count prompt with a boundary clause ("no more, no less") labelled the
depicted count row ``counted_removal`` with ``count_basis`` total. Strict v6 validation refuses
that role, the negative-scope decoder could not read the refused reply, saw two negative rows and
skipped the repair, so the job ended with no requirements. The scope decode now tolerates a
role conflict on a row that is neither a negative nor a flagged command; the repaired reply is
always decoded strictly.
"""

from __future__ import annotations

import json
from copy import deepcopy
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.requirement_ledger import (
    PlannerAttemptKind,
    RequirementPlannerPayload,
    contextual_role_conflicts,
    decode_contextual_repair_baseline,
    decode_planner_reply,
)
from image_correction.requirement_planner import (
    PlannerProviderKind,
    PlannerServiceDecision,
    _reply_negative_scopes,
    render_requirement_planner_prompt_for_envelopes,
)
from tests.config_factories import make_requirement_planner_service
from tests.unit.test_planner_contract_v3 import env
from tests.unit.test_planner_v16_binding import command, negative, reply, row, selector
from tests.unit.test_requirement_planner import ScriptedProvider, invocation

PROMPT = "Năm quả trứng trong một cái rổ tre, không nhiều hơn không ít hơn."
ROLES = ("final", "retained", "preservation", "negative", "command", "counted_removal", "swap")


def captured_reply() -> dict[str, Any]:
    """The text-only structure of the captured reply (sha c70b651a, no image data)."""

    def item(
        excerpt: str, kind: str, change: str, left: str, right: str, **more: Any
    ) -> dict[str, Any]:
        return {
            "segment": 0,
            "excerpt": excerpt,
            "kind": kind,
            "change_kind": change,
            "atomic": True,
            "left_context": left,
            "right_context": right,
            **more,
        }

    return {
        "contract_version": "6",
        "stage": "requirement_planning",
        "requirements": [
            item(
                "trứng",
                "entity",
                "object_add",
                "Năm quả ",
                " trong",
                polarity="affirmative",
                role="final",
                plain_noun_phrase=True,
            ),
            item(
                "rổ tre",
                "entity",
                "object_add",
                "một cái ",
                ", không",
                polarity="affirmative",
                role="final",
                plain_noun_phrase=True,
            ),
            item(
                "Năm quả trứng",
                "count",
                "count",
                "",
                " trong",
                depends_on=[0],
                negative_target="none",
                requested_edit=False,
                polarity="affirmative",
                role="counted_removal",
                count_basis="total",
                count_value=5,
                count_unit="single",
                count_quote="Năm",
                count_noun_quote="trứng",
            ),
            item(
                "trong",
                "relation",
                "layout",
                "trứng ",
                " một cái rổ tre",
                depends_on=[0, 1],
                negative_target="none",
                requested_edit=False,
                polarity="affirmative",
                role="final",
                relation_type="in",
                relation_anchor=1,
            ),
            item(
                "không nhiều hơn",
                "negative",
                "count",
                ", ",
                " không ít hơn.",
                depends_on=[0],
                negative_target="predicate",
                requested_edit=False,
                polarity="negative",
                role="negative",
                negation_quote="không nhiều hơn",
            ),
            item(
                "không ít hơn",
                "negative",
                "count",
                "nhiều hơn ",
                ".",
                depends_on=[0],
                negative_target="predicate",
                requested_edit=False,
                polarity="negative",
                role="negative",
                negation_quote="không ít hơn",
            ),
        ],
        "non_visual": [],
        "coverage_complete": True,
        "source_selectors": [],
        "language": ["vi"],
    }


def repaired_reply() -> dict[str, Any]:
    body = captured_reply()
    body["requirements"][2]["role"] = "final"
    return body


def scope_of(body: dict[str, Any], prompt: str = PROMPT, **kwargs: Any) -> Any:
    return _reply_negative_scopes(
        env(prompt), json.dumps(body), 1_000_000, wire_revision="v16", **kwargs
    )


def service(provider: ScriptedProvider) -> Any:
    return make_requirement_planner_service(
        qwen=provider,
        wire_revision="v16",
        include_source_image=False,
        local_attempts=2,
        max_attempts=2,
        primary_repair_attempts=0,
        language_fields_mode="required",
        language_fields_max_quote_characters=64,
    )


def plan_args() -> Any:
    return invocation(raw=PROMPT).model_copy(update={"edit_instruction": False})


def test_capture_is_refused_strictly_but_its_scope_is_readable() -> None:
    body = captured_reply()
    with pytest.raises(ValidationError) as caught:
        RequirementPlannerPayload.model_validate(body)
    assert [item["type"] for item in caught.value.errors()] == ["planner_binding_kind"]
    with pytest.raises(ValidationError):
        decode_planner_reply(body, "v16")
    assert decode_contextual_repair_baseline(body) is not None
    baseline = scope_of(body)
    assert baseline.state != "unsafe"
    assert baseline.repair_skip_reason is None
    assert len(baseline.declared) == 2


@pytest.mark.asyncio
async def test_capture_runs_the_repair_and_a_valid_repair_is_accepted() -> None:
    provider = ScriptedProvider(
        PlannerProviderKind.LOCAL, [json.dumps(captured_reply()), json.dumps(repaired_reply())]
    )
    result = await service(provider).plan(plan_args())
    assert provider.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    assert result.ledger.requirements, result.ledger.diagnostics
    assert result.ledger.planner_attempts[0].repair_skip_reason is None
    assert result.decision is PlannerServiceDecision.COMPLETE, result.ledger.diagnostics


@pytest.mark.asyncio
async def test_a_repair_that_keeps_the_conflict_is_still_refused() -> None:
    provider = ScriptedProvider(
        PlannerProviderKind.LOCAL, [json.dumps(captured_reply()), json.dumps(captured_reply())]
    )
    result = await service(provider).plan(plan_args())
    assert provider.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    assert result.decision is PlannerServiceDecision.NEEDS_REVIEW
    assert not result.ledger.requirements


@pytest.mark.asyncio
@pytest.mark.parametrize("field", ["count_value", "polarity", "excerpt"])
async def test_a_repair_that_changes_more_than_the_role_is_refused(field: str) -> None:
    changed = repaired_reply()
    count = changed["requirements"][2]
    if field == "count_value":
        count["count_value"] = 6
    elif field == "polarity":
        count["polarity"] = "negative"
        count["negation_quote"] = "Năm"
    else:
        count.update(excerpt="quả trứng", left_context="Năm ")
    provider = ScriptedProvider(
        PlannerProviderKind.LOCAL, [json.dumps(captured_reply()), json.dumps(changed)]
    )
    result = await service(provider).plan(plan_args())
    assert provider.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    assert result.decision is PlannerServiceDecision.NEEDS_REVIEW


@pytest.mark.asyncio
async def test_a_repair_that_drops_a_declared_negative_is_refused() -> None:
    dropped = repaired_reply()
    dropped["requirements"] = dropped["requirements"][:5]
    provider = ScriptedProvider(
        PlannerProviderKind.LOCAL, [json.dumps(captured_reply()), json.dumps(dropped)]
    )
    result = await service(provider).plan(plan_args())
    assert provider.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    assert result.decision is PlannerServiceDecision.NEEDS_REVIEW


@pytest.mark.asyncio
@pytest.mark.parametrize("damage", ["negative_role", "negative_target_range", "negative_edit_role"])
async def test_a_malformed_negative_row_still_skips_the_repair(damage: str) -> None:
    body = captured_reply()
    last = body["requirements"][-1]
    if damage == "negative_role":
        last["role"] = "final"
    elif damage == "negative_target_range":
        last["negative_target"] = 40
    else:
        last.update(requested_edit=True, role="preservation")
    provider = ScriptedProvider(PlannerProviderKind.LOCAL, [json.dumps(body)])
    result = await service(provider).plan(plan_args())
    assert provider.calls == [PlannerAttemptKind.NORMAL]
    assert (
        result.ledger.planner_attempts[0].repair_skip_reason
        == "planner_repair_skipped_undeclared_negative"
    )


def row_with_role(body: dict[str, Any], index: int, role: str) -> dict[str, Any]:
    changed = deepcopy(body)
    changed["requirements"][index]["role"] = role
    return changed


# Class sweep: every v6 row-level role/kind refusal and what the scope decode does with it.
# Tolerated: the conflict sits on a row that is neither a negative nor a flagged command, so the
# negative declarations stay readable and the repair can fix the row. Kept unsafe: the conflict
# sits on a negative row, a flagged command or a selector carrier (the declarations or the edit
# scope themselves are in doubt).
@pytest.mark.parametrize(
    ("index", "role"),
    [
        (0, "negative"),  # entity labelled as an exclusion
        (0, "counted_removal"),  # entity labelled as a removed count
        (0, "swap"),
        (1, "command"),  # entity labelled as a command without coverage
        (2, "negative"),  # count row labelled negative
        (2, "swap"),
        (2, "retained"),  # retained only fits an entity
        (3, "counted_removal"),  # relation labelled as a removed count
        (3, "preservation"),
    ],
)
def test_sweep_tolerated_row_role_conflicts_keep_negatives_readable(index: int, role: str) -> None:
    body = row_with_role(captured_reply(), index, role)
    with pytest.raises(ValidationError):
        RequirementPlannerPayload.model_validate(body)
    baseline = scope_of(body)
    assert baseline.state != "unsafe"
    assert len(baseline.declared) == 2


@pytest.mark.parametrize("role", ["final", "retained", "command", "counted_removal", "swap"])
@pytest.mark.parametrize("index", [4, 5])
def test_sweep_negative_row_role_conflict_stays_unsafe(index: int, role: str) -> None:
    body = row_with_role(captured_reply(), index, role)
    with pytest.raises(ValidationError):
        RequirementPlannerPayload.model_validate(body)
    assert decode_contextual_repair_baseline(body) is None
    assert scope_of(body).state == "unsafe"


def test_sweep_flagged_command_role_conflict_stays_unsafe() -> None:
    prompt = "Remove one bicycle near the wall."
    body = reply(
        row("one bicycle", "entity", change_kind="object_remove"),
        row("wall", "entity", "retained"),
        negative("Remove one bicycle", "object_remove", 0),
        command("Remove", "object_remove", [0], [2]),
    )
    body["requirements"][3]["role"] = "final"
    with pytest.raises(ValidationError):
        RequirementPlannerPayload.model_validate(body)
    assert decode_contextual_repair_baseline(body) is None
    assert scope_of(body, prompt, edit_instruction=True).state == "unsafe"


def test_sweep_selector_carrier_role_conflict_stays_unsafe() -> None:
    prompt = "Remove one bicycle leaning against the wall."
    body = reply(
        row("one bicycle", "entity", change_kind="object_remove"),
        row("wall", "entity", "retained"),
        negative("Remove one bicycle", "object_remove", 0),
        source_selectors=[selector("leaning against the wall", 2, 0, 1)],
    )
    body["requirements"][2]["role"] = "final"
    assert decode_contextual_repair_baseline(body) is None
    assert scope_of(body, prompt, edit_instruction=True).state == "unsafe"


@pytest.mark.parametrize(
    "damage", ["range", "cycle", "version", "missing_context", "target_missing_field"]
)
def test_sweep_non_role_refusals_do_not_become_tolerated(damage: str) -> None:
    body = repaired_reply()
    rows = body["requirements"]
    if damage == "range":
        rows[3]["depends_on"] = [0, 99]
    elif damage == "cycle":
        rows[0]["depends_on"] = [3]
    elif damage == "version":
        body["contract_version"] = "5"
    elif damage == "missing_context":
        del rows[1]["left_context"]
    else:
        rows[4]["negative_target"] = None
    assert decode_contextual_repair_baseline(body) is None or damage == "target_missing_field"
    assert scope_of(body).state == "unsafe" or damage == "target_missing_field"


@settings(max_examples=60, deadline=None, derandomize=True)
@given(roles=st.lists(st.sampled_from(ROLES), min_size=6, max_size=6))
def test_property_tolerance_never_reaches_negative_rows_or_the_strict_decoder(
    roles: list[str],
) -> None:
    body = captured_reply()
    for position, role in enumerate(roles):
        body["requirements"][position]["role"] = role
    try:
        RequirementPlannerPayload.model_validate(body)
        strict_valid = True
    except ValidationError:
        strict_valid = False
    tolerant = decode_contextual_repair_baseline(body)
    if strict_valid:
        assert tolerant is not None
    # Rows 4 and 5 are unflagged negatives: only ``negative`` and ``preservation`` fit them.
    if {roles[4], roles[5]} <= {"negative", "preservation"}:
        assert tolerant is not None
    else:
        assert tolerant is None
    # The repair path validates strictly regardless of what the baseline tolerated.
    if not strict_valid:
        with pytest.raises(ValidationError):
            decode_planner_reply(body, "v16")


def test_removed_count_role_needs_the_removed_basis() -> None:
    body = captured_reply()
    body["requirements"][2].update(change_kind="object_remove", role="counted_removal")
    payload = decode_contextual_repair_baseline(body)
    assert payload is not None
    assert contextual_role_conflicts(payload.requirements) == (2,)
    removed = payload.requirements[2].model_copy(update={"count_basis": "removed"})
    assert contextual_role_conflicts((*payload.requirements[:2], removed)) == ()


def test_prompt_states_the_depicted_count_role_rule() -> None:
    kwargs: dict[str, Any] = {
        "source_image": None,
        "attempt": PlannerAttemptKind.NORMAL,
        "previous_content": None,
        "language_fields": True,
        "count_noun": True,
        "relation": True,
    }
    v16 = render_requirement_planner_prompt_for_envelopes(
        env(PROMPT), None, wire_revision="v16", **kwargs
    )
    v15 = render_requirement_planner_prompt_for_envelopes(
        env("red fox"), None, wire_revision="v15", **kwargs
    )
    sentence = (
        "A depicted count uses role final; counted_removal only with change_kind object_remove"
        " and count_basis removed."
    )
    assert sentence in v16.system_text
    assert "counted_removal only" not in v15.system_text
