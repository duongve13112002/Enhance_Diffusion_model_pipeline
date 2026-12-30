"""Fully automatic correction mode: the human-exit allowlist, ranking and disposition record.

``correction.review.mode: automatic`` means no job may stop in, or end in, a state that
needs a human (R-070, R-074). Every former human exit maps to exactly one outcome in
``AUTOMATIC_GATES``; a gate that is not in the table cannot settle an automatic job.

- ``PROCEED``: the plan-review and route-authorization steps continue automatically.
- ``UNVERIFIED_ELSE_TERMINAL``: the best retained candidate ends ``completed_unverified``
  with every reason code (R-072); with no retained candidate the job ends ``failed`` with a
  precise reason (G37, a reached job or candidate deadline, times out instead, R-205). An
  ambiguous outcome is never retried, so it can never double-dispatch.
- ``TERMINAL``: a pre-candidate gate ends ``failed`` with a gate-specific reason.
- ``HARD_REFUSAL``: permission, capability, rights and pixel-integrity failures stay refusals.
  A pixel-integrity gate with ``raw_delivery`` (G15, G21) delivers the raw editor candidate of
  the attempt that failed, labelled unverified with ``composite_not_certified`` (never the
  composite, never a pass), when the caller names that attempt and the store can serve it;
  otherwise it stays the refusal. Permission and rights gates never deliver (decision 376a).
  G39 (a plan-less best-effort edit, B3b-2) delivers the one candidate it names, labelled
  unverified with its best-effort token, unranked and never a pass; with none it is a refusal.
- G40 (decision 1048) is the planning-incomplete edit dispatch: an ``UNVERIFIED_ELSE_TERMINAL``
  gate whose candidate is never a pass.

This module never grants authority: it only chooses among already-retained candidates and
records why. Relation, plural, placement, final-count and protected-evidence attestations
are never produced here (see ``correction_review_operator.register_automatic_plan``).
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import unicodedata
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum
from typing import Any, Final

from image_correction.correction_jobs import (
    CandidateAttemptRecord,
    CorrectionArtifactKind,
    CorrectionJobConflictError,
    CorrectionJobState,
    CorrectionJobStore,
    CorrectionJobStoreError,
    DurableCorrectionJob,
)
from image_correction.deliverable_label import (
    REASON_COMPOSITE_NOT_CERTIFIED,
    UNPLANNED_DISPATCH_TOKENS,
)
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, JsonDepthError, loads_bounded
from image_correction.requirement_ledger import (
    CLARIFICATION_NONE,
    CLARIFICATION_USABLE,
    question_text_is_safe,
)

_LOGGER = logging.getLogger(__name__)

# Protocol-bound: the actor identity recorded on every automatically minted authorization
# and disposition. The human operator path refuses this value, so a person cannot use it.
AUTOMATIC_REVIEWER_ID: Final = "automatic-mode"
# Protocol-bound: no human reviewer or authorization id may start with this, so a person
# can never mimic an automatically minted grant (authorization ids are ``auto-<digest>``).
AUTOMATIC_REVIEWER_PREFIX: Final = "auto-"
AUTOMATIC_DISPOSITION_SCHEMA: Final = "correction-automatic-disposition-v1"
AUTOMATIC_DISPOSITION_MEDIA_TYPE: Final = (
    "application/vnd.image-correction.automatic-disposition+json;version=1"
)
AUTOMATIC_AUTHORIZATION_SCHEMA: Final = "correction-automatic-authorization-v1"

# Protocol-bound job reason codes introduced by automatic mode (pattern-checked by the store).
AUTOMATIC_AUTHORIZED = "candidate_auto_authorized"
AUTOMATIC_AUTHORIZER_UNAVAILABLE = "automatic_authorizer_unavailable"
AUTOMATIC_AUTHORIZATION_REFUSED = "automatic_authorization_refused"
AUTOMATIC_PROTECTED_EVIDENCE_UNATTESTED = "automatic_protected_evidence_unattested"
AUTOMATIC_PLURAL_APPROVAL_UNAVAILABLE = "automatic_plural_approval_unavailable"
AUTOMATIC_SAM_NO_CANDIDATES = "automatic_sam_no_candidates"
AUTOMATIC_SAM_SELECTION_AMBIGUOUS = "automatic_sam_selection_ambiguous"
AUTOMATIC_SAM_REVIEW_REQUIRED = "automatic_sam_review_required"
AUTOMATIC_PLACEMENT_UNAVAILABLE = "automatic_placement_attestation_unavailable"
AUTOMATIC_ADD_PARENT_UNAVAILABLE = "placement_attestation_unavailable_automatic"
AUTOMATIC_RELATION_UNAVAILABLE = "automatic_relation_approval_unavailable"
GLOBAL_STRUCTURE_CHECK_UNQUALIFIED = "global_structure_check_unqualified"
MANDATORY_REQUIREMENT_VIOLATED = "mandatory_requirement_violated"
PRESERVATION_CHECK_FAILED = "preservation_check_failed"
AUTOMATIC_NOT_ATTEMPTED = "automatic_authorization_not_attempted"
AUTOMATIC_REVIEWED_FORK_UNAVAILABLE = "automatic_reviewed_fork_unavailable"
CANDIDATE_NOT_DELIVERABLE = "candidate_not_deliverable"
# Protocol-bound: reason codes of a partial-result delivery (decision 321(3)).
PARTIAL_RESULT_DELIVERED = "partial_result_delivered"
PARTIAL_RESULT_NOTHING_VERIFIED = "partial_result_nothing_verified"
PARTIAL_RESULT_SCHEMA: Final = "correction-partial-result-v1"
# Protocol-bound identity of the stored planner question (R-260) and its wire version.
CLARIFICATION_SCHEMA: Final = "correction-clarification-v1"
CLARIFICATION_MEDIA_TYPE: Final = "application/vnd.image-correction.clarification+json;version=1"
CLARIFICATION_WIRE_VERSION: Final = "1"
# Safety-bound: a stored question larger than this is unreadable (the configured limit is in
# characters and far below it).
_MAX_CLARIFICATION_BYTES: Final = 32 * 1024
# Protocol-bound: the human path's own stop codes, reused so every mode reports them alike.
CANCELLATION_ACKNOWLEDGED = "cancellation_acknowledged"
JOB_DEADLINE_EXCEEDED = "job_deadline_exceeded"
# Safety-bound: ETag-race re-reads of one settlement before the conflict is surfaced.
_MAX_SETTLE_ATTEMPTS: Final = 3

# Safety-bound: a stored report larger than this cannot be ranked (it is excluded).
_MAX_REPORT_BYTES: Final = 8 * 1024 * 1024


class AutomaticReviewError(RuntimeError):
    """An automatic exit was requested for a job or gate it cannot settle."""


class GateOutcome(StrEnum):
    PROCEED = "proceed"
    UNVERIFIED_ELSE_TERMINAL = "unverified_else_terminal"
    TERMINAL = "terminal"
    HARD_REFUSAL = "hard_refusal"


@dataclass(frozen=True, slots=True)
class AutomaticGate:
    """One former human exit and its single automatic disposition."""

    gate_id: str
    outcome: GateOutcome
    description: str
    # A deadline gate with no deliverable candidate ends TIMED_OUT with the caller's reason
    # (R-205); every other gate times out only on an already expired job deadline.
    deadline: bool = False
    # A hard refusal that still delivers the raw candidate it names (composite gates only).
    raw_delivery: bool = False
    # A hard refusal that delivers the plan-less best-effort candidate it names (G39 only).
    best_effort: bool = False
    # The gate may deliver the one unranked plan-less candidate it is given (G40 only).
    unplanned: bool = False


def _gates(*items: AutomaticGate) -> Mapping[str, AutomaticGate]:
    table = {item.gate_id: item for item in items}
    if len(table) != len(items):
        raise ValueError("automatic gate identifiers must be unique")
    return table


# The allowlist invariant (PM rule 1). A job-exit site names its gate; an unknown gate is a
# programming error, never an implicit human pause.
AUTOMATIC_GATES: Final[Mapping[str, AutomaticGate]] = _gates(
    AutomaticGate("G01", GateOutcome.TERMINAL, "planner stopped for review"),
    AutomaticGate("G02", GateOutcome.TERMINAL, "ADD parent needs a human placement attestation"),
    AutomaticGate("G03", GateOutcome.PROCEED, "plan review step; authorization is minted"),
    AutomaticGate("G04", GateOutcome.TERMINAL, "planning outcome ambiguous"),
    AutomaticGate("G05", GateOutcome.UNVERIFIED_ELSE_TERMINAL, "background task failure"),
    AutomaticGate("G06", GateOutcome.UNVERIFIED_ELSE_TERMINAL, "cancellation cleanup failed"),
    AutomaticGate("G07", GateOutcome.UNVERIFIED_ELSE_TERMINAL, "candidate run raised"),
    AutomaticGate("G08", GateOutcome.UNVERIFIED_ELSE_TERMINAL, "restart after ambiguous work"),
    AutomaticGate("G09", GateOutcome.UNVERIFIED_ELSE_TERMINAL, "route authorization missing"),
    AutomaticGate("G10", GateOutcome.UNVERIFIED_ELSE_TERMINAL, "routes exhausted at start"),
    AutomaticGate("G11", GateOutcome.UNVERIFIED_ELSE_TERMINAL, "capability probe raised"),
    AutomaticGate("G12", GateOutcome.UNVERIFIED_ELSE_TERMINAL, "last route unsupported"),
    AutomaticGate("G13", GateOutcome.UNVERIFIED_ELSE_TERMINAL, "cleanup failed after attempt"),
    AutomaticGate("G14", GateOutcome.UNVERIFIED_ELSE_TERMINAL, "candidate outcome ambiguous"),
    AutomaticGate(
        "G15", GateOutcome.HARD_REFUSAL, "composite evidence not persisted", raw_delivery=True
    ),
    AutomaticGate("G16", GateOutcome.UNVERIFIED_ELSE_TERMINAL, "relation envelope candidate"),
    AutomaticGate("G17", GateOutcome.UNVERIFIED_ELSE_TERMINAL, "final count not attested"),
    AutomaticGate("G18", GateOutcome.UNVERIFIED_ELSE_TERMINAL, "global structure not passed"),
    AutomaticGate("G19", GateOutcome.UNVERIFIED_ELSE_TERMINAL, "global evidence unbound"),
    AutomaticGate("G20", GateOutcome.UNVERIFIED_ELSE_TERMINAL, "global pass unqualified"),
    AutomaticGate(
        "G21", GateOutcome.HARD_REFUSAL, "composite evidence not provable", raw_delivery=True
    ),
    AutomaticGate("G22", GateOutcome.UNVERIFIED_ELSE_TERMINAL, "candidate not auto-passable"),
    AutomaticGate("G23", GateOutcome.UNVERIFIED_ELSE_TERMINAL, "outcome not retry-safe"),
    AutomaticGate("G24", GateOutcome.UNVERIFIED_ELSE_TERMINAL, "empty reviewed mask no-op"),
    AutomaticGate("G25", GateOutcome.UNVERIFIED_ELSE_TERMINAL, "routes exhausted after gate"),
    AutomaticGate("G26", GateOutcome.UNVERIFIED_ELSE_TERMINAL, "legacy candidate review pause"),
    AutomaticGate("G27", GateOutcome.PROCEED, "legacy resting plan or route authorization"),
    AutomaticGate("G28", GateOutcome.TERMINAL, "protected evidence unattested"),
    AutomaticGate("G29", GateOutcome.TERMINAL, "plural approval unavailable"),
    AutomaticGate("G30", GateOutcome.TERMINAL, "SAM candidate selection not unique"),
    AutomaticGate("G31", GateOutcome.TERMINAL, "placement authority unavailable"),
    AutomaticGate("G32", GateOutcome.TERMINAL, "relation approval unavailable"),
    AutomaticGate("G33", GateOutcome.PROCEED, "global regions approved by the registry recipe"),
    AutomaticGate("G34", GateOutcome.HARD_REFUSAL, "permission, capability or rights refusal"),
    AutomaticGate("G35", GateOutcome.TERMINAL, "automatic authorizer unavailable"),
    AutomaticGate("G36", GateOutcome.TERMINAL, "automatic authorization could not be minted"),
    AutomaticGate(
        "G37", GateOutcome.UNVERIFIED_ELSE_TERMINAL, "job or candidate deadline reached", True
    ),
    AutomaticGate("G38", GateOutcome.UNVERIFIED_ELSE_TERMINAL, "editor-placed exterior unproven"),
    AutomaticGate(
        "G39", GateOutcome.HARD_REFUSAL, "best-effort edit without a trusted plan", best_effort=True
    ),
    # Decision 1048: an edit stopped in planning reached the editor once (``planning_dispatch``);
    # its candidate is never a pass, and with none the job ends failed with the editor's reason.
    # A path B candidate has no plan, so no verifier check can rank it: the gate delivers only the
    # one attempt it is given (``unplanned_ordinal``), never another.
    AutomaticGate(
        "G40",
        GateOutcome.UNVERIFIED_ELSE_TERMINAL,
        "planning-incomplete edit dispatch",
        unplanned=True,
    ),
)


class AutomaticRefusal(Exception):  # noqa: N818 - a disposition carrier, not a failure type
    """The automatic authorizer refused a plan before any candidate existed.

    ``gate_id`` selects the allowlist outcome (a terminal non-success or a hard refusal)
    and ``reason_code`` is the precise, gate-specific job reason. ``detail`` holds the
    numbers behind the refusal (never user text); it is not part of the reason code.
    """

    def __init__(self, gate_id: str, reason_code: str, detail: str = "") -> None:
        super().__init__(f"{reason_code}: {detail}" if detail else reason_code)
        gate = AUTOMATIC_GATES.get(gate_id)
        if gate is None or gate.outcome is GateOutcome.PROCEED:
            raise ValueError("automatic refusal gate is invalid")
        self.gate_id = gate_id
        self.reason_code = reason_code
        self.detail = detail


@dataclass(frozen=True, slots=True)
class AutomaticAuthorizationResult:
    """The per-route authorizations one automatic mint registered, in route order."""

    authorization_ids: tuple[str, ...]
    service_ids: tuple[str, ...]
    capability_ids: tuple[str, ...]
    scope_expires_at: str
    # R-192: the deployment owner's protected-evidence declaration and the config hash it
    # was read from travel with every grant, so the evidence shows what was attested.
    protected_evidence: str
    config_sha256: str

    def __post_init__(self) -> None:
        if (
            not self.authorization_ids
            or len(self.authorization_ids) != len(self.service_ids)
            or len(self.authorization_ids) != len(self.capability_ids)
            or not self.protected_evidence
            or not self.config_sha256
        ):
            raise ValueError("automatic authorization result is inconsistent")

    def scope(self) -> dict[str, object]:
        return {
            "schema": AUTOMATIC_AUTHORIZATION_SCHEMA,
            "authorized_by": AUTOMATIC_REVIEWER_ID,
            "scope_expires_at": self.scope_expires_at,
            "protected_evidence": self.protected_evidence,
            "config_sha256": self.config_sha256,
            "routes": [
                {"authorization_id": a, "service_id": s, "capability_id": c}
                for a, s, c in zip(
                    self.authorization_ids, self.service_ids, self.capability_ids, strict=True
                )
            ],
        }


def automatic_grant_expiry(destination_expiry: datetime | None, deadline_at: datetime) -> datetime:
    """The stored expiry of an automatic grant: destination rights or the job deadline,
    whichever ends first (R-189). Registration and re-validation share this one rule."""

    if destination_expiry is None:
        return deadline_at
    return min(destination_expiry, deadline_at)


# Safety-bound: character categories that render as nothing or combine with a neighbour.
_INVISIBLE_CATEGORIES: Final = frozenset({"Cf", "Cc", "Cs", "Co", "Cn", "Mn", "Me"})
_DASH_CATEGORY: Final = "Pd"
_MINUS_SIGN: Final = chr(0x2212)


def _reserved_skeleton(value: str) -> str:
    """The folded form two visually identical identities share.

    NFKC first (width, ligature and mathematical variants), then case folding, then NFKD so
    accents separate, then every format, control, private, unassigned and combining
    character is dropped and every dash-like character is mapped to ``-``. No confusable
    letter is mapped; a non-ASCII identity is refused separately (see below). The result is
    compared with the reserved namespace only.
    """

    decomposed = unicodedata.normalize("NFKD", unicodedata.normalize("NFKC", value).casefold())
    kept: list[str] = []
    for char in decomposed:
        category = unicodedata.category(char)
        if category in _INVISIBLE_CATEGORIES:
            continue
        if category == _DASH_CATEGORY or char == _MINUS_SIGN:
            kept.append("-")
        else:
            kept.append(char)
    return "".join(kept).strip()


def is_reserved_reviewer_id(value: str) -> bool:
    """Whether a human-supplied identity collides with the automatic namespace.

    Allowlist: an identity that is not pure ASCII after NFKC is reserved (refused), because
    every stored identity is ASCII-only (the durable store's identifier grammar), so no
    non-ASCII spelling can be a legitimate human id and no lookalike table has to be
    complete. An ASCII identity is compared on the folded skeleton, so a width-, case-,
    whitespace-, control-character- or accent-free variant of a reserved spelling is
    reserved too (fail closed).
    """

    if not unicodedata.normalize("NFKC", value).isascii():
        return True
    skeleton = _reserved_skeleton(value)
    return skeleton == AUTOMATIC_REVIEWER_ID or skeleton.startswith(AUTOMATIC_REVIEWER_PREFIX)


# Protocol-bound: the durable store's reason-code grammar.
_REASON: Final = re.compile(r"^[a-z][a-z0-9_.:-]{0,127}$")
# Protocol-bound fallback when a refusal code from a lower layer is not storable.
_FALLBACK_REASON: Final = "candidate_outcome_not_retry_safe"


def _reason(value: str) -> str:
    if not isinstance(value, str) or not _REASON.fullmatch(value):
        return _FALLBACK_REASON
    return value


@dataclass(frozen=True, slots=True)
class CandidateRanking:
    """The inputs that ordered one retained candidate (PM rule 4, decision 195).

    ``requirements_*`` count every applicable check for the record; ``mandatory_*`` count
    only the checks the frozen registries mark mandatory, and they alone rank and define
    the defect reasons. A failed optional preservation goal is recorded, never a defect.
    """

    ordinal: int
    service_id: str
    pipeline_status: str
    requirements_total: int
    requirements_satisfied: int
    requirements_violated: int
    requirements_unverifiable: int
    mandatory_total: int
    mandatory_satisfied: int
    mandatory_violated: int
    mandatory_unverifiable: int
    preservation_failed: int
    mandatory_preservation_failed: int
    preservation_unverifiable: int
    outside_support_change_ratio: float | None
    candidate_sha256: str | None
    result_artifact_id: str
    result_sha256: str
    violated_requirement_ids: tuple[str, ...]
    failed_preservation_ids: tuple[str, ...]
    verifier: Mapping[str, object] | None
    # Check order, applicable checks only; they back the partial-result label.
    satisfied_requirement_ids: tuple[str, ...] = ()
    unmet_requirement_ids: tuple[str, ...] = ()
    unmet_preservation_ids: tuple[str, ...] = ()

    @property
    def satisfied_fraction(self) -> float:
        """The share of mandatory checks satisfied; zero when none is mandatory."""
        if self.mandatory_total == 0:
            return 0.0
        return self.mandatory_satisfied / self.mandatory_total

    @property
    def sort_key(self) -> tuple[int, float, float, int]:
        # Rank 1: most satisfied mandatory checks (count, then fraction). Rank 2: smallest
        # outside-support drift; an unmeasured drift ranks last. Tie-break: earliest ordinal.
        drift = (
            math.inf
            if self.outside_support_change_ratio is None
            else self.outside_support_change_ratio
        )
        return (-self.mandatory_satisfied, -self.satisfied_fraction, drift, self.ordinal)

    @property
    def defect_reasons(self) -> tuple[str, ...]:
        reasons: list[str] = []
        if self.mandatory_violated:
            reasons.append(MANDATORY_REQUIREMENT_VIOLATED)
        if self.mandatory_preservation_failed:
            reasons.append(PRESERVATION_CHECK_FAILED)
        return tuple(reasons)

    def record(self) -> dict[str, object]:
        return {
            "ordinal": self.ordinal,
            "service_id": self.service_id,
            "pipeline_status": self.pipeline_status,
            "requirements_total": self.requirements_total,
            "requirements_satisfied": self.requirements_satisfied,
            "requirements_violated": self.requirements_violated,
            "requirements_unverifiable": self.requirements_unverifiable,
            "mandatory_total": self.mandatory_total,
            "mandatory_satisfied": self.mandatory_satisfied,
            "mandatory_violated": self.mandatory_violated,
            "mandatory_unverifiable": self.mandatory_unverifiable,
            "satisfied_fraction": self.satisfied_fraction,
            "preservation_failed": self.preservation_failed,
            "mandatory_preservation_failed": self.mandatory_preservation_failed,
            "preservation_unverifiable": self.preservation_unverifiable,
            "outside_support_change_ratio": self.outside_support_change_ratio,
            "candidate_sha256": self.candidate_sha256,
            "result_artifact_id": self.result_artifact_id,
            "result_sha256": self.result_sha256,
            "violated_requirement_ids": list(self.violated_requirement_ids),
            "failed_preservation_ids": list(self.failed_preservation_ids),
            "satisfied_requirement_ids": list(self.satisfied_requirement_ids),
            "unmet_requirement_ids": list(self.unmet_requirement_ids),
            "unmet_preservation_ids": list(self.unmet_preservation_ids),
        }


def _as_dict(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _ids(items: Iterable[object], status: str) -> tuple[str, ...]:
    found: list[str] = []
    for item in items:
        entry = _as_dict(item)
        if entry.get("status") == status:
            identifier = entry.get("requirement_id", entry.get("preservation_id"))
            if isinstance(identifier, str):
                found.append(identifier)
    return tuple(found)


def _verifier_record(visual: dict[str, Any]) -> Mapping[str, object] | None:
    """Record the planner-verifier relation (decision 196); None when it is not provable."""
    from image_correction.verification_contracts import VerificationProvenance

    raw = _as_dict(visual.get("provenance"))
    if not raw:
        return None
    try:
        provenance = VerificationProvenance.model_validate(raw)
    except (ValueError, TypeError):
        return None
    return {
        "independence_scope": provenance.independence_scope,
        "relation": provenance.relation,
        "trusted": provenance.is_trusted_verifier,
        "independent_from_planner": provenance.is_independent_from_planner,
        "evidence_source": provenance.evidence_source.value,
        "verifier_provider_id": provenance.verifier_provider_id,
        "verifier_model_id": provenance.verifier_model_id,
        "planner_provider_id": provenance.planner_provider_id,
        "planner_model_id": provenance.planner_model_id,
    }


def _delivered_hash(summary: dict[str, Any]) -> str | None:
    if summary.get("keep_unchanged") is not None:
        final = _as_dict(summary["keep_unchanged"]).get("final_sha256")
        return final if isinstance(final, str) else None
    composite = _as_dict(summary.get("composite"))
    if composite:
        digest = _as_dict(composite.get("provenance")).get("final_sha256")
        return digest if isinstance(digest, str) else None
    digest = _as_dict(summary.get("candidate")).get("sha256")
    return digest if isinstance(digest, str) else None


def _frozen_flags(
    summary: dict[str, Any],
    checks: list[dict[str, Any]],
    preservation: list[dict[str, Any]],
) -> tuple[frozenset[str], frozenset[str], frozenset[str]]:
    """Mandatory requirement ids, mandatory preservation ids and applicable requirement ids.

    The flags are the frozen registries the attempt was gated against, stored in the
    hash-bound report. A report without them, or whose checks do not cover exactly those
    registries, cannot be ranked (it is excluded, never guessed).
    """
    from image_correction.verification_contracts import VerificationValidationContext

    raw = summary.get("frozen_registries")
    if not isinstance(raw, dict):
        raise AutomaticReviewError("candidate report lacks its frozen registries")
    try:
        registries = VerificationValidationContext.model_validate(raw)
    except (ValueError, TypeError) as error:
        raise AutomaticReviewError("candidate report frozen registries are invalid") from error
    requirement_ids = [str(item.get("requirement_id")) for item in checks]
    preservation_ids = [str(item.get("preservation_id")) for item in preservation]
    if (
        len(requirement_ids) != len(set(requirement_ids))
        or len(preservation_ids) != len(set(preservation_ids))
        or set(requirement_ids) != {item.requirement_id for item in registries.requirements}
        or set(preservation_ids) != {item.preservation_id for item in registries.preservation_goals}
    ):
        raise AutomaticReviewError("candidate checks do not cover the frozen registries")
    applicable = frozenset(
        item.requirement_id for item in registries.requirements if item.applicable
    )
    # T-PLACE-NA: a row the placer left open is applicable and may read not_applicable; the
    # ranking still counts it as unmet (only the placement judge accepts such a verdict).
    open_ids = frozenset(
        item.requirement_id for item in registries.requirements if item.placer_not_applicable
    )
    if any(
        (item.get("status") == "not_applicable") == (str(item.get("requirement_id")) in applicable)
        and str(item.get("requirement_id")) not in open_ids
        for item in checks
    ):
        raise AutomaticReviewError("candidate check applicability differs from the registry")
    return (
        frozenset(
            item.requirement_id
            for item in registries.requirements
            if item.mandatory and item.applicable
        ),
        frozenset(item.preservation_id for item in registries.preservation_goals if item.mandatory),
        applicable,
    )


def _bound_report(store: CorrectionJobStore, record: CandidateAttemptRecord) -> dict[str, Any]:
    """The attempt's hash-bound stored report; raises on any mismatch."""
    report = store.read_artifact(record.result_artifact_id)
    if (
        len(report) > _MAX_REPORT_BYTES
        or hashlib.sha256(report).hexdigest() != record.result_sha256
    ):
        raise AutomaticReviewError("candidate report is not hash-bound")
    try:
        summary = loads_bounded(report, max_depth=MAX_STORED_JSON_DEPTH)
    except (JsonDepthError, ValueError) as error:
        raise AutomaticReviewError("candidate report is not parseable") from error
    if not isinstance(summary, dict) or summary.get("job_id") != record.job_id:
        raise AutomaticReviewError("candidate report identity mismatch")
    return summary


def _measured_drift(summary: dict[str, Any]) -> float | None:
    """The outside-support change ratio the technical verifier measured, or None."""
    metrics = _as_dict(_as_dict(summary.get("technical_report")).get("pixel_metrics"))
    value = metrics.get("outside_support_change_ratio")
    return (
        float(value)
        if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
        else None
    )


def read_ranking(store: CorrectionJobStore, record: CandidateAttemptRecord) -> CandidateRanking:
    """Derive ranking inputs from the hash-bound stored report; raises on any mismatch."""
    summary = _bound_report(store, record)
    visual = _as_dict(summary.get("visual_report"))
    payload = _as_dict(visual.get("payload"))
    checks = [item for item in payload.get("checks", ()) if isinstance(item, dict)]
    preservation = [
        item for item in payload.get("preservation_checks", ()) if isinstance(item, dict)
    ]
    mandatory_requirements, mandatory_preservation, applicable_ids = _frozen_flags(
        summary, checks, preservation
    )
    applicable = [item for item in checks if item.get("requirement_id") in applicable_ids]
    mandatory_checks = [
        item for item in applicable if item.get("requirement_id") in mandatory_requirements
    ]
    violated = _ids(applicable, "violated")
    failed_preservation = _ids(preservation, "failed")
    return CandidateRanking(
        ordinal=record.ordinal,
        service_id=record.service_id,
        pipeline_status=record.pipeline_status,
        requirements_total=len(applicable),
        requirements_satisfied=sum(item.get("status") == "satisfied" for item in applicable),
        requirements_violated=len(violated),
        requirements_unverifiable=sum(item.get("status") == "unverifiable" for item in applicable),
        mandatory_total=len(mandatory_checks),
        mandatory_satisfied=sum(item.get("status") == "satisfied" for item in mandatory_checks),
        mandatory_violated=len(_ids(mandatory_checks, "violated")),
        mandatory_unverifiable=sum(
            item.get("status") == "unverifiable" for item in mandatory_checks
        ),
        preservation_failed=len(failed_preservation),
        mandatory_preservation_failed=len(
            [item for item in failed_preservation if item in mandatory_preservation]
        ),
        preservation_unverifiable=sum(
            item.get("status") == "unverifiable" for item in preservation
        ),
        outside_support_change_ratio=_measured_drift(summary),
        candidate_sha256=_delivered_hash(summary),
        result_artifact_id=record.result_artifact_id,
        result_sha256=record.result_sha256,
        violated_requirement_ids=violated,
        failed_preservation_ids=failed_preservation,
        verifier=_verifier_record(visual) if visual else None,
        satisfied_requirement_ids=_ids(applicable, "satisfied"),
        unmet_requirement_ids=tuple(
            str(item["requirement_id"])
            for item in applicable
            if item.get("status") != "satisfied" and isinstance(item.get("requirement_id"), str)
        ),
        unmet_preservation_ids=tuple(
            str(item["preservation_id"])
            for item in preservation
            if item.get("status") != "passed" and isinstance(item.get("preservation_id"), str)
        ),
    )


@dataclass(frozen=True, slots=True)
class RankedPool:
    ranked: tuple[CandidateRanking, ...]
    excluded: tuple[tuple[int, str], ...]

    @property
    def best(self) -> CandidateRanking | None:
        return self.ranked[0] if self.ranked else None


def rank_candidates(
    store: CorrectionJobStore,
    job_id: str,
    *,
    integrity_check: Callable[[CandidateAttemptRecord], bool] | None = None,
    exclude_ordinals: frozenset[int] = frozenset(),
) -> RankedPool:
    """Rank returnable candidates; technical failures and ineligible routes are excluded."""
    ranked: list[CandidateRanking] = []
    excluded: list[tuple[int, str]] = []
    for record in store.candidates_for_job(job_id):
        if record.ordinal in exclude_ordinals:
            excluded.append((record.ordinal, "excluded_by_gate"))
        elif not record.reviewable:
            excluded.append((record.ordinal, "technical_failure_or_not_reviewable"))
        elif not record.production_eligible or record.evaluation_only:
            excluded.append((record.ordinal, "route_not_production_eligible"))
        elif integrity_check is not None and not integrity_check(record):
            excluded.append((record.ordinal, "durable_integrity_unproven"))
        else:
            try:
                ranked.append(read_ranking(store, record))
            except (AutomaticReviewError, CorrectionJobStoreError, OSError, ValueError, TypeError):
                excluded.append((record.ordinal, "report_unverified"))
    ranked.sort(key=lambda item: item.sort_key)
    return RankedPool(tuple(ranked), tuple(sorted(excluded)))


def _canonical(value: object) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


def write_disposition(
    store: CorrectionJobStore,
    job: DurableCorrectionJob,
    *,
    gate_id: str,
    outcome: str,
    pool: RankedPool | None,
    delivered: CandidateRanking | None,
    reason_codes: tuple[str, ...],
    passed_automated_checks: bool,
    partial_result: Mapping[str, object] | None = None,
    placement_verification: Mapping[str, object] | None = None,
    count_verification: Mapping[str, object] | None = None,
) -> None:
    """Persist the R-075 false-pass record for a settled automatic job.

    The terminal transition is already committed when this runs. A failure here cannot
    change the outcome (an unverified or failed state is never a pass), so it is logged
    with the class only and the settled job stands.
    """
    if passed_automated_checks and job.state is not CorrectionJobState.COMPLETED:
        raise AutomaticReviewError("only a completed job can carry a pass")
    if partial_result is not None and (
        passed_automated_checks or job.state is not CorrectionJobState.COMPLETED_UNVERIFIED
    ):
        # Decision 321(3): a partial result is delivered unverified and is never a pass.
        raise AutomaticReviewError("a partial result is never a pass")
    record: dict[str, object] = {
        "schema": AUTOMATIC_DISPOSITION_SCHEMA,
        "job_id": job.job_id,
        "review_mode": "automatic",
        "gate_id": gate_id,
        "outcome": outcome,
        "terminal_state": job.state.value,
        "passed_automated_checks": passed_automated_checks,
        "job_reason_code": job.reason_code,
        "reason_codes": list(reason_codes),
        "candidate_index": job.candidate_index,
        "delivered_candidate": None if delivered is None else delivered.record(),
        "verifier_relation": None if delivered is None else delivered.verifier,
        "ranking": [] if pool is None else [item.record() for item in pool.ranked],
        "excluded": [] if pool is None else [list(item) for item in pool.excluded],
        "defect_reasons": [] if delivered is None else list(delivered.defect_reasons),
    }
    if partial_result is not None:
        record["partial_result"] = dict(partial_result)
    if placement_verification is not None:
        # Decision 502: omitted unless an automatic placement passed, so other records keep
        # their bytes; only a pass can carry it.
        if not passed_automated_checks:
            raise AutomaticReviewError("a placement verification belongs to a pass")
        record["placement_verification"] = dict(placement_verification)
    if count_verification is not None:
        if not passed_automated_checks:
            raise AutomaticReviewError("a qualified final count belongs to a pass")
        record["count_verification"] = dict(count_verification)
    try:
        store.add_artifact(
            job.job_id,
            CorrectionArtifactKind.AUTOMATIC_DISPOSITION,
            AUTOMATIC_DISPOSITION_MEDIA_TYPE,
            _canonical(record),
        )
    except (CorrectionJobStoreError, OSError, ValueError, TypeError) as error:
        _LOGGER.error(
            "automatic_disposition_not_recorded",
            extra={"exception_class": type(error).__name__, "gate_id": gate_id},
        )


def _unique(codes: Iterable[str]) -> tuple[str, ...]:
    seen: dict[str, None] = {}
    for code in codes:
        seen.setdefault(_reason(code))
    return tuple(seen)


def partial_result_requested(store: CorrectionJobStore, job_id: str) -> bool:
    """Whether the stored request asked for a partial result; unreadable means it did not."""
    try:
        records = [
            item
            for item in store.artifacts_for_job(job_id)
            if item.kind is CorrectionArtifactKind.REQUEST
        ]
        if not records:
            return False
        request = loads_bounded(
            store.read_artifact(records[-1].artifact_id), max_depth=MAX_STORED_JSON_DEPTH
        )
    except (CorrectionJobStoreError, OSError, ValueError, TypeError):
        return False
    policy = _as_dict(request).get("policy")
    return _as_dict(policy).get("allow_partial_result") is True


def partial_result_record(
    best: CandidateRanking, reason_codes: tuple[str, ...]
) -> dict[str, object]:
    """The labelled partial result of one delivered candidate (decision 321(3)).

    Only a candidate read by a trusted verifier has a verified part; otherwise nothing it
    reports as satisfied counts and every applicable requirement is listed unmet. The
    record never carries a pass: ``passed`` is the constant false.
    """
    trusted = best.verifier is not None and best.verifier.get("trusted") is True
    verified = best.satisfied_requirement_ids if trusted else ()
    unmet = best.unmet_requirement_ids + (() if trusted else best.satisfied_requirement_ids)
    return {
        "schema": PARTIAL_RESULT_SCHEMA,
        "label": "partial" if verified else "nothing_verified",
        "passed": False,
        "candidate_sha256": best.candidate_sha256,
        "verified_requirement_ids": list(verified),
        "unmet_requirement_ids": list(unmet),
        "unmet_preservation_ids": list(best.unmet_preservation_ids),
        "reason_codes": list(reason_codes),
    }


def read_partial_result(
    store: CorrectionJobStore, job: DurableCorrectionJob
) -> dict[str, Any] | None:
    """The partial-result record of a settled job, or None (fail closed on any mismatch)."""
    if job.state is not CorrectionJobState.COMPLETED_UNVERIFIED:
        return None
    try:
        records = [
            item
            for item in store.artifacts_for_job(job.job_id)
            if item.kind is CorrectionArtifactKind.AUTOMATIC_DISPOSITION
        ]
        if not records:
            return None
        document = _as_dict(
            loads_bounded(
                store.read_artifact(records[-1].artifact_id), max_depth=MAX_STORED_JSON_DEPTH
            )
        )
    except (CorrectionJobStoreError, OSError, ValueError, TypeError):
        return None
    partial = document.get("partial_result")
    if (
        document.get("schema") != AUTOMATIC_DISPOSITION_SCHEMA
        or document.get("job_id") != job.job_id
        or document.get("passed_automated_checks") is not False
        or not isinstance(partial, dict)
        or partial.get("schema") != PARTIAL_RESULT_SCHEMA
        or partial.get("passed") is not False
    ):
        return None
    return partial


def write_clarification(
    store: CorrectionJobStore, job_id: str, *, interpretation: str, question: str
) -> None:
    """Persist the planner's question once, before the job settles (R-260).

    Unlike the disposition, a failure here is not swallowed: the question is the result of a
    ``request_ambiguous`` job, so a job that cannot store it must not settle without it.
    """
    if interpretation not in {CLARIFICATION_USABLE, CLARIFICATION_NONE} or not (
        question_text_is_safe(question)
    ):
        raise AutomaticReviewError("clarification is invalid")
    store.add_artifact(
        job_id,
        CorrectionArtifactKind.CLARIFICATION,
        CLARIFICATION_MEDIA_TYPE,
        _canonical(
            {
                "schema": CLARIFICATION_SCHEMA,
                "schema_version": CLARIFICATION_WIRE_VERSION,
                "job_id": job_id,
                "interpretation": interpretation,
                "question": question,
            }
        ),
    )


def read_clarification(store: CorrectionJobStore, job_id: str) -> dict[str, str] | None:
    """The stored question of a job as ``{schema_version, interpretation, question}``.

    Fail closed: no record, an unreadable one, another job's, another schema, or a value
    outside the vocabulary reads as no question (a question is advisory and never a pass).
    """
    try:
        records = [
            item
            for item in store.artifacts_for_job(job_id)
            if item.kind is CorrectionArtifactKind.CLARIFICATION
        ]
        if not records:
            return None
        data = store.read_artifact(records[-1].artifact_id)
        if len(data) > _MAX_CLARIFICATION_BYTES:
            return None
        document = _as_dict(loads_bounded(data, max_depth=MAX_STORED_JSON_DEPTH))
    except (CorrectionJobStoreError, OSError, ValueError, TypeError):
        return None
    interpretation = document.get("interpretation")
    question = document.get("question")
    if (
        document.get("schema") != CLARIFICATION_SCHEMA
        or document.get("schema_version") != CLARIFICATION_WIRE_VERSION
        or document.get("job_id") != job_id
        or interpretation not in {CLARIFICATION_USABLE, CLARIFICATION_NONE}
        or not isinstance(question, str)
        or not question_text_is_safe(question)
    ):
        return None
    return {
        "schema_version": CLARIFICATION_WIRE_VERSION,
        "interpretation": str(interpretation),
        "question": question,
    }


def settle_automatic_exit(
    store: CorrectionJobStore,
    job_id: str,
    *,
    gate_id: str,
    reason_code: str,
    extra_reasons: tuple[str, ...] = (),
    integrity_check: Callable[[CandidateAttemptRecord], bool] | None = None,
    exclude_ordinals: frozenset[int] = frozenset(),
    expected_etag: str | None = None,
    raw_ordinal: int | None = None,
    best_effort_ordinal: int | None = None,
    unplanned_ordinal: int | None = None,
) -> DurableCorrectionJob:
    """Settle one former human exit of an automatic job into exactly one allowed state.

    A cancellation request wins over every gate (CANCELLED); an expired deadline ends a
    job that has no deliverable candidate as TIMED_OUT. ``expected_etag`` keeps the human
    path's guard: a caller that decided on a snapshot gets a conflict, never an overwrite
    of a concurrent change. Without it the job is re-read and re-decided a bounded number
    of times when a concurrent write wins the race. ``raw_ordinal`` names the attempt
    whose raw candidate a ``raw_delivery`` gate delivers instead of refusing;
    ``best_effort_ordinal`` names the plan-less candidate the best-effort gate delivers.
    ``unplanned_ordinal`` names the one attempt of a path B planning dispatch (decision 1050)
    that G40 may deliver unranked; it needs an integrity check and a path B reason code.
    """
    gate = AUTOMATIC_GATES.get(gate_id)
    if gate is None or gate.outcome is GateOutcome.PROCEED:
        raise AutomaticReviewError("automatic gate cannot settle a job")
    if raw_ordinal is not None and (
        not gate.raw_delivery or type(raw_ordinal) is not int or raw_ordinal < 0
    ):
        raise AutomaticReviewError("only a composite gate delivers a raw candidate")
    if best_effort_ordinal is not None and (
        not gate.best_effort
        or raw_ordinal is not None
        or type(best_effort_ordinal) is not int
        or best_effort_ordinal < 0
    ):
        raise AutomaticReviewError("only the best-effort gate delivers a best-effort candidate")
    if unplanned_ordinal is not None and (
        not gate.unplanned
        or raw_ordinal is not None
        or best_effort_ordinal is not None
        or type(unplanned_ordinal) is not int
        or unplanned_ordinal < 0
        or integrity_check is None
        or reason_code not in UNPLANNED_DISPATCH_TOKENS
    ):
        raise AutomaticReviewError("only the planning dispatch gate delivers a plan-less candidate")
    reason_code = _reason(reason_code)
    for attempt in range(_MAX_SETTLE_ATTEMPTS):
        current = store.get_job(job_id)
        if current is None:
            raise AutomaticReviewError("automatic job does not exist")
        if current.candidate_review_mode != "automatic":
            raise AutomaticReviewError("only an automatic job settles automatically")
        if current.state.is_terminal:
            return current
        if expected_etag is not None and current.etag != expected_etag:
            raise CorrectionJobConflictError("automatic exit ETag is stale")
        try:
            return _settle_once(
                store,
                current,
                gate,
                reason_code=reason_code,
                extra_reasons=extra_reasons,
                integrity_check=integrity_check,
                exclude_ordinals=exclude_ordinals,
                raw_ordinal=raw_ordinal,
                best_effort_ordinal=best_effort_ordinal,
                unplanned_ordinal=unplanned_ordinal,
            )
        except CorrectionJobConflictError:
            if expected_etag is not None or attempt == _MAX_SETTLE_ATTEMPTS - 1:
                raise
    raise AutomaticReviewError("automatic settlement did not converge")


def _settle_once(
    store: CorrectionJobStore,
    current: DurableCorrectionJob,
    gate: AutomaticGate,
    *,
    reason_code: str,
    extra_reasons: tuple[str, ...],
    integrity_check: Callable[[CandidateAttemptRecord], bool] | None,
    exclude_ordinals: frozenset[int],
    raw_ordinal: int | None,
    best_effort_ordinal: int | None = None,
    unplanned_ordinal: int | None = None,
) -> DurableCorrectionJob:
    job_id = current.job_id
    reasons = _unique((reason_code, *extra_reasons))
    if current.cancel_requested:
        cancelled = store.transition(
            job_id,
            CorrectionJobState.CANCELLED,
            expected_etag=current.etag,
            reason_code=CANCELLATION_ACKNOWLEDGED,
        )
        write_disposition(
            store,
            cancelled,
            gate_id=gate.gate_id,
            outcome="cancelled",
            pool=None,
            delivered=None,
            reason_codes=_unique((CANCELLATION_ACKNOWLEDGED, *reasons)),
            passed_automated_checks=False,
        )
        return cancelled
    pool: RankedPool | None = None
    best: CandidateRanking | None = None
    # The attempt delivered, and whether it is the raw candidate of a failed composite: that
    # delivery is not ranked (its composite is the very thing that is unproven) and carries
    # its own reason, never a pass.
    deliver_ordinal: int | None = None
    raw_delivery = gate.raw_delivery and raw_ordinal is not None
    effort_delivery = gate.best_effort and best_effort_ordinal is not None
    if gate.unplanned and unplanned_ordinal is not None:
        if _unplanned_deliverable(store, job_id, unplanned_ordinal, reason_code, integrity_check):
            deliver_ordinal = unplanned_ordinal
        else:
            reasons = _unique((*reasons, CANDIDATE_NOT_DELIVERABLE))
    elif gate.outcome is GateOutcome.UNVERIFIED_ELSE_TERMINAL:
        pool = rank_candidates(
            store, job_id, integrity_check=integrity_check, exclude_ordinals=exclude_ordinals
        )
        best = pool.best
        deliver_ordinal = None if best is None else best.ordinal
    elif raw_delivery:
        deliver_ordinal = raw_ordinal
    elif effort_delivery:
        deliver_ordinal = best_effort_ordinal
    settled: DurableCorrectionJob | None = None
    outcome = "terminal"
    if deliver_ordinal is not None:
        try:
            settled = store.transition(
                job_id,
                CorrectionJobState.COMPLETED_UNVERIFIED,
                expected_etag=current.etag,
                reason_code=reason_code,
                candidate_index=deliver_ordinal,
                uncertified_composite=raw_delivery,
                best_effort=effort_delivery,
            )
        except CorrectionJobStoreError:
            # A stale ETag (conflict) re-raises for the caller's bounded re-read. Any other
            # store refusal of the delivery (no reviewable candidate at the cursor, a
            # placement child without its proof, a placement row that cannot be resolved)
            # leaves the row unchanged and is the rule-3 terminal state, never a rest.
            fresh = store.get_job(job_id)
            if fresh is None or fresh.etag != current.etag:
                raise
            best = None
            reasons = _unique((*reasons, CANDIDATE_NOT_DELIVERABLE))
        else:
            if raw_delivery:
                # The raw candidate is delivered unranked; its ranking is recorded only
                # when the stored report can still be read.
                reasons = _unique((*reasons, REASON_COMPOSITE_NOT_CERTIFIED))
                best = _ranking_or_none(store, job_id, deliver_ordinal)
            # The unverifiable defects travel with the candidate, never as a pass.
            if best is not None:
                reasons = _unique((*reasons, *best.defect_reasons))
            outcome = "completed_unverified"
    if settled is None:
        # A deadline gate names its own timeout reason (R-205); any other non-hard-refusal
        # gate also times out when the job deadline has already passed.
        expired = gate.deadline or (
            gate.outcome is not GateOutcome.HARD_REFUSAL and current.deadline_expired
        )
        settled = store.transition(
            job_id,
            CorrectionJobState.TIMED_OUT if expired else CorrectionJobState.FAILED,
            expected_etag=current.etag,
            reason_code=(
                reason_code if gate.deadline else JOB_DEADLINE_EXCEEDED if expired else reason_code
            ),
        )
        if expired:
            # The job-deadline reason is evidence only when the job deadline has passed; a
            # candidate-window exit (the job deadline still ahead) names only its own reason.
            if current.deadline_expired or not gate.deadline:
                reasons = _unique((JOB_DEADLINE_EXCEEDED, *reasons))
            outcome = "timed_out"
        elif gate.outcome is GateOutcome.HARD_REFUSAL:
            outcome = "hard_refusal"
    if settled.state is CorrectionJobState.FAILED and outcome == "completed_unverified":
        # The store converted the transition (revoked automatic-reference authority).
        outcome, best = "terminal", None
    delivered: CandidateRanking | None = None
    if settled.state is CorrectionJobState.COMPLETED_UNVERIFIED and deliver_ordinal is not None:
        # Every record of a delivery names the bytes the store serves, never the verified
        # composite of an attempt whose raw candidate is the one delivered.
        delivered = _delivery_evidence(store, job_id, deliver_ordinal, best)
        if delivered is not None and unplanned_ordinal is not None:
            delivered = _with_measured_drift(store, job_id, delivered)
    partial: dict[str, object] | None = None
    if delivered is not None and partial_result_requested(store, job_id):
        partial = partial_result_record(delivered, reasons)
        reasons = _unique(
            (
                *reasons,
                PARTIAL_RESULT_DELIVERED
                if partial["label"] == "partial"
                else PARTIAL_RESULT_NOTHING_VERIFIED,
            )
        )
        partial["reason_codes"] = list(reasons)
    write_disposition(
        store,
        settled,
        gate_id=gate.gate_id,
        outcome=outcome,
        pool=pool,
        delivered=delivered,
        reason_codes=reasons,
        passed_automated_checks=False,
        partial_result=partial,
    )
    return settled


def _unplanned_deliverable(
    store: CorrectionJobStore,
    job_id: str,
    ordinal: int,
    reason_code: str,
    integrity_check: Callable[[CandidateAttemptRecord], bool] | None,
) -> bool:
    """Whether G40 may deliver this plan-less attempt unranked (fail closed).

    Safety-bound: it must be the job's only reviewable attempt, from a production route, with its
    durable evidence intact, and its own record must name exactly the one path B token the gate
    settles with. Anything else ends the job failed with no image.
    """

    reviewable = [item for item in store.candidates_for_job(job_id) if item.reviewable]
    if len(reviewable) != 1 or reviewable[0].ordinal != ordinal or integrity_check is None:
        return False
    record = reviewable[0]
    tokens = [item for item in record.reason_codes if item in UNPLANNED_DISPATCH_TOKENS]
    return (
        tokens == [reason_code]
        and record.production_eligible
        and not record.evaluation_only
        and integrity_check(record)
    )


# Protocol-bound: the status of served bytes no verifier read (the pipeline status of the
# attempt describes its composite, and may read ``passed_automated_checks``).
_UNPROVEN_BYTES_STATUS: Final = CorrectionJobState.COMPLETED_UNVERIFIED.value


def _attempt_record(
    store: CorrectionJobStore, job_id: str, ordinal: int
) -> CandidateAttemptRecord | None:
    return next(
        (item for item in store.candidates_for_job(job_id) if item.ordinal == ordinal), None
    )


def _ranking_or_none(
    store: CorrectionJobStore, job_id: str, ordinal: int
) -> CandidateRanking | None:
    """The stored ranking of one attempt, or None when its report cannot be ranked."""

    record = _attempt_record(store, job_id, ordinal)
    if record is None:
        return None
    try:
        return read_ranking(store, record)
    except (AutomaticReviewError, CorrectionJobStoreError, OSError, ValueError, TypeError):
        return None


def _delivery_evidence(
    store: CorrectionJobStore, job_id: str, ordinal: int, ranking: CandidateRanking | None
) -> CandidateRanking | None:
    """The delivered-candidate evidence of a settled job, bound to its DELIVERABLE record.

    A job with no DELIVERABLE record serves no image, so there is no byte claim to bind and
    the ranking stands as recorded. A record that cannot be read leaves the served bytes
    unproven (fail closed: the digest is absent and nothing is credited).
    """
    record = _attempt_record(store, job_id, ordinal)
    try:
        deliverable = store.current_deliverable(job_id)
    except (CorrectionJobStoreError, OSError, ValueError, TypeError):
        return _bound_to_served(ranking, record, None)
    if deliverable is None:
        return ranking
    return _bound_to_served(ranking, record, deliverable.sha256)


def _with_measured_drift(
    store: CorrectionJobStore, job_id: str, delivered: CandidateRanking
) -> CandidateRanking:
    """Path B (decision 1060): name the measured change outside the scope in the disposition.

    A diagnostic only: the job is already settled, and the attempt is never ranked. The ratio is
    copied only from the hash-bound report that describes the served bytes; otherwise the
    evidence stays as it is, unmeasured.
    """
    record = _attempt_record(store, job_id, delivered.ordinal)
    if record is None or delivered.candidate_sha256 is None:
        return delivered
    try:
        summary = _bound_report(store, record)
    except (AutomaticReviewError, CorrectionJobStoreError, OSError, ValueError, TypeError):
        return delivered
    if _delivered_hash(summary) != delivered.candidate_sha256:
        return delivered
    return replace(delivered, outside_support_change_ratio=_measured_drift(summary))


def _bound_to_served(
    ranking: CandidateRanking | None,
    record: CandidateAttemptRecord | None,
    served_sha256: str | None,
) -> CandidateRanking | None:
    """The delivered-candidate evidence, bound to the bytes the job actually serves.

    A ranking names the verified artifact of its attempt (the composite final when there is
    one). When the served bytes differ (the raw editor candidate of an uncertified or failed
    composite), nothing the verifier said about the composite transfers: the digest becomes
    the served one, the status is the unverified one (the attempt's own may read a pass),
    no requirement counts as satisfied, the verifier relation is dropped (an untrusted
    record never lists verified ids) and the unmeasured drift ranks last.
    Violations stay as recorded: they only withhold credit. Without a ranking, the minimal
    record names the attempt and the served digest and claims nothing verified.
    """
    if ranking is None:
        if record is None:
            return None
        return CandidateRanking(
            ordinal=record.ordinal,
            service_id=record.service_id,
            pipeline_status=_UNPROVEN_BYTES_STATUS,
            requirements_total=0,
            requirements_satisfied=0,
            requirements_violated=0,
            requirements_unverifiable=0,
            mandatory_total=0,
            mandatory_satisfied=0,
            mandatory_violated=0,
            mandatory_unverifiable=0,
            preservation_failed=0,
            mandatory_preservation_failed=0,
            preservation_unverifiable=0,
            outside_support_change_ratio=None,
            candidate_sha256=served_sha256,
            result_artifact_id=record.result_artifact_id,
            result_sha256=record.result_sha256,
            violated_requirement_ids=(),
            failed_preservation_ids=(),
            verifier=None,
        )
    if served_sha256 is not None and ranking.candidate_sha256 == served_sha256:
        return ranking
    return replace(
        ranking,
        pipeline_status=_UNPROVEN_BYTES_STATUS,
        requirements_satisfied=0,
        requirements_unverifiable=ranking.requirements_unverifiable
        + ranking.requirements_satisfied,
        mandatory_satisfied=0,
        mandatory_unverifiable=ranking.mandatory_unverifiable + ranking.mandatory_satisfied,
        outside_support_change_ratio=None,
        candidate_sha256=served_sha256,
        verifier=None,
        satisfied_requirement_ids=(),
        unmet_requirement_ids=ranking.unmet_requirement_ids + ranking.satisfied_requirement_ids,
    )


def record_automatic_pass(
    store: CorrectionJobStore,
    job: DurableCorrectionJob,
    *,
    ordinal: int,
    reason_codes: tuple[str, ...],
    placement_verification: Mapping[str, object] | None = None,
    count_verification: Mapping[str, object] | None = None,
) -> None:
    """Record the false-pass fields for an automatically passed (COMPLETED) job."""
    if job.state is not CorrectionJobState.COMPLETED:
        return
    pool = rank_candidates(store, job.job_id)
    delivered = next((item for item in pool.ranked if item.ordinal == ordinal), None)
    write_disposition(
        store,
        job,
        gate_id="automatic_pass",
        outcome="passed_automated_checks",
        pool=pool,
        delivered=delivered,
        reason_codes=_unique(reason_codes),
        passed_automated_checks=delivered is not None,
        placement_verification=placement_verification if delivered is not None else None,
        count_verification=count_verification if delivered is not None else None,
    )


__all__ = [
    "AUTOMATIC_ADD_PARENT_UNAVAILABLE",
    "AUTOMATIC_AUTHORIZATION_REFUSED",
    "AUTOMATIC_AUTHORIZATION_SCHEMA",
    "AUTOMATIC_AUTHORIZED",
    "AUTOMATIC_AUTHORIZER_UNAVAILABLE",
    "AUTOMATIC_DISPOSITION_MEDIA_TYPE",
    "AUTOMATIC_DISPOSITION_SCHEMA",
    "AUTOMATIC_GATES",
    "AUTOMATIC_NOT_ATTEMPTED",
    "AUTOMATIC_PLACEMENT_UNAVAILABLE",
    "AUTOMATIC_PLURAL_APPROVAL_UNAVAILABLE",
    "AUTOMATIC_PROTECTED_EVIDENCE_UNATTESTED",
    "AUTOMATIC_RELATION_UNAVAILABLE",
    "AUTOMATIC_REVIEWED_FORK_UNAVAILABLE",
    "AUTOMATIC_REVIEWER_ID",
    "AUTOMATIC_REVIEWER_PREFIX",
    "AUTOMATIC_SAM_NO_CANDIDATES",
    "AUTOMATIC_SAM_REVIEW_REQUIRED",
    "AUTOMATIC_SAM_SELECTION_AMBIGUOUS",
    "CANCELLATION_ACKNOWLEDGED",
    "CANDIDATE_NOT_DELIVERABLE",
    "GLOBAL_STRUCTURE_CHECK_UNQUALIFIED",
    "JOB_DEADLINE_EXCEEDED",
    "MANDATORY_REQUIREMENT_VIOLATED",
    "PARTIAL_RESULT_DELIVERED",
    "PARTIAL_RESULT_NOTHING_VERIFIED",
    "PARTIAL_RESULT_SCHEMA",
    "PRESERVATION_CHECK_FAILED",
    "AutomaticAuthorizationResult",
    "AutomaticGate",
    "AutomaticRefusal",
    "AutomaticReviewError",
    "CandidateRanking",
    "GateOutcome",
    "RankedPool",
    "automatic_grant_expiry",
    "is_reserved_reviewer_id",
    "partial_result_record",
    "partial_result_requested",
    "rank_candidates",
    "read_partial_result",
    "read_ranking",
    "record_automatic_pass",
    "settle_automatic_exit",
    "write_disposition",
]
