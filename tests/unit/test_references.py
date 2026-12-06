"""CPU-only tests for reference applicability, rights, and transfer rules."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from image_correction.references import (
    ApplicabilityGate,
    AssertionStatus,
    BindingDecision,
    BindingStrength,
    EdgeType,
    GateName,
    GateState,
    ReferenceAssertion,
    ReferenceBindingCandidate,
    ReferenceEdge,
    ReferenceRole,
    RightsAction,
    RightsDecision,
    RightsPolicy,
    TransferPolicy,
    evaluate_reference_binding,
)

SHA = "b" * 64


def all_pass_gates() -> tuple[ApplicabilityGate, ...]:
    return tuple(ApplicabilityGate(name=name, state=GateState.PASS) for name in GateName)


def candidate(**overrides: object) -> ReferenceBindingCandidate:
    data: dict[str, object] = {
        "binding_id": "binding-1",
        "requirement_id": "requirement-1",
        "target_entity_id": "entity-1",
        "reference_asset_id": "asset-1",
        "reference_version_id": "asset-version-1",
        "reference_sha256": SHA,
        "rights_policy_id": "rights-1",
        "reference_role": ReferenceRole.COMPONENT_EVIDENCE,
        "binding_strength": BindingStrength.MUST_MATCH,
        "applicability_gates": all_pass_gates(),
        "required_rights_actions": {RightsAction.USE_AS_EDITOR_INPUT},
        "requested_transfers": {"geometry"},
        "transfer_policy": TransferPolicy(allowed_properties={"geometry"}),
        "retrieval_scores": {"semantic": 0.01},
    }
    data.update(overrides)
    return ReferenceBindingCandidate.model_validate(data)


def rights(**permissions: RightsDecision) -> RightsPolicy:
    return RightsPolicy(
        policy_id="rights-1",
        version_id="rights-version-1",
        permissions=permissions,
    )


def replace_gate(
    gates: tuple[ApplicabilityGate, ...],
    name: GateName,
    state: GateState,
) -> tuple[ApplicabilityGate, ...]:
    return tuple(
        ApplicabilityGate(name=gate.name, state=state if gate.name is name else gate.state)
        for gate in gates
    )


def test_typed_edges_reject_self_relationships() -> None:
    with pytest.raises(ValidationError):
        ReferenceEdge(
            edge_id="edge-1",
            source_id="concept-1",
            relationship=EdgeType.PART_OF,
            target_id="concept-1",
            version_id="edge-version-1",
            sha256=SHA,
        )


def test_assertions_keep_typed_provenance_and_json_qualifiers() -> None:
    assertion = ReferenceAssertion(
        assertion_id="assertion-1",
        subject_id="uniform-1",
        predicate="requires_component",
        object_or_value={"component_id": "insignia-1"},
        qualifiers={"rank": "major", "season": "winter"},
        source_document_id="document-1",
        selector="page=3#paragraph=2",
        publisher_id="publisher-1",
        authority_tier="official",
        extraction_activity_id="extraction-1",
        asserted_by="curator-1",
        status=AssertionStatus.OFFICIAL,
        version_id="assertion-version-1",
        sha256=SHA,
    )

    assert assertion.qualifiers["rank"] == "major"
    assert assertion.status is AssertionStatus.OFFICIAL


def test_all_facts_and_explicit_rights_accept_even_with_low_similarity() -> None:
    result = evaluate_reference_binding(
        candidate(retrieval_scores={"semantic": 0.0}),
        rights(use_as_editor_input=RightsDecision.GRANTED),
    )

    assert result.decision is BindingDecision.ACCEPTED
    assert result.reason_codes == ("all_mandatory_gates_passed",)


@pytest.mark.parametrize("field", ["territories", "privacy_or_biometric_restrictions"])
def test_unsupported_rights_restrictions_are_refused_at_policy_load(field: str) -> None:
    policy = rights(
        use_as_editor_input=RightsDecision.GRANTED, send_to_cloud=RightsDecision.GRANTED
    )
    assert evaluate_reference_binding(candidate(), policy).decision is BindingDecision.ACCEPTED
    payload = policy.model_dump(mode="json")
    payload[field] = ["curator restriction"]
    with pytest.raises(ValidationError, match=field):
        RightsPolicy.model_validate(payload)


def test_high_similarity_cannot_override_a_hard_applicability_conflict() -> None:
    gates = replace_gate(all_pass_gates(), GateName.JURISDICTION_MATCH, GateState.FAIL)
    result = evaluate_reference_binding(
        candidate(applicability_gates=gates, retrieval_scores={"semantic": 1.0}),
        rights(use_as_editor_input=RightsDecision.GRANTED),
    )

    assert result.decision is BindingDecision.REJECTED
    assert "gate_failed:jurisdiction_match" in result.reason_codes


def test_unknown_mandatory_fact_and_missing_gate_require_review() -> None:
    unknown_gates = replace_gate(all_pass_gates(), GateName.VERSION_TIME_MATCH, GateState.UNKNOWN)
    unknown_result = evaluate_reference_binding(
        candidate(applicability_gates=unknown_gates),
        rights(use_as_editor_input=RightsDecision.GRANTED),
    )
    missing_result = evaluate_reference_binding(
        candidate(applicability_gates=all_pass_gates()[:-1]),
        rights(use_as_editor_input=RightsDecision.GRANTED),
    )

    assert unknown_result.decision is BindingDecision.NEEDS_REVIEW
    assert "gate_unknown:version_time_match" in unknown_result.reason_codes
    assert missing_result.decision is BindingDecision.NEEDS_REVIEW
    assert "gate_missing:no_negated_constraint_conflict" in missing_result.reason_codes


def test_hard_conflict_rejects_even_when_another_fact_is_unknown() -> None:
    result = evaluate_reference_binding(
        candidate(conflicting_facts=("wrong rank",), unknown_facts=("season",)),
        rights(use_as_editor_input=RightsDecision.GRANTED),
    )

    assert result.decision is BindingDecision.REJECTED
    assert "conflicting_mandatory_fact" in result.reason_codes
    assert "unknown_mandatory_fact" in result.reason_codes


def test_transfer_policy_is_default_deny_and_blocks_standard_prohibited_groups() -> None:
    policy = TransferPolicy(allowed_properties={"geometry"})
    assert policy.allows("geometry") is True
    assert policy.allows("lighting") is False
    assert policy.allows("unlisted_detail") is False

    with pytest.raises(ValidationError):
        TransferPolicy(allowed_properties={"pose"})
    with pytest.raises(ValidationError):
        TransferPolicy(
            allowed_properties={"pose"},
            prohibited_properties=frozenset(),
        )

    result = evaluate_reference_binding(
        candidate(requested_transfers={"geometry", "lighting"}),
        rights(use_as_editor_input=RightsDecision.GRANTED),
    )
    assert result.decision is BindingDecision.REJECTED
    assert "transfer_denied:lighting" in result.reason_codes


def test_missing_cloud_right_is_rejected_and_explicit_ambiguity_requires_review() -> None:
    cloud_candidate = candidate(
        required_rights_actions={
            RightsAction.SEND_TO_CLOUD,
            RightsAction.USE_AS_EDITOR_INPUT,
        }
    )
    missing = evaluate_reference_binding(cloud_candidate, rights())
    ambiguous = evaluate_reference_binding(
        cloud_candidate,
        rights(
            send_to_cloud=RightsDecision.UNKNOWN,
            use_as_editor_input=RightsDecision.GRANTED,
        ),
    )

    assert missing.decision is BindingDecision.REJECTED
    assert "right_denied:send_to_cloud" in missing.reason_codes
    assert ambiguous.decision is BindingDecision.NEEDS_REVIEW
    assert "right_unknown:send_to_cloud" in ambiguous.reason_codes


def test_cloud_retention_and_expired_rights_are_hard_gates() -> None:
    cloud_candidate = candidate(
        rights_policy_id="rights-cloud",
        required_rights_actions={
            RightsAction.SEND_TO_CLOUD,
            RightsAction.USE_AS_EDITOR_INPUT,
        },
    )
    denied_retention = evaluate_reference_binding(
        cloud_candidate,
        RightsPolicy(
            policy_id="rights-cloud",
            version_id="rights-cloud-v1",
            permissions={
                RightsAction.SEND_TO_CLOUD: RightsDecision.GRANTED,
                RightsAction.USE_AS_EDITOR_INPUT: RightsDecision.GRANTED,
            },
            cloud_retention_allowed=False,
        ),
    )
    now = datetime(2026, 9, 11, tzinfo=UTC)
    expired = evaluate_reference_binding(
        candidate(rights_policy_id="rights-expired"),
        RightsPolicy(
            policy_id="rights-expired",
            version_id="rights-expired-v1",
            permissions={RightsAction.USE_AS_EDITOR_INPUT: RightsDecision.GRANTED},
            expires_at=now - timedelta(seconds=1),
        ),
        evaluated_at=now,
    )

    assert denied_retention.decision is BindingDecision.REJECTED
    assert "cloud_retention_denied" in denied_retention.reason_codes
    assert expired.decision is BindingDecision.REJECTED
    assert "rights_policy_expired" in expired.reason_codes


def test_reference_role_has_bounded_binding_authority() -> None:
    result = evaluate_reference_binding(
        candidate(
            reference_role=ReferenceRole.CONTEXT_REFERENCE,
            binding_strength=BindingStrength.MUST_MATCH,
        ),
        rights(use_as_editor_input=RightsDecision.GRANTED),
    )

    assert result.decision is BindingDecision.REJECTED
    assert "role_strength_conflict" in result.reason_codes


def test_duplicate_gate_names_are_rejected() -> None:
    duplicated = (
        *all_pass_gates(),
        ApplicabilityGate(name=GateName.APPROVED_SOURCE, state=GateState.PASS),
    )
    with pytest.raises(ValidationError):
        candidate(applicability_gates=duplicated)


def test_rights_policy_is_bound_and_transfers_are_least_privilege() -> None:
    accepted = evaluate_reference_binding(
        candidate(
            requested_transfers={"geometry"},
            transfer_policy=TransferPolicy(allowed_properties={"geometry", "insignia"}),
        ),
        rights(use_as_editor_input=RightsDecision.GRANTED),
    )
    mismatch = evaluate_reference_binding(
        candidate(),
        RightsPolicy(
            policy_id="another-policy",
            version_id="rights-version-2",
            permissions={RightsAction.USE_AS_EDITOR_INPUT: RightsDecision.GRANTED},
        ),
    )

    assert accepted.allowed_transfers == frozenset({"geometry"})
    assert mismatch.decision is BindingDecision.REJECTED
    assert mismatch.allowed_transfers == frozenset()
    assert "rights_policy_mismatch" in mismatch.reason_codes


def test_transfer_request_requires_explicit_editor_right() -> None:
    with pytest.raises(ValidationError, match="use_as_editor_input"):
        candidate(required_rights_actions={RightsAction.STORE})
    with pytest.raises(ValidationError):
        candidate(required_rights_actions=frozenset())


def test_reference_records_are_deeply_immutable_and_strict() -> None:
    assertion = ReferenceAssertion(
        assertion_id="assertion-immutable",
        subject_id="uniform-1",
        predicate="requires_component",
        object_or_value={"items": [{"id": "insignia-1"}]},
        qualifiers={"context": {"season": "winter"}},
        source_document_id="document-1",
        selector="page=1",
        publisher_id="publisher-1",
        authority_tier="official",
        extraction_activity_id="extraction-1",
        asserted_by="curator-1",
        status=AssertionStatus.OFFICIAL,
        version_id="assertion-version-1",
        sha256=SHA,
    )
    policy = rights(use_as_editor_input=RightsDecision.GRANTED)
    binding_candidate = candidate()

    with pytest.raises(TypeError):
        assertion.qualifiers["new"] = "value"  # type: ignore[index]
    with pytest.raises(TypeError):
        assertion.object_or_value["new"] = "value"  # type: ignore[index]
    with pytest.raises(TypeError):
        policy.permissions[RightsAction.STORE] = RightsDecision.GRANTED  # type: ignore[index]
    with pytest.raises(TypeError):
        binding_candidate.retrieval_scores["semantic"] = 1.0  # type: ignore[index]
    with pytest.raises(ValidationError):
        ApplicabilityGate(name=GateName.RIGHTS_OK, state=GateState.PASS, mandatory="false")
