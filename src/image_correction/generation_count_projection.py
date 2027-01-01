"""Candidate-only projection of one checked generation COUNT (R-256)."""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from typing import TYPE_CHECKING

from image_correction.audit_plan import RequirementKind
from image_correction.generation_planning import is_trusted_generation_ledger
from image_correction.language_fields import ledger_count_readings
from image_correction.visual_verifier import (
    GenerationVerificationRequest,
    VerificationCountReading,
    VerificationRequirementInput,
    generation_prompt_sha256,
    generation_references_sha256,
    generation_requirements_sha256,
    scoped_text,
)
from image_correction.vlm_selection import identity_digest

if TYPE_CHECKING:
    from image_correction.config import VisionSettings
    from image_correction.editor_contracts import ImagePayload
    from image_correction.requirement_ledger import CountScope, LedgerRequirement, RequirementLedger
    from image_correction.visual_verifier import GenerationVerificationProvenance


def local_count_candidate_fits(image: ImagePayload, vision: VisionSettings) -> bool:
    """The fitted inline Qwen transfer leaves a single reviewed candidate byte-for-byte intact."""
    size = image.descriptor.size
    return (
        len(image.data)
        <= min(
            vision.max_image_bytes,
            vision.max_total_image_bytes,
            vision.image_transfer.max_transfer_bytes,
        )
        and max(size.width, size.height) <= vision.image_transfer.max_edge_px
    )


def blind_generation_count_request(
    *,
    request_id: str,
    original_prompt: str,
    ledger_sha256: str,
    image: ImagePayload,
    planner: tuple[str, str],
    entity_id: str,
    count_id: str,
    claim: str,
    noun: str,
    total: int,
    scope: CountScope,
    allow_cloud: bool,
) -> GenerationVerificationRequest:
    """Build the measured ENTITY then scoped COUNT. The V06 renderer sends the noun only."""
    if scope not in ("main_subject", "whole_scene"):
        raise ValueError("blind generation COUNT requires a checked scope")
    return GenerationVerificationRequest(
        request_id=request_id,
        allow_cloud=allow_cloud,
        original_prompt=original_prompt,
        ledger_sha256=ledger_sha256,
        requirements=(
            VerificationRequirementInput(
                requirement_id=entity_id, kind=RequirementKind.ENTITY, text=noun, mandatory=True
            ),
            VerificationRequirementInput(
                requirement_id=count_id,
                kind=RequirementKind.COUNT,
                text=claim,
                mandatory=True,
                count_text=claim,
                count_entities=(noun,),
                count_fields=True,
                count_scope=scope,
                count_reading=VerificationCountReading(
                    basis="total", value=total, unit="single", digit_bound=False, noun_quote=noun
                ),
            ),
        ),
        candidate=image,
        planner_provider_id=planner[0],
        planner_model_id=planner[1],
    )


def require_blind_generation_count(request: GenerationVerificationRequest) -> None:
    """Refuse any request shape this role's qualification did not measure."""
    if len(request.requirements) != 2 or request.references or request.predicate_ids:
        raise ValueError("generation count role requires two candidate-only rows")
    entity, count = request.requirements
    reading = count.count_reading
    if (
        entity.kind is not RequirementKind.ENTITY
        or count.kind is not RequirementKind.COUNT
        or any(
            not row.mandatory or not row.applicable or row.offer_not_applicable
            for row in request.requirements
        )
        or not count.count_fields
        or count.count_source
        or count.count_scope not in ("main_subject", "whole_scene")
        or reading is None
        or reading.noun_quote != entity.text
        or count.count_entities != (entity.text,)
        or reading.basis != "total"
        or reading.unit != "single"
        or reading.digit_bound
        or reading.value_high is not None
        or reading.value <= 0
    ):
        raise ValueError("generation count role requires one grounded exact total")


@dataclass(frozen=True, slots=True)
class GenerationCountProjection:
    request: GenerationVerificationRequest
    requirement: LedgerRequirement
    entity_id: str
    noun: str
    scope: str
    required: int
    languages: tuple[str, ...]

    def binds(self, proof: GenerationVerificationProvenance) -> bool:
        request = self.request
        return (
            proof.request_id == request.request_id
            and proof.ledger_sha256 == request.ledger_sha256
            and proof.original_prompt_sha256 == generation_prompt_sha256(request.original_prompt)
            and proof.candidate_sha256 == request.candidate.descriptor.sha256
            and proof.references_sha256 == generation_references_sha256(())
            and proof.requirements_sha256
            == generation_requirements_sha256(
                (row.requirement_id, row.kind.value, scoped_text(row.text, row.count_scope))
                for row in request.requirements
            )
            and (proof.planner_provider_id, proof.planner_model_id)
            == (request.planner_provider_id, request.planner_model_id)
            and proof.is_trusted_verifier
        )


def project_generation_count(
    ledger: RequirementLedger, rich: GenerationVerificationRequest, *, job_id: str
) -> GenerationCountProjection | None:
    """Derive a candidate-only request from the trusted ledger and the rich call it belongs to."""
    fields = ledger.language_fields
    parent, separator, index = rich.request_id.rpartition("-c")
    if (
        fields is None
        or not fields.language
        or not is_trusted_generation_ledger(ledger)
        or ledger.enhanced_prompt_id is not None
        or ledger.enhanced_prompt_sha256 is not None
        or not separator
        or parent != job_id
        or not index.isascii()
        or not index.isdecimal()
        or rich.ledger_sha256 != ledger.sha256
        or generation_prompt_sha256(rich.original_prompt) != ledger.original_prompt_sha256
        or sha256(rich.candidate.data).hexdigest() != rich.candidate.descriptor.sha256
    ):
        return None
    counts = [item for item in ledger.requirements if item.kind is RequirementKind.COUNT]
    if len(counts) != 1:
        return None
    (count,) = counts
    reading = ledger_count_readings(ledger).get(count.id)
    if (
        reading is None
        or reading.scope not in ("main_subject", "whole_scene")
        or reading.basis != "total"
        or reading.unit != "single"
        or reading.value_high is not None
        or reading.value <= 0
        or reading.noun is None
        or len(count.depends_on) != 1
    ):
        return None
    (entity_id,) = count.depends_on
    entity = next((item for item in ledger.requirements if item.id == entity_id), None)
    if entity is None or entity.kind is not RequirementKind.ENTITY or entity.text != reading.noun:
        return None
    if not {count.id, entity_id} <= {row.requirement_id for row in rich.requirements}:
        return None
    projected_ledger = identity_digest(
        {
            "rich_request": rich.request_id,
            "job": job_id,
            "ledger": ledger.sha256,
            "original": ledger.original_prompt_sha256,
            "candidate": rich.candidate.descriptor.sha256,
            "entity": entity_id,
            "count": count.id,
            "scope": reading.scope,
        }
    )
    request = blind_generation_count_request(
        request_id=f"{job_id}-c-count",
        original_prompt=rich.original_prompt,
        ledger_sha256=projected_ledger,
        image=rich.candidate,
        planner=(rich.planner_provider_id, rich.planner_model_id),
        entity_id=entity_id,
        count_id=count.id,
        claim=count.text,
        noun=reading.noun,
        total=reading.value,
        scope=reading.scope,
        allow_cloud=rich.allow_cloud,
    )
    return GenerationCountProjection(
        request, count, entity_id, reading.noun, reading.scope, reading.value, fields.language
    )
