"""B1 fix round 1 (F1, F5): a job that carries a cap is never served as ``passed``.

Decisions 286a, 344 and 355: a correction verified only its own image, so it cannot lift a gap
the generation job recorded. The job ends in the generation verdict's own non-pass state and
the correction image only competes by label. Labelled doubles only (scripted stages, a stub
corrector); nothing here is live inference or a real correction job.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.generation_correction_skip import REASON_CORRECTION_SKIPPED_CAPPED
from image_correction.generation_jobs import GenerationJobState
from image_correction.generation_pipeline import (
    CAP_DEADLINE,
    CAP_ENHANCEMENT_TIMEOUT,
    CAP_N_INCOMPLETE,
    CAP_REFERENCE_NOT_ASSIGNABLE,
    CAP_REFERENCES_NOT_VERIFIED,
    CAP_RETRIEVAL_UNAVAILABLE,
    CAP_VERIFICATION_TIMEOUT,
    _choose_deliverable,
    _CorrectionClaim,
    _Decision,
    _Facts,
    _terminal_for_verdict,
)
from image_correction.generation_references import REFERENCE_VERIFICATION_UNAVAILABLE
from image_correction.generation_retrieval import IDENTITY_UNREFERENCED
from image_correction.image_generation import GenerationError
from image_correction.result_gate import FinalResultStatus
from tests.unit.auto_reference_doubles import NOW, Ref
from tests.unit.generation_pipeline_doubles import make_service
from tests.unit.test_generation_correction_stage import (
    StubCorrector,
    corrected,
    failing_stages,
    run_job,
)
from tests.unit.test_generation_deliverable import UNVERIFIED, OfferingStub
from tests.unit.test_generation_http_client import CORRECTED, CORRECTED_SHA
from tests.unit.test_generation_pipeline_failures import (
    ACTOR,
    finished,
    no_sleep,
    retrieval_setup,
)
from tests.unit.test_generation_retrieval import _keyword_set

State = GenerationJobState
JOB = "gen-0123456789abcdef01234567"
GOOD = "a" * 64
RESULT = "e" * 64
# Every job cap the pipeline knows by name; none of them may be rescued by a correction.
ALL_CAPS = (
    CAP_DEADLINE,
    CAP_N_INCOMPLETE,
    CAP_RETRIEVAL_UNAVAILABLE,
    CAP_REFERENCE_NOT_ASSIGNABLE,
    CAP_REFERENCES_NOT_VERIFIED,
    CAP_ENHANCEMENT_TIMEOUT,
    CAP_VERIFICATION_TIMEOUT,
    REFERENCE_VERIFICATION_UNAVAILABLE,
    IDENTITY_UNREFERENCED,
    "ledger_untrusted",
    "bundle_expired",
)


def claim_for(**changes: Any) -> _CorrectionClaim:
    values: dict[str, Any] = {
        "correction_job_id": "gen-x-correction",
        "source_sha256": GOOD,
        "ledger_sha256": GOOD,
        "bundle_id": None,
        "bundle_sha256": None,
        "result_sha256": RESULT,
        "cap_reasons": (),
        "passed": True,
    }
    values.update(changes)
    return _CorrectionClaim(**values)


def facts_for(
    caps: frozenset[str], status: FinalResultStatus, claim: _CorrectionClaim | None
) -> _Facts:
    verdict = SimpleNamespace(
        job_id=JOB,
        ledger_sha256=GOOD,
        original_prompt_sha256=GOOD,
        references_sha256=GOOD,
        candidate_sha256=GOOD,
        cap_reasons=tuple(sorted(caps)),
        status=status,
    )
    return _Facts(
        job_id=JOB,
        job_caps=caps,
        stage_failure=None,
        verdict=verdict,  # type: ignore[arg-type]
        selection_status="automatic",
        stored_sha256=GOOD,
        ledger_sha256=GOOD,
        original_prompt_sha256=GOOD,
        references_sha256=GOOD,
        bundle_id=None,
        bundle_sha256=None,
        correction=claim,
    )


# --- the decision: S0.6 old -> new (decision 344 false pass) ------------------------------


@pytest.mark.parametrize("cap", ALL_CAPS)
@pytest.mark.parametrize(
    "status", [FinalResultStatus.COMPLETED_UNVERIFIED, FinalResultStatus.NEEDS_REVIEW]
)
def test_a_bound_correction_pass_never_completes_a_job_with_any_cap(
    cap: str, status: FinalResultStatus
) -> None:
    capped = _terminal_for_verdict(facts_for(frozenset({cap}), status, claim_for()))
    assert capped.passed is False and capped.state is not State.COMPLETED
    assert capped.deliverable is None
    # The same claim still rescues the same verdict once the job carries no cap.
    clean = _terminal_for_verdict(facts_for(frozenset(), status, claim_for()))
    assert clean.state is State.COMPLETED and clean.deliverable == "correction"


@given(
    caps=st.frozensets(st.one_of(st.sampled_from(ALL_CAPS), st.text(min_size=1, max_size=12))),
    status=st.sampled_from(list(FinalResultStatus)),
    claim=st.one_of(st.none(), st.just(claim_for())),
    verdict_caps_match=st.booleans(),
)
def test_property_no_passed_while_any_job_cap_is_present(
    caps: frozenset[str],
    status: FinalResultStatus,
    claim: _CorrectionClaim | None,
    verdict_caps_match: bool,
) -> None:
    facts = facts_for(caps, status, claim)
    if not verdict_caps_match:
        facts = replace(
            facts, verdict=SimpleNamespace(**{**vars(facts.verdict), "cap_reasons": ()})
        )
    decision = _terminal_for_verdict(facts)
    if caps:
        assert decision.passed is False
        assert decision.state is not State.COMPLETED and decision.deliverable is None
    # Defence in depth: even a pass decision handed to the label writer with a cap in the
    # run's caps (a gate bug) can only ever produce an unverified label, never ``passed``.
    forced = _Decision(
        State.COMPLETED,
        "corrected_checks_passed",
        passed=True,
        deliverable="correction",
        generation_passed=False,
    )
    delivery = _choose_deliverable(
        forced,
        verdict=facts.verdict,  # type: ignore[arg-type]
        candidate_index=0,
        candidate_sha256=GOOD,
        caps=tuple(sorted(caps)),
        claim=claim_for(),
    )
    assert delivery is not None
    if caps:
        assert not delivery.label.is_pass


# --- F5: the claim's digests are cross-checked ---------------------------------------------


def test_a_claim_that_returns_the_generation_candidate_is_no_pass() -> None:
    status = FinalResultStatus.COMPLETED_UNVERIFIED
    same = _terminal_for_verdict(facts_for(frozenset(), status, claim_for(result_sha256=GOOD)))
    assert same.passed is False and same.state is State.COMPLETED_UNVERIFIED


@pytest.mark.parametrize(
    ("offered", "completes"), [(None, True), (RESULT, True), ("f" * 64, False), ("", False)]
)
def test_a_claim_whose_digest_differs_from_the_stores_own_offer_is_refused(
    offered: str | None, completes: bool
) -> None:
    status = FinalResultStatus.COMPLETED_UNVERIFIED
    decision = _terminal_for_verdict(
        facts_for(frozenset(), status, claim_for(offered_sha256=offered))
    )
    assert (decision.state is State.COMPLETED) is completes
    assert decision.passed is completes


@pytest.mark.parametrize(
    ("offered", "state", "reason"),
    [
        (CORRECTED_SHA, State.COMPLETED, "corrected_checks_passed"),
        ("f" * 64, State.NOT_COMPLETED, "candidate_not_completed"),
    ],
    ids=["offer_equals_the_claim", "offer_names_another_image"],
)
@pytest.mark.asyncio
async def test_a_correction_pass_whose_store_offer_names_another_image_does_not_complete(
    tmp_path: Path, offered: str, state: GenerationJobState, reason: str
) -> None:
    settings = corrected()
    corrector = OfferingStub(CORRECTED, UNVERIFIED, state="completed")
    corrector.echo.update(result_sha256=CORRECTED_SHA, passed=True, delivered_sha256=offered)
    service, _s, _store = make_service(
        tmp_path, failing_stages(settings), settings=settings, corrector=corrector
    )
    job = await run_job(service)
    assert len(corrector.calls) == 1
    assert (job.state, job.reason_code) == (state, reason)
    assert ("pass_proof" in job.record) is (state is State.COMPLETED)
    assert job.record["result"]["passed"] is (state is State.COMPLETED)
    await service.aclose()


# --- end to end through generate-then-correct: one job per cap kind ------------------------


def fail_the_second_chunk() -> Any:
    calls = 0

    def second_fails(_context: Any, _call: Any) -> None:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise GenerationError("generation_transport_failed", 502)

    return second_fails


async def capped_job(
    tmp_path: Path, cap: str, corrector: StubCorrector, correct_when: str
) -> tuple[Any, Any]:
    """One job that records ``cap``, then a correction that is a bound, verified, uncapped pass."""

    base = corrected(correct_when=correct_when)
    correction = base.correction
    if cap == CAP_N_INCOMPLETE:
        service, stages, _store = make_service(
            tmp_path, settings=base, corrector=corrector, sleep=no_sleep
        )
        stages.on_generate = fail_the_second_chunk()
        return service, await finished(service, n=4, seed=10)
    if cap == CAP_RETRIEVAL_UNAVAILABLE:
        settings, stages, _ = retrieval_setup({}, error=httpx.ConnectError("down"))
        run: dict[str, Any] = {}
    else:
        assert cap == CAP_REFERENCE_NOT_ASSIGNABLE
        keyword_set = _keyword_set("entity:cat", enhanced_tags="entity:hat")
        refs = {
            item.requirement_id: [Ref(f"img-{item.keyword_id}", raw=0.9)]
            for item in keyword_set.keywords
        }
        settings, stages, _ = retrieval_setup(refs, text="entity:cat", enhanced_tags="entity:hat")
        run = {"enhanced_prompt": "entity:hat"}
    settings = settings.model_copy(update={"correction": correction})
    service, _s, _store = make_service(
        tmp_path, stages, settings=settings, corrector=corrector, clock=lambda: NOW, sleep=no_sleep
    )
    return service, await finished(service, **run)


UNLIFTABLE_CAPS = [CAP_N_INCOMPLETE, CAP_RETRIEVAL_UNAVAILABLE, CAP_REFERENCE_NOT_ASSIGNABLE]


@pytest.mark.parametrize("cap", UNLIFTABLE_CAPS)
@pytest.mark.asyncio
async def test_a_capped_job_is_never_served_as_passed_after_a_verified_correction(
    tmp_path: Path, cap: str
) -> None:
    corrector = StubCorrector(state="completed")
    # ``always`` keeps the rescue path alive (decision 410 skips it under ``not_passed``).
    service, job = await capped_job(tmp_path, cap, corrector, "always")
    assert cap in job.record["caps"]
    # The rescue path was exercised: the correction ran and reported a bound pass.
    assert len(corrector.calls) == 1
    assert job.record["correction"]["status"] == "corrected"
    assert job.record["correction"]["passed"] is True
    # S0.6 old -> new: the job used to end ``completed`` / ``corrected_checks_passed`` with a
    # ``passed`` label; it now keeps the generation verdict's own truthful state.
    assert job.state is State.COMPLETED_UNVERIFIED
    assert job.reason_code != "corrected_checks_passed"
    assert job.record["result"]["passed"] is False and "pass_proof" not in job.record
    declared = job.record["deliverable"]
    assert declared["label"] == "unverified" and cap in declared["reason_codes"]
    assert job.record["result"]["label"] == "unverified"
    image = await service.deliverable_image(ACTOR, job.job_id)
    assert image.label.label == "unverified" and not image.label.is_pass
    await service.aclose()


@pytest.mark.parametrize("cap", UNLIFTABLE_CAPS)
@pytest.mark.asyncio
async def test_a_capped_job_skips_the_correction_under_not_passed_and_stays_unverified(
    tmp_path: Path, cap: str
) -> None:
    corrector = StubCorrector(state="completed")
    service, job = await capped_job(tmp_path, cap, corrector, "not_passed")
    assert cap in job.record["caps"]
    record = job.record["correction"]
    assert record["status"] == "skipped" and record["reason"] == REASON_CORRECTION_SKIPPED_CAPPED
    assert cap in record["capped_by"]
    assert corrector.calls == []
    assert job.record["result"]["passed"] is False and "pass_proof" not in job.record
    assert job.record["deliverable"]["label"] == "unverified"
    assert job.record["result"]["label"] == "unverified"
    await service.aclose()
