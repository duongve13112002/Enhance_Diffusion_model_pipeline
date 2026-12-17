"""n7fix8 (R-261, R-259, decision 1001): the relation-negative sentence agrees with the validator.

n7fix7 told the v15 planner that a negative about where or how something is "names both
participants". With the excluded entity carrying polarity ``negative`` (the language-fields rule),
a predicate negative that depends on it is refused by ``planner_negative_target_participants``
(``requirement_ledger._negative_target_error``: a predicate needs affirmative entity participants),
which the planner reports as ``payload_validation`` / ``negative_target_binding``. Live re-measure:
Haiku relation rows 21/24 before the sentence, 9/24 after. The structure text now states only the
two shapes the payload model admits: an integer target inside the negative's own excerpt, or a
predicate whose depends_on holds affirmative entities only. No word list, no per-language rule
(decisions 576, 589). The replies below are code-built (labelled doubles); no model is called.
"""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from image_correction.merged_vlm_contract import (
    _SELECTOR_TEMPLATE_DIGESTS,
    MERGED_VLM_TEMPLATE_ID,
    MERGED_VLM_TEMPLATE_ID_V2,
)
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.requirement_ledger import (
    BLOCKING_PLANNER_ISSUES,
    PlannerAttemptKind,
    RequirementPlannerPayload,
    resolve_planner_payload,
)
from image_correction.requirement_planner import (
    _PLANNER_V15_STRUCTURE_TEXT,
    PLANNER_ILLUSTRATIONS,
    PLANNER_PROMPT_REVISION,
    PLANNER_RETAG_REPAIR_REVISION,
    render_requirement_planner_prompt_for_envelopes,
)
from tests.support.planner_payload import current_planner_reply
from tests.unit.test_planner_binding_invariants import typed_wire
from tests.unit.test_planner_contract_v3 import Item, blocking, env, wire

NEW_CLAUSE = (
    "negative_target index names an entity inside the negative's own excerpt, a relation"
    " negative's excluded entity included; otherwise use predicate and name in depends_on only"
    " affirmative entities, never an excluded one."
)
OLD_CLAUSE = "(a negative about where or how something is names both participants)"
PARTICIPANTS = "planner_negative_target_participants"
DEPENDENCY = "planner_negative_target_dependency"
KIND = "planner_negative_target_kind"

CAT, CHAIR, TABLE, RELATION, NEGATIVE = range(5)


def _items() -> list[Item]:
    """lmf691 row R01: the excluded place is the third entity, the retained participants first."""
    return [
        ("A cat", "entity", None),
        ("the chair", "entity", None),
        ("the table", "entity", None),
        ("on the chair", "relation", [0, 1]),
        ("not on the table", "negative", [0, 2]),
    ]


def _reply(
    *,
    target: object,
    depends_on: list[int],
    table_polarity: str | None = "negative",
    negative_polarity: str | None = None,
) -> dict[str, Any]:
    body = current_planner_reply(wire(_items()))
    row = body["requirements"][NEGATIVE]
    row["negative_target"] = target
    row["depends_on"] = depends_on
    row["requested_edit"] = False
    if table_polarity is not None:
        body["requirements"][TABLE]["polarity"] = table_polarity
    if negative_polarity is not None:
        row["polarity"] = negative_polarity
    return body


def _refusals(body: dict[str, Any]) -> list[str]:
    try:
        RequirementPlannerPayload.model_validate(body)
    except ValidationError as error:
        return [str(item["type"]) for item in error.errors()]
    return []


def test_the_old_clause_is_refused_at_the_participants_check() -> None:
    # The reply the old sentence asked for: both participants in depends_on, a predicate target,
    # the excluded place tagged negative as the language-fields rule tells the model to do.
    reply = _reply(target="predicate", depends_on=[CAT, TABLE])
    assert _refusals(reply) == [PARTICIPANTS]
    # Same reply with the excluded place tagged affirmative is admitted: the refusal is exactly
    # the polarity rule of ``_negative_target_error``, not the predicate shape itself.
    assert _refusals(_reply(target="predicate", depends_on=[CAT, TABLE], table_polarity=None)) == []


@pytest.mark.parametrize(
    ("name", "reply", "expected"),
    [
        # The two shapes the new clause teaches.
        ("integer target in its own excerpt", _reply(target=TABLE, depends_on=[TABLE]), []),
        (
            "integer target, retained participant also listed",
            _reply(target=TABLE, depends_on=[CAT, TABLE]),
            [],
        ),
        ("predicate over retained participants", _reply(target="predicate", depends_on=[CAT]), []),
        (
            "predicate over two retained participants",
            _reply(target="predicate", depends_on=[CAT, CHAIR]),
            [],
        ),
        # Shapes the validator refuses, so the prompt may never teach them.
        (
            "predicate naming the excluded entity",
            _reply(target="predicate", depends_on=[CAT, TABLE]),
            [PARTICIPANTS],
        ),
        (
            "predicate naming only the excluded entity",
            _reply(target="predicate", depends_on=[TABLE]),
            [PARTICIPANTS],
        ),
        (
            "predicate without a participant",
            _reply(target="predicate", depends_on=[]),
            [PARTICIPANTS],
        ),
        (
            "integer target missing from depends_on",
            _reply(target=TABLE, depends_on=[CAT]),
            [DEPENDENCY],
        ),
        (
            "integer target on itself",
            _reply(target=NEGATIVE, depends_on=[CAT]),
            ["planner_negative_target_self"],
        ),
        (
            "integer target on a relation item",
            _reply(target=RELATION, depends_on=[CAT, RELATION]),
            ["planner_binding_target_kind"],
        ),
        (
            "integer target outside the list",
            _reply(target=99, depends_on=[CAT]),
            ["planner_negative_target_range"],
        ),
    ],
)
def test_the_negative_target_forms_the_payload_model_admits_and_refuses(
    name: str, reply: dict[str, Any], expected: list[str]
) -> None:
    assert _refusals(reply) == expected, name


def test_a_relation_item_may_not_carry_an_entity_target() -> None:
    body = _reply(target="predicate", depends_on=[CAT])
    body["requirements"][RELATION]["negative_target"] = TABLE
    assert _refusals(body) == [KIND]
    body["requirements"][RELATION]["negative_target"] = "none"
    assert _refusals(body) == []


def _blocking_binding(text: str, body: dict[str, Any]) -> list[str]:
    payload = RequirementPlannerPayload.model_validate(body)
    found = [item.code for item in resolve_planner_payload(env(text), payload)[1]]
    return [code for code in found if code in BLOCKING_PLANNER_ISSUES]


def test_the_excluded_place_inside_the_excerpt_binds_only_as_the_integer_target() -> None:
    text = "A cat on the chair, not on the table."
    assert _blocking_binding(text, _reply(target=TABLE, depends_on=[CAT, TABLE])) == []
    # A predicate that leaves the excluded place out is payload-valid but the binder blocks it
    # (its excerpt names an entity the negative does not target): the clause therefore sends a
    # relation negative's excluded entity to the integer target, not to predicate.
    assert _blocking_binding(text, _reply(target="predicate", depends_on=[CAT])) == [
        "binding_negative_scope"
    ]


def test_a_predicate_over_affirmative_participants_binds_when_no_entity_is_excluded() -> None:
    text = "A cat beside a dog, never touching."
    items: list[Item] = [
        ("A cat", "entity", None),
        ("a dog", "entity", None),
        ("beside", "relation", [0, 1]),
        ("never touching", "negative", [0, 1]),
    ]
    body = current_planner_reply(wire(items))
    assert body["requirements"][3]["negative_target"] == "predicate"
    assert _refusals(body) == []
    assert _blocking_binding(text, body) == []
    # The same reply with one participant tagged excluded is the old-clause refusal.
    body["requirements"][1]["polarity"] = "negative"
    assert _refusals(body) == [PARTICIPANTS]


@pytest.mark.parametrize("index", range(len(PLANNER_ILLUSTRATIONS)))
def test_every_illustration_still_replays_as_a_valid_reply(index: int) -> None:
    sentence, items = PLANNER_ILLUSTRATIONS[index][1], PLANNER_ILLUSTRATIONS[index][2]
    listed = [
        (excerpt, kind, None if depends is None else list(depends))
        for excerpt, kind, depends in items
    ]
    assert blocking(sentence, listed) == []
    assert _refusals(typed_wire(listed)) == []


def _render(wire_revision: str, *, edit: bool, attempt: PlannerAttemptKind):
    return render_requirement_planner_prompt_for_envelopes(
        build_prompt_envelope(
            prompt_id="n7fix8",
            role=PromptRole.ORIGINAL,
            raw_content="A cat on the chair, not on the table.",
            declared_format=PromptFormat.NATURAL_LANGUAGE,
        ),
        None,
        source_image=None,
        edit_instruction=edit,
        attempt=attempt,
        previous_content=None if attempt is PlannerAttemptKind.NORMAL else "{}",
        language_fields=True,
        count_noun=True,
        relation=True,
        wire_revision=wire_revision,  # type: ignore[arg-type]
    )


def test_the_structure_text_teaches_only_the_admitted_shapes() -> None:
    assert NEW_CLAUSE in _PLANNER_V15_STRUCTURE_TEXT
    assert OLD_CLAUSE not in _PLANNER_V15_STRUCTURE_TEXT
    assert "both participants" not in _PLANNER_V15_STRUCTURE_TEXT
    # The coordinated-negatives clause of n7fix7 stays, after the new one.
    shared = "Negatives sharing one negation clause all use that whole clause as the excerpt."
    assert _PLANNER_V15_STRUCTURE_TEXT.index(NEW_CLAUSE) < _PLANNER_V15_STRUCTURE_TEXT.index(shared)
    # Structural vocabulary only: ASCII, no quoted example, no language name.
    assert _PLANNER_V15_STRUCTURE_TEXT.isascii()
    assert '"' not in _PLANNER_V15_STRUCTURE_TEXT


@pytest.mark.parametrize("edit", [False, True])
@pytest.mark.parametrize("attempt", [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR])
def test_the_new_clause_renders_only_where_the_structure_text_renders(
    edit: bool, attempt: PlannerAttemptKind
) -> None:
    v15 = _render("v15", edit=edit, attempt=attempt).system_text
    v16 = _render("v16", edit=edit, attempt=attempt).system_text
    assert NEW_CLAUSE in v15 and OLD_CLAUSE not in v15
    assert NEW_CLAUSE not in v16 and OLD_CLAUSE not in v16


def test_the_revisions_moved_with_the_prompt_bytes() -> None:
    assert PLANNER_PROMPT_REVISION == "REQUIREMENT_LEDGER_V54"
    assert PLANNER_RETAG_REPAIR_REVISION == "REQUIREMENT_LEDGER_RETAG_REPAIR_V56"
    assert (
        _render("v15", edit=False, attempt=PlannerAttemptKind.NORMAL).prompt_revision
        == PLANNER_PROMPT_REVISION
    )
    assert (MERGED_VLM_TEMPLATE_ID, MERGED_VLM_TEMPLATE_ID_V2) == (
        "merged_vlm_v26",
        "merged_vlm_v27",
    )
    # The retired templates keep the digests their stored evidence was written under.
    assert {"merged_vlm_v24", "merged_vlm_v25"} <= set(_SELECTOR_TEMPLATE_DIGESTS)
