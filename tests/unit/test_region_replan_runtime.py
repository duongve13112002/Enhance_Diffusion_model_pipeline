"""B4b in the durable runtime: the gate gets the planning deadline; a crash settles ambiguous.

A re-plan loop that crashes the gate must leave the job exactly where any other planning crash
leaves it (needs review, ambiguous outcome); nothing is authorized and the gate is not re-entered.
"""

from __future__ import annotations

import hashlib
import time
from pathlib import Path
from typing import Any

import pytest

from image_correction.correction_gate import CorrectionGateInvocation
from image_correction.correction_jobs import CorrectionArtifactKind, CorrectionJobState
from image_correction.correction_runtime import CorrectionRuntimeError
from image_correction.region_replan import RegionReplanHook
from tests.unit.region_replan_fixtures import FakeRegionCheck, ReplanAuditor
from tests.unit.test_correction_runtime import _submit_planning, composed_runtime


@pytest.mark.asyncio
async def test_the_gate_receives_a_deadline_inside_the_planning_timeout(
    project_tmp: Path,
) -> None:
    runtime = composed_runtime(project_tmp)
    submission, invocation = _submit_planning(runtime, project_tmp, "replan-deadline")
    seen: list[CorrectionGateInvocation] = []

    async def recording_gate(invocation_: CorrectionGateInvocation) -> object:
        seen.append(invocation_)
        raise RuntimeError("test-only gate stop")

    runtime._requirements.coordinator.run = recording_gate  # type: ignore[method-assign]
    before = time.monotonic()
    await runtime.execute_planning(submission, invocation)
    after = time.monotonic()

    assert len(seen) == 1 and invocation.deadline_monotonic is None  # the caller's is untouched
    deadline = seen[0].deadline_monotonic
    assert deadline is not None
    assert before < deadline <= after + runtime._settings.planning_timeout_seconds
    assert seen[0].request is invocation.request
    await runtime.close()


@pytest.mark.asyncio
async def test_a_replanned_job_stores_one_bundle_that_carries_the_attempt_records(
    project_tmp: Path,
) -> None:
    """Variant P: one stored bundle, one digest, and no authorization written while planning."""

    auditor = ReplanAuditor(("bird", "dog"))
    runtime = composed_runtime(project_tmp, auditor=auditor)
    runtime._requirements.coordinator._region_replan = RegionReplanHook(
        max_attempts=2, check=FakeRegionCheck()
    )
    submission, invocation = _submit_planning(runtime, project_tmp, "replan-single-bundle")

    planned, outcome = await runtime.execute_planning(submission, invocation)

    assert planned.state is CorrectionJobState.AWAITING_PLAN_REVIEW
    assert outcome is not None and outcome.region_replan is not None
    artifacts = runtime.store.artifacts_for_job(planned.job_id)
    bundles = [item for item in artifacts if item.kind is CorrectionArtifactKind.PLAN_REVIEW_BUNDLE]
    assert len(bundles) == 1
    stored = runtime.store.read_artifact(bundles[0].artifact_id)
    assert hashlib.sha256(stored).hexdigest() == bundles[0].sha256
    assert b"region-replan-evidence-v1" in stored and stored.count(b'"outcome":"in_region"') == 1
    assert CorrectionArtifactKind.REVIEWED_AUTHORIZATION not in {item.kind for item in artifacts}
    assert auditor.replan_calls == 2
    await runtime.close()


@pytest.mark.asyncio
async def test_a_gate_crash_in_the_loop_settles_ambiguous_and_is_not_re_entered(
    project_tmp: Path,
) -> None:
    runtime = composed_runtime(project_tmp)
    submission, invocation = _submit_planning(runtime, project_tmp, "replan-crash")
    calls: list[Any] = []

    async def crashing_gate(invocation_: object) -> object:
        calls.append(invocation_)
        raise RuntimeError("test-only crash after a re-plan call")

    runtime._requirements.coordinator.run = crashing_gate  # type: ignore[method-assign]
    planned, outcome = await runtime.execute_planning(submission, invocation)

    assert outcome is None
    assert planned.state is CorrectionJobState.NEEDS_REVIEW
    assert planned.reason_code == "planning_outcome_ambiguous"
    with pytest.raises(CorrectionRuntimeError, match="stale"):
        await runtime.execute_planning(submission, invocation)
    assert len(calls) == 1
    await runtime.close()
