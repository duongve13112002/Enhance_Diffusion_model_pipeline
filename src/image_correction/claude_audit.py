"""Claude audit orchestration using the existing application-owned strict contracts."""

from __future__ import annotations

import asyncio
import hashlib
import io
from collections.abc import Mapping
from pathlib import Path
from threading import Lock
from typing import Any

from PIL import Image

from image_correction.audit_plan import AuditPlan
from image_correction.audit_service import (
    AuditExecution,
    AuditExecutionError,
    AuditInvocation,
    AuditProtocol,
)
from image_correction.claude_capabilities import ClaudeSpatialEvidenceError
from image_correction.claude_client import (
    ClaudeImage,
    ClaudeStageClient,
    ClaudeStageCompletion,
    ClaudeStageRequest,
)
from image_correction.image_transfer import MAX_SOURCE_READ_BYTES
from image_correction.observation_audit import (
    OBSERVATION_AUDIT_OBSERVE_REVISION,
    OBSERVATION_AUDIT_REVISION,
    assemble_audit_plan,
    parse_edit_proposals,
    parse_observations,
    render_edit_prompt,
    render_observation_prompt,
    violated_indices,
)
from image_correction.orchestration import ArtifactKind, ArtifactRecord, ArtifactRegistry
from image_correction.paths import ProjectPaths
from image_correction.qwen_client import LocalImageAttachment
from image_correction.requirement_ledger import CoverageVerdict, LedgerStatus
from image_correction.requirement_reconciliation import reconcile_audit_plan
from image_correction.resources import run_non_abandonable_thread
from image_correction.safe_artifact_io import read_at_most
from image_correction.vlm_prompts import RenderedVlmPrompt, VlmPromptRenderer


class ClaudeAuditExecutionError(AuditExecutionError):
    """Keep the existing gate taxonomy without falsely naming Qwen."""

    def __init__(self, code: str, message: str | None = None) -> None:
        super().__init__(code)
        self.args = (message or "Claude audit did not produce a validated plan.",)


class ClaudeAuditService:
    """Never mint Qwen receipts or autonomous Qwen placement authority."""

    def __init__(
        self,
        paths: ProjectPaths,
        client: ClaudeStageClient,
        renderer: VlmPromptRenderer,
        protocol: AuditProtocol,
    ) -> None:
        if protocol not in {"observation_first_v1", "full_audit_plan_v06"}:
            raise ValueError("Claude audit protocol is unsupported")
        self._paths, self._client, self._renderer = paths, client, renderer
        self.protocol = protocol
        self._artifacts = ArtifactRegistry()
        self._lock = Lock()
        self._active: dict[str, tuple[asyncio.AbstractEventLoop, asyncio.Task[Any]]] = {}
        self._closed = False

    def audit(self, invocation: AuditInvocation) -> AuditExecution:
        if not invocation.request.policy.allow_cloud:
            raise ClaudeAuditExecutionError("claude-cloud-not-allowed")
        try:
            from image_correction.claude_capabilities import refuse_noncanonical_spatial_exif

            for image in self._images(invocation.images):
                refuse_noncanonical_spatial_exif(image.data)
        except ClaudeSpatialEvidenceError as error:
            raise ClaudeAuditExecutionError(
                "claude-spatial-exif-not-canonical", str(error)
            ) from None
        except (ValueError, OSError):
            raise ClaudeAuditExecutionError("claude-audit-validation-failed") from None
        raise ClaudeAuditExecutionError(
            "claude-audit-unsupported",
            "Claude audit is unsupported until a provider-neutral audit receipt exists.",
        )

    async def _audit(self, invocation: AuditInvocation) -> AuditExecution:
        request_id = invocation.request.request_id
        task = asyncio.current_task()
        assert task is not None
        with self._lock:
            if self._closed or request_id in self._active:
                raise ClaudeAuditExecutionError("claude-audit-not-admitted")
            self._active[request_id] = (asyncio.get_running_loop(), task)
        try:
            return await self._execute(invocation)
        finally:
            with self._lock:
                self._active.pop(request_id, None)

    async def _execute(self, invocation: AuditInvocation) -> AuditExecution:
        ledger = invocation.trusted_requirement_ledger
        if (
            ledger is None
            or ledger.status is not LedgerStatus.COMPLETE
            or ledger.coverage_verdict is not CoverageVerdict.TRUSTED
            or ledger.upgraded_from_version is not None
        ):
            raise ClaudeAuditExecutionError("claude-audit-requires-trusted-ledger")
        images = await run_non_abandonable_thread(self._images, invocation.images)
        artifacts: list[ArtifactRecord] = []
        request = invocation.request
        if self.protocol == "observation_first_v1":
            if invocation.reference_images:
                # Observation-v1 has no reference authority seam. Full V06 can
                # carry every explicit reference; never drop mandatory images.
                raise ClaudeAuditExecutionError("claude-observation-references-unsupported")
            prompt, schema = render_observation_prompt(
                ledger=ledger,
                original_prompt=request.original_prompt,
                source=invocation.source_image.manifest,
            )
            observed = await self._client.complete(
                self._request(invocation, prompt, schema, images, "observations"),
                lambda payload: parse_observations(ledger, payload),
            )
            artifacts.append(
                await run_non_abandonable_thread(
                    self._persist, invocation, observed, "observations"
                )
            )
            verdicts = observed.value
            violated = violated_indices(verdicts)
            proposals = None
            if violated:
                prompt, schema = render_edit_prompt(
                    ledger=ledger,
                    verdicts=verdicts,
                    violated_indices=violated,
                    original_prompt=request.original_prompt,
                    policy=request.policy,
                    source=invocation.source_image.manifest,
                )
                planned = await self._client.complete(
                    self._request(invocation, prompt, schema, images, "edit-proposals"),
                    lambda payload: parse_edit_proposals(ledger, payload, violated, request.policy),
                )
                artifacts.append(
                    await run_non_abandonable_thread(
                        self._persist, invocation, planned, "edit-proposals"
                    )
                )
                proposals = planned.value
            plan = AuditPlan.validate_payload(
                assemble_audit_plan(ledger=ledger, verdicts=verdicts, proposals=proposals),
                context=invocation.validation_context(),
            )
        else:
            schema = AuditPlan.model_json_schema()
            prompt = self._renderer.render_audit(
                original_prompt=request.original_prompt,
                source_metadata={
                    "source_image_id": request.source_image_id,
                    "source_sha256": request.source_sha256,
                    "source_size": request.source_size.model_dump(mode="json"),
                },
                user_selections=request.user_selections,
                knowledge_candidates=invocation.knowledge_candidates,
                images=tuple(image.manifest for image in invocation.images),
                policy_summary=request.policy.model_dump(mode="json"),
                audit_plan_json_schema=schema,
                enhanced_prompt=request.enhanced_prompt,
                reference_requirement_scope=invocation.reference_requirement_allowlist,
                trusted_requirement_ledger=ledger.model_dump(
                    mode="json", exclude={"planner_attempts"}
                ),
            )
            completed = await self._client.complete(
                self._request(invocation, prompt, schema, images, "full-audit"),
                lambda payload: AuditPlan.validate_payload(
                    payload, context=invocation.validation_context()
                ),
            )
            artifacts.append(
                await run_non_abandonable_thread(self._persist, invocation, completed, "full-audit")
            )
            plan = completed.value
        with self._lock:
            if self._closed:
                raise ClaudeAuditExecutionError("claude-audit-closed")
        return AuditExecution(
            plan=plan,
            raw_response_artifacts=tuple(artifacts),
            prompt=prompt,
            repaired=False,
            reconciliation=reconcile_audit_plan(ledger, plan),
        )

    def _request(
        self,
        invocation: AuditInvocation,
        prompt: RenderedVlmPrompt,
        schema: Mapping[str, Any],
        images: tuple[ClaudeImage, ...],
        stage: str,
    ) -> ClaudeStageRequest:
        identity = hashlib.sha256(invocation.request.request_id.encode()).hexdigest()
        return ClaudeStageRequest(
            "audit",
            f"claude-audit:{identity}:{stage}",
            "V06"
            if self.protocol == "full_audit_plan_v06"
            else OBSERVATION_AUDIT_OBSERVE_REVISION
            if stage == "observations"
            else OBSERVATION_AUDIT_REVISION,
            prompt.system_text,
            prompt.user_text,
            schema,
            images,
        )

    def _images(self, attachments: tuple[LocalImageAttachment, ...]) -> tuple[ClaudeImage, ...]:
        result: list[ClaudeImage] = []
        for attachment in attachments:
            path = self._paths.resolve(attachment.path, approved_directories={"runs"})
            # Memory guard of a file read; the transfer bound applies to the fitted bytes.
            with path.open("rb") as stream:
                data = read_at_most(stream, MAX_SOURCE_READ_BYTES + 1)
            if len(data) > MAX_SOURCE_READ_BYTES:
                raise ValueError("Claude audit image exceeds its bound")
            with Image.open(io.BytesIO(data)) as opened:
                media_type = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp"}.get(
                    opened.format or ""
                )
            if media_type is None:
                raise ValueError("Claude audit image media type is unsupported")
            manifest = attachment.manifest
            result.append(
                ClaudeImage(
                    manifest.label,
                    manifest.image_id,
                    media_type,
                    manifest.width,
                    manifest.height,
                    manifest.sha256,
                    data,
                )
            )
        return tuple(result)

    def _persist[T](
        self, invocation: AuditInvocation, completion: ClaudeStageCompletion[T], stage: str
    ) -> ArtifactRecord:
        directory = self._paths.resolve(
            Path(invocation.request.output_dir) / "vlm", approved_directories={"runs"}
        )
        directory.mkdir(parents=True, exist_ok=True)
        target = self._paths.resolve(
            directory / f"claude-audit-{stage}-{completion.sha256}.txt",
            approved_directories={"runs"},
        )
        content = completion.content.encode("utf-8")
        if hashlib.sha256(content).hexdigest() != completion.sha256:
            raise ClaudeAuditExecutionError("claude-audit-artifact-collision")
        try:
            with target.open("xb") as stream:
                stream.write(content)
        except FileExistsError:
            with target.open("rb") as stream:
                if stream.read(len(content) + 1) != content:
                    raise ClaudeAuditExecutionError("claude-audit-artifact-collision") from None
        artifact_identity = hashlib.sha256(
            (invocation.request.request_id + stage).encode()
        ).hexdigest()
        artifact = ArtifactRecord(
            artifact_id=f"claude-audit-{artifact_identity[:24]}",
            owner_job_id=invocation.request.request_id,
            kind=ArtifactKind.AUDIT_RECORD,
            run_directory=invocation.request.output_dir,
            relative_path=target.relative_to(self._paths.root).as_posix(),
            sha256=completion.sha256,
        )
        with self._lock:
            for existing in self._artifacts.for_job(invocation.request.request_id):
                if existing.artifact_id == artifact.artifact_id:
                    if existing != artifact:
                        raise ClaudeAuditExecutionError("claude-audit-artifact-collision")
                    return existing
            self._artifacts.register(artifact)
        return artifact

    def cancel(self, request_id: str) -> None:
        with self._lock:
            active = self._active.get(request_id)
            if active is not None:
                loop, task = active
                loop.call_soon_threadsafe(task.cancel)

    def close(self) -> None:
        with self._lock:
            self._closed = True
            for loop, task in self._active.values():
                loop.call_soon_threadsafe(task.cancel)
