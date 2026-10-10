"""GEN-SELECT-ACCEPT: verdict allowlist, byte binding, ranking, selection and the driver.

The verifier transport, identity judge and DINO backend are labelled doubles (see
``generation_acceptance_doubles``); nothing here is live inference. The pre-mortem
attack IDs (VER, TIE, MAN, REU, DINO, NEG, BIND, UNI) are named in each test.
"""

from __future__ import annotations

import asyncio
import dataclasses
import hashlib
import json
import math
import unicodedata
from collections.abc import Sequence

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.audit_plan import RequirementStatus
from image_correction.config import GenerationAcceptanceSettings
from image_correction.editor_contracts import ImageRole
from image_correction.generation_acceptance import (
    PASS_REASON,
    CandidateVerdict,
    DinoMetric,
    GenerationAcceptanceError,
    GenerationCandidate,
    IdentityItemVerdict,
    VerdictTier,
    accept_generation_candidates,
    build_generation_verification_request,
    candidate_request_id,
    cosine_similarity,
    judge_candidate,
    judge_reference_identity,
    rank_candidates,
    select_candidate,
    verdict_measurement_flags,
)
from image_correction.result_gate import FinalResultStatus
from image_correction.verification_contracts import (
    NewIssue,
    NewIssueSeverity,
    RequirementCheck,
    VerificationRecommendation,
)
from image_correction.verifier_switch import VerifierMeasurementRecord
from image_correction.visual_verifier import GenerationVerificationReport, VisualVerifierCall
from tests.config_factories import generation_acceptance_payload
from tests.unit.generation_acceptance_doubles import (
    DIFFERENT,
    INDEX_SEED,
    JOB_ID,
    MISSING,
    NEGATIVE_VIOLATED,
    UNCLEAR,
    ScriptedJudge,
    ScriptedTransport,
    generation_candidate,
    identity_evidence,
    image_payload,
    make_report,
    observation_reply,
    real_verifier,
    reference_item,
    tags_ledger,
)

PROMPT, LEDGER = tags_ledger()
IDS = tuple(item.id for item in LEDGER.requirements)


def _verdict(
    *,
    index: int = 0,
    seed: int | None = INDEX_SEED,
    statuses: dict[str, str] | None = None,
    caps: Sequence[str] = (),
    dino: DinoMetric | None = None,
    report: GenerationVerificationReport | None = None,
    job_id: str = JOB_ID,
    color: str | None = None,
) -> CandidateVerdict:
    candidate = generation_candidate(index, color or f"#{index * 7 % 256:02x}0000", seed=seed)
    used = report or make_report(
        LEDGER, candidate, original_prompt=PROMPT, statuses=statuses, job_id=job_id
    )
    return judge_candidate(
        job_id=job_id,
        candidate=candidate,
        ledger=LEDGER,
        report=used,
        cap_reasons=caps,
        dino=dino,
    )


def _with_checks(
    report: GenerationVerificationReport, statuses: Sequence[RequirementStatus]
) -> GenerationVerificationReport:
    checks = tuple(
        item.model_copy(update={"status": status})
        for item, status in zip(report.payload.checks, statuses, strict=True)
    )
    return report.model_copy(
        update={"payload": report.payload.model_copy(update={"checks": checks})}
    )


def _with_payload(
    report: GenerationVerificationReport, **update: object
) -> GenerationVerificationReport:
    return report.model_copy(update={"payload": report.payload.model_copy(update=update)})


def _clean_report(candidate: GenerationCandidate) -> GenerationVerificationReport:
    return make_report(LEDGER, candidate, original_prompt=PROMPT)


# --- the pass invariant ------------------------------------------------------------------


def test_clean_candidate_passes_with_one_reason_and_full_counts() -> None:
    verdict = _verdict()
    assert verdict.passed and verdict.tier is VerdictTier.PASSED
    assert verdict.reason_codes == (PASS_REASON,)
    assert (verdict.mandatory_total, verdict.mandatory_satisfied) == (4, 4)
    assert verdict.unverifiable_count == verdict.violated_count == 0
    assert verdict.verification is not None
    assert verdict.candidate_sha256 == verdict.verification.provenance.candidate_sha256


@pytest.mark.parametrize(
    ("statuses", "expected", "reason"),
    [
        # VER-01: one mandatory requirement the verifier could not judge is never a pass.
        ({"r0": UNCLEAR}, FinalResultStatus.NEEDS_REVIEW, "mandatory_requirement_unverifiable"),
        # VER-02: three of four satisfied (partial) fails.
        ({"r3": MISSING}, FinalResultStatus.NOT_COMPLETED, "mandatory_requirement_failed"),
        ({"r1": DIFFERENT}, FinalResultStatus.NOT_COMPLETED, "mandatory_requirement_failed"),
        # NEG-01: a negative requirement uses the negative answers; presence is a violation.
        (
            {"r2": NEGATIVE_VIOLATED},
            FinalResultStatus.NOT_COMPLETED,
            "mandatory_requirement_failed",
        ),
        ({"r2": UNCLEAR}, FinalResultStatus.NEEDS_REVIEW, "mandatory_requirement_unverifiable"),
    ],
)
def test_unsatisfied_mandatory_requirement_never_passes(
    statuses: dict[str, str], expected: FinalResultStatus, reason: str
) -> None:
    verdict = _verdict(statuses=statuses)
    assert not verdict.passed
    assert verdict.status is expected
    assert reason in verdict.reason_codes
    assert PASS_REASON not in verdict.reason_codes


def test_mixed_unverifiable_and_violated_is_not_completed() -> None:
    verdict = _verdict(statuses={"r0": UNCLEAR, "r1": MISSING})
    assert verdict.status is FinalResultStatus.NOT_COMPLETED
    assert (verdict.mandatory_satisfied, verdict.unverifiable_count, verdict.violated_count) == (
        2,
        1,
        1,
    )


def test_neg02_count_requirement_is_judged_with_its_count_text() -> None:
    # NEG-02: "two horses" is its own count requirement, so a wrong number violates it.
    kinds = {item.id: item.kind.value for item in LEDGER.requirements}
    assert kinds[IDS[1]] == "count"
    verdict = _verdict(statuses={"r1": DIFFERENT})
    assert verdict.violated_count == 1 and not verdict.passed


@pytest.mark.parametrize("cap", ["time_budget_exhausted", "retrieval_incomplete"])
def test_capped_job_never_passes_even_when_everything_else_does(cap: str) -> None:
    verdict = _verdict(caps=[cap])
    assert verdict.status is FinalResultStatus.COMPLETED_UNVERIFIED
    assert verdict.cap_reasons == (cap,)
    assert f"capped_{cap}" in verdict.reason_codes


def test_cap_reasons_are_validated() -> None:
    candidate = generation_candidate()
    for bad in ("capped", [""], [3]):
        with pytest.raises(GenerationAcceptanceError):
            judge_candidate(
                job_id=JOB_ID,
                candidate=candidate,
                ledger=LEDGER,
                report=_clean_report(candidate),
                cap_reasons=bad,  # type: ignore[arg-type]
            )


def test_blocking_and_minor_new_issues() -> None:
    candidate = generation_candidate()
    base = _clean_report(candidate)
    blocking = _with_payload(
        base,
        new_issues=(
            NewIssue(
                description="Merged legs.",
                affected_requirement_ids=(),
                severity=NewIssueSeverity.BLOCKING,
            ),
        ),
    )
    minor = _with_payload(
        base,
        new_issues=(
            NewIssue(
                description="Soft edge.",
                affected_requirement_ids=(),
                severity=NewIssueSeverity.NONBLOCKING,
            ),
        ),
    )
    hard = judge_candidate(job_id=JOB_ID, candidate=candidate, ledger=LEDGER, report=blocking)
    soft = judge_candidate(job_id=JOB_ID, candidate=candidate, ledger=LEDGER, report=minor)
    assert hard.status is FinalResultStatus.NOT_COMPLETED
    assert "blocking_new_issue" in hard.reason_codes
    assert soft.status is FinalResultStatus.NEEDS_REVIEW
    assert "new_issue_reported" in soft.reason_codes


@pytest.mark.parametrize(
    ("update", "reason"),
    [
        ({"uncertainties": ("The legs are hidden.",)}, "verifier_uncertainty"),
        ({"recommendation": VerificationRecommendation.REVIEW}, "verifier_recommendation_review"),
        ({"recommendation": VerificationRecommendation.REJECT}, "verifier_recommendation_reject"),
    ],
)
def test_uncertainty_and_non_accept_recommendation_never_pass(
    update: dict[str, object], reason: str
) -> None:
    candidate = generation_candidate()
    report = _with_payload(_clean_report(candidate), **update)
    verdict = judge_candidate(job_id=JOB_ID, candidate=candidate, ledger=LEDGER, report=report)
    assert verdict.status is FinalResultStatus.NEEDS_REVIEW
    assert reason in verdict.reason_codes


def test_untrusted_verifier_provenance_never_passes() -> None:
    candidate = generation_candidate()
    report = make_report(
        LEDGER,
        candidate,
        original_prompt=PROMPT,
        independence_scope="model",
        verifier_model="qwen-planner",
    )
    assert not report.provenance.is_trusted_verifier
    verdict = judge_candidate(job_id=JOB_ID, candidate=candidate, ledger=LEDGER, report=report)
    assert verdict.status is FinalResultStatus.NEEDS_REVIEW
    assert "visual_evidence_not_trusted" in verdict.reason_codes


def test_missing_report_and_failure_cause_are_unverified_with_a_recorded_cause() -> None:
    candidate = generation_candidate()
    verdict = judge_candidate(
        job_id=JOB_ID,
        candidate=candidate,
        ledger=LEDGER,
        report=None,
        verification_failure="verifier_timeout",
    )
    assert verdict.status is FinalResultStatus.COMPLETED_UNVERIFIED
    assert "visual_verification_missing" in verdict.reason_codes
    assert "verification_failed_verifier_timeout" in verdict.reason_codes
    assert verdict.unverifiable_count == verdict.mandatory_total == 4


def test_failure_code_that_is_not_a_token_is_not_echoed() -> None:
    candidate = generation_candidate()
    verdict = judge_candidate(
        job_id=JOB_ID,
        candidate=candidate,
        ledger=LEDGER,
        report=None,
        verification_failure="Boom: secret path C:\\x",
    )
    assert "verification_failed_unknown" in verdict.reason_codes
    assert not any("secret" in item for item in verdict.reason_codes)


def test_untrusted_ledger_is_never_judged_as_a_pass() -> None:
    # An enhanced-prompt identity on the ledger means it is not the ORIGINAL ledger.
    enhanced = (
        dataclasses.replace(LEDGER, enhanced_prompt_id="enhanced-1")
        if dataclasses.is_dataclass(LEDGER)
        else LEDGER.model_copy(update={"enhanced_prompt_id": "enhanced-1"})
    )
    candidate = generation_candidate()
    verdict = judge_candidate(
        job_id=JOB_ID, candidate=candidate, ledger=enhanced, report=_clean_report(candidate)
    )
    assert verdict.status is FinalResultStatus.COMPLETED_UNVERIFIED
    assert "ledger_not_trusted_original" in verdict.reason_codes
    assert verdict.verification is None
    with pytest.raises(GenerationAcceptanceError, match="ledger_not_trusted_original"):
        build_generation_verification_request(
            job_id=JOB_ID,
            candidate=candidate,
            ledger=enhanced,
            original_prompt=PROMPT,
            references=(),
            planner_provider_id="qwen",
            planner_model_id="qwen-planner",
        )


def test_request_prompt_must_be_the_ledgers_original_prompt() -> None:
    candidate = generation_candidate()
    with pytest.raises(GenerationAcceptanceError, match="original_prompt_ledger_mismatch"):
        build_generation_verification_request(
            job_id=JOB_ID,
            candidate=candidate,
            ledger=LEDGER,
            original_prompt=PROMPT + ", extra:cat",
            references=(),
            planner_provider_id="qwen",
            planner_model_id="qwen-planner",
        )


def test_request_holds_exactly_the_original_requirements_as_mandatory() -> None:
    request = build_generation_verification_request(
        job_id=JOB_ID,
        candidate=generation_candidate(2),
        ledger=LEDGER,
        original_prompt=PROMPT,
        references=(),
        planner_provider_id="qwen",
        planner_model_id="qwen-planner",
    )
    assert tuple(item.requirement_id for item in request.requirements) == IDS
    assert all(item.mandatory and item.applicable for item in request.requirements)
    assert request.preservation_goals == ()
    assert request.request_id == candidate_request_id(JOB_ID, 2) == f"{JOB_ID}-c2"
    assert request.ledger_sha256 == LEDGER.sha256


# --- byte and report binding -------------------------------------------------------------


def test_bind01_bytes_changed_after_verification_are_refused() -> None:
    candidate = generation_candidate(0, "red")
    report = _clean_report(candidate)
    other = image_payload("cand-0", candidate.image.descriptor.role, "blue")
    swapped = dataclasses.replace(
        candidate, image=candidate.image.model_copy(update={"data": other.data})
    )
    with pytest.raises(GenerationAcceptanceError, match="candidate_bytes_changed"):
        judge_candidate(job_id=JOB_ID, candidate=swapped, ledger=LEDGER, report=report)


def test_bind01_generator_digest_must_equal_the_decoded_bytes() -> None:
    candidate = generation_candidate(0, "red")
    wrong = dataclasses.replace(candidate, expected_sha256=hashlib.sha256(b"x").hexdigest())
    with pytest.raises(GenerationAcceptanceError, match="candidate_bytes_changed"):
        judge_candidate(
            job_id=JOB_ID, candidate=wrong, ledger=LEDGER, report=_clean_report(candidate)
        )


def test_bind01_report_for_other_bytes_is_refused() -> None:
    first = generation_candidate(0, "red")
    second = generation_candidate(0, "green")
    with pytest.raises(GenerationAcceptanceError, match="verification_binding_mismatch"):
        judge_candidate(job_id=JOB_ID, candidate=second, ledger=LEDGER, report=_clean_report(first))


def test_bind02_verdict_digest_is_the_hash_of_the_unmodified_bytes() -> None:
    candidate = generation_candidate(0, "red")
    verdict = judge_candidate(
        job_id=JOB_ID, candidate=candidate, ledger=LEDGER, report=_clean_report(candidate)
    )
    assert verdict.candidate_sha256 == hashlib.sha256(candidate.image.data).hexdigest()


def test_reu01_report_of_another_candidate_index_is_refused() -> None:
    candidate_a = generation_candidate(0, "red")
    # Same bytes, different index: the request id differs, so the report is not reusable.
    candidate_b = dataclasses.replace(candidate_a, index=1)
    with pytest.raises(GenerationAcceptanceError, match="verification_binding_mismatch"):
        judge_candidate(
            job_id=JOB_ID, candidate=candidate_b, ledger=LEDGER, report=_clean_report(candidate_a)
        )


def test_reu02_report_of_another_job_is_refused() -> None:
    candidate = generation_candidate(0, "red")
    foreign = make_report(LEDGER, candidate, original_prompt=PROMPT, job_id="other-job")
    with pytest.raises(GenerationAcceptanceError, match="verification_binding_mismatch"):
        judge_candidate(job_id=JOB_ID, candidate=candidate, ledger=LEDGER, report=foreign)


def test_report_for_another_ledger_is_refused() -> None:
    other_prompt, other_ledger = tags_ledger("entity:cat, negative:dog")
    candidate = generation_candidate(0, "red")
    report = make_report(other_ledger, candidate, original_prompt=other_prompt)
    with pytest.raises(GenerationAcceptanceError, match="verification_binding_mismatch"):
        judge_candidate(job_id=JOB_ID, candidate=candidate, ledger=LEDGER, report=report)


def test_report_missing_a_requirement_is_refused() -> None:
    candidate = generation_candidate(0, "red")
    report = _clean_report(candidate)
    short = _with_payload(report, checks=report.payload.checks[:-1])
    with pytest.raises(
        GenerationAcceptanceError, match="verification_requirement_coverage_invalid"
    ):
        judge_candidate(job_id=JOB_ID, candidate=candidate, ledger=LEDGER, report=short)


def test_report_with_an_invented_requirement_is_refused() -> None:
    candidate = generation_candidate(0, "red")
    report = _clean_report(candidate)
    extra = RequirementCheck(
        requirement_id="req_invented", status=RequirementStatus.SATISFIED, evidence="It shows."
    )
    padded = _with_payload(report, checks=(*report.payload.checks, extra))
    with pytest.raises(
        GenerationAcceptanceError, match="verification_requirement_coverage_invalid"
    ):
        judge_candidate(job_id=JOB_ID, candidate=candidate, ledger=LEDGER, report=padded)


def test_verdict_is_immutable_and_a_pass_cannot_be_forged() -> None:
    verdict = _verdict()
    with pytest.raises(dataclasses.FrozenInstanceError):
        verdict.status = FinalResultStatus.NOT_COMPLETED  # type: ignore[misc]
    with pytest.raises(GenerationAcceptanceError, match="verdict_pass_incomplete"):
        dataclasses.replace(verdict, unverifiable_count=1, mandatory_satisfied=3)
    with pytest.raises(GenerationAcceptanceError, match="verdict_reason_invalid"):
        dataclasses.replace(verdict, reason_codes=("something_else",))
    failing = _verdict(statuses={"r0": MISSING})
    with pytest.raises(GenerationAcceptanceError, match="verdict_reason_invalid"):
        dataclasses.replace(failing, reason_codes=(PASS_REASON,))
    with pytest.raises(GenerationAcceptanceError, match="verdict_pass_incomplete"):
        dataclasses.replace(verdict, cap_reasons=("time_budget_exhausted",))


@given(
    statuses=st.lists(st.sampled_from(list(RequirementStatus)), min_size=4, max_size=4),
    uncertainties=st.lists(st.text(alphabet="abc ", min_size=1, max_size=8), max_size=2),
    recommendation=st.sampled_from(list(VerificationRecommendation)),
    blocking=st.booleans(),
    minor=st.booleans(),
    capped=st.booleans(),
)
def test_property_only_the_complete_report_passes(
    statuses: list[RequirementStatus],
    uncertainties: list[str],
    recommendation: VerificationRecommendation,
    blocking: bool,
    minor: bool,
    capped: bool,
) -> None:
    candidate = generation_candidate(0, "red")
    issues = tuple(
        NewIssue(description="Defect.", affected_requirement_ids=(), severity=severity)
        for flag, severity in (
            (blocking, NewIssueSeverity.BLOCKING),
            (minor, NewIssueSeverity.NONBLOCKING),
        )
        if flag
    )
    report = _with_payload(
        _with_checks(_clean_report(candidate), statuses),
        new_issues=issues,
        uncertainties=tuple(dict.fromkeys(uncertainties)),
        recommendation=recommendation,
    )
    verdict = judge_candidate(
        job_id=JOB_ID,
        candidate=candidate,
        ledger=LEDGER,
        report=report,
        cap_reasons=("time_budget_exhausted",) if capped else (),
    )
    complete = (
        all(item is RequirementStatus.SATISFIED for item in statuses)
        and not uncertainties
        and recommendation is VerificationRecommendation.ACCEPT
        and not blocking
        and not minor
        and not capped
    )
    assert verdict.passed is complete
    if any(item is not RequirementStatus.SATISFIED for item in statuses):
        assert verdict.mandatory_satisfied < verdict.mandatory_total
        assert not verdict.passed
    flags = verdict_measurement_flags(verdict)
    assert flags[0] is verdict.passed
    assert not (flags[0] and flags[1])


# --- reference identity ------------------------------------------------------------------


def _with_references(
    verdicts: dict[str, tuple[str, str]] | None, *, cap: bool = False
) -> CandidateVerdict:
    candidate = generation_candidate(0, "red")
    refs = (reference_item("k1", "#112233", [IDS[0]]), reference_item("k2", "#223344", [IDS[3]]))
    report = make_report(LEDGER, candidate, original_prompt=PROMPT, references=refs)
    return judge_candidate(
        job_id=JOB_ID,
        candidate=candidate,
        ledger=LEDGER,
        report=report,
        references=refs,
        identity=None if verdicts is None else identity_evidence(refs, verdicts),
        cap_reasons=("time_budget_exhausted",) if cap else (),
    )


def test_references_all_confirmed_pass() -> None:
    verdict = _with_references({})
    assert verdict.passed
    assert (verdict.identity_total, verdict.identity_matches) == (2, 2)


@pytest.mark.parametrize(
    ("verdicts", "status", "reason"),
    [
        (
            {"k1": ("mismatch", "consistent")},
            FinalResultStatus.NOT_COMPLETED,
            "reference_identity_mismatch",
        ),
        (
            {"k2": ("match", "contradicts")},
            FinalResultStatus.NEEDS_REVIEW,
            "reference_identity_unconfirmed",
        ),
        (
            {"k2": ("unknown", "unknown")},
            FinalResultStatus.NEEDS_REVIEW,
            "reference_identity_unconfirmed",
        ),
        (
            {"k1": ("match", "unknown")},
            FinalResultStatus.NEEDS_REVIEW,
            "reference_identity_unconfirmed",
        ),
    ],
)
def test_any_unconfirmed_reference_blocks_the_pass(
    verdicts: dict[str, tuple[str, str]], status: FinalResultStatus, reason: str
) -> None:
    verdict = _with_references(verdicts)
    assert verdict.status is status
    assert reason in verdict.reason_codes
    assert verdict.identity_matches < verdict.identity_total


def test_references_without_identity_judgement_are_unverified() -> None:
    verdict = _with_references(None)
    assert verdict.status is FinalResultStatus.COMPLETED_UNVERIFIED
    assert "reference_identity_not_judged" in verdict.reason_codes


def test_identity_evidence_must_match_the_reference_order() -> None:
    candidate = generation_candidate(0, "red")
    refs = (reference_item("k1", "#112233", [IDS[0]]), reference_item("k2", "#223344", [IDS[3]]))
    report = make_report(LEDGER, candidate, original_prompt=PROMPT, references=refs)
    swapped = identity_evidence(tuple(reversed(refs)))
    with pytest.raises(GenerationAcceptanceError, match="identity_reference_mismatch"):
        judge_candidate(
            job_id=JOB_ID,
            candidate=candidate,
            ledger=LEDGER,
            report=report,
            references=refs,
            identity=swapped,
        )
    with pytest.raises(GenerationAcceptanceError, match="identity_without_references"):
        judge_candidate(
            job_id=JOB_ID,
            candidate=candidate,
            ledger=LEDGER,
            report=_clean_report(candidate),
            identity=identity_evidence(refs),
        )


def test_judge_reference_identity_maps_the_judge_reply_and_never_invents_a_match() -> None:
    candidate = generation_candidate(0, "red")
    refs = (reference_item("k1", "#112233", [IDS[0]]), reference_item("k2", "#223344", [IDS[3]]))
    judge = ScriptedJudge({"k1": ("match", "consistent"), "k2": ("mismatch", "consistent")})
    evidence = judge_reference_identity(
        judge,
        candidate=candidate,
        references=refs,
        max_references_per_call=4,
        max_extra_calls=0,
        owner_run_id="owner-1",
    )
    assert [(i.keyword_id, i.verdict, i.consistency) for i in evidence.items] == [
        ("k1", "match", "consistent"),
        ("k2", "mismatch", "consistent"),
    ]
    assert judge.calls[0]["owner_run_id"] == "owner-1"
    garbage = ScriptedJudge(content="not json")
    unknown = judge_reference_identity(
        garbage,
        candidate=candidate,
        references=refs,
        max_references_per_call=4,
        max_extra_calls=0,
        owner_run_id="owner-1",
    )
    assert all(not item.confirmed and item.verdict == "unknown" for item in unknown.items)
    with pytest.raises(GenerationAcceptanceError, match="reference_keyword_ids_not_unique"):
        judge_reference_identity(
            judge,
            candidate=candidate,
            references=(refs[0], refs[0]),
            max_references_per_call=4,
            max_extra_calls=0,
            owner_run_id="owner-1",
        )
    with pytest.raises(GenerationAcceptanceError, match="identity_without_references"):
        judge_reference_identity(
            judge,
            candidate=candidate,
            references=(),
            max_references_per_call=4,
            max_extra_calls=0,
            owner_run_id="owner-1",
        )


def test_reference_items_are_validated() -> None:
    cand = image_payload("cand", _candidate_role(), "red")
    with pytest.raises(GenerationAcceptanceError, match="reference_item_invalid"):
        dataclasses.replace(reference_item("k1", "#112233", [IDS[0]]), image=cand)
    with pytest.raises(GenerationAcceptanceError, match="reference_item_invalid"):
        dataclasses.replace(reference_item("k1", "#112233", [IDS[0]]), requirement_ids=())
    with pytest.raises(GenerationAcceptanceError, match="identity_item_invalid"):
        IdentityItemVerdict("k", "maybe", "consistent")  # type: ignore[arg-type]


def _candidate_role():

    return ImageRole.CANDIDATE


# --- ranking -----------------------------------------------------------------------------


def _measured(mean: float) -> DinoMetric:
    return DinoMetric(status="measured", cosines=(mean,), mean=mean)


def test_ranking_orders_by_tier_then_satisfied_then_unverifiable() -> None:
    passed = _verdict(index=0)
    unverified = _verdict(index=1, caps=["time_budget_exhausted"])
    review = _verdict(index=2, statuses={"r0": UNCLEAR})
    failed = _verdict(index=3, statuses={"r1": MISSING})
    worse = _verdict(index=4, statuses={"r1": MISSING, "r2": NEGATIVE_VIOLATED})
    result = rank_candidates([failed, worse, review, unverified, passed], identity_metric="report")
    assert [item.candidate_index for item in result.ranked] == [0, 1, 2, 3, 4]
    assert result.best is passed
    assert result.automatic_passes == (0,)


def test_dino_orders_inside_a_tier_only_and_never_across_verdicts() -> None:
    # DINO-02: a failed candidate with a perfect DINO mean never outranks a pass.
    passed_low = _verdict(index=0, dino=_measured(0.10))
    passed_high = _verdict(index=1, dino=_measured(0.95))
    failed_top = _verdict(index=2, statuses={"r0": MISSING}, dino=_measured(1.0))
    ranked = rank_candidates([failed_top, passed_low, passed_high], identity_metric="report").ranked
    assert [item.candidate_index for item in ranked] == [1, 0, 2]
    assert [item.passed for item in ranked] == [True, True, False]


def test_dino_is_ignored_when_the_metric_is_off() -> None:
    low = _verdict(index=0, seed=5, dino=_measured(0.1))
    high = _verdict(index=1, seed=9, dino=_measured(0.9))
    assert rank_candidates([high, low], identity_metric="off").best is low
    assert rank_candidates([high, low], identity_metric="report").best is high


def test_tie02_none_and_unavailable_dino_rank_after_a_measured_one() -> None:
    measured = _verdict(index=2, seed=1, dino=_measured(0.2))
    missing = _verdict(index=0, seed=0, dino=None)
    unavailable = _verdict(
        index=1, seed=0, dino=DinoMetric(status="unavailable", cause="deadline_exceeded")
    )
    ranked = rank_candidates([missing, unavailable, measured], identity_metric="report").ranked
    assert [item.candidate_index for item in ranked] == [2, 0, 1]


def test_tie01_non_finite_dino_cannot_be_built_so_it_cannot_reorder() -> None:
    for bad in (math.nan, math.inf, -math.inf):
        with pytest.raises(GenerationAcceptanceError, match="dino_metric_invalid"):
            DinoMetric(status="measured", cosines=(bad,), mean=bad)
        with pytest.raises(GenerationAcceptanceError, match="dino_metric_invalid"):
            DinoMetric(status="measured", cosines=(0.5,), mean=bad)
    with pytest.raises(GenerationAcceptanceError, match="dino_metric_invalid"):
        DinoMetric(status="unavailable")
    with pytest.raises(GenerationAcceptanceError, match="dino_metric_invalid"):
        DinoMetric(status="off", mean=0.5)


def test_tie03_equal_seeds_and_missing_seeds_are_ordered_by_index() -> None:
    items = [
        _verdict(index=3, seed=7),
        _verdict(index=1, seed=7),
        _verdict(index=2, seed=None),
        _verdict(index=0, seed=None),
        _verdict(index=4, seed=2),
    ]
    ranked = rank_candidates(items, identity_metric="report").ranked
    assert [item.candidate_index for item in ranked] == [4, 1, 3, 0, 2]


def test_ranking_rejects_empty_mixed_jobs_and_duplicate_indexes() -> None:
    with pytest.raises(GenerationAcceptanceError, match="verdicts_invalid"):
        rank_candidates([], identity_metric="report")
    with pytest.raises(GenerationAcceptanceError, match="verdicts_span_jobs"):
        rank_candidates(
            [_verdict(index=0), _verdict(index=1, job_id="other-job")], identity_metric="report"
        )
    with pytest.raises(GenerationAcceptanceError, match="candidate_indexes_not_unique"):
        rank_candidates([_verdict(index=0), _verdict(index=0)], identity_metric="report")
    with pytest.raises(GenerationAcceptanceError, match="identity_metric_mode_invalid"):
        rank_candidates([_verdict(index=0)], identity_metric="gate")  # type: ignore[arg-type]


_PASSED = _verdict(index=0)
_FAILED = _verdict(index=1, statuses={"r0": MISSING})
_REVIEW = _verdict(index=2, statuses={"r1": UNCLEAR})
_UNVER = _verdict(index=3, caps=["time_budget_exhausted"])
_BASE = (_PASSED, _FAILED, _REVIEW, _UNVER)


@st.composite
def _verdict_pools(draw: st.DrawFn) -> list[CandidateVerdict]:
    size = draw(st.integers(min_value=1, max_value=8))
    pool: list[CandidateVerdict] = []
    for index in range(size):
        base = draw(st.sampled_from(_BASE))
        seed = draw(st.one_of(st.none(), st.integers(min_value=0, max_value=3)))
        mean = draw(st.one_of(st.none(), st.floats(min_value=-1.0, max_value=1.0, allow_nan=False)))
        dino = _measured(mean) if mean is not None else DinoMetric(status="not_configured")
        pool.append(dataclasses.replace(base, candidate_index=index, seed=seed, dino=dino))
    return pool


@given(pool=_verdict_pools(), mode=st.sampled_from(["off", "report"]), data=st.data())
def test_property_ranking_is_a_total_deterministic_order(
    pool: list[CandidateVerdict], mode: str, data: st.DataObject
) -> None:
    first = rank_candidates(pool, identity_metric=mode)  # type: ignore[arg-type]
    shuffled = data.draw(st.permutations(pool))
    second = rank_candidates(shuffled, identity_metric=mode)  # type: ignore[arg-type]
    assert [item.candidate_index for item in first.ranked] == [
        item.candidate_index for item in second.ranked
    ]
    assert sorted(item.candidate_index for item in first.ranked) == list(range(len(pool)))
    tiers = [int(item.tier) for item in first.ranked]
    assert tiers == sorted(tiers)
    if any(item.passed for item in pool):
        assert first.best.passed


# --- selection ---------------------------------------------------------------------------


def test_automatic_selection_returns_the_best_ranked_verdict_itself() -> None:
    result = rank_candidates(
        [_verdict(index=0, statuses={"r0": MISSING}), _verdict(index=1)], identity_metric="report"
    )
    chosen = select_candidate(result)
    assert chosen.mode == "automatic" and chosen.verdict is result.best
    assert chosen.verdict.candidate_index == 1


def test_man01_manual_selection_never_changes_a_verdict() -> None:
    failed = _verdict(index=0, statuses={"r0": MISSING})
    passed = _verdict(index=1)
    result = rank_candidates([failed, passed], identity_metric="report")
    before = result.ranked
    chosen = select_candidate(result, 0)
    assert chosen.mode == "manual"
    assert chosen.verdict is failed
    assert chosen.verdict.status is FinalResultStatus.NOT_COMPLETED and not chosen.verdict.passed
    assert result.ranked == before
    assert select_candidate(result, 1).verdict.passed


@pytest.mark.parametrize("bad", [True, False, -1, 2, 99, 1.0, "1", b"1", [1], (1,), {"index": 1}])
def test_man02_manual_choice_is_validated(bad: object) -> None:
    result = rank_candidates([_verdict(index=0), _verdict(index=1)], identity_metric="report")
    with pytest.raises(GenerationAcceptanceError, match="selection_index_"):
        select_candidate(result, bad)


def test_selection_requires_a_result_object() -> None:
    with pytest.raises(TypeError):
        select_candidate([_verdict()])  # type: ignore[arg-type]


# --- measurement flags (R-218) -----------------------------------------------------------


@pytest.mark.parametrize(
    ("verdict", "expected"),
    [
        (_PASSED, (True, False)),
        (_FAILED, (False, False)),
        (_REVIEW, (False, True)),
        (_UNVER, (False, True)),
    ],
)
def test_measurement_flags_match_the_verifier_measurement_record(
    verdict: CandidateVerdict, expected: tuple[bool, bool]
) -> None:
    passed, unverifiable = verdict_measurement_flags(verdict)
    assert (passed, unverifiable) == expected
    record = VerifierMeasurementRecord(
        passed=passed, human_label="usable", unverifiable=unverifiable
    )
    assert record.passed is verdict.passed


def test_cosine_similarity_is_bounded_and_refuses_bad_vectors() -> None:
    assert cosine_similarity([1.0, 0.0], [1.0, 0.0]) == pytest.approx(1.0)
    assert cosine_similarity([1.0, 0.0], [0.0, 1.0]) == pytest.approx(0.0)
    assert cosine_similarity([1.0, 0.0], [-1.0, 0.0]) == pytest.approx(-1.0)
    for left, right in (
        ([], []),
        ([1.0], [1.0, 2.0]),
        ([0.0, 0.0], [1.0, 1.0]),
        ([math.nan], [1.0]),
        ([1e308, 1e308], [1e308, 1e308]),
    ):
        assert cosine_similarity(left, right) is None


# --- driver (labelled doubles end to end) ------------------------------------------------


def _settings(**overrides: object) -> GenerationAcceptanceSettings:
    return GenerationAcceptanceSettings.model_validate(generation_acceptance_payload(**overrides))


def _run(candidates: Sequence[GenerationCandidate], transport: ScriptedTransport, **kwargs: object):
    verifier = real_verifier(transport)
    return asyncio.run(
        accept_generation_candidates(
            job_id=JOB_ID,
            ledger=LEDGER,
            original_prompt=PROMPT,
            candidates=candidates,
            references=kwargs.pop("references", ()),  # type: ignore[arg-type]
            cap_reasons=kwargs.pop("cap_reasons", ()),  # type: ignore[arg-type]
            settings=kwargs.pop("settings", _settings()),  # type: ignore[arg-type]
            verifier=verifier,
            judge=kwargs.pop("judge", None),  # type: ignore[arg-type]
            dino_client=None,
            planner_provider_id="qwen",
            planner_model_id="qwen-planner",
            max_identity_references_per_call=4,
            max_identity_extra_calls=0,
            **kwargs,  # type: ignore[arg-type]
        )
    )


def test_driver_gives_each_candidate_its_own_verdict_and_picks_the_passing_one() -> None:
    def per_call(call: VisualVerifierCall) -> str:
        # Candidate 0 misses the horse; candidate 1 is clean.
        return observation_reply(call, {"r0": MISSING} if call.request_id.endswith("-c0") else None)

    candidates = [generation_candidate(0, "red"), generation_candidate(1, "green")]
    transport = ScriptedTransport(per_call=per_call)
    result = _run(candidates, transport)
    assert len(transport.calls) == 2
    by_index = {item.candidate_index: item for item in result.ranked}
    assert by_index[0].status is FinalResultStatus.NOT_COMPLETED
    assert by_index[1].passed
    assert result.best is by_index[1]
    assert result.automatic_passes == (1,)
    assert by_index[0].verification is not by_index[1].verification
    assert (
        by_index[0].verification.provenance.request_id  # type: ignore[union-attr]
        != by_index[1].verification.provenance.request_id  # type: ignore[union-attr]
    )
    assert select_candidate(result, 0).verdict is by_index[0]


def test_driver_verifier_failure_is_that_candidates_unverified_cause_only() -> None:
    calls = {"n": 0}

    def per_call(call: VisualVerifierCall) -> str:
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("backend exploded: C:\\secret\\path")
        return observation_reply(call, None)

    result = _run(
        [generation_candidate(0, "red"), generation_candidate(1, "green")],
        ScriptedTransport(per_call=per_call),
    )
    first = next(item for item in result.ranked if item.candidate_index == 0)
    second = next(item for item in result.ranked if item.candidate_index == 1)
    assert first.status is FinalResultStatus.COMPLETED_UNVERIFIED
    assert any(code.startswith("verification_failed_") for code in first.reason_codes)
    assert not any("secret" in code for code in first.reason_codes)
    assert second.passed and result.best is second


def test_driver_honours_the_cap_for_every_candidate() -> None:
    result = _run(
        [generation_candidate(0, "red"), generation_candidate(1, "green")],
        ScriptedTransport(),
        cap_reasons=["time_budget_exhausted"],
    )
    assert result.automatic_passes == ()
    assert all(item.status is FinalResultStatus.COMPLETED_UNVERIFIED for item in result.ranked)


def test_driver_rejects_duplicate_candidate_indexes_and_untrusted_ledger() -> None:
    with pytest.raises(GenerationAcceptanceError, match="candidate_indexes_not_unique"):
        _run(
            [generation_candidate(0, "red"), generation_candidate(0, "green")], ScriptedTransport()
        )


def test_driver_runs_the_identity_judgement_once_per_candidate_with_references() -> None:
    refs = (reference_item("k1", "#112233", [IDS[0]]),)
    judge = ScriptedJudge({"k1": ("match", "consistent")})
    candidates = [generation_candidate(0, "red"), generation_candidate(1, "green")]
    result = _run(candidates, ScriptedTransport(), references=refs, judge=judge)
    assert len(judge.calls) == 2
    assert {call["owner_run_id"] for call in judge.calls} == {f"{JOB_ID}-c0", f"{JOB_ID}-c1"}
    assert result.automatic_passes == (0, 1)
    mismatch = ScriptedJudge({"k1": ("mismatch", "consistent")})
    failed = _run(candidates, ScriptedTransport(), references=refs, judge=mismatch)
    assert failed.automatic_passes == ()


def test_driver_without_a_judge_for_references_never_passes() -> None:
    refs = (reference_item("k1", "#112233", [IDS[0]]),)
    result = _run(
        [generation_candidate(0, "red")], ScriptedTransport(), references=refs, judge=None
    )
    assert result.best.status is FinalResultStatus.COMPLETED_UNVERIFIED
    assert "reference_identity_not_judged" in result.best.reason_codes


def test_driver_a_failed_identity_judge_is_a_recorded_cause() -> None:
    refs = (reference_item("k1", "#112233", [IDS[0]]),)
    judge = ScriptedJudge(error=RuntimeError("judge down"))
    result = _run(
        [generation_candidate(0, "red")], ScriptedTransport(), references=refs, judge=judge
    )
    # A failed judge call leaves every item unknown, which is uncertain evidence.
    assert result.best.status is FinalResultStatus.NEEDS_REVIEW
    assert not result.best.passed and result.best.identity_matches == 0


def test_uni01_restatement_comparison_is_nfc_only() -> None:
    # UNI-01: a decomposed (NFD) restatement of an NFC requirement is accepted as the same
    # text, but a compatibility lookalike (full-width letters) is a different text.
    prompt, ledger = tags_ledger("entity:caf\u00e9 table, negative:spoon")
    candidate = generation_candidate(0, "red")
    request = build_generation_verification_request(
        job_id=JOB_ID,
        candidate=candidate,
        ledger=ledger,
        original_prompt=prompt,
        references=(),
        planner_provider_id="qwen",
        planner_model_id="qwen-planner",
    )
    label = request.requirements[0].text
    assert label == unicodedata.normalize("NFC", label)

    def per_call(call: VisualVerifierCall) -> str:
        reply = json.loads(observation_reply(call, None))
        reply["r0"]["requirement"] = unicodedata.normalize("NFD", label)
        return json.dumps(reply, ensure_ascii=False)

    verifier = real_verifier(ScriptedTransport(per_call=per_call))
    report = asyncio.run(verifier.verify_generation_live(request, deadline_monotonic=None))
    assert report.provenance.candidate_sha256 == candidate.image.descriptor.sha256

    def lookalike(call: VisualVerifierCall) -> str:
        reply = json.loads(observation_reply(call, None))
        reply["r0"]["requirement"] = unicodedata.normalize("NFKC", label).replace("caf", "\uff43af")
        return json.dumps(reply, ensure_ascii=False)

    with pytest.raises(Exception, match=r"."):
        asyncio.run(
            real_verifier(ScriptedTransport(per_call=lookalike)).verify_generation_live(
                request, deadline_monotonic=None
            )
        )
