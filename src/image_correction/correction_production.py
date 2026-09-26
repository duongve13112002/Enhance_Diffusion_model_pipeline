"""Config-driven production composition for durable correction jobs."""

from __future__ import annotations

import hashlib
import json
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, cast
from urllib.parse import urlsplit

import uvicorn
from fastapi import FastAPI
from pydantic import BaseModel, ConfigDict

from image_correction.audit_service import AuditInvocation
from image_correction.candidate_coordinator import (
    CandidateCoordinator,
    CandidateExecutionContext,
    CandidateRouteCallbacks,
    candidate_routes_from_runtime,
    candidate_settings_from_runtime,
)
from image_correction.config import (
    MANAGED_ONLY_EDITOR_PROVIDER_IDS,
    SDXL_INPAINT_MODEL_ID,
    LocalEditorSettings,
    ResolvedRuntimeSettings,
    resolve_runtime_settings,
)
from image_correction.contracts import CorrectionRequest, CorrectionRequestV06
from image_correction.correction_composition import (
    CorrectionEditorRoute,
    ReviewedCorrectionComposer,
    TechnicalVerificationProfile,
    adapt_contract_editor,
    adapt_external_sam_executor,
    technical_profiles_from_runtime,
)
from image_correction.correction_gate import CorrectionGateInvocation
from image_correction.correction_jobs import CorrectionArtifactKind, CorrectionAuthorizationRecord
from image_correction.correction_jobs_api import (
    PlanReviewAuthorization,
    RequestAuthorizer,
    correction_jobs_app_from_runtime,
)
from image_correction.correction_pipeline import CorrectionPipelineResult, SourceGeometryBounds
from image_correction.correction_runtime import (
    CorrectionSubmission,
    DurableCorrectionRuntime,
    _planning_request,
    correction_settings_from_runtime,
    correction_store_from_runtime,
)
from image_correction.editor_client import (
    EditorExternalClient,
    EditorExternalClientConfig,
    editor_response_body_limit,
)
from image_correction.editor_contracts import (
    CanvasMode,
    EditorCapabilities,
    MaskTransport,
    ReferenceSupport,
)
from image_correction.external_openai_services import (
    ExternalServiceConfigurationError,
    openai_images_config_from_settings,
    openai_images_credential_provider,
)
from image_correction.flux2_editor import FLUX2_BACKEND_ID, FLUX2_MODEL_ID
from image_correction.gemini_correction_route import GeminiCorrectionRouteExecutor
from image_correction.gemini_editor import gemini_editor_capabilities_from_settings
from image_correction.managed_service_server import (
    ManagedServiceServerError,
    _load_editor_capabilities,
    _verified_evidence,
)
from image_correction.openai_images_correction_route import (
    OpenAIImagesCorrectionRouteExecutor,
)
from image_correction.openai_images_editor import (
    OpenAIImagesEditConfig,
    openai_images_capabilities_from_config,
)
from image_correction.outbound_tls import OutboundTlsError, resolve_ca_bundle
from image_correction.private_flux_evaluation import (
    FluxRouteError,
    load_flux_route_binding,
)
from image_correction.production_prompt_formats import build_verified_prompt_envelope
from image_correction.prompts import PromptRole
from image_correction.qwen21_editor import QWEN21_BACKEND_ID, QWEN21_MODEL_ID
from image_correction.qwen_client import LocalImageAttachment
from image_correction.requirement_planner import PlannerImage, RequirementPlanningInvocation
from image_correction.requirement_runtime import requirement_audit_runtime_from_settings
from image_correction.reviewed_authorizations import (
    ReviewedExecutionAuthorization,
    ReviewedExecutionRegistry,
    decode_reviewed_execution_authorization,
)
from image_correction.sam3_client import Sam3ExternalClient, Sam3ExternalClientConfig
from image_correction.secrets import SecretLoader
from image_correction.service_boundary import (
    ServiceBoundaryError,
    gateway_key_request_authorizer,
    load_inbound_security,
    wrap_inbound_app,
)
from image_correction.visual_composition import visual_pipeline_verifier_from_settings
from image_correction.vlm_prompts import ImageManifestEntry

# Protocol-bound: the correction API's liveness route stays reachable without the key.
CORRECTION_PUBLIC_PATHS = frozenset({"/health/live"})


class CorrectionProductionError(RuntimeError):
    """Configured correction composition is incomplete or unqualified."""


class CorrectionTrustedGatewayIntegrationRequiredError(CorrectionProductionError):
    """The selected profile requires a deployment-owned gateway authorizer."""


class _ExternalProjectEditorEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    schema_version: Literal["project_editor_capability_evidence_v1"]
    service_id: str
    base_url: str
    capabilities: EditorCapabilities


@dataclass(frozen=True, slots=True)
class CorrectionProductionComposition:
    """Durable app plus its trusted reviewed-authorization registration boundary."""

    app: FastAPI
    runtime: DurableCorrectionRuntime
    registry: ReviewedExecutionRegistry
    resolved: object
    route_capability_ids: dict[str, str]

    def register_reviewed_authorization(
        self,
        authorization: ReviewedExecutionAuthorization,
        *,
        idempotency_key: str,
        evaluated_at: datetime,
    ) -> tuple[object, bool]:
        """Register a trusted typed manifest against its exact destination rights."""

        settings = self.resolved.settings  # type: ignore[attr-defined]
        selected = settings.editor.services.get(authorization.service_id)
        expected_capability = self.route_capability_ids.get(authorization.service_id)
        if selected is None or expected_capability != authorization.capability_id:
            raise CorrectionProductionError("authorization editor route is not qualified")
        assets = self.runtime.load_request_assets(
            authorization.job_id,
            cloud_editor=settings.editor.route_uses_cloud_boundary(authorization.service_id),
            evaluated_at=evaluated_at,
        )
        return self.registry.register(
            authorization,
            idempotency_key=idempotency_key,
            destination_references=assets.references,
        )

    def import_reviewed_authorization(
        self,
        payload: bytes,
        *,
        idempotency_key: str,
        actor_id: str,
        job_id: str,
        evaluated_at: datetime,
    ) -> tuple[str, bool]:
        """Import one strict manifest through the running service's durable registry."""

        record, created = _import_reviewed_authorization(
            self.resolved,  # type: ignore[arg-type]
            self.runtime,
            self.registry,
            self.route_capability_ids,
            payload,
            idempotency_key=idempotency_key,
            actor_id=actor_id,
            job_id=job_id,
            evaluated_at=evaluated_at,
        )
        return record.authorization_id, created


class _RouteExecutor:
    def __init__(
        self,
        *,
        resolved: ResolvedRuntimeSettings,
        service_id: str,
        capabilities: EditorCapabilities,
        registry: ReviewedExecutionRegistry,
        technical_profile: TechnicalVerificationProfile,
    ) -> None:
        self._resolved = resolved
        self._service_id = service_id
        self._capabilities = capabilities
        self._registry = registry
        self._technical_profile = technical_profile
        self._source_geometry = _managed_source_geometry(resolved, service_id)
        self._lock = threading.Lock()
        self._cleanup: dict[str, Callable[[], None]] = {}

    def supports(self, job_id: str) -> bool:
        authorization = self._registry.for_job_route(job_id, self._service_id)
        capability_id = getattr(self._capabilities, "capability_id", None)
        return authorization is not None and authorization.capability_id == capability_id

    def execute(self, context: CandidateExecutionContext) -> CorrectionPipelineResult:
        authorization = self._registry.for_job_route(context.job_id, self._service_id)
        if (
            authorization is None
            or authorization.authorization_id != context.authorization_id
            or authorization.capability_id != context.capability_id
            or authorization.capability_id != getattr(self._capabilities, "capability_id", None)
        ):
            raise CorrectionProductionError("candidate authorization changed before execution")
        execution = self._resolved.settings.execution
        if (
            context.max_logical_calls != 1
            or context.retry_ambiguous_outcomes
            or context.max_safe_transport_attempts < 1
            or context.gpu_ids != execution.gpu_ids
            or context.max_gpu_workers != execution.max_gpu_workers
        ):
            raise CorrectionProductionError("candidate execution controls changed")
        remaining = context.deadline_monotonic - time.monotonic()
        support_remaining = context.support_deadline_monotonic - time.monotonic()
        if remaining <= 0 or support_remaining <= 0 or context.cancel_requested():
            raise CorrectionProductionError("candidate execution deadline is unavailable")
        cleanup_lock = threading.Lock()
        owned_cleanup: list[Callable[[], None]] = []
        cleaned = False

        def own(callback: Callable[[], None]) -> bool:
            with cleanup_lock:
                if not cleaned:
                    owned_cleanup.append(callback)
                    return True
            callback()
            return False

        def cleanup() -> None:
            nonlocal cleaned
            with cleanup_lock:
                if cleaned:
                    return
                cleaned = True
                callbacks = tuple(reversed(owned_cleanup))
                owned_cleanup.clear()
            first_error: Exception | None = None
            for callback in callbacks:
                try:
                    callback()
                except Exception as error:
                    if first_error is None:
                        first_error = error
            if first_error is not None:
                raise first_error

        with self._lock:
            if context.job_id in self._cleanup:
                raise CorrectionProductionError("candidate job already owns an editor request")
            self._cleanup[context.job_id] = cleanup
        try:
            editor = _editor_client(
                self._resolved,
                self._service_id,
                timeout_seconds=remaining,
            )
            if not own(editor.close):
                raise CorrectionProductionError("candidate execution was cancelled during setup")
            sam = _sam_client(self._resolved)
            if not own(sam.close):
                raise CorrectionProductionError("candidate execution was cancelled during setup")
            visual = visual_pipeline_verifier_from_settings(
                self._resolved,
                context=authorization.visual_context,
            )
            if not own(visual.close):
                raise CorrectionProductionError("candidate execution was cancelled during setup")
            composer = ReviewedCorrectionComposer(
                route_resolver=lambda capabilities: (
                    CorrectionEditorRoute(
                        capabilities=self._capabilities,
                        editor=adapt_contract_editor(editor.edit),
                        technical_profile=self._technical_profile,
                        visual_verifier=visual,
                        cancel_and_cleanup=editor.close,
                        source_geometry=self._source_geometry,
                    )
                    if capabilities == self._capabilities
                    else None
                ),
                sam_executor=adapt_external_sam_executor(sam.segment),
            )
            support_request = replace(
                authorization.support_request,
                sam_timeout_seconds=min(
                    authorization.support_request.sam_timeout_seconds,
                    support_remaining,
                ),
                deadline_monotonic=context.support_deadline_monotonic,
            )
            binding = composer.compose(
                context.authorization_id,
                support_request,
                external_cancel_requested=context.cancel_requested,
            )
            binding_cleanup = getattr(binding, "cancel_and_cleanup", None)
            if callable(binding_cleanup) and not own(binding_cleanup):
                raise CorrectionProductionError("candidate execution was cancelled during setup")
            return binding.runner(binding.work)
        finally:
            cleanup()
            with self._lock:
                self._cleanup.pop(context.job_id, None)

    def cancel_and_cleanup(self, job_id: str) -> None:
        with self._lock:
            cleanup = self._cleanup.get(job_id)
        if cleanup is not None:
            cleanup()


def _managed_source_geometry(
    resolved: ResolvedRuntimeSettings, service_id: str
) -> SourceGeometryBounds | None:
    """Return a managed route's configured source envelope; external routes own theirs.

    The same validated profile configures the managed editor service, so the correction
    service can reject an out-of-envelope source before the call and let the candidate
    policy advance. An external service's envelope is not described by this profile.
    """

    local = resolved.settings.editor.local_for_route(service_id)
    if local is None or local.deployment_mode != "managed_local":
        return None
    values = (
        local.source_min_side,
        local.source_max_side,
        local.source_max_pixels,
        local.source_size_multiple,
    )
    if any(value is None for value in values):
        raise CorrectionProductionError("managed editor route lacks source geometry bounds")
    assert local.source_min_side is not None
    assert local.source_max_side is not None
    assert local.source_max_pixels is not None
    assert local.source_size_multiple is not None
    return SourceGeometryBounds(
        min_side=local.source_min_side,
        max_side=local.source_max_side,
        max_pixels=local.source_max_pixels,
        size_multiple=local.source_size_multiple,
    )


def correction_production_from_settings(
    resolved: ResolvedRuntimeSettings,
    *,
    trusted_gateway_authorizer: RequestAuthorizer | None = None,
) -> CorrectionProductionComposition:
    """Build an inert configured service; model work starts only for accepted jobs."""

    settings = resolved.settings
    correction = settings.correction
    if correction is None or not correction.service.enabled:
        raise CorrectionProductionError("correction service is not enabled")
    if trusted_gateway_authorizer is None and correction.service.gateway_actor_id is not None:
        # The inbound key middleware sets this actor only after a constant-time key match
        # (R2 WP12-A1); without that middleware the authorizer refuses every request.
        trusted_gateway_authorizer = gateway_key_request_authorizer(
            correction.service.gateway_actor_id
        )
    if correction.service.trusted_gateway_required and trusted_gateway_authorizer is None:
        raise CorrectionTrustedGatewayIntegrationRequiredError(
            "trusted-gateway correction mode requires an injected authorizer"
        )
    for service_id in correction.candidate_policy.ordered_service_ids:
        selected = settings.editor.services[service_id]
        if selected.protocol == "project_editor_v1":
            # R2 WP12-A2 (QA P2-3, user decision 9): correction reaches every editor,
            # managed or external, only through a served Images Edit endpoint (an
            # ``openai_images_edit`` route); ``/v1/edit`` remains for editor-serve
            # qualification and smoke tools. Refused before any store is opened.
            raise CorrectionProductionError(
                "correction reaches an editor only through an Images Edit route"
            )
    store = correction_store_from_runtime(resolved)
    runtime_settings = correction_settings_from_runtime(resolved)
    registry = ReviewedExecutionRegistry(store, config_sha256=runtime_settings.config_sha256)
    technical = technical_profiles_from_runtime(resolved)
    callbacks: dict[str, CandidateRouteCallbacks] = {}
    capability_ids: dict[str, str] = {}
    for service_id in correction.candidate_policy.ordered_service_ids:
        selected = settings.editor.services[service_id]
        capabilities = _load_route_capabilities(resolved, service_id)
        capability_id = capabilities.capability_id
        executor: (
            _RouteExecutor | GeminiCorrectionRouteExecutor | OpenAIImagesCorrectionRouteExecutor
        )
        if selected.protocol == "openai_images_edit":
            images = settings.editor.openai_images_for_route(service_id)
            if images is None:
                raise CorrectionProductionError("OpenAI Images route lacks its endpoint settings")
            executor = OpenAIImagesCorrectionRouteExecutor(
                resolved=resolved,
                service_id=service_id,
                capabilities=capabilities,
                config=_openai_images_route_config(resolved, service_id),
                registry=registry,
                runtime_loader=lambda: runtime,
                technical_profile=technical[service_id],
                sam_client_factory=lambda: _sam_client(resolved),
                credential_provider=openai_images_credential_provider(resolved, images),
            )
        elif selected.protocol == "gemini_interactions":
            executor = GeminiCorrectionRouteExecutor(
                resolved=resolved,
                service_id=service_id,
                capabilities=capabilities,
                registry=registry,
                runtime_loader=lambda: runtime,
                technical_profile=technical[service_id],
                sam_client_factory=lambda: _sam_client(resolved),
            )
        else:
            executor = _RouteExecutor(
                resolved=resolved,
                service_id=service_id,
                capabilities=capabilities,
                registry=registry,
                technical_profile=technical[service_id],
            )
        callbacks[service_id] = CandidateRouteCallbacks(
            capability_id=capability_id,
            supports=executor.supports,
            execute=executor.execute,
            cancel_and_cleanup=executor.cancel_and_cleanup,
        )
        capability_ids[service_id] = capability_id
    candidates = CandidateCoordinator(
        store=store,
        routes=candidate_routes_from_runtime(resolved, callbacks),
        settings=candidate_settings_from_runtime(resolved),
    )
    runtime = DurableCorrectionRuntime(
        store=store,
        requirement_runtime=requirement_audit_runtime_from_settings(resolved),
        candidates=candidates,
        settings=runtime_settings,
    )

    def resolve_review(authorization_id: str, actor_id: str) -> PlanReviewAuthorization | None:
        authorization = registry.resolve(authorization_id, actor_id=actor_id)
        return (
            None
            if authorization is None
            else PlanReviewAuthorization(authorization_id=authorization.authorization_id)
        )

    def import_review(
        payload: bytes,
        idempotency_key: str,
        actor_id: str,
        job_id: str,
    ) -> tuple[str, bool]:
        record, created = _import_reviewed_authorization(
            resolved,
            runtime,
            registry,
            capability_ids,
            payload,
            idempotency_key=idempotency_key,
            actor_id=actor_id,
            job_id=job_id,
            evaluated_at=datetime.now(UTC),
        )
        return record.authorization_id, created

    app = correction_jobs_app_from_runtime(
        resolved=resolved,
        runtime=runtime,
        planning_factory=lambda submission, source: _planning_invocation(
            runtime,
            submission,
            source,
        ),
        review_resolver=resolve_review,
        review_importer=import_review,
        trusted_gateway_authorizer=trusted_gateway_authorizer,
    )
    return CorrectionProductionComposition(
        app=app,
        runtime=runtime,
        registry=registry,
        resolved=resolved,
        route_capability_ids=capability_ids,
    )


def _import_reviewed_authorization(
    resolved: ResolvedRuntimeSettings,
    runtime: DurableCorrectionRuntime,
    registry: ReviewedExecutionRegistry,
    route_capability_ids: dict[str, str],
    payload: bytes,
    *,
    idempotency_key: str,
    actor_id: str,
    job_id: str,
    evaluated_at: datetime,
) -> tuple[CorrectionAuthorizationRecord, bool]:
    authorization = decode_reviewed_execution_authorization(payload)
    if authorization.actor_id != actor_id or authorization.job_id != job_id:
        raise CorrectionProductionError(
            "reviewed authorization actor or job binding does not match the request"
        )
    settings = resolved.settings
    selected = settings.editor.services.get(authorization.service_id)
    expected_capability = route_capability_ids.get(authorization.service_id)
    if selected is None or expected_capability != authorization.capability_id:
        raise CorrectionProductionError("authorization editor route is not qualified")
    assets = runtime.load_request_assets(
        authorization.job_id,
        cloud_editor=settings.editor.route_uses_cloud_boundary(authorization.service_id),
        evaluated_at=evaluated_at,
    )
    return registry.import_manifest(
        payload,
        idempotency_key=idempotency_key,
        destination_references=assets.references,
    )


def serve_correction_jobs(
    resolved: ResolvedRuntimeSettings,
    *,
    trusted_gateway_authorizer: RequestAuthorizer | None = None,
    run_server: Callable[..., None] = uvicorn.run,
) -> None:
    """Run the configured durable correction API with the exact server boundary."""

    correction = resolved.settings.correction
    if correction is None:
        raise CorrectionProductionError("correction service is not configured")
    service = correction.service
    try:
        security = load_inbound_security(
            resolved.project_paths,
            inbound_api_key_file=service.inbound_api_key_file,
            tls=service.tls,
        )
    except ServiceBoundaryError as error:
        raise CorrectionProductionError(str(error)) from None
    composition = correction_production_from_settings(
        resolved,
        trusted_gateway_authorizer=trusted_gateway_authorizer,
    )
    run_server(
        wrap_inbound_app(
            composition.app,
            security,
            bearer=True,
            actor_id=service.gateway_actor_id,
            public_paths=CORRECTION_PUBLIC_PATHS,
        ),
        host=service.bind_host,
        port=service.port,
        workers=service.server_workers,
        backlog=service.server_backlog,
        limit_concurrency=service.max_concurrent_jobs + service.max_queue_jobs + 1,
        timeout_keep_alive=service.keep_alive_timeout_seconds,
        timeout_graceful_shutdown=int(service.graceful_shutdown_seconds),
        access_log=service.access_log_enabled,
        server_header=service.server_header_enabled,
        reload=False,
        factory=False,
        ws="none",
        # Always proxy_headers=False; proxy TLS mode wraps the app explicitly.
        **security.uvicorn_kwargs(),
    )


def correction_retention_plan(
    resolved: ResolvedRuntimeSettings,
    *,
    evaluated_at: datetime | None = None,
) -> tuple[str, ...]:
    """List expired terminal jobs for explicit operator-controlled archival."""

    return correction_store_from_runtime(resolved).retention_candidates(now=evaluated_at)


def _planning_invocation(
    runtime: DurableCorrectionRuntime,
    submission: CorrectionSubmission,
    source: bytes,
) -> CorrectionGateInvocation:
    request = submission.planning_request
    artifacts = runtime.store.artifacts_for_job(request.request_id)
    request_records = [item for item in artifacts if item.kind is CorrectionArtifactKind.REQUEST]
    if len(request_records) != 1:
        raise CorrectionProductionError("durable correction request artifact is ambiguous")
    try:
        raw_request = json.loads(runtime.store.read_artifact(request_records[0].artifact_id))
        if not isinstance(raw_request, dict):
            raise ValueError("durable correction request must be an object")
        stored_request = (
            CorrectionRequestV06.model_validate(raw_request)
            if raw_request.get("schema_version") == "0.6"
            else CorrectionRequest.model_validate(raw_request)
        )
        if _planning_request(stored_request) != request:
            raise ValueError("durable correction request differs from planning submission")
    except (TypeError, ValueError) as error:
        raise CorrectionProductionError("durable correction request is invalid") from error
    prompt_evidence = (
        stored_request.prompt_evidence if isinstance(stored_request, CorrectionRequestV06) else None
    )
    try:
        original = build_verified_prompt_envelope(
            request_id=request.request_id,
            role=PromptRole.ORIGINAL,
            raw_content=request.original_prompt,
            evidence=None if prompt_evidence is None else prompt_evidence.original,
        )
        enhanced = (
            None
            if request.enhanced_prompt is None
            else build_verified_prompt_envelope(
                request_id=request.request_id,
                role=PromptRole.ENHANCED,
                raw_content=request.enhanced_prompt,
                evidence=None if prompt_evidence is None else prompt_evidence.enhanced,
            )
        )
    except ValueError as error:
        raise CorrectionProductionError("durable prompt evidence failed verification") from error
    source_record = next(
        item for item in artifacts if item.kind is CorrectionArtifactKind.SOURCE_IMAGE
    )
    manifest = ImageManifestEntry(
        label="SOURCE",
        image_id=request.source_image_id,
        sha256=request.source_sha256,
        width=request.source_size.width,
        height=request.source_size.height,
    )
    planning = RequirementPlanningInvocation(
        request_id=request.request_id,
        allow_cloud=request.policy.allow_cloud,
        original_prompt=original,
        enhanced_prompt=enhanced,
        source_image=PlannerImage(
            image_id=request.source_image_id,
            sha256=request.source_sha256,
            media_type=cast(
                Literal["image/png", "image/jpeg", "image/webp"],
                source_record.media_type,
            ),
            width=request.source_size.width,
            height=request.source_size.height,
            data=source,
        ),
    )
    attachment = LocalImageAttachment(
        manifest,
        runtime.store.artifact_path(source_record.artifact_id),
    )
    return CorrectionGateInvocation(
        request=request,
        planning=planning,
        audit=AuditInvocation(request=request, source_image=attachment),
    )


def _load_route_capabilities(
    resolved: ResolvedRuntimeSettings,
    service_id: str,
) -> EditorCapabilities:
    settings = resolved.settings
    selected = settings.editor.services[service_id]
    if getattr(selected, "protocol", "project_editor_v1") == "openai_images_edit":
        config = _openai_images_route_config(resolved, service_id)
        capabilities = openai_images_capabilities_from_config(config)
        if capabilities.model_id != selected.model_id:
            raise CorrectionProductionError("OpenAI Images route capability identity changed")
        return capabilities
    if getattr(selected, "protocol", "project_editor_v1") == "gemini_interactions":
        mask_profile = getattr(selected, "gemini_mask_transport", None)
        if mask_profile is None:
            raise CorrectionProductionError(
                "configured correction route lacks a qualified production adapter"
            )
        report_path = selected.gemini_concurrency_evidence_path
        if report_path is not None:
            try:
                _, raw = _verified_evidence(
                    resolved,
                    selected,
                    "gemini_concurrency_evidence",
                    component_key=f"editor_route:{service_id}:gemini_concurrency_evidence",
                )
            except ManagedServiceServerError as error:
                raise CorrectionProductionError("Gemini concurrency evidence is invalid") from error
            if selected.gemini_concurrency_evidence_sha256 != hashlib.sha256(raw).hexdigest():
                raise CorrectionProductionError("Gemini concurrency evidence changed")
        try:
            capabilities = gemini_editor_capabilities_from_settings(
                resolved,
                mask_transport=cast(
                    Literal[MaskTransport.NONE, MaskTransport.VISUAL_HINT],
                    MaskTransport(mask_profile),
                ),
                concurrency_report_path=report_path,
            )
        except Exception as error:
            raise CorrectionProductionError("Gemini capability evidence is invalid") from error
        if (
            capabilities.model_id != selected.model_id
            or capabilities.provider_id != "gemini"
            or capabilities.mask_transport.value != selected.gemini_mask_transport
        ):
            raise CorrectionProductionError("Gemini capability identity changed")
        return capabilities
    route_lookup = getattr(settings.editor, "local_for_route", None)
    local = cast(
        LocalEditorSettings | None,
        route_lookup(service_id) if callable(route_lookup) else settings.editor.local,
    )
    if local is None:
        raise CorrectionProductionError("editor route has no exact local settings binding")
    backend = getattr(selected, "backend", "sdxl_inpainting")
    route_resolved = resolved
    if isinstance(resolved, ResolvedRuntimeSettings) and settings.editor.local is not local:
        route_settings = settings.model_copy(
            update={"editor": settings.editor.model_copy(update={"local": local})}
        )
        route_resolved = resolve_runtime_settings(route_settings, resolved.project_paths.root)
    if backend == "flux2_klein_native_mask":
        if not isinstance(route_resolved, ResolvedRuntimeSettings):
            raise CorrectionProductionError("FLUX requires exact resolved route settings")
        if selected.reference_evaluation_enabled:
            # Reference rights and transfer policy remain an open gate (docs/editors.md).
            raise CorrectionProductionError(
                "FLUX reference inputs are not approved for correction routing"
            )
        try:
            from .flux2_private_http import (
                FluxHttpError,
                validate_flux_http_report,
            )

            binding = load_flux_route_binding(route_resolved, service_id)
            validate_flux_http_report(route_resolved, binding)
            capabilities = binding.capabilities
        except (FluxRouteError, FluxHttpError) as error:
            raise CorrectionProductionError(
                "FLUX route evidence is unavailable or stale"
            ) from error
        expected_model_id = FLUX2_MODEL_ID
    elif backend == "qwen_image_2_1":
        if not isinstance(route_resolved, ResolvedRuntimeSettings):
            raise CorrectionProductionError("Qwen-Image requires exact resolved route settings")
        if selected.reference_evaluation_enabled:
            # Reference rights and transfer policy remain an open gate (docs/editors.md).
            raise CorrectionProductionError(
                "Qwen-Image reference inputs are not approved for correction routing"
            )
        from .qwen21_qualification import (
            Qwen21QualificationError,
            load_qwen21_route_binding,
            validate_qwen21_http_report,
        )

        try:
            qwen_binding = load_qwen21_route_binding(route_resolved, service_id)
            validate_qwen21_http_report(route_resolved, qwen_binding)
            capabilities = qwen_binding.capabilities
        except Qwen21QualificationError as error:
            raise CorrectionProductionError(
                "Qwen-Image route evidence is unavailable or stale"
            ) from error
        expected_model_id = QWEN21_MODEL_ID
    if backend == "external":
        capabilities = _load_external_route_capabilities(resolved, service_id)
        expected_model_id = selected.model_id
    elif backend not in {"flux2_klein_native_mask", "qwen_image_2_1"}:
        if local.service is None or selected.model_id != SDXL_INPAINT_MODEL_ID:
            raise CorrectionProductionError("SDXL route capability evidence is unavailable")
        try:
            capabilities = _load_editor_capabilities(route_resolved, local, local.service)
        except ManagedServiceServerError as error:
            raise CorrectionProductionError("editor qualification evidence is invalid") from error
        expected_model_id = selected.model_id
    if not isinstance(capabilities, EditorCapabilities):
        raise CorrectionProductionError("editor qualification capability is invalid")
    expected_backend = {
        "sdxl_inpainting": "sdxl_inpaint",
        "flux2_klein_native_mask": FLUX2_BACKEND_ID,
        "qwen_image_2_1": QWEN21_BACKEND_ID,
    }.get(backend)
    if isinstance(resolved, ResolvedRuntimeSettings) and (
        capabilities.model_id != expected_model_id
        or (expected_backend is not None and capabilities.backend_id != expected_backend)
        or (
            capabilities.max_concurrent_requests != 1
            and capabilities.max_concurrent_requests < local.max_concurrent_requests
        )
        or (backend == "external" and capabilities.max_concurrent_requests == 1)
    ):
        raise CorrectionProductionError("editor route capability identity or capacity differs")
    return capabilities


def _openai_images_route_config(
    resolved: ResolvedRuntimeSettings, service_id: str
) -> OpenAIImagesEditConfig:
    """Bind one ``openai_images_edit`` route to its hash-verified endpoint evidence."""

    if resolved.settings.editor.openai_images_for_route(service_id) is None:
        raise CorrectionProductionError("OpenAI Images route lacks its endpoint settings")
    try:
        return openai_images_config_from_settings(resolved, service_id)
    except (ExternalServiceConfigurationError, ValueError) as error:
        raise CorrectionProductionError(
            "OpenAI Images route evidence is unavailable or invalid"
        ) from error


def _load_external_route_capabilities(
    resolved: ResolvedRuntimeSettings, service_id: str
) -> EditorCapabilities:
    selected = resolved.settings.editor.services[service_id]
    configured = selected.capability_evidence_path
    digest = selected.capability_evidence_sha256
    if configured is None or digest is None:
        raise CorrectionProductionError("external editor capability evidence is unavailable")
    try:
        _, raw = _verified_evidence(
            resolved,
            selected,
            "capability_evidence",
            component_key=f"editor_route:{service_id}:external_evidence",
        )
        evidence = _ExternalProjectEditorEvidence.model_validate_json(raw)
    except (ManagedServiceServerError, ValueError) as error:
        raise CorrectionProductionError("external editor capability evidence is invalid") from error
    if (
        evidence.service_id != service_id
        or evidence.base_url != selected.base_url
        or evidence.capabilities.model_id != selected.model_id
        or evidence.capabilities.backend_id != selected.expected_backend_id
        or evidence.capabilities.provider_id != selected.expected_provider_id
        or evidence.capabilities.model_revision != selected.expected_model_revision
        or evidence.capabilities.runtime_revision != selected.expected_runtime_revision
    ):
        raise CorrectionProductionError("external editor capability identity differs")
    capabilities = evidence.capabilities
    if (
        capabilities.mask_transport is not MaskTransport.NATIVE_MASK
        or capabilities.reference_support is not ReferenceSupport.NONE
        or CanvasMode.SOURCE_SIZE not in capabilities.canvas_modes
        or capabilities.provider_id in MANAGED_ONLY_EDITOR_PROVIDER_IDS
    ):
        raise CorrectionProductionError("external editor capability exceeds client contract")
    return capabilities


def _authorization_value(
    resolved: ResolvedRuntimeSettings,
    configured: str | None,
) -> str | None:
    if configured is None:
        return None
    return SecretLoader(resolved.project_paths).load(configured).value


def _ca_bundle(resolved: ResolvedRuntimeSettings, configured: str | None) -> Path | None:
    """Resolve one downstream binding's CA bundle with a redacted composition error."""

    if configured is None:
        return None
    try:
        return resolve_ca_bundle(resolved.project_paths, configured)
    except OutboundTlsError as error:
        raise CorrectionProductionError(str(error)) from None


def _editor_client(
    resolved: ResolvedRuntimeSettings,
    service_id: str,
    *,
    timeout_seconds: float,
) -> EditorExternalClient:
    settings = resolved.settings
    selected = settings.editor.services[service_id]
    local = settings.editor.local_for_route(service_id)
    if local is None or selected.base_url is None:
        raise CorrectionProductionError("editor client settings are incomplete")
    loopback = urlsplit(selected.base_url).hostname in {"127.0.0.1", "::1"}
    return EditorExternalClient(
        EditorExternalClientConfig(
            base_url=selected.base_url,
            authorization_value=_authorization_value(resolved, selected.service_api_key_file),
            timeout_seconds=min(local.end_to_end_deadline_seconds, timeout_seconds),
            max_image_bytes=local.max_image_bytes,
            max_image_pixels=local.max_image_pixels,
            max_request_body_bytes=local.max_request_body_bytes,
            max_candidate_bytes=local.max_output_bytes,
            max_response_bytes=editor_response_body_limit(local.max_output_bytes),
            max_concurrent_requests=local.max_concurrent_requests,
            max_prompt_characters=local.max_prompt_characters,
            allow_loopback_http=loopback and not selected.allow_remote_endpoint,
            reference_contract_version=("0.2" if selected.reference_evaluation_enabled else "0.1"),
            reference_hard_limit=local.reference_hard_limit,
            max_total_reference_pixels=local.max_total_reference_pixels,
            tls_ca_bundle=_ca_bundle(resolved, selected.tls_ca_bundle_file),
        )
    )


def _sam_client(resolved: ResolvedRuntimeSettings) -> Sam3ExternalClient:
    segmentation = resolved.settings.require_segmentation()
    loopback = urlsplit(segmentation.base_url).hostname in {"127.0.0.1", "::1"}
    return Sam3ExternalClient(
        Sam3ExternalClientConfig(
            base_url=segmentation.base_url,
            authorization_value=_authorization_value(
                resolved,
                segmentation.service_api_key_file,
            ),
            timeout_seconds=segmentation.end_to_end_deadline_seconds,
            max_image_bytes=segmentation.max_image_bytes,
            max_image_pixels=segmentation.max_image_pixels,
            max_request_body_bytes=segmentation.max_request_body_bytes,
            max_response_bytes=segmentation.max_request_body_bytes,
            allow_loopback_http=loopback and not segmentation.allow_remote_endpoint,
            tls_ca_bundle=_ca_bundle(resolved, segmentation.tls_ca_bundle_file),
        )
    )


__all__ = [
    "CorrectionProductionComposition",
    "CorrectionProductionError",
    "CorrectionTrustedGatewayIntegrationRequiredError",
    "correction_production_from_settings",
    "correction_retention_plan",
    "serve_correction_jobs",
]
