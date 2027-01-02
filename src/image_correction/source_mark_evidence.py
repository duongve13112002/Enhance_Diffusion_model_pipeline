"""The bound source-mark verdict of one candidate (R-262, decision 840).

``source-marks/1`` joins the text half (OCR readers, ``candidate_text``) and the non-text half
(the ``mark_inventory`` VLM capability, ``mark_inventory``) into one record the result gate reads.
It names the exact source and candidate digests, so a record cannot be replayed onto another
candidate. ``in_scope_changed`` counts marks inside or overlapping the permitted change that did
not come back unchanged: a labelled preservation cost (T4), never a block (R-262 rule 1).

Fail-closed rule: ``passed`` needs both halves ``passed``; any ``failed`` half (a mark outside
the permitted change lost or altered) is ``failed``; everything else is ``unverified``.
"""

from __future__ import annotations

import hashlib
from enum import StrEnum
from typing import Literal, Self

from pydantic import Field, StrictInt, model_validator

from image_correction.contracts import RegistryId, Sha256Digest
from image_correction.verification_contracts import VerificationModel

# Protocol-bound: the record schema and the gate's closed reason codes.
SOURCE_MARK_SCHEMA: Literal["source-marks/1"] = "source-marks/1"
SOURCE_MARK_CHANGED_REASON = "source_mark_changed_outside_scope"
SOURCE_MARK_UNVERIFIED_REASON = "source_marks_unverified"
SOURCE_MARK_MISBOUND_REASON = "source_marks_misbound"
SOURCE_MARK_MISSING_REASON = "source_marks_evidence_missing"


class SourceMarkOutcome(StrEnum):
    PASSED = "passed"
    FAILED = "failed"
    UNVERIFIED = "unverified"


def source_mark_job_sha256(job_id: str) -> str:
    return hashlib.sha256(job_id.encode("utf-8")).hexdigest()


def combine_outcomes(first: SourceMarkOutcome, second: SourceMarkOutcome) -> SourceMarkOutcome:
    """The joint outcome of two halves: a failure wins, then any doubt."""

    if SourceMarkOutcome.FAILED in (first, second):
        return SourceMarkOutcome.FAILED
    if SourceMarkOutcome.UNVERIFIED in (first, second):
        return SourceMarkOutcome.UNVERIFIED
    return SourceMarkOutcome.PASSED


class SourceMarkRecord(VerificationModel):
    """One candidate's source-mark verdict, bound to the gated source and candidate bytes."""

    schema_id: Literal["source-marks/1"] = SOURCE_MARK_SCHEMA
    outcome: SourceMarkOutcome
    source_sha256: Sha256Digest
    candidate_sha256: Sha256Digest
    text_outcome: SourceMarkOutcome
    text_reason: RegistryId
    non_text_outcome: SourceMarkOutcome
    non_text_reason: RegistryId
    # Safety-bound: no mark count can be negative; the inventories bound it from above.
    in_scope_changed: StrictInt = Field(ge=0)
    text_inventory_sha256: Sha256Digest | None = None
    non_text_inventory_sha256: Sha256Digest | None = None
    non_text_cloud_job_sha256: Sha256Digest | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    non_text_compare_sha256: Sha256Digest | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    non_text_calls: StrictInt = Field(ge=0)

    @model_validator(mode="after")
    def outcome_is_the_joint_of_the_halves(self) -> Self:
        if self.outcome is not combine_outcomes(self.text_outcome, self.non_text_outcome):
            raise ValueError("a source-mark outcome is the joint of its text and non-text halves")
        if (
            self.non_text_cloud_job_sha256 is not None
            and self.non_text_outcome is SourceMarkOutcome.PASSED
        ):
            raise ValueError("cloud mark evidence cannot attest")
        if self.non_text_compare_sha256 is not None and (
            self.non_text_cloud_job_sha256 is None or self.non_text_inventory_sha256 is None
        ):
            raise ValueError("a cloud mark comparison needs its job and inventory binding")
        return self

    @property
    def gate_reason(self) -> RegistryId:
        if self.outcome is SourceMarkOutcome.FAILED:
            return SOURCE_MARK_CHANGED_REASON
        return SOURCE_MARK_UNVERIFIED_REASON


class SourceMarkGateInput(VerificationModel):
    """Present exactly under ``source_marks.mode: enforce``; ``record`` absent is unverified."""

    record: SourceMarkRecord | None = None
    cloud_job_sha256: Sha256Digest | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
