"""Trusted requirement-ledger extraction and provenance tests."""

from __future__ import annotations

import pytest

from image_correction.prompts import PromptEnvelope as Envelope
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.requirement_ledger import (
    ExtractionMethod,
    LedgerStatus,
    PlannerAttemptEvidence,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    PlannerQwenFailureCode,
    RequirementLedger,
    RequirementPlannerPayload,
    build_structured_requirement_ledger,
    ledger_from_planner_payload,
    planner_segments,
)


def test_old_ledger_attempt_without_qwen_failure_code_remains_readable() -> None:
    original = structured(envelope("entity:cat", PromptFormat.TAGS))
    legacy = original.model_dump(mode="json")
    legacy["planner_attempts"] = [
        {
            "provider_id": "qwen-requirement-planner",
            "model_id": "qwen35-2b",
            "attempt": "normal",
            "outcome": "response_failure",
            "response_sha256": None,
            "schema_error_category": None,
            "schema_error_locations": [],
            "schema_error_codes": [],
        }
    ]
    restored = RequirementLedger.model_validate(legacy)
    assert restored.planner_attempts[0].qwen_failure_code is None
    assert restored.model_dump(mode="json")["planner_attempts"][0]["qwen_failure_code"] is None


def test_v1_ledger_is_explicitly_upgraded_to_review() -> None:
    legacy = structured(envelope("entity:cat", PromptFormat.TAGS)).model_dump(mode="json")
    legacy["contract_version"] = "1"
    legacy.pop("coverage_verdict")
    legacy.pop("upgraded_from_version")
    restored = RequirementLedger.model_validate(legacy)
    assert restored.contract_version == "3"
    assert restored.upgraded_from_version == "1"
    assert restored.coverage_verdict.value == "needs_review"
    checked = RequirementLedger.model_validate(
        restored.model_dump(mode="json") | {"coverage_verdict": "trusted"}
    )
    assert checked.coverage_verdict.value == "needs_review"
    for field, value in (
        ("coverage_verdict", "trusted"),
        ("upgraded_from_version", "1"),
    ):
        with pytest.raises(ValueError, match="outside the v1 schema"):
            RequirementLedger.model_validate(legacy | {field: value})
    with pytest.raises(ValueError, match="coverage_verdict"):
        RequirementLedger.model_validate(
            {k: v for k, v in legacy.items() if k != "contract_version"} | {"contract_version": "3"}
        )
    with pytest.raises(ValueError, match="contract_version"):
        RequirementLedger.model_validate(
            {k: v for k, v in legacy.items() if k != "contract_version"}
        )


@pytest.mark.parametrize(
    ("code", "outcome"),
    [
        ("truncated_response", "provider_failure"),
        ("other_qwen_failure", "schema_failure"),
        ("other_qwen_failure", "domain_failure"),
        ("other_qwen_failure", "deadline_exceeded"),
        ("private-provider-message", "response_failure"),
    ],
)
def test_qwen_failure_evidence_rejects_unknown_or_mismatched_codes(code: str, outcome: str) -> None:
    with pytest.raises(ValueError):
        PlannerAttemptEvidence.model_validate(
            {
                "provider_id": "qwen-requirement-planner",
                "model_id": "qwen35-2b",
                "attempt": "normal",
                "outcome": outcome,
                "qwen_failure_code": code,
            }
        )


def test_qwen_failure_evidence_keeps_only_fixed_code_and_no_private_text() -> None:
    evidence = PlannerAttemptEvidence(
        provider_id="qwen-requirement-planner",
        model_id="qwen35-2b",
        attempt=PlannerAttemptKind.NORMAL,
        outcome=PlannerAttemptOutcome.RESPONSE_FAILURE,
        response_sha256=None,
        qwen_failure_code=PlannerQwenFailureCode.TRUNCATED_RESPONSE,
    )
    serialized = evidence.model_dump_json()
    assert "truncated_response" in serialized
    assert "PRIVATE_PROVIDER_SENTINEL" not in serialized
    assert PlannerAttemptEvidence.model_validate_json(serialized) == evidence


def envelope(raw: str, prompt_format: PromptFormat, *, enhanced: bool = False) -> Envelope:
    return build_prompt_envelope(
        prompt_id="enhanced_prompt" if enhanced else "original_prompt",
        role=PromptRole.ENHANCED if enhanced else PromptRole.ORIGINAL,
        raw_content=raw,
        declared_format=prompt_format,
    )


ATOMIC_UNITS = 4


def structured(
    original: Envelope,
    enhanced: Envelope | None = None,
    *,
    units: int = ATOMIC_UNITS,
) -> RequirementLedger:
    return build_structured_requirement_ledger(original, enhanced)


def reply(*items: tuple[int, str, str], non_visual: tuple[tuple[int, str], ...] = ()) -> Payload:
    return RequirementPlannerPayload.model_validate(
        {
            "contract_version": "2",
            "stage": "requirement_planning",
            "requirements": [
                {"segment": segment, "kind": kind, "excerpt": excerpt}
                for segment, kind, excerpt in items
            ],
            "non_visual": [
                {"segment": segment, "excerpt": excerpt} for segment, excerpt in non_visual
            ],
        }
    )


Payload = RequirementPlannerPayload


def provider_ledger(
    original: Envelope, payload: Payload, *, units: int = ATOMIC_UNITS
) -> RequirementLedger:
    return ledger_from_planner_payload(
        edit_instruction=False,
        order_verdicts=None,
        original=original,
        enhanced=None,
        payload=payload,
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="qwen-requirement-planner",
        attempts=(),
    )


def test_untyped_structured_natural_language_and_opaque_inputs_require_the_planner() -> None:
    for raw, prompt_format, code in (
        ("cat, two_cats", PromptFormat.TAGS, "structured_semantics_unresolved"),
        ('{"requirement":"a cat"}', PromptFormat.JSON, "structured_semantics_unresolved"),
        (
            "A cat is beside a chair.",
            PromptFormat.NATURAL_LANGUAGE,
            "unstructured_prompt_requires_planner",
        ),
        ("<broken", PromptFormat.OPAQUE, "source_not_losslessly_parsed"),
        ("Một con cáo đỏ.", PromptFormat.NATURAL_LANGUAGE, "unstructured_prompt_requires_planner"),
    ):
        ledger = structured(envelope(raw, prompt_format))
        assert ledger.status is LedgerStatus.NEEDS_REVIEW
        assert {item.code for item in ledger.diagnostics} == {code}


def test_enhanced_prompt_must_have_distinct_non_authoritative_provenance() -> None:
    original = envelope("entity:cat", PromptFormat.TAGS)
    duplicate_identity = build_prompt_envelope(
        prompt_id="original_prompt",
        role=PromptRole.ENHANCED,
        raw_content="attribute:blue collar",
        declared_format=PromptFormat.TAGS,
    )

    with pytest.raises(ValueError, match="distinct provenance"):
        structured(original, duplicate_identity)


@pytest.mark.parametrize(
    "raw,fmt",
    [
        ("entity:cat, count:two cats, negative:no hat", PromptFormat.TAGS),
        ('{"entity":"cat","negative":"no hat"}', PromptFormat.JSON),
        ("<scene><entity>cat</entity><negative>no hat</negative></scene>", PromptFormat.XML),
        ("★★★★★", PromptFormat.NATURAL_LANGUAGE),
    ],
)
def test_structure_and_shape_without_model_declarations_never_earn_trust(raw, fmt):
    original = envelope(raw, fmt)
    ledger = structured(original)
    assert ledger.status is LedgerStatus.NEEDS_REVIEW
    assert ledger.coverage_verdict.value == "needs_review"
    assert ledger.requirements == ()
    assert planner_segments(original)


@pytest.mark.parametrize("noun", ["iPhone 15", "F-16 aircraft", "東京タワー tower", "★★★★★"])
def test_explicit_model_declarations_bind_any_noun_without_shape_inference(noun):
    original = envelope(noun, PromptFormat.NATURAL_LANGUAGE)
    payload = Payload.model_validate(
        {
            "contract_version": "3",
            "coverage_complete": True,
            "requirements": [{"segment": 0, "kind": "entity", "excerpt": noun, "atomic": True}],
        }
    )
    ledger = provider_ledger(original, payload)
    assert ledger.status is LedgerStatus.COMPLETE
    assert ledger.coverage_verdict.value == "trusted"
    assert ledger.requirements[0].text == noun
    assert ledger.requirements[0].depends_on == ()
    assert ledger.requirements[0].model_atomic is True
    assert ledger.model_coverage_complete is True
    assert RequirementLedger.model_validate(ledger.model_dump(mode="json")) == ledger
