"""Decision 242 (R-240): per-check merge of a local and an escalated Claude verification.

Invariant: the merged report never passes a check that either verifier failed, and never
passes a check that neither verifier judged. Claude fills only the checks the local
verifier left unverifiable; on every other check the stricter verdict wins
(pass < unverifiable < fail). A check one verifier passed and the other failed is a
disagreement: it merges as failed and gets a durable record for the PM to review.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from image_correction.audit_plan import RequirementStatus
from image_correction.paths import ProjectPaths
from image_correction.structural_verification import (
    StructuralVerdict,
    evaluate_global_structure,
)
from image_correction.verification_contracts import (
    GLOBAL_STRUCTURE_CHECK_ID,
    PreservationStatus,
    StructuralComparison,
    VerificationCheckRef,
    VerificationPayload,
    VerificationRecommendation,
    VerificationValidationContext,
    unverified_check_uncertainty,
)

# Protocol-bound record schema; records hold verdicts and reasons, never image bytes.
DISAGREEMENT_SCHEMA_VERSION = "claude-verification-disagreement-v1"
# Decision 248.2: the dedicated generation record (no source digest).
GENERATION_DISAGREEMENT_SCHEMA_VERSION = "claude-generation-verification-disagreement-v1"

_REQUIREMENT_RANK = {
    RequirementStatus.SATISFIED: 0,
    RequirementStatus.UNVERIFIABLE: 1,
    RequirementStatus.VIOLATED: 2,
}
_PRESERVATION_RANK = {
    PreservationStatus.PASSED: 0,
    PreservationStatus.UNVERIFIABLE: 1,
    PreservationStatus.FAILED: 2,
}
_STRUCTURE_RANK = {
    StructuralVerdict.UNCHANGED: 0,
    StructuralVerdict.UNVERIFIED: 1,
    StructuralVerdict.CHANGED: 2,
}
_RECOMMENDATION_RANK = {
    VerificationRecommendation.ACCEPT: 0,
    VerificationRecommendation.REVIEW: 1,
    VerificationRecommendation.REJECT: 2,
}


class VerificationMergeError(ValueError):
    """The two reports do not judge the same frozen registry."""


@dataclass(frozen=True, slots=True)
class CheckVerdict:
    status: str
    reason: str


@dataclass(frozen=True, slots=True)
class CheckDisagreement:
    check: VerificationCheckRef
    local: CheckVerdict
    claude: CheckVerdict
    merged_status: str


@dataclass(frozen=True, slots=True)
class VerificationMerge:
    payload: VerificationPayload
    claude_filled: tuple[VerificationCheckRef, ...]
    disagreements: tuple[CheckDisagreement, ...]


def _choose(local: Any, claude: Any, rank: Mapping[Any, int]) -> tuple[bool, bool, bool]:
    """Return (take Claude's, Claude filled it, disagreement) for one judged check."""

    if rank[local] == 1:
        # Only an unverifiable local check is Claude's to fill.
        judged = rank[claude] != 1
        return judged, judged, False
    take_claude = rank[claude] > rank[local]
    return take_claude, False, {rank[local], rank[claude]} == {0, 2}


def _structure_reason(comparison: StructuralComparison | None, reason_code: str) -> str:
    if comparison is None:
        return reason_code
    return (
        f"{reason_code}: {comparison.inventory_evidence} | "
        f"{comparison.identity_evidence} | {comparison.layout_evidence}"
    )


def merge_verification_payloads(
    local: VerificationPayload,
    claude: VerificationPayload,
    *,
    context: VerificationValidationContext,
    resolve_review: bool = False,
) -> VerificationMerge:
    """Merge two payloads validated against ``context`` into one validated payload.

    ``resolve_review`` (generation, decision 248) lifts a merged REVIEW to ACCEPT only when
    every requirement check is SATISFIED, every preservation check PASSED and no issue or
    uncertainty remains; a check in any other state (including NOT_APPLICABLE, which the
    observation protocol tolerates) and any REJECT keep the stricter recommendation. Without
    it (correction) the stricter recommendation of the two always stays.
    """

    try:
        local = VerificationPayload.validate_payload(local.model_dump(mode="json"), context=context)
        claude = VerificationPayload.validate_payload(
            claude.model_dump(mode="json"), context=context
        )
    except ValueError as error:
        raise VerificationMergeError("both reports must judge the frozen registry") from error
    filled: list[VerificationCheckRef] = []
    disagreements: list[CheckDisagreement] = []

    claude_checks = {item.requirement_id: item for item in claude.checks}
    checks = []
    for item in local.checks:
        other = claude_checks[item.requirement_id]
        if RequirementStatus.NOT_APPLICABLE in {item.status, other.status}:
            # Applicability is the registry's; validation already forced agreement.
            checks.append(item)
            continue
        ref = VerificationCheckRef(kind="requirement", check_id=item.requirement_id)
        take, fill, conflict = _choose(item.status, other.status, _REQUIREMENT_RANK)
        chosen = other if take else item
        checks.append(chosen)
        if fill:
            filled.append(ref)
        if conflict:
            disagreements.append(
                CheckDisagreement(
                    ref,
                    CheckVerdict(item.status.value, item.evidence),
                    CheckVerdict(other.status.value, other.evidence),
                    chosen.status.value,
                )
            )

    claude_preservations = {item.preservation_id: item for item in claude.preservation_checks}
    preservation_checks = []
    for goal in local.preservation_checks:
        other_goal = claude_preservations[goal.preservation_id]
        ref = VerificationCheckRef(kind="preservation", check_id=goal.preservation_id)
        take, fill, conflict = _choose(goal.status, other_goal.status, _PRESERVATION_RANK)
        chosen_goal = other_goal if take else goal
        preservation_checks.append(chosen_goal)
        if fill:
            filled.append(ref)
        if conflict:
            disagreements.append(
                CheckDisagreement(
                    ref,
                    CheckVerdict(goal.status.value, goal.evidence),
                    CheckVerdict(other_goal.status.value, other_goal.evidence),
                    chosen_goal.status.value,
                )
            )

    structure = local.structural_comparison
    if local.structural_comparison is not None or claude.structural_comparison is not None:
        # The whole comparison is one check: counts from two inventories never mix.
        local_verdict = evaluate_global_structure(local.structural_comparison)
        claude_verdict = evaluate_global_structure(claude.structural_comparison)
        ref = VerificationCheckRef(kind="global_structure", check_id=GLOBAL_STRUCTURE_CHECK_ID)
        take, fill, conflict = _choose(
            local_verdict.verdict, claude_verdict.verdict, _STRUCTURE_RANK
        )
        structure = claude.structural_comparison if take else local.structural_comparison
        if fill:
            filled.append(ref)
        if conflict:
            disagreements.append(
                CheckDisagreement(
                    ref,
                    CheckVerdict(
                        local_verdict.verdict.value,
                        _structure_reason(local.structural_comparison, local_verdict.reason_code),
                    ),
                    CheckVerdict(
                        claude_verdict.verdict.value,
                        _structure_reason(claude.structural_comparison, claude_verdict.reason_code),
                    ),
                    (claude_verdict if take else local_verdict).verdict.value,
                )
            )

    # The application's own "could not be verified" sentence is resolved once Claude
    # judged that check; every other uncertainty and issue of both verifiers stays.
    resolved = {
        unverified_check_uncertainty(ref.kind, ref.check_id)
        for ref in filled
        if ref.kind != "global_structure"
    }
    uncertainties = dict.fromkeys(
        [*(text for text in local.uncertainties if text not in resolved), *claude.uncertainties]
    )
    recommendation = max(
        (local.recommendation, claude.recommendation), key=_RECOMMENDATION_RANK.__getitem__
    )
    if (
        resolve_review
        and recommendation is VerificationRecommendation.REVIEW
        and not uncertainties
        and not local.new_issues
        and not claude.new_issues
        and all(item.status is RequirementStatus.SATISFIED for item in checks)
        and all(item.status is PreservationStatus.PASSED for item in preservation_checks)
    ):
        recommendation = VerificationRecommendation.ACCEPT
    raw: dict[str, Any] = {
        "schema_version": "0.5",
        "stage": "verify",
        "checks": [item.model_dump(mode="json") for item in checks],
        "preservation_checks": [item.model_dump(mode="json") for item in preservation_checks],
        "new_issues": [
            item.model_dump(mode="json")
            for item in dict.fromkeys([*local.new_issues, *claude.new_issues])
        ],
        "uncertainties": list(uncertainties),
        "recommendation": recommendation.value,
    }
    if structure is not None:
        raw["structural_comparison"] = structure.model_dump(mode="json")
    try:
        payload = VerificationPayload.validate_payload(raw, context=context)
    except ValueError as error:
        raise VerificationMergeError("the merged report is not a valid verification") from error
    return VerificationMerge(payload, tuple(filled), tuple(disagreements))


@dataclass(frozen=True, slots=True)
class DisagreementBinding:
    """What every record of one merge names besides the check itself."""

    job_id: str
    trigger: str
    source_sha256: str
    candidate_sha256: str
    local_evidence_request_id: str
    claude_evidence_request_id: str
    local_verifier: tuple[str, str]
    claude_verifier: tuple[str, str]


@dataclass(frozen=True, slots=True)
class GenerationDisagreementBinding:
    """What every record of one generation merge names (decision 248.2).

    A generation job has no source image, so a record binds the candidate index, the
    original ledger digest and the references digest instead of a source digest.
    """

    job_id: str
    trigger: str
    candidate_index: int
    candidate_sha256: str
    ledger_sha256: str
    references_sha256: str
    local_evidence_request_id: str
    claude_evidence_request_id: str
    local_verifier: tuple[str, str]
    claude_verifier: tuple[str, str]


def _verifier_side(
    verifier: tuple[str, str], evidence_request_id: str, verdict: CheckVerdict
) -> dict[str, str]:
    return {
        "verifier_provider_id": verifier[0],
        "verifier_model_id": verifier[1],
        "evidence_request_id": evidence_request_id,
        "status": verdict.status,
        "reason": verdict.reason,
    }


def write_disagreement_records(
    paths: ProjectPaths,
    directory: str,
    binding: DisagreementBinding,
    disagreements: Sequence[CheckDisagreement],
) -> tuple[Path, ...]:
    """Write one content-addressed JSON record per disagreement inside ``runs/``.

    A record names the job, candidate, check, both verdicts with their reasons and both
    evidence request ids. A replay of the same merge rewrites nothing; different bytes
    under the same name refuse.
    """

    return _write_records(
        paths,
        directory,
        binding.job_id,
        binding.claude_evidence_request_id,
        disagreements,
        lambda item: {
            "schema_version": DISAGREEMENT_SCHEMA_VERSION,
            "job_id": binding.job_id,
            "trigger": binding.trigger,
            "source_sha256": binding.source_sha256,
            "candidate_sha256": binding.candidate_sha256,
            "check": {"kind": item.check.kind, "check_id": item.check.check_id},
            "merged_status": item.merged_status,
            "local": _verifier_side(
                binding.local_verifier, binding.local_evidence_request_id, item.local
            ),
            "claude": _verifier_side(
                binding.claude_verifier, binding.claude_evidence_request_id, item.claude
            ),
        },
    )


def write_generation_disagreement_records(
    paths: ProjectPaths,
    directory: str,
    binding: GenerationDisagreementBinding,
    disagreements: Sequence[CheckDisagreement],
) -> tuple[Path, ...]:
    """Write the decision 248.2 record of each generation disagreement inside ``runs/``.

    Same replay and collision rules as :func:`write_disagreement_records`, under the
    dedicated schema and without a source digest.
    """

    return _write_records(
        paths,
        directory,
        binding.job_id,
        binding.claude_evidence_request_id,
        disagreements,
        lambda item: {
            "schema_version": GENERATION_DISAGREEMENT_SCHEMA_VERSION,
            "job_id": binding.job_id,
            "trigger": binding.trigger,
            "candidate_index": binding.candidate_index,
            "candidate_sha256": binding.candidate_sha256,
            "ledger_sha256": binding.ledger_sha256,
            "references_sha256": binding.references_sha256,
            "check": {"kind": item.check.kind, "check_id": item.check.check_id},
            "merged_status": item.merged_status,
            "local": _verifier_side(
                binding.local_verifier, binding.local_evidence_request_id, item.local
            ),
            "claude": _verifier_side(
                binding.claude_verifier, binding.claude_evidence_request_id, item.claude
            ),
        },
    )


def _write_records(
    paths: ProjectPaths,
    directory: str,
    job_id: str,
    claude_evidence_request_id: str,
    disagreements: Sequence[CheckDisagreement],
    build: Callable[[CheckDisagreement], dict[str, Any]],
) -> tuple[Path, ...]:
    if not disagreements:
        return ()
    target = paths.resolve(directory.replace("\\", "/"), approved_directories={"runs"})
    target.mkdir(parents=True, exist_ok=True)
    target = paths.resolve(target, approved_directories={"runs"})
    written = []
    for item in disagreements:
        content = (
            json.dumps(build(item), sort_keys=True, ensure_ascii=False, indent=2).encode() + b"\n"
        )
        name = hashlib.sha256(
            json.dumps(
                [job_id, claude_evidence_request_id, item.check.kind, item.check.check_id]
            ).encode()
        ).hexdigest()
        path = paths.resolve(target / f"disagreement-{name}.json", approved_directories={"runs"})
        try:
            with path.open("xb") as stream:
                stream.write(content)
        except FileExistsError:
            if path.read_bytes() != content:
                raise ValueError("a different disagreement record already uses this name") from None
        written.append(path)
    return tuple(written)
