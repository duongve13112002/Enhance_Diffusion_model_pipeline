"""Read-only planning evidence projection through strict v1 and extended details."""

import asyncio
import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from image_correction.correction_jobs import (
    CandidateAttemptRecord,
    CorrectionArtifactKind,
    CorrectionJobState,
)
from image_correction.correction_jobs_api import _job_details, planning_details
from image_correction.requirement_ledger import RequirementLedger
from tests.unit import test_correction_http_client as http
from tests.unit.test_correction_jobs import create_job
from tests.unit.test_correction_jobs import store as correction_store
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


@pytest.mark.parametrize(
    "source", [CorrectionArtifactKind.PLANNING_EVIDENCE, CorrectionArtifactKind.FINAL_REPORT]
)
@pytest.mark.parametrize("condition", ["valid", "wrong_job", "digest_mismatch", "tampered_bytes"])
def test_provider_failure_projection_requires_owned_hash_bound_evidence(
    source: CorrectionArtifactKind,
    condition: str,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = correction_store(project_tmp)
    job = create_job(store, JOB)
    is_planning = source is CorrectionArtifactKind.PLANNING_EVIDENCE
    known_failures = [
        {
            "provider": "claude",
            "role": role,
            "phase": "ledger_reservation",
            "reason": "named_edit_slot_already_reserved",
            "exception_class": "ClaudeNamedEditSlotReservedError",
            "request_sent": False,
        }
        for role in ("reader", "verification", "count")
    ]
    known_failures.append(
        {
            "provider": "local",
            "role": "placement",
            "phase": "placement",
            "reason": "placement_transport_refused",
            "exception_class": "RuntimeError",
        }
    )
    planning: dict[str, Any] = {"request_id": JOB, "reason_codes": []}
    document_job = "other-job" if condition == "wrong_job" else JOB
    if is_planning:
        planning = {
            "request_id": document_job,
            "reason_codes": ["planner_execution_failed"],
            "planner_error_class": "RuntimeError",
            "provider_failures": known_failures,
        }
        document = planning
        expected = [
            {
                "role": "planner",
                "phase": "planner_execution",
                "reason": "planner_execution_failed",
                "exception_class": "RuntimeError",
            },
            *known_failures,
        ]
    else:
        store.add_artifact(
            JOB,
            CorrectionArtifactKind.PLANNING_EVIDENCE,
            "application/json",
            json.dumps(planning).encode(),
        )
        document = {"job_id": document_job, "provider_failures": known_failures}
        expected = known_failures
    data = json.dumps(document).encode()
    stored, _ = store.add_artifact(JOB, source, "application/json", data)
    if not is_planning:
        store.record_candidate(
            CandidateAttemptRecord(
                job_id=JOB,
                ordinal=0,
                service_id="fixture",
                pipeline_status="not_completed",
                result_sha256=stored.sha256,
                result_artifact_id=stored.artifact_id,
                raw_candidate_artifact_id=None,
                reason_codes=(),
                production_eligible=False,
                evaluation_only=False,
                reviewable=False,
                created_at=datetime.now(UTC),
            )
        )
    if condition == "tampered_bytes":
        store.artifact_path(stored.artifact_id).write_bytes(data + b" ")
    elif condition == "digest_mismatch":
        # The store checks the bytes against the artifact table. Simulate an inconsistent
        # projection index while using the real persisted and independently validated bytes.
        assert store.read_artifact(stored.artifact_id) == data
        other_digest = "0" * 64
        if is_planning:
            (record,) = store.artifacts_for_job(JOB)
            mismatched_artifact = replace(record, sha256=other_digest)
            monkeypatch.setattr(store, "artifacts_for_job", lambda _: (mismatched_artifact,))
        else:
            (candidate,) = store.candidates_for_job(JOB)
            mismatched_candidate = replace(candidate, result_sha256=other_digest)
            monkeypatch.setattr(store, "candidates_for_job", lambda _: (mismatched_candidate,))

    assert "provider_failures" not in planning_details(store, job)
    details = planning_details(store, job, diagnostics=True)
    if condition == "valid":
        assert details["status"] == "available"
        assert details["provider_failures"] == expected
    else:
        assert details == {
            "status": "unreadable",
            "planner_attribution": None,
            "audit_codes": [],
            "provider_failures": [],
        }
