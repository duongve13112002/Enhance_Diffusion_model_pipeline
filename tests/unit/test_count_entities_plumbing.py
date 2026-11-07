"""R3-COUNT-READING: the bound ledger entities reach the count check (invariant I3).

A COUNT text is read only when its counted noun phrase is the recorded text of the one ledger
ENTITY the COUNT item is bound to by id; without a bound entity every form is unverifiable.
These tests follow the entities from the trusted ledger through the verification request and
the wire to the application's comparison.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from pydantic import ValidationError

from image_correction.audit_plan import RequirementKind
from image_correction.generation_acceptance import build_generation_verification_request
from image_correction.language_fields import CountReading
from image_correction.observation_verify import assemble_generation_verification_payload
from image_correction.visual_verifier import (
    VerificationRequirementInput,
    _validate_generation_output,
)
from tests.support.field_readings import fielded_ledger
from tests.unit.generation_acceptance_doubles import generation_candidate
from tests.unit.test_reviewed_ledger_simulation import _build, _envelope

# The count span contains the entity span, so the ledger binds them structurally.
BOUND = ("At least three horses.", 0, "horses", 0, "At least three horses")
# The entity stands in another sentence and the count names no binding: it is unbound.
UNBOUND = ("Horses. At least three horses.", 0, "Horses", 1, "At least three horses")
_MAX_RESPONSE_BYTES = 65_536
_SATISFIED = "yes - clearly shown"
# The planner's checked reading of "at least three" (labelled double; the words are never read).
_AT_LEAST_THREE = CountReading("at_least", 3, None, "single", False)


def _request(case: tuple[str, int, str, int, str] = BOUND):
    prompt, entity_segment, entity, count_segment, count = case
    ledger = _build(
        _envelope(prompt),
        [
            {"segment": entity_segment, "kind": "entity", "excerpt": entity},
            {"segment": count_segment, "kind": "count", "excerpt": count},
        ],
    )
    return build_generation_verification_request(
        job_id="job-plumbing",
        candidate=generation_candidate(0),
        ledger=fielded_ledger(ledger, overrides={count: _AT_LEAST_THREE}),
        original_prompt=prompt,
        references=(),
        planner_provider_id="qwen",
        planner_model_id="qwen-planner",
    )


def _reply(request: Any, **count: Any) -> str:
    reply: dict[str, Any] = {}
    for index, item in enumerate(request.requirements):
        row = {
            "requirement": item.text,
            "evidence": "Five horses are visible.",
            "answer": _SATISFIED,
        }
        if item.kind is RequirementKind.COUNT:
            row |= {
                "requested_form": "at least",
                "requested_number": 3,
                "counted": 5,
            } | count
        reply[f"r{index}"] = row
    reply["other"] = {"evidence": "Nothing else.", "answer": "no other damage"}
    return json.dumps(reply)


def _count_status(request: Any, **count: Any) -> str:
    payload = _validate_generation_output(
        _reply(request, **count), request=request, max_response_bytes=_MAX_RESPONSE_BYTES
    )
    (check,) = (
        check
        for check, item in zip(payload.checks, request.requirements, strict=False)
        if item.kind is RequirementKind.COUNT
    )
    return check.status.value


def _count_row(request: Any) -> VerificationRequirementInput:
    (row,) = (item for item in request.requirements if item.kind is RequirementKind.COUNT)
    return row


def test_the_bound_entity_text_is_recorded_on_the_count_row() -> None:
    row = _count_row(_request())
    assert row.count_text == "At least three horses"
    assert row.count_entities == ("horses",)


def test_an_unbound_count_records_no_entity_and_stays_off_the_wire() -> None:
    request = _request(UNBOUND)
    assert _count_row(request).count_entities == ()
    # The empty tuple is left off, so the request hash of an unbound count is unchanged.
    assert "count_entities" not in _count_row(request).model_dump(mode="json")
    assert "count_entities" in _count_row(_request()).model_dump(mode="json")


def test_binding_the_entity_changes_the_request_digest() -> None:
    assert _request().validation_context() != _request(UNBOUND).validation_context()


def test_the_lenient_claim_lifts_only_for_a_bound_entity() -> None:
    assert _count_status(_request()) == "satisfied"
    # I3: without the binding the strict rule applies, so "at least 3" with 5 shown demotes.
    assert _count_status(_request(UNBOUND)) == "unverifiable"


def test_the_reply_cannot_lift_a_lenient_claim_it_does_not_match() -> None:
    request = _request()
    # The reply reads "exactly 5" while the application reads "at least 3": it demotes.
    assert _count_status(request, requested_form="exactly", requested_number=5) == "unverifiable"
    assert _count_status(request, requested_number=4) == "unverifiable"
    assert _count_status(request, counted=2) != "satisfied"


@pytest.mark.parametrize(
    "fields",
    [
        {"kind": RequirementKind.ENTITY, "count_text": None},
        {"kind": RequirementKind.ATTRIBUTE, "count_text": None},
        {"kind": RequirementKind.COUNT, "count_text": None},
    ],
)
def test_entities_belong_to_a_count_row_with_a_count_text(fields: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        VerificationRequirementInput(
            requirement_id="req_a",
            text="horses",
            mandatory=True,
            count_entities=("horses",),
            **fields,
        )


def test_the_entity_list_is_bounded_and_non_blank() -> None:
    base: dict[str, Any] = {
        "requirement_id": "req_a",
        "kind": RequirementKind.COUNT,
        "text": "two horses",
        "mandatory": True,
        "count_text": "two horses",
    }
    VerificationRequirementInput(**base, count_entities=tuple("e" for _ in range(512)))
    with pytest.raises(ValidationError):
        VerificationRequirementInput(**base, count_entities=tuple("e" for _ in range(513)))
    with pytest.raises(ValidationError):
        VerificationRequirementInput(**base, count_entities=("",))


def test_the_assembly_applies_the_entities_it_is_given() -> None:
    rows = (
        ("req_a", "horses", True, True, RequirementKind.ENTITY),
        ("req_b", "at least 3", True, True, RequirementKind.COUNT),
    )
    reply = {
        "r0": {"requirement": "horses", "evidence": "Horses.", "answer": _SATISFIED},
        "r1": {
            "requirement": "at least 3",
            "evidence": "Five horses.",
            "requested_form": "at least",
            "requested_number": 3,
            "counted": 5,
            "answer": _SATISFIED,
        },
        "other": {"evidence": "Nothing else.", "answer": "no other damage"},
    }
    texts = {"req_b": "at least 3 horses"}
    readings = {"req_b": _AT_LEAST_THREE}
    plain = assemble_generation_verification_payload(
        reply, requirements=rows, count_texts=texts, count_readings=readings
    )
    bound = assemble_generation_verification_payload(
        reply,
        requirements=rows,
        count_texts=texts,
        count_entities={"req_b": ("horses",)},
        count_readings=readings,
    )
    other = assemble_generation_verification_payload(
        reply,
        requirements=rows,
        count_texts=texts,
        count_entities={"req_b": ("mugs",)},
        count_readings=readings,
    )
    assert plain["checks"][1]["status"] == "unverifiable"
    assert bound["checks"][1]["status"] == "satisfied"
    assert other["checks"][1]["status"] == "unverifiable"
