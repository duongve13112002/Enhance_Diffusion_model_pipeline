"""Admission and receipt regressions using the real adapters with an HTTP transport double."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from image_correction.audit_provider_clients import openai_audit_client_context
from image_correction.audit_receipt import (
    AUDIT_UNSUPPORTED,
    AuditExecutionReceiptV2,
    AuditReceiptError,
    ConfiguredAuditIdentity,
    planner_evidence_source,
    verify_audit_receipt,
)
from image_correction.audit_service import AuditExecutionError, AuditInvocation
from image_correction.config import ResolvedRuntimeSettings
from image_correction.count_removal import CountRemovalTask
from image_correction.observation_audit import render_observation_prompt
from image_correction.openai_audit_enhancement import (
    EnhancementClient,
    EnhancementRequest,
    role_provider,
)
from image_correction.openai_planner_schema import project_openai_planner_schema
from image_correction.prompt_enhancement import REWRITE_STAGE, EnhancementOutput
from image_correction.qwen_client import QwenClientError
from image_correction.region_replan import RegionHint
from image_correction.route_a_reply_capture import ReplyCapture
from image_correction.secrets import LoadedSecret, SecretLoader
from image_correction.vlm_providers import ProviderSetupError
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.audit_provider_rig import cloud_invocation, prompt_digest
from tests.unit.test_cloud_audit_service import EDIT_REPLY, ONE_WRONG
from tests.unit.test_observation_audit import ledger, observations
from tests.unit.test_openai_audit_enhancement import (
    OFFLINE_CALL_TIMEOUT,
    candidate_payload,
    resolved,
    response,
)
from tests.unit.test_openai_requirement_provider import _pad_openai, _runtime
from tests.unit.test_openai_vlm import DUMMY, mock_sdk
from tests.unit.test_prompt_enhancement_modes import ORIGINAL

pytestmark = pytest.mark.usefixtures("no_network")


def audit_with_transport_double(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, answers: list[Any]
) -> tuple[AuditInvocation, ResolvedRuntimeSettings, list[dict[str, Any]]]:
    invocation = replace(cloud_invocation(tmp_path), trusted_requirement_ledger=ledger(tagged=True))
    configured = resolved(tmp_path, audit=invocation, chat=False)
    monkeypatch.setattr(SecretLoader, "load", lambda *_: LoadedSecret(DUMMY))
    return invocation, configured, mock_sdk(monkeypatch, answers)


@pytest.mark.asyncio
@pytest.mark.parametrize("followup", ["other_job", "other_text", "reused"])
async def test_followup_requires_the_same_unused_rewrite(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, followup: str
) -> None:
    configured = resolved(tmp_path, audit=cloud_invocation(tmp_path), chat=False)
    monkeypatch.setattr(SecretLoader, "load", lambda *_: LoadedSecret(DUMMY))
    envelope, rendered, payload = candidate_payload(ORIGINAL)
    padded = _pad_openai(payload, rendered.response_schema)
    calls = mock_sdk(
        monkeypatch,
        [
            response({"prompt": ORIGINAL, "image_references": []}, chat=False),
            response(padded, chat=False),
        ],
    )
    provider = role_provider(configured, "prompt_enhancement", "generate")
    deadline = asyncio.get_running_loop().time() + 2 * OFFLINE_CALL_TIMEOUT
    client = EnhancementClient(
        provider,
        job_id="job",
        original=ORIGINAL,
        allow_cloud=True,
        timeout_seconds=OFFLINE_CALL_TIMEOUT,
        deadline=deadline,
        check_output_tokens=2048,
    )
    await client.request_inline_completion(
        system_text="Rewrite the prompt.",
        user_text=ORIGINAL,
        images=(),
        owner_run_id="owner",
        stage=REWRITE_STAGE,
        response_schema=EnhancementOutput.model_json_schema(),
        timeout_seconds=OFFLINE_CALL_TIMEOUT,
        max_output_tokens=2048,
    )
    assert len(calls) == 1
    job = "other-job" if followup == "other_job" else "job"
    if followup == "other_text":
        envelope, rendered, _ = candidate_payload("At twilight, a red fox, no hat.")

    async def check_rewrite() -> None:
        await provider.complete(
            EnhancementRequest(
                await provider.call_id(job, "check"),
                rendered.prompt_revision,
                rendered.system_text,
                rendered.user_text,
                project_openai_planner_schema(rendered.response_schema),
                max_output_tokens=2048,
                identity=provider.bind_transfers(job_id=job, produced={}),
                original=ORIGINAL,
                check=rendered,
                candidate=envelope,
            ),
            lambda _: None,
            job_id=job,
            deadline=deadline,
            role_cap=None,
            seen=ReplyCapture(),
        )

    if followup == "reused":
        await check_rewrite()
        assert len(calls) == 2
    with pytest.raises(ProviderSetupError):
        await check_rewrite()
    assert len(calls) == (2 if followup == "reused" else 1)


def test_proposal_before_observation_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    invocation, configured, calls = audit_with_transport_double(tmp_path, monkeypatch, [])
    planner = configured.settings.requirement_planner
    trusted = invocation.trusted_requirement_ledger
    assert planner is not None and trusted is not None
    prompt, schema = render_observation_prompt(
        ledger=trusted,
        original_prompt=invocation.request.original_prompt,
        source=invocation.source_image.manifest,
        not_applicable_kinds=tuple(planner.audit_not_applicable_kinds),
        comparisons=(),
    )
    with (
        openai_audit_client_context(configured) as client,
        pytest.raises(QwenClientError) as refused,
    ):
        client.request_validated(
            prompt=prompt,
            images=(invocation.source_image,),
            owner_run_id="audit-1",
            validator=lambda value: value,
            expected_schema=schema,
            call_kind="edit_proposals",
            original_prompt_sha256=prompt_digest(invocation),
            allow_cloud=True,
        )
    assert refused.value.code == AUDIT_UNSUPPORTED
    assert calls == []


def test_other_audit_operations_never_send(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    invocation, configured, calls = audit_with_transport_double(tmp_path, monkeypatch, [])
    with _runtime(configured, monkeypatch) as runtime:
        audit = runtime.auditor
        with pytest.raises(AuditExecutionError) as region:
            audit.replan_region(
                invocation,
                verdicts=(),
                hint=object.__new__(RegionHint),
                attempt=1,
                timeout_seconds=5,
            )
        with pytest.raises(AuditExecutionError) as placement:
            audit.replan_placement(
                invocation,
                verdicts=(),
                proposals={},
                route_index=1,
                budget_seconds=5,
                extra_call_budget=0,
            )
        with pytest.raises(AuditExecutionError) as count:
            audit.select_count_removal(
                invocation, object.__new__(CountRemovalTask), deadline_seconds=5
            )
        assert region.value.code == placement.value.code == count.value.code == AUDIT_UNSUPPORTED

        with pytest.raises(AuditExecutionError) as missing:
            audit.audit(replace(invocation, trusted_requirement_ledger=None))
        assert missing.value.code == "observation-audit-requires-ledger"

        path = Path(invocation.source_image.path)
        path.write_bytes(path.read_bytes() + b"\0")
        with pytest.raises(AuditExecutionError) as modified:
            audit.audit(invocation)
        assert modified.value.code == "audit_image_unreadable"
    assert calls == []


def test_missing_object_proposal_stops(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    edit = deepcopy(EDIT_REPLY)
    next(iter(edit.values()))["action"] = "add_missing_object"
    invocation, configured, calls = audit_with_transport_double(
        tmp_path,
        monkeypatch,
        [response(observations(*ONE_WRONG), chat=False), response(edit, chat=False)],
    )
    with _runtime(configured, monkeypatch) as runtime, pytest.raises(AuditExecutionError):
        runtime.auditor.audit(invocation)
    assert len(calls) == 2


def test_receipt_rejects_unbound_or_invalid_forms(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    invocation, configured, calls = audit_with_transport_double(
        tmp_path,
        monkeypatch,
        [response(observations(*ONE_WRONG), chat=False), response(EDIT_REPLY, chat=False)],
    )
    with _runtime(configured, monkeypatch) as runtime:
        execution = runtime.auditor.audit(invocation)
    receipt = execution.audit_receipt
    assert isinstance(receipt, AuditExecutionReceiptV2)
    base = receipt.model_dump(mode="json")
    assert AuditExecutionReceiptV2.model_validate(base) == receipt
    assert len(calls) == 2

    tamper: dict[str, Callable[[dict[str, Any]], Any]] = {
        "provider swapped": lambda raw: raw.update(provider_id="claude"),
        "source swapped": lambda raw: raw.update(evidence_source="claude_live"),
        "source digest": lambda raw: raw.update(source_sha256="f" * 64),
        "stage placement": lambda raw: raw["calls"][1].update(stage="placement"),
        "stage order": lambda raw: raw["calls"].reverse(),
        "proposal only": lambda raw: raw["calls"].pop(0),
        "no transfers": lambda raw: raw["calls"][0].pop("image_transfers"),
        "two transfers": lambda raw: raw["calls"][0].update(
            image_transfers=raw["calls"][0]["image_transfers"] * 2
        ),
        "unverified": lambda raw: raw["calls"][0].update(identity_verified=False),
        "answerer": lambda raw: raw["calls"][0].update(answering_model_id="other"),
        "protocol": lambda raw: raw.update(protocol="full_audit_plan_v06"),
    }
    for mutation in tamper.values():
        raw = deepcopy(base)
        mutation(raw)
        with pytest.raises(ValidationError):
            AuditExecutionReceiptV2.model_validate(raw)

    relabelled = AuditExecutionReceiptV2.model_validate(
        {**base, "provider_id": "claude", "evidence_source": "claude_live"}
    )
    for expected in (
        ConfiguredAuditIdentity("openai", "openai_live", receipt.model_id, 100_000),
        ConfiguredAuditIdentity("claude", "claude_live", "claude-haiku-5-5", 100_000),
    ):
        with pytest.raises(
            AuditReceiptError, match="a validated live audit receipt is unavailable"
        ):
            verify_audit_receipt(
                configured.project_paths,
                relabelled,
                invocation.request.output_dir,
                expected=expected,
            )
    with pytest.raises(AuditReceiptError, match="no reviewed-plan authority"):
        planner_evidence_source(receipt.evidence_source)
