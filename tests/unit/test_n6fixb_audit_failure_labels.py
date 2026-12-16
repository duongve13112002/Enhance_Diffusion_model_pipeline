"""n6fixb cause D: slot and ledger refusals name themselves; G39 reports a provider failure."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction import best_effort_edit as effort
from image_correction.audit_provider_clients import ClaudeAuditClient
from image_correction.audit_service import AuditExecutionError
from image_correction.claude_call_ledger import (
    ClaudeArmWindowExhaustedError,
    ClaudeBudgetExhaustedError,
    ClaudeCeilingRaisePendingError,
    ClaudeLedgerError,
    ClaudeNamedEditSlotReservedError,
)
from image_correction.claude_capabilities import ClaudePreDispatchError, ClaudeSetupError
from image_correction.deliverable_label import REASON_EDITOR_MASK_REQUIRED
from image_correction.paths import ProjectPaths
from image_correction.planner_attribution import (
    EditProviderFailure,
    collect_edit_provider_failures,
    record_claude_refusal,
)
from image_correction.qwen_client import QwenClientError
from tests.unit.test_correction_gate import ScriptedAuditor


class _RaisingStage:
    """Labelled double of the Claude stage client: the call ends in the given error."""

    def __init__(self, error: BaseException) -> None:
        self.settings = SimpleNamespace(model_id="model-a", request_timeout_seconds=5.0)
        self._error = error

    async def complete(self, request: Any, checked: Any, *, deadline: float | None) -> Any:
        raise self._error


def _code_of(tmp_path: Path, error: BaseException, role: str = "audit") -> str:
    client = ClaudeAuditClient(
        ProjectPaths(tmp_path),
        _RaisingStage(error),  # type: ignore[arg-type]
        role,
    )
    prompt = SimpleNamespace(system_text="system", user_text="user", templates=())
    with pytest.raises(QwenClientError) as refused:
        asyncio.run(
            client._call(
                kind="observations",
                call_id="audit-test-1",
                prompt_revision="rev_1",
                prompt=prompt,  # type: ignore[arg-type]
                schema={"type": "object"},
                images=(),
                checked=dict,
                job_id="job-a",
                original_prompt_sha256=None,
                allow_cloud=True,
                timeout_seconds=None,
            )
        )
    return refused.value.code


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (ClaudeNamedEditSlotReservedError(), "audit_slot_refused"),
        (
            ClaudePreDispatchError("request_admission", "named_edit_slot_refused"),
            "audit_slot_refused",
        ),
        (
            ClaudePreDispatchError("ledger_reservation", "named_edit_slot_already_reserved"),
            "audit_slot_refused",
        ),
        (ClaudeLedgerError(), "audit_ledger_refused"),
        (ClaudeCeilingRaisePendingError(), "audit_ledger_refused"),
        (
            ClaudePreDispatchError("ledger_reservation", "claude_ledger_refused"),
            "audit_ledger_refused",
        ),
        (
            ClaudePreDispatchError("ledger_dispatch", "claude_ledger_refused"),
            "audit_ledger_refused",
        ),
        (ClaudeBudgetExhaustedError(), "audit_budget_exhausted"),
        (ClaudeArmWindowExhaustedError(), "audit_budget_exhausted"),
        (
            ClaudePreDispatchError("request_admission", "named_edit_call_refused"),
            "audit_setup_refused",
        ),
        (ClaudeSetupError("setup"), "audit_setup_refused"),
        (RuntimeError("transport"), "audit_provider_failure"),
        (OSError("disk"), "audit_provider_failure"),
    ],
)
def test_every_audit_client_refusal_has_its_own_closed_code(
    tmp_path: Path, error: BaseException, code: str
) -> None:
    assert _code_of(tmp_path, error) == code
    assert _code_of(tmp_path, error, "reader") == code


def test_the_closed_codes_are_the_ones_the_audit_client_raises() -> None:
    source = Path(ClaudeAuditClient.__module__.replace(".", "/")).name
    text = (
        Path(__file__).resolve().parents[2] / "src/image_correction" / f"{source}.py"
    ).read_text(encoding="utf-8")
    for code in effort.PROVIDER_FAILURE_AUDIT_CODES:
        assert f'"{code}"' in text, code


def test_an_audit_slot_refusal_is_recorded_beside_the_other_roles() -> None:
    reserved = ClaudeNamedEditSlotReservedError()
    with collect_edit_provider_failures() as failures:
        record_claude_refusal("audit", "ledger_reservation", reserved.code, reserved)
        record_claude_refusal("planner", "ledger_reservation", reserved.code, reserved)
    assert len(failures) == 1
    failure = failures[0]
    assert isinstance(failure, EditProviderFailure)
    assert (failure.role, failure.phase, failure.reason, failure.request_sent) == (
        "audit",
        "ledger_reservation",
        "named_edit_slot_already_reserved",
        False,
    )
    assert failure.exception_class == "ClaudeNamedEditSlotReservedError"


def test_the_provider_failure_detail_is_structural_and_closed() -> None:
    trigger = "audit_execution_failed"
    for code in sorted(effort.PROVIDER_FAILURE_AUDIT_CODES):
        detail = f"audit_error:{code}"
        assert effort.provider_failure_detail((trigger, detail)) == detail
    assert effort.provider_failure_detail(("planner_incomplete", "merged_vlm_unavailable:x")) == (
        "merged_vlm_unavailable:x"
    )
    for neutral in (
        (trigger,),
        (trigger, "audit_error:response_validation_failed"),
        (trigger, "audit_error:audit_reply_truncated"),
        (trigger, "audit_error_class:runtime_error"),
        (trigger, "audit_error:AUDIT_SLOT_REFUSED"),
        (trigger, "audit_reply:schema.missing"),
    ):
        assert effort.provider_failure_detail(neutral) is None


@given(code=st.text(alphabet="abcdefghijklmnopqrstuvwxyz_", min_size=1, max_size=40))
def test_property_only_the_closed_audit_codes_are_provider_failures(code: str) -> None:
    detail = f"audit_error:{code}"
    found = effort.provider_failure_detail(("audit_execution_failed", detail))
    assert (found == detail) == (code in effort.PROVIDER_FAILURE_AUDIT_CODES)


class _RefusingAuditor(ScriptedAuditor):
    """Labelled double: the audit call ends in the given closed audit code."""

    def __init__(self, code: str) -> None:
        super().__init__()
        self.code = code

    def audit(self, invocation: Any) -> Any:
        self.calls += 1
        raise AuditExecutionError(self.code)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("code", "label_reason"),
    [
        ("audit_slot_refused", "audit_execution_failed"),
        ("audit_ledger_refused", "audit_execution_failed"),
        ("audit_provider_failure", "audit_execution_failed"),
        ("response_validation_failed", REASON_EDITOR_MASK_REQUIRED),
    ],
)
async def test_g39_reports_the_provider_failure_not_a_mask_requirement(
    project_tmp: Path, code: str, label_reason: str
) -> None:
    # The flow helpers import their siblings by bare name, so they are loaded the same way.
    from test_automatic_mode import disposition  # type: ignore[import-not-found]
    from test_best_effort_flow import (  # type: ignore[import-not-found]
        SOURCE,
        delivered,
        effort_runtime,
        run_dispatched,
    )

    runtime, planned = effort_runtime(project_tmp, auditor=_RefusingAuditor(code), mask_free=False)
    job_id = f"d-{code}".replace("_", "-")
    await run_dispatched(runtime, project_tmp, job_id)
    record = disposition(runtime.store, job_id)
    label_record, data = delivered(runtime.store, job_id)
    assert record["gate_id"] == "G39" and data == SOURCE and planned.calls == 0
    assert label_record.label.reason_codes == (label_reason,)
    if label_reason == REASON_EDITOR_MASK_REQUIRED:
        assert record["reason_codes"] == [REASON_EDITOR_MASK_REQUIRED, "audit_execution_failed"]
    else:
        assert record["reason_codes"] == ["audit_execution_failed", f"audit_error:{code}"]
        assert REASON_EDITOR_MASK_REQUIRED not in str(record) + str(label_record.label)
    await runtime.close()
