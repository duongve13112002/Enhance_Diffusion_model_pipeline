"""planfail: four recorded Haiku edit-planner replies the validator refused, replayed offline.

The fixture ``tests/fixtures/planfail_haiku_edit_replies.json`` holds the reply bodies recorded by
the laptop FLUX edit round (planner without a grammar, ``prompt_only``). Every reply is a labelled
recording replayed through the real decoder and coverage analysis: no provider, no network.
Each refusal is the validator being right (a correctness gate), so the tests pin that the
recorded reply is still refused and that the conforming encoding the edit prompt now states
validates and binds to a trusted ledger. The prompt effect on a live model is not measured here.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from image_correction.planner_schema_diagnostics import (
    classify_planner_validation_error,
    planner_field_problems,
    planner_refusal_repairable,
)
from image_correction.requirement_ledger import (
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    RequirementPlannerPayload,
    analyse_planner_reply,
    decode_planner_reply,
)
from image_correction.requirement_planner import render_requirement_planner_prompt_for_envelopes
from tests.unit.test_planner_contract_v3 import env

_FIXTURE = Path(__file__).resolve().parents[1].joinpath("fixtures/planfail_haiku_edit_replies.json")
CASES: dict[str, Any] = json.loads(_FIXTURE.read_text(encoding="utf-8"))


def _case(name: str) -> tuple[dict[str, Any], str]:
    entry = CASES[name]
    return copy.deepcopy(entry["reply"]), entry["prompt"]


def _non_visual(prompt: str, excerpt: str) -> dict[str, Any]:
    start = prompt.index(excerpt)
    return {
        "segment": 0,
        "excerpt": excerpt,
        "left_context": prompt[:start][-12:],
        "right_context": prompt[start + len(excerpt) :][:12],
    }


def _refusal(body: dict[str, Any]) -> ValidationError:
    with pytest.raises(ValidationError) as caught:
        decode_planner_reply(body, "v16")
    return caught.value


def _outcome(body: dict[str, Any], prompt: str) -> Any:
    payload = decode_planner_reply(body, "v16")
    return analyse_planner_reply(env(prompt), payload, edit_instruction=True)


# ------------------------------------------------ neg-01 and neg-03: a negative with no participant


@pytest.mark.parametrize(
    ("name", "moved"),
    [
        ("neg-01-r2", ["keep the rest unchanged"]),
        ("neg-03-r4", ["đừng thêm", "hay đổi gì khác"]),
    ],
)
def test_a_participantless_predicate_negative_is_still_refused(name: str, moved: list[str]) -> None:
    body, _ = _case(name)
    rows = [r for r in body["requirements"] if r["kind"] == "negative"]
    assert [r["excerpt"] for r in rows] == moved
    assert all(r["negative_target"] == "predicate" and r["depends_on"] == [] for r in rows)
    error = _refusal(body)
    assert [e["type"] for e in error.errors()] == ["planner_negative_target_participants"]
    classification = classify_planner_validation_error(error)
    assert classification.codes == ("negative_target_binding",)
    # The class is repairable by code, but the repair itself is skipped for a declared negative
    # (decision 795 supplies only an omitted type; pinned in test_planner_v16_binding).
    assert planner_refusal_repairable("payload_validation", classification.codes)


@pytest.mark.parametrize(
    ("name", "quote", "removal_phrase"),
    [
        ("neg-01-r2", "keep the rest unchanged", "Remove all the people"),
        ("neg-03-r4", "đừng thêm hay đổi gì khác", "xóa chiếc xe máy ở góc trái"),
    ],
)
def test_the_conforming_encoding_is_a_non_visual_row_and_binds(
    name: str, quote: str, removal_phrase: str
) -> None:
    body, prompt = _case(name)
    body["requirements"] = [r for r in body["requirements"] if r["kind"] != "negative"]
    body["non_visual"].append(_non_visual(prompt, quote))
    uncarried = _outcome(body, prompt)
    assert "operation_removal_carrier_missing" in [issue.code for issue in uncarried.detail.issues]
    neg_index = len(body["requirements"])
    start = prompt.index(removal_phrase)
    body["requirements"].append(
        {
            "segment": 0,
            "excerpt": removal_phrase,
            "kind": "negative",
            "change_kind": "object_remove",
            "atomic": True,
            "depends_on": [0],
            "negative_target": 0,
            "requested_edit": True,
            "polarity": "negative",
            "left_context": prompt[:start],
            "right_context": prompt[start + len(removal_phrase) :],
            "role": "negative",
        }
    )
    for row in body["requirements"]:
        if row["kind"] == "event" and row["change_kind"] == "object_remove":
            row["covered_by"] = [0, neg_index]
    analysis = _outcome(body, prompt)
    assert analysis.outcome is PlannerAttemptOutcome.SUCCEEDED
    assert analysis.detail.issues == ()


# ------------------------------------------------ vn-03: keys outside the closed wire schema


def test_invented_keys_and_a_missing_stage_are_still_refused() -> None:
    body, _ = _case("vn-03-r2")
    assert "stage" not in body
    extras = {
        key
        for row in body["non_visual"]
        for key in row
        if key not in {"segment", "excerpt", "left_context", "right_context"}
    }
    assert extras == {"left_context_note", "right_context_note"}
    error = _refusal(body)
    assert {e["type"] for e in error.errors()} == {"extra_forbidden"}
    classification = classify_planner_validation_error(error)
    assert classification.codes == ("field_extra",)
    # Decision 988: the name of an invented key stays masked; the repair names its object by
    # position instead, so the refusal reaches the one repair.
    assert planner_refusal_repairable("payload_validation", classification.codes)
    assert planner_field_problems(error) == (
        "non_visual[0]: has a key the output schema does not define; delete every such key",
        "non_visual[1]: has a key the output schema does not define; delete every such key",
    )


def test_the_reply_with_only_the_schema_keys_validates() -> None:
    body, prompt = _case("vn-03-r2")
    for row in body["non_visual"]:
        row.pop("left_context_note")
        row.pop("right_context_note")
    stageless = copy.deepcopy(body)
    refusal = _refusal(stageless)
    assert [(e["type"], e["loc"]) for e in refusal.errors()] == [("missing", ("stage",))]
    assert planner_refusal_repairable(
        "payload_validation", classify_planner_validation_error(refusal).codes
    )
    body["stage"] = "requirement_planning"
    assert _outcome(body, prompt).outcome is PlannerAttemptOutcome.SUCCEEDED


# ------------------------------------------------ cnt-02: the selector quotes the target's words


def test_a_selector_over_the_target_noun_and_a_relation_row_is_still_incomplete() -> None:
    body, prompt = _case("cnt-02-r2")
    analysis = _outcome(body, prompt)
    assert analysis.outcome is PlannerAttemptOutcome.INCOMPLETE_COVERAGE
    assert [(i.code, i.role) for i in analysis.detail.issues] == [
        ("binding_selector_scope", "final_dependent")
    ]


def test_the_qualifier_selector_with_a_retained_anchor_binds() -> None:
    body, prompt = _case("cnt-02-r2")
    rows = body["requirements"]
    assert rows[2]["excerpt"] == "from the wire" and rows[2]["kind"] == "relation"
    del rows[2]
    rows[2]["depends_on"] = [0]
    rows[3]["depends_on"] = [0]
    rows[3]["covered_by"] = [2]
    body["source_selectors"] = [
        {
            "segment": 0,
            "excerpt": "from the wire",
            "edit_carrier": 2,
            "source_target": 0,
            "retained_anchors": [1],
            "left_context": "birds ",
            "right_context": ".",
        }
    ]
    analysis = _outcome(body, prompt)
    assert analysis.outcome is PlannerAttemptOutcome.SUCCEEDED
    assert analysis.detail.issues == ()


# ------------------------------------------------ the edit prompt states the rules


def _render(edit: bool, wire: str) -> Any:
    return render_requirement_planner_prompt_for_envelopes(
        env("Remove one of the birds from the wire."),
        None,
        source_image=None,
        edit_instruction=edit,
        attempt=PlannerAttemptKind.NORMAL,
        previous_content=None,
        wire_revision=wire,  # type: ignore[arg-type]
    )


RULES = (
    "make it a non_visual row, never a negative",
    "never quote the target's own words",
    "keep the retained anchor as an entity row with role retained listed in retained_anchors",
    (
        "put that locating phrase only in source_selectors"
        " (edit_carrier, source_target, retained_anchors)"
    ),
    "any relation depending on a removed entity triggers binding_negative_scope",
    "An object_remove edit needs a removal carrier",
    "must use change_kind object_replace, never object_remove",
    (
        "Reserve kind identity strictly for proper named persons,"
        " characters, brands, designs, or places"
    ),
    "every key it requires, stage included",
)


def test_only_a_v16_edit_job_carries_the_reply_rules() -> None:
    edit = _render(True, "v16").system_text
    assert all(rule in edit for rule in RULES)
    for other in (_render(False, "v16"), _render(True, "v15")):
        assert not any(rule in other.system_text for rule in RULES)
    assert _render(True, "v16").prompt_revision == "REQUIREMENT_LEDGER_V50"


def test_the_payload_model_keeps_extra_forbid() -> None:
    assert RequirementPlannerPayload.model_config.get("extra") == "forbid"
