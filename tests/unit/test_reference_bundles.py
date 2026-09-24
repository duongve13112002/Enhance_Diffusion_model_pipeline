"""Frozen bundle and least-privilege projection tests."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.reference_bundles import (
    BundleStatus,
    FrozenReferenceBundle,
    ReferenceBundleError,
    ReferenceBundleSettings,
    build_frozen_reference_bundle,
)
from image_correction.reference_retrieval import (
    RequirementRetrievalResult,
    RetrievedReference,
)
from image_correction.references import (
    ApplicabilityGate,
    BindingDecision,
    BindingStrength,
    GateName,
    GateState,
    ReferenceBindingCandidate,
    ReferenceRole,
    RightsAction,
    RightsDecision,
    RightsPolicy,
    TransferPolicy,
    evaluate_reference_binding,
)
from image_correction.requirement_ledger import build_structured_requirement_ledger

SHA = "b" * 64
NOW = datetime(2026, 9, 19, 8, 0, tzinfo=UTC)


def bundle_settings(**overrides: object) -> ReferenceBundleSettings:
    data: dict[str, object] = {
        "contract_version": "reference_bundle_v1",
        "max_entries": 5,
        "max_entries_per_requirement": 2,
        "cloud_projection_enabled": True,
        "require_cloud_retention_permission": True,
        "max_age_seconds": 3_600,
    }
    data.update(overrides)
    return ReferenceBundleSettings.model_validate(data)


def ledger(raw_content: str = "identity:blue insignia, attribute:gold border"):
    prompt = build_prompt_envelope(
        prompt_id="original",
        role=PromptRole.ORIGINAL,
        raw_content=raw_content,
        declared_format=PromptFormat.TAGS,
    )
    return build_structured_requirement_ledger(prompt, max_atomic_excerpt_units=4)


def retrieved(
    requirement_id: str,
    name: str,
    *,
    role: ReferenceRole = ReferenceRole.COMPONENT_EVIDENCE,
    strength: BindingStrength = BindingStrength.MUST_MATCH,
    gate_state: GateState = GateState.PASS,
    editor_right: RightsDecision = RightsDecision.GRANTED,
    cloud_right: RightsDecision = RightsDecision.DENIED,
    retention: bool | None = None,
    expires_at: datetime | None = None,
) -> RetrievedReference:
    policy = RightsPolicy(
        policy_id=f"rights-{name}",
        version_id=f"rights-version-{name}",
        permissions={
            RightsAction.USE_AS_EDITOR_INPUT: editor_right,
            RightsAction.SEND_TO_CLOUD: cloud_right,
        },
        cloud_retention_allowed=retention,
        expires_at=expires_at,
    )
    gates = tuple(
        ApplicabilityGate(
            name=gate,
            state=(gate_state if gate is GateName.JURISDICTION_MATCH else GateState.PASS),
        )
        for gate in GateName
    )
    candidate = ReferenceBindingCandidate(
        binding_id=f"binding-{name}",
        requirement_id=requirement_id,
        target_entity_id="target-1",
        reference_asset_id=f"asset-{name}",
        reference_version_id=f"version-{name}",
        reference_sha256=SHA,
        rights_policy_id=policy.policy_id,
        reference_role=role,
        binding_strength=strength,
        source_assertion_id=f"assertion-{name}",
        selector="page=2",
        applicability_gates=gates,
        required_rights_actions={RightsAction.USE_AS_EDITOR_INPUT},
        requested_transfers=(
            {"geometry"}
            if role not in {ReferenceRole.VERIFICATION_ONLY, ReferenceRole.CONTEXT_REFERENCE}
            else set()
        ),
        transfer_policy=TransferPolicy(allowed_properties={"geometry"}),
        retrieval_scores={"lexical": 0.8, "dense": 0.9, "fusion": 0.86},
    )
    binding = evaluate_reference_binding(candidate, policy, evaluated_at=NOW)
    return RetrievedReference(
        record_id=f"record-{name}",
        candidate=candidate,
        rights_policy=policy,
        binding=binding,
        lexical_score=0.8,
        dense_score=0.9,
        fusion_score=0.86,
    )


def result(requirement_id: str, *items: RetrievedReference) -> RequirementRetrievalResult:
    return RequirementRetrievalResult(
        snapshot_id="snapshot-1",
        requirement_id=requirement_id,
        query_text="query",
        candidates=items,
    )


def test_bundle_settings_support_non_default_limits_and_cloud_policy() -> None:
    config = bundle_settings(
        max_entries=9,
        max_entries_per_requirement=3,
        cloud_projection_enabled=False,
        require_cloud_retention_permission=False,
    )
    assert config.max_entries == 9
    assert config.max_entries_per_requirement == 3
    assert not config.cloud_projection_enabled
    assert not config.require_cloud_retention_permission
    assert config.max_age_seconds == 3_600
    with pytest.raises(ValidationError):
        bundle_settings(max_entries=0)
    with pytest.raises(ValidationError):
        bundle_settings(max_entries=1, max_entries_per_requirement=2)
    with pytest.raises(ValidationError):
        bundle_settings(contract_version="future")
    with pytest.raises(ValidationError):
        bundle_settings(max_age_seconds=0)


def test_rights_and_applicability_dominate_editor_and_cloud_projections() -> None:
    requirement_ledger = ledger("identity:blue insignia")
    first = requirement_ledger.requirements[0]
    accepted_cloud = retrieved(
        first.id,
        "cloud-ok",
        cloud_right=RightsDecision.GRANTED,
        retention=True,
    )
    no_cloud_right = retrieved(first.id, "cloud-denied")
    hard_conflict = retrieved(
        first.id,
        "conflict",
        gate_state=GateState.FAIL,
        cloud_right=RightsDecision.GRANTED,
        retention=True,
    )
    assert hard_conflict.binding.decision is BindingDecision.REJECTED

    bundle = build_frozen_reference_bundle(
        bundle_settings(max_entries_per_requirement=3),
        requirement_ledger,
        (result(first.id, hard_conflict, no_cloud_right, accepted_cloud),),
        evaluated_at=NOW,
    )

    assert bundle.status is BundleStatus.READY
    assert {item.reference_asset_id for item in bundle.editor_projection} == {
        "asset-cloud-denied",
        "asset-cloud-ok",
    }
    assert [item.reference_asset_id for item in bundle.cloud_editor_projection] == [
        "asset-cloud-ok"
    ]
    assert [item.reference_asset_id for item in bundle.cloud_verifier_projection] == [
        "asset-cloud-ok"
    ]
    assert "asset-conflict" not in {item.reference_asset_id for item in bundle.selected_entries}
    assert any(
        binding.decision is BindingDecision.REJECTED for binding in bundle.evaluated_bindings
    )


def test_verification_only_asset_never_enters_editor_projection() -> None:
    requirement_ledger = ledger("identity:blue insignia")
    first = requirement_ledger.requirements[0]
    verification = retrieved(
        first.id,
        "verify",
        role=ReferenceRole.VERIFICATION_ONLY,
        strength=BindingStrength.VERIFY_ONLY,
        cloud_right=RightsDecision.GRANTED,
        retention=True,
    )
    bundle = build_frozen_reference_bundle(
        bundle_settings(),
        requirement_ledger,
        (result(first.id, verification),),
        evaluated_at=NOW,
    )

    assert bundle.editor_projection == ()
    assert bundle.cloud_editor_projection == ()
    assert bundle.verifier_projection[0].reference_role is ReferenceRole.VERIFICATION_ONLY
    assert bundle.cloud_verifier_projection[0].reference_role is ReferenceRole.VERIFICATION_ONLY


def test_bundle_limit_is_fair_and_never_hides_missing_coverage() -> None:
    requirement_ledger = ledger()
    first, second = requirement_ledger.requirements
    first_item = retrieved(first.id, "first")
    second_item = retrieved(second.id, "second")
    bundle = build_frozen_reference_bundle(
        bundle_settings(max_entries=1, max_entries_per_requirement=1),
        requirement_ledger,
        (result(first.id, first_item), result(second.id, second_item)),
        evaluated_at=NOW,
    )

    assert bundle.status is BundleStatus.NEEDS_REVIEW
    assert bundle.unresolved_requirement_ids == (second.id,)
    assert len(bundle.selected_entries) == 1


def test_bundle_is_deterministic_and_deeply_immutable() -> None:
    requirement_ledger = ledger("identity:blue insignia")
    first = requirement_ledger.requirements[0]
    item = retrieved(first.id, "stable")
    one = build_frozen_reference_bundle(
        bundle_settings(),
        requirement_ledger,
        (result(first.id, item),),
        evaluated_at=NOW,
    )
    two = build_frozen_reference_bundle(
        bundle_settings(),
        requirement_ledger,
        (result(first.id, item),),
        evaluated_at=NOW,
    )

    assert one.bundle_sha256 == two.bundle_sha256
    assert one.bundle_id == two.bundle_id
    with pytest.raises(ValidationError):
        one.bundle_id = "changed"  # type: ignore[misc]


def test_bundle_deserialization_rejects_tampered_identity_and_projections() -> None:
    requirement_ledger = ledger("identity:blue insignia")
    first = requirement_ledger.requirements[0]
    bundle = build_frozen_reference_bundle(
        bundle_settings(),
        requirement_ledger,
        (result(first.id, retrieved(first.id, "stable")),),
        evaluated_at=NOW,
    )
    changed_identity = bundle.model_dump(mode="python")
    changed_identity["bundle_id"] = "bundle-forged"
    with pytest.raises(ValidationError, match="identifier"):
        FrozenReferenceBundle.model_validate(changed_identity)

    changed_projection = bundle.model_dump(mode="python")
    changed_projection["editor_projection"] = ()
    with pytest.raises(ValidationError, match="digest"):
        FrozenReferenceBundle.model_validate(changed_projection)


def test_missing_ledger_requirement_remains_unresolved() -> None:
    requirement_ledger = ledger()
    first, second = requirement_ledger.requirements

    bundle = build_frozen_reference_bundle(
        bundle_settings(),
        requirement_ledger,
        (result(first.id, retrieved(first.id, "first")),),
        evaluated_at=NOW,
    )

    assert bundle.status is BundleStatus.NEEDS_REVIEW
    assert bundle.unresolved_requirement_ids == (second.id,)


def test_bundle_rejects_retrieved_candidate_for_another_requirement() -> None:
    requirement_ledger = ledger()
    first, second = requirement_ledger.requirements
    item = retrieved(first.id, "mismatch")
    mismatched = item.model_copy(
        update={
            "candidate": item.candidate.model_copy(update={"requirement_id": second.id}),
        }
    )

    with pytest.raises(ReferenceBundleError, match="another requirement"):
        build_frozen_reference_bundle(
            bundle_settings(),
            requirement_ledger,
            (result(first.id, mismatched),),
            evaluated_at=NOW,
        )


def test_bundle_integrity_rejects_selected_entry_without_accepted_binding() -> None:
    requirement_ledger = ledger("identity:blue insignia")
    first = requirement_ledger.requirements[0]
    bundle = build_frozen_reference_bundle(
        bundle_settings(),
        requirement_ledger,
        (result(first.id, retrieved(first.id, "stable")),),
        evaluated_at=NOW,
    )
    forged = bundle.model_copy(update={"evaluated_bindings": ()})
    forged = forged.model_copy(
        update={
            "bundle_sha256": forged.canonical_sha256,
            "bundle_id": forged.canonical_bundle_id,
        }
    )

    with pytest.raises(ValidationError, match="accepted evaluated bindings"):
        FrozenReferenceBundle.model_validate(forged.model_dump(mode="python"))


def test_expired_rights_are_not_selected_and_policy_expiry_bounds_bundle() -> None:
    requirement_ledger = ledger("identity:blue insignia")
    first = requirement_ledger.requirements[0]
    expired = retrieved(first.id, "expired", expires_at=NOW)
    expired_bundle = build_frozen_reference_bundle(
        bundle_settings(),
        requirement_ledger,
        (result(first.id, expired),),
        evaluated_at=NOW,
    )
    assert expired_bundle.status is BundleStatus.NEEDS_REVIEW
    assert expired_bundle.selected_entries == ()

    expiry = NOW + timedelta(days=1)
    current = retrieved(first.id, "current", expires_at=expiry)
    current_bundle = build_frozen_reference_bundle(
        bundle_settings(max_age_seconds=172_800),
        requirement_ledger,
        (result(first.id, current),),
        evaluated_at=NOW,
    )
    assert current_bundle.expires_at == expiry


def test_recomputed_cloud_projection_cannot_include_cloud_denied_entry() -> None:
    requirement_ledger = ledger("identity:blue insignia")
    first = requirement_ledger.requirements[0]
    bundle = build_frozen_reference_bundle(
        bundle_settings(),
        requirement_ledger,
        (result(first.id, retrieved(first.id, "local-only")),),
        evaluated_at=NOW,
    )
    entry = bundle.selected_entries[0]
    forged = bundle.model_copy(update={"cloud_verifier_projection": (entry,)})
    forged = forged.model_copy(
        update={
            "bundle_sha256": forged.canonical_sha256,
            "bundle_id": forged.canonical_bundle_id,
        }
    )

    with pytest.raises(ValidationError, match="without cloud rights"):
        FrozenReferenceBundle.model_validate(forged.model_dump(mode="python"))
