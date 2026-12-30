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
HEADER_RESTORATION_SKIP_REASON: Final = "X-Image-Restoration-Skip-Reason"

# Protocol-bound reason tokens named by the label model (S0.4). A token is lower-case with no
# comma, so the comma-joined header value is unambiguous.
REASON_UNMET_LIST_UNAVAILABLE: Final = "unmet_list_unavailable"
REASON_REASON_NOT_RECORDED: Final = "reason_not_recorded"
REASON_COMPOSITE_NOT_CERTIFIED: Final = "composite_not_certified"
REASON_MASK_FREE_BEST_EFFORT: Final = "mask_free_best_effort"
REASON_EDITOR_MASK_REQUIRED: Final = "editor_mask_required"
# Edf1008: a blocked plan (the planner's reply was not trusted) is not a missing mask. The source is
# delivered under this reason; ``editor_mask_required`` stays for a real mask absence.
REASON_PLANNER_UNTRUSTED: Final = "planner_untrusted"
REASON_OUT_OF_REGION_DROPPED: Final = "out_of_region_dropped"
# Decision 384: a soft-guide editor only hinted at the user's mask; the planned support lies
# wholly outside the user's mask (the source is returned).
REASON_USER_MASK_SOFT_GUIDE: Final = "user_mask_soft_guide"
# B3b-2: the plan-less best-effort edit ran on exactly the user's mask (no plan, no check).
REASON_USER_MASK_BEST_EFFORT: Final = "user_mask_best_effort"
# The tokens a retained candidate record carries when a plan-less edit produced it.
BEST_EFFORT_TOKENS: Final = frozenset({REASON_MASK_FREE_BEST_EFFORT, REASON_USER_MASK_BEST_EFFORT})
REASON_USER_MASK_EXCLUDES_PLAN: Final = "user_mask_excludes_plan"
REASON_COMPLETED_WITH_DEFECTS: Final = "completed_with_defects"
REASON_CANDIDATE_REPORT_UNREADABLE: Final = "candidate_report_unreadable"
REASON_UNMET_LIST_TRUNCATED: Final = "unmet_list_truncated"
REASON_PASS_GATE_NOT_MET: Final = "pass_gate_not_met"
REASON_PASS_NOT_BOUND: Final = "pass_not_bound"
REASON_AWAITING_SELECTION: Final = "awaiting_selection"
REASON_REASONS_TRUNCATED: Final = "reason_codes_truncated"
# R-260: the planner found no usable reading of the prompt (terminal ``failed``, the question is
# the result), and a usable reading the job continued on without a person's confirmation (the
# image is delivered ``unverified``, the question rides beside it).
REASON_REQUEST_AMBIGUOUS: Final = "request_ambiguous"
REASON_INTERPRETATION_UNCONFIRMED: Final = "interpretation_unconfirmed"
# Corfix: a generation verifier attested a mandatory row violated, but the correction's plan did
# not carry it as a violated row, so the job is settled explicitly (never as a no-op).
REASON_VERIFIER_VIOLATION_UNPLANNED: Final = "verifier_violation_unplanned"
# Decision 1048 (gate G40): an edit stopped in planning reached the editor once without a
# complete plan, labelled unverified: path A (a trusted plan stopped only by open questions) and
# path B (no plan; the user's mask or a request-level global grant scoped the edit).
REASON_PLANNING_DISPATCH_OPEN_QUESTIONS: Final = "planning_dispatch_open_questions"
REASON_PLANNING_DISPATCH_UNPLANNED_MASK: Final = "planning_dispatch_unplanned_mask"
REASON_PLANNING_DISPATCH_UNPLANNED_GLOBAL: Final = "planning_dispatch_unplanned_global"
# Decision 1052: the whole image, allowed by the profile for a generation-API edit that named no
# scope. It is never the user's grant.
REASON_PLANNING_DISPATCH_UNPLANNED_IMPLIED: Final = "planning_dispatch_unplanned_implied"
# The path B tokens (decision 1050): planning was incomplete, the user's own instruction was sent
# once within its recorded scope, the kind of change was not checked and nothing verified the
# result. A candidate record that carries one is never a pass.
UNPLANNED_DISPATCH_TOKENS: Final = frozenset(
    {
        REASON_PLANNING_DISPATCH_UNPLANNED_MASK,
        REASON_PLANNING_DISPATCH_UNPLANNED_GLOBAL,
        REASON_PLANNING_DISPATCH_UNPLANNED_IMPLIED,
    }
)
# Recorded beside the deliverable (never in a label) when generation and correction tie.
SELECTION_TIE_GENERATION_WINS: Final = "tie_generation_wins"

# Protocol-bound token grammar; identical to the durable store's reason grammar.
REASON_TOKEN = re.compile(r"^[a-z][a-z0-9_.:-]{0,127}$")
# Protocol-bound requirement identifier grammar (``RegistryId`` without a comma).
REQUIREMENT_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
SHA256_HEX = re.compile(r"^[0-9a-f]{64}$")

# Protocol-bound bounds of the lists. A record keeps up to MAX_UNMET_REQUIREMENTS ids (about
# 135 bytes each, well inside the stored-record bound); the X-Image-Unmet-Requirements header
# carries the longest whole-id prefix that fits MAX_HEADER_VALUE_BYTES and says so with a reason
# token and the X-Image-Unmet-Truncated count.
MAX_REASON_CODES: Final = 32
MAX_UNMET_REQUIREMENTS: Final = 256
# Protocol-bound wire limit (decision 411 carry-over, B1 review F7): the byte size of one list
# header value. Intermediaries that sit between the service and a client commonly refuse a
# header line above 8 KiB (aiohttp 8190, nginx's default 8k line buffer), and the client's own
# h11 parser refuses a whole header block above 16 KiB. 8000 leaves room for the longest
# header name; the longest reason list (MAX_REASON_CODES tokens of 128 characters plus commas,
# 4127 bytes) always fits, so only the unmet list (up to 256 ids of 128 characters) is cut.
# It is a transport limit, not a deployment choice: the JSON record keeps the full list.
MAX_HEADER_VALUE_BYTES: Final = 8000
HEADER_UNMET_TRUNCATED: Final = "X-Image-Unmet-Truncated"


def header_unmet_ids(ids: tuple[str, ...]) -> tuple[str, ...]:
    """The longest whole-id prefix whose comma-joined UTF-8 size fits ``MAX_HEADER_VALUE_BYTES``.

    The cut is always at an id boundary, so a multi-byte character is never split."""

    used = 0
    for count, item in enumerate(ids):
        size = len(item.encode("utf-8")) + (1 if count else 0)
        if used + size > MAX_HEADER_VALUE_BYTES:
            return ids[:count]
        used += size
    return ids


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
    restoration_skip_reason: str | None = None

    def __post_init__(self) -> None:
        if self.label not in DELIVERABLE_LABELS:
            raise ValueError("deliverable label is not in the vocabulary")
        _require_tokens(self.reason_codes, REASON_TOKEN, MAX_REASON_CODES, "reason code")
        if self.restoration_skip_reason is not None and (
            not isinstance(self.restoration_skip_reason, str)
            or REASON_TOKEN.fullmatch(self.restoration_skip_reason) is None
        ):
            raise ValueError("restoration skip reason is invalid")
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
            len(header_unmet_ids(self.unmet_requirement_ids)) < len(self.unmet_requirement_ids)
            and REASON_UNMET_LIST_TRUNCATED not in self.reason_codes
        ):
            raise ValueError("a list longer than the header budget states that it is truncated")

    @property
    def is_pass(self) -> bool:
        return self.label == LABEL_PASSED

    def record(self) -> dict[str, object]:
        """The JSON-ready form stored in a ``DELIVERABLE`` artifact and receipt."""

        document: dict[str, object] = {
            "label": self.label,
            "reason_codes": list(self.reason_codes),
            "unmet_requirement_ids": list(self.unmet_requirement_ids),
        }
        if self.restoration_skip_reason is not None:
            document["restoration_skip_reason"] = self.restoration_skip_reason
        return document

    def headers(self, sha256: str) -> dict[str, str]:
        """The ``X-Image-*`` response headers for these bytes; unmet only on ``not_met``.

        The unmet header lists the whole-id prefix that fits ``MAX_HEADER_VALUE_BYTES``; a
        longer list is cut here only, ``X-Image-Unmet-Truncated`` then states the full count,
        and the record's reason codes (hence the reason header) already carry
        ``unmet_list_truncated``.
        """

        if SHA256_HEX.fullmatch(sha256) is None:
            raise ValueError("deliverable sha256 is invalid")
        headers = {
            HEADER_STATUS: self.label,
            HEADER_SHA256: sha256,
            HEADER_REASON_CODES: ",".join(self.reason_codes),
        }
        if self.restoration_skip_reason is not None:
            headers[HEADER_RESTORATION_SKIP_REASON] = self.restoration_skip_reason
        if self.label == LABEL_NOT_MET:
            kept = header_unmet_ids(self.unmet_requirement_ids)
            headers[HEADER_UNMET_REQUIREMENTS] = ",".join(kept)
            if len(kept) < len(self.unmet_requirement_ids):
                headers[HEADER_UNMET_TRUNCATED] = str(len(self.unmet_requirement_ids))
        return headers

    @classmethod
    def from_record(cls, value: Mapping[str, object]) -> DeliverableLabel:
        """Rebuild and re-validate a stored label; any malformed field is refused."""

        label = value.get("label")
        reasons = value.get("reason_codes")
        unmet = value.get("unmet_requirement_ids")
        skip = value.get("restoration_skip_reason")
        if (
            not isinstance(label, str)
            or not isinstance(reasons, list)
            or not isinstance(unmet, list)
            or ("restoration_skip_reason" in value and not isinstance(skip, str))
            or not all(isinstance(item, str) for item in (*reasons, *unmet))
        ):
            raise ValueError("deliverable label record is malformed")
        return cls(label, tuple(reasons), tuple(unmet), skip if isinstance(skip, str) else None)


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
    soft_guide_mask: bool = False,
) -> DeliverableLabel:
    """The single function that names ``passed`` for the edit flow (S0.4 state map).

    ``completed`` is a pass only when nothing contradicts it: a defect, a violated
    requirement, an uncertified composite, an unreadable candidate report, an unedited
    source or a soft-guide mask each make it an unverified delivery instead.
    ``soft_guide_mask`` is the recorded fact that the candidate came from a route that
    only hints at the user's mask (decisions 384, 397): no automatic check and no person's
    accept can attest the mask was kept, so it is never a pass. ``completed_unverified`` is
    ``not_edited`` for the unedited source, ``not_met`` when its report names violated
    requirements, else ``unverified``.
    """

    reasons = _unique(
        (
            *((reason_code,) if reason_code else ()),
            *defect_reasons,
            *((REASON_USER_MASK_SOFT_GUIDE,) if soft_guide_mask else ()),
            *(() if composite_certified else (REASON_COMPOSITE_NOT_CERTIFIED,)),
            *(() if unmet_list_available else (REASON_UNMET_LIST_UNAVAILABLE,)),
            *(() if report_readable else (REASON_CANDIDATE_REPORT_UNREADABLE,)),
        )
    )
    if state == "awaiting_candidate_review":
        return DeliverableLabel(LABEL_AWAITING_REVIEW, reasons or (REASON_REASON_NOT_RECORDED,))
    if state == "completed":
        # B3b-2: a plan-less best-effort result was never checked against a plan, so its token
        # contradicts a pass wherever it appears (the store also never completes one). A path B
        # planning dispatch is the same: no plan, no verifier.
        best_effort = any(
            item in BEST_EFFORT_TOKENS or item in UNPLANNED_DISPATCH_TOKENS for item in reasons
        )
        if not (
            defect_reasons
            or violated_requirement_ids
            or source_unedited
            or soft_guide_mask
            or best_effort
        ) and (composite_certified and unmet_list_available and report_readable):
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
        if len(header_unmet_ids(unmet)) < len(unmet):
            reasons = _unique((*reasons, REASON_UNMET_LIST_TRUNCATED))
        return DeliverableLabel(LABEL_NOT_MET, reasons, unmet)
    return DeliverableLabel(LABEL_UNVERIFIED, reasons)


GenerationLabelState = Literal[
    "completed",
    "completed_unverified",
    "needs_review",
    "not_completed",
    "awaiting_selection",
    "failed",
]


def bounded_reasons(*groups: tuple[str, ...]) -> tuple[str, ...]:
    """Distinct, grammar-valid reason tokens in order, at most ``MAX_REASON_CODES``.

    A token that is dropped (bad grammar) or cut (too many) is never silent: the result then
    ends with ``reason_codes_truncated``.
    """

    merged = _unique(tuple(item for group in groups for item in group))
    valid = tuple(item for item in merged if isinstance(item, str) and REASON_TOKEN.fullmatch(item))
    if len(valid) == len(merged) and len(valid) <= MAX_REASON_CODES:
        return valid
    kept = tuple(item for item in valid if item != REASON_REASONS_TRUNCATED)
    return (*kept[: MAX_REASON_CODES - 1], REASON_REASONS_TRUNCATED)


def generation_label_for(
    state: GenerationLabelState,
    *,
    gate_passed: bool,
    defect_reasons: tuple[str, ...] = (),
    cap_reasons: tuple[str, ...] = (),
    violated_requirement_ids: tuple[str, ...] = (),
    unmet_list_available: bool = True,
) -> DeliverableLabel:
    """The single function that names ``passed`` for the generation flow (S0.4 state map).

    ``completed`` is a pass only with the pass gate (``_terminal_for_verdict``) and nothing
    that contradicts it: a defect, a cap, a violated requirement or an unreadable unmet list
    each make it an unverified delivery instead. ``not_completed`` is ``not_met`` when the
    measured verdict names violated requirements and ``unverified`` otherwise (``not_met``
    needs a measured violated row); ``needs_review`` and ``completed_unverified`` are
    ``unverified``; a manual wait is ``awaiting_review``. A ``failed`` job (decision 378,
    Q2) that still holds a verified candidate delivers it as ``unverified`` with the failure
    reason: it ended without a verdict, so nothing about the bytes is measured.
    """

    reasons = bounded_reasons(
        defect_reasons,
        cap_reasons,
        () if unmet_list_available else (REASON_UNMET_LIST_UNAVAILABLE,),
    )
    if state == "awaiting_selection":
        return DeliverableLabel(
            LABEL_AWAITING_REVIEW, bounded_reasons((REASON_AWAITING_SELECTION,), reasons)
        )
    if state == "completed":
        if (
            gate_passed
            and unmet_list_available
            and not (defect_reasons or cap_reasons or violated_requirement_ids)
        ):
            return DeliverableLabel(LABEL_PASSED)
        contradicted = bounded_reasons(
            () if gate_passed else (REASON_PASS_GATE_NOT_MET,),
            reasons,
            (REASON_COMPLETED_WITH_DEFECTS,),
        )
        return _measured_label(contradicted, violated_requirement_ids)
    if state == "not_completed":
        return _measured_label(reasons or (REASON_REASON_NOT_RECORDED,), violated_requirement_ids)
    return DeliverableLabel(LABEL_UNVERIFIED, reasons or (REASON_REASON_NOT_RECORDED,))


NO_VERDICT_JOB_STATES: Final = ("failed", "timed_out")


def failed_generation_record(
    *,
    candidate_index: int,
    sha256: str,
    reason: str,
    cap_reasons: tuple[str, ...] = (),
    job_state: str = "failed",
) -> dict[str, object]:
    """The state-bound ``deliverable`` record of a ``failed`` (or recovered ``timed_out``) job
    that delivers its candidate.

    One builder for the pipeline's own delivery document and the job store's recovery write
    (a crash cannot run the pipeline), so both name the same label through
    :func:`generation_label_for`. The image is the generation candidate itself: there is no
    correction image and no unmet list. ``job_state`` binds the record to the state it was
    written for (:data:`NO_VERDICT_JOB_STATES`).
    """

    if SHA256_HEX.fullmatch(sha256) is None or candidate_index < 0:
        raise ValueError("failed deliverable binding is invalid")
    if job_state not in NO_VERDICT_JOB_STATES:
        raise ValueError("failed deliverable state is invalid")
    label = generation_label_for(
        "failed", gate_passed=False, defect_reasons=(reason,), cap_reasons=cap_reasons
    )
    return {
        "kind": "generation",
        "state": job_state,
        "candidate_index": candidate_index,
        "sha256": sha256,
        **label.record(),
        "generation_candidate_sha256": sha256,
        "correction_result_sha256": None,
    }


def _measured_label(
    reasons: tuple[str, ...], violated_requirement_ids: tuple[str, ...]
) -> DeliverableLabel:
    """``not_met`` with the violated ids when there are some and they fit the record, else
    ``unverified`` (an over-long list is never partly trusted)."""

    unmet = _unique(violated_requirement_ids)
    if not unmet:
        return DeliverableLabel(LABEL_UNVERIFIED, reasons)
    if len(unmet) > MAX_UNMET_REQUIREMENTS:
        return DeliverableLabel(
            LABEL_UNVERIFIED, bounded_reasons((REASON_UNMET_LIST_UNAVAILABLE,), reasons)
        )
    extra = (REASON_UNMET_LIST_TRUNCATED,) if len(header_unmet_ids(unmet)) < len(unmet) else ()
    return DeliverableLabel(LABEL_NOT_MET, bounded_reasons(extra, reasons), unmet)


# Decision 384(3): `passed` > `unverified` > `not_met`; a label outside the list (an edit-only
# one) ranks below all of them and never replaces a generation image.
_LABEL_RANK: Final = {LABEL_PASSED: 3, LABEL_UNVERIFIED: 2, LABEL_NOT_MET: 1}


def label_rank(label: DeliverableLabel) -> int:
    return _LABEL_RANK.get(label.label, 0)


def prefer_second(first: DeliverableLabel, second: DeliverableLabel) -> bool:
    """True only when ``second`` is strictly better than ``first``: a tie keeps the first
    (decision 384(3): the generation candidate wins ties)."""

    return label_rank(second) > label_rank(first)


def demote_unbound(label: DeliverableLabel, reasons: tuple[str, ...]) -> DeliverableLabel:
    """A label read from another service's record, with ``passed`` taken away: the caller's
    own pass gate is the only thing that may keep a pass, so a record's claim never does."""

    if not label.is_pass:
        return label
    return DeliverableLabel(LABEL_UNVERIFIED, bounded_reasons((REASON_PASS_NOT_BOUND,), reasons))


__all__ = [
    "BEST_EFFORT_TOKENS",
    "DELIVERABLE_LABELS",
    "HEADER_REASON_CODES",
    "HEADER_SHA256",
    "HEADER_STATUS",
    "HEADER_UNMET_REQUIREMENTS",
    "HEADER_UNMET_TRUNCATED",
    "LABEL_AWAITING_REVIEW",
    "LABEL_NOT_EDITED",
    "LABEL_NOT_MET",
    "LABEL_PASSED",
    "LABEL_UNVERIFIED",
    "MAX_HEADER_VALUE_BYTES",
    "MAX_REASON_CODES",
    "MAX_UNMET_REQUIREMENTS",
    "NO_VERDICT_JOB_STATES",
    "REASON_AWAITING_SELECTION",
    "REASON_CANDIDATE_REPORT_UNREADABLE",
    "REASON_COMPLETED_WITH_DEFECTS",
    "REASON_COMPOSITE_NOT_CERTIFIED",
    "REASON_EDITOR_MASK_REQUIRED",
    "REASON_INTERPRETATION_UNCONFIRMED",
    "REASON_MASK_FREE_BEST_EFFORT",
    "REASON_OUT_OF_REGION_DROPPED",
    "REASON_PASS_GATE_NOT_MET",
    "REASON_PASS_NOT_BOUND",
    "REASON_PLANNER_UNTRUSTED",
    "REASON_REASONS_TRUNCATED",
    "REASON_REASON_NOT_RECORDED",
    "REASON_REQUEST_AMBIGUOUS",
    "REASON_TOKEN",
    "REASON_UNMET_LIST_TRUNCATED",
    "REASON_UNMET_LIST_UNAVAILABLE",
    "REASON_USER_MASK_BEST_EFFORT",
    "REASON_VERIFIER_VIOLATION_UNPLANNED",
    "REQUIREMENT_ID",
    "SELECTION_TIE_GENERATION_WINS",
    "SHA256_HEX",
    "UNPLANNED_DISPATCH_TOKENS",
    "DeliverableLabel",
    "DeliverableLabelName",
    "EditLabelState",
    "GenerationLabelState",
    "bounded_reasons",
    "demote_unbound",
    "edit_label_for",
    "failed_generation_record",
    "generation_label_for",
    "header_unmet_ids",
    "label_rank",
    "prefer_second",
]
