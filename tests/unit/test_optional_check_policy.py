"""R3-POLICY-CHOICES (decision 319(3)): optional check policies of the result gate.

The verifier reports are labelled CPU fixtures; nothing here is live verification.
"""

from __future__ import annotations

from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.config import RuntimeSettings
from image_correction.result_gate import (
    ADVISORY_PASS_REASONS,
    BLOCK_OPTIONAL_CHECKS,
    FULL_PASS_REASONS,
    OPTIONAL_VIOLATED_REASON,
    FinalResultDecision,
    FinalResultStatus,
    OptionalCheckPolicy,
    ResultGateInput,
    apply_result_gate,
)
from image_correction.verification_contracts import (
    FrozenPreservationGoal,
    VerificationCheckRef,
)
from tests.unit.test_automatic_add_config import payload
from tests.unit.test_claude_escalation import (
    MERGE_PRESERVATIONS,
    MERGE_REQUIREMENTS,
    gate_technical,
    merge_payload,
    merged_report,
)
from tests.unit.test_result_gate import PRESERVATIONS, REQUIREMENTS, gate, visual_report

BLOCK = BLOCK_OPTIONAL_CHECKS
UNREAD_ADVISORY = OptionalCheckPolicy(unverifiable="advisory", violated="block")
ALL_ADVISORY = OptionalCheckPolicy(unverifiable="advisory", violated="advisory")
POLICIES = (BLOCK, UNREAD_ADVISORY, ALL_ADVISORY)
OPTIONAL_PRESERVATIONS = (FrozenPreservationGoal(preservation_id="preserve-1", mandatory=False),)
REQUIREMENT_STATUSES = ("satisfied", "violated", "unverifiable")
PRESERVATION_STATUSES = ("passed", "failed", "unverifiable")


def decide(
    policy: OptionalCheckPolicy,
    *,
    optional_status: str = "satisfied",
    preservation_status: str = "passed",
    optional_preservation: bool = False,
    **report_options: Any,
) -> FinalResultDecision:
    updates: dict[str, object] = {"optional_policy": policy}
    if optional_preservation:
        updates["preservation_goals"] = OPTIONAL_PRESERVATIONS
    report = visual_report(
        optional_status=optional_status, preservation_status=preservation_status, **report_options
    )
    return apply_result_gate(gate(report, **updates))


def expected(
    policy: OptionalCheckPolicy, *, unread: bool, failed: bool
) -> tuple[FinalResultStatus, tuple[str, ...]]:
    """The design table (section 3), written independently of the implementation."""

    unread_blocks = unread and policy.unverifiable == "block"
    failed_blocks = failed and policy.violated == "block"
    if unread_blocks or (failed_blocks and policy.unverifiable == "block"):
        return FinalResultStatus.NEEDS_REVIEW, ("optional_check_unresolved",)
    if failed_blocks:
        return FinalResultStatus.NEEDS_REVIEW, (OPTIONAL_VIOLATED_REASON,)
    if unread or failed:
        return FinalResultStatus.PASSED_AUTOMATED_CHECKS, ADVISORY_PASS_REASONS
    return FinalResultStatus.PASSED_AUTOMATED_CHECKS, FULL_PASS_REASONS


@pytest.mark.parametrize("policy", POLICIES)
@pytest.mark.parametrize("optional_status", REQUIREMENT_STATUSES)
@pytest.mark.parametrize("preservation_status", PRESERVATION_STATUSES)
def test_result_gate_policy_matrix_for_optional_requirement_and_preservation(
    policy: OptionalCheckPolicy, optional_status: str, preservation_status: str
) -> None:
    decision = decide(
        policy,
        optional_status=optional_status,
        preservation_status=preservation_status,
        optional_preservation=True,
    )
    unread = "unverifiable" in {optional_status, preservation_status}
    failed = optional_status == "violated" or preservation_status == "failed"
    assert (decision.status, decision.reason_codes) == expected(
        policy, unread=unread, failed=failed
    )
    if decision.status is FinalResultStatus.PASSED_AUTOMATED_CHECKS:
        assert bool(decision.advisory_check_ids) == (unread or failed)


def test_an_advisory_pass_names_the_unresolved_checks_and_never_the_full_pass_code() -> None:
    decision = decide(UNREAD_ADVISORY, optional_status="unverifiable")
    assert decision.status is FinalResultStatus.PASSED_AUTOMATED_CHECKS
    assert decision.reason_codes == ADVISORY_PASS_REASONS
    assert decision.advisory_check_ids == ("optional-1",)
    assert "all_automated_checks_passed" not in decision.reason_codes
    # A clean result keeps the full pass code and an unchanged (omitted) advisory field.
    clean = decide(UNREAD_ADVISORY)
    assert clean.reason_codes == FULL_PASS_REASONS
    assert "advisory_check_ids" not in clean.model_dump()


def test_advisory_pass_emits_distinct_reason_codes_the_decision_validator_enforces() -> None:
    passed = decide(ALL_ADVISORY, optional_status="violated")
    values = passed.model_dump()
    values["advisory_check_ids"] = passed.advisory_check_ids
    assert FinalResultDecision.model_validate(values) == passed
    # The full pass code with advisory ids, the advisory codes without ids, a mixture and an
    # advisory id on a non-pass are all refused.
    for changes in (
        {"reason_codes": FULL_PASS_REASONS},
        {"advisory_check_ids": ()},
        {"reason_codes": (*FULL_PASS_REASONS, "optional_checks_advisory")},
        {
            "status": FinalResultStatus.NEEDS_REVIEW,
            "reason_codes": ("optional_check_unresolved",),
            "trusted_visual_evidence": False,
        },
    ):
        with pytest.raises(ValidationError):
            FinalResultDecision.model_validate({**values, **changes})


@pytest.mark.parametrize("policy", POLICIES)
def test_result_gate_advisory_policy_never_bypasses_mandatory_failure(
    policy: OptionalCheckPolicy,
) -> None:
    for kwargs in (
        {"mandatory_status": "violated"},
        {"severity": "blocking"},
    ):
        decision = decide(policy, optional_status="unverifiable", **kwargs)
        assert decision.status is FinalResultStatus.NOT_COMPLETED
    mandatory_preservation = decide(
        policy, optional_status="unverifiable", preservation_status="failed"
    )
    assert mandatory_preservation.status is FinalResultStatus.NOT_COMPLETED
    unread = decide(policy, optional_status="unverifiable", mandatory_status="unverifiable")
    assert unread.status is FinalResultStatus.NEEDS_REVIEW
    assert "mandatory_requirement_unverifiable" in unread.reason_codes
    uncertain = decide(
        policy, optional_status="unverifiable", uncertainties=("Detail is too small.",)
    )
    assert uncertain.status is FinalResultStatus.NEEDS_REVIEW
    assert "verifier_uncertainty" in uncertain.reason_codes


@pytest.mark.parametrize("policy", POLICIES)
def test_result_gate_advisory_policy_blocks_untrusted_verifier(
    policy: OptionalCheckPolicy,
) -> None:
    decision = decide(policy, optional_status="unverifiable", same_model=True)
    assert decision.status is FinalResultStatus.NEEDS_REVIEW
    assert "visual_evidence_not_trusted" in decision.reason_codes
    assert not decision.trusted_visual_evidence


@pytest.mark.parametrize("policy", POLICIES)
def test_result_gate_advisory_policy_retains_verifier_disagreement(
    policy: OptionalCheckPolicy,
) -> None:
    # A recorded disagreement on the OPTIONAL check r3 still blocks (decision 242).
    local = merge_payload(
        "local", ("satisfied", "satisfied", "unverifiable"), ("passed", "passed"), None
    )
    claude = merge_payload("claude", ("satisfied",) * 3, ("passed", "passed"), None)
    _, report = merged_report(local, claude)
    label = report.provenance.escalation
    assert label is not None
    recorded = label.model_copy(
        update={"disagreements": (VerificationCheckRef(kind="requirement", check_id="r3"),)}
    )
    marked = report.model_copy(
        update={"provenance": report.provenance.model_copy(update={"escalation": recorded})}
    )
    decision = apply_result_gate(
        ResultGateInput(
            execution_status="ready",
            requirements=MERGE_REQUIREMENTS,
            preservation_goals=MERGE_PRESERVATIONS,
            preservation_mode="semantic",
            optional_policy=policy,
            technical_report=gate_technical(),
            visual_report=marked,
        )
    )
    assert decision.status is FinalResultStatus.NEEDS_REVIEW
    assert "verifier_disagreement" in decision.reason_codes


@pytest.mark.parametrize("policy", POLICIES)
def test_result_gate_missing_reports_fail_closed(policy: OptionalCheckPolicy) -> None:
    decision = apply_result_gate(gate(None, optional_policy=policy))
    assert decision.status is FinalResultStatus.NEEDS_REVIEW
    assert decision.reason_codes == ("visual_verification_missing",)
    with pytest.raises(ValidationError):
        gate(visual_report(), optional_policy=policy, technical_report=None)


def test_result_gate_ignores_model_emitted_mandatory_flag() -> None:
    # The optional flag comes from the frozen registry; a reply cannot carry one (O1).
    report = visual_report(optional_status="unverifiable")
    raw = report.payload.model_dump()
    raw["checks"][1]["mandatory"] = False
    with pytest.raises(ValidationError):
        type(report.payload).model_validate(raw)
    # Registry says mandatory: the same unreadable check blocks under every policy.
    mandatory_registry = tuple(item.model_copy(update={"mandatory": True}) for item in REQUIREMENTS)
    for policy in POLICIES:
        decision = apply_result_gate(
            gate(report, optional_policy=policy, requirements=mandatory_registry)
        )
        assert decision.status is FinalResultStatus.NEEDS_REVIEW
        assert decision.reason_codes == ("mandatory_requirement_unverifiable",)


def test_the_policy_pair_that_weighs_a_failed_check_less_than_an_unread_one_is_refused() -> None:
    with pytest.raises(ValidationError, match="optional_policy_inconsistent"):
        OptionalCheckPolicy(unverifiable="block", violated="advisory")
    with pytest.raises(ValidationError):
        OptionalCheckPolicy(unverifiable="maybe", violated="block")  # type: ignore[arg-type]


# Property: a policy pair differs from block/block only where the block/block decision is an
# optional-only review, and then only towards a pass or the narrower violation reason.
@settings(max_examples=120, deadline=None)
@given(
    policy=st.sampled_from(POLICIES),
    optional_status=st.sampled_from(REQUIREMENT_STATUSES),
    preservation_status=st.sampled_from(PRESERVATION_STATUSES),
    optional_preservation=st.booleans(),
    mandatory_status=st.sampled_from(("satisfied", "violated", "unverifiable")),
    same_model=st.booleans(),
)
def test_each_policy_pair_differs_from_block_only_on_optional_only_review_reasons(
    policy: OptionalCheckPolicy,
    optional_status: str,
    preservation_status: str,
    optional_preservation: bool,
    mandatory_status: str,
    same_model: bool,
) -> None:
    options = {
        "optional_status": optional_status,
        "preservation_status": preservation_status,
        "optional_preservation": optional_preservation,
        "mandatory_status": mandatory_status,
        "same_model": same_model,
    }
    base = decide(BLOCK, **options)
    other = decide(policy, **options)
    optional_codes = {"optional_check_unresolved", OPTIONAL_VIOLATED_REASON}
    pass_codes = {*FULL_PASS_REASONS, *ADVISORY_PASS_REASONS}
    rest_base = tuple(code for code in base.reason_codes if code not in optional_codes | pass_codes)
    rest_other = tuple(
        code for code in other.reason_codes if code not in optional_codes | pass_codes
    )
    # Every non-optional reason survives unchanged under every policy.
    assert rest_base == rest_other
    if base.status is not other.status:
        # Only a review caused by optional checks alone can turn into a pass.
        assert base.status is FinalResultStatus.NEEDS_REVIEW and not rest_base
        assert other.status is FinalResultStatus.PASSED_AUTOMATED_CHECKS
        assert other.reason_codes == ADVISORY_PASS_REASONS
        assert mandatory_status == "satisfied" and not same_model
    elif base.reason_codes != other.reason_codes:
        # Same status, other optional entry: block/block names the unresolved check, the
        # advisory pairs may narrow it to the violation or drop it behind other reasons.
        assert base.status is FinalResultStatus.NEEDS_REVIEW
        assert set(other.reason_codes) - set(base.reason_codes) <= {OPTIONAL_VIOLATED_REASON}
    # Mandatory failure and untrusted evidence never pass, whatever the policy.
    if mandatory_status != "satisfied" or same_model:
        assert other.status is not FinalResultStatus.PASSED_AUTOMATED_CHECKS


def test_the_gate_input_requires_an_explicit_policy() -> None:
    values = gate(visual_report()).model_dump()
    del values["optional_policy"]
    with pytest.raises(ValidationError):
        ResultGateInput.model_validate(values)
    assert PRESERVATIONS and REQUIREMENTS  # fixtures stay the shared ones


def review(data: dict[str, Any]) -> dict[str, Any]:
    block = data["correction"]["review"]
    assert isinstance(block, dict)
    return block


def test_committed_profile_values_are_block_block() -> None:
    loaded = RuntimeSettings.model_validate(payload())
    assert loaded.correction is not None
    assert loaded.correction.review.optional_check_policy == "block"
    assert loaded.correction.review.optional_violation_policy == "block"


@pytest.mark.parametrize("field", ["optional_check_policy", "optional_violation_policy"])
def test_a_missing_optional_policy_is_refused_not_defaulted(field: str) -> None:
    data = payload()
    del review(data)[field]
    with pytest.raises(ValueError, match=field):
        RuntimeSettings.model_validate(data)


@pytest.mark.parametrize(
    ("check", "violation"),
    [("advisory", "block"), ("advisory", "advisory")],
)
def test_non_default_optional_policies_reach_the_settings(check: str, violation: str) -> None:
    data = payload()
    review(data)["optional_check_policy"] = check
    review(data)["optional_violation_policy"] = violation
    loaded = RuntimeSettings.model_validate(data)
    assert loaded.correction is not None
    assert loaded.correction.review.optional_check_policy == check
    assert loaded.correction.review.optional_violation_policy == violation


def test_config_refuses_an_advisory_violation_policy_under_a_blocking_check_policy() -> None:
    data = payload()
    review(data)["optional_violation_policy"] = "advisory"
    with pytest.raises(ValueError, match="optional_policy_inconsistent"):
        RuntimeSettings.model_validate(data)


@pytest.mark.parametrize("value", ["", "off", "Advisory", True, None])
def test_an_unknown_optional_policy_value_is_refused(value: object) -> None:
    for field in ("optional_check_policy", "optional_violation_policy"):
        data = payload()
        review(data)[field] = value
        with pytest.raises(ValueError):
            RuntimeSettings.model_validate(data)


def test_production_routes_pass_the_configured_policy_to_the_composer() -> None:
    from image_correction.correction_composition import optional_check_policy_from

    data = payload()
    review(data)["optional_check_policy"] = "advisory"
    loaded = RuntimeSettings.model_validate(data)
    assert optional_check_policy_from(loaded) == UNREAD_ADVISORY
    with pytest.raises(TypeError):
        optional_check_policy_from(object())
