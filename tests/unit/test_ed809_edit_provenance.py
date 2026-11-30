"""Read-only planning evidence projection through strict v1 and extended details."""

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from image_correction.correction_jobs import CorrectionArtifactKind, CorrectionJobState
from image_correction.correction_jobs_api import _job_details, planning_details
from image_correction.requirement_ledger import RequirementLedger
from tests.unit import test_correction_http_client as http
from tests.unit.test_edit_e2e_service import ACTOR, JOB, FakeStore, _durable

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
DETAIL = "audit_reply:contract:existing_object_edits_need_an_operation"


class DetailsStore(FakeStore):
    def current_deliverable(self, job_id: str) -> None:
        assert job_id == JOB


def _record(store: FakeStore, **changes: Any) -> str:
    ledger = RequirementLedger.model_validate_json((FIXTURES / "ed809-ledger.json").read_bytes())
    document = {
        "request_id": JOB,
        "ledger": ledger.model_dump(mode="json"),
        "ledger_sha256": ledger.sha256,
        "reason_codes": ["audit_execution_failed", DETAIL, "audit_reply:private text"],
    }
    return store.add(
        JOB, CorrectionArtifactKind.PLANNING_EVIDENCE, json.dumps(document | changes).encode()
    )


def test_details_v1_preserves_exact_shape_and_v2_has_verified_planner() -> None:
    store = DetailsStore()
    job = _durable(JOB, CorrectionJobState.FAILED, actor=ACTOR)
    _record(store)
    older = _job_details(store, job)  # type: ignore[arg-type]
    newer = _job_details(store, job, planning=True)  # type: ignore[arg-type]
    assert older["schema"] == "correction-job-details/1"
    assert "planning" not in older
    evidence = newer.pop("planning")
    assert newer == older | {"schema": "correction-job-details/2"}
    assert evidence["status"] == "available"
    assert evidence["planner_attribution"]["planner_provider"] == "claude_haiku"
    assert evidence["audit_codes"] == ["audit_execution_failed", DETAIL]


@pytest.mark.parametrize(
    "planning",
    [
        [],
        {"status": "available", "planner_attribution": {}, "audit_codes": []},
        {"status": "available", "planner_attribution": None, "audit_codes": ["raw reply"]},
        {
            "status": "missing",
            "planner_attribution": None,
            "audit_codes": ["audit_execution_failed"],
        },
    ],
)
def test_malformed_optional_planning_keeps_the_other_job_details(planning: object) -> None:
    document = {
        "schema": "correction-job-details/2",
        "job_id": http.JOB,
        "state": "completed",
        "verdict": None,
        "requirements": [],
        "preservation": None,
        "stage_timings": [],
        "planning": planning,
    }

    async def run() -> None:
        async with http.started(
            http.info_or(lambda _request: http.json_reply(document))
        ) as service:
            details = await service.details(http.JOB, planning=True)
            assert details is not None and details["stage_timings"] == []
            assert "planning" not in details

    asyncio.run(run())


@pytest.mark.parametrize(
    "condition", ["missing", "duplicate", "cross_job", "tamper", "ledger_hash"]
)
def test_invalid_planning_records_produce_no_attribution(condition: str) -> None:
    store = FakeStore()
    if condition != "missing":
        changes = {
            "cross_job": {"request_id": "other-job"},
            "ledger_hash": {"ledger_sha256": "a" * 64},
        }.get(condition, {})
        artifact_id = _record(store, **changes)
        if condition == "duplicate":
            _record(store)
        if condition == "tamper":
            store.data[artifact_id] += b" "
    job = _durable(JOB, CorrectionJobState.FAILED)
    result = planning_details(store, job)  # type: ignore[arg-type]
    assert result == {
        "status": "missing" if condition == "missing" else "unreadable",
        "planner_attribution": None,
        "audit_codes": [],
    }
