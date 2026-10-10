"""Property tests of the pass decision (pre-mortem invariant, bug-class discipline).

The decision functions read a fixed set of verdict attributes, so the verdict here is a
labelled stand-in object, not a real ``CandidateVerdict``; the real-verdict paths are covered
end to end in ``test_generation_pipeline_failures``. The oracle below is written
independently of the implementation: ``completed`` needs every proof at once.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.generation_jobs import TERMINAL_STATES, GenerationJobState
from image_correction.generation_pipeline import (
    CAP_DEADLINE,
    _Facts,
    _incident_terminal,
    _terminal_for_verdict,
)
from image_correction.result_gate import FinalResultStatus

JOB = "gen-0123456789abcdef01234567"
DIGESTS = ("a" * 64, "b" * 64)
CAPS = ("deadline_exceeded", "n_incomplete", "retrieval_unavailable", "reference_not_assignable")
SELECTIONS = ("automatic", "manual", "deadline_default", "none", "", None, "Automatic")
FAILURES = (None, "generator_failed", "internal_error")


@st.composite
def scenario(draw: st.DrawFn) -> tuple[_Facts, Any]:
    pick = st.sampled_from
    job_caps = frozenset(draw(st.lists(pick(CAPS), unique=True, max_size=len(CAPS))))
    verdict_caps = (
        job_caps
        if draw(st.booleans())
        else frozenset(draw(st.lists(pick(CAPS), unique=True, max_size=len(CAPS))))
    )
    verdict = SimpleNamespace(
        job_id=draw(pick((JOB, "gen-ffffffffffffffffffffffff"))),
        ledger_sha256=draw(pick(DIGESTS)),
        original_prompt_sha256=draw(pick(DIGESTS)),
        references_sha256=draw(pick(DIGESTS)),
        candidate_sha256=draw(pick(DIGESTS)),
        cap_reasons=tuple(sorted(verdict_caps)),
        status=draw(st.sampled_from(list(FinalResultStatus))),
    )
    facts = _Facts(
        job_id=JOB,
        job_caps=job_caps,
        stage_failure=draw(pick(FAILURES)),
        verdict=draw(st.one_of(st.just(verdict), st.none())),
        selection_status=draw(pick(SELECTIONS)),
        stored_sha256=draw(st.one_of(pick(DIGESTS), st.none())),
        ledger_sha256=draw(pick(DIGESTS)),
        original_prompt_sha256=draw(pick(DIGESTS)),
        references_sha256=draw(pick(DIGESTS)),
    )
    return facts, verdict


def oracle_passes(facts: _Facts) -> bool:
    verdict = facts.verdict
    return (
        facts.stage_failure is None
        and verdict is not None
        and facts.selection_status in ("automatic", "manual", "deadline_default")
        and verdict.job_id == facts.job_id
        and verdict.ledger_sha256 == facts.ledger_sha256
        and verdict.original_prompt_sha256 == facts.original_prompt_sha256
        and verdict.references_sha256 == facts.references_sha256
        and facts.stored_sha256 is not None
        and verdict.candidate_sha256 == facts.stored_sha256
        and frozenset(verdict.cap_reasons) == facts.job_caps
        and not facts.job_caps
        and verdict.status is FinalResultStatus.PASSED_AUTOMATED_CHECKS
    )


@given(scenario())
def test_completed_exactly_when_every_proof_holds(case: tuple[_Facts, Any]) -> None:
    facts, _ = case
    decision = _terminal_for_verdict(facts)
    assert decision.state in TERMINAL_STATES
    assert (decision.state is GenerationJobState.COMPLETED) == oracle_passes(facts)
    assert decision.passed == (decision.state is GenerationJobState.COMPLETED)


@given(scenario())
def test_a_stage_failure_or_a_cap_or_an_unverified_tier_never_passes(
    case: tuple[_Facts, Any],
) -> None:
    facts, verdict = case
    decision = _terminal_for_verdict(facts)
    if (
        facts.stage_failure is not None
        or facts.job_caps
        or verdict.status is not FinalResultStatus.PASSED_AUTOMATED_CHECKS
    ):
        assert decision.state is not GenerationJobState.COMPLETED and not decision.passed
    if facts.stage_failure is not None:
        assert decision.state is GenerationJobState.FAILED


@given(
    cancelled=st.booleans(),
    deadline=st.booleans(),
    shutdown=st.booleans(),
    failure=st.sampled_from(FAILURES),
    candidates=st.integers(min_value=0, max_value=8),
)
def test_a_run_without_a_verdict_never_ends_completed(
    cancelled: bool, deadline: bool, shutdown: bool, failure: str | None, candidates: int
) -> None:
    state, reason = _incident_terminal(
        cancelled=cancelled,
        deadline=deadline,
        shutdown=shutdown,
        failure=failure,
        candidates=candidates,
    )
    assert state in TERMINAL_STATES - {GenerationJobState.COMPLETED} and reason
    if cancelled:
        assert state is GenerationJobState.CANCELLED
    elif not shutdown and failure is None and deadline:
        expected = (
            GenerationJobState.COMPLETED_UNVERIFIED if candidates else GenerationJobState.TIMED_OUT
        )
        assert (state, reason) == (expected, CAP_DEADLINE)


def test_the_property_is_not_vacuous_a_fully_consistent_case_completes() -> None:
    verdict = SimpleNamespace(
        job_id=JOB,
        ledger_sha256=DIGESTS[0],
        original_prompt_sha256=DIGESTS[0],
        references_sha256=DIGESTS[0],
        candidate_sha256=DIGESTS[1],
        cap_reasons=(),
        status=FinalResultStatus.PASSED_AUTOMATED_CHECKS,
    )
    facts = _Facts(
        job_id=JOB,
        job_caps=frozenset(),
        stage_failure=None,
        verdict=verdict,  # type: ignore[arg-type]
        selection_status="automatic",
        stored_sha256=DIGESTS[1],
        ledger_sha256=DIGESTS[0],
        original_prompt_sha256=DIGESTS[0],
        references_sha256=DIGESTS[0],
    )
    decision = _terminal_for_verdict(facts)
    assert (
        oracle_passes(facts) and decision.state is GenerationJobState.COMPLETED and decision.passed
    )


PROOFS = (
    "stage_failure",
    "selection",
    "verdict_job",
    "ledger",
    "prompt",
    "references",
    "candidate",
    "stored_missing",
    "caps_mismatch",
    "job_caps",
    "tier",
)


def broken(proofs: frozenset[str]) -> tuple[_Facts, Any]:
    """A fully consistent case with exactly the named proofs removed."""

    caps = ("deadline_exceeded",)
    verdict = SimpleNamespace(
        job_id="gen-ffffffffffffffffffffffff" if "verdict_job" in proofs else JOB,
        ledger_sha256=DIGESTS[1] if "ledger" in proofs else DIGESTS[0],
        original_prompt_sha256=DIGESTS[1] if "prompt" in proofs else DIGESTS[0],
        references_sha256=DIGESTS[1] if "references" in proofs else DIGESTS[0],
        candidate_sha256=DIGESTS[0] if "candidate" in proofs else DIGESTS[1],
        cap_reasons=caps if "caps_mismatch" in proofs or "job_caps" in proofs else (),
        status=(
            FinalResultStatus.COMPLETED_UNVERIFIED
            if "tier" in proofs
            else FinalResultStatus.PASSED_AUTOMATED_CHECKS
        ),
    )
    facts = _Facts(
        job_id=JOB,
        job_caps=frozenset(caps) if "job_caps" in proofs else frozenset(),
        stage_failure="generator_failed" if "stage_failure" in proofs else None,
        verdict=verdict,  # type: ignore[arg-type]
        selection_status="none" if "selection" in proofs else "automatic",
        stored_sha256=None if "stored_missing" in proofs else DIGESTS[1],
        ledger_sha256=DIGESTS[0],
        original_prompt_sha256=DIGESTS[0],
        references_sha256=DIGESTS[0],
    )
    return facts, verdict


@pytest.mark.parametrize("proof", PROOFS)
def test_removing_any_single_proof_blocks_the_pass(proof: str) -> None:
    facts, _ = broken(frozenset({proof}))
    decision = _terminal_for_verdict(facts)
    assert not oracle_passes(facts)
    assert decision.state is not GenerationJobState.COMPLETED and not decision.passed


def test_the_unbroken_case_is_the_only_pass() -> None:
    decision = _terminal_for_verdict(broken(frozenset())[0])
    assert decision.state is GenerationJobState.COMPLETED and decision.passed


@given(st.frozensets(st.sampled_from(PROOFS), max_size=4))
def test_any_combination_of_missing_proofs_blocks_the_pass(missing: frozenset[str]) -> None:
    facts, _ = broken(missing)
    decision = _terminal_for_verdict(facts)
    assert oracle_passes(facts) == (not missing)
    if missing:
        assert decision.state is not GenerationJobState.COMPLETED
    else:
        assert decision.state is GenerationJobState.COMPLETED
