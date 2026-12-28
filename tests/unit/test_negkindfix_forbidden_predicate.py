"""A forbidden state, property, action or relation is one row shape (R-261, decision 1155).

The generation negation prompt states kind, target and participant of that row together, and each
refusal message of ``NEGATIVE_TARGET_ERRORS`` names its correction. The replies below are
code-built (labelled doubles) or recorded model output replayed offline; no model is called.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, NamedTuple

import pytest
from pydantic import ValidationError

from image_correction.generation_planning import is_trusted_generation_ledger
from image_correction.openai_planner_schema import planner_payload_from_wire
from image_correction.planner_schema_diagnostics import (
    classify_planner_validation_error,
    planner_field_problems_of_text,
)
from image_correction.requirement_ledger import (
    BLOCKING_PLANNER_ISSUES,
    NEGATIVE_TARGET_ERRORS,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    RequirementPlannerPayload,
    analyse_planner_reply,
    decode_planner_reply,
    planner_segments,
    resolve_planner_payload,
)
from image_correction.requirement_planner import (
    _NEGATION_FIELD_REPAIR_TEXT,
    _NEGATION_INVENTORY_TEXT,
    PlannerProviderError,
    render_requirement_planner_prompt_for_envelopes,
)
from tests.config_factories import make_requirement_planner_service
from tests.unit.test_planner_contract_v3 import env
from tests.unit.test_planner_wire_v9 import RecordingProvider
from tests.unit.test_requirement_planner import invocation

MISSING = "planner_negative_target_missing"
KIND = "planner_negative_target_kind"
PARTICIPANTS = "planner_negative_target_participants"
RECORD = json.loads(
    (Path(__file__).parents[1] / "fixtures/negkindfix_double_negation_replies.json").read_text(
        encoding="utf-8"
    )
)
LID_ROW_ERROR = f"requirements[2].negative_target: {NEGATIVE_TARGET_ERRORS[KIND]}"
EMPTY_ROW_ERROR = f"requirements[1].negative_target: {NEGATIVE_TARGET_ERRORS[PARTICIPANTS]}"
RULE = (
    "A forbidden state, property, action or relation of named things is a row of kind negative, "
    "never attribute, relation or event, whatever its polarity. Its negative_target is predicate. "
    "Give each of those things its own affirmative entity row, and list in depends_on every one of "
    "them and every other affirmative entity the excerpt names; with predicate, depends_on is "
    "never empty. Two exclusions keep another target. An excluded entity: its index, and every "
    "affirmative entity stays outside the excerpt. A forbidden concrete quoted display string: "
    "text, with change_kind text and no entity inside the excerpt."
)


class Case(NamedTuple):
    prompt: str
    things: tuple[str, ...]
    clause: str
    cues: tuple[str, ...]
    tempting_kind: str


CASES = {
    "state-single": Case(
        "A harbor. The lantern is not lit.", ("The lantern",), "not lit", ("not",), "attribute"
    ),
    "state-double": Case(
        "A harbor. Never leave the lantern unlit.",
        ("the lantern",),
        "Never leave the lantern unlit",
        ("Never", "unlit"),
        "attribute",
    ),
    "property-single": Case(
        "A harbor. The boat is never green.",
        ("The boat",),
        "never green",
        ("never",),
        "attribute",
    ),
    "property-double": Case(
        "A harbor. No showing the boat as not green.",
        ("the boat",),
        "No showing the boat as not green",
        ("No", "not"),
        "attribute",
    ),
    "action-single": Case(
        "A harbor. The heron does not fly.", ("The heron",), "does not fly", ("not",), "event"
    ),
    "action-double": Case(
        "A harbor. Refuse any heron that is not flying.",
        ("heron",),
        "Refuse any heron that is not flying",
        ("Refuse", "not"),
        "event",
    ),
    "relation-single": Case(
        "A harbor. The rope and the post never touch.",
        ("The rope", "the post"),
        "never touch",
        ("never",),
        "relation",
    ),
    "relation-double": Case(
        "A harbor. Do not keep the rope from touching the post.",
        ("the rope", "the post"),
        "Do not keep the rope from touching the post",
        ("not", "from"),
        "relation",
    ),
    "state-double-vi": Case(
        "Một bến cảng. Đừng để chiếc đèn không sáng.",
        ("chiếc đèn",),
        "Đừng để chiếc đèn không sáng",
        ("Đừng", "không"),
        "attribute",
    ),
    "action-single-zh": Case("一个港口。白鹭不飞。", ("白鹭",), "不飞", ("不",), "event"),
}


@pytest.fixture(params=CASES, ids=str)
def case(request: pytest.FixtureRequest) -> Case:
    return CASES[request.param]


def _inventory(*cues: str) -> dict[str, Any]:
    return {"negation_complete": True, "negation_count": len(cues), "negation_quotes": list(cues)}


def _reply(
    case: Case, *, kind: str = "negative", participants: list[int] | None = None
) -> dict[str, Any]:
    """Row 0 is the place, rows 1.. are the named things, the last row is the forbidden clause."""

    segments = planner_segments(env(case.prompt))
    place = re.split("[.。]", case.prompt)[0]
    rows: list[dict[str, Any]] = []
    for excerpt in (place, *case.things, case.clause):
        (segment,) = [part.index for part in segments if excerpt in part.text]
        rows.append({"segment": segment, "excerpt": excerpt, "atomic": True})
    for row in rows[:-1]:
        row.update(kind="entity", polarity="affirmative", plain_noun_phrase=True, **_inventory())
    rows[-1].update(
        kind=kind,
        polarity="negative",
        requested_edit=False,
        depends_on=(list(range(1, 1 + len(case.things))) if participants is None else participants),
        negative_target="predicate",
        **_inventory(*case.cues),
    )
    return {
        "contract_version": "5",
        "stage": "requirement_planning",
        "coverage_complete": True,
        "requirements": rows,
        "non_visual": [],
        "source_selectors": [],
    }


def _refusals(reply: dict[str, Any]) -> list[str]:
    try:
        decode_planner_reply(reply, "v15", inventories=True)
    except ValidationError as error:
        return [str(item["type"]) for item in error.errors()]
    return []


def test_a_positive_kind_with_predicate_is_refused(case: Case) -> None:
    assert _refusals(_reply(case, kind=case.tempting_kind)) == [KIND]


def test_a_predicate_without_a_participant_is_refused(case: Case) -> None:
    assert _refusals(_reply(case, participants=[])) == [PARTICIPANTS]


def test_the_stated_row_is_accepted_and_binds(case: Case) -> None:
    payload = decode_planner_reply(_reply(case), "v15", inventories=True)
    issues = resolve_planner_payload(env(case.prompt), payload)[1]
    assert [item.code for item in issues if item.code in BLOCKING_PLANNER_ISSUES] == []


def _render(
    *, wire: str = "v15", inventories: bool = True, problems: tuple[str, ...] = (), **options: Any
) -> Any:
    repair = bool(problems) or options.pop("repair", False)
    return render_requirement_planner_prompt_for_envelopes(
        env(RECORD["prompt"]),
        None,
        source_image=None,
        attempt=PlannerAttemptKind.REPAIR if repair else PlannerAttemptKind.NORMAL,
        previous_content="{}" if repair else None,
        schema_field_problems=problems,
        language_fields=True,
        count_noun=True,
        relation=True,
        predicate_generation=inventories,
        wire_revision=wire,  # type: ignore[arg-type]
        **options,
    )


def test_the_generation_prompt_states_kind_target_and_participant_together() -> None:
    rendered = _render()
    assert rendered.prompt_revision.endswith("_GEN_NEGATIONS_V04")
    assert "_GEN_NEGATIONS_V03" not in rendered.prompt_revision
    assert rendered.system_text.count(RULE) == 1
    assert "Kind negative is the row for a visual obligation that" in rendered.system_text
    # Structure only: the recorded prompt is no illustration and the V53 clause stays out.
    assert "lid" not in rendered.system_text.split()
    assert "both participants" not in rendered.system_text


@pytest.mark.parametrize("wire", ["v15", "v16"])
def test_the_rule_and_its_repair_sentence_stay_on_the_inventory_path(wire: str) -> None:
    problem = (EMPTY_ROW_ERROR,)
    for options in (
        {"inventories": False},
        {"inventories": False, "edit_instruction": True},
        {"inventories": False, "problems": problem},
        {"inventories": False, "edit_instruction": True, "problems": problem},
    ):
        text = _render(wire=wire, **options).system_text
        assert RULE not in text and _NEGATION_FIELD_REPAIR_TEXT not in text
    assert _NEGATION_FIELD_REPAIR_TEXT not in _render(wire=wire).system_text
    assert _NEGATION_FIELD_REPAIR_TEXT not in _render(wire=wire, repair=True).system_text


@pytest.mark.parametrize("scoped", [False, True])
def test_a_v16_inventory_prompt_keeps_its_text_and_revision(scoped: bool) -> None:
    normal = _render(wire="v16", scoped_generation=scoped)
    repair = _render(wire="v16", problems=(EMPTY_ROW_ERROR,), scoped_generation=scoped)
    for rendered in (normal, repair):
        assert rendered.inventories
        assert rendered.prompt_revision.endswith("_GEN_NEGATIONS_V03")
        assert _NEGATION_INVENTORY_TEXT in rendered.system_text
        assert "Kind negative is the row" not in rendered.system_text
        assert _NEGATION_FIELD_REPAIR_TEXT not in rendered.system_text


@pytest.mark.parametrize(
    ("wire", "mode", "scoped", "unchanged"),
    [
        (
            "v15",
            "edit",
            False,
            "0dae9cf03d4d11bdb8d83336d35a7eab39529417818be3866cdcd86f627420ac",
        ),
        (
            "v15",
            "generation",
            False,
            "ecc916f4ccf04891a2c3642a9a0e3928da91f1e2c7a2576a70ab8375d8a9c31f",
        ),
        (
            "v15",
            "generation",
            True,
            "65f4fc19a5532e3d88e67e96a14ba42eada7293bcfadd7f1fab5fb5dc24c669e",
        ),
        (
            "v16",
            "edit",
            False,
            "a7b93a5f4045577f326a716b220837f71ce1ca355e0afad9040be9912280ad9e",
        ),
        (
            "v16",
            "generation",
            False,
            "020824ed014aa38871880c3af06e9dfd11d678253a03a1fd583e9e3f546a5081",
        ),
        (
            "v16",
            "generation",
            True,
            "6af5d64d271aeeecab3f446e0cfa75ea8092ecda2f1483e0b57840f9b4c54238",
        ),
        (
            "v16",
            "inventories",
            False,
            "653554522df55ede91d199a9bfd8ca11a8ba66ff1d88e131ca2bb9aad0d841c2",
        ),
        (
            "v16",
            "inventories",
            True,
            "44adf9dee16cf23e44f0fcd82cdbe1ac1b391c7811edfc9c7994201aa7f20ef7",
        ),
    ],
)
def test_only_the_diagnostic_lines_differ_outside_the_v15_inventory_path(
    wire: str, mode: str, scoped: bool, unchanged: str
) -> None:
    # Decision 1156: outside the v15 inventories the system text, schema and revision of the normal
    # and the field-repair prompt keep the bytes the source had before this rule (``unchanged``).
    # The refusal messages are shared, so only those lines of the user text may differ.
    options = {"inventories": mode == "inventories", "edit_instruction": mode == "edit"}
    options["scoped_generation"] = scoped
    old = "requirements[1].negative_target: the wording before this rule"
    shown = [
        _render(wire=wire, problems=problems, **options)
        for problems in ((), (EMPTY_ROW_ERROR,), (old,))
    ]
    fixed = [
        [item.system_text, item.response_schema, item.prompt_revision, item.inventories]
        for item in shown
    ]
    assert fixed[1] == fixed[2]
    digest = hashlib.sha256(json.dumps(fixed[:2], sort_keys=True).encode()).hexdigest()
    assert digest == unchanged
    new_user, old_user = (json.loads(item.user_text) for item in shown[1:])
    assert new_user.pop("schema_validation_problems") == [EMPTY_ROW_ERROR]
    assert old_user.pop("schema_validation_problems") == [old]
    assert new_user == old_user


def test_the_repair_sentence_follows_the_general_lines_it_narrows() -> None:
    repaired = _render(problems=(EMPTY_ROW_ERROR,)).system_text
    assert "not only one of them" in _NEGATION_FIELD_REPAIR_TEXT
    assert repaired.index("[] on a dependent item with no participant") < repaired.index(
        _NEGATION_FIELD_REPAIR_TEXT
    )


def _plan(name: str, wire: str) -> tuple[str, bool, dict[str, Any]]:
    """An accepted plan on a wire: its prompt, whether it is an edit, and the reply."""

    rows: list[dict[str, Any]]
    prompt, rows = {
        "gate": (
            "A red gate must never be shut.",
            [
                {"excerpt": "A red gate", "kind": "entity"},
                {
                    "excerpt": "red",
                    "kind": "attribute",
                    "depends_on": [0],
                    "negative_target": "none",
                },
                {"excerpt": "never be shut", "depends_on": [0], "negative_target": "predicate"},
            ],
        ),
        "fog": (
            "A harbor. No fog.",
            [
                {"excerpt": "A harbor", "kind": "entity"},
                {"excerpt": "fog", "kind": "entity", "polarity": "negative"},
                {"excerpt": "No fog", "depends_on": [1], "negative_target": 1},
            ],
        ),
        "sign": (
            'The sign must never display "SALE".',
            [
                {"excerpt": "The sign", "kind": "entity"},
                {
                    "excerpt": 'never display "SALE"',
                    "depends_on": [],
                    "negative_target": "text",
                    "change_kind": "text",
                },
            ],
        ),
        "removal": (
            "Remove the mast. Keep the deck.",
            [
                {"excerpt": "the mast", "kind": "entity", "change_kind": "object_remove"},
                {
                    "excerpt": "Remove the mast",
                    "depends_on": [0],
                    "negative_target": 0,
                    "change_kind": "object_remove",
                    "requested_edit": True,
                },
                {"excerpt": "the deck", "kind": "entity", "change_kind": "attribute"},
                {
                    "excerpt": "Keep the deck",
                    "depends_on": [2],
                    "negative_target": "predicate",
                    "role": "preservation",
                },
            ],
        ),
        "replacement": (
            "Replace the mast with a flag.",
            [
                {"excerpt": "the mast", "kind": "entity", "change_kind": "object_replace"},
                {
                    "excerpt": "Replace the mast",
                    "depends_on": [0],
                    "negative_target": 0,
                    "change_kind": "object_replace",
                    "requested_edit": True,
                },
                {"excerpt": "a flag", "kind": "entity"},
                {
                    "excerpt": "Replace the mast with a flag",
                    "kind": "relation",
                    "depends_on": [0, 2],
                    "negative_target": "none",
                    "change_kind": "object_replace",
                    "role": "swap",
                },
            ],
        ),
        "banner": (
            'Remove "SALE".',
            [
                {
                    "excerpt": 'Remove "SALE"',
                    "depends_on": [],
                    "negative_target": "text",
                    "change_kind": "text",
                    "requested_edit": True,
                },
            ],
        ),
        "relabel": (
            'Replace "SALE" with "OPEN".',
            [
                {
                    "excerpt": 'Replace "SALE"',
                    "depends_on": [],
                    "negative_target": "text",
                    "change_kind": "text",
                    "requested_edit": True,
                },
                {
                    "excerpt": '"OPEN"',
                    "kind": "identity",
                    "depends_on": [],
                    "negative_target": "none",
                    "change_kind": "text",
                },
            ],
        ),
        "preservation": (
            "Do not alter the mast.",
            [
                {"excerpt": "the mast", "kind": "entity", "change_kind": "attribute"},
                {
                    "excerpt": "Do not alter the mast",
                    "depends_on": [0],
                    "negative_target": "predicate",
                    "role": "preservation",
                },
            ],
        ),
    }[name]
    edit = name not in {"gate", "fog", "sign"}
    segments = planner_segments(env(prompt))
    for row in rows:
        kind = row.setdefault("kind", "negative")
        row.setdefault("polarity", "negative" if kind == "negative" else "affirmative")
        row.setdefault("change_kind", "object_add" if kind == "entity" else "attribute")
        (row["segment"],) = (part.index for part in segments if row["excerpt"] in part.text)
        row["atomic"] = True
        if wire == "v16":
            retained = kind == "entity" and row["change_kind"] == "attribute"
            shown = "negative" if kind == "negative" else "final"
            row.setdefault("role", "retained" if retained else shown)
            row.update(left_context="", right_context="")
        else:
            row.pop("role", None)
        if kind == "entity":
            row["plain_noun_phrase"] = True
        elif kind == "negative":
            row.setdefault("requested_edit", False)
        if not edit:
            cues = [cue for cue in ("never", "No") if cue in row["excerpt"]]
            row.update(_inventory(*(cues if kind == "negative" else ())))
    reply = _envelope(rows, "6" if wire == "v16" else "5")
    if name == "relabel":
        reply["non_visual"] = [_non_visual(prompt, "with", wire)]
    return prompt, edit, reply


def _non_visual(prompt: str, excerpt: str, wire: str) -> dict[str, Any]:
    (segment,) = [part.index for part in planner_segments(env(prompt)) if excerpt in part.text]
    context = {"left_context": "", "right_context": ""} if wire == "v16" else {}
    return {"segment": segment, "excerpt": excerpt, **context}


def _envelope(rows: list[dict[str, Any]], version: str = "5") -> dict[str, Any]:
    return {
        "contract_version": version,
        "stage": "requirement_planning",
        "coverage_complete": True,
        "requirements": rows,
        "non_visual": [],
        "source_selectors": [],
    }


def _outcome(prompt: str, wire: Any, edit: bool, reply: dict[str, Any]) -> list[str]:
    """What the application says to a reply: its refusal codes, else its blocking issues."""

    try:
        payload = decode_planner_reply(reply, wire, inventories=not edit)
    except ValidationError as error:
        return [str(item["type"]) for item in error.errors()]
    analysis = analyse_planner_reply(env(prompt), payload, edit_instruction=edit)
    blocking = [item.code for item in analysis.issues if item.blocking]
    if not blocking:
        assert len(analysis.declared_requirements()) == len(reply["requirements"])
    return blocking


def _patched(reply: dict[str, Any], patches: dict[int, dict[str, Any]]) -> dict[str, Any]:
    """The reply with fields set per row; ``...`` omits a field."""

    rows = [
        {key: value for key, value in {**row, **patches.get(index, {})}.items() if value is not ...}
        for index, row in enumerate(reply["requirements"])
    ]
    return {**reply, "requirements": rows}


# The instructions of the messages, by the case each one is for.
ADVICE = {
    "undeclared": "omit the field on entity and global rows",
    "historical": "and on every row when contract_version is 2 or 3",
    "nonnegative": "none on every nonnegative dependent row",
    "forbidden": "a row for what is forbidden has kind negative",
    "kept": "predicate on a negative with role preservation",
    "string": "text for a quoted display string",
    "entity": "the zero-based position of the entity row for an excluded, removed or replaced",
    "state": "predicate for anything else",
    "listed": "must be listed in depends_on",
    "atomic": "must name an atomic entity",
    "participants": "the affirmative atomic entity row of every thing it describes",
    "excluded": "an excluded entity takes its position as negative_target instead",
    "forbidden string": "a forbidden quoted display string takes text with change_kind text",
    "any string": "removed or replaced quoted display string takes text with change_kind text",
    "ordered": "replacement of an object takes the position of its entity row with change_kind",
    "plain": "every other negative takes requested_edit false, a change_kind other than text, and "
    "the position of an excluded entity row or else predicate",
}
# Every branch of ``_negative_target_error``: an accepted plan, one fault in it, the code, and the
# instruction of its message that gives the accepted plan back. Each row runs on v15 and v16; role
# preservation exists on v16 only.
BRANCHES: list[tuple[str, dict[int, dict[str, Any]], str, str]] = [
    ("gate", {0: {"negative_target": None}}, "missing", "undeclared"),
    ("removal", {0: {"negative_target": None}}, "missing", "undeclared"),
    ("gate", {1: {"negative_target": ...}}, "missing", "nonnegative"),
    ("gate", {2: {"negative_target": ...}}, "missing", "state"),
    ("gate", {2: {"negative_target": None}}, "missing", "state"),
    ("fog", {2: {"negative_target": ...}}, "missing", "entity"),
    ("removal", {1: {"negative_target": None}}, "missing", "entity"),
    ("sign", {1: {"negative_target": None}}, "missing", "string"),
    ("banner", {0: {"negative_target": ...}}, "missing", "string"),
    ("preservation", {1: {"negative_target": ...}}, "missing", "kept"),
    ("gate", {0: {"negative_target": "none"}}, "kind", "undeclared"),
    ("gate", {1: {"negative_target": 0}}, "kind", "nonnegative"),
    ("gate", {2: {"kind": "attribute", "role": "final"}}, "kind", "forbidden"),
    ("gate", {2: {"negative_target": "none"}}, "kind", "state"),
    ("fog", {2: {"negative_target": "none"}}, "kind", "entity"),
    ("replacement", {1: {"negative_target": "none"}}, "kind", "entity"),
    ("sign", {1: {"negative_target": "none"}}, "kind", "string"),
    ("banner", {0: {"negative_target": "none"}}, "kind", "string"),
    ("preservation", {1: {"negative_target": 0}}, "kind", "kept"),
    ("preservation", {1: {"negative_target": "text"}}, "kind", "kept"),
    ("preservation", {1: {"negative_target": "none"}}, "kind", "kept"),
    ("gate", {2: {"negative_target": 2}}, "self", "state"),
    ("fog", {2: {"negative_target": 2}}, "self", "entity"),
    ("removal", {1: {"negative_target": 1}}, "self", "entity"),
    ("replacement", {1: {"negative_target": 1}}, "self", "entity"),
    ("sign", {1: {"negative_target": 1}}, "self", "string"),
    ("banner", {0: {"negative_target": 0}}, "self", "string"),
    ("gate", {2: {"negative_target": 9}}, "range", "state"),
    ("fog", {2: {"negative_target": 9}}, "range", "entity"),
    ("removal", {1: {"negative_target": 9}}, "range", "entity"),
    ("sign", {1: {"negative_target": 9}}, "range", "string"),
    ("banner", {0: {"negative_target": 9}}, "range", "string"),
    ("fog", {2: {"depends_on": []}}, "dependency", "listed"),
    ("removal", {1: {"depends_on": []}}, "dependency", "listed"),
    ("fog", {2: {"negative_target": 0}}, "dependency", "entity"),
    ("sign", {1: {"negative_target": 0}}, "dependency", "string"),
    ("fog", {1: {"atomic": False}}, "entity", "atomic"),
    ("gate", {2: {"negative_target": 1}}, "entity", "state"),
    ("relabel", {0: {"negative_target": 1}}, "entity", "string"),
    ("gate", {2: {"depends_on": []}}, "participants", "participants"),
    ("preservation", {1: {"depends_on": []}}, "participants", "participants"),
    ("gate", {0: {"polarity": "negative"}}, "participants", "participants"),
    ("gate", {0: {"polarity": "mixed"}}, "participants", "participants"),
    ("gate", {0: {"atomic": False}}, "participants", "participants"),
    ("fog", {2: {"negative_target": "predicate"}}, "participants", "excluded"),
    (
        "sign",
        {1: {"negative_target": "predicate", "change_kind": "attribute"}},
        "participants",
        "forbidden string",
    ),
    ("sign", {1: {"negative_target": "predicate", "depends_on": [0]}}, "edit", "any string"),
    ("sign", {1: {"change_kind": "attribute"}}, "edit", "any string"),
    ("banner", {0: {"negative_target": "predicate"}}, "edit", "any string"),
    ("banner", {0: {"change_kind": "object_remove"}}, "edit", "any string"),
    ("relabel", {0: {"negative_target": "predicate"}}, "edit", "any string"),
    ("relabel", {0: {"change_kind": "object_replace"}}, "edit", "any string"),
    ("gate", {2: {"requested_edit": True}}, "edit", "plain"),
    ("gate", {2: {"change_kind": "text"}}, "edit", "plain"),
    ("fog", {2: {"change_kind": "text"}}, "edit", "plain"),
    ("gate", {2: {"negative_target": "text"}}, "edit", "plain"),
    ("fog", {2: {"negative_target": "text"}}, "edit", "plain"),
    ("removal", {1: {"negative_target": "text"}}, "edit", "ordered"),
    ("replacement", {1: {"negative_target": "text"}}, "edit", "ordered"),
    ("removal", {1: {"negative_target": "predicate"}}, "edit", "ordered"),
    ("removal", {1: {"change_kind": "attribute"}}, "edit", "ordered"),
    ("removal", {1: {"change_kind": "text"}}, "edit", "ordered"),
    ("replacement", {1: {"negative_target": "predicate"}}, "edit", "ordered"),
]


@pytest.mark.parametrize(
    ("wire", "name", "fault", "rule", "advice"),
    [("v16", *row) for row in BRANCHES]
    + [("v15", *row) for row in BRANCHES if row[0] != "preservation"],
)
def test_each_refusal_branch_names_the_correction_that_is_accepted(
    wire: str, name: str, fault: dict[int, dict[str, Any]], rule: str, advice: str
) -> None:
    if wire == "v15":
        fault = {
            index: {key: value for key, value in patch.items() if key != "role"}
            for index, patch in fault.items()
        }
    prompt, edit, accepted = _plan(name, wire)
    assert _outcome(prompt, wire, edit, accepted) == []
    faulty = _patched(accepted, fault)
    code = f"planner_negative_target_{rule}"
    assert _outcome(prompt, wire, edit, faulty) == [code]
    message = NEGATIVE_TARGET_ERRORS[code]
    assert ADVICE[advice] in message
    shown = planner_field_problems_of_text(json.dumps(faulty), 100_000, inventories=not edit)
    assert any(message in line for line in shown), shown


def test_the_branch_table_covers_every_code() -> None:
    assert {f"planner_negative_target_{row[2]}" for row in BRANCHES} == set(NEGATIVE_TARGET_ERRORS)


@pytest.mark.parametrize("version", ["2", "3"])
@pytest.mark.parametrize("row", [0, 1, 2], ids=["entity", "attribute", "negative"])
@pytest.mark.parametrize("target", [None, 0, "none", "predicate", "text"])
def test_a_historical_row_validates_only_with_the_field_omitted(
    version: str, row: int, target: object
) -> None:
    # Payload versions 2 and 3 have a reader and no active wire, so the reader is called directly.
    prompt, _edit, reply = _plan("gate", "v15")
    newer = ("atomic", "depends_on") if version == "2" else ()
    allowed = ("segment", "excerpt", "kind", "polarity", "change_kind", "atomic", "depends_on")
    reply = {
        "contract_version": version,
        "stage": "requirement_planning",
        "requirements": [
            {key: item[key] for key in allowed if key in item and key not in newer}
            for item in reply["requirements"]
        ],
        "non_visual": [],
        **({} if version == "2" else {"coverage_complete": True}),
    }
    payload = RequirementPlannerPayload.model_validate(reply)
    if version == "3":
        issues = analyse_planner_reply(env(prompt), payload).issues
        assert [item.code for item in issues if item.blocking] == []
    faulty = _patched(reply, {row: {"negative_target": target}})
    code = MISSING if target is None else KIND
    with pytest.raises(ValidationError) as raised:
        RequirementPlannerPayload.model_validate(faulty)
    assert [str(item["type"]) for item in raised.value.errors()] == [code]
    assert f"{ADVICE['undeclared']}, {ADVICE['historical']};" in NEGATIVE_TARGET_ERRORS[code]
    shown = planner_field_problems_of_text(json.dumps(faulty), 100_000)
    assert any(NEGATIVE_TARGET_ERRORS[code] in line for line in shown), shown


@pytest.mark.parametrize("wire", ["v15", "v16"])
@pytest.mark.parametrize(
    ("prompt", "clause", "cue", "home"),
    [
        ("A harbor. No extra changes.", "No extra changes", "No", "non_visual"),
        ("A harbor. Not monochrome.", "Not monochrome", "Not", "global"),
        ("A harbor. Never a view from above.", "Never a view from above", "Never", "global"),
    ],
)
def test_a_clause_that_names_no_thing_is_never_a_negative(
    prompt: str, clause: str, cue: str, home: str, wire: str
) -> None:
    reply = _followed(prompt, ["A harbor"], [(clause, "predicate", [], cue)])
    if wire == "v16":
        reply["contract_version"] = "6"
        for row, role in zip(reply["requirements"], ("final", "negative"), strict=True):
            row.update(role=role, left_context="", right_context="")
    assert _outcome(prompt, wire, False, reply) == [PARTICIPANTS]
    ban = reply["requirements"].pop()
    if home == "global":
        ban["kind"] = "global"
        for field in ("negative_target", "depends_on", "requested_edit"):
            del ban[field]
        if wire == "v16":
            ban["role"] = "final"
        reply["requirements"].append(ban)
    else:
        reply["non_visual"] = [_non_visual(prompt, clause, wire)]
    assert _outcome(prompt, wire, False, reply) == []
    if home == "global":
        for target, code in ((None, MISSING), ("none", KIND), ("predicate", KIND)):
            faulty = _patched(reply, {1: {"negative_target": target}})
            assert _outcome(prompt, wire, False, faulty) == [code]
            assert ADVICE["undeclared"] in NEGATIVE_TARGET_ERRORS[code]
    advice = "never a negative: a forbidden scene, style, view or layout is a global row, and a "
    advice += "clause that only keeps or forbids change is a non_visual row"
    assert advice in NEGATIVE_TARGET_ERRORS[PARTICIPANTS]
    # The v15 rule and the diagnostic say the same; the v15 repair sentence points to the rule.
    assert advice in _render().system_text
    assert "global or non_visual row stated above" in _NEGATION_FIELD_REPAIR_TEXT


@pytest.mark.parametrize("wire", ["v15", "v16"])
@pytest.mark.parametrize(
    ("clause", "home"), [("Change nothing else", "non_visual"), ("Not monochrome", "global")]
)
def test_an_edit_clause_that_names_no_thing_is_never_a_negative(
    clause: str, home: str, wire: str
) -> None:
    prompt = f"Remove the mast. {clause}."
    reply = _plan("removal", wire)[2]
    removal = reply["requirements"][:2]
    ban = {**reply["requirements"][3], "excerpt": clause, "depends_on": []}
    reply["requirements"] = [*removal, ban]
    assert _outcome(prompt, wire, True, reply) == [PARTICIPANTS]
    if home == "global":
        dropped = ("negative_target", "depends_on", "requested_edit")
        style = {key: value for key, value in ban.items() if key not in dropped}
        style.update(kind="global", **({"role": "final"} if wire == "v16" else {}))
        reply["requirements"] = [*removal, style]
    else:
        reply["requirements"] = removal
        reply["non_visual"] = [_non_visual(prompt, clause, wire)]
    assert _outcome(prompt, wire, True, reply) == []


Ban = tuple[str, Any, list[int], str]


def _followed(prompt: str, entities: list[str], bans: list[Ban]) -> dict[str, Any]:
    """A v15 generation reply: entity rows (``-`` marks an excluded one), then the bans."""

    rows: list[dict[str, Any]] = [
        {
            "excerpt": name.removeprefix("-"),
            "kind": "entity",
            "polarity": "negative" if name.startswith("-") else "affirmative",
            "change_kind": "object_add",
            "plain_noun_phrase": True,
            **_inventory(),
        }
        for name in entities
    ]
    for excerpt, target, participants, cues in bans:
        rows.append(
            {
                "excerpt": excerpt,
                "kind": "negative",
                "polarity": "negative",
                "requested_edit": False,
                "negative_target": target,
                "depends_on": participants,
                "change_kind": "text" if target == "text" else "attribute",
                **_inventory(*cues.split("|")),
            }
        )
    segments = planner_segments(env(prompt))
    for row in rows:
        (row["segment"],) = (part.index for part in segments if row["excerpt"] in part.text)
        row["atomic"] = True
    return _envelope(rows)


@pytest.mark.parametrize(
    ("prompt", "entities", "bans"),
    [
        ("A gate must never be shut.", ["A gate"], [("never be shut", "predicate", [0], "never")]),
        (
            "Avoid leaving the gate unlocked.",
            ["the gate"],
            [("Avoid leaving the gate unlocked", "predicate", [0], "Avoid|unlocked")],
        ),
        (
            "The sail cannot be blue.",
            ["The sail"],
            [("cannot be blue", "predicate", [0], "cannot")],
        ),
        (
            "Never show the sail as not blue.",
            ["the sail"],
            [("Never show the sail as not blue", "predicate", [0], "Never|not")],
        ),
        ("The kite must not spin.", ["The kite"], [("must not spin", "predicate", [0], "not")]),
        (
            "Disallow the kite from not turning.",
            ["the kite"],
            [("Disallow the kite from not turning", "predicate", [0], "Disallow|not")],
        ),
        (
            "The rope and the railing must not touch.",
            ["The rope", "the railing"],
            [("must not touch", "predicate", [0, 1], "not")],
        ),
        (
            "Avoid the rope not touching the railing.",
            ["the rope", "the railing"],
            [("Avoid the rope not touching the railing", "predicate", [0, 1], "Avoid|not")],
        ),
        (
            "The rope must never touch the railing.",
            ["The rope", "the railing"],
            [("The rope must never touch the railing", "predicate", [0, 1], "never")],
        ),
        ("A harbor. No fog.", ["A harbor", "-fog"], [("No fog", 1, [1], "No")]),
        (
            "A harbor with no fog or smoke.",
            ["A harbor", "-fog", "-smoke"],
            [("no fog or smoke", 1, [1], "no"), ("no fog or smoke", 2, [2], "no")],
        ),
        (
            "The chimney must not emit smoke.",
            ["The chimney", "-smoke"],
            [("must not emit smoke", 1, [0, 1], "not")],
        ),
        (
            'The sign must never display "SALE".',
            ["The sign"],
            [('never display "SALE"', "text", [], "never")],
        ),
    ],
)
def test_a_reply_that_follows_the_text_literally_is_accepted(
    prompt: str, entities: list[str], bans: list[Ban]
) -> None:
    reply = _followed(prompt, entities, bans)
    assert _outcome(prompt, "v15", False, reply) == []
    payload = decode_planner_reply(reply, "v15", inventories=True)
    ledger = analyse_planner_reply(env(prompt), payload).declared_requirements()
    # The ledger is in source order, so rows are compared by their text.
    names = {row.id: row.text for row in ledger if row.kind.value == "entity"}
    things = [name.removeprefix("-") for name in entities]
    minted = [
        (
            row.text,
            names.get(str(row.negative_target), row.negative_target),
            {names[participant] for participant in row.depends_on},
        )
        for row in ledger
        if row.kind.value == "negative"
    ]
    expected = [
        (
            excerpt,
            things[target] if isinstance(target, int) else target,
            {things[index] for index in participants},
        )
        for excerpt, target, participants, _cues in bans
    ]
    assert len(minted) == len(expected)
    assert all(row in minted for row in expected)


@pytest.mark.parametrize(
    ("prompt", "entities", "ban", "refusal"),
    [
        (
            'The sign must never display "SALE".',
            ["The sign"],
            ('The sign must never display "SALE"', "text", [], "never"),
            "binding_negative_scope",
        ),
        (
            "The chimney must not emit smoke.",
            ["The chimney", "-smoke"],
            ("The chimney must not emit smoke", 1, [0, 1], "not"),
            "binding_negative_scope",
        ),
        (
            "The chimney must not emit smoke.",
            ["The chimney", "-smoke"],
            ("must not emit smoke", "predicate", [0], "not"),
            "binding_negative_scope",
        ),
        (
            "The rope must never touch the railing.",
            ["The rope", "the railing"],
            ("The rope must never touch the railing", "predicate", [0], "never"),
            "binding_negative_scope",
        ),
        (
            "The rope must never touch the railing.",
            ["The rope", "the railing"],
            ("The rope must never touch the railing", "predicate", [], "never"),
            PARTICIPANTS,
        ),
    ],
)
def test_what_the_text_rules_out_is_refused(
    prompt: str, entities: list[str], ban: Ban, refusal: str
) -> None:
    assert _outcome(prompt, "v15", False, _followed(prompt, entities, [ban])) == [refusal]


def _recorded(name: str) -> dict[str, Any]:
    reply = json.loads(RECORD["replies"][name]["text"])
    if name == "luna_first":
        # The OpenAI route removes its nullable placeholders before the shared decoder runs.
        reply = planner_payload_from_wire(reply, _render().response_schema)
    assert isinstance(reply, dict)
    return reply


@pytest.mark.parametrize(
    ("name", "refusals", "problems"),
    [
        ("luna_first", [KIND], (LID_ROW_ERROR,)),
        ("haiku_first", [PARTICIPANTS], (EMPTY_ROW_ERROR,)),
        ("haiku_repair", [], ()),
    ],
)
def test_the_recorded_replies_replay_as_reported(
    name: str, refusals: list[str], problems: tuple[str, ...]
) -> None:
    reply = _recorded(name)
    assert _refusals(reply) == refusals
    text = json.dumps(reply, ensure_ascii=False)
    assert planner_field_problems_of_text(text, 100_000, inventories=True) == problems


def _corrected(name: str) -> dict[str, Any]:
    """The recorded first reply with only what its repair message asks for."""

    reply = _recorded(name)
    rows = reply["requirements"]
    if name == "luna_first":
        rows[2]["kind"] = "negative"
    else:
        rows.append({**rows[0], "segment": 1, "excerpt": "the lid"})
        rows[1]["depends_on"] = [2]
    return reply


def _provider_refusal(reply: dict[str, Any]) -> PlannerProviderError:
    """What a client that validates the reply itself raises for a refused payload."""

    with pytest.raises(ValidationError) as raised:
        decode_planner_reply(reply, "v15", inventories=True)
    text = json.dumps(reply)
    return PlannerProviderError(
        PlannerAttemptOutcome.RESPONSE_FAILURE,
        response_sha256=hashlib.sha256(text.encode()).hexdigest(),
        schema_classification=classify_planner_validation_error(raised.value),
        refused_content=text,
    )


async def _planned(prompt: str, *replies: Any) -> tuple[RecordingProvider, Any]:
    """The ledger of a v15 generation whose provider double gives these replies in turn."""

    provider = RecordingProvider(list(replies))
    planner = make_requirement_planner_service(
        primary=provider,
        include_source_image=False,
        max_attempts=2,
        primary_repair_attempts=1,
        local_attempts=1,
        language_fields_mode="required",
        language_fields_max_quote_characters=64,
        predicate_generation=True,
    )
    request = invocation(raw=prompt, allow_cloud=True).model_copy(
        update={"source_image": None, "enhanced_prompt": None}
    )
    return provider, (await planner.plan(request)).ledger


@pytest.mark.asyncio
@pytest.mark.parametrize("client_refuses", [True, False], ids=["client-refused", "service-decoded"])
@pytest.mark.parametrize(
    ("prompt", "clause", "cue", "home"),
    [
        ("A harbor. No extra changes.", "No extra changes", "No", "non_visual"),
        ("A harbor. Not monochrome.", "Not monochrome", "Not", "global"),
    ],
)
async def test_a_repair_that_moves_a_nameless_ban_gives_a_trusted_ledger(
    prompt: str, clause: str, cue: str, home: str, client_refuses: bool
) -> None:
    first = _followed(prompt, ["A harbor"], [(clause, "predicate", [], cue)])
    place, ban = first["requirements"]
    moved = {**first, "requirements": [place]}
    if home == "global":
        dropped = ("negative_target", "depends_on", "requested_edit")
        row = {key: value for key, value in ban.items() if key not in dropped}
        moved["requirements"] = [place, {**row, "kind": "global"}]
    else:
        moved["non_visual"] = [_non_visual(prompt, clause, "v15")]
    provider, ledger = await _planned(
        prompt,
        _provider_refusal(first) if client_refuses else json.dumps(first),
        json.dumps(moved),
    )
    assert provider.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    assert is_trusted_generation_ledger(ledger)
    expected = [("A harbor", "entity"), (clause, "global")][: len(moved["requirements"])]
    assert [(row.text, row.kind.value) for row in ledger.requirements] == expected


@pytest.mark.asyncio
@pytest.mark.parametrize("client_refuses", [True, False], ids=["client-refused", "service-decoded"])
@pytest.mark.parametrize(
    ("name", "problem"),
    [("luna_first", LID_ROW_ERROR), ("haiku_first", EMPTY_ROW_ERROR)],
    ids=["luna", "haiku"],
)
async def test_the_correction_the_repair_asks_for_gives_a_trusted_ban_on_the_named_thing(
    name: str, problem: str, client_refuses: bool
) -> None:
    first = _recorded(name)
    provider, ledger = await _planned(
        RECORD["prompt"],
        _provider_refusal(first) if client_refuses else json.dumps(first),
        json.dumps(_corrected(name)),
    )
    assert provider.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    shown = provider.prompts[1]
    body = json.loads(shown.user_text)
    assert RULE in shown.system_text
    assert body["schema_validation_codes"] == ["negative_target_binding"]
    # Only a client that refuses the reply itself gets the per-field messages; a reply the
    # service decodes is repaired from the fixed label and the stated rule.
    assert body.get("schema_validation_problems") == ([problem] if client_refuses else None)
    assert (_NEGATION_FIELD_REPAIR_TEXT in shown.system_text) is client_refuses
    assert is_trusted_generation_ledger(ledger)
    (lid,) = [row for row in ledger.requirements if row.text == "the lid"]
    (ban,) = [row for row in ledger.requirements if row.kind.value == "negative"]
    assert (ban.negative_target, ban.depends_on) == ("predicate", (lid.id,))
