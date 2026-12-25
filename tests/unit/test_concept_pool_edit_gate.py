"""The edit catalogue wait inside the correction planning gate (R-206, R-242, R-261).

Real: the correction runtime with its planning deadline, ``AutoReferenceStage`` and
``ConceptSelectionStage``. Labelled doubles: the gate coordinator (it runs only the reference
stage), the pool service, the VLM, the knowledge service and the judge. The wait and the planning
limits are the committed 8 GB edit values divided by 300, so one 900 s wait takes 3 s here.
"""

from __future__ import annotations

import asyncio
import json
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from image_correction.auto_reference_stage import AutoReferenceStage
from image_correction.concept_pool_contracts import (
    ConceptPoolRequest,
    ConceptPoolResponse,
    failed_pool_response,
)
from tests.unit import test_reffix_admission as rf
from tests.unit.route_a_doubles import PoolDouble
from tests.unit.test_correction_runtime import (
    composed_runtime,
    gate_invocation,
    png_bytes,
    request,
)

SCALE = 300.0
SCALED_WAIT = 900.0 / SCALE
COMMITTED_GATE_SECONDS = 2595.0 / SCALE
GATE_SECONDS_BEFORE = 720.0 / SCALE
AMBIGUOUS = "planning_outcome_ambiguous"


class ColdPool(PoolDouble):
    """Labelled double: the catalogue is ``building`` until ``ready_after`` seconds, then usable."""

    def __init__(self, ready_after: float) -> None:
        super().__init__({"hat": [("hat", "Hat", ("asset-hat-1", "asset-hat-2"))]})
        self.ready_after = ready_after
        self.first: float | None = None

    async def pool(self, request: ConceptPoolRequest) -> ConceptPoolResponse:
        now = time.monotonic()
        self.first = now if self.first is None else self.first
        if now - self.first >= self.ready_after:
            return await super().pool(request)
        return failed_pool_response(
            request, "catalogue_unusable", seconds=0.01, catalogue_state="building"
        )


async def edit_job(
    root: Path, monkeypatch: pytest.MonkeyPatch, *, ready_after: float, gate_seconds: float
) -> tuple[Any, Any]:
    """One edit job whose planning gate runs the reference stage: the job row and the outcome."""

    original, ledger = rf._ledger()
    for name in ("stage", "runtime"):
        (root / name).mkdir()
    harness = rf.Harness(root / "stage", ledger)
    reply = {"reading": "The request names the hat.", "relations": {"C1": "same"}}
    values: dict[str, Any] = {
        "stage_seconds": 5,
        "catalogue_wait_seconds": SCALED_WAIT,
        "pool_timeout_seconds": 0.35,
        "pool_retry_interval_seconds": 0.05,
        "call_timeout_seconds": 0.5,
        "max_calls_per_job": 1,
        "context_mode": "none",
    }
    selector, _ = rf.local_stage(
        rf.Lease(rf.VlmClientDouble(rf.owned(json.dumps(reply)))),
        pool=ColdPool(ready_after),
        **values,
    )
    service = rf.V3Service(
        {harness.hat: [rf.Ref("hat-1", raw=0.92), rf.Ref("hat-2", raw=0.89)]},
        signer="correction_retrieval",
    )
    harness.stage = AutoReferenceStage(
        settings=rf._references(
            per_keyword_max_references=1,
            max_keywords=2,
            catalogue={"selection": rf.local_settings(**values), "reserve_per_keyword": 1},
        ),
        planner_settings=rf.EDIT_PLANNER,
        client_factory=lambda: rf._client(service, principal_id="correction_retrieval"),
        judge=rf.ScriptedJudge(default="mismatch", consistency={"K1_reference_1": "consistent"}),
        project_root=root,
        clock=lambda: rf.NOW,
        max_source_bytes=1_000_000,
        concept_selector_factory=lambda: selector,
    )
    source_image = rf._source(root)
    runtime = composed_runtime(root / "runtime")
    source = png_bytes()
    correction_request = request(source)
    submission = runtime.submit(
        correction_request,
        actor_id="actor-1",
        source_bytes=source,
        source_media_type="image/png",
        reference_bundle=None,
        idempotency_key="edit-gate",
        evaluated_at=datetime.now(UTC),
    )
    object.__setattr__(runtime._settings, "planning_timeout_seconds", gate_seconds)

    async def gate(_invocation: Any) -> Any:
        return await asyncio.to_thread(
            rf._run,
            harness,
            ledger,
            original,
            source_image,
            request=rf._request(policy=rf.CorrectionPolicy(max_extra_vlm_calls=2)),
        )

    monkeypatch.setattr(runtime._requirements.coordinator, "run", gate)
    # The double returns the stage result where a plan would be, so nothing is stored from it.
    monkeypatch.setattr(
        runtime,
        "_persist_planning_outcome",
        lambda job_id, outcome, *, generation_leg: runtime.store.get_job(job_id),
    )
    try:
        return await runtime.execute_planning(
            submission, gate_invocation(root / "runtime", correction_request, source)
        )
    finally:
        await runtime.close()


async def test_a_build_ready_inside_the_wait_gives_the_edit_its_references(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 800 s into the build: later than the whole planning limit was before it held the wait.
    ready = 800.0 / SCALE
    assert GATE_SECONDS_BEFORE < ready < SCALED_WAIT

    job, outcome = await edit_job(
        project_tmp, monkeypatch, ready_after=ready, gate_seconds=COMMITTED_GATE_SECONDS
    )

    assert outcome is not None and job.reason_code != AMBIGUOUS
    assert "picked" in outcome.evidence.catalogue_selection.values() and len(outcome.blobs) == 1


async def test_a_spent_wait_ends_without_references_and_keeps_the_plan(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    job, outcome = await edit_job(
        project_tmp, monkeypatch, ready_after=3600.0, gate_seconds=COMMITTED_GATE_SECONDS
    )

    assert outcome is not None and job.reason_code != AMBIGUOUS
    assert not outcome.blobs


async def test_a_gate_shorter_than_the_wait_loses_the_plan(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The control: why a profile whose planning limit cannot hold the catalogue stage is refused.
    job, outcome = await edit_job(
        project_tmp, monkeypatch, ready_after=3600.0, gate_seconds=GATE_SECONDS_BEFORE
    )

    assert outcome is None and job.reason_code == AMBIGUOUS
