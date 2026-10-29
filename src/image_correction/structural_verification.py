"""Decision 153b: only affirmative complete structural evidence can authorize global pass.

R-028 (decision 512): when the caller supplies pixel evidence, the VLM inventory AND the two
pixel metrics (edge agreement, largest changed component) must all hold.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import Field, StrictBool

from image_correction.contracts import RegistryId, Sha256Digest
from image_correction.global_structure_metrics import (
    GLOBAL_STRUCTURE_IMPLEMENTATION_VERSION,
    GlobalStructureParameters,
    GlobalStructureReport,
    GlobalStructureState,
    parameters_digest,
)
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
    # The pixel report behind the decision; absent when the caller supplied no pixel evidence
    # (the key is then left out of dumps, so older records stay valid).
    pixel: GlobalStructureReport | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # What the pixel part alone found. It is evidence in every mode; it enters ``verdict`` only
    # when the pixel input decides (``structure_verified``), so the unverified-only mode records a
    # changed pixel verdict without changing any outcome.
    pixel_verdict: StructuralVerdict | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    pixel_reason_code: RegistryId | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class StructuralVerificationRecord(StructuralDecision):
    source_sha256: Sha256Digest
    candidate_sha256: Sha256Digest
    comparison: StructuralComparison | None = Field(default=None)


class GlobalStructurePixelInput(VerificationModel):
    """The configured pixel thresholds and the report measured for one source/candidate pair.

    The thresholds come from the deployment's ``correction.global_structure`` block, never from
    the report: a record cannot carry its own pass bounds. ``decides`` says whether the pixel
    verdict takes part in the structural verdict (the deployment selected ``structure_verified``)
    or is only recorded; it has no default so every caller states the mode.
    """

    parameters: GlobalStructureParameters
    report: GlobalStructureReport | None
    decides: StrictBool


_SEVERITY = {
    StructuralVerdict.UNCHANGED: 0,
    StructuralVerdict.UNVERIFIED: 1,
    StructuralVerdict.CHANGED: 2,
}


def evaluate_global_structure(
    evidence: object,
    pixels: object = None,
    *,
    source_sha256: str | None = None,
    candidate_sha256: str | None = None,
) -> StructuralDecision:
    """No missing/incomplete/malformed observation can establish unchanged structure.

    Without ``pixels`` only the VLM inventory is judged (the decision carries no pixel report,
    so no automatic pass can rest on it). With ``pixels`` that decide, the weaker verdict of the
    two parts wins: changed beats unverified beats unchanged. With ``pixels`` that only record
    (``decides`` false), the verdict is the inventory's alone and the pixel verdict is kept as
    evidence. An unreadable pixel input always decides (fail closed).
    ``source_sha256`` and ``candidate_sha256`` are the hashes of the verified pair the pixel
    report must be bound to.
    """
    inventory = _evaluate_inventory(evidence)
    if pixels is None:
        return inventory
    measured, decides = _evaluate_pixels(pixels, source_sha256, candidate_sha256)
    chosen = (
        max((inventory, measured), key=lambda item: _SEVERITY[item.verdict])
        if decides
        else inventory
    )
    return StructuralDecision(
        verdict=chosen.verdict,
        reason_code=chosen.reason_code,
        pixel=measured.pixel,
        pixel_verdict=measured.verdict,
        pixel_reason_code=measured.reason_code,
    )


def _evaluate_pixels(
    pixels: object, source_sha256: str | None, candidate_sha256: str | None
) -> tuple[StructuralDecision, bool]:
    """The pixel part's own decision and whether it takes part in the verdict."""

    invalid = _pixel_decision(
        StructuralVerdict.UNVERIFIED, "global_structure_pixel_evidence_invalid"
    )
    if type(pixels) is not GlobalStructurePixelInput:
        return invalid, True
    try:
        # Rebuild nested data too: model_copy/model_construct never grants a pass.
        checked = GlobalStructurePixelInput.model_validate(
            pixels.model_dump(mode="python", warnings=False)
        )
    except (ValueError, TypeError):
        return invalid, True
    return _measured_decision(checked, source_sha256, candidate_sha256), checked.decides


def _pixel_decision(
    verdict: StructuralVerdict, reason: str, report: GlobalStructureReport | None = None
) -> StructuralDecision:
    return StructuralDecision(verdict=verdict, reason_code=reason, pixel=report)


def _measured_decision(
    checked: GlobalStructurePixelInput, source_sha256: str | None, candidate_sha256: str | None
) -> StructuralDecision:
    decide = _pixel_decision
    report = checked.report
    if report is None:
        return decide(StructuralVerdict.UNVERIFIED, "global_structure_pixel_evidence_missing")
    parameters = checked.parameters
    if (
        report.implementation_version != GLOBAL_STRUCTURE_IMPLEMENTATION_VERSION
        or report.parameters_sha256 != parameters_digest(parameters)
    ):
        return decide(
            StructuralVerdict.UNVERIFIED, "global_structure_pixel_parameters_mismatch", report
        )
    if (
        source_sha256 is None
        or candidate_sha256 is None
        or report.source_sha256 != source_sha256
        or report.candidate_sha256 != candidate_sha256
    ):
        return decide(StructuralVerdict.UNVERIFIED, "global_structure_pixel_misbound", report)
    measurement = report.measurement
    if report.state is not GlobalStructureState.MEASURED or measurement is None:
        reason = "evidence_invalid" if report.reason is None else report.reason.value
        return decide(StructuralVerdict.UNVERIFIED, f"global_structure_{reason}", report)
    if not measurement.source_has_texture(parameters):
        # A flat source cannot show that structure survived: unverified, never unchanged.
        return decide(StructuralVerdict.UNVERIFIED, "global_structure_insufficient_texture", report)
    if not measurement.candidate_has_texture(parameters):
        return decide(StructuralVerdict.CHANGED, "global_structure_candidate_texture_lost", report)
    if not measurement.edge_agreement_meets(parameters):
        return decide(StructuralVerdict.CHANGED, "global_structure_edge_agreement_low", report)
    if not measurement.component_within_bound(parameters):
        return decide(StructuralVerdict.CHANGED, "global_structure_changed_component_large", report)
    return decide(StructuralVerdict.UNCHANGED, "global_structure_pixels_unchanged", report)


def _evaluate_inventory(evidence: object) -> StructuralDecision:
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
