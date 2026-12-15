"""The audit service with a Claude and a Gemini client (decision 555; R-261, R-236).

Labelled doubles only: a scripted SDK per provider, real ledger files below the test's project
directory and owned dummy keys. Each test runs once per provider, because the point is that every
audit feature is the same code for every provider and differs only in what the receipt binds.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from image_correction.audit_receipt import (
    AuditExecutionReceiptV2,
    ConfiguredAuditIdentity,
    verify_audit_receipt,
)
from image_correction.audit_reply_failure import AuditReplyCapture
from image_correction.audit_service import (
    AuditExecution,
    AuditExecutionError,
    AuditInvocation,
    execution_audit_receipt,
)
from image_correction.observation_audit import assemble_audit_plan, parse_observations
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
from tests.unit.claude_fixtures import image
from tests.unit.test_observation_audit import ledger as trusted_ledger
from tests.unit.test_observation_audit import observations

pytestmark = pytest.mark.usefixtures("no_network")

ALL_MET = (
    "yes - clearly shown",
    "yes - clearly shown",
    "yes - it is absent",
    "yes - clearly shown",
)
ONE_WRONG = (
    "yes - clearly shown",
    "yes - clearly shown",
    "yes - it is absent",
    "no - shown but different",
)
EDIT_REPLY = {
    "r3": {
        "requirement": "twilight",
        "instruction": "Change the lighting to twilight.",
        "action": "whole_image",
        "target": "scene",
    }
}
CAPTURE_DIRECTORY = "runs/audit-failure-capture"


def identity(audit: CloudAudit) -> ConfiguredAuditIdentity:
    return ConfiguredAuditIdentity(
        audit.provider_id, f"{audit.provider_id}_live", audit.model_id, 1_048_576
    )


def run(
    provider: str,
    root: Path,
    replies: list[object],
    protocol: str = "observation_first_v1",
    **kwargs: object,
) -> tuple[CloudAudit, AuditInvocation, AuditExecution]:
    invoked = replace(
        cloud_invocation(root), trusted_requirement_ledger=trusted_ledger(tagged=True)
    )
    audit = cloud_audit(
        provider, root, [json.dumps(item) for item in replies], protocol, invoked, **kwargs
    )
    return audit, invoked, audit.service.audit(invoked)


def v2(execution: AuditExecution) -> AuditExecutionReceiptV2:
    receipt = execution_audit_receipt(execution)
    assert isinstance(receipt, AuditExecutionReceiptV2) and execution.qwen_live_receipt is None
    return receipt


def verified(audit: CloudAudit, invoked: AuditInvocation, receipt: AuditExecutionReceiptV2):
    return verify_audit_receipt(
        ProjectPaths(audit.root), receipt, invoked.request.output_dir, expected=identity(audit)
    )


@pytest.mark.parametrize("provider", PROVIDERS)
def test_a_satisfied_audit_spends_one_call_and_binds_a_v2_receipt(
    provider: str, tmp_path: Path
) -> None:
    audit, invoked, execution = run(provider, tmp_path, [observations(*ALL_MET)])

    receipt = v2(execution)
    assert receipt.provider_id == provider and receipt.model_id == audit.model_id
    assert receipt.evidence_source == f"{provider}_live"
    assert [item.stage for item in receipt.calls] == ["observations"]
    assert audit_ledger_row_count(audit) == 1 and len(audit.sdk_calls()) == 1
    assert verified(audit, invoked, receipt).provider_id == provider


@pytest.mark.parametrize("provider", PROVIDERS)
def test_a_violated_audit_binds_both_calls_and_each_ledger_row(
    provider: str, tmp_path: Path
) -> None:
    audit, invoked, execution = run(provider, tmp_path, [observations(*ONE_WRONG), EDIT_REPLY])

    receipt = v2(execution)
    assert [item.stage for item in receipt.calls] == ["observations", "edit_proposals"]
    assert len({item.call_id_sha256 for item in receipt.calls}) == 2
    assert len({item.request_sha256 for item in receipt.calls}) == 2
    # Every receipt call is one counted ledger row and every row is a receipt call.
    assert audit_ledger_row_count(audit) == len(receipt.calls) == len(audit.sdk_calls())
    assert all(state == "succeeded" for _, state in audit.ledger_rows())
    assert [item.response_sha256 for item in receipt.calls] == [
        item.sha256 for item in execution.raw_response_artifacts
    ]
    assert verified(audit, invoked, receipt).stages == ("observations", "edit_proposals")


@pytest.mark.parametrize("provider", PROVIDERS)
@pytest.mark.parametrize("forgery", ["fewer_replies", "other_answerer"])
def test_the_receipt_writer_refuses_inputs_that_do_not_match_the_paid_calls(
    provider: str, forgery: str, tmp_path: Path
) -> None:
    # The writer's own closed refusal (mutants m8, m10): without it a short reply list would end in
    # a ``ValueError`` from ``zip`` and a foreign answerer in a pydantic error, not this code.
    invoked = replace(
        cloud_invocation(tmp_path), trusted_requirement_ledger=trusted_ledger(tagged=True)
    )
    audit = cloud_audit(
        provider,
        tmp_path,
        [json.dumps(observations(*ONE_WRONG)), json.dumps(EDIT_REPLY)],
        "observation_first_v1",
        invoked,
    )
    service: Any = audit.service
    seen: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
    original = service._cloud_receipt

    def spy(*args: Any, **kwargs: Any) -> Any:
        seen.append((args, kwargs))
        return original(*args, **kwargs)

    service._cloud_receipt = spy
    service.audit(invoked)
    ((args, kwargs),) = seen
    raw = kwargs["raw_responses"]
    assert len(raw) == 2
    forged = (
        raw[:1]
        if forgery == "fewer_replies"
        else (replace(raw[0], model_identity="another-model"), raw[1])
    )

    with pytest.raises(AuditExecutionError) as refused:
        original(*args, **{**kwargs, "raw_responses": forged})
    assert refused.value.code == "audit-response-artifact-mismatch"


@pytest.mark.parametrize("provider", PROVIDERS)
def test_the_full_plan_protocol_spends_one_full_audit_call(provider: str, tmp_path: Path) -> None:
    ledger = trusted_ledger()
    payload = assemble_audit_plan(
        ledger=ledger,
        verdicts=parse_observations(
            ledger, observations(*ALL_MET), not_applicable_kinds=COMMITTED_AUDIT_NA_KINDS
        ),
        proposals=None,
    )
    audit, invoked, execution = run(provider, tmp_path, [payload], "full_audit_plan_v06")

    receipt = v2(execution)
    assert receipt.protocol == "full_audit_plan_v06"
    assert [item.stage for item in receipt.calls] == ["full_audit"]
    assert audit_ledger_row_count(audit) == 1
    verified(audit, invoked, receipt)


@pytest.mark.parametrize("provider", PROVIDERS)
def test_a_job_that_denies_the_cloud_spends_nothing(provider: str, tmp_path: Path) -> None:
    invoked = cloud_invocation(tmp_path, allow_cloud=False)
    audit = cloud_audit(
        provider,
        tmp_path,
        [json.dumps(observations(*ALL_MET))],
        "observation_first_v1",
        invoked,
    )

    with pytest.raises(AuditExecutionError) as refused:
        audit.service.audit(invoked)

    assert refused.value.code == "audit-cloud-not-allowed"
    assert not audit.sdk_calls() and audit.ledger_rows() == []


@pytest.mark.parametrize("provider", PROVIDERS)
def test_an_answer_from_another_model_is_billed_but_is_no_evidence(
    provider: str, tmp_path: Path
) -> None:
    other = {"model": "claude-sonnet-5-5"} if provider == "claude" else {"model_version": "other"}
    invoked = replace(
        cloud_invocation(tmp_path), trusted_requirement_ledger=trusted_ledger(tagged=True)
    )
    audit = cloud_audit(
        provider,
        tmp_path,
        [json.dumps(observations(*ALL_MET))],
        "observation_first_v1",
        invoked,
        **other,
    )

    with pytest.raises(AuditExecutionError) as refused:
        audit.service.audit(invoked)

    assert refused.value.code == "model_mismatch"
    assert audit_ledger_row_count(audit) == 1


@pytest.mark.parametrize("provider", PROVIDERS)
def test_a_refused_reply_names_its_specific_code_and_is_captured_without_a_receipt(
    provider: str, tmp_path: Path
) -> None:
    capture = AuditReplyCapture(ProjectPaths(tmp_path), CAPTURE_DIRECTORY, 262_144)
    invalid = observations(*ALL_MET)
    invalid["r0"]["answer"] = "maybe - not sure"
    invoked = replace(
        cloud_invocation(tmp_path), trusted_requirement_ledger=trusted_ledger(tagged=True)
    )
    audit = cloud_audit(
        provider, tmp_path, [json.dumps(invalid)], "observation_first_v1", invoked, capture=capture
    )

    with pytest.raises(AuditExecutionError) as refused:
        audit.service.audit(invoked)

    assert refused.value.code == "response_validation_failed"
    assert refused.value.detail is not None and refused.value.detail.startswith("contract:")
    assert audit_ledger_row_count(audit) == 1  # the reply was billed, and there is no receipt
    written = sorted((tmp_path / CAPTURE_DIRECTORY).glob("*.json"))
    assert [path.name.split("-")[0] for path in written] == [provider]
    record = json.loads(written[0].read_text(encoding="ascii"))
    assert record["provider_id"] == provider and record["model_id"] == audit.model_id
    assert record["failure_code"] == "response_validation_failed"
    assert record["classification"]["category"] == "contract"
    assert json.loads(record["response_text"]) == invalid
    assert not any(key in json.dumps(record) for key in ("api_key", "x-api-key", "AIza"))


@pytest.mark.parametrize("provider", PROVIDERS)
def test_a_reply_that_is_not_json_is_captured_as_a_json_structure_failure(
    provider: str, tmp_path: Path
) -> None:
    capture = AuditReplyCapture(ProjectPaths(tmp_path), CAPTURE_DIRECTORY, 262_144)
    invoked = replace(
        cloud_invocation(tmp_path), trusted_requirement_ledger=trusted_ledger(tagged=True)
    )
    audit = cloud_audit(provider, tmp_path, ["{"], "observation_first_v1", invoked, capture=capture)

    with pytest.raises(AuditExecutionError) as refused:
        audit.service.audit(invoked)

    assert refused.value.code == "response_validation_failed"
    assert refused.value.detail is not None and refused.value.detail.startswith("json_structure")
    assert len(list((tmp_path / CAPTURE_DIRECTORY).glob("*.json"))) == 1


@pytest.mark.parametrize("provider", PROVIDERS)
def test_a_disabled_capture_writes_nothing(provider: str, tmp_path: Path) -> None:
    invoked = replace(
        cloud_invocation(tmp_path), trusted_requirement_ledger=trusted_ledger(tagged=True)
    )
    audit = cloud_audit(provider, tmp_path, ["{"], "observation_first_v1", invoked)

    with pytest.raises(AuditExecutionError):
        audit.service.audit(invoked)

    assert not (tmp_path / CAPTURE_DIRECTORY).exists()


@pytest.mark.parametrize("provider", PROVIDERS)
def test_a_second_audit_is_a_second_paid_call(provider: str, tmp_path: Path) -> None:
    audit, _, first = run(provider, tmp_path, [observations(*ALL_MET)])
    # The same prompt in another request: the registry refuses a repeated request id by design.
    second = audit.service.audit(cloud_invocation(tmp_path, name="audit-2"))

    assert audit_ledger_row_count(audit) == 2
    assert v2(first).calls[0].call_id_sha256 != v2(second).calls[0].call_id_sha256


@pytest.mark.parametrize("orientation", [2, 3, 6, 8])
def test_claude_refuses_a_non_canonical_spatial_exif_before_spend(
    orientation: int, tmp_path: Path
) -> None:
    invoked = cloud_invocation(tmp_path, orientation=orientation)
    audit = cloud_audit(
        "claude", tmp_path, [json.dumps(observations(*ALL_MET))], "observation_first_v1", invoked
    )

    with pytest.raises(AuditExecutionError) as refused:
        audit.service.audit(invoked)

    assert refused.value.code == "audit_spatial_exif_not_canonical"
    assert not audit.sdk_calls() and audit.ledger_rows() == []


def test_a_canonical_orientation_is_accepted(tmp_path: Path) -> None:
    for orientation in (None, 1):
        root = tmp_path / f"o{orientation}"
        root.mkdir()
        _, _, execution = run("claude", root, [observations(*ALL_MET)])
        assert v2(execution).calls and image(size=(64, 64)).sha256


@pytest.mark.parametrize("provider", PROVIDERS)
def test_a_profile_limit_below_the_calls_an_audit_needs_stops_the_audit(
    provider: str, tmp_path: Path
) -> None:
    from image_correction.claude_settings import ClaudeSettings
    from tests.unit.claude_fixtures import profile

    invoked = replace(
        cloud_invocation(tmp_path), trusted_requirement_ledger=trusted_ledger(tagged=True)
    )
    replies = [json.dumps(observations(*ONE_WRONG)), json.dumps(EDIT_REPLY)]
    if provider == "claude":
        raw = profile()
        raw["ledger"]["role_limits"]["audit"] = 1
        audit = cloud_audit(
            provider,
            tmp_path,
            replies,
            "observation_first_v1",
            invoked,
            configured=ClaudeSettings.model_validate(raw),
        )
    else:
        audit = cloud_audit(
            provider, tmp_path, replies, "observation_first_v1", invoked, stage_limit=1
        )

    with pytest.raises(AuditExecutionError) as refused:
        audit.service.audit(invoked)

    assert refused.value.code == "audit_budget_exhausted"
    # The first call was spent and the second never reached the provider.
    assert audit_ledger_row_count(audit) == 1 and len(audit.sdk_calls()) == 1
