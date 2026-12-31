"""R3-SKIP-CAPPED (decision 410): a correction is skipped only when every limit is unliftable.

Labelled doubles only (scripted generation stages and a recording ``StubCorrector``); nothing
here is live inference. The rule is a pure function, so it is tested as a table, as a
Hypothesis property over reason sets drawn from the allowlists plus unknown strings, and as a
drift guard on the cap vocabulary; the stage tests then prove the wiring.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

import image_correction.generation_pipeline as pipeline
from image_correction.auto_reference_evidence import CAP_REASON_NEGATION_SCOPE
from image_correction.generation_correction_skip import (
    CORRECTION_UNLIFTABLE_ABSENT,
    CORRECTION_UNLIFTABLE_CAPS,
    REASON_CORRECTION_SKIPPED_CAPPED,
    REASON_CORRECTION_SKIPPED_NOTHING_VIOLATED,
    correction_limits,
    nothing_violated,
)
from image_correction.generation_jobs import GenerationJobState
from image_correction.generation_references import CAP_REASONS
from image_correction.generation_retrieval import IDENTITY_UNREFERENCED
from image_correction.image_generation import GenerationError
from image_correction.result_gate import FinalResultStatus
from tests.unit.generation_acceptance_doubles import UNCLEAR, ScriptedTransport
from tests.unit.generation_pipeline_doubles import ScriptedStages, make_service
from tests.unit.test_generation_correction_stage import (
    StubCorrector,
    corrected,
    failing_stages,
    run_job,
)

UNVERIFIED = FinalResultStatus.COMPLETED_UNVERIFIED
# A missing description keeps correction eligible for the available repair requirements.
RUNS_ANYWAY = frozenset(
    {
        "planner_unavailable",
        "reference_description_unavailable",
        "verification_timeout",
        "restored_after_restart",
    }
)


def capped(*caps: str) -> tuple[str, ...]:
    return tuple(f"capped_{cap}" for cap in caps)


# --- the rule: input to result -----------------------------------------------------------


@pytest.mark.parametrize(
    ("status", "caps", "reasons", "expected"),
    [
        pytest.param(
            UNVERIFIED,
            {"reference_not_assignable", "enhancement_timeout"},
            capped("reference_not_assignable", "enhancement_timeout"),
            ("enhancement_timeout", "reference_not_assignable"),
            id="all_caps_unliftable",
        ),
        pytest.param(
            UNVERIFIED,
            {CAP_REASON_NEGATION_SCOPE},
            capped(CAP_REASON_NEGATION_SCOPE),
            (CAP_REASON_NEGATION_SCOPE,),
            id="frozen_negation_scope_cannot_be_lifted",
        ),
        pytest.param(
            FinalResultStatus.NOT_COMPLETED,
            {"retrieval_unavailable"},
            ("mandatory_requirement_failed", *capped("retrieval_unavailable")),
            None,
            id="mixed_with_a_violated_requirement",
        ),
        pytest.param(
            FinalResultStatus.NOT_COMPLETED,
            set(),
            ("mandatory_requirement_failed",),
            None,
            id="plain_defect_no_caps",
        ),
        pytest.param(
            UNVERIFIED,
            {"reference_not_assignable", "brand_new_cap"},
            capped("reference_not_assignable", "brand_new_cap"),
            None,
            id="unknown_cap",
        ),
        pytest.param(
            UNVERIFIED,
            {"reference_description_unavailable"},
            capped("reference_description_unavailable"),
            None,
            id="missing_description_keeps_correction_eligible",
        ),
        pytest.param(
            UNVERIFIED,
            set(),
            ("count_route_not_attested", "count_route_none"),
            ("count_route_none", "count_route_not_attested"),
            id="count_route_absent_without_job_cap",
        ),
        pytest.param(
            UNVERIFIED,
            set(),
            ("claude_escalation_timeout",),
            None,
            id="escalation_failure_can_succeed_again",
        ),
        pytest.param(
            UNVERIFIED,
            {"n_incomplete"},
            (*capped("n_incomplete"), "reference_identity_not_judged"),
            None,
            id="unknown_verdict_reason_beside_a_known_cap",
        ),
        pytest.param(
            FinalResultStatus.NEEDS_REVIEW,
            {"n_incomplete"},
            ("mandatory_requirement_unverifiable", *capped("n_incomplete")),
            None,
            id="soft_only_verdict_still_runs",
        ),
        pytest.param(UNVERIFIED, set(), (), None, id="no_limits_at_all"),
        pytest.param(
            UNVERIFIED,
            {"deadline_exceeded"},
            (),
            None,
            id="cap_without_its_capped_reason_is_inconsistent",
        ),
        pytest.param(
            UNVERIFIED,
            {"count_route_none"},
            capped("count_route_none"),
            None,
            id="an_absent_reason_is_no_job_cap",
        ),
    ],
)
def test_the_skip_rule_table(
    status: FinalResultStatus,
    caps: set[str],
    reasons: tuple[str, ...],
    expected: tuple[str, ...] | None,
) -> None:
    assert correction_limits(status, caps, reasons) == expected


@settings(max_examples=300, deadline=None)
@given(
    status=st.sampled_from(list(FinalResultStatus)),
    caps=st.sets(
        st.one_of(
            st.sampled_from(sorted(CORRECTION_UNLIFTABLE_CAPS)),
            st.sampled_from(sorted(RUNS_ANYWAY)),
            st.text(max_size=12),
        ),
        max_size=5,
    ),
    absent=st.sets(
        st.one_of(
            st.sampled_from(sorted(CORRECTION_UNLIFTABLE_ABSENT)),
            st.text(max_size=12),
        ),
        max_size=3,
    ),
    stray=st.sets(st.text(max_size=12), max_size=2),
    complete=st.booleans(),
)
def test_property_skip_only_if_every_cap_and_reason_is_on_the_allowlist(
    status: FinalResultStatus,
    caps: set[str],
    absent: set[str],
    stray: set[str],
    complete: bool,
) -> None:
    """Skip implies: unverified verdict, at least one limit, caps and reasons all allowlisted.

    Reasons are built the way acceptance builds them (absent reasons, then ``capped_<cap>``);
    ``complete=False`` drops one ``capped_`` reason to model an inconsistent verdict."""

    reasons = [*absent, *stray, *capped(*sorted(caps))]
    if not complete and caps:
        reasons.remove(f"capped_{sorted(caps)[0]}")
    result = correction_limits(status, caps, reasons)
    if result is None:
        return
    assert status is UNVERIFIED
    assert caps <= CORRECTION_UNLIFTABLE_CAPS
    assert result == tuple(sorted(result)) and result
    assert set(result) <= CORRECTION_UNLIFTABLE_CAPS | CORRECTION_UNLIFTABLE_ABSENT
    for reason in reasons:
        assert reason in CORRECTION_UNLIFTABLE_ABSENT or (
            reason.startswith("capped_") and reason[len("capped_") :] in CORRECTION_UNLIFTABLE_CAPS
        )
    assert set(reasons) >= set(capped(*caps))


@settings(max_examples=200, deadline=None)
@given(
    caps=st.sets(st.sampled_from(sorted(CORRECTION_UNLIFTABLE_CAPS)), min_size=1, max_size=6),
    unknown=st.text(min_size=1, max_size=12).filter(
        lambda text: text not in CORRECTION_UNLIFTABLE_CAPS | CORRECTION_UNLIFTABLE_ABSENT
    ),
    where=st.sampled_from(["cap", "reason"]),
)
def test_property_one_unknown_string_always_runs_the_correction(
    caps: set[str], unknown: str, where: str
) -> None:
    reasons = list(capped(*sorted(caps)))
    assert correction_limits(UNVERIFIED, caps, reasons) is not None
    if where == "cap":
        caps = {*caps, unknown}
        reasons = list(capped(*sorted(caps)))
    else:
        reasons.append(unknown)
    assert correction_limits(UNVERIFIED, caps, reasons) is None


def test_the_cap_vocabulary_is_fully_classified() -> None:
    """A new cap constant must be classified here: allowlisted or explicitly running anyway."""

    minted = {
        value
        for name, value in vars(pipeline).items()
        if (name.startswith("CAP_") and name != "CAP_REASONS") and isinstance(value, str)
    }
    minted |= {pipeline.PLANNER_UNAVAILABLE, IDENTITY_UNREFERENCED, *CAP_REASONS}
    minted |= {"roster_over_budget", "ledger_untrusted", "restored_after_restart"}
    known = CORRECTION_UNLIFTABLE_CAPS | RUNS_ANYWAY
    assert minted <= known, sorted(minted - known)
    assert not CORRECTION_UNLIFTABLE_CAPS & RUNS_ANYWAY
    assert not CORRECTION_UNLIFTABLE_CAPS & CORRECTION_UNLIFTABLE_ABSENT
    assert minted >= CORRECTION_UNLIFTABLE_CAPS


# --- the wiring --------------------------------------------------------------------------


async def no_sleep(_seconds: float) -> None:
    return None


def fail_second_chunk(stages: Any) -> None:
    calls = 0

    def second_fails(_context: Any, _call: Any) -> None:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise GenerationError("generation_transport_failed", 502)

    stages.on_generate = second_fails


@pytest.mark.asyncio
async def test_a_capped_unverified_job_skips_the_correction_and_never_passes(
    tmp_path: Path,
) -> None:
    config = corrected()
    corrector = StubCorrector(state="completed")
    service, stages, _store = make_service(
        tmp_path, settings=config, corrector=corrector, sleep=no_sleep
    )
    fail_second_chunk(stages)
    job = await run_job(service, n=4, seed=10)
    assert job.state is GenerationJobState.COMPLETED_UNVERIFIED
    assert job.record["caps"] == ["n_incomplete"]
    record = job.record["correction"]
    assert record["status"] == "skipped" and record["reason"] == REASON_CORRECTION_SKIPPED_CAPPED
    assert record["capped_by"] == ["n_incomplete"]
    assert record["policy"] == {"mode": "after_generation", "correct_when": "not_passed"}
    assert corrector.calls == [] and corrector.released == []
    # Never a pass: no completed state, no pass proof, and an unverified label with the cap.
    assert job.record["result"]["passed"] is False and "pass_proof" not in job.record
    deliverable = job.record["deliverable"]
    assert deliverable["kind"] == "generation" and deliverable["label"] == "unverified"
    assert "capped_n_incomplete" in deliverable["reason_codes"]
    assert deliverable["correction_result_sha256"] is None
    assert job.record["result"]["label"] == "unverified"
    assert all(entry["stage"] != "correction" for entry in job.record["timeline"])
    await service.aclose()


@pytest.mark.asyncio
async def test_always_still_corrects_a_capped_job_and_it_still_never_passes(
    tmp_path: Path,
) -> None:
    config = corrected(correct_when="always")
    corrector = StubCorrector(state="completed")
    service, stages, _store = make_service(
        tmp_path, settings=config, corrector=corrector, sleep=no_sleep
    )
    fail_second_chunk(stages)
    job = await run_job(service, n=4, seed=10)
    assert len(corrector.calls) == 1
    assert job.record["correction"]["status"] != "skipped"
    assert job.state is GenerationJobState.COMPLETED_UNVERIFIED
    assert job.record["result"]["passed"] is False and "pass_proof" not in job.record
    assert job.record["deliverable"]["label"] == "unverified"
    await service.aclose()


@pytest.mark.asyncio
async def test_a_capped_job_with_a_violated_requirement_still_runs_the_correction(
    tmp_path: Path,
) -> None:
    config = corrected()
    corrector = StubCorrector(state="completed")
    service, stages, _store = make_service(
        tmp_path, failing_stages(config), settings=config, corrector=corrector, sleep=no_sleep
    )
    fail_second_chunk(stages)
    job = await run_job(service, n=4, seed=10)
    assert "n_incomplete" in job.record["caps"]
    assert len(corrector.calls) == 1
    assert job.record["correction"]["status"] != "skipped"
    assert job.record["result"]["passed"] is False
    await service.aclose()


# --- genskip: no violated mandatory row, nothing to correct ------------------------------


@pytest.mark.parametrize(
    ("status", "violated", "expected"),
    [
        pytest.param(FinalResultStatus.NEEDS_REVIEW, 0, True, id="soft_only_review"),
        pytest.param(UNVERIFIED, 0, True, id="unverified_without_a_violated_row"),
        pytest.param(FinalResultStatus.NEEDS_REVIEW, 1, False, id="one_violated_row"),
        pytest.param(UNVERIFIED, 2, False, id="unverified_beside_violated_rows"),
        pytest.param(FinalResultStatus.NOT_COMPLETED, 0, False, id="hard_defect_without_rows"),
        pytest.param(FinalResultStatus.PASSED_AUTOMATED_CHECKS, 0, False, id="pass_is_no_skip"),
        pytest.param(UNVERIFIED, -1, False, id="negative_count_is_refused"),
        pytest.param(UNVERIFIED, False, False, id="bool_is_no_count"),
        pytest.param(UNVERIFIED, None, False, id="missing_count_runs"),
        pytest.param(UNVERIFIED, 0.0, False, id="float_is_no_count"),
    ],
)
def test_the_nothing_violated_table(
    status: FinalResultStatus, violated: object, expected: bool
) -> None:
    assert nothing_violated(status, violated) is expected


@settings(max_examples=300, deadline=None)
@given(
    status=st.sampled_from(list(FinalResultStatus)),
    violated=st.one_of(st.integers(min_value=-3, max_value=50), st.none(), st.booleans()),
)
def test_property_a_violated_mandatory_row_always_runs_the_correction(
    status: FinalResultStatus, violated: object
) -> None:
    """Skip implies an int zero on a soft or unverified tier; any >= 1 count never skips."""

    skipped = nothing_violated(status, violated)
    if type(violated) is int and violated >= 1:
        assert skipped is False
    if skipped:
        assert type(violated) is int and violated == 0
        assert status in {FinalResultStatus.NEEDS_REVIEW, UNVERIFIED}


def unverifiable_stages(config: Any) -> ScriptedStages:
    return ScriptedStages(config, transport=ScriptedTransport({"r0": UNCLEAR}))


@pytest.mark.asyncio
async def test_an_unverifiable_only_verdict_never_calls_the_corrector_and_never_passes(
    tmp_path: Path,
) -> None:
    config = corrected()
    corrector = StubCorrector(state="completed")
    service, _stages, _store = make_service(
        tmp_path, unverifiable_stages(config), settings=config, corrector=corrector, sleep=no_sleep
    )
    job = await run_job(service, n=1, seed=10)
    record = job.record["correction"]
    assert record["status"] == "skipped"
    assert record["reason"] == REASON_CORRECTION_SKIPPED_NOTHING_VIOLATED
    assert record["violated_count"] == 0 and record["unverifiable_count"] >= 1
    assert record["policy"] == {"mode": "after_generation", "correct_when": "not_passed"}
    assert corrector.calls == [] and corrector.released == []
    # The verdict keeps its own non-pass state and label; the skip never lifts it.
    assert job.state is not GenerationJobState.COMPLETED
    assert job.record["result"]["passed"] is False and "pass_proof" not in job.record
    assert job.record["result"]["label"] != "passed"
    assert all(entry["stage"] != "correction" for entry in job.record["timeline"])
    await service.aclose()


@pytest.mark.asyncio
async def test_always_still_corrects_an_unverifiable_only_verdict(tmp_path: Path) -> None:
    config = corrected(correct_when="always")
    corrector = StubCorrector(state="completed")
    service, _stages, _store = make_service(
        tmp_path, unverifiable_stages(config), settings=config, corrector=corrector, sleep=no_sleep
    )
    job = await run_job(service, n=1, seed=10)
    assert len(corrector.calls) == 1
    assert job.record["correction"]["status"] != "skipped"
    await service.aclose()


@pytest.mark.asyncio
async def test_a_violated_row_still_runs_the_correction_without_caps(tmp_path: Path) -> None:
    config = corrected()
    corrector = StubCorrector(state="completed")
    service, _stages, _store = make_service(
        tmp_path, failing_stages(config), settings=config, corrector=corrector, sleep=no_sleep
    )
    job = await run_job(service, n=1, seed=10)
    assert len(corrector.calls) == 1
    assert job.record["correction"].get("reason") != REASON_CORRECTION_SKIPPED_NOTHING_VIOLATED
    await service.aclose()
