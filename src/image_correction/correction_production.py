"""Config-driven production composition for durable correction jobs."""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Literal, cast
from urllib.parse import urlsplit

from fastapi import FastAPI
from pydantic import BaseModel, ConfigDict

from image_correction.audit_plan import AuditPlan
from image_correction.audit_service import AuditInvocation
from image_correction.automatic_add_review_page import observe_terminal_job
from image_correction.automatic_review import AutomaticAuthorizationResult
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
    outbound_ca_forbidden_secret_root,
    project_service_secret_loader,
    resolve_runtime_settings,
)
from image_correction.contracts import (
    CorrectionRequest,
    CorrectionRequestV06,
    ExtraVlmCallsUnresolvedError,
    ImageSize,
)
from image_correction.correction_composition import (
    technical_profiles_from_runtime,
)
from image_correction.correction_gate import CorrectionGateInvocation, PromptPreflightEvidence
from image_correction.correction_jobs import CorrectionArtifactKind, CorrectionAuthorizationRecord
from image_correction.correction_jobs_api import (
    PlanReviewAuthorization,
    RequestAuthorizer,
    correction_jobs_app_from_runtime,
)
from image_correction.correction_runtime import (
    CorrectionRuntimeError,
    CorrectionSubmission,
    DurableCorrectionRuntime,
    _planning_request,
    correction_settings_from_runtime,
    correction_store_from_runtime,
)
from image_correction.csv_glossary import CompiledGlossary, require_optional_compiled_glossary
from image_correction.deterministic_composite import sent_geometry
from image_correction.editor_contracts import (
    CanvasMode,
    EditorCapabilities,
    MaskTransport,
    ReferenceSupport,
    RewrittenIntent,
)
from image_correction.editor_package_identity import (
    PackageIdentityError,
    configured_package_identity,
)
from image_correction.external_openai_services import (
    ExternalServiceConfigurationError,
    openai_images_config_from_settings,
    openai_images_credential_provider,
    openai_images_prompt_token_counter,
)
from image_correction.flux2_editor import FLUX2_BACKEND_ID
from image_correction.flux_prompt_preflight import compile_flux_plan_prompt
from image_correction.flux_prompt_tokens import FluxPromptTokenCounter, FluxPromptTokenizerError
from image_correction.gemini_correction_route import GeminiCorrectionRouteExecutor
from image_correction.gemini_editor import gemini_editor_capabilities_from_settings
from image_correction.image_headers import read_encoded_image_header
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded, validate_json_bounded
from image_correction.managed_service_server import (
    ManagedServiceServerError,
    _load_editor_capabilities,
    _verified_evidence,
)
from image_correction.merged_vlm_service import MergedTarget
from image_correction.named_edit_verification import bind_edit_audit_slot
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
from image_correction.qwen21_editor import QWEN21_BACKEND_ID
from image_correction.qwen_client import LocalImageAttachment
from image_correction.qwen_prompt_tokens import (
    QwenPromptCounter,
    QwenPromptError,
    prompt_sizing_plan,
    reference_floor_size,
)
from image_correction.reference_pipeline import BoundReferenceContext, InputRefusalCode
from image_correction.reference_prompt_compiler import ReferencePromptError
from image_correction.region_replan import RegionReplanHook, RegionVerdict
from image_correction.requirement_planner import (
    PlannerImage,
    RequirementPlanningInvocation,
    provider_failure_detail,
)
from image_correction.requirement_runtime import (
    RequirementAuditRuntime,
    requirement_audit_runtime_from_settings,
)
from image_correction.reviewed_authorizations import (
    ReviewedExecutionAuthorization,
    ReviewedExecutionRegistry,
    decode_reviewed_execution_authorization,
)
from image_correction.sam3_client import Sam3ExternalClient, Sam3ExternalClientConfig
from image_correction.sam3_contracts import SamResponse, SamWorkItem
from image_correction.service_boundary import (
    ServiceBoundaryError,
    gateway_key_request_authorizer,
    load_inbound_security,
    wrap_inbound_app,
)
from image_correction.service_drain import draining_runner
from image_correction.service_signal_front import SignalPolicy
from image_correction.support_assembly import (
    ReferenceImageEvidence,
    SamSupportExecutor,
    SupportAssemblyRequest,
)
from image_correction.user_mask import USER_MASK_EDITOR_UNSUPPORTED, order_routes_for_user_mask
from image_correction.vlm_prompts import ImageManifestEntry
from image_correction.wait_limits import bounded_int32, bounded_wait

from .owned_service_events import LISTENER_SERVER_WORKERS, run_listener

if TYPE_CHECKING:
    from image_correction.auto_reference_negation_judge import NegationJudgeCallable
    from image_correction.correction_review_operator import CountSelector
    from image_correction.count_route_reading import CountRouteReader
    from image_correction.count_source_counter import SourceCounter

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
class _QwenRouteBudget:
    counter: QwenPromptCounter
    max_prompt_characters: int
    max_resolution: int | None
    size_multiple: int
    max_reference_images: int
    # R3-A1: the route's configured image tag convention for the indexed Qwen prompt.
    reference_tag_style: str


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
    qwen_budget_routes: dict[str, _QwenRouteBudget] = field(default_factory=dict)
    # The operator paths' second reader (T-LANG-MODEL-FIRST): the profile's configured VLM through
    # the existing negation judge; None when ``reviewed_second_reader.mode`` is ``off``.
    second_reader: NegationJudgeCallable | None = field(default=None, repr=False)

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
        try:
            glossary = _resolved_glossary(self.resolved)
            if authorization.service_id in self.flux_budget_routes and not _flux_route_budget_fits(
                authorization.support_request.reviewed_plan.plan,
                authorization.service_id,
                assets.references,
                self.flux_budget_routes,
                glossary=glossary,
            ):
                raise CorrectionProductionError(
                    "FLUX prompt budget is unsupported before authorization"
                )
            if authorization.service_id in self.qwen_budget_routes and not _qwen_route_budget_fits(
                authorization.support_request.reviewed_plan.plan,
                assets.request.source_size,
                self.qwen_budget_routes[authorization.service_id],
                assets.references,
                authorization.support_request,
                glossary=glossary,
            ):
                raise CorrectionProductionError(
                    _qwen_budget_refusal(
                        authorization.support_request.reviewed_plan.plan,
                        self.qwen_budget_routes[authorization.service_id],
                    )
                )
        except ReferencePromptError as error:
            raise CorrectionProductionError(error.code) from None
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
            qwen_budget_routes=self.qwen_budget_routes,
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
    if getattr(settings, "loopback_test_security", None) is not None:
        # B3 external routes must consume TLS reports even when diagnostic-only.
        # This does not make capacity-one evidence eligible for the candidate policy.
        for service_id, route in settings.editor.services.items():
            if route.protocol == "openai_images_edit":
                _openai_images_route_config(resolved, service_id)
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
    for service_id in correction.candidate_policy.route_chain:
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
    registry = ReviewedExecutionRegistry(
        store, config_sha256=runtime_settings.config_sha256, resolved=resolved
    )
    technical = technical_profiles_from_runtime(resolved)
    callbacks: dict[str, CandidateRouteCallbacks] = {}
    capability_ids: dict[str, str] = {}
    flux_budget_routes: dict[str, tuple[FluxPromptTokenCounter, str, MaskTransport, int]] = {}
    qwen_budget_routes: dict[str, _QwenRouteBudget] = {}
    for service_id in correction.candidate_policy.route_chain:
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
                "flux_reference_compact_v2",
            }:
                if not isinstance(token_counter, FluxPromptTokenCounter):
                    raise CorrectionProductionError("FLUX pre-review token counter is missing")
                flux_budget_routes[service_id] = (
                    token_counter,
                    route_config.prompt_projection,
                    MaskTransport.NATIVE_MASK
                    if route_config.mask_encoding != "none"
                    else MaskTransport.NONE,
                    route_config.max_prompt_characters,
                )
            if getattr(route_config, "model_variant", None) == "qwen-image-2.1":
                if not isinstance(token_counter, QwenPromptCounter):
                    raise CorrectionProductionError("Qwen pre-review prompt counter is missing")
                preservation = correction.preservation[service_id]
                if route_config.reference_tag_style is None:
                    raise CorrectionProductionError("Qwen route lacks its reference tag style")
                qwen_budget_routes[service_id] = _QwenRouteBudget(
                    token_counter,
                    route_config.max_prompt_characters,
                    preservation.max_resolution,
                    route_config.source_size_multiple,
                    route_config.max_reference_images,
                    route_config.reference_tag_style,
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
            supports_pixel_exact=capabilities.supports_pixel_exact,
            # The same qualified capability the operator reads (``_load_route_capabilities``).
            mask_free=capabilities.mask_transport is MaskTransport.NONE,
            soft_mask=capabilities.mask_transport is MaskTransport.VISUAL_HINT,
        )
        capability_ids[service_id] = capability_id
    candidates = CandidateCoordinator(
        store=store,
        routes=candidate_routes_from_runtime(resolved, callbacks),
        settings=candidate_settings_from_runtime(resolved),
        count_reader=_count_route_reader(resolved),
        # Shadow and enforce (decision 840) both need the job-owned reader lifecycle.
        observe_source_marks=correction.source_marks.mode != "off",
    )

    glossary = _resolved_glossary(resolved)

    def pre_review_check(
        plan: AuditPlan, invocation: CorrectionGateInvocation
    ) -> bool | str | PromptPreflightEvidence:
        input_refusal: InputRefusalCode | None = None
        compiler_refusal: str | None = None
        # The first budget refusal in route order: a FLUX measurement or the fixed Qwen code.
        budget_refusal: PromptPreflightEvidence | str | None = None
        for route_id in correction.candidate_policy.route_chain:
            if route_id not in flux_budget_routes and route_id not in qwen_budget_routes:
                return True
            try:
                assets = runtime.load_request_assets(
                    invocation.request.request_id,
                    cloud_editor=settings.editor.route_uses_cloud_boundary(route_id),
                    evaluated_at=datetime.now(UTC),
                )
                if route_id in flux_budget_routes:
                    measured = _flux_route_budget_measure(
                        plan, route_id, assets.references, flux_budget_routes, glossary=glossary
                    )
                    if measured is None:
                        return True
                    if budget_refusal is None:
                        budget_refusal = measured
                if route_id in qwen_budget_routes:
                    if _qwen_route_budget_fits(
                        plan,
                        assets.request.source_size,
                        qwen_budget_routes[route_id],
                        assets.references,
                        glossary=glossary,
                    ):
                        return True
                    if budget_refusal is None:
                        budget_refusal = "qwen_prompt_budget_unsupported"
            # CorrectionRuntimeError is the loader's documented refusal for this route's
            # inputs (cloud disallowed by policy, unusable reference bundle, binding
            # deadline, ambiguous or invalid recovery artifacts), so the next route is
            # tried and an all-refused job stays blocked. Programming errors propagate.
            except CorrectionRuntimeError as error:
                # Keep the first input refusal in route order. Only fixed codes enter
                # the public outcome; exception text and causes remain private.
                if input_refusal is None:
                    input_refusal = (
                        error.reason_code
                        if isinstance(error.reason_code, InputRefusalCode)
                        else InputRefusalCode.CORRECTION_RUNTIME_REFUSED
                    )
                continue
            except ReferencePromptError as error:
                if compiler_refusal is None:
                    compiler_refusal = error.code
                continue
            except (TypeError, ValueError, FluxPromptTokenizerError) as error:
                # A raised error is not a budget failure: a FLUX route reports it as its own
                # outcome with the error class; a Qwen route keeps its fixed budget code.
                if budget_refusal is None:
                    budget_refusal = (
                        PromptPreflightEvidence(
                            outcome="compile_failed",
                            route_id=route_id,
                            error_class=provider_failure_detail(error).partition(":")[0],
                        )
                        if route_id in flux_budget_routes
                        else "qwen_prompt_budget_unsupported"
                    )
                continue
        # Non-budget refusals are never masked by another route's prompt budget
        # (R3-RESID): report the first compiler refusal, then the first input refusal.
        # Route traversal still gives a fitting route priority.
        if compiler_refusal is not None:
            return compiler_refusal
        if input_refusal is not None:
            return input_refusal.value
        if budget_refusal is not None:
            return budget_refusal
        return "qwen_prompt_budget_unsupported" if qwen_budget_routes else False

    def rewrite_fit_check(
        plan: AuditPlan, invocation: CorrectionGateInvocation, intent: RewrittenIntent
    ) -> bool:
        """R3-MERGED-VLM M3b: the plan plus the edit rewrite fits EVERY guarded route.

        The rewrite is sent on whichever route of the chain runs, so a drop is cheaper than a
        later refusal: one route that does not fit, cannot be checked or refuses the input
        withdraws the rewrite and the plan's own instruction stands. A route without a prompt
        budget (Gemini) needs no count, and SDXL never receives a rewrite.
        """

        for route_id in correction.candidate_policy.route_chain:
            if route_id not in flux_budget_routes and route_id not in qwen_budget_routes:
                continue
            assets = runtime.load_request_assets(
                invocation.request.request_id,
                cloud_editor=settings.editor.route_uses_cloud_boundary(route_id),
                evaluated_at=datetime.now(UTC),
            )
            if route_id in flux_budget_routes and not _flux_route_budget_fits(
                plan,
                route_id,
                assets.references,
                flux_budget_routes,
                intent,
                glossary=glossary,
            ):
                return False
            if route_id in qwen_budget_routes and not _qwen_route_budget_fits(
                plan,
                assets.request.source_size,
                qwen_budget_routes[route_id],
                assets.references,
                None,
                intent,
                glossary=glossary,
            ):
                return False
        return True

    requirement_runtime = requirement_audit_runtime_from_settings(
        resolved,
        pre_review_check=pre_review_check if flux_budget_routes or qwen_budget_routes else None,
        region_replan=_region_replan_hook(resolved, lambda: runtime),
        rewrite_fit_check=rewrite_fit_check if flux_budget_routes or qwen_budget_routes else None,
        merged_target=_merged_edit_target(resolved, flux_budget_routes, qwen_budget_routes),
    )
    source_counter = _source_counter(resolved)
    from image_correction.requirement_runtime import configured_store_transfer_policy

    runtime = DurableCorrectionRuntime(
        store=store,
        requirement_runtime=requirement_runtime,
        candidates=candidates,
        settings=runtime_settings,
        transfer_reader_policy=configured_store_transfer_policy(resolved, index=False),
        named_edit_runtime=resolved if settings.named_edit_verification is not None else None,
        placement_publisher=lambda job, outcome: _publish_pending_placement(
            resolved, runtime, job, outcome, capability_ids
        ),
        automatic_authorizer=lambda job: _automatic_authorization(
            composition, job.job_id, requirement_runtime, source_counter
        ),
        automatic_placement_acceptor=(
            lambda job, outcome: _accept_automatic_placement(
                resolved,
                runtime,
                registry,
                runtime_settings.config_sha256,
                capability_ids,
                job,
                outcome,
            )
        )
        if _automatic_add_enabled(resolved)
        else None,
        automatic_placement_replanner=(
            lambda job: _replan_automatic_placement(
                resolved,
                runtime,
                registry,
                requirement_runtime,
                runtime_settings.config_sha256,
                capability_ids,
                job,
            )
        )
        if _replans_automatic_placement(resolved)
        else None,
        terminal_observer=(
            lambda job: observe_terminal_job(
                store=store,
                resolved=resolved,
                job=job,
                load_request=lambda job_id: (
                    runtime.load_request_assets(
                        job_id, cloud_editor=False, evaluated_at=job.updated_at
                    ).request
                ),
            )
        )
        if _automatic_add_enabled(resolved)
        else None,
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
            qwen_budget_routes=qwen_budget_routes,
            idempotency_key=idempotency_key,
            actor_id=actor_id,
            job_id=job_id,
            evaluated_at=datetime.now(UTC),
        )
        return record.authorization_id, created

    def preview_support(payload: bytes, actor_id: str, job_id: str) -> dict[str, object]:
        return _preview_support_from_packet(composition, payload, actor_id, job_id)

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
        support_preview=preview_support,
        config_sha256=runtime_settings.config_sha256,
    )
    apply_production_app_extensions(
        ProductionAppContext(
            app=app,
            resolved=resolved,
            requirement_runtime=requirement_runtime,
            config_sha256=runtime_settings.config_sha256,
            trusted_gateway_authorizer=trusted_gateway_authorizer,
        )
    )
    composition = CorrectionProductionComposition(
        app=app,
        runtime=runtime,
        registry=registry,
        resolved=resolved,
        route_capability_ids=capability_ids,
        flux_budget_routes=flux_budget_routes,
        qwen_budget_routes=qwen_budget_routes,
        second_reader=requirement_runtime.second_reader,
    )
    return composition


@dataclass(frozen=True, slots=True)
class ProductionAppContext:
    """What an app extension may add routes to: the durable app and its shared collaborators."""

    app: FastAPI
    resolved: ResolvedRuntimeSettings
    requirement_runtime: RequirementAuditRuntime
    config_sha256: str
    trusted_gateway_authorizer: RequestAuthorizer | None


type ProductionAppExtension = Callable[[ProductionAppContext], None]

# Protocol-bound extension names. The generation pipeline is mounted by an extension that its
# own entry module registers, so the qualified evidence scopes (which contain this module) do
# not import the pipeline (an import would change the implementation hashes of qualified routes).
GENERATION_PIPELINE_EXTENSION = "generation_pipeline"
_APP_EXTENSIONS: dict[str, ProductionAppExtension] = {}


def register_production_app_extension(name: str, extension: ProductionAppExtension) -> None:
    """Register (or replace) the extension called with every composed production app."""

    _APP_EXTENSIONS[name] = extension


def apply_production_app_extensions(context: ProductionAppContext) -> None:
    """Run the registered extensions; an enabled generation pipeline without its extension
    is a setup error, never a silently missing route set."""

    pipeline = context.resolved.settings.generation_pipeline
    if (
        pipeline is not None
        and pipeline.enabled
        and GENERATION_PIPELINE_EXTENSION not in _APP_EXTENSIONS
    ):
        raise CorrectionProductionError("generation_entry_not_loaded")
    for name in sorted(_APP_EXTENSIONS):
        _APP_EXTENSIONS[name](context)


def _count_route_reader(resolved: ResolvedRuntimeSettings) -> CountRouteReader | None:
    """R-256: the reader of an attesting ``claude``, ``gemini``, ``sam`` or ``agreement`` route,
    else ``None`` (route ``vlm`` reads in the job's own verification).

    Inert until a job reads (no credential, no model start, no request). An agreement
    reads with its non-vlm members' readers, in member order.
    """

    block = resolved.settings.count_verification
    if block is None or block.use != "attest" or block.route in ("vlm", "none"):
        return None
    from image_correction.count_route_reading import AgreementCountRouteReader

    try:
        if block.route == "agreement":
            members = [_member_reader(resolved, kind) for kind in block.counters() if kind != "vlm"]
            return AgreementCountRouteReader(members)
        return _member_reader(resolved, block.route)
    except ValueError as error:
        raise CorrectionProductionError(
            f"{block.route} count route is not composable: {error}"
        ) from None


def _member_reader(resolved: ResolvedRuntimeSettings, kind: str) -> CountRouteReader:
    """One counter's production reader (``claude``, ``gemini`` or ``sam``); ``ValueError``
    otherwise."""

    if kind == "claude":
        from image_correction.claude_count_route import claude_count_reader_from_settings
        from image_correction.count_route_reading import ClaudeCountRouteReader

        def unbound_job(_request: object) -> str:
            raise CorrectionProductionError("count route readings name their job explicitly")

        # Production readings name their job directly (``verify_for_job``).
        return ClaudeCountRouteReader(
            claude_count_reader_from_settings(resolved, job_id_of=unbound_job)
        )
    if kind == "gemini":
        # Lazy: the Gemini provider imports the SDK, so only a gemini route pays for it.
        from image_correction.count_route_reading import GeminiCountRouteReader
        from image_correction.gemini_count_route import gemini_count_reader_from_settings

        def unbound_gemini_job(_request: object) -> str:
            raise CorrectionProductionError("count route readings name their job explicitly")

        return GeminiCountRouteReader(
            gemini_count_reader_from_settings(resolved, job_id_of=unbound_gemini_job)
        )
    if kind == "sam":
        from image_correction.count_qualification import (
            CountQualificationError,
            sam_count_identity,
            sam_route_identity,
        )
        from image_correction.count_route_reading import SamCountRouteReader
        from image_correction.count_source_counter import sam_concept_client
        from image_correction.vlm_selection import identity_digest

        sam = (
            None
            if resolved.settings.count_verification is None
            else (resolved.settings.count_verification.sam)
        )
        if sam is None or sam.concept_timeout_seconds is None or sam.concept_provider_id is None:
            raise ValueError(
                "count_verification.sam with concept_timeout_seconds and concept_provider_id "
                "is required"
            )
        concept_client: Callable[[], AbstractContextManager[Any]]
        try:
            identity = sam_count_identity(resolved.settings)
            route = sam_route_identity(resolved.settings)
            translator = identity_digest(route["concept"]["translator"])
            # Decision 555 (1B): a cloud translator is named by provider and model in the route
            # identity (the loader refuses ``use: attest`` until a report binds it). The factory is
            # the one method B's source counter uses as well (G2j).
            concept_client = sam_concept_client(resolved)
        except CountQualificationError as error:
            raise ValueError(str(error)) from None
        return SamCountRouteReader(
            identity=identity,
            translator_sha256=translator,
            # The configured segmentation service, one client per request (SAM on demand).
            executor=_support_preview_executor(resolved),
            concept_client=concept_client,
            timeout_seconds=float(sam.timeout_seconds),
            concept_timeout_seconds=float(sam.concept_timeout_seconds),
            # The copy guard (decisions 333(2), 339(2)); the route identity binds the same
            # value, so a qualified report is used only with the distance it was judged at.
            verbatim_languages=frozenset(sam.verbatim_languages),
        )
    raise ValueError(f"count counter {kind} has no production reader")


def _source_counter(resolved: ResolvedRuntimeSettings) -> SourceCounter | None:
    """Decision 317(3): method B's vlm or claude SOURCE counter under ``use: attest``."""

    from image_correction.count_qualification import CountQualificationError
    from image_correction.count_source_counter import source_counter_from_settings

    try:
        return source_counter_from_settings(resolved)
    except (CountQualificationError, ValueError) as error:
        raise CorrectionProductionError(f"source counter is not composable: {error}") from None


def _preview_support_from_packet(
    composition: CorrectionProductionComposition, payload: bytes, actor_id: str, job_id: str
) -> dict[str, object]:
    """Production API preview boundary, shared with CPU contract tests."""
    from .correction_review_operator import parse_support_preview_request, preview_reviewed_support

    resolved = composition.resolved
    if not isinstance(resolved, ResolvedRuntimeSettings) or resolved.settings.correction is None:
        raise ValueError("support preview configuration is unavailable")
    max_bytes = resolved.settings.correction.service.max_metadata_bytes
    packet = parse_support_preview_request(payload, max_bytes=max_bytes)
    if packet.actor_id != actor_id or packet.job_id != job_id:
        raise ValueError("support preview ownership differs")
    return preview_reviewed_support(
        composition,
        packet,
        evaluated_at=datetime.now(UTC),
        sam_executor=_support_preview_executor(resolved),
    )


def _automatic_authorization(
    composition: CorrectionProductionComposition,
    job_id: str,
    requirement_runtime: RequirementAuditRuntime | None = None,
    source_counter: SourceCounter | None = None,
) -> AutomaticAuthorizationResult:
    """Production automatic-mode mint, shared with CPU contract tests (PM rule 2).

    ``source_counter`` is method B's vlm or claude SOURCE counter (``_source_counter``,
    composed once with the runtime); without it such a counter records nothing.
    """
    from .correction_review_operator import register_automatic_plan

    resolved = composition.resolved
    if not isinstance(resolved, ResolvedRuntimeSettings):
        raise CorrectionProductionError("automatic authorization settings are unavailable")
    return register_automatic_plan(
        composition,
        job_id,
        evaluated_at=datetime.now(UTC),
        sam_executor=_support_preview_executor(resolved),
        count_selector=(
            None
            if requirement_runtime is None or not _count_removal_enabled(resolved)
            else _count_selector(composition.runtime, requirement_runtime, job_id)
        ),
        source_counter=source_counter,
    )


def _count_removal_enabled(resolved: ResolvedRuntimeSettings) -> bool:
    correction = resolved.settings.correction
    settings = None if correction is None else correction.review.automatic_count_removal
    return settings is not None and settings.enabled


def _spent_audit_calls(store: Any, job_id: str) -> int:
    """Audit slots already consumed during planning for ``job_id``."""
    planning = [
        item
        for item in store.artifacts_for_job(job_id)
        if item.kind is CorrectionArtifactKind.PLANNING_EVIDENCE
    ]
    if len(planning) != 1:
        return 2
    try:
        payload = loads_bounded(
            store.read_artifact(planning[0].artifact_id), max_depth=MAX_STORED_JSON_DEPTH
        )
    except (ValueError, UnicodeDecodeError, RecursionError):
        return 2
    if not isinstance(payload, dict):
        return 2
    bundle = payload.get("review_bundle")
    receipt = bundle.get("audit_receipt") if isinstance(bundle, dict) else None
    calls = receipt.get("calls") if isinstance(receipt, dict) else None
    base_calls = len(calls) if isinstance(calls, list) and calls else 2
    replan = payload.get("region_replan")
    attempts = replan.get("attempts") if isinstance(replan, dict) else None
    replan_calls = (
        sum(
            1
            for item in attempts
            if isinstance(item, dict) and type(item.get("index")) is int and item["index"] > 0
        )
        if isinstance(attempts, list)
        else 0
    )
    return base_calls + replan_calls


def _count_selector(
    runtime: DurableCorrectionRuntime, requirement_runtime: RequirementAuditRuntime, job_id: str
) -> CountSelector:
    """F2 (decision 295): the configured Qwen auditor picks k instances on the job SOURCE."""
    from image_correction.audit_service import AuditExecutionError, QwenAuditService
    from image_correction.correction_jobs import CorrectionJobStoreError
    from image_correction.count_removal import (
        CountRemovalTask,
        CountSelectionOutcome,
    )
    from image_correction.requirement_ledger import RequirementLedger

    def select(
        task: CountRemovalTask, ledger: RequirementLedger, deadline_seconds: float
    ) -> tuple[CountSelectionOutcome, str | None]:
        # Review F6: an unreadable job store or SOURCE is a named selection failure (G29),
        # never an unmapped exception out of the mint.
        try:
            return _select(task, ledger, deadline_seconds)
        except (AuditExecutionError, CorrectionJobStoreError, CorrectionRuntimeError, OSError):
            return CountSelectionOutcome(None, "count_removal_selection_failed"), None

    def _select(
        task: CountRemovalTask, ledger: RequirementLedger, deadline_seconds: float
    ) -> tuple[CountSelectionOutcome, str | None]:
        auditor = requirement_runtime.auditor
        store = runtime.store
        sources = [
            item
            for item in store.artifacts_for_job(job_id)
            if item.kind is CorrectionArtifactKind.SOURCE_IMAGE
        ]
        if type(auditor) is not QwenAuditService or len(sources) != 1:
            return CountSelectionOutcome(None, "count_removal_selection_failed"), None
        assets = runtime.load_request_assets(
            job_id, cloud_editor=False, evaluated_at=datetime.now(UTC)
        )
        request = _planning_request(assets.request)
        invocation = AuditInvocation(
            request=request,
            source_image=LocalImageAttachment(
                ImageManifestEntry(
                    label="SOURCE",
                    image_id=request.source_image_id,
                    sha256=request.source_sha256,
                    width=request.source_size.width,
                    height=request.source_size.height,
                ),
                store.artifact_path(sources[0].artifact_id),
            ),
            trusted_requirement_ledger=ledger,
            change_kind_ceiling=runtime.change_kind_ceiling,
        )
        with bind_edit_audit_slot(_spent_audit_calls(store, job_id)):
            return auditor.select_count_removal(invocation, task, deadline_seconds=deadline_seconds)

    return select


def _automatic_add_enabled(resolved: ResolvedRuntimeSettings) -> bool:
    correction = resolved.settings.correction
    settings = None if correction is None else correction.review.automatic_add
    return settings is not None and settings.enabled


def _accept_automatic_placement(
    resolved: ResolvedRuntimeSettings,
    runtime: DurableCorrectionRuntime,
    registry: ReviewedExecutionRegistry,
    config_sha256: str,
    capability_ids: Mapping[str, str],
    job: Any,
    outcome: Any,
) -> object:
    """R-193: select the placement from the stored proposal, or refuse before any candidate."""
    from image_correction.automatic_placement import accept_automatic_placement
    from image_correction.automatic_review import AutomaticRefusal

    settings = resolved.settings
    correction = settings.correction
    if (
        correction is None
        or correction.review.automatic_add is None
        or settings.placement_planning is None
    ):
        raise CorrectionProductionError("automatic placement settings are unavailable")
    # The route the job's cursor 0 names: reordered for a masked job (decision 384).
    head = job_route_head(resolved, runtime.store, job.job_id, capability_ids)
    if head is None:
        raise AutomaticRefusal("G02", USER_MASK_EDITOR_UNSUPPORTED)
    service_id, capability_id = head
    assets = runtime.load_request_assets(
        job.job_id, cloud_editor=False, evaluated_at=job.updated_at
    )
    return accept_automatic_placement(
        store=runtime.store,
        registry=registry,
        request=assets.request,
        job=job,
        outcome=outcome,
        planning=settings.placement_planning,
        guard=settings.placement_semantic_guard,
        limits=correction.review.automatic_add,
        config_sha256=config_sha256,
        service_id=service_id,
        capability_id=capability_id,
        editor_seed=correction.review.placement_editor_seed,
    )


def _replans_automatic_placement(resolved: ResolvedRuntimeSettings) -> bool:
    correction = resolved.settings.correction
    settings = None if correction is None else correction.review.automatic_add
    return settings is not None and settings.enabled and settings.placement_fallback == "replan"


# Protocol-bound: the file-name stage prefix ``audit_service`` gives a schema-repair reply.
_SCHEMA_REPAIR_PREFIX = "schema_repair-"


def _repairs_spent(planning_payloads: list[bytes]) -> int:
    """Schema repairs already named by stored planning evidence (route 0 and re-plans).

    Observation-call repairs count too, so the re-plan budget can only be smaller.
    """

    spent = 0
    for data in planning_payloads:
        raw = loads_bounded(data, max_depth=MAX_STORED_JSON_DEPTH)
        paths = raw.get("placement_response_paths") if isinstance(raw, dict) else None
        if not isinstance(paths, list) or not all(isinstance(item, str) for item in paths):
            raise ValueError("planning evidence response paths are invalid")
        spent += sum(1 for item in paths if Path(item).name.startswith(_SCHEMA_REPAIR_PREFIX))
    return spent


def _replan_automatic_placement(
    resolved: ResolvedRuntimeSettings,
    runtime: DurableCorrectionRuntime,
    registry: ReviewedExecutionRegistry,
    requirement_runtime: RequirementAuditRuntime,
    config_sha256: str,
    capability_ids: Mapping[str, str],
    job: Any,
) -> object:
    """Decision 287a: fresh VLM boxes for fallback route k, bound to route k only.

    Route 0's stored observation and edit readings are reused (request and SOURCE are
    unchanged); only placement calls are spent, within ``min(planning timeout, remaining
    job deadline)`` and the repairs left by earlier plans. A resumed re-plan reuses its
    stored evidence. Every refusal is a named ``AutomaticRefusal``.
    """
    from image_correction.audit_plan import AuditPlanValidationContext, PlacementPlanData
    from image_correction.audit_receipt import audit_receipt_view
    from image_correction.audit_service import (
        AuditExecutionError,
        QwenAuditService,
        execution_audit_receipt,
    )
    from image_correction.auto_reference_evidence import AutoReferenceEvidence
    from image_correction.auto_reference_synthesis import (
        _verify_plan_reading,
        read_plan_texts,
        verify_auto_plan,
    )
    from image_correction.automatic_placement import (
        PLACEMENT_REPLAN_UNAVAILABLE,
        PLACEMENT_ROUTE_BINDING_MISMATCH,
        REASON_DEADLINE_EXCEEDED,
        REASON_PROPOSAL_INVALID,
        AutomaticPlacementError,
        PlacementRoute,
        accept_replanned_placement,
        automatic_reason_for_codes,
        planning_inputs_with_references,
        planning_readings,
        replan_evidence_bytes,
        stored_replan_evidence,
    )
    from image_correction.automatic_review import AutomaticRefusal
    from image_correction.correction_gate import PreEditorOutcome, PreEditorStatus
    from image_correction.model_text_reader import ModelTextReadingError, bound_model_text_job
    from image_correction.reader_judges import ReaderIdentity, ledger_model_authors
    from image_correction.reviewed_placement import PendingPlacementEvidence

    settings = resolved.settings
    correction = settings.correction
    if (
        correction is None
        or correction.review.automatic_add is None
        or settings.placement_planning is None
    ):
        raise CorrectionProductionError("automatic placement settings are unavailable")
    chain = job_route_chain(resolved, runtime.store, job.job_id)
    index = job.candidate_index
    if type(index) is not int or not 1 <= index < len(chain):
        raise AutomaticRefusal("G25", PLACEMENT_ROUTE_BINDING_MISMATCH)
    route = PlacementRoute(
        index=index, service_id=chain[index], capability_id=capability_ids[chain[index]]
    )
    store = runtime.store
    assets = runtime.load_request_assets(
        job.job_id, cloud_editor=False, evaluated_at=job.updated_at
    )
    try:
        planning_bytes = stored_replan_evidence(store, job.job_id, route)
    except AutomaticPlacementError as error:
        raise AutomaticRefusal("G25", error.reason_code) from None
    if planning_bytes is None:
        auditor = requirement_runtime.auditor
        artifacts = store.artifacts_for_job(job.job_id)
        route0 = [i for i in artifacts if i.kind is CorrectionArtifactKind.PLANNING_EVIDENCE]
        sources = [i for i in artifacts if i.kind is CorrectionArtifactKind.SOURCE_IMAGE]
        if type(auditor) is not QwenAuditService or len(route0) != 1 or len(sources) != 1:
            raise AutomaticRefusal("G25", PLACEMENT_REPLAN_UNAVAILABLE)
        earlier = [store.read_artifact(route0[0].artifact_id)] + [
            store.read_artifact(i.artifact_id)
            for i in artifacts
            if i.kind is CorrectionArtifactKind.REPLAN_PLANNING_EVIDENCE
        ]
        try:
            ledger, evidence, _, auto_references = planning_inputs_with_references(earlier[0])
            verdicts, proposals = planning_readings(ledger, evidence)
            spent = _repairs_spent(earlier)
        except (ValueError, UnicodeDecodeError, RecursionError):
            raise AutomaticRefusal("G25", PLACEMENT_REPLAN_UNAVAILABLE) from None
        remaining = (job.deadline_at - datetime.now(UTC)).total_seconds()
        budget = min(float(correction.service.planning_timeout_seconds), remaining)
        if budget <= 0:
            # No placement call is admitted past the job deadline.
            raise AutomaticRefusal("G37", REASON_DEADLINE_EXCEEDED)
        request = _planning_request(assets.request)
        invocation = AuditInvocation(
            request=request,
            source_image=LocalImageAttachment(
                ImageManifestEntry(
                    label="SOURCE",
                    image_id=request.source_image_id,
                    sha256=request.source_sha256,
                    width=request.source_size.width,
                    height=request.source_size.height,
                ),
                store.artifact_path(sources[0].artifact_id),
            ),
            trusted_requirement_ledger=ledger,
            change_kind_ceiling=runtime.change_kind_ceiling,
        )
        try:
            execution = auditor.replan_placement(
                invocation,
                verdicts=verdicts,
                proposals=proposals,
                route_index=index,
                budget_seconds=budget,
                extra_call_budget=request.policy.extra_vlm_calls_left(spent),
            )
        except ExtraVlmCallsUnresolvedError:
            # An unresolved limit is never unlimited: no call is spent (decision 457).
            raise AutomaticRefusal("G25", PLACEMENT_REPLAN_UNAVAILABLE) from None
        except AuditExecutionError as error:
            raise AutomaticRefusal(
                "G37" if error.code == "placement-replan-deadline-exceeded" else "G25",
                REASON_DEADLINE_EXCEEDED
                if error.code == "placement-replan-deadline-exceeded"
                else PLACEMENT_REPLAN_UNAVAILABLE,
            ) from None
        placement_receipt = execution_audit_receipt(execution)
        if execution.placement_proposal is None or placement_receipt is None:
            raise AutomaticRefusal(
                "G02",
                automatic_reason_for_codes(execution.review_reason_codes, ledger)
                or REASON_PROPOSAL_INVALID,
            )
        pending_proposal = PendingPlacementEvidence.from_execution(execution.placement_proposal)
        route_k_auto_references = auto_references
        if auto_references is not None:
            try:
                route_k_plan = PlacementPlanData.validate_payload(
                    pending_proposal.candidate_plan_payload,
                    context=AuditPlanValidationContext(
                        original_prompt=assets.request.original_prompt,
                        policy=assets.request.policy,
                    ),
                )
                proof = auto_references.model_text_reading
                if proof is None:
                    if any(item.decision == "reference_edit" for item in auto_references.keywords):
                        raise ValueError("reference edit requires model-text reading")
                    verify_auto_plan(auto_references, route_k_plan)
                else:
                    owners: dict[str, list[tuple[str, str | None]]] = {}
                    for item in auto_references.keywords:
                        if item.decision == "reference_edit":
                            for edit_id in item.edit_ids:
                                owners.setdefault(edit_id, []).append(
                                    (item.ledger_id, item.subject)
                                )
                    author = audit_receipt_view(placement_receipt)
                    answerer_set = {(author.provider_id, ans) for ans in execution.answerers}
                    writers_match = bool(proof.writers) and all(
                        (w.provider_id, w.model_id) == (author.provider_id, author.model_id)
                        and answerer_set
                        <= {
                            (w.provider_id, w.model_id),
                            *((a.provider_id, a.model_id) for a in w.additional_writers),
                        }
                        for w in proof.writers
                    )
                    if not (_verify_plan_reading(proof, route_k_plan, owners) and writers_match):
                        reader = requirement_runtime.model_text_reader
                        if reader is None:
                            raise ModelTextReadingError("model_text_reader_unavailable")
                        contributors = (
                            *(ledger_model_authors(ledger) or ()),
                            *(
                                ReaderIdentity(author.provider_id, ans)
                                for ans in execution.answerers
                            ),
                        )
                        with bound_model_text_job(
                            request_id=request.request_id,
                            request_sha256=ledger.original_prompt_sha256,
                            allow_cloud=request.policy.allow_cloud is True,
                            cancelled=lambda: (
                                (job.deadline_at - datetime.now(UTC)).total_seconds() <= 0
                            ),
                            remaining_seconds=lambda: (
                                job.deadline_at - datetime.now(UTC)
                            ).total_seconds(),
                            replay=False,
                        ):
                            new_reading = read_plan_texts(
                                route_k_plan,
                                owners,
                                model_text_reader=reader,
                                model_writer=ReaderIdentity(author.provider_id, author.model_id),
                                reference_roster=proof.roster,
                                model_contributors=contributors,
                            )
                        route_k_auto_references = AutoReferenceEvidence.model_validate(
                            {
                                **auto_references.model_dump(mode="python"),
                                "model_text_reading": new_reading,
                            }
                        )
                        verify_auto_plan(route_k_auto_references, route_k_plan)
            except (ModelTextReadingError, TypeError, ValueError):
                raise AutomaticRefusal("G25", REASON_PROPOSAL_INVALID) from None
        outcome = PreEditorOutcome(
            status=PreEditorStatus.NEEDS_REVIEW,
            reason_codes=("placement_not_permitted",),
            request_id=request.request_id,
            ledger_sha256=ledger.sha256,
            ledger=ledger,
            audit_plan_sha256=placement_receipt.plan_sha256,
            placement_proposal=pending_proposal,
            placement_receipt=placement_receipt,
            placement_answerers=execution.answerers,
            placement_prompt_sha256=hashlib.sha256(
                (execution.prompt.system_text + "\0" + execution.prompt.user_text).encode()
            ).hexdigest(),
            placement_response_sha256s=tuple(
                item.sha256 for item in execution.raw_response_artifacts
            ),
            placement_response_paths=tuple(
                item.relative_path for item in execution.raw_response_artifacts
            ),
            auto_references=route_k_auto_references,
        )
        planning_bytes = replan_evidence_bytes(outcome, route)
        if len(planning_bytes) > correction.service.max_metadata_bytes:
            raise AutomaticRefusal("G02", REASON_PROPOSAL_INVALID)
    return accept_replanned_placement(
        store=store,
        registry=registry,
        request=assets.request,
        job=job,
        route=route,
        planning_bytes=planning_bytes,
        planning=settings.placement_planning,
        guard=settings.placement_semantic_guard,
        limits=correction.review.automatic_add,
        config_sha256=config_sha256,
        editor_seed=correction.review.placement_editor_seed,
    )


def _region_replan_hook(
    resolved: ResolvedRuntimeSettings,
    runtime_loader: Callable[[], DurableCorrectionRuntime],
) -> RegionReplanHook:
    """B4b: the planning gate's region re-plan, with the profile's cap and a SAM check.

    The cap is ``correction.region_replan_max_attempts`` (no source default or ceiling). The
    check SAM-previews an in-memory plan against the job's user mask on demand and releases
    SAM before the next planner call; the runtime is read late because it is built after the
    gate.
    """
    correction = resolved.settings.correction
    if correction is None:
        raise CorrectionProductionError("region re-plan settings are unavailable")
    sam_executor = _support_preview_executor(resolved)

    def check(
        plan: AuditPlan, job_id: str, deadline_monotonic: float | None
    ) -> RegionVerdict | None:
        from .correction_review_operator import check_plan_region

        return check_plan_region(
            resolved, runtime_loader(), sam_executor, plan, job_id, deadline_monotonic
        )

    return RegionReplanHook(max_attempts=correction.region_replan_max_attempts, check=check)


def _support_preview_executor(resolved: ResolvedRuntimeSettings) -> SamSupportExecutor:
    """Acquire and close SAM only when a new preview actually needs inference."""
    from .correction_composition import adapt_external_sam_executor

    class DemandSamExecutor:
        def segment(self, work_item: SamWorkItem, *, timeout_seconds: float) -> SamResponse:
            with _sam_client(resolved) as client:
                return adapt_external_sam_executor(client.segment).segment(
                    work_item, timeout_seconds=timeout_seconds
                )

    return DemandSamExecutor()


def _publish_pending_placement(
    resolved: ResolvedRuntimeSettings,
    runtime: DurableCorrectionRuntime,
    job: Any,
    outcome: Any,
    capability_ids: Mapping[str, str],
) -> object:
    from image_correction.reviewed_placement import publish_pending_placement

    correction = resolved.settings.correction
    if correction is None:
        raise CorrectionProductionError("placement correction settings are unavailable")
    head = job_route_head(resolved, runtime.store, job.job_id, capability_ids)
    if head is None:
        raise CorrectionProductionError(USER_MASK_EDITOR_UNSUPPORTED)
    return publish_pending_placement(
        resolved,
        runtime,
        job,
        outcome,
        service_id=head[0],
        capability_id=head[1],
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
    qwen_budget_routes: dict[str, _QwenRouteBudget] | None = None,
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
    try:
        glossary = _resolved_glossary(resolved)
        if (
            flux_budget_routes
            and authorization.service_id in flux_budget_routes
            and not _flux_route_budget_fits(
                authorization.support_request.reviewed_plan.plan,
                authorization.service_id,
                assets.references,
                flux_budget_routes,
                glossary=glossary,
            )
        ):
            raise CorrectionProductionError(
                "FLUX prompt budget is unsupported before authorization"
            )
        if (
            qwen_budget_routes
            and authorization.service_id in qwen_budget_routes
            and not _qwen_route_budget_fits(
                authorization.support_request.reviewed_plan.plan,
                assets.request.source_size,
                qwen_budget_routes[authorization.service_id],
                assets.references,
                authorization.support_request,
                glossary=glossary,
            )
        ):
            raise CorrectionProductionError(
                _qwen_budget_refusal(
                    authorization.support_request.reviewed_plan.plan,
                    qwen_budget_routes[authorization.service_id],
                )
            )
    except ReferencePromptError as error:
        raise CorrectionProductionError(error.code) from None
    return registry.import_manifest(
        payload,
        idempotency_key=idempotency_key,
        destination_references=assets.references,
    )


def _merged_edit_target(
    resolved: ResolvedRuntimeSettings,
    flux_budget_routes: dict[str, tuple[FluxPromptTokenCounter, str, MaskTransport, int]],
    qwen_budget_routes: dict[str, _QwenRouteBudget],
) -> MergedTarget | None:
    """The merged call's edit target (R3-MERGED-VLM M3b), or ``None`` while the step is off.

    The prompt budget is the smallest token limit among the guarded routes of the candidate
    chain (no new key: each is the route's own configured counter), and the family is the first
    guarded route's. A chain without a guarded route has no token budget to write for, so the
    assembly refuses rather than invent one. The route-time fit check stays the final authority.
    """

    merged = resolved.settings.merged_vlm
    correction = resolved.settings.correction
    if merged is None or merged.mode != "on" or correction is None:
        return None
    limits: list[tuple[str, int]] = []
    for route_id in correction.candidate_policy.route_chain:
        if route_id in flux_budget_routes:
            limits.append(("flux2", flux_budget_routes[route_id][0].limit))
        if route_id in qwen_budget_routes:
            limits.append(
                ("qwen_image", qwen_budget_routes[route_id].counter.contract.max_prompt_tokens)
            )
    if not limits:
        raise CorrectionProductionError(
            "merged_vlm.mode on needs a guarded FLUX or Qwen route in the candidate chain "
            "to bound the edit prompt"
        )
    return MergedTarget(family=limits[0][0], max_prompt_tokens=min(limit for _, limit in limits))


def _resolved_glossary(resolved: object) -> CompiledGlossary | None:
    if isinstance(resolved, ResolvedRuntimeSettings):
        return resolved.glossary
    return require_optional_compiled_glossary(getattr(resolved, "glossary", None))


def _flux_route_budget_measure(
    plan: AuditPlan,
    service_id: str,
    references: BoundReferenceContext,
    routes: dict[str, tuple[FluxPromptTokenCounter, str, MaskTransport, int]],
    rewritten_intent: RewrittenIntent | None = None,
    *,
    glossary: CompiledGlossary | None = None,
) -> PromptPreflightEvidence | None:
    """Measure the compiled FLUX prompt against the route's profile limits.

    ``None`` means it fits. Otherwise the evidence names which of the three failures happened
    (too many characters, too many tokens, a compiler or tokenizer error) with the measured
    values and the limits, so a refusal can be replayed without the plan.
    """

    route = routes.get(service_id)
    if route is None:
        return None
    counter, projection, mask_transport, max_prompt_characters = route
    characters: int | None = None
    try:
        prompt = compile_flux_plan_prompt(
            plan,
            projection=projection,
            mask_transport=mask_transport,
            references=references,
            rewritten_intent=rewritten_intent,
            glossary=glossary,
        )
        characters = len(prompt)
        if characters > max_prompt_characters:
            return PromptPreflightEvidence(
                outcome="characters_exceeded",
                route_id=service_id,
                prompt_characters=characters,
                max_prompt_characters=max_prompt_characters,
                max_tokens=counter.limit,
            )
        if counter.fits(prompt):
            return None
        # ``fits`` decides; the count only measures the refusal for its evidence.
        return PromptPreflightEvidence(
            outcome="tokens_exceeded",
            route_id=service_id,
            prompt_characters=characters,
            max_prompt_characters=max_prompt_characters,
            prompt_tokens=counter.count(prompt),
            max_tokens=counter.limit,
        )
    except ReferencePromptError:
        raise
    except (TypeError, ValueError, FluxPromptTokenizerError) as error:
        return PromptPreflightEvidence(
            outcome="compile_failed",
            route_id=service_id,
            prompt_characters=characters,
            max_prompt_characters=max_prompt_characters,
            max_tokens=counter.limit,
            error_class=provider_failure_detail(error).partition(":")[0],
        )


def _flux_route_budget_fits(
    plan: AuditPlan,
    service_id: str,
    references: BoundReferenceContext,
    routes: dict[str, tuple[FluxPromptTokenCounter, str, MaskTransport, int]],
    rewritten_intent: RewrittenIntent | None = None,
    *,
    glossary: CompiledGlossary | None = None,
) -> bool:
    return (
        _flux_route_budget_measure(
            plan,
            service_id,
            references,
            routes,
            rewritten_intent,
            glossary=glossary,
        )
        is None
    )


def _qwen_budget_refusal(plan: AuditPlan, route: _QwenRouteBudget) -> str:
    """Name the Qwen budget limit that failed: the reference count when it is the cause."""

    requested = len(
        dict.fromkeys(reference_id for edit in plan.edits for reference_id in edit.reference_ids)
    )
    if requested > route.max_reference_images:
        return (
            "Qwen prompt budget is unsupported before authorization: "
            f"{requested} reference images requested, the route allows {route.max_reference_images}"
        )
    return "Qwen prompt budget is unsupported before authorization"


def _qwen_route_budget_fits(
    plan: AuditPlan,
    source_size: ImageSize,
    route: _QwenRouteBudget,
    references: BoundReferenceContext | None = None,
    support_request: SupportAssemblyRequest | None = None,
    rewritten_intent: RewrittenIntent | None = None,
    *,
    glossary: CompiledGlossary | None = None,
) -> bool:
    """Check the final indexed Qwen text and the sent condition geometry before authority.

    The pinned Qwen RoPE counts the sent source plus every ordered reference. With
    ``support_request`` (registration and import) each reference is counted at its
    exact hash-bound header size, which a Qwen route sends unchanged because it
    forbids a reference pixel cap. Pre-review has no reference bytes yet, so it counts
    each reference as a square condition, the fewest frames any aspect ratio yields:
    a plan refused there can never fit, and registration rechecks the exact sizes.
    """

    ordered = tuple(
        dict.fromkeys(reference_id for edit in plan.edits for reference_id in edit.reference_ids)
    )
    if len(ordered) > route.max_reference_images:
        return False
    try:
        width, height = source_size.width, source_size.height
        sent = sent_geometry(width, height, route.max_resolution, route.size_multiple)
        if sent[0] % route.size_multiple or sent[1] % route.size_multiple:
            return False
        if support_request is None:
            reference_sizes: tuple[tuple[int, int], ...] = (
                reference_floor_size(route.counter.contract, sent),
            ) * len(ordered)
        else:
            reference_sizes = _qwen_reference_sizes(ordered, references, support_request)
        prompt = compile_flux_plan_prompt(
            plan,
            projection="qwen_image_indexed_v1",
            mask_transport=MaskTransport.NONE,
            references=references,
            reference_tag_style=route.reference_tag_style,
            rewritten_intent=rewritten_intent,
            glossary=glossary,
        )
        contract = route.counter.contract
        sizing = None
        if getattr(contract, "condition_size_policy", "runtime_default") != "runtime_default":
            # Route input limits are enforced again by the adapter and managed
            # admission. Here the same exact plan supplies pre-review RoPE frames, so it carries
            # no geometry bound of its own: no source constant stands in for a profile value.
            sizing = prompt_sizing_plan(
                contract,
                condition_sizes=(sent, *reference_sizes),
                target_size=sent,
                max_side=None,
                max_pixels=None,
                max_reference_pixels=None,
            )
        route.counter.check(
            prompt,
            condition_sizes=(sent, *reference_sizes),
            target_size=sent,
            max_prompt_characters=route.max_prompt_characters,
            **({"sizing_plan": sizing} if sizing is not None else {}),
        )
        return True
    except ReferencePromptError:
        raise
    except (TypeError, ValueError, QwenPromptError):
        return False


def _qwen_reference_sizes(
    ordered: tuple[str, ...],
    references: BoundReferenceContext | None,
    support_request: SupportAssemblyRequest,
) -> tuple[tuple[int, int], ...]:
    """Read each ordered reference's header size from its frozen-hash-bound bytes."""

    if not ordered:
        # A reference-free plan needs no reference evidence; its support request may
        # legitimately carry none.
        return ()
    evidence = support_request.evidence
    if references is None or evidence is None:
        raise ValueError("Qwen reference evidence is absent")
    digests: dict[str, set[str]] = {}
    for entry in references.editor_references:
        digests.setdefault(entry.reference_asset_id, set()).add(entry.reference_sha256)
    sizes: list[tuple[int, int]] = []
    for asset_id in ordered:
        image = evidence.reference_images.get(asset_id)
        if not isinstance(image, ReferenceImageEvidence) or digests.get(asset_id) != {
            hashlib.sha256(image.data).hexdigest()
        }:
            raise ValueError("Qwen reference bytes differ from the destination reference")
        header = read_encoded_image_header(
            image.data, max_image_pixels=support_request.max_image_pixels
        )
        sizes.append((header.width, header.height))
    return tuple(sizes)


def serve_correction_jobs(
    resolved: ResolvedRuntimeSettings,
    *,
    trusted_gateway_authorizer: RequestAuthorizer | None = None,
    run_server: Callable[..., None] | None = None,
) -> None:
    """Run the configured durable correction API with the exact server boundary.

    ``run_server`` is a test seam; the default is the draining listener (S2).
    """

    correction = resolved.settings.correction
    if correction is None:
        raise CorrectionProductionError("correction service is not configured")
    if (
        not isinstance(resolved, ResolvedRuntimeSettings)
        and getattr(resolved.settings, "loopback_test_security", None) is not None
    ):
        raise CorrectionProductionError("service credential context is invalid")
    service = correction.service
    try:
        security = load_inbound_security(
            resolved.project_paths,
            inbound_api_key_file=service.inbound_api_key_file,
            tls=service.tls,
            credential_context=resolved if isinstance(resolved, ResolvedRuntimeSettings) else None,
        )
    except ServiceBoundaryError as error:
        raise CorrectionProductionError(str(error)) from None
    composition = correction_production_from_settings(
        resolved,
        trusted_gateway_authorizer=trusted_gateway_authorizer,
    )
    run_listener(
        (
            draining_runner(composition.app.state.correction_drain)
            if run_server is None
            else run_server
        ),
        wrap_inbound_app(
            composition.app,
            security,
            bearer=True,
            actor_id=service.gateway_actor_id,
            public_paths=CORRECTION_PUBLIC_PATHS
            | SignalPolicy.from_settings(resolved.settings.signals).public_paths,
        ),
        host=service.bind_host,
        port=service.port,
        workers=LISTENER_SERVER_WORKERS,
        backlog=bounded_int32(service.server_backlog),
        # No uvicorn ``limit_concurrency``: it counts every open connection, signal polls
        # included. The dispatcher's own admission (HTTP 429) is the cap.
        timeout_keep_alive=int(bounded_wait(service.keep_alive_timeout_seconds)),
        timeout_graceful_shutdown=int(bounded_wait(service.graceful_shutdown_seconds)),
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
        raw_request = loads_bounded(
            runtime.store.read_artifact(request_records[0].artifact_id),
            max_depth=MAX_STORED_JSON_DEPTH,
        )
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
        # The correction job id; the routes' verification escalation uses the same one.
        escalation_job_id=request.request_id,
        allow_cloud=request.policy.allow_cloud,
        original_prompt=original,
        enhanced_prompt=enhanced,
        # The request's typed edit-job marker (decision 561).
        edit_instruction=request.edit_instruction,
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
    # A v0.6 curator reference bundle is caller-chosen reference material; the
    # automatic retrieval stage must treat it as explicit and stay off (D17).
    curator_bundle = (
        isinstance(stored_request, CorrectionRequestV06)
        and stored_request.reference_bundle is not None
    )
    return CorrectionGateInvocation(
        request=request,
        planning=planning,
        audit=AuditInvocation(
            request=request,
            source_image=attachment,
            change_kind_ceiling=runtime.change_kind_ceiling,
        ),
        curator_reference_bundle=curator_bundle,
    )


def job_route_chain(
    resolved: ResolvedRuntimeSettings,
    store: Any,
    job_id: str,
    *,
    load_capabilities: Callable[[ResolvedRuntimeSettings, str], EditorCapabilities] | None = None,
) -> tuple[str, ...]:
    """The ordered route chain a job runs, the list its ``candidate_index`` indexes.

    The configured chain, except for a masked job (decision 384): hard-mask routes first,
    soft-guide second, mask-free never (the shared ``order_routes_for_user_mask``, the same
    function the coordinator orders its routes with). Capabilities are read only for a masked
    job, since only then do they decide the order.
    """

    correction = resolved.settings.correction
    if correction is None:
        raise CorrectionProductionError("correction settings are unavailable")
    chain = correction.candidate_policy.route_chain
    if not any(
        item.kind is CorrectionArtifactKind.USER_MASK for item in store.artifacts_for_job(job_id)
    ):
        return chain
    load = _load_route_capabilities if load_capabilities is None else load_capabilities

    def transport(service_id: str) -> MaskTransport:
        return load(resolved, service_id).mask_transport

    return order_routes_for_user_mask(
        chain,
        mask_free=lambda item: transport(item) is MaskTransport.NONE,
        soft_mask=lambda item: transport(item) is MaskTransport.VISUAL_HINT,
    )


def job_route_head(
    resolved: ResolvedRuntimeSettings,
    store: Any,
    job_id: str,
    capability_ids: Mapping[str, str],
    *,
    load_capabilities: Callable[[ResolvedRuntimeSettings, str], EditorCapabilities] | None = None,
) -> tuple[str, str] | None:
    """The route and capability id a job's cursor 0 names, or None when no route can serve it.

    Every record that binds a job to its first route (the automatic ADD record, the F4
    publication) stamps this, so it equals what ``job_route_chain`` gives the coordinator,
    the operator, the registry and the replan. None means a masked job has no route that
    carries its mask (the chain is empty).
    """

    chain = job_route_chain(resolved, store, job_id, load_capabilities=load_capabilities)
    if not chain:
        return None
    return chain[0], capability_ids[chain[0]]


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
            reference_path = selected.gemini_reference_evidence_path
            if reference_path is not None:
                _verified_evidence(
                    resolved,
                    selected,
                    "gemini_reference_evidence",
                    component_key=f"editor_route:{service_id}:gemini_reference_evidence",
                )
            capabilities = gemini_editor_capabilities_from_settings(
                resolved,
                mask_transport=cast(
                    Literal[MaskTransport.NONE, MaskTransport.VISUAL_HINT],
                    MaskTransport(mask_profile),
                ),
                concurrency_report_path=report_path,
                reference_report_path=reference_path,
                reference_report_sha256=selected.gemini_reference_evidence_sha256,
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
    # Decision 319 / R3-POLICY-CHOICES (g): a backend runs only through its registered
    # adapter; an unknown or absent backend is a named refusal, never an SDXL catch-all.
    backend = getattr(selected, "backend", None)
    adapter = EDITOR_BACKEND_ADAPTERS.get(backend) if isinstance(backend, str) else None
    if adapter is None:
        raise CorrectionProductionError(EDITOR_BACKEND_ADAPTER_MISSING)
    route_resolved = resolved
    if isinstance(resolved, ResolvedRuntimeSettings) and settings.editor.local is not local:
        route_settings = settings.model_copy(
            update={"editor": settings.editor.model_copy(update={"local": local})}
        )
        route_resolved = resolve_runtime_settings(route_settings, resolved.project_paths.root)
    loaded, expected_model_id = adapter.load(
        _RouteBackendContext(
            resolved=resolved,
            route_resolved=route_resolved,
            service_id=service_id,
            selected=selected,
            local=local,
        )
    )
    if not isinstance(loaded, EditorCapabilities):
        raise CorrectionProductionError("editor qualification capability is invalid")
    capabilities = loaded
    if isinstance(resolved, ResolvedRuntimeSettings) and (
        capabilities.model_id != expected_model_id
        or (
            adapter.expected_backend_id is not None
            and capabilities.backend_id != adapter.expected_backend_id
        )
        or (
            capabilities.max_concurrent_requests != 1
            and capabilities.max_concurrent_requests < local.max_concurrent_requests
        )
        or (adapter.external and capabilities.max_concurrent_requests == 1)
    ):
        raise CorrectionProductionError("editor route capability identity or capacity differs")
    return capabilities


@dataclass(frozen=True, slots=True)
class _RouteBackendContext:
    """Everything one backend adapter may read to load a route's qualified capabilities."""

    resolved: ResolvedRuntimeSettings
    route_resolved: ResolvedRuntimeSettings
    service_id: str
    selected: Any
    local: LocalEditorSettings


@dataclass(frozen=True, slots=True)
class EditorBackendAdapter:
    """One reviewed local editor backend (protocol-bound registry entry).

    ``load`` returns the qualified capabilities and the model id they must carry;
    ``expected_backend_id`` pins ``EditorCapabilities.backend_id`` (None: not pinned);
    ``external`` marks an operator-run endpoint whose capacity must be declared.
    """

    load: Callable[[_RouteBackendContext], tuple[object, str]]
    expected_backend_id: str | None
    external: bool = False


EDITOR_BACKEND_ADAPTER_MISSING = "editor_backend_adapter_missing"


def _require_resolved(context: _RouteBackendContext, label: str) -> ResolvedRuntimeSettings:
    if not isinstance(context.route_resolved, ResolvedRuntimeSettings):
        raise CorrectionProductionError(f"{label} requires exact resolved route settings")
    return context.route_resolved


def _load_flux_backend(context: _RouteBackendContext) -> tuple[object, str]:
    route_resolved = _require_resolved(context, "FLUX")
    if context.selected.reference_evaluation_enabled:
        # Correction sends references only through a served Images Edit route, whose
        # per-reference rights checks live in support_assembly; never through /v1/edit.
        raise CorrectionProductionError(
            "FLUX references reach correction only through a served Images Edit route"
        )
    try:
        from .flux2_private_http import (
            FluxHttpError,
            validate_flux_http_report,
        )

        binding = load_flux_route_binding(route_resolved, context.service_id)
        validate_flux_http_report(route_resolved, binding)
        capabilities = binding.capabilities
    except (FluxRouteError, FluxHttpError) as error:
        raise CorrectionProductionError("FLUX route evidence is unavailable or stale") from error
    return capabilities, _package_model_id(route_resolved, context.local)


def _load_qwen21_backend(context: _RouteBackendContext) -> tuple[object, str]:
    route_resolved = _require_resolved(context, "Qwen-Image")
    if context.selected.reference_evaluation_enabled:
        # Correction sends references only through a served Images Edit route, whose
        # per-reference rights checks live in support_assembly; never through /v1/edit.
        raise CorrectionProductionError(
            "Qwen-Image references reach correction only through a served Images Edit route"
        )
    from .qwen21_qualification import (
        Qwen21QualificationError,
        load_qwen21_route_binding,
        validate_qwen21_http_report,
    )

    try:
        qwen_binding = load_qwen21_route_binding(route_resolved, context.service_id)
        validate_qwen21_http_report(route_resolved, qwen_binding)
        capabilities = qwen_binding.capabilities
    except Qwen21QualificationError as error:
        raise CorrectionProductionError(
            "Qwen-Image route evidence is unavailable or stale"
        ) from error
    return capabilities, _package_model_id(route_resolved, context.local)


def _load_sdxl_backend(context: _RouteBackendContext) -> tuple[object, str]:
    local, selected = context.local, context.selected
    if local.service is None or selected.model_id != SDXL_INPAINT_MODEL_ID:
        raise CorrectionProductionError("SDXL route capability evidence is unavailable")
    try:
        capabilities = _load_editor_capabilities(context.route_resolved, local, local.service)
    except ManagedServiceServerError as error:
        raise CorrectionProductionError("editor qualification evidence is invalid") from error
    return capabilities, selected.model_id


def _load_external_backend(context: _RouteBackendContext) -> tuple[object, str]:
    capabilities = _load_external_route_capabilities(context.resolved, context.service_id)
    return capabilities, context.selected.model_id


# Protocol-bound: the reviewed local editor backends. Which of them a deployment runs is
# ``correction.candidate_policy`` (a profile value); a backend named in a profile without
# an entry here is refused by name.
EDITOR_BACKEND_ADAPTERS: Mapping[str, EditorBackendAdapter] = MappingProxyType(
    {
        "sdxl_inpainting": EditorBackendAdapter(_load_sdxl_backend, "sdxl_inpaint"),
        "flux2_klein_native_mask": EditorBackendAdapter(_load_flux_backend, FLUX2_BACKEND_ID),
        "qwen_image_2_1": EditorBackendAdapter(_load_qwen21_backend, QWEN21_BACKEND_ID),
        "external": EditorBackendAdapter(_load_external_backend, None, external=True),
    }
)


def _package_model_id(resolved: ResolvedRuntimeSettings, local: LocalEditorSettings) -> str:
    """Return the served model label of the route's configured FLUX or Qwen package.

    R2 P4a (D3): GGUF and safetensors packages serve different labels, so the expected
    capability identity comes from the configured package, never from a GGUF constant.
    """

    try:
        return configured_package_identity(resolved.project_paths, local).model_id
    except PackageIdentityError as error:
        raise CorrectionProductionError("editor package identity is unavailable") from error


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
            f"OpenAI Images route {service_id!r} evidence is unavailable or invalid"
        ) from error


def _openai_images_token_counter(
    resolved: ResolvedRuntimeSettings, service_id: str
) -> FluxPromptTokenCounter | QwenPromptCounter | None:
    """Load an Images Edit route's approved prompt token counter."""

    try:
        return openai_images_prompt_token_counter(resolved, service_id)
    except ExternalServiceConfigurationError as error:
        raise CorrectionProductionError(
            "the approved prompt tokenizer of an Images Edit route is not set up"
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
        evidence = validate_json_bounded(
            _ExternalProjectEditorEvidence, raw, max_depth=MAX_STORED_JSON_DEPTH
        )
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
        if (
            isinstance(resolved, ResolvedRuntimeSettings)
            and resolved.settings.loopback_test_security is not None
        ):
            project_service_secret_loader(resolved)
        return None
    return project_service_secret_loader(resolved).load(configured).value


def _ca_bundle(resolved: ResolvedRuntimeSettings, configured: str | None) -> Path | None:
    """Resolve one downstream binding's CA bundle with a redacted composition error."""

    if configured is None:
        return None
    try:
        return resolve_ca_bundle(
            resolved.project_paths,
            configured,
            forbidden_secret_root=outbound_ca_forbidden_secret_root(resolved),
        )
    except OutboundTlsError as error:
        raise CorrectionProductionError(str(error)) from None


def _sam_client(resolved: ResolvedRuntimeSettings) -> Sam3ExternalClient:
    segmentation = resolved.settings.require_segmentation()
    urls = tuple(entry.url for entry in segmentation.endpoints)
    loopback = all(urlsplit(url).hostname in {"127.0.0.1", "::1"} for url in urls)
    return Sam3ExternalClient(
        Sam3ExternalClientConfig(
            base_url=urls[0],
            endpoints=urls,
            dispatch=segmentation.dispatch,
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
