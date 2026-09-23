"""Application-owned Qwen audit orchestration and private response artifacts."""

from __future__ import annotations

import hashlib
import os
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass
from pathlib import Path
from threading import Lock
from types import MappingProxyType
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from image_correction.audit_plan import AuditPlan, AuditPlanValidationContext
from image_correction.contracts import CorrectionRequest
from image_correction.immutables import deep_freeze
from image_correction.orchestration import (
    ArtifactKind,
    ArtifactRecord,
    ArtifactRegistrationError,
    ArtifactRegistry,
)
from image_correction.paths import ProjectPaths
from image_correction.qwen_client import (
    LocalImageAttachment,
    ManagedClientContextBuilder,
    ManagedQwenClientPool,
    OwnedRawResponse,
    QwenClient,
    QwenClientError,
)
from image_correction.requirement_ledger import LedgerStatus, RequirementLedger
from image_correction.requirement_reconciliation import (
    ObservationReconciliation,
    reconcile_audit_plan,
)
from image_correction.vlm_prompts import RenderedVlmPrompt, VlmPromptRenderer

if TYPE_CHECKING:
    from image_correction.config import ResolvedRuntimeSettings
    from image_correction.qwen_service import QwenSupervisorPool


class AuditExecutionError(RuntimeError):
    """Redacted audit failure with any safely retained raw-response artifacts."""

    def __init__(self, code: str, artifacts: Sequence[ArtifactRecord] = ()) -> None:
        super().__init__("Qwen audit did not produce a validated plan.")
        self.code = code
        self.artifacts = tuple(artifacts)


@dataclass(frozen=True, slots=True)
class AuditInvocation:
    """Trusted application inputs for one audit without filesystem locations in prompts."""

    request: CorrectionRequest
    source_image: LocalImageAttachment
    reference_images: tuple[LocalImageAttachment, ...] = ()
    knowledge_candidates: tuple[Mapping[str, Any], ...] = ()
    knowledge_candidate_ids: frozenset[str] = frozenset()
    user_selection_sources: Mapping[str, str] = MappingProxyType({})
    approved_standard_sources: Mapping[str, str] = MappingProxyType({})
    system_default_sources: Mapping[str, str] = MappingProxyType({})
    reference_requirement_allowlist: Mapping[str, frozenset[str]] = MappingProxyType({})
    trusted_requirement_ledger: RequirementLedger | None = None

    def __post_init__(self) -> None:
        if self.source_image.manifest.label != "SOURCE":
            raise ValueError("audit source image must use the SOURCE label")
        generated = self.request.generated_image
        source = self.source_image.manifest
        if (
            source.image_id != generated.source_image_id
            or source.sha256 != generated.source_sha256
            or source.width != generated.source_size.width
            or source.height != generated.source_size.height
        ):
            raise ValueError("audit source image does not match the correction request")
        reference_ids = [item.manifest.image_id for item in self.reference_images]
        if len(reference_ids) != len(set(reference_ids)):
            raise ValueError("audit reference image identifiers must be unique")
        if any(
            item.manifest.label != f"REFERENCE:{item.manifest.image_id}"
            for item in self.reference_images
        ):
            raise ValueError("audit reference image labels must bind their registry IDs")
        if not set(reference_ids).issubset(self.request.explicit_reference_ids):
            raise ValueError("audit contains an image outside the explicit reference allowlist")
        if set(self.reference_requirement_allowlist) != set(reference_ids):
            raise ValueError("every audit reference requires an explicit requirement scope")
        candidate_ids = {
            item.get("record_id") for item in self.knowledge_candidates if isinstance(item, Mapping)
        }
        if candidate_ids != set(self.knowledge_candidate_ids):
            raise ValueError("knowledge candidate records do not match their trusted ID set")
        if self.trusted_requirement_ledger is not None:
            ledger = self.trusted_requirement_ledger
            if ledger.status is not LedgerStatus.COMPLETE:
                raise ValueError("Qwen observation requires a complete trusted requirement ledger")
            if (
                ledger.original_prompt_sha256
                != hashlib.sha256(self.request.original_prompt.encode("utf-8")).hexdigest()
            ):
                raise ValueError("trusted requirement ledger belongs to another original prompt")
            requirement_ids = {item.id for item in ledger.requirements}
            if any(
                not set(allowed).issubset(requirement_ids)
                for allowed in self.reference_requirement_allowlist.values()
            ):
                raise ValueError("reference scope names a requirement outside the trusted ledger")
        object.__setattr__(self, "knowledge_candidates", deep_freeze(self.knowledge_candidates))
        for field_name in (
            "user_selection_sources",
            "approved_standard_sources",
            "system_default_sources",
            "reference_requirement_allowlist",
        ):
            object.__setattr__(self, field_name, deep_freeze(getattr(self, field_name)))

    @property
    def images(self) -> tuple[LocalImageAttachment, ...]:
        return (self.source_image, *self.reference_images)

    def validation_context(self) -> AuditPlanValidationContext:
        return AuditPlanValidationContext(
            original_prompt=self.request.original_prompt,
            user_selection_sources=self.user_selection_sources,
            approved_standard_sources=self.approved_standard_sources,
            system_default_sources=self.system_default_sources,
            knowledge_candidate_ids=self.knowledge_candidate_ids,
            reference_ids=frozenset(item.manifest.image_id for item in self.reference_images),
            reference_requirement_allowlist=self.reference_requirement_allowlist,
            policy=self.request.policy,
        )


@dataclass(frozen=True, slots=True)
class AuditExecution:
    """A validated AuditPlan and its application-owned response provenance."""

    plan: AuditPlan
    raw_response_artifacts: tuple[ArtifactRecord, ...]
    prompt: RenderedVlmPrompt
    repaired: bool
    reconciliation: ObservationReconciliation | None = None


ClientContextFactory = Callable[[], AbstractContextManager[QwenClient]]
ServiceContextFactory = Callable[[], AbstractContextManager[object]]


class QwenAuditService:
    """Render, call, validate and retain one Qwen audit under owned lifecycles."""

    def __init__(
        self,
        *,
        paths: ProjectPaths,
        renderer: VlmPromptRenderer,
        client_context: ClientContextFactory,
        service_context: ServiceContextFactory | None = None,
        artifact_registry: ArtifactRegistry | None = None,
    ) -> None:
        self._paths = paths
        self._renderer = renderer
        self._client_context = client_context
        self._service_context = service_context or (lambda: nullcontext())
        self._artifacts = artifact_registry or ArtifactRegistry()
        self._active_lock = Lock()
        self._active_clients: dict[str, QwenClient] = {}

    def audit(self, invocation: AuditInvocation) -> AuditExecution:
        """Execute one bounded audit and stop its owned service on every path."""

        context = invocation.validation_context()
        prompt = self._renderer.render_audit(
            original_prompt=invocation.request.original_prompt,
            source_metadata={
                "source_image_id": invocation.request.source_image_id,
                "source_sha256": invocation.request.source_sha256,
                "source_size": invocation.request.source_size.model_dump(mode="json"),
            },
            user_selections=invocation.request.user_selections,
            knowledge_candidates=invocation.knowledge_candidates,
            images=tuple(item.manifest for item in invocation.images),
            policy_summary=invocation.request.policy.model_dump(mode="json"),
            audit_plan_json_schema=AuditPlan.model_json_schema(),
            enhanced_prompt=invocation.request.enhanced_prompt,
            reference_requirement_scope=invocation.reference_requirement_allowlist,
            trusted_requirement_ledger=(
                None
                if invocation.trusted_requirement_ledger is None
                else invocation.trusted_requirement_ledger.model_dump(
                    mode="json",
                    exclude={"planner_attempts"},
                )
            ),
        )
        try:
            with self._service_context(), self._client_context() as client:
                request_id = invocation.request.request_id
                with self._active_lock:
                    if request_id in self._active_clients:
                        raise AuditExecutionError("duplicate-active-audit")
                    self._active_clients[request_id] = client
                try:
                    result = client.request_validated(
                        prompt=prompt,
                        images=invocation.images,
                        owner_run_id=request_id,
                        validator=lambda payload: AuditPlan.validate_payload(
                            payload,
                            context=context,
                        ),
                        repair_renderer=self._renderer,
                        expected_schema=AuditPlan.model_json_schema(),
                        extra_call_budget=invocation.request.policy.max_extra_vlm_calls,
                    )
                finally:
                    with self._active_lock:
                        self._active_clients.pop(request_id, None)
        except QwenClientError as error:
            artifacts = self._persist_raw_responses_redacted(
                invocation.request,
                error.raw_responses,
            )
            raise AuditExecutionError(error.code, artifacts) from error
        artifacts = self._persist_raw_responses_redacted(
            invocation.request,
            result.raw_responses,
        )
        reconciliation = (
            None
            if invocation.trusted_requirement_ledger is None
            else reconcile_audit_plan(invocation.trusted_requirement_ledger, result.value)
        )
        return AuditExecution(
            plan=result.value,
            raw_response_artifacts=artifacts,
            prompt=prompt,
            repaired=result.repaired,
            reconciliation=reconciliation,
        )

    def cancel(self, request_id: str) -> None:
        """Interrupt only the HTTP client owned by one active audit request."""

        with self._active_lock:
            client = self._active_clients.get(request_id)
        if client is not None:
            client.close()

    def _persist_raw_responses_redacted(
        self,
        request: CorrectionRequest,
        responses: Sequence[OwnedRawResponse],
    ) -> tuple[ArtifactRecord, ...]:
        try:
            return self._persist_raw_responses(request, responses)
        except AuditExecutionError:
            raise
        except (ArtifactRegistrationError, OSError, ValueError) as error:
            raise AuditExecutionError("raw-response-persistence-failed") from error

    def _persist_raw_responses(
        self,
        request: CorrectionRequest,
        responses: Sequence[OwnedRawResponse],
    ) -> tuple[ArtifactRecord, ...]:
        run_directory = self._paths.resolve(
            request.output_dir,
            approved_directories={"runs"},
        )
        response_directory = run_directory / "vlm"
        response_directory.mkdir(parents=True, exist_ok=True)
        artifacts: list[ArtifactRecord] = []
        for index, response in enumerate(responses, start=1):
            if response.owner_run_id != request.request_id:
                raise AuditExecutionError("raw-response-owner-mismatch")
            digest = hashlib.sha256(response.content.encode("utf-8")).hexdigest()
            if digest != response.sha256:
                raise AuditExecutionError("raw-response-hash-mismatch")
            name = f"{response.stage}-{index:02d}-{digest[:16]}.txt"
            target = response_directory / name
            self._write_private_file_once(target, response.content.encode("utf-8"))
            relative = target.relative_to(self._paths.root).as_posix()
            artifact = ArtifactRecord(
                artifact_id=f"vlm-{digest[:24]}-{index}",
                owner_job_id=request.request_id,
                kind=ArtifactKind.AUDIT_RECORD,
                run_directory=request.output_dir,
                relative_path=relative,
                sha256=digest,
            )
            self._artifacts.register(artifact)
            artifacts.append(artifact)
        return tuple(artifacts)

    @staticmethod
    def _write_private_file_once(target: Path, content: bytes) -> None:
        content_digest = hashlib.sha256(content).hexdigest()
        if target.exists():
            if (
                target.is_file()
                and hashlib.sha256(target.read_bytes()).hexdigest() == content_digest
            ):
                return
            raise AuditExecutionError("raw-response-path-conflict")
        partial = target.with_name(f".{target.name}.{uuid4().hex}.part")
        descriptor: int | None = None
        try:
            descriptor = os.open(partial, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            with os.fdopen(descriptor, "wb", closefd=True) as handle:
                descriptor = None
                handle.write(content)
                handle.flush()
                os.fsync(handle.fileno())
            try:
                os.link(partial, target)
            except FileExistsError as error:
                raise AuditExecutionError("raw-response-path-conflict") from error
            descriptor = None
        finally:
            if descriptor is not None:
                os.close(descriptor)
            partial.unlink(missing_ok=True)


def managed_qwen_audit_service(
    resolved: ResolvedRuntimeSettings,
    *,
    renderer: VlmPromptRenderer | None = None,
    pool: QwenSupervisorPool | None = None,
    client_context_builder: ManagedClientContextBuilder | None = None,
    artifact_registry: ArtifactRegistry | None = None,
) -> QwenAuditService:
    """Compose audits with a client bound to the dynamically leased replica."""

    clients = ManagedQwenClientPool(
        resolved,
        pool=pool,
        client_context_builder=client_context_builder,
    )
    return QwenAuditService(
        paths=resolved.project_paths,
        renderer=renderer or VlmPromptRenderer(resolved.project_paths.root),
        client_context=clients.lease,
        artifact_registry=artifact_registry,
    )
