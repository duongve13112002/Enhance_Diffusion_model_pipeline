"""Exercise named edit planning through the driver with an owned ledger and offline peers."""

from __future__ import annotations

import asyncio
import hashlib
import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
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
from image_correction.claude_call_ledger import (
    ClaudeCallLedger,
    read_ledger_call_ids,
    read_named_edit_counts,
)
from image_correction.claude_requirement_provider import ClaudeRequirementPlannerProvider
from image_correction.claude_runtime import NamedEditStageClient
from image_correction.config import ResolvedRuntimeSettings
from image_correction.contracts import CorrectionRequest, ImageSize
from image_correction.correction_gate import (
    CorrectionGateInvocation,
    PreEditorOutcome,
    RequirementAuditCoordinator,
)
from image_correction.correction_jobs import (
    CorrectionArtifactKind,
    CorrectionJobState,
    CorrectionJobStore,
    DurableCorrectionJob,
)
from image_correction.correction_jobs_api import planning_details
from image_correction.edit_e2e_service import EditJob, EditOutputs, EditSubmission
from image_correction.image_headers import read_encoded_image_header
from image_correction.named_edit_verification import bind_edit_source, named_edit_call_id
from image_correction.planner_attribution import (
    collect_edit_provider_failures,
    record_claude_refusal,
    record_edit_provider_failure,
)
from image_correction.production_prompt_formats import build_verified_prompt_envelope
from image_correction.prompts import PromptRole
from image_correction.qwen_client import LocalImageAttachment
from image_correction.requirement_planner import PlannerImage, RequirementPlanningInvocation
from image_correction.secrets import SecretLoader
from image_correction.vlm_prompts import ImageManifestEntry
from tests.config_factories import make_requirement_planner_service
from tests.unit import test_named_edit_verification
from tests.unit.claude_fixtures import USD_CALL, DummySecretLoader, FakeClient, FakeFactory
from tests.unit.test_named_edit_verification import (
    CASE,
    PROMPT,
    SOURCE_PATH,
    admit,
    with_planner_reruns,
)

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

    async def outputs(
        self, actor_id: str, job_id: str, *, diagnostics: bool = False
    ) -> EditOutputs:
        assert actor_id == drv.ACTOR_ID and job_id in self._case
        assert diagnostics
        assert self.outcome is not None
        projected = project_outcome(self.outcome)
        return EditOutputs(False, None, (), None, (), (), None, planning=projected)


def project_outcome(outcome: PreEditorOutcome, *, tamper: bool = False) -> dict[str, Any]:
    data = outcome.model_dump_json().encode("utf-8")
    stored = SimpleNamespace(
        kind=CorrectionArtifactKind.PLANNING_EVIDENCE,
        job_id=outcome.request_id,
        artifact_id="planning-evidence",
        sha256=hashlib.sha256(data).hexdigest(),
    )
    store = SimpleNamespace(
        artifacts_for_job=lambda _: (stored,),
        read_artifact=lambda _: data + b" " if tamper else data,
    )
    return planning_details(
        cast(CorrectionJobStore, store),
        cast(DurableCorrectionJob, SimpleNamespace(job_id=outcome.request_id)),
        diagnostics=True,
    )


def test_sibling_and_pre_attempt_failure_details_are_content_free() -> None:
    sensitive = "sk-dummy-example https://vendor.invalid/private C:/private/key raw prompt"
    error = RuntimeError(sensitive)
    sibling_codes = {
        "verification": "named_edit_slot_already_reserved",
        "reader": "named_edit_attachment_refused",
        "count": "claude_setup_refused",
    }
    with collect_edit_provider_failures() as failures:
        for role, code in sibling_codes.items():
            record_claude_refusal(role, "request_admission", code, error)
        record_edit_provider_failure(
            provider="local",
            role="placement",
            phase="placement",
            reason="placement_transport_refused",
            error=error,
        )
    outcome = PreEditorOutcome(
        status="needs_review",
        reason_codes=("planner_execution_failed",),
        request_id="fixture-job",
        planner_error_class=type(error).__name__,
        provider_failures=tuple(failures),
    )
    details = project_outcome(outcome)
    recorded = {entry["role"]: entry for entry in details["provider_failures"]}
    assert {role: entry["reason"] for role, entry in recorded.items()} == {
        "planner": "planner_execution_failed",
        **sibling_codes,
        "placement": "placement_transport_refused",
    }
    assert all(entry["exception_class"] == "RuntimeError" for entry in recorded.values())
    assert all(recorded[role]["request_sent"] is False for role in sibling_codes)
    assert "request_sent" not in recorded["planner"]
    assert all(value not in json.dumps(details) for value in sensitive.split())


def test_preflight_reports_current_planner_slot_free_and_original_spent(
    owned_edit: tuple[ResolvedRuntimeSettings, bytes, bytes],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    resolved, source, _ = owned_edit
    paths = resolved.project_paths
    named = resolved.settings.named_edit_verification
    claude = resolved.settings.claude
    assert named is not None and claude is not None
    plan_path = _write_plan(
        paths.root,
        _edit_plan(
            provider_profile_id=named.editor_route,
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
    plan, _ = drv.read_plan(paths, plan_path)
    original = admit(resolved, source)
    old_normal = named_edit_call_id(original, "planner", 0, None)
    ledger = ClaudeCallLedger(paths, claude.ledger)
    ledger.reserve(old_normal, "a" * 64, "planner", claude.escalation.budget.usd, USD_CALL)
    with pytest.raises(drv.E2EError, match="named_edit_slot_already_reserved"):
        drv._require_edit_profile(resolved, None, plan)

    granted = with_planner_reruns(resolved, ("854",))
    monkeypatch.setattr(drv, "load_runtime_settings", lambda *_: granted)
    argv = [
        "--project-root",
        str(paths.root),
        "--config",
        str(paths.root / "configs/edit-jobs.json"),
        "--plan",
        str(plan_path),
        "--check-named-edit-slots",
    ]
    ledger_path = paths.root / claude.ledger.path
    assert drv.main(argv) == 0
    assert json.loads(capsys.readouterr().out) == {
        "status": "ready",
        "planner_slots": [
            {
                "case_id": CASE,
                "normal_slots": [
                    {"generation": 0, "grant_id": None, "status": "spent"},
                    {"generation": 1, "grant_id": "854", "status": "free"},
                ],
            }
        ],
    }
    assert read_ledger_call_ids(ledger_path, claude.ledger) == {old_normal}
    new_normal = named_edit_call_id(original, "planner", 2, None)
    ledger.reserve(new_normal, "b" * 64, "planner", claude.escalation.budget.usd, USD_CALL)
    assert drv.main(argv) == 2
    result = json.loads(capsys.readouterr().out)
    assert result["reason"] == "named_edit_slot_already_reserved"
    assert result["planner_slots"][0]["normal_slots"][1]["status"] == "spent"
    assert read_ledger_call_ids(ledger_path, claude.ledger) == {old_normal, new_normal}


@pytest.mark.parametrize("condition", ["valid", "invalid-settings", "reserved-slot"])
def test_named_edit_planner_keeps_attempt_evidence(
    owned_edit: tuple[ResolvedRuntimeSettings, bytes, bytes],
    monkeypatch: pytest.MonkeyPatch,
    condition: str,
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
    if condition == "invalid-settings":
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

    async def run() -> None:
        if condition == "reserved-slot":
            drv._require_edit_profile(resolved, None, plan)
            await drv.run_plan(
                plan,
                paths=resolved.project_paths,
                service=service,
                claude=None,
                run_id="cpu-first",
                environment={},
                plan_sha256=digest,
            )
            with pytest.raises(drv.E2EError, match="named_edit_slot_already_reserved"):
                drv._require_edit_profile(resolved, None, plan)
        await drv._run_edit_live(
            resolved, resolved.project_paths, plan, digest, "cpu", environment={}
        )

    asyncio.run(run())
    assert service.started and service.closed
    assert service.outcome is not None
    assert service.outcome.reason_codes == ("planner_incomplete",)
    assert service.outcome.ledger is not None
    if condition == "reserved-slot":
        (attempt,) = service.outcome.ledger.planner_attempts
        assert attempt.provider_failure_detail == "ClaudeNamedEditSlotReservedError"
        assert attempt.provider_refusal_code == "named_edit_slot_already_reserved"
        expected = [
            {
                "provider": "claude",
                "role": "planner",
                "attempt": "normal",
                "phase": "ledger_reservation",
                "reason": "named_edit_slot_already_reserved",
                "exception_class": "ClaudeNamedEditSlotReservedError",
                "request_sent": False,
            }
        ]
        run_path = root / plan.output_root / "cpu"
        for artifact in (f"{CASE}/job.json", f"{CASE}/terminal.json", "run-summary.json"):
            record = json.loads((run_path / artifact).read_bytes())
            row = record["cases"][0] if artifact == "run-summary.json" else record
            assert row["provider_failures"] == expected
        assert project_outcome(service.outcome, tamper=True)["provider_failures"] == []
    if condition == "invalid-settings":
        (attempt,) = service.outcome.ledger.planner_attempts
        assert attempt.outcome == "provider_failure"
        assert attempt.provider_failure_detail == "ClaudeSetupError"
        assert loader.calls == len(transport.calls) == 0
        assert read_named_edit_counts(root / claude.ledger.path, claude.ledger) == {}
        return
    # The fake reply is refused for an extra key, which gets its one repair call (decision 988),
    # so the normal call and the repair each take a ledger slot and a secret load.
    assert loader.calls == len(transport.calls) == 2 and transport.closed
    assert read_named_edit_counts(root / claude.ledger.path, claude.ledger) == {
        "planner_succeeded": 2
    }
