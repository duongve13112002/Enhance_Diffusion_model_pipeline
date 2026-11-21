"""R-261 integration regressions; all model declarations are labelled CPU doubles."""

from dataclasses import replace

import pytest
from pydantic import ValidationError

from image_correction.audit_plan import RequirementStatus
from image_correction.count_observation import attested_total, change_of
from image_correction.count_qualification import Trial
from image_correction.count_removal import _concept_bound, stored_count_bindings
from image_correction.fold_order_types import OrderCheckVerdicts, OrderVerdict
from image_correction.generation_planning import generation_prompt_envelope
from image_correction.language_fields import CountReading
from image_correction.prompts import PromptRole
from image_correction.requirement_ledger import (
    ExtractionMethod,
    OrderCheckEvidence,
    PlannerAttemptEvidence,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    RequirementPlannerPayload,
    ledger_from_planner_payload,
)
from image_correction.sam_count_route import sam_reading
from image_correction.visual_verifier import VerificationCountReading


def test_a_count_without_a_model_noun_cannot_bind_a_concept_by_prompt_substring():
    assert not _concept_bound(
        "two cups",
        ("cups",),
        "cups",
        ("q1",),
        {
            "q1": CountReading("total", 2, None, "single", False, None),
        },
    )


def test_a_model_noun_cannot_erase_the_declared_multi_entity_count_scope():
    plan = {
        "requirements": [
            {"id": "apples", "kind": "entity", "text": "apples", "depends_on": []},
            {"id": "table", "kind": "entity", "text": "a table", "depends_on": []},
            {
                "id": "count",
                "kind": "count",
                "text": "2 apples on a table",
                "depends_on": ["apples", "table"],
            },
        ],
        "regions": [],
        "edits": [],
    }
    binding = stored_count_bindings(
        plan,
        {
            "count": CountReading("total", 2, None, "single", False, "apples"),
        },
    )["count"]
    assert binding.entities == ("apples", "a table")
    assert binding.reading.noun == "apples"


def test_model_command_coverage_accepts_declared_entities_across_segments():
    original = generation_prompt_envelope("integration", PromptRole.ORIGINAL, "replace. cup")
    payload = RequirementPlannerPayload.model_validate(
        {
            "contract_version": "3",
            "coverage_complete": True,
            "requirements": [
                {
                    "segment": 0,
                    "excerpt": "replace",
                    "kind": "event",
                    "atomic": True,
                    "requested_edit": True,
                    "change_kind": "object_replace",
                    "depends_on": [1],
                    "covered_by": [1],
                },
                {"segment": 1, "excerpt": "cup", "kind": "entity", "atomic": True},
            ],
        }
    )
    ledger = ledger_from_planner_payload(
        original=original,
        enhanced=None,
        payload=payload,
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="fixture_model",
        attempts=(
            PlannerAttemptEvidence(
                provider_id="fixture_model",
                model_id="fixture_model",
                attempt=PlannerAttemptKind.NORMAL,
                outcome=PlannerAttemptOutcome.SUCCEEDED,
                order_check=OrderCheckEvidence(
                    outcome="completed",
                    candidates=1,
                    confirmed=1,
                    response_sha256="a" * 64,
                    elapsed_ms=0,
                ),
            ),
        ),
        edit_instruction=True,
        order_verdicts=OrderCheckVerdicts({(0, 7): OrderVerdict("order", ((9, 12),))}, "a" * 64),
    )
    assert [item.text for item in ledger.requirements] == ["cup"]
    assert len(ledger.folded_fragments) == 1


@pytest.mark.parametrize("kind", ["entity", "global"])
def test_legacy_empty_participants_do_not_mint_dependent_binding_evidence(kind):
    original = generation_prompt_envelope("integration", PromptRole.ORIGINAL, "東京15")
    payload = RequirementPlannerPayload.model_validate(
        {
            "contract_version": "3",
            "coverage_complete": True,
            "requirements": [
                {"segment": 0, "excerpt": "東京15", "kind": kind, "atomic": True, "depends_on": []}
            ],
        }
    )
    ledger = ledger_from_planner_payload(
        original=original,
        enhanced=None,
        payload=payload,
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="fixture_model",
        attempts=(),
        edit_instruction=False,
        order_verdicts=None,
    )
    assert ledger.coverage_verdict.value == "trusted"
    assert ledger.requirements[0].binding_evidence is None
    assert ledger.requirements[0].depends_on == ()


@pytest.mark.parametrize("noun", ["iPhone 15", "東京15", "cốc sứ", None])
def test_verification_count_transport_preserves_the_explicit_model_noun(noun):
    carried = VerificationCountReading(
        basis="total",
        value=2,
        value_high=None,
        unit="single",
        digit_bound=False,
        noun_quote=noun,
    )
    assert carried.as_reading().noun == noun
    assert carried.model_dump(mode="json")["noun_quote"] == noun


def test_verification_count_transport_requires_the_noun_field_even_when_unknown():
    with pytest.raises(ValidationError) as caught:
        VerificationCountReading(
            basis="total", value=2, value_high=None, unit="single", digit_bound=False
        )
    assert caught.value.errors(include_input=False)[0]["loc"] == ("noun_quote",)


_LEGACY_GOLD = {
    "case_id": "legacy-gold",
    "index": 0,
    "language": "en",
    "entity": "cups",
    "claim": "two cups",
    "expected_total": 2,
    "true_total": 2,
    "source_total": 3,
    "candidate_sha256": "b" * 64,
}


@pytest.mark.parametrize("kind", ["total", "relative"])
def test_a_qualification_trial_without_a_declared_noun_cannot_be_built(kind):
    # Decision 637: a gold-derived trial has no noun of its own; the field is required with no
    # default, so nothing can fill it from the entity or the registered truth.
    with pytest.raises(TypeError, match="noun"):
        Trial(kind=kind, **_LEGACY_GOLD)  # type: ignore[call-arg]


@pytest.mark.parametrize("kind", ["total", "relative"])
def test_a_registered_reading_with_its_noun_removed_cannot_attest(kind):
    trial = Trial(kind=kind, noun="cups", **_LEGACY_GOLD)
    assert trial.reading.noun == "cups"
    # The strict path still refuses a reading whose noun is absent (legacy gold evidence).
    reading = replace(trial.reading, noun=None)
    assert attested_total(trial.claim, (trial.entity,), fields=True, reading=reading) is None
    assert change_of(trial.claim, (trial.entity,), fields=True, reading=reading) is None
    status, observation = sam_reading(
        trial.claim,
        trial.entity,
        trial.true_total,
        relative=kind == "relative",
        source=trial.source_total if kind == "relative" else None,
        fields=True,
        reading=reading,
    )
    assert status is RequirementStatus.UNVERIFIABLE
    assert observation is None or not observation.typed
