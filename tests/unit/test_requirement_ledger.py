"""Trusted requirement-ledger extraction and provenance tests."""

from __future__ import annotations

import pytest

from image_correction.add_counts import EDIT_COUNT_VERDICT_REQUIRED, PromptCountVerdict
from image_correction.prompts import PromptEnvelope as Envelope
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.requirement_ledger import (
    CoverageVerdict,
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
    replacement_sources,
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


def test_replacement_count_attachment_inherits_source_while_keeping_count_and_identity_gates() -> (
    None
):
    raw = "Replace the bowl with two plates."
    original = envelope(raw, PromptFormat.NATURAL_LANGUAGE)
    base_requirements: list[dict[str, object]] = [
        {
            "segment": 0,
            "excerpt": "the bowl",
            "kind": "entity",
            "change_kind": "object_replace",
            "atomic": True,
            "polarity": "affirmative",
            "left_context": "Replace ",
            "right_context": " with two plates.",
            "role": "final",
            "plain_noun_phrase": True,
        },
        {
            "segment": 0,
            "excerpt": "the bowl",
            "kind": "negative",
            "change_kind": "object_replace",
            "atomic": True,
            "depends_on": [0],
            "negative_target": 0,
            "requested_edit": True,
            "polarity": "affirmative",
            "left_context": "Replace ",
            "right_context": " with two plates.",
            "role": "negative",
        },
        {
            "segment": 0,
            "excerpt": "plates",
            "kind": "entity",
            "change_kind": "object_add",
            "atomic": True,
            "polarity": "affirmative",
            "left_context": "with two ",
            "right_context": ".",
            "role": "final",
            "plain_noun_phrase": True,
        },
        {
            "segment": 0,
            "excerpt": "two plates",
            "kind": "count",
            "change_kind": "count",
            "atomic": True,
            "depends_on": [2],
            "negative_target": "none",
            "requested_edit": False,
            "polarity": "affirmative",
            "left_context": "with ",
            "right_context": ".",
            "role": "final",
            "count_basis": "total",
            "count_value": 2,
            "count_unit": "single",
            "count_quote": "two",
            "count_noun_quote": "plates",
        },
        {
            "segment": 0,
            "excerpt": "with",
            "kind": "relation",
            "change_kind": "object_replace",
            "atomic": True,
            "depends_on": [0, 2],
            "negative_target": "none",
            "requested_edit": False,
            "polarity": "affirmative",
            "left_context": "the bowl ",
            "right_context": " two plates.",
            "role": "swap",
            "relation_type": "other",
            "relation_anchor": 2,
        },
        {
            "segment": 0,
            "excerpt": "Replace",
            "kind": "event",
            "change_kind": "object_replace",
            "atomic": True,
            "depends_on": [],
            "negative_target": "none",
            "requested_edit": True,
            "covered_by": [0, 1, 2, 4],
            "polarity": "affirmative",
            "left_context": "",
            "right_context": " the bowl with two plates.",
            "role": "command",
        },
    ]

    def build_ledger(
        reqs: list[dict[str, object]],
        *,
        verdicts: tuple[PromptCountVerdict, ...] = (),
        stage_count_review: bool = False,
    ) -> RequirementLedger:
        payload = Payload.model_validate(
            {
                "contract_version": "6",
                "stage": "requirement_planning",
                "requirements": reqs,
                "non_visual": [],
                "coverage_complete": True,
                "source_selectors": [],
                "language": ["en"],
                "clarification": {"interpretation": "clear", "question": "None needed."},
            }
        )
        return ledger_from_planner_payload(
            edit_instruction=True,
            order_verdicts=None,
            original=original,
            enhanced=None,
            payload=payload,
            extraction_method=ExtractionMethod.LOCAL,
            provider_id="qwen-requirement-planner",
            attempts=(),
            count_verdicts=verdicts,
            stage_count_review=stage_count_review,
        )

    # Without count verdict or stage_count_review, EDIT_COUNT_VERDICT_REQUIRED holds.
    unverified = build_ledger(base_requirements)
    assert unverified.coverage_verdict is CoverageVerdict.NEEDS_REVIEW
    assert EDIT_COUNT_VERDICT_REQUIRED in {diag.code for diag in unverified.diagnostics}
    assert "planner_operation_attachment_conflict" not in {
        diag.code for diag in unverified.diagnostics
    }

    # With a matching PromptCountVerdict, the ledger is COMPLETE / TRUSTED and maps count -> source.
    dest_req = next(
        item
        for item in unverified.requirements
        if item.text == "plates" and item.kind.value == "entity"
    )
    src_req = next(
        item
        for item in unverified.requirements
        if item.text == "the bowl" and item.kind.value == "entity"
    )
    count_req = next(item for item in unverified.requirements if item.text == "two plates")
    matching_verdict = PromptCountVerdict(
        prompt_sha256=original.sha256,
        target_ids=(dest_req.id,),
        basis="total",
        unit="single",
        value=2,
        value_high=None,
        quantity_span=(22, 25),
        noun_span=(26, 32),
    )
    trusted = build_ledger(base_requirements, verdicts=(matching_verdict,))
    assert trusted.status is LedgerStatus.COMPLETE
    assert trusted.coverage_verdict is CoverageVerdict.TRUSTED
    assert replacement_sources(trusted)[count_req.id] == src_req.id

    # Negative controls: (COUNT, ATTRIBUTE) and (IDENTITY, IDENTITY) remain refused.
    count_attr_reqs = [dict(row) for row in base_requirements]
    count_attr_reqs[3]["change_kind"] = "attribute"
    count_attr_ledger = build_ledger(count_attr_reqs, stage_count_review=True)
    assert "planner_operation_attachment_conflict" in {
        diag.code for diag in count_attr_ledger.diagnostics
    }

    identity_reqs = [
        *[dict(row) for row in base_requirements],
        {
            "segment": 0,
            "excerpt": "plates",
            "kind": "identity",
            "change_kind": "identity",
            "atomic": True,
            "depends_on": [2],
            "negative_target": "none",
            "requested_edit": False,
            "polarity": "affirmative",
            "left_context": "with two ",
            "right_context": ".",
            "role": "final",
        },
    ]
    identity_ledger = build_ledger(identity_reqs, verdicts=(matching_verdict,))
    assert "planner_operation_attachment_conflict" in {
        diag.code for diag in identity_ledger.diagnostics
    }
