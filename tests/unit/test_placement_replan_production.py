"""R3-ADD-OPTIONS option 1 (decision 287a): the production re-planner and its VLM call.

Requirements: R-193, R-218, R-075, R-050. Pre-mortem rows 5.1 (deadline before the VLM),
5.4 (repair budget), 6.1 (resume reuses stored evidence). The auditor is a labelled
double of ``QwenAuditService.replan_placement`` except in the argument-refusal tests,
which run the real method; the store, registry and acceptor are real.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from image_correction import correction_production as production
from image_correction.audit_service import AuditExecutionError, QwenAuditService
from image_correction.automatic_placement import (
    PLACEMENT_REPLAN_UNAVAILABLE,
    PLACEMENT_ROUTE_BINDING_MISMATCH,
    REASON_DEADLINE_EXCEEDED,
    planning_inputs,
    planning_readings,
)
from image_correction.automatic_review import AutomaticRefusal
from image_correction.correction_jobs import CorrectionArtifactKind
from tests.unit.test_automatic_add_record import CONFIG_SHA, AutomaticJob
from tests.unit.test_placement_replan import (
    FALLBACK,
    FALLBACK_CAPABILITY,
    PRIMARY,
    ROUTE_1,
    accept_route,
    replan_job,
    rest_at_route,
)

CAPABILITIES = {PRIMARY: "primary-capability", FALLBACK: FALLBACK_CAPABILITY}


def scripted(outcome: Any) -> QwenAuditService:
    """Labelled double: an exact ``QwenAuditService`` (the production type check) whose
    re-plan call is scripted on a bare instance; the real lifecycle is never started."""

    auditor = object.__new__(QwenAuditService)
    calls: list[dict[str, Any]] = []

    def replan_placement(_invocation: Any, **kwargs: Any) -> Any:
        calls.append(kwargs)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome

    auditor.replan_placement = replan_placement  # type: ignore[method-assign]
    auditor.calls = calls  # type: ignore[attr-defined]
    return auditor


def runtime_for(value: AutomaticJob) -> Any:
    return SimpleNamespace(
        store=value.store,
        change_kind_ceiling=value.resolved.settings.policy.change_kind_ceiling,
        load_request_assets=lambda *_a, **_k: SimpleNamespace(
            request=value.fx.proposal.parent_request
        ),
    )


def replan(value: AutomaticJob, auditor: Any, job: Any | None = None) -> Any:
    return production._replan_automatic_placement(
        value.resolved,
        runtime_for(value),
        value.registry,
        SimpleNamespace(auditor=auditor),
        CONFIG_SHA,
        CAPABILITIES,
        value.job if job is None else job,
    )


def at_route_one(tmp_path: Path) -> AutomaticJob:
    value = replan_job(tmp_path)
    rest_at_route(value, 1)
    return value


@pytest.mark.parametrize("index", [0, 2, True, -1])
def test_a_cursor_outside_the_fallback_routes_is_refused(tmp_path: Path, index: Any) -> None:
    value = at_route_one(tmp_path)
    job = SimpleNamespace(job_id=value.job.job_id, candidate_index=index)
    with pytest.raises(AutomaticRefusal) as raised:
        replan(value, scripted(None), job)
    assert (raised.value.gate_id, raised.value.reason_code) == (
        "G25",
        PLACEMENT_ROUTE_BINDING_MISMATCH,
    )


@pytest.mark.parametrize("auditor", [None, object()])
def test_a_missing_qwen_auditor_is_a_named_refusal(tmp_path: Path, auditor: Any) -> None:
    value = at_route_one(tmp_path)
    with pytest.raises(AutomaticRefusal) as raised:
        replan(value, auditor)
    assert (raised.value.gate_id, raised.value.reason_code) == ("G25", PLACEMENT_REPLAN_UNAVAILABLE)


def test_no_vlm_call_is_admitted_past_the_job_deadline(tmp_path: Path) -> None:
    # Pre-mortem 5.1.
    value = at_route_one(tmp_path)
    auditor = scripted(None)
    expired = SimpleNamespace(
        job_id=value.job.job_id,
        candidate_index=1,
        deadline_at=datetime.now(UTC) - timedelta(seconds=1),
        updated_at=value.job.updated_at,
    )
    with pytest.raises(AutomaticRefusal) as raised:
        replan(value, auditor, expired)
    assert (raised.value.gate_id, raised.value.reason_code) == ("G37", REASON_DEADLINE_EXCEEDED)
    assert auditor.calls == []  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    ("code", "gate", "reason"),
    [
        ("placement-replan-deadline-exceeded", "G37", REASON_DEADLINE_EXCEEDED),
        ("placement-replan-unsupported", "G25", PLACEMENT_REPLAN_UNAVAILABLE),
        ("qwen-transport-failed", "G25", PLACEMENT_REPLAN_UNAVAILABLE),
    ],
)
def test_an_audit_failure_maps_to_a_named_gate(
    tmp_path: Path, code: str, gate: str, reason: str
) -> None:
    value = at_route_one(tmp_path)
    with pytest.raises(AutomaticRefusal) as raised:
        replan(value, scripted(AuditExecutionError(code)))
    assert (raised.value.gate_id, raised.value.reason_code) == (gate, reason)
    assert CorrectionArtifactKind.REPLAN_PLANNING_EVIDENCE not in {
        item.kind for item in value.store.artifacts_for_job(value.job.job_id)
    }


def test_a_replan_without_a_proposal_is_a_g02_refusal(tmp_path: Path) -> None:
    value = at_route_one(tmp_path)
    execution = SimpleNamespace(
        placement_proposal=None, qwen_live_receipt=None, audit_receipt=None, review_reason_codes=()
    )
    with pytest.raises(AutomaticRefusal) as raised:
        replan(value, scripted(execution))
    assert raised.value.gate_id == "G02"


def test_the_call_gets_the_remaining_budget_and_route_zero_readings(tmp_path: Path) -> None:
    # Pre-mortem 5.4: repairs already spent by earlier plans shrink the extra-call budget.
    value = at_route_one(tmp_path)
    auditor = scripted(AuditExecutionError("placement-replan-unsupported"))
    with pytest.raises(AutomaticRefusal):
        replan(value, auditor)
    (call,) = auditor.calls  # type: ignore[attr-defined]
    stored = value.fx.stopped_evidence_bytes
    ledger, evidence, _ = planning_inputs(stored)
    verdicts, proposals = planning_readings(ledger, evidence)
    request = value.fx.proposal.parent_request
    spent = production._repairs_spent([stored])
    assert call["route_index"] == 1
    assert call["verdicts"] == verdicts and call["proposals"] == proposals
    assert call["extra_call_budget"] == max(0, request.policy.max_extra_vlm_calls - spent)
    correction = value.resolved.settings.correction
    assert correction is not None
    assert 0 < call["budget_seconds"] <= correction.service.planning_timeout_seconds


def test_a_resumed_replan_reuses_stored_evidence_without_a_call(tmp_path: Path) -> None:
    # Pre-mortem 6.1: a crash after storing route 1's evidence never spends a second call.
    value = at_route_one(tmp_path)
    first = accept_route(value, ROUTE_1)
    auditor = scripted(AssertionError("no VLM call on resume"))
    again = replan(value, auditor)
    assert again == first
    assert auditor.calls == []  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    ("payloads", "spent"),
    [
        ([{"placement_response_paths": []}], 0),
        ([{"placement_response_paths": ["vlm/a/schema_repair-01.json", "vlm/a/place-01.json"]}], 1),
        (
            [
                {"placement_response_paths": ["vlm/schema_repair-01.json"]},
                {"placement_response_paths": ["vlm/replan-01/schema_repair-02.json"]},
            ],
            2,
        ),
        # Only the file name decides; a directory named like a repair is not one.
        ([{"placement_response_paths": ["vlm/schema_repair-x/place-01.json"]}], 0),
    ],
)
def test_spent_repairs_are_counted_across_every_stored_plan(
    payloads: list[dict[str, Any]], spent: int
) -> None:
    assert production._repairs_spent([json.dumps(item).encode() for item in payloads]) == spent


@pytest.mark.parametrize(
    "payload",
    [b"[]", b"{}", b'{"placement_response_paths": "x"}', b'{"placement_response_paths": [1]}'],
)
def test_malformed_stored_response_paths_are_refused(payload: bytes) -> None:
    with pytest.raises(ValueError):
        production._repairs_spent([payload])


_PLACEMENT = object()


def real_auditor(protocol: str = "observation_first_v1", placement: Any = _PLACEMENT) -> Any:
    auditor = object.__new__(QwenAuditService)
    auditor._protocol = protocol  # type: ignore[attr-defined]
    auditor._placement = placement  # type: ignore[attr-defined]
    auditor._provider_id = "local"  # type: ignore[attr-defined]
    return auditor


@pytest.mark.parametrize(
    ("auditor", "changes"),
    [
        (real_auditor(protocol="legacy"), {}),
        (real_auditor(placement=None), {}),
        (real_auditor(), {"route_index": 0}),
        (real_auditor(), {"route_index": True}),
        (real_auditor(), {"budget_seconds": 0.0}),
        (real_auditor(), {"budget_seconds": float("nan")}),
        (real_auditor(), {"budget_seconds": float("inf")}),
        (real_auditor(), {"extra_call_budget": -1}),
        (real_auditor(), {"extra_call_budget": 1.0}),
        (real_auditor(), {"verdicts": ()}),
    ],
)
def test_the_audit_service_refuses_an_unsupported_replan_before_any_call(
    tmp_path: Path, auditor: Any, changes: dict[str, Any]
) -> None:
    value = replan_job(tmp_path)
    ledger, evidence, _ = planning_inputs(value.fx.stopped_evidence_bytes)
    verdicts, proposals = planning_readings(ledger, evidence)
    arguments: dict[str, Any] = {
        "verdicts": verdicts,
        "proposals": proposals,
        "route_index": 1,
        "budget_seconds": 30.0,
        "extra_call_budget": 1,
    }
    arguments.update(changes)
    invocation = SimpleNamespace(trusted_requirement_ledger=ledger)
    with pytest.raises(AuditExecutionError) as raised:
        auditor.replan_placement(invocation, **arguments)
    assert raised.value.code == "placement-replan-unsupported"
