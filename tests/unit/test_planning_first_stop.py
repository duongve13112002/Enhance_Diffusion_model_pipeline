"""Decision 1048 T1 (trace option 2): every stopped edit outcome records its first stop.

The gate stamps ``first_stop`` (closed reason codes plus a structural planner-versus-audit stage)
on each stopped outcome; an outcome that did not stop is left without it, so its stored planning
evidence bytes are unchanged. The record changes no outcome.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from image_correction.correction_gate import (
    PreEditorOutcome,
    PreEditorStatus,
    RequirementAuditCoordinator,
)
from image_correction.planning_dispatch import STAGE_AUDIT, STAGE_PLANNER, PlanningFirstStop
from tests.config_factories import make_requirement_planner_service
from tests.unit.test_correction_gate import (
    IncompletePlanner,
    MissingReconciliationAuditor,
    ScriptedAuditor,
    UnusedQwenProvider,
    _coordinator,
    _gate_invocation,
)


def _stored(outcome: PreEditorOutcome) -> dict[str, object]:
    """The planning evidence the runtime persists (``outcome.model_dump_json``)."""

    stored = json.loads(outcome.model_dump_json())
    assert isinstance(stored, dict)
    return stored


@pytest.mark.asyncio
async def test_a_planner_stop_records_the_planner_stage(tmp_path: Path) -> None:
    auditor = ScriptedAuditor(mode="edit")
    coordinator = RequirementAuditCoordinator(
        planner=make_requirement_planner_service(
            IncompletePlanner,
            qwen=UnusedQwenProvider(),
            include_source_image=False,
            primary_repair_attempts=0,
            max_attempts=4,
        ),
        auditor=auditor,
    )
    outcome = await coordinator.run(_gate_invocation(tmp_path))
    assert outcome.reason_codes == ("planner_incomplete",)
    assert outcome.first_stop == PlanningFirstStop(
        stage=STAGE_PLANNER, reasons=("planner_incomplete",)
    )
    assert auditor.calls == 0
    assert _stored(outcome)["first_stop"] == {
        "stage": "planner_stage",
        "reasons": ["planner_incomplete"],
    }


@pytest.mark.asyncio
async def test_a_spent_transfer_window_records_the_planner_stage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from image_correction.claude_call_ledger import StoreTransferWindowError

    def spent_window_double() -> None:
        raise StoreTransferWindowError("store_transfer_window_spent")

    coordinator = _coordinator(ScriptedAuditor(mode="no_op"))
    monkeypatch.setattr(coordinator, "_transfer_window_check", spent_window_double)
    outcome = await coordinator.run(_gate_invocation(tmp_path))
    assert outcome.first_stop == PlanningFirstStop(
        stage=STAGE_PLANNER, reasons=("store_transfer_window_spent",)
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("auditor", "reasons"),
    [
        (
            ScriptedAuditor(mode="fail"),
            ("audit_execution_failed", "audit_error:response_validation_failed"),
        ),
        (MissingReconciliationAuditor(mode="edit"), ("reconciliation_missing",)),
    ],
    ids=["audit-failed", "reconciliation-missing"],
)
async def test_an_audit_stop_records_the_audit_stage(
    tmp_path: Path, auditor: ScriptedAuditor, reasons: tuple[str, ...]
) -> None:
    outcome = await _coordinator(auditor).run(_gate_invocation(tmp_path))
    assert outcome.status is PreEditorStatus.NEEDS_REVIEW
    assert outcome.reason_codes == reasons
    assert outcome.first_stop == PlanningFirstStop(stage=STAGE_AUDIT, reasons=reasons)
    assert auditor.calls == 1


@pytest.mark.asyncio
async def test_a_stop_after_reconciliation_records_the_audit_stage(tmp_path: Path) -> None:
    coordinator = _coordinator(ScriptedAuditor(mode="edit"))
    coordinator._pre_review_check = lambda _plan, _invocation: False
    outcome = await coordinator.run(_gate_invocation(tmp_path))
    assert outcome.reason_codes == ("prompt_budget_unsupported",)
    assert outcome.first_stop == PlanningFirstStop(
        stage=STAGE_AUDIT, reasons=("prompt_budget_unsupported",)
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["no_op", "edit"])
async def test_an_outcome_that_did_not_stop_has_no_record_and_unchanged_bytes(
    tmp_path: Path, mode: str
) -> None:
    outcome = await _coordinator(ScriptedAuditor(mode=mode)).run(_gate_invocation(tmp_path))
    assert outcome.status is not PreEditorStatus.NEEDS_REVIEW
    assert outcome.first_stop is None
    # Omitted while absent: the persisted bytes carry no key at all.
    assert "first_stop" not in _stored(outcome)
    assert b"first_stop" not in outcome.model_dump_json().encode("utf-8")


@pytest.mark.asyncio
async def test_the_record_round_trips_and_must_match_the_stopped_outcome(tmp_path: Path) -> None:
    outcome = await _coordinator(ScriptedAuditor(mode="fail")).run(_gate_invocation(tmp_path))
    assert outcome.first_stop is not None
    # Read back the way the stored readers do (the ledger is validated on its own).
    payload = {**_stored(outcome), "ledger": outcome.ledger}
    reloaded = PreEditorOutcome.model_validate(payload)
    assert reloaded.first_stop == outcome.first_stop
    assert reloaded.model_dump_json() == outcome.model_dump_json()
    # A record that names other codes than its outcome's is refused when the evidence is read
    # back, whatever the outcome's status (which statuses a reader accepts is that reader's check).
    forged = {**payload, "first_stop": {"stage": "audit_stage", "reasons": ["planner_incomplete"]}}
    with pytest.raises(ValidationError, match="first stop"):
        PreEditorOutcome.model_validate(forged)
    no_op = await _coordinator(ScriptedAuditor(mode="no_op")).run(_gate_invocation(tmp_path))
    forged_no_op = {
        **_stored(no_op),
        "ledger": no_op.ledger,
        "first_stop": {"stage": "audit_stage", "reasons": list(outcome.reason_codes)},
    }
    with pytest.raises(ValidationError, match="first stop"):
        PreEditorOutcome.model_validate(forged_no_op)
