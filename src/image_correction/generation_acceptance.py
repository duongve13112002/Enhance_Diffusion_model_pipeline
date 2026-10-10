"""Generation acceptance: per-candidate verdicts, identity, ranking and selection.

GEN-SELECT-ACCEPT (R-009 pass rule, R-165, R-218, R-221, R-222). Every generated
candidate gets exactly one verdict from three independent kinds of evidence:

* a bound visual verification against the ORIGINAL trusted ledger (no SOURCE exists);
* the reference identity judgement against the candidate's own references; and
* the job's cap reasons (a capped job never passes).

A candidate is ``passed_automated_checks`` only if every condition of the allowlist in
:func:`judge_candidate` holds. Anything else is ``completed_unverified``,
``needs_review`` or ``not_completed``; unverifiable or partial satisfaction is never a
pass. The DINO identity metric is report-only: it can order candidates inside one verdict
rank and never changes a verdict. Selection (automatic or manual) picks a candidate and
never edits its verdict.

All pure functions here are synchronous and bounded; the single async driver
:func:`accept_generation_candidates` calls the injected verifier, judge and DINO client
once per candidate with no retry beyond the clients' own bounded policy, and keeps one
candidate's failure from touching another's verdict.
"""

from __future__ import annotations

import hashlib
import math
import re
import time
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from enum import IntEnum
from typing import Literal

from image_correction.admitted_threads import run_admitted_thread
from image_correction.audit_plan import RequirementStatus
from image_correction.auto_reference_access import AutomaticReferenceImage, is_release_refusal
from image_correction.auto_reference_audit import (
    JudgeCallable,
    JudgedItem,
    run_identity_judgement,
)
from image_correction.config import GenerationAcceptanceSettings
from image_correction.dino_identity_client import (
    DinoIdentityClient,
    DinoIdentityClientError,
    DinoImage,
)
from image_correction.editor_contracts import ImagePayload, ImageRole
from image_correction.generation_planning import is_trusted_generation_ledger
from image_correction.qwen_client import InlineImageAttachment
from image_correction.requirement_ledger import RequirementLedger
from image_correction.result_gate import FinalResultStatus
from image_correction.verification_contracts import (
    NewIssueSeverity,
    VerificationRecommendation,
)
from image_correction.visual_verifier import (
    GenerationVerificationReport,
    GenerationVerificationRequest,
    VerificationReference,
    VerificationRequirementInput,
    VisualVerifier,
    VisualVerifierError,
)

# Protocol-bound: the identity judgement vocabulary of ``auto_reference_audit``.
_IDENTITY_VERDICTS = frozenset({"match", "mismatch", "unknown"})
_IDENTITY_CONSISTENCY = frozenset({"consistent", "contradicts", "unknown"})
# Protocol-bound: reason codes are lowercase tokens; an operational failure code that does
# not fit is recorded as ``unknown`` instead of being echoed.
_REASON_CODE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
# Protocol-bound: the reason of the one fully passing verdict.
PASS_REASON = "all_automated_checks_passed"
# Safety-bound: candidate and reference counts are bounded by the verifier request model
# (64 references); candidates are bounded by the product limit of the profile.
_MAX_CANDIDATES = 64


class GenerationAcceptanceError(ValueError):
    """An input or evidence binding violates the acceptance contract (fixed code)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class VerdictTier(IntEnum):
    """Verdict rank for ordering: a smaller value is better."""

    PASSED = 0
    UNVERIFIED = 1
    NOT_PASSED = 2


_TIERS: dict[FinalResultStatus, VerdictTier] = {
    FinalResultStatus.PASSED_AUTOMATED_CHECKS: VerdictTier.PASSED,
    FinalResultStatus.COMPLETED_UNVERIFIED: VerdictTier.UNVERIFIED,
    FinalResultStatus.NEEDS_REVIEW: VerdictTier.UNVERIFIED,
    FinalResultStatus.NOT_COMPLETED: VerdictTier.NOT_PASSED,
}


@dataclass(frozen=True, slots=True)
class GenerationReferenceItem:
    """One retrieved reference a candidate must keep the identity of.

    ``keyword_id`` is the call-local identity discriminator of the judgement,
    ``description`` the keyword text and ``requirement_ids`` the original-ledger
    requirements the reference is bound to.
    """

    keyword_id: str
    description: str
    image: ImagePayload | AutomaticReferenceImage
    requirement_ids: tuple[str, ...]
    stated_attributes: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if (
            not isinstance(self.keyword_id, str)
            or not isinstance(self.description, str)
            or not self.description.strip()
            or not isinstance(self.image, ImagePayload | AutomaticReferenceImage)
            or self.image.descriptor.role is not ImageRole.REFERENCE
            or not isinstance(self.requirement_ids, tuple)
            or not self.requirement_ids
            or not isinstance(self.stated_attributes, tuple)
        ):
            raise GenerationAcceptanceError("reference_item_invalid")


@dataclass(frozen=True, slots=True)
class GenerationCandidate:
    """One generated image: its order, its seed and the generator's digest of its bytes."""

    index: int
    seed: int | None
    image: ImagePayload
    expected_sha256: str

    def __post_init__(self) -> None:
        if (
            type(self.index) is not int
            or self.index < 0
            or (self.seed is not None and type(self.seed) is not int)
            or not isinstance(self.image, ImagePayload)
            or self.image.descriptor.role is not ImageRole.CANDIDATE
            or not isinstance(self.expected_sha256, str)
            or re.fullmatch(r"[0-9a-f]{64}", self.expected_sha256) is None
        ):
            raise GenerationAcceptanceError("candidate_invalid")


@dataclass(frozen=True, slots=True)
class IdentityItemVerdict:
    keyword_id: str
    verdict: Literal["match", "mismatch", "unknown"]
    consistency: Literal["consistent", "contradicts", "unknown"]

    def __post_init__(self) -> None:
        if self.verdict not in _IDENTITY_VERDICTS or self.consistency not in _IDENTITY_CONSISTENCY:
            raise GenerationAcceptanceError("identity_item_invalid")

    @property
    def confirmed(self) -> bool:
        """Only a match against a reference that agrees with its keyword confirms identity."""

        return self.verdict == "match" and self.consistency == "consistent"


@dataclass(frozen=True, slots=True)
class IdentityEvidence:
    """The identity judgement of one candidate: one entry per reference, in reference order."""

    items: tuple[IdentityItemVerdict, ...]
    template_sha256: str | None
    response_sha256s: tuple[str, ...]
    calls: int


@dataclass(frozen=True, slots=True)
class DinoMetric:
    """Report-only DINO candidate-to-reference cosine; ``mean`` is finite or ``None``.

    ``status`` is ``measured`` only with every cosine finite; ``off``, ``not_configured``,
    ``no_references`` and ``unavailable`` carry no number, and ``cause`` names why.
    """

    status: Literal["off", "not_configured", "no_references", "measured", "unavailable"]
    cause: str | None = None
    cosines: tuple[float, ...] = ()
    mean: float | None = None
    service_identity_sha256: str | None = None

    def __post_init__(self) -> None:
        if self.status == "measured":
            if (
                not self.cosines
                or any(type(item) is not float or not math.isfinite(item) for item in self.cosines)
                or self.mean is None
                or not math.isfinite(self.mean)
                or self.cause is not None
            ):
                raise GenerationAcceptanceError("dino_metric_invalid")
        elif (
            self.cosines
            or self.mean is not None
            or (self.status == "unavailable" and self.cause is None)
        ):
            raise GenerationAcceptanceError("dino_metric_invalid")


@dataclass(frozen=True, slots=True)
class CandidateVerdict:
    """The one immutable verdict of one candidate of one job.

    Construction re-checks that a pass is complete (every counter agrees); the only
    producer of a verdict is :func:`judge_candidate`.
    """

    job_id: str
    candidate_index: int
    seed: int | None
    candidate_sha256: str
    status: FinalResultStatus
    reason_codes: tuple[str, ...]
    mandatory_total: int
    mandatory_satisfied: int
    unverifiable_count: int
    violated_count: int
    identity_total: int
    identity_matches: int
    cap_reasons: tuple[str, ...]
    dino: DinoMetric
    verification: GenerationVerificationReport | None
    identity: IdentityEvidence | None

    def __post_init__(self) -> None:
        if self.status not in _TIERS:
            raise GenerationAcceptanceError("verdict_status_invalid")
        counts = (
            self.mandatory_total,
            self.mandatory_satisfied,
            self.unverifiable_count,
            self.violated_count,
            self.identity_total,
            self.identity_matches,
        )
        if (
            any(type(item) is not int or item < 0 for item in counts)
            or self.mandatory_satisfied + self.unverifiable_count + self.violated_count
            != self.mandatory_total
            or self.identity_matches > self.identity_total
            or not self.reason_codes
            or len(self.reason_codes) != len(set(self.reason_codes))
        ):
            raise GenerationAcceptanceError("verdict_counts_invalid")
        if (self.status is FinalResultStatus.PASSED_AUTOMATED_CHECKS) != (
            self.reason_codes == (PASS_REASON,)
        ):
            raise GenerationAcceptanceError("verdict_reason_invalid")
        if self.status is FinalResultStatus.PASSED_AUTOMATED_CHECKS and (
            self.mandatory_total < 1
            or self.mandatory_satisfied != self.mandatory_total
            or self.unverifiable_count
            or self.violated_count
            or self.identity_matches != self.identity_total
            or self.cap_reasons
            or self.verification is None
        ):
            raise GenerationAcceptanceError("verdict_pass_incomplete")

    @property
    def tier(self) -> VerdictTier:
        return _TIERS[self.status]

    @property
    def passed(self) -> bool:
        return self.status is FinalResultStatus.PASSED_AUTOMATED_CHECKS


@dataclass(frozen=True, slots=True)
class GenerationAcceptanceResult:
    """Every candidate's verdict, best first, with the ranking policy that ordered them."""

    job_id: str
    identity_metric: Literal["off", "report"]
    ranked: tuple[CandidateVerdict, ...]

    @property
    def best(self) -> CandidateVerdict:
        return self.ranked[0]

    @property
    def automatic_passes(self) -> tuple[int, ...]:
        """Candidate indexes that are automatic passes (R-218: one pass per such candidate)."""

        return tuple(item.candidate_index for item in self.ranked if item.passed)


@dataclass(frozen=True, slots=True)
class GenerationSelection:
    """The chosen candidate; ``verdict`` is the ranked entry itself, never a copy."""

    mode: Literal["automatic", "manual"]
    verdict: CandidateVerdict


# --- request construction ---------------------------------------------------------------


def candidate_request_id(job_id: str, candidate_index: int) -> str:
    """The verification request id of one candidate; it binds a report to its job and index."""

    if not isinstance(job_id, str) or type(candidate_index) is not int or candidate_index < 0:
        raise GenerationAcceptanceError("request_id_invalid")
    return f"{job_id}-c{candidate_index}"


def _requirement_label(text: str, depends_on: Sequence[str], texts: dict[str, str]) -> str:
    """The text a verifier judges: the requirement plus the entities it is about.

    A bare "two" or "no spoon" would be judged without its subject, so a dependent
    requirement names the entities it depends on unless its own text already does.
    """

    folded = text.casefold()
    subjects = [texts[item] for item in depends_on if texts[item].casefold() not in folded]
    return f"{text} (about: {'; '.join(subjects)})" if subjects else text


def build_generation_verification_request(
    *,
    job_id: str,
    candidate: GenerationCandidate,
    ledger: RequirementLedger,
    original_prompt: str,
    references: Sequence[GenerationReferenceItem],
    planner_provider_id: str,
    planner_model_id: str,
    allow_cloud: bool = False,
) -> GenerationVerificationRequest:
    """Build the verification request of one candidate from the ORIGINAL trusted ledger.

    Fail-closed allowlist: the ledger must be trusted, carry no enhanced-prompt identity
    and name exactly ``original_prompt``; every requirement becomes a mandatory check and
    no other text can add one. The prompt the verifier reads is that same original text.
    """

    if not isinstance(ledger, RequirementLedger) or not isinstance(candidate, GenerationCandidate):
        raise TypeError("ledger and candidate must be validated contract objects")
    if not isinstance(original_prompt, str):
        raise TypeError("original_prompt must be a string")
    if (
        not is_trusted_generation_ledger(ledger)
        or ledger.enhanced_prompt_id is not None
        or ledger.enhanced_prompt_sha256 is not None
    ):
        raise GenerationAcceptanceError("ledger_not_trusted_original")
    if hashlib.sha256(original_prompt.encode("utf-8")).hexdigest() != ledger.original_prompt_sha256:
        raise GenerationAcceptanceError("original_prompt_ledger_mismatch")
    texts = {item.id: item.text for item in ledger.requirements}
    requirements = tuple(
        VerificationRequirementInput(
            requirement_id=item.id,
            kind=item.kind,
            text=_requirement_label(item.text, item.depends_on, texts),
            mandatory=True,
            applicable=True,
        )
        for item in ledger.requirements
    )
    return GenerationVerificationRequest(
        request_id=candidate_request_id(job_id, candidate.index),
        allow_cloud=allow_cloud,
        original_prompt=original_prompt,
        ledger_sha256=ledger.sha256,
        requirements=requirements,
        candidate=candidate.image,
        references=tuple(
            VerificationReference(
                reference_id=item.keyword_id,
                image=item.image,
                role_description=f"Reference image for: {item.description}"[:2_048],
                requirement_ids=item.requirement_ids,
            )
            for item in references
        ),
        planner_provider_id=planner_provider_id,
        planner_model_id=planner_model_id,
    )


# --- identity judgement -----------------------------------------------------------------


def _attachment(label: str, image: ImagePayload | AutomaticReferenceImage) -> InlineImageAttachment:
    descriptor = image.descriptor
    return InlineImageAttachment(
        label=label,
        image_id=descriptor.image_id,
        sha256=descriptor.sha256,
        media_type=descriptor.media_type.value,
        width=descriptor.size.width,
        height=descriptor.size.height,
        data=image if isinstance(image, AutomaticReferenceImage) else image.data,
    )


def _identity_verdict(value: str) -> Literal["match", "mismatch", "unknown"]:
    if value == "match":
        return "match"
    return "mismatch" if value == "mismatch" else "unknown"


def _identity_consistency(value: str) -> Literal["consistent", "contradicts", "unknown"]:
    if value == "consistent":
        return "consistent"
    return "contradicts" if value == "contradicts" else "unknown"


def judge_reference_identity(
    judge: JudgeCallable,
    *,
    candidate: GenerationCandidate,
    references: Sequence[GenerationReferenceItem],
    max_references_per_call: int,
    max_extra_calls: int,
    owner_run_id: str,
    remaining_seconds: Callable[[], float] = lambda: 1.0,
) -> IdentityEvidence:
    """Judge one candidate against each of its references (``run_identity_judgement``).

    An item the judge omitted, a reply that fails strict parsing, an exhausted call
    budget and a failed call are all ``unknown``; nothing here can turn into a match.
    """

    if not references:
        raise GenerationAcceptanceError("identity_without_references")
    ids = [item.keyword_id for item in references]
    if len(ids) != len(set(ids)):
        raise GenerationAcceptanceError("reference_keyword_ids_not_unique")
    items = tuple(
        JudgedItem(
            keyword_id=item.keyword_id,
            description=item.description,
            reference=_attachment(f"REFERENCE {item.keyword_id}", item.image),
            stated_attributes=item.stated_attributes,
        )
        for item in references
    )
    run = run_identity_judgement(
        judge,
        candidate=_attachment("CANDIDATE", candidate.image),
        items=items,
        max_references_per_call=max_references_per_call,
        max_extra_calls=max_extra_calls,
        owner_run_id=owner_run_id,
        remaining_seconds=remaining_seconds,
    )
    entries: list[IdentityItemVerdict] = []
    for keyword_id in ids:
        entries.append(
            IdentityItemVerdict(
                keyword_id=keyword_id,
                verdict=_identity_verdict(run.verdicts.get(keyword_id, "unknown")),
                consistency=_identity_consistency(run.consistency.get(keyword_id, "unknown")),
            )
        )
    return IdentityEvidence(
        items=tuple(entries),
        template_sha256=run.template_sha256,
        response_sha256s=run.response_sha256s,
        calls=run.calls,
    )


# --- DINO metric (report-only) ----------------------------------------------------------


def cosine_similarity(left: Sequence[float], right: Sequence[float]) -> float | None:
    """Cosine of two finite vectors, or ``None`` for a mismatch, zero norm or non-finite value."""

    if not left or len(left) != len(right):
        return None
    try:
        dot = math.fsum(a * b for a, b in zip(left, right, strict=True))
        norm = math.sqrt(math.fsum(a * a for a in left)) * math.sqrt(
            math.fsum(b * b for b in right)
        )
    except (OverflowError, ValueError):
        return None
    if not math.isfinite(dot) or not math.isfinite(norm) or norm == 0.0:
        return None
    value = dot / norm
    if not math.isfinite(value):
        return None
    return max(-1.0, min(1.0, value))


async def measure_dino_metric(
    client: DinoIdentityClient | None,
    *,
    mode: Literal["off", "report"],
    candidate: GenerationCandidate,
    references: Sequence[GenerationReferenceItem],
) -> DinoMetric:
    """Measure the mean candidate-to-reference cosine; every failure is a recorded cause.

    The metric never raises for a service, protocol or number problem and never feeds a
    verdict. A guarded automatic reference carrier is not read: its bytes leave only
    through the release gate, so the metric is ``unavailable`` for it.
    """

    if mode == "off":
        return DinoMetric(status="off")
    if mode != "report":
        raise GenerationAcceptanceError("identity_metric_mode_invalid")
    if client is None:
        return DinoMetric(status="not_configured")
    if not references:
        return DinoMetric(status="no_references")
    plain = [item.image for item in references if isinstance(item.image, ImagePayload)]
    if len(plain) != len(references):
        return DinoMetric(status="unavailable", cause="automatic_reference_guarded")
    try:
        embeddings = await client.embed(
            [
                DinoImage(item.descriptor.media_type.value, item.data)
                for item in (candidate.image, *plain)
            ]
        )
    except DinoIdentityClientError as error:
        return DinoMetric(status="unavailable", cause=error.code)
    candidate_vector, *reference_vectors = embeddings.vectors
    cosines = [cosine_similarity(candidate_vector, vector) for vector in reference_vectors]
    if any(item is None for item in cosines):
        return DinoMetric(status="unavailable", cause="non_finite_cosine")
    values = tuple(float(item) for item in cosines if item is not None)
    return DinoMetric(
        status="measured",
        cosines=values,
        mean=math.fsum(values) / len(values),
        service_identity_sha256=embeddings.identity_sha256,
    )


# --- the verdict -------------------------------------------------------------------------


def _code(value: str | None) -> str:
    return value if value is not None and _REASON_CODE.fullmatch(value) else "unknown"


def judge_candidate(
    *,
    job_id: str,
    candidate: GenerationCandidate,
    ledger: RequirementLedger,
    report: GenerationVerificationReport | None,
    verification_failure: str | None = None,
    references: Sequence[GenerationReferenceItem] = (),
    identity: IdentityEvidence | None = None,
    cap_reasons: Collection[str] = (),
    dino: DinoMetric | None = None,
) -> CandidateVerdict:
    """Return the one verdict of one candidate.

    A candidate is ``passed_automated_checks`` only if ALL hold:

    1. the verification used the original trusted ledger (this ledger, no enhanced
       identity) and its report covers exactly that ledger's requirements;
    2. every mandatory requirement is SATISFIED: none VIOLATED, UNVERIFIABLE or not
       applicable, no new issue, no uncertainty and an ``accept`` recommendation, from a
       trusted verifier (negation and count requirements included: their wording and
       answer sets are fixed by the requirement kind);
    3. when references exist, every reference item is identity ``match`` and
       ``consistent``;
    4. the job carries no cap reason;
    5. the verified bytes are the candidate bytes: the sha256 of the decoded bytes equals
       the descriptor digest, the generator's digest and the report provenance;
    6. the report belongs to this job and this candidate index (one verdict per
       candidate, never shared).

    Anything else is ``not_completed`` (a known failure), ``needs_review`` (evidence that
    leaves an obligation uncertain) or ``completed_unverified`` (evidence that was never
    obtained, such as an unavailable verifier, or a clean candidate under a cap). A binding
    violation (changed bytes, a foreign report) raises ``GenerationAcceptanceError`` instead
    of producing any verdict.
    """

    if not isinstance(candidate, GenerationCandidate) or not isinstance(ledger, RequirementLedger):
        raise TypeError("candidate and ledger must be validated contract objects")
    if not isinstance(job_id, str) or not job_id:
        raise GenerationAcceptanceError("job_id_invalid")
    if isinstance(cap_reasons, str) or any(
        not isinstance(item, str) or not item for item in cap_reasons
    ):
        raise GenerationAcceptanceError("cap_reasons_invalid")
    caps = tuple(sorted(set(cap_reasons)))
    if dino is None:
        dino = DinoMetric(status="not_configured")
    # Byte binding first: nothing else is trusted if the bytes are not the verified bytes.
    digest = hashlib.sha256(candidate.image.data).hexdigest()
    if digest != candidate.image.descriptor.sha256 or digest != candidate.expected_sha256:
        raise GenerationAcceptanceError("candidate_bytes_changed")
    requirement_ids = tuple(item.id for item in ledger.requirements)
    total = len(requirement_ids)
    refs = tuple(references)
    if len({item.keyword_id for item in refs}) != len(refs):
        raise GenerationAcceptanceError("reference_keyword_ids_not_unique")
    if identity is not None and not refs:
        raise GenerationAcceptanceError("identity_without_references")

    hard: list[str] = []  # a known failure
    soft: list[str] = []  # evidence that leaves an obligation uncertain
    absent: list[str] = []  # evidence that was never obtained
    satisfied = violated = 0
    unverifiable = total
    trusted = is_trusted_generation_ledger(ledger) and ledger.enhanced_prompt_id is None
    if not trusted:
        absent.append("ledger_not_trusted_original")
        report_used = None
    else:
        report_used = report
    if report_used is None:
        if trusted:
            absent.append("visual_verification_missing")
        if verification_failure is not None:
            absent.append(f"verification_failed_{_code(verification_failure)}")
    else:
        provenance = report_used.provenance
        if (
            provenance.candidate_sha256 != digest
            or provenance.request_id != candidate_request_id(job_id, candidate.index)
            or provenance.ledger_sha256 != ledger.sha256
        ):
            raise GenerationAcceptanceError("verification_binding_mismatch")
        checks = report_used.payload.checks
        check_ids = [item.requirement_id for item in checks]
        if len(check_ids) != len(set(check_ids)) or set(check_ids) != set(requirement_ids):
            raise GenerationAcceptanceError("verification_requirement_coverage_invalid")
        if report_used.payload.preservation_checks:
            raise GenerationAcceptanceError("verification_has_preservation_checks")
        satisfied = sum(1 for item in checks if item.status is RequirementStatus.SATISFIED)
        violated = sum(1 for item in checks if item.status is RequirementStatus.VIOLATED)
        unverifiable = total - satisfied - violated
        if violated:
            hard.append("mandatory_requirement_failed")
        if unverifiable:
            soft.append("mandatory_requirement_unverifiable")
        issues = report_used.payload.new_issues
        if any(item.severity is NewIssueSeverity.BLOCKING for item in issues):
            hard.append("blocking_new_issue")
        elif issues:
            soft.append("new_issue_reported")
        if report_used.payload.uncertainties:
            soft.append("verifier_uncertainty")
        recommendation = report_used.payload.recommendation
        if recommendation is VerificationRecommendation.REJECT and not hard:
            soft.append("verifier_recommendation_reject")
        elif recommendation is VerificationRecommendation.REVIEW and not (hard or soft):
            soft.append("verifier_recommendation_review")
        if not provenance.is_trusted_verifier:
            soft.append("visual_evidence_not_trusted")

    matches = 0
    if refs:
        if identity is None:
            absent.append("reference_identity_not_judged")
        else:
            if tuple(item.keyword_id for item in identity.items) != tuple(
                item.keyword_id for item in refs
            ):
                raise GenerationAcceptanceError("identity_reference_mismatch")
            matches = sum(1 for item in identity.items if item.confirmed)
            if any(item.verdict == "mismatch" for item in identity.items):
                hard.append("reference_identity_mismatch")
            if any(not item.confirmed and item.verdict != "mismatch" for item in identity.items):
                soft.append("reference_identity_unconfirmed")

    capped = [f"capped_{_code(item)}" for item in caps]
    if hard:
        status = FinalResultStatus.NOT_COMPLETED
        reasons = hard + soft + absent + capped
    elif soft:
        status = FinalResultStatus.NEEDS_REVIEW
        reasons = soft + absent + capped
    elif absent or capped:
        status = FinalResultStatus.COMPLETED_UNVERIFIED
        reasons = absent + capped
    elif (
        report_used is not None
        and total >= 1
        and satisfied == total
        and not unverifiable
        and not violated
        and matches == len(refs)
    ):
        status = FinalResultStatus.PASSED_AUTOMATED_CHECKS
        reasons = [PASS_REASON]
    else:
        # Unreachable by construction; refusing keeps a future edit from passing by default.
        status = FinalResultStatus.NEEDS_REVIEW
        reasons = ["pass_conditions_not_met"]
    return CandidateVerdict(
        job_id=job_id,
        candidate_index=candidate.index,
        seed=candidate.seed,
        candidate_sha256=digest,
        status=status,
        reason_codes=tuple(dict.fromkeys(reasons)),
        mandatory_total=total,
        mandatory_satisfied=satisfied,
        unverifiable_count=unverifiable,
        violated_count=violated,
        identity_total=len(refs),
        identity_matches=matches,
        cap_reasons=caps,
        dino=dino,
        verification=report_used,
        identity=identity,
    )


# --- ranking and selection --------------------------------------------------------------


def _ranking_key(
    verdict: CandidateVerdict, *, use_dino: bool
) -> tuple[int, int, int, int, int, float, int, int, int]:
    """A total order over plain ints and finite floats; never a raw ``None`` or NaN.

    Verdict tier, mandatory satisfied (more first), unverifiable (fewer first), identity
    matches (more first), DINO mean (higher first, only when reported, after every verdict
    criterion), seed (lower first, a missing seed last) and finally the candidate index,
    which is unique within a job.
    """

    mean = verdict.dino.mean
    dino_known = use_dino and mean is not None and math.isfinite(mean)
    seed = verdict.seed
    return (
        int(verdict.tier),
        -verdict.mandatory_satisfied,
        verdict.unverifiable_count,
        -verdict.identity_matches,
        0 if dino_known else 1,
        -float(mean) if dino_known and mean is not None else 0.0,
        0 if seed is not None else 1,
        0 if seed is None else seed,
        verdict.candidate_index,
    )


def rank_candidates(
    verdicts: Sequence[CandidateVerdict],
    *,
    identity_metric: Literal["off", "report"],
) -> GenerationAcceptanceResult:
    """Order the verdicts of one job best first; the verdicts themselves are not changed."""

    if identity_metric not in ("off", "report"):
        raise GenerationAcceptanceError("identity_metric_mode_invalid")
    items = tuple(verdicts)
    if not 1 <= len(items) <= _MAX_CANDIDATES or any(
        not isinstance(item, CandidateVerdict) for item in items
    ):
        raise GenerationAcceptanceError("verdicts_invalid")
    if len({item.job_id for item in items}) != 1:
        raise GenerationAcceptanceError("verdicts_span_jobs")
    if len({item.candidate_index for item in items}) != len(items):
        raise GenerationAcceptanceError("candidate_indexes_not_unique")
    use_dino = identity_metric == "report"
    ordered = tuple(sorted(items, key=lambda item: _ranking_key(item, use_dino=use_dino)))
    return GenerationAcceptanceResult(
        job_id=ordered[0].job_id, identity_metric=identity_metric, ranked=ordered
    )


def select_candidate(
    result: GenerationAcceptanceResult, manual_choice: object = None
) -> GenerationSelection:
    """Pick the best candidate, or the manually chosen one by its ``candidate_index``.

    The choice is validated: a bool, a non-int or an index that names no candidate of
    this result is refused. The returned verdict is the ranked entry itself, so choosing a
    candidate by hand can never upgrade, downgrade or otherwise change a verdict.
    """

    if not isinstance(result, GenerationAcceptanceResult):
        raise TypeError("result must be a GenerationAcceptanceResult")
    if manual_choice is None:
        return GenerationSelection(mode="automatic", verdict=result.best)
    if type(manual_choice) is not int:
        raise GenerationAcceptanceError("selection_index_invalid")
    for item in result.ranked:
        if item.candidate_index == manual_choice:
            return GenerationSelection(mode="manual", verdict=item)
    raise GenerationAcceptanceError("selection_index_out_of_range")


def verdict_measurement_flags(verdict: CandidateVerdict) -> tuple[bool, bool]:
    """``(passed, unverifiable)`` of one candidate for the decision-198 measurement records.

    The same two flags ``verifier_switch.VerifierMeasurementRecord`` takes for a correction
    job, so a generation candidate is counted per automatic pass the same way (R-218). A
    pass is never unverifiable.
    """

    if not isinstance(verdict, CandidateVerdict):
        raise TypeError("verdict must be a CandidateVerdict")
    passed = verdict.passed
    unverifiable = not passed and (
        verdict.unverifiable_count > 0
        or verdict.status
        in {FinalResultStatus.COMPLETED_UNVERIFIED, FinalResultStatus.NEEDS_REVIEW}
    )
    return passed, unverifiable


# --- driver ------------------------------------------------------------------------------


async def accept_generation_candidates(
    *,
    job_id: str,
    ledger: RequirementLedger,
    original_prompt: str,
    candidates: Sequence[GenerationCandidate],
    references: Sequence[GenerationReferenceItem],
    cap_reasons: Collection[str],
    settings: GenerationAcceptanceSettings,
    verifier: VisualVerifier,
    judge: JudgeCallable | None,
    dino_client: DinoIdentityClient | None,
    planner_provider_id: str,
    planner_model_id: str,
    max_identity_references_per_call: int,
    max_identity_extra_calls: int,
    allow_cloud: bool = False,
    deadline_monotonic: float | None = None,
) -> GenerationAcceptanceResult:
    """Verify, judge identity, measure and rank every candidate of one job.

    Candidates are processed one at a time (one heavy model is resident at a time on the
    8 GB profile). A verifier, judge or DINO failure belongs to that candidate: its
    verdict records the cause and is never a pass. Cancellation and lost reference
    authority propagate. The caller owns the verifier's, judge's and client's lifecycle.
    """

    if not isinstance(settings, GenerationAcceptanceSettings):
        raise TypeError("settings must be GenerationAcceptanceSettings")
    items = tuple(candidates)
    if not 1 <= len(items) <= _MAX_CANDIDATES:
        raise GenerationAcceptanceError("candidates_invalid")
    if len({item.index for item in items}) != len(items):
        raise GenerationAcceptanceError("candidate_indexes_not_unique")
    if settings.identity_metric not in ("off", "report"):
        raise GenerationAcceptanceError("identity_metric_mode_invalid")
    mode: Literal["off", "report"] = settings.identity_metric
    refs = tuple(references)
    trusted = is_trusted_generation_ledger(ledger) and ledger.enhanced_prompt_id is None
    verdicts: list[CandidateVerdict] = []
    for candidate in items:
        report: GenerationVerificationReport | None = None
        failure: str | None = None
        if trusted:
            request = build_generation_verification_request(
                job_id=job_id,
                candidate=candidate,
                ledger=ledger,
                original_prompt=original_prompt,
                references=refs,
                planner_provider_id=planner_provider_id,
                planner_model_id=planner_model_id,
                allow_cloud=allow_cloud,
            )
            try:
                report = await verifier.verify_generation_live(
                    request, deadline_monotonic=deadline_monotonic
                )
            except VisualVerifierError as error:
                failure = error.code
            except Exception:
                failure = "verifier_failed"
        else:
            failure = "ledger_untrusted"
        identity: IdentityEvidence | None = None
        if report is not None and refs:
            if judge is None:
                failure = failure or "identity_judge_missing"
            else:
                try:
                    identity = await run_admitted_thread(
                        judge_reference_identity,
                        judge,
                        candidate=candidate,
                        references=refs,
                        max_references_per_call=max_identity_references_per_call,
                        max_extra_calls=max_identity_extra_calls,
                        owner_run_id=candidate_request_id(job_id, candidate.index),
                        remaining_seconds=_remaining(deadline_monotonic),
                    )
                except GenerationAcceptanceError:
                    raise
                except Exception as error:
                    if is_release_refusal(error):
                        raise
                    failure = failure or "identity_judgement_failed"
        dino = await measure_dino_metric(
            dino_client, mode=mode, candidate=candidate, references=refs
        )
        verdicts.append(
            judge_candidate(
                job_id=job_id,
                candidate=candidate,
                ledger=ledger,
                report=report,
                verification_failure=failure,
                references=refs,
                identity=identity,
                cap_reasons=cap_reasons,
                dino=dino,
            )
        )
    return rank_candidates(verdicts, identity_metric=mode)


def _remaining(deadline_monotonic: float | None) -> Callable[[], float]:
    if deadline_monotonic is None:
        return lambda: 1.0
    return lambda: deadline_monotonic - time.monotonic()


__all__ = [
    "PASS_REASON",
    "CandidateVerdict",
    "DinoMetric",
    "GenerationAcceptanceError",
    "GenerationAcceptanceResult",
    "GenerationCandidate",
    "GenerationReferenceItem",
    "GenerationSelection",
    "IdentityEvidence",
    "IdentityItemVerdict",
    "VerdictTier",
    "accept_generation_candidates",
    "build_generation_verification_request",
    "candidate_request_id",
    "cosine_similarity",
    "judge_candidate",
    "judge_reference_identity",
    "measure_dino_metric",
    "rank_candidates",
    "select_candidate",
    "verdict_measurement_flags",
]
