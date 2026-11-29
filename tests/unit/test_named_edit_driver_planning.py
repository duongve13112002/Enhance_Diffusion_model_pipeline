"""Exercise named edit planning through the driver with an owned ledger and offline peers."""

from __future__ import annotations

import asyncio
import hashlib
from dataclasses import replace
from pathlib import Path
from typing import Any, Literal, cast

import pytest
from test_r3_e2e_edit_driver import (
    POLICY,
    _edit_case,
    _edit_plan,
    _LiveService,
    _write_plan,
    drv,
)

import image_correction
from image_correction.audit_service import UNGATED_CHANGE_KINDS, AuditInvocation
from image_correction.claude_call_ledger import read_named_edit_counts
from image_correction.claude_requirement_provider import ClaudeRequirementPlannerProvider
from image_correction.claude_runtime import NamedEditStageClient
from image_correction.config import ResolvedRuntimeSettings
from image_correction.contracts import CorrectionRequest, ImageSize
from image_correction.correction_gate import (
    CorrectionGateInvocation,
    PreEditorOutcome,
    RequirementAuditCoordinator,
)
from image_correction.correction_jobs import CorrectionJobState
from image_correction.edit_e2e_service import EditJob, EditOutputs, EditSubmission
from image_correction.image_headers import read_encoded_image_header
from image_correction.named_edit_verification import bind_edit_source
from image_correction.production_prompt_formats import build_verified_prompt_envelope
from image_correction.prompts import PromptRole
from image_correction.qwen_client import LocalImageAttachment
from image_correction.requirement_planner import PlannerImage, RequirementPlanningInvocation
from image_correction.secrets import SecretLoader
from image_correction.vlm_prompts import ImageManifestEntry
from tests.config_factories import make_requirement_planner_service
from tests.unit import test_named_edit_verification
from tests.unit.claude_fixtures import DummySecretLoader, FakeClient, FakeFactory
from tests.unit.test_named_edit_verification import CASE, PROMPT, SOURCE_PATH, admit

owned_edit = test_named_edit_verification.owned_edit


class NoAudit:
    """Peer double. The incomplete planner fixture cannot admit downstream work."""

    def audit(self, _invocation: AuditInvocation) -> Any:
        pytest.fail("an incomplete planner result must not call the auditor")


class PlanningServiceDouble(_LiveService):
    """Adapter double that runs the real gate at driver submission."""

    def __init__(
        self, resolved: ResolvedRuntimeSettings, gate: RequirementAuditCoordinator
    ) -> None:
        super().__init__()
        self.resolved = resolved
        self.gate = gate
        self.outcome: PreEditorOutcome | None = None

    async def submit_edit(self, *, actor_id: str, submission: EditSubmission) -> EditJob:
        correction = self.resolved.settings.correction
        assert correction is not None
        header = read_encoded_image_header(
            submission.source_bytes, max_image_pixels=correction.service.max_image_pixels
        )
        req = CorrectionRequest(
            request_id=submission.request_id,
            original_prompt=submission.prompt,
            enhanced_prompt=None,
            source_image_id=submission.source_image_id,
            source_sha256=submission.source_sha256,
            source_size=ImageSize(width=header.width, height=header.height),
            user_selections={},
            explicit_reference_ids=(),
            policy=submission.settings.policy,
            provider_profile_id=submission.settings.provider_profile_id,
            output_dir=submission.output_dir,
            upstream_metadata=dict(submission.upstream_metadata),
            edit_job="edit-v1",
        )
        source = PlannerImage(
            image_id=req.source_image_id,
            sha256=req.source_sha256,
            media_type=cast(Literal["image/png", "image/jpeg", "image/webp"], header.media_type),
            width=req.source_size.width,
            height=req.source_size.height,
            data=submission.source_bytes,
        )
        original = build_verified_prompt_envelope(
            request_id=req.request_id,
            role=PromptRole.ORIGINAL,
            raw_content=req.original_prompt,
            evidence=None,
        )
        invocation = CorrectionGateInvocation(
            request=req,
            planning=RequirementPlanningInvocation(
                edit_instruction=True,
                request_id=req.request_id,
                escalation_job_id=req.request_id,
                allow_cloud=True,
                original_prompt=original,
                source_image=source,
            ),
            audit=AuditInvocation(
                request=req,
                source_image=LocalImageAttachment(
                    ImageManifestEntry(
                        label="SOURCE",
                        image_id=source.image_id,
                        sha256=source.sha256,
                        width=source.width,
                        height=source.height,
                    ),
                    self.resolved.project_paths.root / submission.upstream_metadata["source_image"],
                ),
                change_kind_ceiling=UNGATED_CHANGE_KINDS,
            ),
        )
        with bind_edit_source(
            admit(
                self.resolved,
                source.data,
                owner=req.request_id,
                original_prompt=req.original_prompt,
            )
        ):
            self.outcome = await self.gate.run(invocation)
        job = await super().submit_edit(actor_id=actor_id, submission=submission)
        return replace(job, state=CorrectionJobState.COMPLETED_UNVERIFIED)

    async def outputs(self, actor_id: str, job_id: str) -> EditOutputs:
        assert actor_id == drv.ACTOR_ID and job_id in self._case
        return EditOutputs(False, None, (), None, (), (), None)


@pytest.mark.parametrize("invalid_settings", [False, True], ids=["valid", "invalid"])
def test_named_edit_planner_keeps_attempt_evidence(
    owned_edit: tuple[ResolvedRuntimeSettings, bytes, bytes],
    monkeypatch: pytest.MonkeyPatch,
    invalid_settings: bool,
) -> None:
    worktree = Path(__file__).resolve().parents[2]
    assert Path(image_correction.__file__).resolve().is_relative_to(worktree / "src")
    resolved, source, _ = owned_edit
    root = resolved.project_paths.root
    named = resolved.settings.named_edit_verification
    assert named is not None
    plan_path = _write_plan(
        root,
        _edit_plan(
            provider_profile_id=named.editor_route,
            poll_interval_seconds=0.01,
            policy={**POLICY, "allow_cloud": True},
            cases=[
                _edit_case(
                    CASE,
                    PROMPT,
                    source_image=SOURCE_PATH,
                    source_sha256=hashlib.sha256(source).hexdigest(),
                )
            ],
        ),
    )
    plan, digest = drv.read_plan(resolved.project_paths, plan_path)
    configured = resolved.settings.requirement_planner
    claude = resolved.settings.claude
    assert configured is not None and claude is not None
    if invalid_settings:
        # Emulate a changed value after profile validation. The inner stage must revalidate
        # without disclosing the invalid input or constructing a transport.
        bad_claude = claude.model_copy(update={"max_prompt_bytes": -1})
        resolved = replace(
            resolved, settings=resolved.settings.model_copy(update={"claude": bad_claude})
        )
    loader = DummySecretLoader()
    transport = FakeClient()
    stage = NamedEditStageClient(
        resolved,
        phase="planner",
        client_factory=FakeFactory(transport),
        secret_loader=cast(SecretLoader, loader),
    )
    planner = make_requirement_planner_service(
        primary=ClaudeRequirementPlannerProvider(stage),
        include_source_image=configured.include_source_image,
        primary_repair_attempts=1,
        max_attempts=configured.max_attempts,
        timeout_seconds=configured.request_timeout_seconds,
        cleanup_timeout_seconds=configured.cleanup_timeout_seconds,
        language_fields_mode="required",
        language_fields_max_quote_characters=configured.language_fields.max_quote_characters,
    )
    gate = RequirementAuditCoordinator(planner=planner, auditor=NoAudit())
    service = PlanningServiceDouble(resolved, gate)
    monkeypatch.setattr(
        "image_correction.edit_e2e_service.CorrectionEditService.from_resolved",
        lambda value: service if value is resolved else pytest.fail("wrong runtime profile"),
    )
    monkeypatch.setattr(drv, "_claude_counter", lambda _resolved: None)
    monkeypatch.setattr(drv, "vlm_arm_from_settings", lambda _settings: None)
    asyncio.run(
        drv._run_edit_live(resolved, resolved.project_paths, plan, digest, "cpu", environment={})
    )
    assert service.started and service.closed
    assert service.outcome is not None
    assert service.outcome.reason_codes == ("planner_incomplete",)
    assert service.outcome.ledger is not None
    if invalid_settings:
        (attempt,) = service.outcome.ledger.planner_attempts
        assert attempt.outcome == "provider_failure"
        assert attempt.provider_failure_detail == "ClaudeSetupError"
        assert loader.calls == len(transport.calls) == 0
        assert read_named_edit_counts(root / claude.ledger.path, claude.ledger) == {}
        return
    assert loader.calls == len(transport.calls) == 1 and transport.closed
    assert read_named_edit_counts(root / claude.ledger.path, claude.ledger) == {
        "planner_succeeded": 1
    }
