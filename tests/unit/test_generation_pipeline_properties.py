"""Property tests of the pass decision (pre-mortem invariant, bug-class discipline).

The decision functions read a fixed set of verdict attributes, so the verdict here is a
labelled stand-in object, not a real ``CandidateVerdict``; the real-verdict paths are covered
end to end in ``test_generation_pipeline_failures``. The oracle below is written
independently of the implementation: ``completed`` needs every proof at once.
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.generation_jobs import TERMINAL_STATES, GenerationJob, GenerationJobState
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


# --- the stored verdict record of a restored wait (decision 247) ---------------------------------

STORED = ("a" * 64, "b" * 64)


def _valid_record() -> dict[str, Any]:
    entry = {
        "candidate_index": 1,
        "candidate_sha256": STORED[1],
        "status": "passed_automated_checks",
        "reason_codes": ["all_automated_checks_passed"],
        "cap_reasons": [],
        "mandatory_total": 2,
        "mandatory_satisfied": 2,
        "unverifiable_count": 0,
        "violated_count": 0,
        "identity_total": 1,
        "identity_matches": 1,
    }
    other = {
        **entry,
        "candidate_index": 0,
        "candidate_sha256": STORED[0],
        "status": "needs_review",
        "reason_codes": ["requirement_unverifiable"],
        "mandatory_satisfied": 1,
        "unverifiable_count": 1,
        "identity_matches": 0,
    }
    return {
        "schema": "generation_verdict_record_v2",
        "job_id": JOB,
        "request_sha256": "c" * 64,
        "config_sha256": "d" * 64,
        "planner": {"provider_id": "qwen", "model_id": "qwen-planner"},
        "ledger_sha256": "e" * 64,
        "requirements_sha256": "f" * 64,
        "original_prompt_sha256": "1" * 64,
        "references_sha256": "2" * 64,
        "verdicts": [entry, other],
    }


def _restored(document: Any) -> Any:
    from datetime import UTC, datetime

    from image_correction.generation_pipeline import _restored_verdict, _RestoredWait

    now = datetime(2026, 10, 10, tzinfo=UTC)
    job = GenerationJob(
        job_id=JOB,
        actor_id="actor-1",
        state=GenerationJobState.AWAITING_SELECTION,
        version=3,
        request_sha256="c" * 64,
        config_sha256="d" * 64,
        created_at=now,
        updated_at=now,
        deadline_at=now,
        terminal_at=None,
        cancel_requested=False,
        reason_code=None,
        record={"planner": {"provider_id": "qwen", "model_id": "qwen-planner"}},
    )
    wait = _RestoredWait(JOB, dict(job.record), ((1, STORED[1]), (0, STORED[0])), now)
    return _restored_verdict(json.dumps(document).encode(), job, wait, 1, "d" * 64)


_JSON_VALUES = st.recursive(
    st.none() | st.booleans() | st.integers(-3, 70) | st.text(max_size=8),
    lambda inner: st.lists(inner, max_size=3) | st.dictionaries(st.text(max_size=5), inner),
    max_leaves=4,
)
_PATHS = [(key,) for key in _valid_record()] + [
    ("verdicts", index, key) for index in (0, 1) for key in _valid_record()["verdicts"][0]
]


def test_the_unmutated_stored_record_is_the_one_pass_the_re_check_reads() -> None:
    verdict = _restored(_valid_record())
    assert verdict is not None and verdict.status is FinalResultStatus.PASSED_AUTOMATED_CHECKS
    assert verdict.candidate_sha256 == STORED[1] and verdict.cap_reasons == ()


def test_the_v1_verdict_artifact_stays_unavailable() -> None:
    assert _restored({**_valid_record(), "schema": "generation_verdict_record_v1"}) is None


@given(path=st.sampled_from(_PATHS), value=_JSON_VALUES)
def test_no_single_field_change_of_a_stored_record_forges_a_different_verdict(
    path: tuple[Any, ...], value: Any
) -> None:
    """A changed record is refused or reads exactly as the original: a mutation never yields
    another pass, another candidate or another binding."""

    document = _valid_record()
    target: Any = document
    for step in path[:-1]:
        target = target[step]
    target[path[-1]] = value
    original = _restored(_valid_record())
    result = _restored(document)
    assert result is None or result == original


@given(raw=st.binary(max_size=200))
def test_arbitrary_bytes_are_never_a_stored_record(raw: bytes) -> None:
    from datetime import UTC, datetime

    from image_correction.generation_pipeline import _restored_verdict, _RestoredWait

    now = datetime(2026, 10, 10, tzinfo=UTC)
    job = GenerationJob(
        JOB,
        "a",
        GenerationJobState.AWAITING_SELECTION,
        1,
        "c" * 64,
        "d" * 64,
        now,
        now,
        now,
        None,
        False,
        None,
        {},
    )
    wait = _RestoredWait(JOB, {}, ((1, STORED[1]),), now)
    assert _restored_verdict(raw, job, wait, 1, "d" * 64) is None
