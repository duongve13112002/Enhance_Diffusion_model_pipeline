"""R-261 diagnostic integration: explicit model declarations, never live inference."""

from __future__ import annotations

import inspect
import json

import pytest

from image_correction import vlm_diagnostic as diagnostic
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.requirement_ledger import (
    ExtractionMethod,
    LanguageCountRecord,
    LanguageFieldsRecord,
    LanguageItemRecord,
    LedgerStatus,
    RequirementKind,
    RequirementPlannerPayload,
    ledger_from_planner_payload,
)
from image_correction.requirement_planner import RequirementPlanningInvocation
from tests.support.count_wire import typed_count_fields

RETIRED_MEASUREMENTS = {
    "max_atomic_excerpt_units",
    "min_blocking_uncovered_run_units",
    "max_uncovered_unit_fraction",
}


def invocation(text: str, fmt: PromptFormat) -> RequirementPlanningInvocation:
    return RequirementPlanningInvocation(
        request_id="diagnostic-integration",
        allow_cloud=False,
        original_prompt=build_prompt_envelope(
            prompt_id="diagnostic-original",
            role=PromptRole.ORIGINAL,
            raw_content=text,
            declared_format=fmt,
        ),
        enhanced_prompt=None,
        source_image=None,
        edit_instruction=False,
    )


@pytest.mark.parametrize("function", [diagnostic.planner_stage, diagnostic.structured_case_ledger])
def test_retired_measurement_controls_are_absent_from_diagnostic_apis(function) -> None:
    assert not RETIRED_MEASUREMENTS.intersection(inspect.signature(function).parameters)


@pytest.mark.parametrize("text", ["B52", "第3研究室", "cafe\u0301 B52"])
@pytest.mark.parametrize("missing", [None, "coverage_complete", "atomic"])
def test_diagnostic_trust_requires_the_models_declarations(text: str, missing: str | None) -> None:
    assert not RETIRED_MEASUREMENTS.intersection(
        inspect.signature(diagnostic.planner_stage).parameters
    )
    request, validator_for = diagnostic.planner_stage(
        invocation(text, PromptFormat.NATURAL_LANGUAGE), include_source_image=False
    )
    item = {"segment": 0, "kind": "entity", "excerpt": text, "atomic": True}
    payload = {
        "contract_version": "3",
        "stage": "requirement_planning",
        "coverage_complete": True,
        "requirements": [item],
        "non_visual": [],
    }
    if missing == "atomic":
        item.pop("atomic")
    elif missing == "coverage_complete":
        payload.pop("coverage_complete")
    value = validator_for("qwen_thinking_off")(payload)
    assert value.complete is (missing is None)
    assert (value.ledger.status is LedgerStatus.COMPLETE) is (missing is None)
    assert bool(value.blocking_issue_codes) is (missing is not None)
    assert request.images == ()


@pytest.mark.parametrize(
    "fmt,text",
    [
        (PromptFormat.TAGS, "entity:B52"),
        (PromptFormat.JSON, '{"entity":"B52"}'),
    ],
)
def test_diagnostic_preserves_full_original_without_a_typed_trust_shortcut(fmt, text) -> None:
    for function in (diagnostic.planner_stage, diagnostic.structured_case_ledger):
        assert not RETIRED_MEASUREMENTS.intersection(inspect.signature(function).parameters)
    work = invocation(text, fmt)
    request, _ = diagnostic.planner_stage(work, include_source_image=False)
    payload = json.loads(request.user_text)
    assert payload["original_prompt"] == text
    assert payload["original_prompt_sha256"] == work.original_prompt.sha256
    assert diagnostic.structured_case_ledger(work).status is not LedgerStatus.COMPLETE


@pytest.mark.parametrize("has_reading", [True, False])
@pytest.mark.parametrize("value", [2, 7])
def test_diagnostic_forwards_the_model_count_to_verification(has_reading, value) -> None:
    """The same explicit count declaration must reach the real verification assembler."""
    from tests.unit.test_vlm_diagnostic import accepting_verify_reply, attachment

    work = invocation("Two apples.", PromptFormat.NATURAL_LANGUAGE)
    ledger = ledger_from_planner_payload(
        original=work.original_prompt,
        enhanced=None,
        payload=RequirementPlannerPayload.model_validate(
            {
                "contract_version": "3",
                "coverage_complete": True,
                "requirements": [
                    {"segment": 0, "kind": "entity", "excerpt": "apples", "atomic": True},
                    {
                        "segment": 0,
                        "kind": "count",
                        "excerpt": "Two apples",
                        "atomic": True,
                        "depends_on": [0],
                    },
                ],
            }
        ),
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="diagnostic-double",
        attempts=(),
        edit_instruction=False,
        order_verdicts=None,
    )
    count = next(item for item in ledger.requirements if item.kind is RequirementKind.COUNT)
    reading = LanguageCountRecord(
        basis="total",
        value=value,
        unit="single",
        digit_bound=False,
        noun_quote="apples",
        start=count.source.start,
        end=count.source.end,
    )
    ledger = ledger.model_copy(
        update={
            "language_fields": LanguageFieldsRecord(
                max_quote_characters=64,
                shapes=(),
                items=(
                    LanguageItemRecord(
                        item=1,
                        segment=0,
                        status="ok",
                        count=reading,
                        start=count.source.start,
                        end=count.source.end,
                        polarity="affirmative",
                    ),
                ),
            )
        }
    )
    if not has_reading:
        ledger = ledger.model_copy(update={"language_fields": None})
    request, validate = diagnostic.verification_stage(
        ledger,
        original_prompt=work.original_prompt.raw_content,
        source=attachment("SOURCE", "count-source", (255, 0, 0)),
        candidate=attachment("CANDIDATE", "count-candidate", (0, 255, 0)),
        preservation_goals=(),
        change_scope={},
    )
    answer = accepting_verify_reply(request.response_schema())
    for row in answer.values():
        if "counted" in row:
            row.update(typed_count_fields({"counted": value, "requested_number": value}))
    report = validate(answer)
    assert report.recommendation.value == ("accept" if has_reading else "review")
    assert [item.count.typed for item in report.checks if item.count is not None] == [has_reading]
