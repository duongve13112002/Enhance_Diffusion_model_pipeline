"""In-memory planner schema labels never retain raw model text."""

from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from image_correction.planner_schema_diagnostics import (
    PlannerSchemaClassification,
    _fixed_error_code,
    classify_failed_planner_text,
)
from image_correction.requirement_ledger import PlannerAttemptEvidence

PRIVATE = "PRIVATE_PROMPT_OR_KEY_SENTINEL"


def _reply(**changes: object) -> dict[str, object]:
    reply: dict[str, object] = {
        "contract_version": "2",
        "stage": "requirement_planning",
        "requirements": [{"segment": 0, "kind": "entity", "excerpt": "cat"}],
        "non_visual": [],
    }
    reply.update(changes)
    return reply


@pytest.mark.parametrize(
    "content",
    [
        f"not json {PRIVATE}",
        'prose {"requirements":[]}',
        '```json\n{"requirements":[]}\n```',
        '{"x":1,"x":2}',
        '{"x":NaN}',
    ],
)
def test_malformed_text_has_only_fixed_json_structure_label(content: str) -> None:
    result = classify_failed_planner_text(content, 4096)
    assert result == PlannerSchemaClassification("json_structure", ())
    assert content not in repr(result)


@pytest.mark.parametrize(
    ("reply", "location", "code"),
    [
        (_reply(requirements=[PRIVATE]), "requirements.item", "item_non_object"),
        (
            _reply(requirements=[{"segment": 0, "kind": PRIVATE, "excerpt": "cat"}]),
            "requirements.item.kind",
            "field_invalid",
        ),
        (
            _reply(requirements=[{"segment": 0, "kind": "entity"}]),
            "requirements.item.excerpt",
            "field_missing",
        ),
        (
            _reply(requirements=[{"segment": "0", "kind": "entity", "excerpt": "cat"}]),
            "requirements.item.segment",
            "field_invalid",
        ),
        (_reply(contract_version="1"), "contract_version", "field_invalid"),
        (_reply(private_field=PRIVATE), "unknown", "field_extra"),
        (
            _reply(non_visual=[{"segment": 0, "excerpt": "a", PRIVATE: 1}]),
            "non_visual.item.unknown",
            "field_extra",
        ),
    ],
)
def test_wire_v2_failures_have_fixed_private_labels(
    reply: dict[str, object], location: str, code: str
) -> None:
    result = classify_failed_planner_text(json.dumps(reply), 8192)
    assert result.category == "payload_validation"
    assert (location, code) in zip(result.locations, result.codes, strict=True)
    assert PRIVATE not in repr(result)


def test_valid_reply_cannot_be_classified_as_a_failure() -> None:
    with pytest.raises(ValueError, match="valid"):
        classify_failed_planner_text(json.dumps(_reply()), 4096)


def test_existing_nondefault_response_bound_is_applied_without_artifact() -> None:
    with pytest.raises(ValueError, match="planner response cannot be classified"):
        classify_failed_planner_text("not-json", 1)


def test_many_distinct_errors_keep_at_most_eight_aligned_pairs() -> None:
    items = [{"segment": index, "kind": PRIVATE, PRIVATE + str(index): 1} for index in range(20)]
    result = classify_failed_planner_text(json.dumps(_reply(requirements=items)), 65536)
    assert len(result.locations) == len(result.codes) <= 8
    assert PRIVATE not in repr(result)


def test_unknown_validation_type_collapses_to_one_fixed_code() -> None:
    assert _fixed_error_code("some_future_pydantic_type", ("requirements",)) == "other_validation"


def test_a_received_response_failure_may_carry_schema_labels_and_nothing_else_may() -> None:
    # Decision 547: a Claude reply the payload model refused is a response failure with a digest.
    labels = {
        "provider_id": "claude",
        "model_id": "claude-haiku-5-5",
        "attempt": "normal",
        "outcome": "response_failure",
        "schema_error_category": "payload_validation",
        "schema_error_locations": ["requirements.item"],
        "schema_error_codes": ["binding_target_kind"],
    }
    received = PlannerAttemptEvidence.model_validate({**labels, "response_sha256": "a" * 64})
    assert received.schema_error_codes == ("binding_target_kind",)
    with pytest.raises(ValidationError, match="requires schema failure"):
        PlannerAttemptEvidence.model_validate(labels)  # no reply was received
    with pytest.raises(ValidationError, match="requires schema failure"):
        PlannerAttemptEvidence.model_validate(
            {**labels, "outcome": "rate_limited", "response_sha256": "a" * 64}
        )


def test_the_validation_error_classifier_matches_the_text_classifier() -> None:
    from image_correction.planner_schema_diagnostics import (
        classify_planner_validation_error,
        schema_evidence_fields,
    )
    from image_correction.requirement_ledger import RequirementPlannerPayload

    reply = _reply(requirements=[{"segment": 0, "kind": "entity", "excerpt": "cat", "x": 1}])
    with pytest.raises(ValidationError) as error:
        RequirementPlannerPayload.model_validate(reply)
    direct = classify_planner_validation_error(error.value)
    assert direct == classify_failed_planner_text(json.dumps(reply), 65536)
    assert direct.codes == ("field_extra",)
    assert schema_evidence_fields(None) == {}
    assert schema_evidence_fields(direct) == {
        "schema_error_category": "payload_validation",
        "schema_error_locations": direct.locations,
        "schema_error_codes": ("field_extra",),
    }


def test_old_attempt_evidence_parses_and_codes_are_strictly_bounded() -> None:
    old = {
        "provider_id": "qwen-requirement-planner",
        "model_id": "qwen35-2b",
        "attempt": "normal",
        "outcome": "schema_failure",
        "schema_error_category": "payload_validation",
        "schema_error_locations": ["requirements.item"],
        "schema_error_codes": ["source_offset_pair"],
    }
    parsed = PlannerAttemptEvidence.model_validate(old)
    assert parsed.schema_error_codes == ("source_offset_pair",)
    assert parsed.unmatched_excerpt_count == parsed.uncovered_word_segment_count == 0
    for codes, locations, category in (
        (["PRIVATE_KEY_SENTINEL"], ["requirements.item"], "payload_validation"),
        (["item_non_object"], [], "payload_validation"),
        (["item_non_object"], ["requirements.item"], "json_structure"),
        (["item_non_object"] * 9, ["requirements.item"] * 9, "payload_validation"),
    ):
        with pytest.raises(ValidationError):
            PlannerAttemptEvidence.model_validate(
                {
                    **old,
                    "schema_error_category": category,
                    "schema_error_locations": locations,
                    "schema_error_codes": codes,
                }
            )
    with pytest.raises(ValidationError):
        PlannerAttemptEvidence.model_validate({**old, "unmatched_excerpt_count": -1})
