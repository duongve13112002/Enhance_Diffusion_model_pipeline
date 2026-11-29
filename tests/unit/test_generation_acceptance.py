"""GEN-SELECT-ACCEPT: verdict allowlist, byte binding, ranking, selection and the driver.

The verifier transport, identity judge and DINO backend are labelled doubles (see
``generation_acceptance_doubles``); nothing here is live inference. The pre-mortem
attack IDs (VER, TIE, MAN, REU, DINO, NEG, BIND, UNI) are named in each test.
"""

from __future__ import annotations

import asyncio
import dataclasses
import functools
import hashlib
import json
import math
import unicodedata
from collections.abc import Sequence
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.audit_plan import RequirementKind, RequirementStatus
from image_correction.config import GenerationAcceptanceSettings
from image_correction.editor_contracts import ImageRole
from image_correction.generation_acceptance import (
    PASS_REASON,
    CandidateVerdict,
    DinoMetric,
    GenerationAcceptanceError,
    GenerationAcceptanceResult,
    GenerationCandidate,
    GenerationCountGate,
    IdentityItemVerdict,
    VerdictTier,
    build_generation_verification_request,
    candidate_request_id,
    cosine_similarity,
    judge_reference_identity,
    ledger_requirements_sha256,
    rank_candidates,
    references_sha256,
    resolve_selection,
    select_candidate,
    verdict_measurement_flags,
)
from image_correction.generation_acceptance import (
    accept_generation_candidates as _accept_generation_candidates,
)
from image_correction.generation_acceptance import (
    judge_candidate as _judge_candidate,
)
from image_correction.result_gate import FinalResultStatus
from image_correction.verification_contracts import (
    NewIssue,
    NewIssueSeverity,
    RequirementCheck,
    VerificationRecommendation,
)
from image_correction.verifier_switch import VerifierMeasurementRecord
from image_correction.visual_verifier import (
    GenerationVerificationReport,
    VerificationRequirementInput,
    VisualVerifierCall,
)
from tests.config_factories import generation_acceptance_payload
from tests.unit.generation_acceptance_doubles import (
    DIFFERENT,
    INDEX_SEED,
    JOB_ID,
    LISTED_GATE,
    MISSING,
    NEGATIVE_VIOLATED,
    UNCLEAR,
    ScriptedJudge,
    ScriptedTransport,
    count_ledger,
    generation_candidate,
    identity_evidence,
    image_payload,
    make_report,
    observation_reply,
    real_verifier,
    reference_item,
    report_for_request,
    tags_ledger,
)

PROMPT, LEDGER = tags_ledger()


def judge_candidate(**kwargs: Any) -> CandidateVerdict:
    """``judge_candidate`` under the profile these tests stand for (decision 537), unless a
    test names its own gate."""

    kwargs.setdefault("count_gate", LISTED_GATE)
    return _judge_candidate(**kwargs)


async def accept_generation_candidates(**kwargs: Any) -> GenerationAcceptanceResult:
    kwargs.setdefault("count_gate", LISTED_GATE)
    return await _accept_generation_candidates(**kwargs)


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


def _unverified(index: int) -> CandidateVerdict:
    """A verdict whose verification was never obtained (no cap, so it can share a job)."""

    return judge_candidate(
        job_id=JOB_ID,
        candidate=generation_candidate(index, f"#{index * 7 % 256:02x}0000", seed=INDEX_SEED),
        ledger=LEDGER,
        report=None,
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
    # NEG-02: "Two horses" is its own count requirement (bound to "horses"), so a wrong number
    # violates it and the shown number passes.
    from image_correction.language_fields import CountReading

    prompt, ledger = count_ledger(
        readings={1: CountReading("total", 2, None, "single", False, "horses")}, tags=("en",)
    )
    (key,) = (
        f"r{index}"
        for index, item in enumerate(ledger.requirements)
        if item.kind is RequirementKind.COUNT
    )
    candidate = generation_candidate()
    # The verifier's own status decides here (decision 317(1) verifier_status); the
    # qualified-route gate is covered in test_count_routes.
    gate = GenerationCountGate(
        enforcement="verifier_status", route="vlm", attesting_providers=("local",)
    )
    for statuses, shown, passed in (({key: DIFFERENT}, 3, False), ({}, 2, True)):
        report = make_report(
            ledger,
            candidate,
            original_prompt=prompt,
            statuses=statuses,
            counts={key: {"requested_form": "exactly", "requested_number": 2, "counted": shown}},
        )
        verdict = judge_candidate(
            job_id=JOB_ID, candidate=candidate, ledger=ledger, report=report, count_gate=gate
        )
        assert verdict.passed is passed
        assert verdict.violated_count == (0 if passed else 1)
        assert verdict.count_basis == "verifier_status_unqualified"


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
    (excluded_target,) = (
        item.id
        for item in LEDGER.requirements
        if item.kind is RequirementKind.ENTITY and item.text == "spoon"
    )
    assert tuple(item.requirement_id for item in request.requirements) == tuple(
        item_id for item_id in IDS if item_id != excluded_target
    )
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


_IDENTITY_CHOICES = (
    ("match", "consistent"),
    ("match", "contradicts"),
    ("match", "unknown"),
    ("mismatch", "consistent"),
    ("unknown", "unknown"),
)


@given(
    statuses=st.lists(st.sampled_from(list(RequirementStatus)), min_size=4, max_size=4),
    uncertainties=st.lists(st.text(alphabet="abc ", min_size=1, max_size=8), max_size=2),
    recommendation=st.sampled_from(list(VerificationRecommendation)),
    blocking=st.booleans(),
    minor=st.booleans(),
    capped=st.booleans(),
    with_references=st.booleans(),
    identity=st.lists(st.sampled_from(_IDENTITY_CHOICES), min_size=2, max_size=2),
    judged=st.booleans(),
    trusted=st.booleans(),
)
def test_property_only_the_complete_evidence_passes(
    statuses: list[RequirementStatus],
    uncertainties: list[str],
    recommendation: VerificationRecommendation,
    blocking: bool,
    minor: bool,
    capped: bool,
    with_references: bool,
    identity: list[tuple[str, str]],
    judged: bool,
    trusted: bool,
) -> None:
    # A pass needs every kind of evidence at once: all requirements satisfied, a clean and
    # accepting report from a trusted verifier, every reference confirmed, and no cap.
    candidate = generation_candidate(0, "red")
    refs = (
        (reference_item("k1", "#112233", [IDS[0]]), reference_item("k2", "#223344", [IDS[3]]))
        if with_references
        else ()
    )
    issues = tuple(
        NewIssue(description="Defect.", affected_requirement_ids=(), severity=severity)
        for flag, severity in (
            (blocking, NewIssueSeverity.BLOCKING),
            (minor, NewIssueSeverity.NONBLOCKING),
        )
        if flag
    )
    base = make_report(
        LEDGER,
        candidate,
        original_prompt=PROMPT,
        references=refs,
        independence_scope="trust_all" if trusted else "model",
        verifier_model="qwen-model" if trusted else "qwen-planner",
    )
    report = _with_payload(
        _with_checks(base, statuses),
        new_issues=issues,
        uncertainties=tuple(dict.fromkeys(uncertainties)),
        recommendation=recommendation,
    )
    verdict = judge_candidate(
        job_id=JOB_ID,
        candidate=candidate,
        ledger=LEDGER,
        report=report,
        references=refs,
        identity=(
            identity_evidence(candidate, refs, {"k1": identity[0], "k2": identity[1]})
            if refs and judged
            else None
        ),
        cap_reasons=("time_budget_exhausted",) if capped else (),
    )
    complete = (
        all(item is RequirementStatus.SATISFIED for item in statuses)
        and not uncertainties
        and recommendation is VerificationRecommendation.ACCEPT
        and not blocking
        and not minor
        and not capped
        and trusted
        and (not refs or (judged and all(item == ("match", "consistent") for item in identity)))
    )
    assert verdict.passed is complete
    if any(item is not RequirementStatus.SATISFIED for item in statuses):
        assert verdict.mandatory_satisfied < verdict.mandatory_total
        assert not verdict.passed
    if refs and not complete:
        assert verdict.identity_matches <= verdict.identity_total == 2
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
        identity=None if verdicts is None else identity_evidence(candidate, refs, verdicts),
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
    swapped = identity_evidence(candidate, tuple(reversed(refs)))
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
            identity=identity_evidence(candidate, refs),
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
        IdentityItemVerdict("k", "maybe", "consistent", "a" * 64)  # type: ignore[arg-type]
    with pytest.raises(GenerationAcceptanceError, match="identity_item_invalid"):
        IdentityItemVerdict("k", "match", "consistent", "not-a-digest")


def _candidate_role():

    return ImageRole.CANDIDATE


# --- ranking -----------------------------------------------------------------------------


def _measured(mean: float) -> DinoMetric:
    return DinoMetric(status="measured", cosines=(mean,), mean=mean)


def test_ranking_orders_by_tier_then_satisfied_then_unverifiable() -> None:
    passed = _verdict(index=0)
    review = _verdict(index=1, statuses={"r0": UNCLEAR})
    unverified = _unverified(index=2)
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
# Report recipes: a verdict is rebuilt per index so its report names that index. The caps
# belong to the job, so a pool draws them once.
_RECIPES: tuple[dict[str, str], ...] = (
    {},
    {"r0": MISSING},
    {"r1": UNCLEAR},
    {"r0": MISSING, "r2": NEGATIVE_VIOLATED},
)


@st.composite
def _verdict_pools(draw: st.DrawFn) -> list[CandidateVerdict]:
    size = draw(st.integers(min_value=1, max_value=8))
    caps = ("time_budget_exhausted",) if draw(st.booleans()) else ()
    pool: list[CandidateVerdict] = []
    for index in range(size):
        statuses = draw(st.sampled_from(_RECIPES))
        seed = draw(st.one_of(st.none(), st.integers(min_value=0, max_value=3)))
        mean = draw(st.one_of(st.none(), st.floats(min_value=-1.0, max_value=1.0, allow_nan=False)))
        dino = _measured(mean) if mean is not None else DinoMetric(status="not_configured")
        pool.append(_verdict(index=index, seed=seed, statuses=statuses, caps=caps, dino=dino))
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
    assert chosen.selection_status == "automatic" and chosen.verdict is result.best
    assert chosen.verdict.candidate_index == 1


def test_man01_manual_selection_never_changes_a_verdict() -> None:
    failed = _verdict(index=0, statuses={"r0": MISSING})
    passed = _verdict(index=1)
    result = rank_candidates([failed, passed], identity_metric="report")
    before = result.ranked
    chosen = select_candidate(result, 0)
    assert chosen.selection_status == "manual"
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


# --- a2 F-01: evidence is bound by the consumer, not by what the producer declares -------


def _request_for(candidate: GenerationCandidate, job_id: str = JOB_ID):
    return build_generation_verification_request(
        job_id=job_id,
        candidate=candidate,
        ledger=LEDGER,
        original_prompt=PROMPT,
        references=(),
        planner_provider_id="qwen",
        planner_model_id="qwen-planner",
    )


def _rewritten_report(candidate: GenerationCandidate, how: str) -> GenerationVerificationReport:
    """The report of an honest verifier that was handed other rows or another prompt."""

    request = _request_for(candidate)
    rows = list(request.requirements)
    prompt = request.original_prompt
    if how == "negation_and_count_rewritten":
        # The reproduced instance: "no spoon" became the entity "a table" and another row (a
        # count there, an attribute in this fixture) became the entity "horses", under the
        # same ids and the same ledger digest.
        rows[2] = VerificationRequirementInput(
            requirement_id=rows[2].requirement_id,
            kind=RequirementKind.ENTITY,
            text="a table",
            mandatory=True,
        )
        rows[1] = VerificationRequirementInput(
            requirement_id=rows[1].requirement_id,
            kind=RequirementKind.ENTITY,
            text="horses",
            mandatory=True,
        )
        prompt = "an enhanced prompt with a table and horses"
    elif how == "text_only":
        rows[0] = rows[0].model_copy(update={"text": rows[0].text + " and a cat"})
    elif how == "kind_only":
        rows[1] = rows[1].model_copy(update={"kind": RequirementKind.ENTITY})
    elif how == "rows_reordered":
        rows[0], rows[3] = rows[3], rows[0]
    elif how == "enhanced_prompt":
        prompt = "an enhanced prompt that adds a unicorn"
    else:
        raise AssertionError(how)
    request = request.model_copy(update={"requirements": tuple(rows), "original_prompt": prompt})
    return report_for_request(request)


@pytest.mark.parametrize(
    "how",
    ["negation_and_count_rewritten", "text_only", "kind_only", "rows_reordered", "enhanced_prompt"],
)
def test_f01a_a_report_that_judged_other_rows_or_prompt_never_binds_to_the_ledger(how: str) -> None:
    candidate = generation_candidate(0, "red")
    report = _rewritten_report(candidate, how)
    # Everything the report declares agrees with the ledger; only the rows it judged differ.
    assert report.provenance.ledger_sha256 == LEDGER.sha256
    assert report.provenance.candidate_sha256 == candidate.image.descriptor.sha256
    assert all(item.status is RequirementStatus.SATISFIED for item in report.payload.checks)
    with pytest.raises(
        GenerationAcceptanceError, match="verification_requirement_binding_mismatch"
    ):
        judge_candidate(job_id=JOB_ID, candidate=candidate, ledger=LEDGER, report=report)


def test_f01a_the_honest_report_and_the_real_verifier_agree_with_the_ledger_digests() -> None:
    candidate = generation_candidate(0, "red")
    honest = _clean_report(candidate)
    assert honest.provenance.requirements_sha256 == ledger_requirements_sha256(LEDGER)
    assert honest.provenance.original_prompt_sha256 == LEDGER.original_prompt_sha256
    verifier = real_verifier(ScriptedTransport())
    live = asyncio.run(verifier.verify_generation_live(_request_for(candidate)))
    assert live.provenance.requirements_sha256 == ledger_requirements_sha256(LEDGER)
    assert live.provenance.original_prompt_sha256 == LEDGER.original_prompt_sha256
    verdict = judge_candidate(job_id=JOB_ID, candidate=candidate, ledger=LEDGER, report=live)
    assert verdict.passed
    assert (verdict.ledger_sha256, verdict.requirements_sha256) == (
        LEDGER.sha256,
        ledger_requirements_sha256(LEDGER),
    )


def test_f01a_a_report_produced_under_other_references_never_binds() -> None:
    refs, first, _ = _two_candidates_with_references()
    # name -> (references the verifier was shown, references the caller holds)
    variants = {
        "other_bytes": ((reference_item("k1", "#999999", [IDS[0]]), refs[1]), refs),
        "dropped": (refs[:1], refs),
        "shown_but_none_held": (refs, ()),
        "reordered": (tuple(reversed(refs)), refs),
        "reassigned": ((reference_item("k1", "#112233", [IDS[1]]), refs[1]), refs),
        "described_otherwise": ((dataclasses.replace(refs[0], description="a cat"), refs[1]), refs),
    }
    for shown, held in variants.values():
        report = make_report(LEDGER, first, original_prompt=PROMPT, references=shown)
        with pytest.raises(
            GenerationAcceptanceError, match="verification_requirement_binding_mismatch"
        ):
            judge_candidate(
                job_id=JOB_ID,
                candidate=first,
                ledger=LEDGER,
                report=report,
                references=held,
                identity=identity_evidence(first, held) if held else None,
            )
    honest = make_report(LEDGER, first, original_prompt=PROMPT, references=refs)
    assert honest.provenance.references_sha256 == references_sha256(refs)


def test_f01a_the_ledger_digest_changes_with_every_judged_row() -> None:
    _, other = tags_ledger("entity:horse, count:three horses, negative:spoon, attribute:black fur")
    assert ledger_requirements_sha256(other) != ledger_requirements_sha256(LEDGER)


def _two_candidates_with_references():
    refs = (reference_item("k1", "#112233", [IDS[0]]), reference_item("k2", "#223344", [IDS[3]]))
    first = generation_candidate(0, "red")
    second = generation_candidate(1, "green")
    return refs, first, second


def test_f01b_identity_evidence_of_another_candidate_is_refused() -> None:
    refs, first, second = _two_candidates_with_references()
    report = make_report(LEDGER, second, original_prompt=PROMPT, references=refs)
    with pytest.raises(GenerationAcceptanceError, match="identity_binding_mismatch"):
        judge_candidate(
            job_id=JOB_ID,
            candidate=second,
            ledger=LEDGER,
            report=report,
            references=refs,
            identity=identity_evidence(first, refs),
        )


def test_f01b_identity_evidence_of_another_job_or_other_reference_bytes_is_refused() -> None:
    refs, first, _ = _two_candidates_with_references()
    report = make_report(LEDGER, first, original_prompt=PROMPT, references=refs)
    for evidence, code in (
        (identity_evidence(first, refs, job_id="other-job"), "identity_binding_mismatch"),
        (
            identity_evidence(
                first,
                (
                    reference_item("k1", "#999999", [IDS[0]]),
                    reference_item("k2", "#223344", [IDS[3]]),
                ),
            ),
            "identity_reference_mismatch",
        ),
    ):
        with pytest.raises(GenerationAcceptanceError, match=code):
            judge_candidate(
                job_id=JOB_ID,
                candidate=first,
                ledger=LEDGER,
                report=report,
                references=refs,
                identity=evidence,
            )


def test_f01b_the_judge_stamps_the_evidence_with_its_candidate_and_references() -> None:
    refs, first, _ = _two_candidates_with_references()
    evidence = judge_reference_identity(
        ScriptedJudge(),
        candidate=first,
        references=refs,
        max_references_per_call=4,
        max_extra_calls=0,
        owner_run_id=candidate_request_id(JOB_ID, first.index),
    )
    assert evidence.candidate_sha256 == hashlib.sha256(first.image.data).hexdigest()
    assert evidence.owner_run_id == f"{JOB_ID}-c0"
    assert evidence.references_sha256 == references_sha256(refs)
    assert [item.reference_sha256 for item in evidence.items] == [
        item.image.descriptor.sha256 for item in refs
    ]
    changed = dataclasses.replace(first, expected_sha256=hashlib.sha256(b"x").hexdigest())
    with pytest.raises(GenerationAcceptanceError, match="candidate_bytes_changed"):
        judge_reference_identity(
            ScriptedJudge(),
            candidate=changed,
            references=refs,
            max_references_per_call=4,
            max_extra_calls=0,
            owner_run_id="owner",
        )


def test_f01c_a_verdict_cannot_carry_another_candidates_report() -> None:
    passed_c0 = _verdict(index=0)
    failing_c1 = _verdict(index=1, statuses={"r0": MISSING})
    assert passed_c0.verification is not None
    # The reproduced instance: flip a failing verdict to a pass with candidate 0's report.
    with pytest.raises(GenerationAcceptanceError, match="verdict_binding_invalid"):
        dataclasses.replace(
            failing_c1,
            status=FinalResultStatus.PASSED_AUTOMATED_CHECKS,
            reason_codes=(PASS_REASON,),
            mandatory_satisfied=4,
            unverifiable_count=0,
            violated_count=0,
            verification=passed_c0.verification,
        )
    # The report alone, without touching status or counters.
    with pytest.raises(GenerationAcceptanceError, match="verdict_binding_invalid"):
        dataclasses.replace(failing_c1, verification=passed_c0.verification)


@pytest.mark.parametrize(
    "change",
    [
        {"candidate_index": 1},
        {"job_id": "other-job"},
        {"candidate_sha256": "0" * 64},
        {"ledger_sha256": "0" * 64},
        {"requirements_sha256": "0" * 64},
        {"original_prompt_sha256": "0" * 64},
        {"references_sha256": "0" * 64},
    ],
)
def test_f01c_every_binding_of_a_verdict_is_rechecked_at_construction(
    change: dict[str, object],
) -> None:
    verdict = _verdict(index=0)
    with pytest.raises(GenerationAcceptanceError, match="verdict_binding_invalid"):
        dataclasses.replace(verdict, **change)


def test_f01c_counters_must_equal_the_reports_check_statuses() -> None:
    failing = _verdict(index=1, statuses={"r0": MISSING})
    assert (failing.mandatory_satisfied, failing.violated_count) == (3, 1)
    with pytest.raises(GenerationAcceptanceError, match="verdict_binding_invalid"):
        dataclasses.replace(failing, mandatory_satisfied=4, violated_count=0)
    with pytest.raises(GenerationAcceptanceError, match="verdict_binding_invalid"):
        dataclasses.replace(failing, mandatory_satisfied=2, violated_count=1, unverifiable_count=1)
    # No report means no obligation was satisfied or violated.
    missing = judge_candidate(
        job_id=JOB_ID, candidate=generation_candidate(0), ledger=LEDGER, report=None
    )
    with pytest.raises(GenerationAcceptanceError, match="verdict_binding_invalid"):
        dataclasses.replace(missing, mandatory_satisfied=1, unverifiable_count=3)


def test_f01c_a_pass_needs_a_clean_accepting_trusted_report_even_when_built_by_hand() -> None:
    verdict = _verdict(index=0)
    assert verdict.verification is not None
    candidate = generation_candidate(0, "#000000")
    untrusted = make_report(
        LEDGER,
        candidate,
        original_prompt=PROMPT,
        independence_scope="model",
        verifier_model="qwen-planner",
    )
    for report in (
        _with_payload(verdict.verification, recommendation=VerificationRecommendation.REVIEW),
        _with_payload(verdict.verification, uncertainties=("Hidden legs.",)),
        _with_payload(
            verdict.verification,
            new_issues=(
                NewIssue(
                    description="Soft edge.",
                    affected_requirement_ids=(),
                    severity=NewIssueSeverity.NONBLOCKING,
                ),
            ),
        ),
        untrusted,
    ):
        with pytest.raises(GenerationAcceptanceError, match="verdict_pass_incomplete"):
            dataclasses.replace(verdict, verification=report)
    with pytest.raises(GenerationAcceptanceError, match="verdict_pass_incomplete"):
        dataclasses.replace(verdict, verification=None)


def test_f01c_a_verdict_cannot_carry_another_candidates_identity_evidence() -> None:
    refs, first, second = _two_candidates_with_references()

    def with_identity(candidate: GenerationCandidate) -> CandidateVerdict:
        return judge_candidate(
            job_id=JOB_ID,
            candidate=candidate,
            ledger=LEDGER,
            report=make_report(LEDGER, candidate, original_prompt=PROMPT, references=refs),
            references=refs,
            identity=identity_evidence(candidate, refs),
        )

    verdict_first, verdict_second = with_identity(first), with_identity(second)
    assert verdict_first.passed and verdict_second.passed
    with pytest.raises(GenerationAcceptanceError, match="verdict_binding_invalid"):
        dataclasses.replace(verdict_second, identity=verdict_first.identity)
    with pytest.raises(GenerationAcceptanceError, match="verdict_binding_invalid"):
        dataclasses.replace(verdict_second, identity=None)


def test_f01d_a_hand_built_result_is_re_derived_not_trusted() -> None:
    passed = _verdict(index=0)
    failed = _verdict(index=1, statuses={"r0": MISSING})
    # The reproduced instance: foreign job id and the failing verdict listed first.
    with pytest.raises(GenerationAcceptanceError, match="verdicts_span_jobs"):
        GenerationAcceptanceResult(
            job_id="other", identity_metric="report", ranked=(failed, passed)
        )
    with pytest.raises(GenerationAcceptanceError, match="ranking_order_invalid"):
        GenerationAcceptanceResult(job_id=JOB_ID, identity_metric="report", ranked=(failed, passed))
    with pytest.raises(GenerationAcceptanceError, match="verdicts_invalid"):
        GenerationAcceptanceResult(
            job_id=JOB_ID,
            identity_metric="report",
            ranked=[passed],  # type: ignore[arg-type]
        )
    with pytest.raises(GenerationAcceptanceError, match="verdicts_invalid"):
        GenerationAcceptanceResult(job_id=JOB_ID, identity_metric="report", ranked=())
    with pytest.raises(GenerationAcceptanceError, match="candidate_indexes_not_unique"):
        GenerationAcceptanceResult(
            job_id=JOB_ID, identity_metric="report", ranked=(passed, _verdict(index=0))
        )
    with pytest.raises(GenerationAcceptanceError, match="identity_metric_mode_invalid"):
        GenerationAcceptanceResult(
            job_id=JOB_ID,
            identity_metric="gate",
            ranked=(passed,),  # type: ignore[arg-type]
        )
    good = GenerationAcceptanceResult(
        job_id=JOB_ID, identity_metric="report", ranked=(passed, failed)
    )
    assert good.best is passed


def test_f01d_verdicts_of_two_ledgers_cannot_share_one_result() -> None:
    other_prompt, other_ledger = tags_ledger("entity:cat, negative:dog")
    candidate = generation_candidate(1, "green")
    foreign = judge_candidate(
        job_id=JOB_ID,
        candidate=candidate,
        ledger=other_ledger,
        report=make_report(other_ledger, candidate, original_prompt=other_prompt),
    )
    with pytest.raises(GenerationAcceptanceError, match="verdicts_span_ledgers"):
        rank_candidates([_verdict(index=0), foreign], identity_metric="report")


def test_f01d_selection_re_derives_the_order_when_a_result_is_tampered_with() -> None:
    passed = _verdict(index=0)
    failed = _verdict(index=1, statuses={"r0": MISSING})
    result = rank_candidates([passed, failed], identity_metric="report")
    object.__setattr__(result, "ranked", (failed, passed))  # bypasses the frozen guard
    assert result.best is passed
    assert select_candidate(result).verdict is passed
    assert result.automatic_passes == (0,)


@st.composite
def _tampered_report_cases(draw: st.DrawFn) -> tuple[int, str]:
    index = draw(st.integers(min_value=0, max_value=5))
    how = draw(
        st.sampled_from(
            [
                "none",
                "negation_and_count_rewritten",
                "text_only",
                "kind_only",
                "rows_reordered",
                "enhanced_prompt",
                "other_bytes",
                "other_index",
                "other_job",
                "other_ledger",
                "references_added",
            ]
        )
    )
    return index, how


@given(case=_tampered_report_cases())
def test_property_a_report_binds_only_to_the_ledger_rows_prompt_bytes_index_and_job(
    case: tuple[int, str],
) -> None:
    index, how = case
    candidate = generation_candidate(index, "red")
    if how == "none":
        report = make_report(LEDGER, candidate, original_prompt=PROMPT)
    elif how == "other_bytes":
        report = make_report(LEDGER, generation_candidate(index, "green"), original_prompt=PROMPT)
    elif how == "other_index":
        report = make_report(LEDGER, generation_candidate(index + 1, "red"), original_prompt=PROMPT)
    elif how == "other_job":
        report = make_report(LEDGER, candidate, original_prompt=PROMPT, job_id="other-job")
    elif how == "other_ledger":
        other_prompt, other_ledger = tags_ledger("entity:cat, negative:dog")
        report = make_report(other_ledger, candidate, original_prompt=other_prompt)
    elif how == "references_added":
        report = make_report(
            LEDGER,
            candidate,
            original_prompt=PROMPT,
            references=(reference_item("k1", "#112233", [IDS[0]]),),
        )
    else:
        report = _rewritten_report(candidate, how)
    if how == "none":
        assert judge_candidate(
            job_id=JOB_ID, candidate=candidate, ledger=LEDGER, report=report
        ).passed
        return
    with pytest.raises(GenerationAcceptanceError, match=r"^verification_.*binding_mismatch$"):
        judge_candidate(job_id=JOB_ID, candidate=candidate, ledger=LEDGER, report=report)


@given(pool=_verdict_pools(), mode=st.sampled_from(["off", "report"]), data=st.data())
def test_property_a_result_is_accepted_only_in_the_derived_total_order(
    pool: list[CandidateVerdict], mode: str, data: st.DataObject
) -> None:
    derived = rank_candidates(pool, identity_metric=mode)  # type: ignore[arg-type]
    shuffled = tuple(data.draw(st.permutations(pool)))
    if shuffled == derived.ranked:
        built = GenerationAcceptanceResult(
            job_id=JOB_ID,
            identity_metric=mode,
            ranked=shuffled,  # type: ignore[arg-type]
        )
        assert built.best is derived.best
    else:
        with pytest.raises(GenerationAcceptanceError, match="ranking_order_invalid"):
            GenerationAcceptanceResult(
                job_id=JOB_ID,
                identity_metric=mode,
                ranked=shuffled,  # type: ignore[arg-type]
            )
    assert select_candidate(derived).verdict.passed is any(item.passed for item in pool)


# --- a2 F-03: identity-stage causes are recorded -----------------------------------------


def test_f03_identity_failure_cause_is_recorded_and_never_a_pass() -> None:
    refs, first, _ = _two_candidates_with_references()
    report = make_report(LEDGER, first, original_prompt=PROMPT, references=refs)
    verdict = judge_candidate(
        job_id=JOB_ID,
        candidate=first,
        ledger=LEDGER,
        report=report,
        references=refs,
        identity_failure="judge_missing",
    )
    assert verdict.status is FinalResultStatus.COMPLETED_UNVERIFIED
    assert "reference_identity_not_judged" in verdict.reason_codes
    assert "identity_failed_judge_missing" in verdict.reason_codes
    odd = judge_candidate(
        job_id=JOB_ID,
        candidate=first,
        ledger=LEDGER,
        report=report,
        references=refs,
        identity_failure="Boom: C:\\secret",
    )
    assert "identity_failed_unknown" in odd.reason_codes
    assert not any("secret" in item for item in odd.reason_codes)
    with pytest.raises(GenerationAcceptanceError, match="identity_failure_conflict"):
        judge_candidate(
            job_id=JOB_ID,
            candidate=first,
            ledger=LEDGER,
            report=report,
            references=refs,
            identity=identity_evidence(first, refs),
            identity_failure="judge_missing",
        )


def test_f03_driver_records_a_missing_judge_and_a_failed_judgement(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    refs = (reference_item("k1", "#112233", [IDS[0]]),)
    missing = _run([generation_candidate(0, "red")], ScriptedTransport(), references=refs)
    assert "identity_failed_judge_missing" in missing.best.reason_codes
    assert not missing.best.passed

    from image_correction import generation_acceptance as module

    def broken(*args: object, **kwargs: object) -> object:
        raise RuntimeError("judge thread failed")

    monkeypatch.setattr(module, "judge_reference_identity", broken)
    failed = _run(
        [generation_candidate(0, "red")],
        ScriptedTransport(),
        references=refs,
        judge=ScriptedJudge(),
    )
    assert "identity_failed_judgement_failed" in failed.best.reason_codes
    assert failed.best.status is FinalResultStatus.COMPLETED_UNVERIFIED


def test_candidate_request_id_refuses_an_empty_job_id() -> None:
    with pytest.raises(GenerationAcceptanceError, match="request_id_invalid"):
        candidate_request_id("", 0)
    with pytest.raises(GenerationAcceptanceError, match="job_id_invalid"):
        judge_candidate(job_id="", candidate=generation_candidate(), ledger=LEDGER, report=None)


# --- a2 F-05: DINO sits after every verdict criterion inside one tier --------------------


def _identity_verdict(
    index: int, verdicts: dict[str, tuple[str, str]], dino: DinoMetric
) -> CandidateVerdict:
    refs = (reference_item("k1", "#112233", [IDS[0]]), reference_item("k2", "#223344", [IDS[3]]))
    candidate = generation_candidate(index, f"#{index * 9 + 20:02x}0000")
    report = make_report(
        LEDGER, candidate, original_prompt=PROMPT, statuses={"r0": MISSING}, references=refs
    )
    return judge_candidate(
        job_id=JOB_ID,
        candidate=candidate,
        ledger=LEDGER,
        report=report,
        references=refs,
        identity=identity_evidence(candidate, refs, verdicts),
        dino=dino,
    )


def test_f05_dino_never_outranks_more_satisfied_fewer_unverifiable_or_more_identity() -> None:
    # More satisfied first, even against a perfect DINO mean.
    more = _verdict(index=0, statuses={"r0": MISSING}, dino=_measured(-1.0))
    fewer = _verdict(index=1, statuses={"r0": MISSING, "r1": MISSING}, dino=_measured(1.0))
    assert more.tier is fewer.tier is VerdictTier.NOT_PASSED
    assert rank_candidates([fewer, more], identity_metric="report").ranked == (more, fewer)
    # Equal satisfied: fewer unverifiable first.
    unclear = _verdict(index=0, statuses={"r0": MISSING, "r1": UNCLEAR}, dino=_measured(1.0))
    clear = _verdict(index=1, statuses={"r0": MISSING, "r1": MISSING}, dino=_measured(-1.0))
    assert unclear.mandatory_satisfied == clear.mandatory_satisfied == 2
    assert (unclear.unverifiable_count, clear.unverifiable_count) == (1, 0)
    assert rank_candidates([unclear, clear], identity_metric="report").ranked == (clear, unclear)
    # Equal checks: more confirmed references first.
    confirmed = _identity_verdict(0, {}, _measured(-1.0))
    partial = _identity_verdict(1, {"k2": ("unknown", "unknown")}, _measured(1.0))
    assert (confirmed.identity_matches, partial.identity_matches) == (2, 1)
    assert confirmed.tier is partial.tier
    assert rank_candidates([partial, confirmed], identity_metric="report").ranked == (
        confirmed,
        partial,
    )
    # Only when all of those tie does DINO decide.
    high = _verdict(index=0, statuses={"r0": MISSING}, dino=_measured(0.9))
    low = _verdict(index=1, statuses={"r0": MISSING}, dino=_measured(0.2))
    assert rank_candidates([low, high], identity_metric="report").ranked == (high, low)


# --- a2 F-04: the selection settings are consumed -----------------------------------------


def _ranked_pair() -> GenerationAcceptanceResult:
    return rank_candidates(
        [_verdict(index=0, statuses={"r0": MISSING}), _verdict(index=1)], identity_metric="report"
    )


def test_f04_automatic_selection_takes_the_best_and_refuses_a_manual_choice() -> None:
    result = _ranked_pair()
    chosen = resolve_selection(result, _settings(selection="automatic"))
    assert chosen is not None
    assert chosen.selection_status == "automatic" and chosen.verdict is result.best
    with pytest.raises(GenerationAcceptanceError, match="manual_selection_not_enabled"):
        resolve_selection(result, _settings(selection="automatic"), manual_choice=0)


def test_f04_manual_selection_waits_then_takes_the_choice() -> None:
    result = _ranked_pair()
    settings = _settings(selection="manual", selection_deadline_seconds=120)
    assert resolve_selection(result, settings, waited_seconds=0.0) is None
    assert resolve_selection(result, settings, waited_seconds=119.9) is None
    picked = resolve_selection(result, settings, manual_choice=0, waited_seconds=30)
    assert picked is not None and picked.selection_status == "manual"
    assert picked.verdict.candidate_index == 0 and not picked.verdict.passed


def test_f04_deadline_default_takes_the_top_ranked_and_leaves_every_verdict_unchanged() -> None:
    # Decision 237 (b).
    result = _ranked_pair()
    before = result.ranked
    statuses = [item.status for item in before]
    for waited in (120, 120.0, 9_999):
        chosen = resolve_selection(
            result,
            _settings(selection="manual", selection_deadline_seconds=120),
            waited_seconds=waited,
        )
        assert chosen is not None
        assert chosen.selection_status == "deadline_default"
        assert chosen.verdict is result.best and chosen.verdict.passed
    assert result.ranked == before and [item.status for item in before] == statuses


def test_f04_a_choice_after_the_deadline_is_refused_and_the_boundary_is_inclusive() -> None:
    result = _ranked_pair()
    settings = _settings(selection="manual", selection_deadline_seconds=120)
    assert resolve_selection(result, settings, manual_choice=1, waited_seconds=119.999) is not None
    with pytest.raises(GenerationAcceptanceError, match="selection_deadline_expired"):
        resolve_selection(result, settings, manual_choice=1, waited_seconds=120)
    other = _settings(selection="manual", selection_deadline_seconds=600)
    assert resolve_selection(result, other, waited_seconds=120) is None


@pytest.mark.parametrize("bad", [None, True, -1, math.nan, math.inf, "5", [5]])
def test_f04_manual_selection_validates_the_wait(bad: object) -> None:
    with pytest.raises(GenerationAcceptanceError, match="selection_wait_invalid"):
        resolve_selection(
            _ranked_pair(),
            _settings(selection="manual"),
            waited_seconds=bad,  # type: ignore[arg-type]
        )


def test_f04_a_manual_choice_is_still_validated_inside_the_deadline() -> None:
    settings = _settings(selection="manual")
    for bad in (True, 7, "0"):
        with pytest.raises(GenerationAcceptanceError, match="selection_index_"):
            resolve_selection(_ranked_pair(), settings, manual_choice=bad, waited_seconds=1)
    with pytest.raises(TypeError):
        resolve_selection(_ranked_pair(), object(), waited_seconds=1)  # type: ignore[arg-type]


def test_f04_select_candidate_deadline_flag_is_a_bool_and_conflicts_with_a_choice() -> None:
    result = _ranked_pair()
    assert select_candidate(result, deadline_expired=True).selection_status == "deadline_default"
    with pytest.raises(GenerationAcceptanceError, match="selection_deadline_expired"):
        select_candidate(result, 0, deadline_expired=True)
    with pytest.raises(GenerationAcceptanceError, match="selection_deadline_flag_invalid"):
        select_candidate(result, deadline_expired=1)  # type: ignore[arg-type]


def test_f04_the_tracked_profiles_select_automatically_through_resolve_selection() -> None:
    from pathlib import Path

    from image_correction.config import load_runtime_settings

    root = Path(__file__).resolve().parents[2]
    for profile in ("configs/dev.yaml", "configs/linux-h200.yaml"):
        pipeline = load_runtime_settings(profile, root).settings.generation_pipeline
        assert pipeline is not None
        chosen = resolve_selection(_ranked_pair(), pipeline.acceptance)
        assert chosen is not None and chosen.selection_status == "automatic"


@pytest.mark.parametrize(
    ("text", "subjects", "expected"),
    [
        ("two", ["horse"], "two (about: horse)"),
        # Spelling decides nothing: a dependent requirement always names the ledger's subjects.
        ("two horses", ["horse"], "two horses (about: horse)"),
        ("no spoon", ["spoon"], "no spoon (about: spoon)"),
        ("Scarlet", ["car"], "Scarlet (about: car)"),
        ("hai con ngựa", ["ngựa"], "hai con ngựa (about: ngựa)"),
        ("black fur", ["horse", "cat"], "black fur (about: horse; cat)"),
        ("blue", [], "blue"),
    ],
)
def test_requirement_label_names_the_subjects_the_ledger_depends_on(
    text: str, subjects: list[str], expected: str
) -> None:
    from image_correction.generation_acceptance import _requirement_label

    texts = {subject: subject for subject in subjects}
    assert _requirement_label(text, subjects, texts) == expected


def test_the_subject_connector_is_a_registered_value_bound_into_the_row_digest() -> None:
    from pathlib import Path

    from image_correction import generation_acceptance as module

    assert module.SUBJECT_CONNECTOR_REVISION == "GENERATION_REQUIREMENT_SUBJECT_V01"
    readme = (Path(__file__).resolve().parents[2] / "prompts" / "README.md").read_text("utf-8")
    assert module.SUBJECT_CONNECTOR_REVISION in readme
    _, counted = count_ledger(readings=None, tags=("en",))
    # A new connector text is a new row text and so a new requirements digest.
    before = ledger_requirements_sha256(LEDGER)
    count_before = ledger_requirements_sha256(counted)
    original = module.SUBJECT_CONNECTOR
    try:
        module.SUBJECT_CONNECTOR = "[regarding: {subjects}]"
        changed = ledger_requirements_sha256(LEDGER)
        count_changed = ledger_requirements_sha256(counted)
    finally:
        module.SUBJECT_CONNECTOR = original
    assert changed == before  # The excluded spoon is never a displayed subject.
    assert count_changed != count_before


def test_driver_propagates_a_lost_reference_authority_from_the_verifier() -> None:
    from image_correction.correction_jobs import AutoReferenceRevokedError

    with pytest.raises(AutoReferenceRevokedError):
        _run(
            [generation_candidate(0, "red")],
            ScriptedTransport(error=AutoReferenceRevokedError("release refused")),
        )


def test_driver_records_an_unexpected_dino_client_failure_on_that_candidate_only() -> None:
    class _Broken:
        async def embed(self, images: object, *, deadline_monotonic: float | None = None) -> object:
            raise RuntimeError("client bug")

    refs = (reference_item("k1", "#112233", [IDS[0]]),)
    result = asyncio.run(
        accept_generation_candidates(
            job_id=JOB_ID,
            ledger=LEDGER,
            original_prompt=PROMPT,
            candidates=[generation_candidate(0, "red"), generation_candidate(1, "green")],
            references=refs,
            cap_reasons=(),
            settings=_settings(),
            verifier=real_verifier(ScriptedTransport()),
            judge=ScriptedJudge(),
            dino_client=_Broken(),  # type: ignore[arg-type]
            planner_provider_id="qwen",
            planner_model_id="qwen-planner",
            max_identity_references_per_call=4,
            max_identity_extra_calls=0,
        )
    )
    assert result.automatic_passes == (0, 1)
    assert all(
        item.dino == DinoMetric(status="unavailable", cause="client_failed")
        for item in result.ranked
    )


# --- a3: the verdict's identity obligation is bound to its own references ---------------


def _job_with_references():
    refs = (reference_item("k1", "#112233", [IDS[0]]), reference_item("k2", "#223344", [IDS[3]]))
    other_refs = (
        reference_item("k1", "#999999", [IDS[0]]),
        reference_item("k2", "#223344", [IDS[3]]),
    )
    candidate = generation_candidate(0, "red")
    report = make_report(LEDGER, candidate, original_prompt=PROMPT, references=refs)
    return refs, other_refs, candidate, report


def _judged(candidate, report, refs, **kwargs):
    return judge_candidate(
        job_id=JOB_ID, candidate=candidate, ledger=LEDGER, report=report, references=refs, **kwargs
    )


def _forged_pass(verdict: CandidateVerdict, **changes: object) -> CandidateVerdict:
    return dataclasses.replace(
        verdict,
        status=FinalResultStatus.PASSED_AUTOMATED_CHECKS,
        reason_codes=(PASS_REASON,),
        **changes,
    )


def _mismatch_verdict(candidate, report, refs) -> CandidateVerdict:
    evidence = identity_evidence(candidate, refs, {"k1": ("mismatch", "consistent")})
    return _judged(candidate, report, refs, identity=evidence)


def test_a2f01_a_verdict_with_references_cannot_drop_its_identity_obligation() -> None:
    refs, _, candidate, report = _job_with_references()
    # Instance 1: identity never judged, then identity_total zeroed.
    unjudged = _judged(candidate, report, refs, identity_failure="judge_missing")
    assert (unjudged.identity_total, unjudged.identity) == (2, None)
    with pytest.raises(GenerationAcceptanceError, match="verdict_binding_invalid"):
        _forged_pass(unjudged, identity_total=0)
    # Instance 2: identity judged mismatch, then the evidence and the total dropped.
    mismatch = _mismatch_verdict(candidate, report, refs)
    assert mismatch.status is FinalResultStatus.NOT_COMPLETED
    with pytest.raises(GenerationAcceptanceError, match="verdict_binding_invalid"):
        _forged_pass(mismatch, identity_total=0, identity_matches=0, identity=None)
    # Without touching the total, a pass still needs every reference matched.
    with pytest.raises(GenerationAcceptanceError, match="verdict_pass_incomplete"):
        _forged_pass(mismatch)
    with pytest.raises(GenerationAcceptanceError, match="verdict_pass_incomplete"):
        _forged_pass(unjudged)
    # A verdict without references cannot claim an identity judgement either.
    plain = _verdict(index=0)
    assert (plain.identity_total, plain.identity) == (0, None)
    with pytest.raises(GenerationAcceptanceError, match="verdict_binding_invalid"):
        dataclasses.replace(plain, identity_total=2, identity_matches=2)
    with pytest.raises(GenerationAcceptanceError, match="verdict_binding_invalid"):
        dataclasses.replace(plain, identity=identity_evidence(candidate, refs))
    # The references digest of a verdict with references cannot be swapped for "none".
    with pytest.raises(GenerationAcceptanceError, match="verdict_binding_invalid"):
        dataclasses.replace(mismatch, references_sha256=references_sha256(()))


def test_a2f01_a_verdict_cannot_carry_identity_judged_for_other_references() -> None:
    refs, other_refs, candidate, report = _job_with_references()
    mismatch = _mismatch_verdict(candidate, report, refs)
    foreign = identity_evidence(candidate, other_refs)
    # Instance 3: same candidate and owner, evidence judged against other reference bytes.
    with pytest.raises(GenerationAcceptanceError, match="verdict_binding_invalid"):
        _forged_pass(mismatch, identity=foreign, identity_matches=2)
    with pytest.raises(GenerationAcceptanceError, match="verdict_binding_invalid"):
        dataclasses.replace(mismatch, identity=foreign)
    # A different number of references is another digest as well.
    one = identity_evidence(candidate, refs[:1])
    with pytest.raises(GenerationAcceptanceError, match="verdict_binding_invalid"):
        _forged_pass(mismatch, identity=one, identity_total=1, identity_matches=1)
    # judge_candidate refuses the same evidence at the producer.
    with pytest.raises(GenerationAcceptanceError, match="identity_reference_mismatch"):
        _judged(candidate, report, refs, identity=foreign)
    stale = dataclasses.replace(identity_evidence(candidate, refs), references_sha256="0" * 64)
    with pytest.raises(GenerationAcceptanceError, match="identity_reference_mismatch"):
        _judged(candidate, report, refs, identity=stale)


def test_a2f01_the_genuine_verdict_with_references_still_passes_and_binds() -> None:
    refs, _, candidate, report = _job_with_references()
    verdict = _judged(candidate, report, refs, identity=identity_evidence(candidate, refs))
    assert verdict.passed
    assert verdict.identity is not None
    assert verdict.identity.references_sha256 == verdict.references_sha256
    assert verdict.references_sha256 == references_sha256(refs)
    assert dataclasses.replace(verdict, dino=DinoMetric(status="off")).passed


def test_a2f01_identity_evidence_is_validated() -> None:
    refs, _, candidate, _ = _job_with_references()
    good = identity_evidence(candidate, refs)
    with pytest.raises(GenerationAcceptanceError, match="identity_evidence_invalid"):
        dataclasses.replace(good, references_sha256="not-a-digest")
    with pytest.raises(GenerationAcceptanceError, match="identity_evidence_invalid"):
        dataclasses.replace(good, items=(good.items[0], good.items[0]))


def test_a2_na_a_verdict_whose_caps_were_dropped_cannot_join_its_capped_siblings() -> None:
    capped = [_verdict(index=index, caps=["time_budget_exhausted"]) for index in range(2)]
    assert all(item.status is FinalResultStatus.COMPLETED_UNVERIFIED for item in capped)
    forged = _forged_pass(capped[0], cap_reasons=())
    # A verdict cannot prove its caps (job state), so the copy itself is constructible ...
    assert forged.passed
    # ... but a result of one job refuses it next to the verdicts that kept them.
    with pytest.raises(GenerationAcceptanceError, match="verdicts_span_caps"):
        rank_candidates([forged, capped[1]], identity_metric="report")
    with pytest.raises(GenerationAcceptanceError, match="verdicts_span_caps"):
        GenerationAcceptanceResult(
            job_id=JOB_ID, identity_metric="report", ranked=(forged, capped[1])
        )
    honest = rank_candidates(capped, identity_metric="report")
    assert honest.automatic_passes == ()


_DONOR_REFS = (
    reference_item("k1", "#112233", [IDS[0]]),
    reference_item("k2", "#223344", [IDS[3]]),
)
_DONOR_OTHER_REFS = (
    reference_item("k1", "#999999", [IDS[0]]),
    reference_item("k2", "#223344", [IDS[3]]),
)
_VERDICT_FIELDS = tuple(item.name for item in dataclasses.fields(CandidateVerdict))


@functools.cache
def _genuine_donors(capped: bool) -> tuple[tuple[CandidateVerdict, ...], tuple[object, ...]]:
    """Genuine verdicts of one job (every producer path) and foreign identity evidence."""

    caps = ("time_budget_exhausted",) if capped else ()
    donors: list[CandidateVerdict] = []
    foreign: list[object] = []
    for index in range(3):
        candidate = generation_candidate(index, f"#{index + 1:02x}0000")
        for refs in ((), _DONOR_REFS):
            for statuses in ({}, {"r0": MISSING}, {"r1": UNCLEAR}):
                report = make_report(
                    LEDGER, candidate, original_prompt=PROMPT, statuses=statuses, references=refs
                )
                evidences: list[object] = [None]
                if refs:
                    evidences = [
                        identity_evidence(candidate, refs),
                        identity_evidence(candidate, refs, {"k1": ("mismatch", "consistent")}),
                        identity_evidence(candidate, refs, {"k2": ("match", "unknown")}),
                        "not_judged",
                    ]
                for evidence in evidences:
                    judged = not isinstance(evidence, str)
                    donors.append(
                        judge_candidate(
                            job_id=JOB_ID,
                            candidate=candidate,
                            ledger=LEDGER,
                            report=report,
                            references=refs,
                            identity=evidence if judged else None,  # type: ignore[arg-type]
                            identity_failure=None if judged else "judge_missing",
                            cap_reasons=caps,
                        )
                    )
        foreign.append(identity_evidence(candidate, _DONOR_OTHER_REFS))
        foreign.append(identity_evidence(candidate, _DONOR_REFS[:1]))
    return tuple(donors), tuple(foreign)


def _rule_fields(verdict: CandidateVerdict) -> CandidateVerdict:
    return dataclasses.replace(verdict, seed=None, dino=DinoMetric(status="off"))


@given(capped=st.booleans(), data=st.data())
def test_property_a_replace_copy_passes_only_as_a_genuine_pass_of_its_references(
    capped: bool, data: st.DataObject
) -> None:
    # Mix any fields (counters, status, reasons, report, identity, digests) of genuine
    # verdicts of one job, plus identity evidence judged for other references, into another
    # genuine verdict. Whatever the constructor accepts and calls a pass must be a genuine
    # pass, and every accepted verdict keeps its identity obligation bound to its own
    # references digest. Caps are not varied: they are job state (see the a3 caps test).
    donors, foreign = _genuine_donors(capped)
    genuine_passes = [item for item in donors if item.passed]
    assert bool(genuine_passes) is not capped
    base = data.draw(st.sampled_from(donors))
    names = data.draw(st.lists(st.sampled_from(_VERDICT_FIELDS), unique=True, max_size=9))
    changes: dict[str, object] = {}
    for name in names:
        if name == "cap_reasons":
            continue
        values: list[object] = [getattr(item, name) for item in donors]
        if name == "status":
            values.append(FinalResultStatus.PASSED_AUTOMATED_CHECKS)
        elif name == "reason_codes":
            values.append((PASS_REASON,))
        elif name == "identity":
            values.extend(foreign)
        elif name in {"identity_total", "identity_matches"}:
            values.extend(range(4))
        changes[name] = data.draw(st.sampled_from(values))
    try:
        built = dataclasses.replace(base, **changes)
    except GenerationAcceptanceError:
        return
    assert (built.references_sha256 == references_sha256(())) == (built.identity_total == 0)
    if built.identity is not None:
        assert built.identity.references_sha256 == built.references_sha256
    if built.passed:
        # Seed and DINO are ordering inputs outside the pass rule, so they are not compared.
        assert _rule_fields(built) in [_rule_fields(item) for item in genuine_passes]
        assert built.identity_total == 0 or built.identity is not None
