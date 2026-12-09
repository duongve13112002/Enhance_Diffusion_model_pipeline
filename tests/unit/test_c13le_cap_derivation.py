"""C13 caps that follow admitted configuration or a wire bound, not a source ceiling (c13le).

Decision 889: an evidence-list length that scales with profile budgets (audit and judge calls,
repairs, references per keyword) has no source ceiling, so a run the profile admits is never
refused by a record constructor; the profile values that bound the producer stay the guard.
The SAM phrase and verbatim entity widths follow the SamQuery text allocation.
"""

from __future__ import annotations

import annotated_types
import pytest
from pydantic import BaseModel, ValidationError

from image_correction.audit_receipt import AuditExecutionReceiptV2
from image_correction.auto_reference_evidence import (
    AutoReferenceAllocation,
    AutoReferenceEvidence,
    AutoReferenceOverlay,
    AutoReferenceRecord,
)
from image_correction.auto_reference_judge_receipt import JudgeExecutionReceipt
from image_correction.count_qualification import CountCase, SamTrialReading
from image_correction.reviewed_placement import PlacementProposal
from image_correction.sam3_contracts import SAM_QUERY_MAX_TEXT_CHARACTERS
from image_correction.sam_count_route import CONCEPT_MAX_CHARACTERS


def max_lengths(model: type[BaseModel], field: str) -> list[int]:
    return [
        item.max_length
        for item in model.model_fields[field].metadata
        if isinstance(item, annotated_types.MaxLen)
    ]


@pytest.mark.parametrize(
    ("model", "field"),
    [
        (AuditExecutionReceiptV2, "calls"),
        (PlacementProposal, "response_sha256s"),
        (PlacementProposal, "response_artifact_ids"),
        (JudgeExecutionReceipt, "calls"),
        (AutoReferenceEvidence, "audit_response_sha256s"),
        (AutoReferenceEvidence, "catalogue_references"),
        (AutoReferenceOverlay, "allocations"),
        (AutoReferenceRecord, "identity_response_sha256s"),
        (AutoReferenceRecord, "licence"),
    ],
)
def test_profile_bounded_evidence_lists_carry_no_source_ceiling(
    model: type[BaseModel], field: str
) -> None:
    assert max_lengths(model, field) == []


def allocation(index: int, outcome: str) -> dict[str, object]:
    return {
        "keyword_id": f"K{index % 256 + 1}",
        "requirement_id": "req-1",
        "record_id": f"record-{index}",
        "reference_asset_id": f"asset-{index}",
        "blob_id": f"{index:064x}",
        "rank": 1,
        "outcome": outcome,
    }


def overlay(allocations: list[dict[str, object]], **changes: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "schema_version": "auto-reference-overlay-v1",
        "evidence_sha256": "a" * 64,
        "bundle_sha256": "b" * 64,
        "service_id": "editor-service",
        "capability_id": "images-edit",
        "cloud_route": False,
        "route_max_reference_images": 1,
        "cap": 1,
        "assignments": [],
        "allocations": allocations,
        "identity_targets": [],
    }
    payload.update(changes)
    return payload


def test_more_allocations_than_the_former_ceiling_validate() -> None:
    # 4,097 entries: above the removed 256 x 16 ceiling, reachable with a profile
    # per_keyword_max_references above 16; none is sent, so the profile cap is not reached.
    entries = [allocation(index, "dropped_by_cap") for index in range(4_097)]
    assert len(AutoReferenceOverlay.model_validate(overlay(entries)).allocations) == 4_097
    assert AutoReferenceAllocation.model_validate(entries[0]).outcome == "dropped_by_cap"


def test_the_profile_cap_still_refuses_more_sent_references() -> None:
    sent = [allocation(index, "sent") for index in range(2)]
    assignments = [{"edit_id": "edit-1", "reference_asset_ids": ["asset-0", "asset-1"]}]
    with pytest.raises(ValidationError, match="cap"):
        AutoReferenceOverlay.model_validate(overlay(sent, assignments=assignments, cap=1))
    assert AutoReferenceOverlay.model_validate(overlay(sent, assignments=assignments, cap=2))


def reading(phrase: str | None) -> dict[str, object]:
    return {
        "concept_sha256": "c" * 64,
        "concept_source": "vlm_english_v1",
        "phrase": phrase,
        "concept_refusal": None if phrase is not None else "sam_concept_phrase_refused",
        "candidate": None,
        "source": None,
    }


def test_the_sam_phrase_record_admits_the_whole_wire_width() -> None:
    assert CONCEPT_MAX_CHARACTERS == SAM_QUERY_MAX_TEXT_CHARACTERS
    longest = "c" * SAM_QUERY_MAX_TEXT_CHARACTERS
    assert SamTrialReading.model_validate(reading(longest)).phrase == longest
    assert SamTrialReading.model_validate(reading("c" * 65)).phrase == "c" * 65
    with pytest.raises(ValidationError):
        SamTrialReading.model_validate(reading(longest + "c"))


def test_the_verbatim_entity_shares_the_phrase_wire_width() -> None:
    assert max_lengths(CountCase, "entity") == [SAM_QUERY_MAX_TEXT_CHARACTERS]
