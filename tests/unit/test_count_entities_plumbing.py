"""R3-COUNT-READING: model noun evidence reaches count verification.

Explicit model participants and noun quotes travel from the trusted ledger to verification.
Entity-label spelling never supplies a missing noun or overrides a checked model reading.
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
    VisualVerifierError,
    _validate_generation_output,
    shown_requirement_text,
)
from tests.support.count_wire import typed_count_fields
from tests.support.field_readings import fielded_ledger
from tests.unit.generation_acceptance_doubles import generation_candidate
from tests.unit.test_reviewed_ledger_simulation import _build, _envelope

# Explicit model participant declarations; source containment has no authority.
BOUND = ("At least three horses.", 0, "horses", 0, "At least three horses", (0,))
UNBOUND = ("Horses. At least three horses.", 0, "Horses", 1, "At least three horses", ())
_MAX_RESPONSE_BYTES = 65_536
_SATISFIED = "yes - clearly shown"
# The planner's checked reading of "at least three" (labelled double; the words are never read).
_AT_LEAST_THREE = CountReading("at_least", 3, None, "single", False, "horses")


def _request(
    case: tuple[str, int, str, int, str, tuple[int, ...]] = BOUND,
    *,
    reading: CountReading = _AT_LEAST_THREE,
):
    prompt, entity_segment, entity, count_segment, count, participants = case
    ledger = _build(
        _envelope(prompt),
        [
            {"segment": entity_segment, "kind": "entity", "excerpt": entity},
            {
                "segment": count_segment,
                "kind": "count",
                "excerpt": count,
                "depends_on": list(participants),
            },
        ],
    )
    return build_generation_verification_request(
        job_id="job-plumbing",
        candidate=generation_candidate(0),
        ledger=fielded_ledger(
            ledger,
            ("en",),
            readings={
                item.id: reading
                for item in ledger.requirements
                if item.kind is RequirementKind.COUNT
            },
            max_quote_characters=64,
        ),
        original_prompt=prompt,
        references=(),
        planner_provider_id="qwen",
        planner_model_id="qwen-planner",
    )


def _reply(request: Any, **count: Any) -> str:
    reply: dict[str, Any] = {}
    for index, item in enumerate(request.requirements):
        row = {"requirement": shown_requirement_text(item), "evidence": "Five horses are visible."}
        if item.kind is RequirementKind.COUNT:
            # Decision 940: a count item carries what the verifier counted, never an answer.
            row |= typed_count_fields({"counted": 5} | count)
        else:
            row["answer"] = _SATISFIED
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


def test_the_model_noun_is_carried_even_without_entity_participants() -> None:
    request = _request(UNBOUND)
    assert _count_row(request).count_entities == ("horses",)
    assert _count_row(request).model_dump(mode="json")["count_entities"] == ["horses"]
    assert "count_entities" in _count_row(_request()).model_dump(mode="json")


def test_binding_the_entity_changes_the_request_digest() -> None:
    assert _request().validation_context() != _request(UNBOUND).validation_context()


def test_the_checked_model_noun_does_not_require_an_entity_label_match() -> None:
    assert _count_status(_request()) == "satisfied"
    assert _count_status(_request(UNBOUND)) == "satisfied"


def test_a_missing_model_noun_cannot_be_recovered_from_an_entity_label() -> None:
    missing = CountReading("at_least", 3, None, "single", False)
    assert _count_status(_request(reading=missing)) == "unverifiable"


def test_the_application_compares_the_count_with_its_own_checked_claim() -> None:
    request = _request()
    # The application reads "at least 3" from the planner; the reply states only what it counted.
    assert _count_status(request, counted=3) == "satisfied"
    assert _count_status(request, counted=2) == "violated"
    assert _count_status(request, counted=0) == "violated"
    assert _count_status(request, counted="unknown") == "unverifiable"
    # A reply that states its own number or form is refused, never read.
    reply = json.loads(_reply(request))
    count_key = next(key for key, row in reply.items() if "counted" in row)
    reply[count_key]["requested_number"] = 5
    with pytest.raises(VisualVerifierError):
        _validate_generation_output(
            json.dumps(reply), request=request, max_response_bytes=_MAX_RESPONSE_BYTES
        )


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
            "counted": 5,
            "count_status": "counted one by one",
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
    assert plain["checks"][1]["status"] == "satisfied"
    assert bound["checks"][1]["status"] == "satisfied"
    assert other["checks"][1]["status"] == "satisfied"
