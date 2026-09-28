"""Config-driven production composition for durable correction jobs."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, cast
from urllib.parse import urlsplit

import uvicorn
from fastapi import FastAPI
from pydantic import BaseModel, ConfigDict

from image_correction.audit_plan import AuditPlan
from image_correction.audit_service import AuditInvocation
from image_correction.candidate_coordinator import (
    CandidateCoordinator,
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
    technical_profiles_from_runtime,
)
from image_correction.correction_gate import CorrectionGateInvocation
from image_correction.correction_jobs import CorrectionArtifactKind, CorrectionAuthorizationRecord
from image_correction.correction_jobs_api import (
    PlanReviewAuthorization,
    RequestAuthorizer,
    correction_jobs_app_from_runtime,
)
from image_correction.correction_runtime import (
    CorrectionSubmission,
    DurableCorrectionRuntime,
    _planning_request,
    correction_settings_from_runtime,
    correction_store_from_runtime,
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
    openai_images_prompt_token_counter,
)
from image_correction.flux2_editor import FLUX2_BACKEND_ID, FLUX2_MODEL_ID
from image_correction.flux_prompt_preflight import compile_flux_plan_prompt
from image_correction.flux_prompt_tokens import FluxPromptTokenCounter, FluxPromptTokenizerError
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
from image_correction.reference_pipeline import BoundReferenceContext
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
from image_correction.vlm_prompts import ImageManifestEntry

# Protocol-bound: the correction API's liveness route stays reachable without the key.
CORRECTION_PUBLIC_PATHS = frozenset({"/health/live"})
# Protocol-bound: the editor route protocols durable correction can execute.
_CORRECTION_ROUTE_PROTOCOLS = frozenset({"openai_images_edit", "gemini_interactions"})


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
    flux_budget_routes: dict[str, tuple[FluxPromptTokenCounter, str, MaskTransport, int]] = field(
        default_factory=dict
    )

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
        if authorization.service_id in self.flux_budget_routes and not _flux_route_budget_fits(
            authorization.support_request.reviewed_plan.plan,
            authorization.service_id,
            assets.references,
            self.flux_budget_routes,
        ):
            raise CorrectionProductionError(
                "FLUX prompt budget is unsupported before authorization"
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
            flux_budget_routes=self.flux_budget_routes,
            idempotency_key=idempotency_key,
            actor_id=actor_id,
            job_id=job_id,
            evaluated_at=evaluated_at,
        )
        return record.authorization_id, created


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
        if selected.protocol not in _CORRECTION_ROUTE_PROTOCOLS:
            # R2 WP12-A2 (QA P2-3, user decision 9): correction reaches every editor,
            # managed or external, only through a served Images Edit endpoint (an
            # ``openai_images_edit`` route) or the evaluated Gemini route; ``/v1/edit``
            # remains for editor-serve qualification and smoke tools. Refused before
            # any store is opened, so no project-route executor exists (hardening P3-c).
            raise CorrectionProductionError(
                "correction reaches an editor only through an Images Edit route"
            )
    store = correction_store_from_runtime(resolved)
    runtime_settings = correction_settings_from_runtime(resolved)
    registry = ReviewedExecutionRegistry(store, config_sha256=runtime_settings.config_sha256)
    technical = technical_profiles_from_runtime(resolved)
    callbacks: dict[str, CandidateRouteCallbacks] = {}
    capability_ids: dict[str, str] = {}
    flux_budget_routes: dict[str, tuple[FluxPromptTokenCounter, str, MaskTransport, int]] = {}
    for service_id in correction.candidate_policy.ordered_service_ids:
        selected = settings.editor.services[service_id]
        capabilities = _load_route_capabilities(resolved, service_id)
        capability_id = capabilities.capability_id
        executor: GeminiCorrectionRouteExecutor | OpenAIImagesCorrectionRouteExecutor
        if selected.protocol == "openai_images_edit":
            images = settings.editor.openai_images_for_route(service_id)
            if images is None:
                raise CorrectionProductionError("OpenAI Images route lacks its endpoint settings")
            route_config = _openai_images_route_config(resolved, service_id)
            token_counter = _openai_images_token_counter(resolved, service_id)
            if route_config.prompt_projection in {
                "flux_correction_compact_v1",
                "flux_reference_compact_v1",
            }:
                if token_counter is None:
                    raise CorrectionProductionError("FLUX pre-review token counter is missing")
                flux_budget_routes[service_id] = (
                    token_counter,
                    route_config.prompt_projection,
                    MaskTransport.NATIVE_MASK
                    if route_config.mask_encoding != "none"
                    else MaskTransport.NONE,
                    route_config.max_prompt_characters,
                )
            executor = OpenAIImagesCorrectionRouteExecutor(
                resolved=resolved,
                service_id=service_id,
                capabilities=capabilities,
                config=route_config,
                registry=registry,
                runtime_loader=lambda: runtime,
                technical_profile=technical[service_id],
                sam_client_factory=lambda: _sam_client(resolved),
                credential_provider=openai_images_credential_provider(resolved, images),
                prompt_token_counter=token_counter,
            )
        else:
            # The refusal above admits only the two protocols this loop builds.
            executor = GeminiCorrectionRouteExecutor(
                resolved=resolved,
                service_id=service_id,
                capabilities=capabilities,
                registry=registry,
                runtime_loader=lambda: runtime,
                technical_profile=technical[service_id],
                sam_client_factory=lambda: _sam_client(resolved),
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

    def pre_review_check(plan: AuditPlan, invocation: CorrectionGateInvocation) -> bool:
        return _candidate_flux_budget_fits(
            plan,
            correction.candidate_policy.ordered_service_ids,
            lambda service_id: (
                runtime.load_request_assets(
                    invocation.request.request_id,
                    cloud_editor=settings.editor.route_uses_cloud_boundary(service_id),
                    evaluated_at=datetime.now(UTC),
                ).references
            ),
            flux_budget_routes,
        )

    runtime = DurableCorrectionRuntime(
        store=store,
        requirement_runtime=requirement_audit_runtime_from_settings(
            resolved,
            pre_review_check=pre_review_check if flux_budget_routes else None,
        ),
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
            flux_budget_routes=flux_budget_routes,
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
        flux_budget_routes=flux_budget_routes,
    )


def _import_reviewed_authorization(
    resolved: ResolvedRuntimeSettings,
    runtime: DurableCorrectionRuntime,
    registry: ReviewedExecutionRegistry,
    route_capability_ids: dict[str, str],
    payload: bytes,
    *,
    flux_budget_routes: dict[str, tuple[FluxPromptTokenCounter, str, MaskTransport, int]]
    | None = None,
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
    if (
        flux_budget_routes
        and authorization.service_id in flux_budget_routes
        and not _flux_route_budget_fits(
            authorization.support_request.reviewed_plan.plan,
            authorization.service_id,
            assets.references,
            flux_budget_routes,
        )
    ):
        raise CorrectionProductionError("FLUX prompt budget is unsupported before authorization")
    return registry.import_manifest(
        payload,
        idempotency_key=idempotency_key,
        destination_references=assets.references,
    )


def _flux_route_budget_fits(
    plan: AuditPlan,
    service_id: str,
    references: BoundReferenceContext,
    routes: dict[str, tuple[FluxPromptTokenCounter, str, MaskTransport, int]],
) -> bool:
    route = routes.get(service_id)
    if route is None:
        return True
    counter, projection, mask_transport, max_prompt_characters = route
    try:
        prompt = compile_flux_plan_prompt(
            plan,
            projection=projection,
            mask_transport=mask_transport,
            references=references,
        )
        return len(prompt) <= max_prompt_characters and counter.fits(prompt)
    except (TypeError, ValueError, FluxPromptTokenizerError):
        return False


def _candidate_flux_budget_fits(
    plan: AuditPlan,
    service_ids: tuple[str, ...],
    references_for_service: Callable[[str], BoundReferenceContext],
    routes: dict[str, tuple[FluxPromptTokenCounter, str, MaskTransport, int]],
) -> bool:
    """Allow review when one candidate can fit; registration checks its chosen route."""

    for service_id in service_ids:
        if service_id not in routes:
            return True
        try:
            if _flux_route_budget_fits(
                plan, service_id, references_for_service(service_id), routes
            ):
                return True
        except Exception:
            continue
    return False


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


def _openai_images_token_counter(
    resolved: ResolvedRuntimeSettings, service_id: str
) -> FluxPromptTokenCounter | None:
    """Load an external FLUX route's approved prompt token counter (decision 64)."""

    try:
        return openai_images_prompt_token_counter(resolved, service_id)
    except ExternalServiceConfigurationError as error:
        raise CorrectionProductionError(
            "the FLUX.2 Klein prompt tokenizer of an Images Edit route is not set up"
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
