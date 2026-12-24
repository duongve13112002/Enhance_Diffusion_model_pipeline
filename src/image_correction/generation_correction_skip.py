"""When a generate-then-correct job skips its correction because every limit is unliftable.

Decision 410. With ``correct_when: not_passed`` a correction normally runs for every candidate
that did not pass. Some limits can never be lifted by it: the correction reuses the frozen
ledger, bundle and candidate set, and ``_correction_pass_is_bound`` refuses a pass for any
job that carries a cap (decisions 286a, 344, 355). When the generation verdict holds nothing
but such limits, a correction only spends time (R-261 latency).

Invariant, fail closed: correction is skipped only when the verdict is ``completed_unverified``,
the job has at least one limit, and every cap and every verdict reason is on the closed
allowlists below. A new, unknown or misspelled reason, a violated requirement, a soft reason
or an empty limit set therefore always runs the correction. The lists are protocol-bound
facts about the pipeline, not a deployment choice (decision 315); whether to skip at all is
the profile's ``correct_when`` (``always`` never skips).

A second, structural skip (``nothing_violated``) covers a soft-only verdict with zero violated
mandatory rows: nothing is known to be wrong, so a correction planner call has nothing to fix.
The job still ends in the verdict's own non-pass state; the skip never lifts it to a pass.
Correction triggers that are not a violated row stay exempt, decided by the caller: attested
count facts (count repair) and an unverified text scope, which the correction can resolve by
returning a reviewed scope. A violated row, a blocking issue or a confirmed identity mismatch
is the hard ``NOT_COMPLETED`` tier and never reaches this skip.
"""

from __future__ import annotations

from collections.abc import Collection
from typing import Final

from image_correction.auto_reference_evidence import CAP_REASON_NEGATION_SCOPE
from image_correction.result_gate import FinalResultStatus

# Protocol-bound wire token of the skipped correction record.
REASON_CORRECTION_SKIPPED_CAPPED: Final = "correction_skipped_capped"

# Protocol-bound: job caps minted before the candidate image exists, or describing the batch,
# deadline, budget or reference material the correction reuses frozen.
CORRECTION_UNLIFTABLE_CAPS: Final = frozenset(
    {
        "deadline_exceeded",
        "n_incomplete",
        "retrieval_unavailable",
        "reference_not_assignable",
        "reference_send_dropped",
        "references_not_verified",
        "reference_verification_unavailable",
        "merged_vlm_unavailable",
        "concept_unbound",
        "concept_binding_ambiguous",
        "generator_reference_limit",
        "editor_reference_limit",
        "reference_binding_conflict",
        "reference_transfer_unsafe",
        "reference_subject_unresolved",
        "reference_rights_expiring",
        "bundle_ttl_insufficient",
        "reference_not_usable",
        "cloud_references_forbidden",
        "negation_scope_unproven",
        CAP_REASON_NEGATION_SCOPE,
        "query_unsupported",
        "ledger_untrusted",
        "enhancement_timeout",
        "enhancement_unavailable",
        "enhanced_on_untrusted_ledger",
        "roster_over_budget",
        "identity_unreferenced",
        "variant_ambiguous",
    }
)

# Protocol-bound: verdict reasons that are no job cap but say the deployment has no route that
# attests a COUNT row ("no verifier for a requirement"); a correction meets the same route.
CORRECTION_UNLIFTABLE_ABSENT: Final = frozenset(
    {"count_route_not_attested", "count_route_none", "count_route_unqualified"}
)

# Protocol-bound wire token of the correction record skipped for a verdict with no violated row.
REASON_CORRECTION_SKIPPED_NOTHING_VIOLATED: Final = "correction_skipped_nothing_violated"

_CAPPED_PREFIX: Final = "capped_"

# Verdict tiers a correction may skip when no mandatory row is violated. ``NOT_COMPLETED`` is a
# hard defect (a blocking new issue or a confirmed identity mismatch) and always runs.
_NOTHING_VIOLATED_TIERS: Final = frozenset(
    {FinalResultStatus.NEEDS_REVIEW, FinalResultStatus.COMPLETED_UNVERIFIED}
)


def nothing_violated(status: FinalResultStatus, violated_count: object) -> bool:
    """True when the verdict is soft-only and holds zero violated mandatory rows.

    Such a verdict (unverifiable rows, verifier uncertainty, absent count route) names nothing a
    correction could repair: its planner would only be asked to edit a requirement the verifier
    never found wrong, and the correction can never lift the verdict to a pass on its own
    (R-261 latency). Fail closed: anything that is not exactly an ``int`` of ``0`` (a missing,
    negative, boolean or wrong-typed count), a pass and a hard-defect tier all run the correction.
    """

    return status in _NOTHING_VIOLATED_TIERS and type(violated_count) is int and violated_count == 0


def correction_limits(
    status: FinalResultStatus, job_caps: Collection[str], reasons: Collection[str]
) -> tuple[str, ...] | None:
    """The sorted limits that make a correction pointless, or ``None`` when it must run.

    ``job_caps`` is the job's cap set (already proven equal to the verdict's own), ``reasons``
    the verdict's reason codes. Anything this function does not positively recognise returns
    ``None``.
    """

    if status is not FinalResultStatus.COMPLETED_UNVERIFIED:
        return None
    caps = frozenset(job_caps)
    seen = frozenset(reasons)
    if not caps <= CORRECTION_UNLIFTABLE_CAPS:
        return None
    absent = seen & CORRECTION_UNLIFTABLE_ABSENT
    # Every other reason must be the ``capped_`` form of exactly one job cap, and back.
    if seen - absent != {f"{_CAPPED_PREFIX}{cap}" for cap in caps}:
        return None
    limits = caps | absent
    return tuple(sorted(limits)) if limits else None


__all__ = [
    "CORRECTION_UNLIFTABLE_ABSENT",
    "CORRECTION_UNLIFTABLE_CAPS",
    "REASON_CORRECTION_SKIPPED_CAPPED",
    "REASON_CORRECTION_SKIPPED_NOTHING_VIOLATED",
    "correction_limits",
    "nothing_violated",
]
