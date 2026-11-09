"""R-261: explicit model evidence survives transport and authorization binding (CPU doubles)."""

from __future__ import annotations

import hashlib
from dataclasses import replace
from types import SimpleNamespace

import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_correction_runtime import request as correction_request
from test_support_assembly import _capabilities, _png, _request

from image_correction.audit_plan import RequirementKind
from image_correction.count_removal import CountBinding
from image_correction.editor_contracts import ReferenceSupport
from image_correction.generation_acceptance import build_generation_verification_request
from image_correction.language_fields import CountReading
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.reference_bundles import FrozenReferenceEntry
from image_correction.reference_pipeline import BoundReferenceContext
from image_correction.references import (
    BindingDecision,
    BindingStrength,
    ReferenceBinding,
    ReferenceRole,
    StoreTransferProof,
)
from image_correction.requirement_ledger import (
    ExtractionMethod,
    RequirementPlannerPayload,
    ledger_from_planner_payload,
)
from image_correction.reviewed_authorizations import (
    ReviewedAuthorizationError,
    _validate_destination_references,
)
from image_correction.support_assembly import ReferenceImageEvidence
from image_correction.visual_composition import _count_fields
from tests.support.field_readings import fielded_ledger
from tests.unit.generation_acceptance_doubles import (
    SATISFIED,
    generation_candidate,
    observation_reply,
)


@pytest.mark.parametrize("noun", [None, "apples"])
def test_count_transport_preserves_the_explicit_model_noun(noun: str | None) -> None:
    text = "two apples"
    reading = CountReading("total", 2, None, "single", False, noun)
    binding = CountBinding(("execution label",), False, fields=True, reading=reading)
    result = _count_fields({"q1": binding}, {"q1": text}, "q1", text)
    assert result["count_reading"].noun_quote == noun


@given(total=st.integers(min_value=1, max_value=8))
def test_generation_keeps_both_model_declared_participants(total: int) -> None:
    prompt = "cups and plates"
    envelope = build_prompt_envelope(
        prompt_id="round2-prompt",
        role=PromptRole.ORIGINAL,
        raw_content=prompt,
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )
    payload = RequirementPlannerPayload.model_validate(
        {
            "contract_version": "3",
            "coverage_complete": True,
            "requirements": [
                {"segment": 0, "kind": "entity", "excerpt": "cups", "atomic": True},
                {"segment": 0, "kind": "entity", "excerpt": "plates", "atomic": True},
                {
                    "segment": 0,
                    "kind": "count",
                    "excerpt": prompt,
                    "atomic": True,
                    "depends_on": [0, 1],
                },
            ],
        }
    )
    ledger = ledger_from_planner_payload(
        original=envelope,
        enhanced=None,
        payload=payload,
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="round2-labelled-planner",
        attempts=(),
        edit_instruction=False,
        order_verdicts=None,
    )
    count = next(item for item in ledger.requirements if item.kind is RequirementKind.COUNT)
    ledger = fielded_ledger(
        ledger,
        ("en",),
        readings={count.id: CountReading("total", total, None, "single", False, "cups")},
        max_quote_characters=64,
    )
    request = build_generation_verification_request(
        job_id="round2-job",
        candidate=generation_candidate(),
        ledger=ledger,
        original_prompt=prompt,
        references=(),
        planner_provider_id="local",
        planner_model_id="round2-labelled-planner",
    )
    row = next(item for item in request.requirements if item.kind is RequirementKind.COUNT)
    assert row.count_entities == ("cups", "plates")


def _proof_destination():
    """Identity-only fixture: no transfer text, reader response, stamp or authority is minted."""
    support = _request(
        reference=True, capabilities=_capabilities(references=ReferenceSupport.MULTIPLE)
    )
    data = _png((80, 90, 100))
    proof = StoreTransferProof(record_id="round2-record", payload_sha256="a" * 64, batches=())
    binding = ReferenceBinding(
        binding_id="round2-binding",
        requirement_id="q1",
        reference_asset_id="ref1",
        reference_version_id="round2-version",
        reference_sha256=hashlib.sha256(data).hexdigest(),
        reference_role=ReferenceRole.IDENTITY_REFERENCE,
        binding_strength=BindingStrength.SHOULD_GUIDE,
        decision=BindingDecision.ACCEPTED,
        reason_codes=("accepted",),
        matched_facts=(),
        conflicting_facts=(),
        unknown_facts=(),
        allowed_transfers=frozenset(),
        prohibited_transfers=frozenset(),
        retrieval_scores={},
        store_transfer_proof=proof,
    )
    entry = FrozenReferenceEntry(
        requirement_id=binding.requirement_id,
        binding_id=binding.binding_id,
        reference_asset_id=binding.reference_asset_id,
        reference_version_id=binding.reference_version_id,
        reference_sha256=binding.reference_sha256,
        reference_role=binding.reference_role,
        binding_strength=binding.binding_strength,
        allowed_transfers=binding.allowed_transfers,
        source_assertion_id=None,
        selector=None,
        rights_policy_id="round2-policy",
        rights_policy_version_id="round2-policy-version",
        rights_expires_at=None,
        granted_rights_actions=frozenset(),
        cloud_retention_allowed=False,
    )
    support = replace(
        support,
        evidence=replace(
            support.evidence,
            reference_bindings=(binding,),
            reference_images={"ref1": ReferenceImageEvidence("ref1", "round2-image", data)},
        ),
    )
    destination = BoundReferenceContext(
        correction_request=correction_request(support.source_bytes),
        bundle_id="round2-bundle",
        bundle_sha256="b" * 64,
        snapshot_id="round2-snapshot",
        editor_references=(entry,),
        verifier_references=(entry,),
        automatic_retrieval_used=False,
        destination_bindings=(binding,),
        expires_at=None,
        transfer_reader_policy=None,
    )
    return support, destination


@given(value=st.binary(min_size=32, max_size=32))
def test_a_different_proof_payload_cannot_replace_the_destination(value: bytes) -> None:
    support, destination = _proof_destination()
    _validate_destination_references(support, destination)
    binding = support.evidence.reference_bindings[0]
    original = binding.store_transfer_proof
    assert original is not None
    changed_hash = value.hex()
    if changed_hash == original.payload_sha256:
        changed_hash = "b" * 64
    changed = binding.model_copy(
        update={
            "store_transfer_proof": original.model_copy(update={"payload_sha256": changed_hash})
        }
    )
    tampered = replace(support, evidence=replace(support.evidence, reference_bindings=(changed,)))
    with pytest.raises(ReviewedAuthorizationError, match="authorization reference"):
        _validate_destination_references(tampered, destination)


def test_missing_proof_cannot_replace_the_destination() -> None:
    support, destination = _proof_destination()
    _validate_destination_references(support, destination)
    changed = support.evidence.reference_bindings[0].model_copy(
        update={"store_transfer_proof": None}
    )
    tampered = replace(support, evidence=replace(support.evidence, reference_bindings=(changed,)))
    with pytest.raises(ReviewedAuthorizationError, match="authorization reference"):
        _validate_destination_references(tampered, destination)


def _response_call(*, counted: bool):
    properties = {"requirement": {"const": "two apples"}, "answer": {"enum": [SATISFIED]}}
    if counted:
        properties["counted"] = {}
    return SimpleNamespace(response_schema={"properties": {"r0": {"properties": properties}}})


def test_generation_double_refuses_a_missing_declared_count_response() -> None:
    with pytest.raises(ValueError):
        observation_reply(_response_call(counted=True))


def test_generation_double_refuses_prose_answer_keys() -> None:
    with pytest.raises(ValueError):
        observation_reply(_response_call(counted=False), {"two apples": SATISFIED})


@pytest.mark.parametrize("query", ["A quiet street", "a quiet street"])
def test_generation_binds_the_existing_knowledge_wire_codec(query: str) -> None:
    from image_correction.generation_references import GenerationReferenceError
    from tests.unit.generation_retrieval_doubles import built_bundle, keywords_for, material_for

    original = keywords_for([("req-1", query, [])])
    accepted = material_for(built_bundle([("req-1", "a quiet street", [])]), original)
    assert accepted.keywords[0].query == query
    with pytest.raises(GenerationReferenceError, match="keyword text"):
        material_for(built_bundle([("req-1", "a noisy street", [])]), original)
