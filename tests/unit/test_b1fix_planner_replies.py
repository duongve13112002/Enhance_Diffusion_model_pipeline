"""b1fix C1/C2: the Batch 1 planner refusals replayed offline (R-261, R-260).

C1: four saved Claude planner replies wrote ``clarification`` with an empty ``question``; the
local model refuses it (min_length 1). The wire schema now states the same bound, the system text
tells a clear prompt to omit the object, and the field repair names it. Validation stays strict.
C2: a compound list relation (vn-02 r16 item 6, depends_on [0, 3, 4, 5]) declared ``atomic:
false`` keeps being refused; the system text and the repair feedback now ask for the split.
"""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from typing import Any, Literal

import pytest
from pydantic import ValidationError

from image_correction.planner_schema_diagnostics import planner_field_problems_of_text
from image_correction.planner_wire_schema import (
    EXCERPT_CHARACTER_PATTERN,
    project_requirement_planner_wire_schema,
)
from image_correction.requirement_ledger import (
    LedgerStatus,
    PlannerIssue,
    RequirementPlannerPayload,
)
from image_correction.requirement_planner import (
    _PLANNER_SYSTEM_TEXT,
    _feedback_text,
    _previous_excerpts,
)
from tests.support.planner_payload import model_item, model_ledger

_MAX_BYTES = 1 << 20
_VN02 = "1ee2c7e21fa165d06c3a4fb02a909042876cf4a84d436f060ba72b41b07152c3"


def _replies() -> list[dict[str, Any]]:
    fixtures = Path(__file__).resolve().parents[1] / "fixtures"
    document = json.loads(
        (fixtures / "planner_empty_clarification_replies.json").read_text(encoding="utf-8")
    )
    rows: list[dict[str, Any]] = document["replies"]
    return rows


@pytest.mark.parametrize("row", _replies(), ids=lambda row: row["response_sha256"][:8])
def test_captured_empty_question_is_refused_at_its_path_and_repair_says_omit(
    row: dict[str, Any],
) -> None:
    text = row["response_text"]
    assert hashlib.sha256(text.encode("utf-8")).hexdigest() == row["response_sha256"]
    with pytest.raises(ValidationError) as refused:
        RequirementPlannerPayload.model_validate(json.loads(text))
    errors = refused.value.errors(include_url=False, include_input=False)
    assert [(error["loc"], error["type"]) for error in errors] == [
        (("clarification", "question"), "string_too_short")
    ]
    problems = planner_field_problems_of_text(text, _MAX_BYTES)
    assert problems == (
        "clarification.question: is empty; omit the whole clarification object when the prompt "
        "is clear, or write the one question that a truly unclear prompt needs",
    )


@pytest.mark.parametrize("row", _replies(), ids=lambda row: row["response_sha256"][:8])
def test_the_same_reply_without_the_object_validates(row: dict[str, Any]) -> None:
    payload = json.loads(row["response_text"])
    del payload["clarification"]
    validated = RequirementPlannerPayload.model_validate(payload)
    assert validated.clarification is None


def test_a_nonempty_clarification_stays_strict() -> None:
    payload = json.loads(_replies()[0]["response_text"])
    payload["clarification"] = {"interpretation": "usable", "question": "Which side?"}
    assert RequirementPlannerPayload.model_validate(payload).clarification is not None
    for refused in (
        {"interpretation": "usable", "question": "two\nlines"},
        {"interpretation": "maybe", "question": "Which side?"},
        {"interpretation": "none"},
    ):
        broken = copy.deepcopy(payload)
        broken["clarification"] = refused
        with pytest.raises(ValidationError):
            RequirementPlannerPayload.model_validate(broken)


@pytest.mark.parametrize("wire_revision", ["v15", "v16"])
def test_wire_schema_question_bound_matches_the_ledger_model(
    wire_revision: Literal["v15", "v16"],
) -> None:
    schema = project_requirement_planner_wire_schema(
        [0], EXCERPT_CHARACTER_PATTERN, language_fields=True, wire_revision=wire_revision
    )
    clarification = schema["properties"]["clarification"]
    assert clarification["properties"]["question"] == {"type": "string", "minLength": 1}
    assert clarification["required"] == ["interpretation", "question"]
    assert "clarification" not in schema["required"]


def test_system_text_says_a_clear_prompt_omits_clarification_and_lists_split() -> None:
    assert (
        "clear if unambiguous (or omit), usable if best reading works, none if unexecutable."
        in _PLANNER_SYSTEM_TEXT
    )
    assert "atomic (one semantic obligation, any length/script; one item per listed thing)" in (
        _PLANNER_SYSTEM_TEXT
    )


def test_not_atomic_feedback_names_the_vn02_item_and_asks_for_the_split() -> None:
    row = next(item for item in _replies() if item["response_sha256"] == _VN02)
    previous = json.loads(row["response_text"])
    item = previous["requirements"][6]
    # The r16 shape: a relation over a list, bound to the anchor and three listed things.
    assert (item["kind"], item["depends_on"], item["atomic"]) == ("relation", [0, 3, 4, 5], False)
    excerpts = _previous_excerpts(row["response_text"])
    issue = PlannerIssue("segment_not_atomic", 0, "Model atomicity is missing or incomplete.", 6)
    text = _feedback_text(issue, excerpts)
    assert text.startswith(f"segment 0, item 6 ({item['excerpt']!r}): segment_not_atomic: ")
    assert "split it into one item per obligation" in text
    assert "one item per listed thing, depends_on naming that thing and the anchor" in text


def test_compound_list_relation_is_still_refused_and_the_split_is_trusted() -> None:
    prompt = "a bowl with herbs, beef and lime"
    entities = [
        model_item(prompt, "a bowl", "entity"),
        model_item(prompt, "herbs", "entity"),
        model_item(prompt, "beef", "entity"),
        model_item(prompt, "lime", "entity"),
    ]
    compound = [
        *entities,
        model_item(
            prompt, "with herbs, beef and lime", "relation", atomic=False, depends_on=[0, 1, 2, 3]
        ),
    ]
    refused = model_ledger(prompt, compound)
    assert refused.status is not LedgerStatus.COMPLETE
    assert "planner_segment_not_atomic" in {item.code for item in refused.diagnostics}
    split = [
        *entities,
        model_item(prompt, "with herbs", "relation", depends_on=[0, 1]),
        model_item(prompt, "beef", "relation", depends_on=[0, 2]),
        model_item(prompt, "lime", "relation", depends_on=[0, 3]),
    ]
    trusted = model_ledger(prompt, split)
    assert "planner_segment_not_atomic" not in {item.code for item in trusted.diagnostics}
