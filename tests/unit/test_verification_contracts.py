"""Adversarial tests for complete V06 visual-verification contracts."""

from __future__ import annotations

from copy import deepcopy

import pytest
from pydantic import ValidationError

from image_correction.verification_contracts import (
    FrozenPreservationGoal,
    FrozenRequirement,
    VerificationPayload,
    VerificationProvenance,
    VerificationValidationContext,
)


def context() -> VerificationValidationContext:
    return VerificationValidationContext(
        requirements=(
            FrozenRequirement(requirement_id="req-1", mandatory=True),
            FrozenRequirement(requirement_id="req-2", mandatory=False, applicable=False),
        ),
        preservation_goals=(FrozenPreservationGoal(preservation_id="preserve-1", mandatory=True),),
    )


def payload() -> dict[str, object]:
    return {
        "schema_version": "0.5",
        "stage": "verify",
        "checks": [
            {"requirement_id": "req-1", "status": "satisfied", "evidence": "Visible."},
            {
                "requirement_id": "req-2",
                "status": "not_applicable",
                "evidence": "Applicability conditions did not hold.",
            },
        ],
        "preservation_checks": [
            {"preservation_id": "preserve-1", "status": "passed", "evidence": "Stable."}
        ],
        "new_issues": [],
        "uncertainties": [],
        "recommendation": "accept",
    }


def test_payload_requires_complete_unique_frozen_coverage() -> None:
    assert VerificationPayload.validate_payload(payload(), context=context()).stage == "verify"

    missing = payload()
    missing["checks"] = missing["checks"][:1]  # type: ignore[index]
    with pytest.raises(ValidationError, match="every frozen requirement"):
        VerificationPayload.validate_payload(missing, context=context())

    duplicate = payload()
    duplicate["checks"] = [duplicate["checks"][0], duplicate["checks"][0]]  # type: ignore[index]
    with pytest.raises(ValidationError, match="unique"):
        VerificationPayload.validate_payload(duplicate, context=context())

    missing_preservation = payload()
    missing_preservation["preservation_checks"] = []
    with pytest.raises(ValidationError, match="every frozen preservation"):
        VerificationPayload.validate_payload(missing_preservation, context=context())


def test_applicability_is_application_owned() -> None:
    invalid = payload()
    invalid["checks"][0]["status"] = "not_applicable"  # type: ignore[index]
    with pytest.raises(ValidationError, match="applicable requirement"):
        VerificationPayload.validate_payload(invalid, context=context())

    invalid = payload()
    invalid["checks"][1]["status"] = "satisfied"  # type: ignore[index]
    with pytest.raises(ValidationError, match="inapplicable requirement"):
        VerificationPayload.validate_payload(invalid, context=context())


def test_new_issues_cannot_invent_or_duplicate_requirement_ids() -> None:
    invented = payload()
    invented["new_issues"] = [
        {
            "description": "Unexpected artifact.",
            "affected_requirement_ids": ["req-invented"],
            "severity": "blocking",
        }
    ]
    with pytest.raises(ValidationError, match="only frozen"):
        VerificationPayload.validate_payload(invented, context=context())

    duplicate = deepcopy(invented)
    new_issues = duplicate["new_issues"]  # type: ignore[index]
    new_issues[0]["affected_requirement_ids"] = ["req-1", "req-1"]
    with pytest.raises(ValidationError, match="unique"):
        VerificationPayload.validate_payload(duplicate, context=context())


def test_payload_cannot_spoof_application_provenance() -> None:
    spoofed = payload()
    spoofed["provenance"] = {"independent": True, "provider": "trusted"}
    with pytest.raises(ValidationError):
        VerificationPayload.validate_payload(spoofed, context=context())

    with pytest.raises(ValidationError, match="trusted application context"):
        VerificationPayload.model_validate(payload())


def test_provenance_derives_independence_and_labels_luna_as_reviewed_replay() -> None:
    common = {
        "independence_scope": "model",
        "verifier_provider_id": "codex",
        "verifier_model_id": "gpt-5.6-luna",
        "planner_provider_id": "codex",
        "planner_model_id": "gpt-5.6-luna",
        "evidence_source": "luna_agent_simulation",
        "prompt_revision": "V06",
        "prompt_sha256": "a" * 64,
        "source_sha256": "b" * 64,
        "candidate_sha256": "c" * 64,
        "replay_reviewed": True,
    }
    provenance = VerificationProvenance.model_validate(common)
    assert not provenance.is_independent_from_planner

    unreviewed = dict(common, replay_reviewed=False)
    with pytest.raises(ValidationError, match="reviewed"):
        VerificationProvenance.model_validate(unreviewed)

    spoofed = dict(common, independent=True)
    with pytest.raises(ValidationError):
        VerificationProvenance.model_validate(spoofed)


def test_contracts_are_deeply_immutable_and_bounded() -> None:
    report = VerificationPayload.validate_payload(payload(), context=context())
    with pytest.raises(ValidationError):
        report.recommendation = "review"  # type: ignore[misc]

    too_long = payload()
    too_long["uncertainties"] = ["x" * 2_049]
    with pytest.raises(ValidationError):
        VerificationPayload.validate_payload(too_long, context=context())
