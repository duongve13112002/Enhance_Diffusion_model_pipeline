"""CPU-only A3 ADD authority from real F4 publication and test-owned attestation."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any

from image_correction.config import (
    RuntimeSettings,
    load_runtime_settings,
    resolve_runtime_settings,
)
from image_correction.correction_jobs import CorrectionArtifactKind, PlacementDecisionRecord
from image_correction.correction_runtime import correction_request_sha256
from image_correction.reviewed_authorizations import runtime_config_sha256
from image_correction.reviewed_placement import (
    ATTESTATION_RECORD_SCHEMA,
    PLACEMENT_ATTESTATION_MEDIA_TYPE,
    PlacementAttestationRecord,
    _configured_sam_provenance,
    attested_decision_id,
    encode_attestation_record,
    parse_source_attestation,
    proposal_sha256,
)
from tests.support.generation_polarity import with_edit_judge, with_test_authority
from tests.support.model_text import enable_fixture_reader
from tests.support.vlm_backend_profiles import bind_used_roles
from tests.unit.reviewed_placement_fixtures import (
    persist_placement_fixture,
    placement_fixture,
    valid_attestation,
)


def addition_profile_data(proposal: Any, root: Path) -> dict[str, Any]:
    """The A3 profile dict (``auto`` references, ``ledger`` judgement) before any stand-in."""
    from tests.unit.test_auto_reference_stage import _references

    data = load_runtime_settings("configs/dev.yaml", root).settings.model_dump(mode="python")
    data["placement_planning"] = proposal.placement_settings.model_dump()
    data["placement_semantic_guard"] = proposal.semantic_guard.model_dump()
    data["vision"]["model_alias"] = proposal.planner_model_id
    data["correction"]["references"] = _references().model_dump(mode="python")
    data["correction"]["service"]["max_image_pixels"] = 65_536
    data["editor"]["services"]["route-local"] = data["editor"]["services"]["sdxl-images-edit"]
    data["editor"]["openai_images_routes"]["route-local"] = data["editor"]["openai_images_routes"][
        "sdxl-images-edit"
    ]
    data["correction"]["candidate_policy"]["ordered_service_ids"] = ["route-local"]
    for field in ("technical_verification", "preservation"):
        data["correction"][field]["route-local"] = data["correction"][field]["sdxl-images-edit"]
    # Decision 301d: every verified route has its own edit-batching maximum.
    batching = data["correction"]["edit_batching"]["max_edits_per_request_by_route"]
    batching["route-local"] = batching["sdxl-images-edit"]
    return data


@lru_cache(maxsize=1)
def addition_fixture():
    """One deterministic plan/config identity; stores and decisions remain per test."""
    root = Path(__file__).resolve().parents[2]
    value = placement_fixture("A3")
    proposal = value.proposal
    data = addition_profile_data(proposal, root)
    # Test-only LMF-1 authority stand-in: ``auto`` references must be able to admit (e1). Under
    # ``ledger`` no authority may reach the edit path (decision 706), so the edit references use
    # the labelled ``vlm`` judge stand-in; ``test_the_ledger_addition_profile_is_refused`` pins
    # the refusal of the ``ledger`` shape.
    admitted = bind_used_roles(with_test_authority(with_edit_judge(enable_fixture_reader(data))))
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(admitted), root)
    service = resolved.settings.correction.service
    child = proposal.child_request.model_copy(update={"request_id": "job-1"})
    proposal = proposal.model_copy(
        update={
            "parent_actor_id": "reviewer",
            "child_request": child,
            "child_request_sha256": correction_request_sha256(
                child, source_bytes=value.source_bytes, reference_bundle=None
            ),
            "config_sha256": runtime_config_sha256(resolved),
            "service_id": "route-local",
            "capability_id": "capability-1",
            "planner_provider_id": "qwen-requirement-planner",
            "expected_sam_provenance": _configured_sam_provenance(resolved.settings.segmentation),
            "max_image_bytes": service.max_image_bytes,
            "max_metadata_bytes": service.max_metadata_bytes,
            "max_image_pixels": service.max_image_pixels,
        }
    )
    return replace(value, proposal=proposal), resolved


def attested_addition_store(root: Path):
    """Use public store APIs; the real registry revalidates every bound artifact."""
    value, resolved = addition_fixture()
    value = replace(
        value,
        proposal=value.proposal.model_copy(
            update={"deadline_at": datetime.now(UTC) + timedelta(minutes=5)}
        ),
    )
    store, value = persist_placement_fixture(root, value)
    proposal = value.proposal
    identity = proposal_sha256(proposal)
    now = datetime.now(UTC)
    record = PlacementAttestationRecord(
        schema_version=ATTESTATION_RECORD_SCHEMA,
        reviewer_id="reviewer",
        attested_at=now,
        attestation=parse_source_attestation(valid_attestation(proposal)),
    )
    artifact, _ = store.add_artifact(
        proposal.parent_job_id,
        CorrectionArtifactKind.PLACEMENT_ATTESTATION,
        PLACEMENT_ATTESTATION_MEDIA_TYPE,
        encode_attestation_record(record),
    )
    publication = store.get_placement_publication(proposal.proposal_id)
    assert publication is not None
    store.record_placement_decision(
        PlacementDecisionRecord(
            proposal.proposal_id,
            identity,
            attested_decision_id(identity, artifact.sha256),
            "reviewer",
            "accept",
            now,
        ),
        expected_parent_etag=publication.parent_etag,
        evaluated_at=now,
    )
    child, _ = store.claim_reviewed_placement_fork(
        proposal.proposal_id,
        proposal_sha256=identity,
        config_sha256=proposal.config_sha256,
        child_idempotency_key="submit",
        evaluated_at=now,
    )
    assert child.job_id == "job-1"
    return store, resolved
