"""Decision 153b: only affirmative complete structural evidence can authorize global pass."""

from __future__ import annotations

from enum import StrEnum

from pydantic import Field

from image_correction.contracts import RegistryId, Sha256Digest
from image_correction.verification_contracts import (
    PreservationStatus,
    StructuralComparison,
    VerificationModel,
)


class StructuralVerdict(StrEnum):
    UNCHANGED = "unchanged"
    CHANGED = "changed"
    UNVERIFIED = "unverified"


class StructuralDecision(VerificationModel):
    verdict: StructuralVerdict
    reason_code: RegistryId


class StructuralVerificationRecord(StructuralDecision):
    source_sha256: Sha256Digest
    candidate_sha256: Sha256Digest
    comparison: StructuralComparison | None = Field(default=None)


def evaluate_global_structure(evidence: object) -> StructuralDecision:
    """No missing/incomplete/malformed observation can establish unchanged structure."""
    if evidence is None:
        return StructuralDecision(
            verdict=StructuralVerdict.UNVERIFIED, reason_code="global_structure_evidence_missing"
        )
    if type(evidence) is not StructuralComparison:
        return StructuralDecision(
            verdict=StructuralVerdict.UNVERIFIED, reason_code="global_structure_evidence_invalid"
        )
    try:
        # Rebuild nested data too: model_copy/model_construct never grants a pass.
        checked = StructuralComparison.model_validate(
            evidence.model_dump(mode="python", warnings=False)
        )
    except (ValueError, TypeError):
        return StructuralDecision(
            verdict=StructuralVerdict.UNVERIFIED, reason_code="global_structure_evidence_invalid"
        )
    if not checked.source_inventory_complete or not checked.candidate_inventory_complete:
        return StructuralDecision(
            verdict=StructuralVerdict.UNVERIFIED,
            reason_code="global_structure_inventory_incomplete",
        )
    if not checked.objects:
        return StructuralDecision(
            verdict=StructuralVerdict.UNVERIFIED, reason_code="global_structure_inventory_empty"
        )
    if checked.protected_identity is PreservationStatus.PASSED and not any(
        item.source_count > 0 for item in checked.objects
    ):
        return StructuralDecision(
            verdict=StructuralVerdict.UNVERIFIED,
            reason_code="global_structure_protected_entities_missing",
        )
    if any(item.candidate_count < item.source_count for item in checked.objects):
        return StructuralDecision(
            verdict=StructuralVerdict.CHANGED, reason_code="global_structure_object_lost"
        )
    if any(item.candidate_count > item.source_count for item in checked.objects):
        return StructuralDecision(
            verdict=StructuralVerdict.CHANGED, reason_code="global_structure_object_added"
        )
    for name, status in (
        ("protected_identity", checked.protected_identity),
        ("layout", checked.layout),
    ):
        if status is PreservationStatus.FAILED:
            return StructuralDecision(
                verdict=StructuralVerdict.CHANGED, reason_code=f"global_structure_{name}_changed"
            )
        if status is not PreservationStatus.PASSED:
            return StructuralDecision(
                verdict=StructuralVerdict.UNVERIFIED,
                reason_code=f"global_structure_{name}_unverifiable",
            )
    return StructuralDecision(
        verdict=StructuralVerdict.UNCHANGED, reason_code="global_structure_unchanged"
    )


STRUCTURAL_SYSTEM_TEXT = (
    "For a global edit, provide structural_comparison comparing the actual SOURCE and "
    "CANDIDATE. Inventory every visible object in both images, including unrequested "
    "background objects. Each object row binds the same identity/category across the "
    "pair and gives its source_count and candidate_count; include missing objects with "
    "candidate_count zero and added objects with source_count zero. Do not merge "
    "different identities to hide additions or removals. Mark each inventory complete "
    "only if exhaustive and counts are established; occlusion, tiny detail, truncation "
    "or any doubt means incomplete, never assume zero. Compare identities of all "
    "structurally protected source entities and the scene layout, positions and spatial "
    "relations; use unverifiable if you cannot establish preservation. Requested "
    "lighting/weather/style changes do not permit losing or adding objects, identity "
    "replacement or layout change. Give separate image-grounded evidence for inventory, "
    "identity and layout. If no usable structural observation exists, return null. "
    "A well-formed response is not proof: judge the images and report uncertainty."
)
