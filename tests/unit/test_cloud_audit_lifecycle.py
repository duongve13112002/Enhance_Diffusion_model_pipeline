"""Lifecycle and failure paths of a cloud audit (decision 555; R-261, R-236).

Pre-mortem classes L-1, L-2, L-3, L-6, L-8, U-3, F-1 and F-7: a cancel or a close between or during
the calls leaves no receipt and no refunded row, a charged reply that failed validation is no
receipt call, two jobs on one ledger never overspend its limit, an awkward reply is a refusal and
never a crash, and the capture can never change the outcome. Labelled doubles only.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from image_correction.audit_reply_failure import AuditReplyCapture
from image_correction.audit_service import AuditExecutionError, AuditInvocation
from image_correction.paths import ProjectPaths
from tests.support.audit_kinds import COMMITTED_AUDIT_NA_KINDS
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.audit_provider_rig import (
    PROVIDERS,
    CloudAudit,
    audit_ledger_row_count,
    cloud_audit,
    cloud_invocation,
)
from tests.unit.test_cloud_audit_service import (
    ALL_MET,
    CAPTURE_DIRECTORY,
    EDIT_REPLY,
    ONE_WRONG,
    observations,
)
from tests.unit.test_observation_audit import ledger as trusted_ledger

pytestmark = pytest.mark.usefixtures("no_network")


def before_call(audit: CloudAudit, number: int, action: Callable[[], None]) -> list[int]:
    """Run ``action`` just before the audit's ``number``-th provider call (1-based)."""

    seen: list[int] = []
    original = audit.service._client_context

    @contextmanager
    def wrapped() -> Iterator[Any]:
        with original() as client:
            real = client.request_validated

            def counted(**kwargs: Any) -> Any:
                seen.append(len(seen) + 1)
                if len(seen) == number:
                    action()
                return real(**kwargs)

            client.request_validated = counted
            yield client

    audit.service._client_context = wrapped
    return seen


def violated(provider: str, root: Path, **kwargs: Any) -> tuple[CloudAudit, AuditInvocation]:
    invoked = replace(
        cloud_invocation(root), trusted_requirement_ledger=trusted_ledger(tagged=True)
    )
    replies = [json.dumps(observations(*ONE_WRONG)), json.dumps(EDIT_REPLY)]
    return cloud_audit(provider, root, replies, "observation_first_v1", invoked, **kwargs), invoked


@pytest.mark.parametrize("provider", PROVIDERS)
def test_a_cancel_between_the_calls_leaves_no_receipt_and_a_charged_row(
    provider: str, tmp_path: Path
) -> None:
    audit, invoked = violated(provider, tmp_path)
    request_id = invoked.request.request_id
    before_call(audit, 2, lambda: audit.service.cancel(request_id))

    with pytest.raises(AuditExecutionError) as stopped:
        audit.service.audit(invoked)

    assert stopped.value.code == "audit_cancelled"
    # Call 1 was spent and stays spent; call 2 never reached the provider.
    assert audit_ledger_row_count(audit) == 1 and len(audit.sdk_calls()) == 1
    assert [state for _, state in audit.ledger_rows()] == ["succeeded"]
    assert not hasattr(stopped.value, "receipt")


@pytest.mark.parametrize("provider", PROVIDERS)
def test_a_cancel_before_the_first_call_spends_nothing(provider: str, tmp_path: Path) -> None:
    audit, invoked = violated(provider, tmp_path)
    before_call(audit, 1, lambda: audit.service.cancel(invoked.request.request_id))

    with pytest.raises(AuditExecutionError) as stopped:
        audit.service.audit(invoked)

    assert stopped.value.code == "audit_cancelled"
    assert audit.ledger_rows() == [] and not audit.sdk_calls()


def test_a_cancel_during_a_claude_call_keeps_the_row_and_gives_no_receipt(tmp_path: Path) -> None:
    audit, invoked = violated("claude", tmp_path)
    original = audit.fake.create

    async def cancelling(**kwargs: Any) -> Any:
        audit.service.cancel(invoked.request.request_id)
        return await original(**kwargs)

    audit.fake.create = cancelling

    with pytest.raises(AuditExecutionError) as stopped:
        audit.service.audit(invoked)

    assert stopped.value.code == "audit_cancelled"
    # The reservation was made before dispatch and a cancelled call is never refunded.
    assert audit_ledger_row_count(audit) == 1
    assert [state for _, state in audit.ledger_rows()] != []


@pytest.mark.parametrize("provider", PROVIDERS)
def test_closing_the_client_midway_gives_no_receipt(provider: str, tmp_path: Path) -> None:
    audit, invoked = violated(provider, tmp_path)
    holder: list[Any] = []
    original = audit.service._client_context

    @contextmanager
    def keep() -> Iterator[Any]:
        with original() as client:
            holder.append(client)
            yield client

    audit.service._client_context = keep
    before_call(audit, 2, lambda: holder[0].close())

    with pytest.raises(AuditExecutionError) as stopped:
        audit.service.audit(invoked)

    assert stopped.value.code == "audit_cancelled"
    assert audit_ledger_row_count(audit) == 1


@pytest.mark.parametrize("provider", PROVIDERS)
def test_a_cancelled_request_leaves_the_service_ready_for_the_next_one(
    provider: str, tmp_path: Path
) -> None:
    audit, invoked = violated(provider, tmp_path)
    before_call(audit, 1, lambda: audit.service.cancel(invoked.request.request_id))
    with pytest.raises(AuditExecutionError):
        audit.service.audit(invoked)

    # Nothing of the first request stays active: another request id runs to a normal refusal.
    assert audit.service._active_clients == {}


@pytest.mark.parametrize("provider", PROVIDERS)
def test_a_charged_reply_that_fails_validation_is_no_receipt_call(
    provider: str, tmp_path: Path
) -> None:
    invalid = observations(*ALL_MET)
    invalid["r0"]["answer"] = "maybe - not sure"
    invoked = cloud_invocation(tmp_path)
    audit = cloud_audit(provider, tmp_path, [json.dumps(invalid)], "observation_first_v1", invoked)

    with pytest.raises(AuditExecutionError) as refused:
        audit.service.audit(invoked)

    assert refused.value.code == "response_validation_failed"
    # A row exists for the spend; nothing in the failure carries a receipt or a validated plan.
    assert audit_ledger_row_count(audit) == 1
    assert not hasattr(refused.value, "receipt") and not hasattr(refused.value, "plan")


@pytest.mark.parametrize("provider", PROVIDERS)
def test_an_audit_failure_never_falls_back_to_another_provider(
    provider: str, tmp_path: Path
) -> None:
    invoked = cloud_invocation(tmp_path)
    audit = cloud_audit(provider, tmp_path, ["{"], "observation_first_v1", invoked)

    with pytest.raises(AuditExecutionError) as refused:
        audit.service.audit(invoked)

    assert refused.value.code == "response_validation_failed"
    # One provider call and no repair, retry or second route.
    assert len(audit.sdk_calls()) == 1 and audit_ledger_row_count(audit) == 1


@pytest.mark.parametrize("provider", PROVIDERS)
@pytest.mark.parametrize(
    "reply",
    ["\ud800", '{"r0": "\\ud800"}', '{"\\udfff": 1}', "\x00", "[" * 4000, '{"a": NaN}'],
    ids=["lone-surrogate", "escaped-surrogate", "surrogate-key", "nul", "deep", "nan"],
)
def test_an_awkward_reply_is_a_refusal_and_never_a_crash(
    provider: str, reply: str, tmp_path: Path
) -> None:
    capture = AuditReplyCapture(ProjectPaths(tmp_path), CAPTURE_DIRECTORY, 262_144)
    invoked = cloud_invocation(tmp_path)
    audit = cloud_audit(
        provider, tmp_path, [reply], "observation_first_v1", invoked, capture=capture
    )

    with pytest.raises(AuditExecutionError) as refused:
        audit.service.audit(invoked)

    # Whatever the reply holds, the audit ends in one closed refusal and never an exception.
    assert refused.value.code in {
        "response_validation_failed",
        "audit_reply_unstorable",
        "audit_reply_text_block_invalid",
        "audit_provider_failure",
    }
    for path in (tmp_path / CAPTURE_DIRECTORY).glob("*.json"):
        path.read_text(encoding="ascii")  # every record is ASCII whatever the reply held


@pytest.mark.parametrize("provider", PROVIDERS)
def test_a_capture_that_cannot_write_leaves_the_outcome_unchanged(
    provider: str, tmp_path: Path
) -> None:
    invoked = cloud_invocation(tmp_path)
    plain = cloud_audit(provider, tmp_path, ["{"], "observation_first_v1", invoked)
    with pytest.raises(AuditExecutionError) as without:
        plain.service.audit(invoked)

    second = tmp_path / "second"
    second.mkdir()
    again = cloud_invocation(second)
    capture = AuditReplyCapture(ProjectPaths(second), CAPTURE_DIRECTORY, 262_144)
    # The directory cannot be made: a regular file sits where the capture directory should be.
    blocker = second / CAPTURE_DIRECTORY
    blocker.parent.mkdir(parents=True, exist_ok=True)
    blocker.write_text("a file where the directory should be", encoding="utf-8")
    capturing = cloud_audit(provider, second, ["{"], "observation_first_v1", again, capture=capture)
    with pytest.raises(AuditExecutionError) as with_capture:
        capturing.service.audit(again)

    assert with_capture.value.code == without.value.code
    assert with_capture.value.detail == without.value.detail


def test_a_local_refusal_keeps_its_legacy_code_and_gains_the_specific_one(
    tmp_path: Path,
) -> None:
    """F-8: the code consumers compare is unchanged; the diagnosis is a separate closed field."""

    from tests.unit.test_observation_audit import ScriptedTransport, _service

    invalid = observations(*ALL_MET)
    invalid["r0"]["answer"] = "maybe - not sure"
    invoked = cloud_invocation(tmp_path)
    transport = ScriptedTransport([json.dumps(invalid)])

    with pytest.raises(AuditExecutionError) as refused:
        _service(tmp_path, transport, "observation_first_v1").audit(invoked)

    assert refused.value.code == "response_validation_failed"
    assert refused.value.detail is not None and refused.value.detail.startswith("contract:")
    assert len(refused.value.artifacts) == 1


def test_the_audit_role_needs_its_own_switch_and_is_never_an_escalation(tmp_path: Path) -> None:
    """F-9: removing the old blanket refusal opens the audit role only where its flag is on."""

    from image_correction.claude_settings import ClaudeSettings
    from tests.unit.claude_fixtures import profile, settings

    raw = profile()
    raw["roles"]["audit"]["enabled"] = False
    invoked = cloud_invocation(tmp_path)
    audit = cloud_audit(
        "claude",
        tmp_path,
        [json.dumps(observations(*ALL_MET))],
        "observation_first_v1",
        invoked,
        configured=ClaudeSettings.model_validate(raw),
    )

    with pytest.raises(AuditExecutionError):
        audit.service.audit(invoked)

    assert not audit.sdk_calls() and audit.ledger_rows() == []
    assert settings().escalation.allows("audit") is False


def _second_job(first: CloudAudit, configured: Any, root: Path) -> Any:
    """A second audit service over the first one's stage client, so both draw one ledger."""

    from image_correction.audit_provider_clients import claude_audit_client_context
    from image_correction.audit_service import QwenAuditService
    from image_correction.vlm_prompts import VlmPromptRenderer
    from tests.unit.claude_fixtures import ROOT

    project_paths = ProjectPaths(root)
    stage = first.extra["stage"]
    return QwenAuditService(
        paths=project_paths,
        renderer=VlmPromptRenderer(ROOT),
        client_context=lambda: claude_audit_client_context(project_paths, stage),
        protocol="observation_first_v1",
        provider_id="claude",
        configured_model_id=configured.model_id,
        not_applicable_kinds=COMMITTED_AUDIT_NA_KINDS,
    )


def _limited(limit: int) -> Any:
    from image_correction.claude_settings import ClaudeSettings
    from tests.unit.claude_fixtures import profile

    raw = profile()
    raw["ledger"]["role_limits"]["audit"] = limit
    return ClaudeSettings.model_validate(raw)


def test_a_second_job_stops_at_the_shared_limit_and_the_first_receipt_still_verifies(
    tmp_path: Path,
) -> None:
    """Limit 3, two violated jobs: job 1 holds its 2 calls, job 2 is stopped after its first."""

    from image_correction.audit_receipt import ConfiguredAuditIdentity, verify_audit_receipt
    from image_correction.audit_service import execution_audit_receipt

    configured = _limited(3)
    replies = [
        json.dumps(observations(*ONE_WRONG)),
        json.dumps(EDIT_REPLY),
        json.dumps(observations(*ONE_WRONG)),
    ]
    invoked_a = replace(
        cloud_invocation(tmp_path, name="job-a"),
        trusted_requirement_ledger=trusted_ledger(tagged=True),
    )
    first = cloud_audit(
        "claude", tmp_path, replies, "observation_first_v1", invoked_a, configured=configured
    )
    invoked_b = replace(
        cloud_invocation(tmp_path, name="job-b"),
        trusted_requirement_ledger=trusted_ledger(tagged=True),
    )
    second = _second_job(first, configured, tmp_path)

    execution = first.service.audit(invoked_a)
    with pytest.raises(AuditExecutionError) as stopped:
        second.audit(invoked_b)

    assert stopped.value.code == "audit_budget_exhausted"
    assert audit_ledger_row_count(first) == 3 and len(first.sdk_calls()) == 3
    receipt = execution_audit_receipt(execution)
    assert receipt is not None and len(receipt.calls) == 2  # type: ignore[union-attr]
    verify_audit_receipt(
        ProjectPaths(tmp_path),
        receipt,  # type: ignore[arg-type]
        invoked_a.request.output_dir,
        expected=ConfiguredAuditIdentity("claude", "claude_live", configured.model_id, 1_048_576),
    )


def test_three_jobs_racing_for_two_slots_pay_for_exactly_two_calls(tmp_path: Path) -> None:
    configured = _limited(2)
    # One call per satisfied job; the limit holds two calls, so the third job is the loser.
    invoked = [cloud_invocation(tmp_path, name=f"job-{n}") for n in range(3)]
    first = cloud_audit(
        "claude",
        tmp_path,
        [json.dumps(observations(*ALL_MET))],
        "observation_first_v1",
        invoked[0],
        configured=configured,
    )
    services = [first.service] + [_second_job(first, configured, tmp_path) for _ in range(2)]
    barrier = threading.Barrier(3)
    outcomes: list[str] = []
    guard = threading.Lock()

    def work(service: Any, invocation: AuditInvocation) -> None:
        barrier.wait()
        try:
            service.audit(invocation)
            result = "receipt"
        except AuditExecutionError as error:
            result = error.code
        with guard:
            outcomes.append(result)

    threads = [
        threading.Thread(target=work, args=pair) for pair in zip(services, invoked, strict=True)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=120)

    assert sorted(outcomes) == ["audit_budget_exhausted", "receipt", "receipt"]
    assert audit_ledger_row_count(first) == 2 and len(first.sdk_calls()) == 2
