"""B4b planning-gate region re-plan (example E6; decisions 375-378, 384, 386).

The loop runs in the gate, before the single review bundle is stored. These tests drive it with
labelled doubles (a scripted auditor and a SAM-free region check) and pin: acceptance by the
pixel check only, every attempt counted and recorded, the original plan kept on exhaustion, no
second plan, no widening, and the deadline, cancel and lifecycle behaviour.
"""

from __future__ import annotations

import asyncio
import threading
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from image_correction.audit_plan import RegionKind, RequirementStatus
from image_correction.audit_service import AuditExecutionError
from image_correction.correction_gate import PreEditorStatus
from image_correction.evaluation_replay import canonical_plan_sha256
from image_correction.region_replan import RegionCheckError
from tests.support.call_waits import wait_for_call
from tests.unit.region_replan_fixtures import (
    BOX,
    MASK_SHA,
    FakeRegionCheck,
    ReplanAuditor,
    coordinator,
    invocation,
    plan_with_text,
    run_gate,
)
from tests.unit.test_correction_gate import ScriptedAuditor


def _outcomes(outcome: Any) -> list[str]:
    return [item.outcome for item in outcome.region_replan.attempts]


async def test_an_in_region_replan_becomes_the_single_bundle_plan(tmp_path: Path) -> None:
    auditor = ReplanAuditor(("dog",))
    check = FakeRegionCheck()

    outcome = await run_gate(tmp_path, auditor, check, 1)

    assert outcome.status is PreEditorStatus.AWAITING_REVIEW
    bundle = outcome.review_bundle
    assert bundle is not None and bundle.region_replan is outcome.region_replan
    assert [region.sam_text for region in bundle.audit_plan.regions] == ["dog"]
    assert _outcomes(outcome) == ["out_of_region", "in_region"]
    assert bundle.region_replan.final_plan_sha256() == bundle.audit_plan_sha256
    assert outcome.audit_plan_sha256 == canonical_plan_sha256(bundle.audit_plan)
    assert auditor.calls == 1 and auditor.replan_calls == 1
    assert auditor.attempts == [1]
    assert auditor.hints[0].box_percent_xyxy == BOX
    assert auditor.hints[0].avoid_targets == ("cat",)
    assert auditor.invocations[0].trusted_requirement_ledger is auditor.bound_ledgers[0]
    assert [call[2] for call in check.calls] == [("cat",), ("dog",)]


async def test_exhausted_replans_keep_the_original_plan_and_record_every_attempt(
    tmp_path: Path,
) -> None:
    auditor = ReplanAuditor(("bird", "cat"))
    check = FakeRegionCheck()

    outcome = await run_gate(tmp_path, auditor, check, 2)

    bundle = outcome.review_bundle
    assert bundle is not None
    assert [region.sam_text for region in bundle.audit_plan.regions] == ["cat"]
    assert _outcomes(outcome) == ["out_of_region"] * 3
    assert auditor.replan_calls == 2
    assert bundle.region_replan.final_plan_sha256() == bundle.audit_plan_sha256
    assert auditor.hints[1].avoid_targets == ("cat", "bird")


async def test_a_first_plan_inside_the_region_runs_no_replan_and_adds_no_field(
    tmp_path: Path,
) -> None:
    auditor = ReplanAuditor(("dog",))
    check = FakeRegionCheck(allowed=frozenset({"cat"}))

    outcome = await run_gate(tmp_path, auditor, check, 3)

    assert outcome.region_replan is None
    assert auditor.replan_calls == 0 and len(check.calls) == 1
    assert outcome.review_bundle is not None
    assert "region_replan" not in outcome.review_bundle.model_dump_json()


async def test_zero_attempts_makes_no_check_and_no_call(tmp_path: Path) -> None:
    auditor, check = ReplanAuditor(("dog",)), FakeRegionCheck()

    outcome = await run_gate(tmp_path, auditor, check, 0)

    assert outcome.region_replan is None
    assert auditor.replan_calls == 0 and check.calls == []


async def test_a_job_without_a_user_mask_is_untouched(tmp_path: Path) -> None:
    auditor, check = ReplanAuditor(("dog",)), FakeRegionCheck(no_mask=True)

    outcome = await run_gate(tmp_path, auditor, check, 2)

    assert outcome.region_replan is None and auditor.replan_calls == 0
    assert outcome.status is PreEditorStatus.AWAITING_REVIEW


async def test_the_full_protocol_auditor_without_replan_region_skips_the_loop(
    tmp_path: Path,
) -> None:
    """T10/F8: no per-edit permission drop and no loop under the full audit protocol."""

    class FullProtocolAuditor(ScriptedAuditor):
        """Labelled double: the full-protocol service has no ``replan_region``."""

    check = FakeRegionCheck()
    outcome = await run_gate(tmp_path, FullProtocolAuditor(), check, 3)

    assert outcome.region_replan is None and check.calls == []
    assert outcome.status is PreEditorStatus.AWAITING_REVIEW


async def test_an_auditor_without_replan_region_skips_the_loop_even_with_observations(
    tmp_path: Path,
) -> None:
    class ObservingAuditor(ScriptedAuditor):
        """Labelled double: readings are present but the service cannot re-plan."""

        def audit(self, invocation: Any) -> Any:
            return replace(super().audit(invocation), observation=())

    check = FakeRegionCheck()
    outcome = await run_gate(tmp_path, ObservingAuditor(), check, 3)

    assert outcome.region_replan is None and check.calls == []
    assert outcome.status is PreEditorStatus.AWAITING_REVIEW


async def test_an_auto_reference_stage_skips_the_loop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    auditor, check = ReplanAuditor(("dog",)), FakeRegionCheck()
    from image_correction.region_replan import RegionReplanHook

    gate = coordinator(auditor, RegionReplanHook(max_attempts=2, check=check))

    async def no_auto(*_args: object, **_kwargs: object) -> None:
        return None

    monkeypatch.setattr(gate, "_auto_references", object())
    monkeypatch.setattr(gate, "_run_auto_references", no_auto)
    outcome = await gate.run(invocation(tmp_path))

    assert outcome.region_replan is None
    assert auditor.replan_calls == 0 and check.calls == []


@pytest.mark.parametrize(
    ("step", "outcome_name", "detail"),
    [
        (RuntimeError("endpoint down"), "crashed", "planner_unavailable"),
        (AuditExecutionError("timeout"), "crashed", "planner_unavailable"),
        (AuditExecutionError("response_validation_failed"), "malformed", "reply_invalid"),
        (AuditExecutionError("observation-audit-plan-invalid"), "malformed", "reply_invalid"),
        (None, "malformed", "reply_invalid"),
    ],
)
async def test_a_planner_failure_is_a_counted_failed_attempt(
    tmp_path: Path, step: Any, outcome_name: str, detail: str
) -> None:
    auditor, check = ReplanAuditor((step, "dog")), FakeRegionCheck()

    outcome = await run_gate(tmp_path, auditor, check, 1)

    attempts = outcome.region_replan.attempts
    assert [item.outcome for item in attempts] == ["out_of_region", outcome_name]
    assert attempts[1].detail == detail and attempts[1].plan_sha256 is None
    assert auditor.replan_calls == 1
    assert [region.sam_text for region in outcome.review_bundle.audit_plan.regions] == ["cat"]


async def test_a_failed_attempt_still_leaves_room_for_the_next_one(tmp_path: Path) -> None:
    auditor, check = ReplanAuditor((RuntimeError("down"), "dog")), FakeRegionCheck()

    outcome = await run_gate(tmp_path, auditor, check, 2)

    assert _outcomes(outcome) == ["out_of_region", "crashed", "in_region"]
    assert auditor.replan_calls == 2
    assert [region.sam_text for region in outcome.review_bundle.audit_plan.regions] == ["dog"]


@pytest.mark.parametrize("error", [RegionCheckError("mask_unavailable"), RuntimeError("sam")])
async def test_a_sam_failure_on_a_replan_counts_and_is_never_in_region(
    tmp_path: Path, error: BaseException
) -> None:
    auditor = ReplanAuditor(("dog", "dog"))
    check = FakeRegionCheck(errors={1: error})

    outcome = await run_gate(tmp_path, auditor, check, 2)

    attempts = outcome.region_replan.attempts
    assert attempts[1].outcome == "crashed"
    assert attempts[1].detail in {"mask_unavailable", "sam_preview_failed"}
    assert attempts[1].plan_sha256 is not None
    assert attempts[2].outcome == "in_region"


async def test_a_sam_failure_on_the_first_plan_leaves_today_s_path(tmp_path: Path) -> None:
    auditor = ReplanAuditor(("dog",))
    check = FakeRegionCheck(errors={0: RuntimeError("sam")})

    outcome = await run_gate(tmp_path, auditor, check, 2)

    assert outcome.region_replan is None and auditor.replan_calls == 0
    assert outcome.status is PreEditorStatus.AWAITING_REVIEW


async def test_a_mask_that_changes_mid_loop_ends_it_and_keeps_the_first_plan(
    tmp_path: Path,
) -> None:
    auditor = ReplanAuditor(("dog", "dog", "dog"))
    check = FakeRegionCheck(masks={1: "f" * 64})

    outcome = await run_gate(tmp_path, auditor, check, 3)

    attempts = outcome.region_replan.attempts
    assert [item.outcome for item in attempts] == ["out_of_region", "crashed"]
    assert attempts[1].detail == "mask_changed"
    assert auditor.replan_calls == 1
    assert [region.sam_text for region in outcome.review_bundle.audit_plan.regions] == ["cat"]
    assert outcome.region_replan.user_mask_sha256 == MASK_SHA


async def test_an_empty_sam_support_is_out_of_region_with_its_reason(tmp_path: Path) -> None:
    auditor = ReplanAuditor(("ghost",))
    check = FakeRegionCheck(empty=frozenset({"ghost"}))

    outcome = await run_gate(tmp_path, auditor, check, 1)

    last = outcome.region_replan.attempts[-1]
    assert last.outcome == "out_of_region" and last.detail == "empty_sam_support"
    assert last.support_mask_sha256 is None


async def test_a_replan_with_an_unsupported_region_kind_is_refused_by_name(
    tmp_path: Path,
) -> None:
    def global_region(invocation_: Any) -> Any:
        first = ScriptedAuditor.audit(ReplanAuditor(), invocation_)
        region = first.plan.regions[0].model_copy(update={"kind": RegionKind.GLOBAL})
        plan = first.plan.model_copy(update={"regions": (region,)})
        return replace(first, plan=plan, observation=())

    auditor, check = ReplanAuditor((global_region,)), FakeRegionCheck()

    outcome = await run_gate(tmp_path, auditor, check, 1)

    last = outcome.region_replan.attempts[-1]
    assert last.outcome == "out_of_region" and last.detail == "unsupported_region_kind"
    assert len(check.calls) == 1
    assert [region.sam_text for region in outcome.review_bundle.audit_plan.regions] == ["cat"]


async def test_a_replan_that_changes_a_requirement_state_is_refused(tmp_path: Path) -> None:
    def flipped(invocation_: Any) -> Any:
        first = ScriptedAuditor.audit(ReplanAuditor(), invocation_)
        requirement = first.plan.requirements[0].model_copy(
            update={"status": RequirementStatus.SATISFIED}
        )
        plan = plan_with_text(first.plan, invocation_, "dog").model_copy(
            update={"requirements": (requirement,)}
        )
        return replace(first, plan=plan, observation=())

    auditor, check = ReplanAuditor((flipped,)), FakeRegionCheck()

    outcome = await run_gate(tmp_path, auditor, check, 1)

    last = outcome.region_replan.attempts[-1]
    assert last.outcome == "malformed" and last.detail == "requirement_set_changed"
    assert len(check.calls) == 1
    assert [region.sam_text for region in outcome.review_bundle.audit_plan.regions] == ["cat"]


async def test_a_replan_whose_reconciliation_is_forged_is_refused(tmp_path: Path) -> None:
    def forged(invocation_: Any) -> Any:
        first = ScriptedAuditor.audit(ReplanAuditor(), invocation_)
        plan = plan_with_text(first.plan, invocation_, "dog")
        lie = first.reconciliation.model_copy(update={"reason_codes": ("forged_reason",)})
        return replace(first, plan=plan, reconciliation=lie, observation=())

    auditor, check = ReplanAuditor((forged,)), FakeRegionCheck()

    outcome = await run_gate(tmp_path, auditor, check, 1)

    last = outcome.region_replan.attempts[-1]
    assert last.outcome == "malformed" and last.detail == "reconcile_not_edit"
    assert len(check.calls) == 1
    assert [region.sam_text for region in outcome.review_bundle.audit_plan.regions] == ["cat"]


async def test_the_replan_call_gets_the_remaining_planning_time(tmp_path: Path) -> None:
    now = [100.0]
    auditor, check = ReplanAuditor(("dog",)), FakeRegionCheck()

    await run_gate(tmp_path, auditor, check, 1, deadline=130.0, clock=lambda: now[0])

    assert auditor.timeouts == [30.0]
    assert [call[1] for call in check.calls] == [130.0, 130.0]


async def test_an_expired_deadline_admits_no_replan_call(tmp_path: Path) -> None:
    auditor, check = ReplanAuditor(("dog",)), FakeRegionCheck()

    outcome = await run_gate(tmp_path, auditor, check, 3, deadline=50.0, clock=lambda: 100.0)

    assert auditor.replan_calls == 0
    assert outcome.region_replan is None
    assert outcome.status is PreEditorStatus.AWAITING_REVIEW


async def test_a_deadline_that_runs_out_mid_loop_stops_further_calls(tmp_path: Path) -> None:
    now = [100.0]

    def slow(invocation_: Any) -> Any:
        now[0] = 200.0
        raise RuntimeError("late")

    auditor, check = ReplanAuditor((slow,)), FakeRegionCheck()

    outcome = await run_gate(tmp_path, auditor, check, 5, deadline=130.0, clock=lambda: now[0])

    assert auditor.replan_calls == 1
    assert _outcomes(outcome) == ["out_of_region", "crashed"]


async def test_cancel_waits_for_the_worker_thread_and_stores_nothing(tmp_path: Path) -> None:
    started, release = threading.Event(), threading.Event()

    def blocked(invocation_: Any) -> Any:
        started.set()
        assert release.wait(timeout=30)
        return ScriptedAuditor.audit(ReplanAuditor(), invocation_)

    auditor, check = ReplanAuditor((blocked,)), FakeRegionCheck()
    task = asyncio.ensure_future(run_gate(tmp_path, auditor, check, 2))
    try:
        await wait_for_call(started.is_set, "region replan never entered the auditor")
        task.cancel()
        await asyncio.sleep(0.05)
        assert not task.done()  # cancellation is delayed until the worker thread exits
    finally:
        release.set()
        await wait_for_call(task.done, "region replan did not finish after releasing the auditor")
    with pytest.raises(asyncio.CancelledError):
        task.result()
    assert auditor.replan_calls == 1 and len(check.calls) == 1


async def test_a_defect_raised_by_the_check_is_a_failed_attempt(tmp_path: Path) -> None:
    """A programming error in the check seam is a failed attempt, never a swallowed success."""

    auditor = ReplanAuditor(("dog",))
    check = FakeRegionCheck(errors={1: ValueError("defect")})

    outcome = await run_gate(tmp_path, auditor, check, 1)

    assert outcome.region_replan.attempts[-1].outcome == "crashed"
    assert [region.sam_text for region in outcome.review_bundle.audit_plan.regions] == ["cat"]


async def test_concurrent_loops_do_not_share_attempt_state(tmp_path: Path) -> None:
    async def one(index: int) -> Any:
        folder = tmp_path / str(index)
        folder.mkdir()
        auditor = ReplanAuditor(("dog",) if index % 2 else ("bird", "dog"))
        outcome = await run_gate(folder, auditor, FakeRegionCheck(), 2)
        return index, auditor, outcome

    results = await asyncio.gather(*(one(index) for index in range(6)))

    for index, auditor, outcome in results:
        expected = (
            ["out_of_region", "in_region"] if index % 2 else ["out_of_region"] * 2 + ["in_region"]
        )
        assert _outcomes(outcome) == expected
        assert auditor.replan_calls == len(expected) - 1


async def test_the_planner_and_sam_phases_alternate_and_never_overlap(tmp_path: Path) -> None:
    """8 GB alternation: each phase has ended before the next starts (one model at a time)."""

    events: list[str] = []
    active = [0]
    peak = [0]
    lock = threading.Lock()

    def phase(name: str) -> None:
        with lock:
            active[0] += 1
            peak[0] = max(peak[0], active[0])
            events.append(f"open:{name}")

    def done(name: str) -> None:
        with lock:
            active[0] -= 1
            events.append(f"close:{name}")

    class TrackedAuditor(ReplanAuditor):
        def replan_region(self, *args: Any, **kwargs: Any) -> Any:
            phase("vlm")
            try:
                return super().replan_region(*args, **kwargs)
            finally:
                done("vlm")

    class TrackedCheck(FakeRegionCheck):
        def __call__(self, *args: Any, **kwargs: Any) -> Any:
            phase("sam")
            try:
                return super().__call__(*args, **kwargs)
            finally:
                done("sam")

    outcome = await run_gate(tmp_path, TrackedAuditor(("bird", "dog")), TrackedCheck(), 2)

    assert _outcomes(outcome) == ["out_of_region", "out_of_region", "in_region"]
    assert peak[0] == 1 and active[0] == 0
    assert events == [
        "open:sam",
        "close:sam",
        "open:vlm",
        "close:vlm",
        "open:sam",
        "close:sam",
        "open:vlm",
        "close:vlm",
        "open:sam",
        "close:sam",
    ]


async def test_a_first_plan_with_a_count_selection_skips_the_loop(tmp_path: Path) -> None:
    from image_correction.audit_plan import RegionSelection

    class CountAuditor(ReplanAuditor):
        """Labelled double: the first plan selects by count, which the pixel test cannot bind."""

        def audit(self, invocation: Any) -> Any:
            result = super().audit(invocation)
            region = result.plan.regions[0].model_copy(update={"selection": RegionSelection.COUNT})
            return replace(result, plan=result.plan.model_copy(update={"regions": (region,)}))

    auditor, check = CountAuditor(("dog",)), FakeRegionCheck()
    outcome = await run_gate(tmp_path, auditor, check, 2)

    assert outcome.region_replan is None
    assert auditor.replan_calls == 0 and check.calls == []


async def test_the_requirement_ledger_is_the_first_audit_s_in_every_replan(
    tmp_path: Path,
) -> None:
    auditor = ReplanAuditor(("bird", "dog"))

    outcome = await run_gate(tmp_path, auditor, FakeRegionCheck(), 2)

    assert {id(item.trusted_requirement_ledger) for item in auditor.invocations} == {
        id(auditor.bound_ledgers[0])
    }
    assert outcome.review_bundle.ledger_sha256 == outcome.ledger_sha256


async def test_review_mode_shows_the_final_plan_and_the_attempt_records(tmp_path: Path) -> None:
    """T17: the human reviews one bundle that carries the plan and every attempt."""

    outcome = await run_gate(tmp_path, ReplanAuditor(("bird", "dog")), FakeRegionCheck(), 2)

    bundle = outcome.review_bundle
    assert bundle is not None and outcome.status is PreEditorStatus.AWAITING_REVIEW
    payload = bundle.model_dump(mode="json")
    assert [item["outcome"] for item in payload["region_replan"]["attempts"]] == [
        "out_of_region",
        "out_of_region",
        "in_region",
    ]
    assert [item["sam_text"] for item in payload["audit_plan"]["regions"]] == ["dog"]


@pytest.mark.parametrize(
    ("verdict", "reason"),
    [(False, "flux_prompt_budget_unsupported"), ("route_prompt_too_long", "route_prompt_too_long")],
)
async def test_a_refusal_of_an_accepted_replan_names_the_replanned_plan(
    tmp_path: Path, verdict: bool | str, reason: str
) -> None:
    """G-F1/S-F3: the pre-review refusal binds the final plan and keeps the attempt records."""

    seen: list[str] = []

    def refuse(plan: Any, _invocation: Any) -> bool | str:
        seen.append(plan.regions[0].sam_text)
        return verdict

    auditor = ReplanAuditor(("bird", "dog"))
    outcome = await run_gate(tmp_path, auditor, FakeRegionCheck(), 2, pre_review_check=refuse)

    assert seen == ["dog"]
    assert outcome.status is PreEditorStatus.NEEDS_REVIEW and outcome.review_bundle is None
    assert outcome.reason_codes == (reason,)
    replanned = plan_with_text(
        ScriptedAuditor.audit(ReplanAuditor(), auditor.invocations[0]).plan,
        auditor.invocations[0],
        "dog",
    )
    assert outcome.audit_plan_sha256 == canonical_plan_sha256(replanned)
    assert outcome.region_replan is not None
    assert _outcomes(outcome) == ["out_of_region", "out_of_region", "in_region"]
    assert outcome.region_replan.final_plan_sha256() == outcome.audit_plan_sha256
    assert "region_replan" in outcome.model_dump_json()


async def test_a_refusal_after_exhausted_replans_names_the_first_plan_and_keeps_records(
    tmp_path: Path,
) -> None:
    outcome = await run_gate(
        tmp_path,
        ReplanAuditor(("bird",)),
        FakeRegionCheck(),
        1,
        pre_review_check=lambda _plan, _invocation: False,
    )

    assert outcome.status is PreEditorStatus.NEEDS_REVIEW
    assert outcome.region_replan is not None
    assert _outcomes(outcome) == ["out_of_region", "out_of_region"]
    assert outcome.audit_plan_sha256 == outcome.region_replan.attempts[0].plan_sha256


async def test_a_refusal_without_a_replan_carries_no_evidence(tmp_path: Path) -> None:
    outcome = await run_gate(
        tmp_path,
        ReplanAuditor(("dog",)),
        FakeRegionCheck(allowed=frozenset({"cat"})),
        1,
        pre_review_check=lambda _plan, _invocation: False,
    )

    assert outcome.status is PreEditorStatus.NEEDS_REVIEW and outcome.region_replan is None


def test_an_outcome_cannot_carry_evidence_for_another_plan(tmp_path: Path) -> None:
    """The relaxed validator still binds terminal evidence to the plan it ends at."""

    from image_correction.correction_gate import _blocked

    evidence = asyncio.run(
        run_gate(tmp_path, ReplanAuditor(("bird",)), FakeRegionCheck(), 1)
    ).region_replan
    assert evidence is not None
    ok = _blocked("r1", "x", audit_plan_sha256=evidence.final_plan_sha256(), region_replan=evidence)
    assert ok.region_replan == evidence
    with pytest.raises(ValueError, match="does not match the outcome plan"):
        _blocked("r1", "x", audit_plan_sha256="0" * 64, region_replan=evidence)
    with pytest.raises(ValueError, match="does not match the outcome plan"):
        _blocked("r1", "x", region_replan=evidence)


_CHOICES = st.sampled_from(["in", "out", "crash", "malformed", "none", "sam"])


@pytest.fixture(scope="module")
def shared_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("region-replan-props")


@settings(max_examples=60, deadline=None)
@given(cap=st.integers(min_value=0, max_value=5), steps=st.lists(_CHOICES, max_size=6))
def test_prop_loop_bound_and_never_widen(cap: int, steps: list[str], shared_dir: Path) -> None:
    """Planner calls <= N; an accepted plan is always one the pixel check found inside."""

    script: list[Any] = []
    errors: dict[int, BaseException] = {}
    for position, step in enumerate(steps):
        script.append(
            {
                "in": "dog",
                "out": "bird",
                "crash": RuntimeError("down"),
                "malformed": AuditExecutionError("response_validation_failed"),
                "none": None,
                "sam": "dog",
            }[step]
        )
        if step == "sam":
            errors[position + 1] = RuntimeError("sam")
    auditor, check = ReplanAuditor(tuple(script), default="bird"), FakeRegionCheck(errors=errors)

    outcome = asyncio.run(run_gate(shared_dir, auditor, check, cap))

    assert auditor.replan_calls <= cap
    bundle = outcome.review_bundle
    assert bundle is not None
    texts = {region.sam_text for region in bundle.audit_plan.regions}
    evidence = outcome.region_replan
    if evidence is None:
        assert auditor.replan_calls == 0 and texts == {"cat"}
        return
    assert len(evidence.attempts) - 1 == auditor.replan_calls
    accepted = [item for item in evidence.attempts if item.outcome == "in_region"]
    if accepted:
        assert texts <= check.allowed and accepted[0] is evidence.attempts[-1]
    else:
        assert texts == {"cat"}
    assert evidence.final_plan_sha256() == bundle.audit_plan_sha256
