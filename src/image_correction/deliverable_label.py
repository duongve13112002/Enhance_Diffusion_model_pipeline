"""Status labels of a delivered image, shared by the generation and edit services.

Decisions 375, 376, 378 and 382: a job that produced an image delivers it with exactly one
label and its reason codes. ``passed`` is the only label that means "verified"; every other
label is an image delivered without a verified pass. Nothing here is a deployment choice:
the vocabulary, the header names and the reason tokens are wire constants that clients bind
to (protocol-bound).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final, Literal

# Protocol-bound label vocabulary (decision 382).
LABEL_PASSED: Final = "passed"
LABEL_UNVERIFIED: Final = "unverified"
LABEL_NOT_MET: Final = "not_met"
LABEL_NOT_EDITED: Final = "not_edited"
LABEL_AWAITING_REVIEW: Final = "awaiting_review"

DeliverableLabelName = Literal["passed", "unverified", "not_met", "not_edited", "awaiting_review"]
DELIVERABLE_LABELS: Final[frozenset[str]] = frozenset(
    {LABEL_PASSED, LABEL_UNVERIFIED, LABEL_NOT_MET, LABEL_NOT_EDITED, LABEL_AWAITING_REVIEW}
)

# Protocol-bound response header names of every deliverable route.
HEADER_STATUS: Final = "X-Image-Status"
HEADER_SHA256: Final = "X-Image-Sha256"
HEADER_REASON_CODES: Final = "X-Image-Reason-Codes"
HEADER_UNMET_REQUIREMENTS: Final = "X-Image-Unmet-Requirements"

# Protocol-bound reason tokens named by the label model (S0.4). A token is lower-case with no
# comma, so the comma-joined header value is unambiguous.
REASON_UNMET_LIST_UNAVAILABLE: Final = "unmet_list_unavailable"
REASON_REASON_NOT_RECORDED: Final = "reason_not_recorded"
REASON_COMPOSITE_NOT_CERTIFIED: Final = "composite_not_certified"
REASON_MASK_FREE_BEST_EFFORT: Final = "mask_free_best_effort"
REASON_EDITOR_MASK_REQUIRED: Final = "editor_mask_required"
REASON_OUT_OF_REGION_DROPPED: Final = "out_of_region_dropped"
REASON_COMPLETED_WITH_DEFECTS: Final = "completed_with_defects"
REASON_CANDIDATE_REPORT_UNREADABLE: Final = "candidate_report_unreadable"
REASON_UNMET_LIST_TRUNCATED: Final = "unmet_list_truncated"

# Protocol-bound token grammar; identical to the durable store's reason grammar.
REASON_TOKEN = re.compile(r"^[a-z][a-z0-9_.:-]{0,127}$")
# Protocol-bound requirement identifier grammar (``RegistryId`` without a comma).
REQUIREMENT_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
SHA256_HEX = re.compile(r"^[0-9a-f]{64}$")

# Protocol-bound bounds of the lists. A record keeps up to MAX_UNMET_REQUIREMENTS ids (about
# 135 bytes each, well inside the stored-record bound); the X-Image-Unmet-Requirements header
# carries at most MAX_HEADER_UNMET_REQUIREMENTS of them and says so with a reason token.
MAX_REASON_CODES: Final = 32
MAX_UNMET_REQUIREMENTS: Final = 256
MAX_HEADER_UNMET_REQUIREMENTS: Final = 64


@dataclass(frozen=True, slots=True)
class DeliverableLabel:
    """One label with its reasons; inconsistent combinations cannot be built.

    ``passed`` carries no reason and no unmet id; ``not_met`` names at least one unmet
    requirement and no other label may list any; every other label states why it is not a
    verified pass.
    """

    label: str
    reason_codes: tuple[str, ...] = ()
    unmet_requirement_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.label not in DELIVERABLE_LABELS:
            raise ValueError("deliverable label is not in the vocabulary")
        _require_tokens(self.reason_codes, REASON_TOKEN, MAX_REASON_CODES, "reason code")
        _require_tokens(
            self.unmet_requirement_ids,
            REQUIREMENT_ID,
            MAX_UNMET_REQUIREMENTS,
            "unmet requirement id",
        )
        if self.label == LABEL_PASSED and (self.reason_codes or self.unmet_requirement_ids):
            raise ValueError("a passed label carries no reason and no unmet requirement")
        if self.label == LABEL_NOT_MET and not self.unmet_requirement_ids:
            raise ValueError("a not_met label names its unmet requirements")
        if self.label != LABEL_NOT_MET and self.unmet_requirement_ids:
            raise ValueError("only a not_met label lists unmet requirements")
        if self.label != LABEL_PASSED and not self.reason_codes:
            raise ValueError("a label other than passed states its reason")
        if (
            len(self.unmet_requirement_ids) > MAX_HEADER_UNMET_REQUIREMENTS
            and REASON_UNMET_LIST_TRUNCATED not in self.reason_codes
        ):
            raise ValueError("a list longer than the header budget states that it is truncated")

    @property
    def is_pass(self) -> bool:
        return self.label == LABEL_PASSED

    def record(self) -> dict[str, object]:
        """The JSON-ready form stored in a ``DELIVERABLE`` artifact and receipt."""

        return {
            "label": self.label,
            "reason_codes": list(self.reason_codes),
            "unmet_requirement_ids": list(self.unmet_requirement_ids),
        }

    def headers(self, sha256: str) -> dict[str, str]:
        """The ``X-Image-*`` response headers for these bytes; unmet only on ``not_met``.

        The unmet header lists at most ``MAX_HEADER_UNMET_REQUIREMENTS`` ids; a longer list
        is cut here only, and the record's reason codes (hence the reason header) already
        carry ``unmet_list_truncated``.
        """

        if SHA256_HEX.fullmatch(sha256) is None:
            raise ValueError("deliverable sha256 is invalid")
        headers = {
            HEADER_STATUS: self.label,
            HEADER_SHA256: sha256,
            HEADER_REASON_CODES: ",".join(self.reason_codes),
        }
        if self.label == LABEL_NOT_MET:
            headers[HEADER_UNMET_REQUIREMENTS] = ",".join(
                self.unmet_requirement_ids[:MAX_HEADER_UNMET_REQUIREMENTS]
            )
        return headers

    @classmethod
    def from_record(cls, value: Mapping[str, object]) -> DeliverableLabel:
        """Rebuild and re-validate a stored label; any malformed field is refused."""

        label = value.get("label")
        reasons = value.get("reason_codes")
        unmet = value.get("unmet_requirement_ids")
        if (
            not isinstance(label, str)
            or not isinstance(reasons, list)
            or not isinstance(unmet, list)
            or not all(isinstance(item, str) for item in (*reasons, *unmet))
        ):
            raise ValueError("deliverable label record is malformed")
        return cls(label, tuple(reasons), tuple(unmet))


def _require_tokens(
    values: tuple[str, ...], grammar: re.Pattern[str], limit: int, name: str
) -> None:
    if (
        not isinstance(values, tuple)
        or len(values) > limit
        or len(set(values)) != len(values)
        or not all(isinstance(item, str) and grammar.fullmatch(item) for item in values)
    ):
        raise ValueError(f"{name} list is invalid")


def _unique(codes: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(codes))


EditLabelState = Literal["completed", "completed_unverified", "awaiting_candidate_review"]


def edit_label_for(
    state: EditLabelState,
    *,
    reason_code: str | None,
    defect_reasons: tuple[str, ...] = (),
    violated_requirement_ids: tuple[str, ...] = (),
    unmet_list_available: bool = True,
    source_unedited: bool = False,
    composite_certified: bool = True,
    report_readable: bool = True,
) -> DeliverableLabel:
    """The single function that names ``passed`` for the edit flow (S0.4 state map).

    ``completed`` is a pass only when nothing contradicts it: a defect, a violated
    requirement, an uncertified composite, an unreadable candidate report or an unedited
    source each make it an unverified delivery instead. ``completed_unverified`` is
    ``not_edited`` for the unedited source, ``not_met`` when its report names violated
    requirements, else ``unverified``.
    """

    reasons = _unique(
        (
            *((reason_code,) if reason_code else ()),
            *defect_reasons,
            *(() if composite_certified else (REASON_COMPOSITE_NOT_CERTIFIED,)),
            *(() if unmet_list_available else (REASON_UNMET_LIST_UNAVAILABLE,)),
            *(() if report_readable else (REASON_CANDIDATE_REPORT_UNREADABLE,)),
        )
    )
    if state == "awaiting_candidate_review":
        return DeliverableLabel(LABEL_AWAITING_REVIEW, reasons or (REASON_REASON_NOT_RECORDED,))
    if state == "completed":
        if not (defect_reasons or violated_requirement_ids or source_unedited) and (
            composite_certified and unmet_list_available and report_readable
        ):
            return DeliverableLabel(LABEL_PASSED)
        contradicted = _unique((*reasons, REASON_COMPLETED_WITH_DEFECTS))
        if source_unedited:
            return DeliverableLabel(LABEL_NOT_EDITED, contradicted)
        return _unverified_or_not_met(contradicted, violated_requirement_ids)
    if source_unedited:
        return DeliverableLabel(LABEL_NOT_EDITED, reasons or (REASON_REASON_NOT_RECORDED,))
    return _unverified_or_not_met(
        reasons or (REASON_REASON_NOT_RECORDED,), violated_requirement_ids
    )


def _unverified_or_not_met(
    reasons: tuple[str, ...], violated_requirement_ids: tuple[str, ...]
) -> DeliverableLabel:
    if violated_requirement_ids:
        unmet = _unique(violated_requirement_ids)
        if len(unmet) > MAX_HEADER_UNMET_REQUIREMENTS:
            reasons = _unique((*reasons, REASON_UNMET_LIST_TRUNCATED))
        return DeliverableLabel(LABEL_NOT_MET, reasons, unmet)
    return DeliverableLabel(LABEL_UNVERIFIED, reasons)


__all__ = [
    "DELIVERABLE_LABELS",
    "HEADER_REASON_CODES",
    "HEADER_SHA256",
    "HEADER_STATUS",
    "HEADER_UNMET_REQUIREMENTS",
    "LABEL_AWAITING_REVIEW",
    "LABEL_NOT_EDITED",
    "LABEL_NOT_MET",
    "LABEL_PASSED",
    "LABEL_UNVERIFIED",
    "MAX_HEADER_UNMET_REQUIREMENTS",
    "MAX_REASON_CODES",
    "MAX_UNMET_REQUIREMENTS",
    "REASON_CANDIDATE_REPORT_UNREADABLE",
    "REASON_COMPLETED_WITH_DEFECTS",
    "REASON_COMPOSITE_NOT_CERTIFIED",
    "REASON_EDITOR_MASK_REQUIRED",
    "REASON_MASK_FREE_BEST_EFFORT",
    "REASON_OUT_OF_REGION_DROPPED",
    "REASON_REASON_NOT_RECORDED",
    "REASON_TOKEN",
    "REASON_UNMET_LIST_TRUNCATED",
    "REASON_UNMET_LIST_UNAVAILABLE",
    "REQUIREMENT_ID",
    "SHA256_HEX",
    "DeliverableLabel",
    "DeliverableLabelName",
    "EditLabelState",
    "edit_label_for",
]
