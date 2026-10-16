"""The B4b region re-plan loop composed with the merged VLM step (R3-MERGED-VLM M3a merge).

The merged call replaces the requirement planner call (it yields the ledger); the loop re-plans
the AUDIT plan through ``auditor.replan_region``. These tests drive both with labelled doubles
(a scripted merged transport, a scripted auditor and a SAM-free region check) and pin: the loop
still runs when ``merged_vlm.mode`` is on, the merged call happens once and never per re-plan,
every re-plan binds the merged ledger, and the final plan digest and the attempt records agree on
every post-loop outcome. Nothing here is live evidence of a model or of SAM.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from image_correction.correction_gate import (
    PreEditorOutcome,
    PreEditorStatus,
    RequirementAuditCoordinator,
)
from image_correction.evaluation_replay import canonical_plan_sha256
from image_correction.merged_vlm_edit import MergedEditPlanner
from image_correction.region_replan import RegionReplanHook
from image_correction.requirement_ledger import PlannerAttemptKind
from tests.unit.merged_vlm_service_doubles import (
    FAST,
    LEAK_SPAN,
    TARGET,
    ConceptSourceDouble,
    TransportDouble,
    fast_planning,
    oracle,
    service_for,
)
from tests.unit.region_replan_fixtures import FakeRegionCheck, ReplanAuditor
from tests.unit.test_merged_vlm_gate_wiring import CAT, _base_planner, _invocation


def _run_merged_replan(
    tmp_path: Path,
    auditor: ReplanAuditor,
    check: FakeRegionCheck,
    max_attempts: int,
    *,
    pre_review_check: Any = None,
) -> tuple[PreEditorOutcome, TransportDouble, ConceptSourceDouble]:
    transport = TransportDouble(default=oracle({"cat_c": "wanted"}))
    source = ConceptSourceDouble((CAT,))
    step = MergedEditPlanner(
        service=service_for(transport, planning=fast_planning(), **FAST),
        concepts=source,
        target=TARGET,
        leak_min_span_bytes=LEAK_SPAN,
        candidate_check="structured_only",
    )
    gate = RequirementAuditCoordinator(
        planner=_base_planner(),  # its provider double fails the test if the planner is called
        auditor=auditor,
        merged=step,
        region_replan=RegionReplanHook(max_attempts=max_attempts, check=check),
        pre_review_check=pre_review_check,
    )
    outcome = asyncio.run(gate.run(_invocation(tmp_path, "a red cat")))
    return outcome, transport, source


def test_the_loop_runs_with_the_merged_step_and_the_merged_call_is_made_once(
    tmp_path: Path,
) -> None:
    auditor = ReplanAuditor(("bird", "dog"))
    check = FakeRegionCheck()

    outcome, transport, source = _run_merged_replan(tmp_path, auditor, check, 2)

    assert outcome.status is PreEditorStatus.AWAITING_REVIEW
    # One merged call and one concept retrieval for the whole job, none per re-plan.
    assert transport.attempts == [PlannerAttemptKind.NORMAL]
    assert source.calls == ["gate-job"]
    # The loop ran its two re-plans through the auditor, each recorded and checked by SAM.
    assert auditor.calls == 1 and auditor.replan_calls == 2
    assert outcome.region_replan is not None
    assert [item.outcome for item in outcome.region_replan.attempts] == [
        "out_of_region",
        "out_of_region",
        "in_region",
    ]
    assert [call[2] for call in check.calls] == [("cat",), ("bird",), ("dog",)]
    # The merged evidence is still carried beside the loop's records.
    assert outcome.merged_edit_rewrite is not None and outcome.merged_seconds is not None


def test_every_replan_binds_the_merged_ledger_and_the_final_plan(tmp_path: Path) -> None:
    auditor = ReplanAuditor(("bird", "dog"))

    outcome, _transport, _source = _run_merged_replan(tmp_path, auditor, FakeRegionCheck(), 2)

    bundle = outcome.review_bundle
    assert bundle is not None and outcome.ledger is not None
    # The audit plan comes from the auditor on the merged ledger: the merged path changes no plan.
    assert {id(item.trusted_requirement_ledger) for item in auditor.invocations} == {
        id(auditor.bound_ledgers[0])
    }
    assert auditor.bound_ledgers[0].sha256 == outcome.ledger.sha256 == outcome.ledger_sha256
    assert bundle.ledger_sha256 == outcome.ledger_sha256
    assert [region.sam_text for region in bundle.audit_plan.regions] == ["dog"]
    final = canonical_plan_sha256(bundle.audit_plan)
    assert outcome.audit_plan_sha256 == bundle.audit_plan_sha256 == final
    assert bundle.region_replan is outcome.region_replan
    assert outcome.region_replan is not None
    assert outcome.region_replan.final_plan_sha256() == final


def test_exhausted_replans_keep_the_first_plan_with_the_merged_step_on(tmp_path: Path) -> None:
    auditor = ReplanAuditor(("bird", "cat"))

    outcome, transport, _source = _run_merged_replan(tmp_path, auditor, FakeRegionCheck(), 2)

    bundle = outcome.review_bundle
    assert bundle is not None and outcome.region_replan is not None
    assert transport.attempts == [PlannerAttemptKind.NORMAL]
    assert auditor.replan_calls == 2
    assert [region.sam_text for region in bundle.audit_plan.regions] == ["cat"]
    assert [item.outcome for item in outcome.region_replan.attempts] == ["out_of_region"] * 3
    assert outcome.audit_plan_sha256 == outcome.region_replan.attempts[0].plan_sha256
    assert outcome.region_replan.final_plan_sha256() == outcome.audit_plan_sha256


@pytest.mark.parametrize("replans", [("bird", "dog"), ("bird",)])
def test_a_refusal_after_the_loop_binds_the_final_plan_and_keeps_the_merged_evidence(
    tmp_path: Path, replans: tuple[str, ...]
) -> None:
    seen: list[str] = []

    def refuse(plan: Any, _invocation: Any) -> bool:
        seen.append(plan.regions[0].sam_text)
        return False

    auditor = ReplanAuditor(replans)
    outcome, transport, _source = _run_merged_replan(
        tmp_path, auditor, FakeRegionCheck(), 2, pre_review_check=refuse
    )

    assert outcome.status is PreEditorStatus.NEEDS_REVIEW and outcome.review_bundle is None
    assert transport.attempts == [PlannerAttemptKind.NORMAL]
    assert outcome.region_replan is not None
    assert outcome.audit_plan_sha256 == outcome.region_replan.final_plan_sha256()
    assert seen == [replans[-1] if "dog" in replans else "cat"]
    assert outcome.merged_edit_rewrite is not None
    # The merged seconds are an in-process observation: they never enter the serialised bytes.
    assert "merged_seconds" not in outcome.model_dump_json()
    assert "region_replan" in outcome.model_dump_json()
