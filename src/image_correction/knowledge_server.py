"""Configured runtime composition for the project-local knowledge curator service."""

from __future__ import annotations

import hmac
import ipaddress
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol

import uvicorn

from image_correction.config import (
    KnowledgeApiSettings,
    ResolvedRuntimeSettings,
    RuntimeServiceSecretLoader,
    project_service_secret_loader,
)
from image_correction.gpu_lease import (
    GpuLeaseManager,
    LeasedBackendFactory,
    leased_embedding_backend_factory,
)
from image_correction.knowledge_api import (
    GatewayAuthContext,
    GatewayPrincipal,
    KnowledgeAutoBundleService,
    KnowledgeProductionService,
    KnowledgePublicRuntimeConfig,
    RuntimeFeatures,
    TrustedGatewayAuthorizer,
    create_knowledge_app,
)
from image_correction.knowledge_production import (
    ConcreteKnowledgeProductionService,
    ExternalEmbeddingClientFactory,
    compose_production_embedding_runtime,
    production_embedding_health_reason,
)
from image_correction.knowledge_runtime import (
    KnowledgeRuntimeConfigurationError,
    assemble_knowledge_runtime_settings,
)
from image_correction.knowledge_service_identity import KnowledgeServiceIdentityMiddleware
from image_correction.knowledge_store import KnowledgeStore
from image_correction.managed_embeddings import ManagedEmbeddingBackendFactory
from image_correction.qwen_embedding_backend import TransformersQwenEmbeddingBackendFactory
from image_correction.service_boundary import (
    GatewayKeyActorAuthorizer,
    InboundSecurity,
    ServiceBoundaryError,
    load_inbound_security,
    wrap_inbound_app,
)

from .owned_service_events import run_listener


class KnowledgeServerRunner(Protocol):
    """Injected blocking ASGI runner used by the CLI and isolated unit tests."""

    def __call__(
        self,
        app: Any,
        *,
        host: str,
        port: int,
        workers: int,
        backlog: int,
        limit_concurrency: int,
        timeout_keep_alive: int,
        timeout_graceful_shutdown: int,
        access_log: bool,
        proxy_headers: bool,
        server_header: bool,
        reload: bool,
        factory: bool,
        ws: str,
        ssl_certfile: str | None,
        ssl_keyfile: str | None,
    ) -> None: ...


class TrustedGatewayIntegrationRequiredError(KnowledgeRuntimeConfigurationError):
    """Standalone serving cannot manufacture a trusted upstream identity."""


@dataclass(frozen=True, slots=True)
class CuratorServiceComposition:
    """Live application plus its immutable resolved runtime identity."""

    # The FastAPI application wrapped by the WP12-A1 inbound boundary.
    app: Any
    store: KnowledgeStore
    public_runtime: KnowledgePublicRuntimeConfig
    api_settings: KnowledgeApiSettings
    security: InboundSecurity
    # The ``gpu-lease/2`` declaration to withdraw when the listener stops (None: no lease).
    declaration: GpuLeaseManager | None = None


class DevelopmentLoopbackAuthorizer:
    """Mint one configured local curator identity only for loopback clients."""

    def __init__(self, actor_id: str) -> None:
        self._principal = GatewayPrincipal(actor_id)

    async def authorize(self, context: GatewayAuthContext) -> GatewayPrincipal | None:
        host = context.client_host
        if host is None:
            return None
        try:
            is_loopback = ipaddress.ip_address(host).is_loopback
        except ValueError:
            return None
        return self._principal if is_loopback else None


def compose_curator_service(
    resolved: ResolvedRuntimeSettings,
    *,
    authorizer: TrustedGatewayAuthorizer | None = None,
    production_service: KnowledgeProductionService | None = None,
    managed_embedding_backend_factory: ManagedEmbeddingBackendFactory | None = None,
    external_embedding_client_factory: ExternalEmbeddingClientFactory | None = None,
    auto_bundle_service: KnowledgeAutoBundleService | None = None,
) -> CuratorServiceComposition:
    """Create the configured store/API and explicitly selected production capabilities.

    With ``knowledge.auto_bundle.enabled`` the listener also authenticates the scoped
    ``correction_retrieval`` principal by its own key (R3-A2); the default is the
    concrete production service, and a disabled section leaves composition unchanged.
    """

    project_service_secret_loader(resolved)
    runtime = assemble_knowledge_runtime_settings(resolved)
    api = runtime.api
    auto = runtime.auto_bundle
    try:
        security = load_inbound_security(
            resolved.project_paths,
            inbound_api_key_file=api.inbound_api_key_file,
            tls=api.tls,
            credential_context=resolved,
        )
        service_securities = (
            {
                principal_id: load_inbound_security(
                    resolved.project_paths,
                    inbound_api_key_file=principal.api_key_file,
                    tls=api.tls,
                    credential_context=resolved,
                )
                for principal_id, principal in auto.principals.items()
            }
            if auto.enabled
            else {}
        )
    except ServiceBoundaryError as error:
        raise KnowledgeRuntimeConfigurationError(str(error)) from None
    service_authorizations = _service_authorizations(security, service_securities)
    if authorizer is None and api.gateway_actor_id is not None:
        # The inbound key middleware sets this actor only after a constant-time match.
        authorizer = GatewayKeyActorAuthorizer(api.gateway_actor_id)
    if api.trusted_gateway_required and authorizer is None:
        raise TrustedGatewayIntegrationRequiredError(
            "trusted-gateway mode requires an injected authorizer"
        )
    if authorizer is None and api.development_actor_id is not None:
        authorizer = DevelopmentLoopbackAuthorizer(api.development_actor_id)

    store = KnowledgeStore(
        resolved.project_paths.root,
        runtime.database_path,
        runtime.blob_root,
        runtime.store_limits,
    )
    production_enabled = api.enable_index and api.enable_retrieval and api.enable_bundles
    owned_embeddings: object = None
    declaration: GpuLeaseManager | None = None
    if production_enabled and production_service is None:
        if runtime.managed_embedding is not None:
            # An in-process managed embedding shares its GPU through the host lease.
            managed_embedding_backend_factory = leased_embedding_backend_factory(
                resolved,
                managed_embedding_backend_factory or TransformersQwenEmbeddingBackendFactory(),
            )
            if isinstance(managed_embedding_backend_factory, LeasedBackendFactory):
                declaration = managed_embedding_backend_factory.manager
        embeddings = compose_production_embedding_runtime(
            runtime,
            managed_backend_factory=managed_embedding_backend_factory,
            external_client_factory=external_embedding_client_factory,
            secret_loader=RuntimeServiceSecretLoader(resolved),
        )
        owned_embeddings = embeddings
        concrete = ConcreteKnowledgeProductionService(
            store=store,
            runtime=runtime,
            embeddings=embeddings,
        )
        production_service = concrete
        if auto.enabled and auto_bundle_service is None:
            auto_bundle_service = concrete
    if auto.enabled and (production_service is None or auto_bundle_service is None):
        raise KnowledgeRuntimeConfigurationError(
            "automatic bundles require the production index, retrieval and bundle service"
        )
    if not auto.enabled and auto_bundle_service is not None:
        raise KnowledgeRuntimeConfigurationError(
            "an automatic bundle service was supplied for a disabled route"
        )

    public_runtime = KnowledgePublicRuntimeConfig(
        schemaVersion="curator-runtime-v1",
        apiBasePath="/knowledge-v1",
        gatewayRequired=api.trusted_gateway_required,
        maxPayloadBytes=api.public_max_payload_bytes,
        requestTimeoutMs=api.public_request_timeout_ms,
        pageSize=api.public_page_size,
        retrievalDefaultLimit=api.public_retrieval_default_limit,
        retrievalMaxLimit=api.public_retrieval_max_limit,
        features=RuntimeFeatures(
            assetRegions=api.enable_asset_regions,
            conflicts=api.enable_conflicts,
            index=api.enable_index,
            retrieval=api.enable_retrieval,
            bundles=api.enable_bundles,
            auditHistory=api.enable_audit_history,
        ),
    )
    if (
        public_runtime.features.asset_regions != api.enable_asset_regions
        or public_runtime.features.conflicts != api.enable_conflicts
    ):
        raise ValueError("public curation features must match API capability configuration")
    app = create_knowledge_app(
        store=store,
        import_limits=runtime.import_limits,
        api_settings=api,
        public_runtime=public_runtime,
        record_scan_limit=api.record_scan_limit,
        authorizer=authorizer,
        production_service=production_service,
        # QA round 2: an owned in-process embedding reports a stranded lease or a
        # failed backend close on /health, as ``embed-serve`` does.
        health_reason=lambda: production_embedding_health_reason(owned_embeddings),
        auto_bundle_service=auto_bundle_service,
    )
    curator_app = wrap_inbound_app(app, security, bearer=True, actor_id=api.gateway_actor_id)
    served_app = curator_app
    for principal_id, service_authorization in service_authorizations.items():
        # One identity layer per principal. Each layer checks its own key first, so a
        # key reaches only its principal's allowlisted routes (never the curator key
        # check) and every other request falls through to the next layer unchanged.
        served_app = KnowledgeServiceIdentityMiddleware(
            service_app=wrap_inbound_app(app, security, bearer=False),
            curator_app=served_app,
            expected_authorization=service_authorization,
            principal_id=principal_id,
            scopes=auto.principals[principal_id].scopes,
        )
    return CuratorServiceComposition(
        app=served_app,
        store=store,
        public_runtime=public_runtime,
        api_settings=api,
        security=security,
        declaration=declaration,
    )


def _service_authorizations(
    security: InboundSecurity,
    service_securities: Mapping[str, InboundSecurity],
) -> dict[str, bytes]:
    """Return each principal's header value; every value is distinct from every other.

    A key equal to the curator's or to another principal's would let one caller act as
    that identity, because the first matching identity layer wins; it is refused here
    by value, not only by file name.
    """

    try:
        curator = security.bearer_authorization()
        values = {
            principal_id: service_security.bearer_authorization()
            for principal_id, service_security in service_securities.items()
        }
    except ServiceBoundaryError as error:
        raise KnowledgeRuntimeConfigurationError(str(error)) from None
    result: dict[str, bytes] = {}
    for principal_id, service in values.items():
        if service is None:
            raise KnowledgeRuntimeConfigurationError("automatic bundles require a service key")
        if curator is not None and hmac.compare_digest(service, curator):
            # One shared key would let the service principal act as the curator.
            raise KnowledgeRuntimeConfigurationError(
                "the service principal key must differ from the curator key"
            )
        if any(hmac.compare_digest(service, other) for other in result.values()):
            raise KnowledgeRuntimeConfigurationError("service principals must not share one key")
        result[principal_id] = service
    return result


def serve_curator_service(
    resolved: ResolvedRuntimeSettings,
    *,
    authorizer: TrustedGatewayAuthorizer | None = None,
    run_server: KnowledgeServerRunner = uvicorn.run,
) -> None:
    """Run the configured single-process asynchronous curator service."""

    from image_correction.host_service_set import HostServiceSetError, validate_host_service_set

    knowledge = resolved.settings.knowledge
    if knowledge is not None and knowledge.embedding.gpu_sharing is not None:
        # A curator that owns an in-process managed embedding is not a host-set member.
        try:
            validate_host_service_set(resolved, "embedding")
        except HostServiceSetError as error:
            raise KnowledgeRuntimeConfigurationError(str(error)) from error
    from .resources import initialize_owned_torch_precision, validate_inprocess_embedding_precision

    runtime = assemble_knowledge_runtime_settings(resolved)
    if (
        runtime.managed_embedding is not None
        and runtime.api.enable_index
        and runtime.api.enable_retrieval
        and runtime.api.enable_bundles
    ):
        validate_inprocess_embedding_precision(
            runtime.managed_embedding.allow_tf32, runtime.managed_embedding.worker_count
        )
        initialize_owned_torch_precision(
            (runtime.managed_embedding.allow_tf32,), "knowledge_server"
        )
    composition = compose_curator_service(resolved, authorizer=authorizer)
    api = composition.api_settings
    try:
        run_listener(
            run_server,
            composition.app,
            host=api.bind_host,
            port=api.port,
            workers=api.server_workers,
            backlog=api.server_backlog,
            # Uvicorn 0.52 rejects when protocol bookkeeping is already equal to
            # the limit. Reserve its one bookkeeping slot while the application
            # admission guard remains the authoritative configured capacity.
            limit_concurrency=api.max_concurrent_requests + 1,
            timeout_keep_alive=api.keep_alive_timeout_seconds,
            timeout_graceful_shutdown=api.server_graceful_shutdown_seconds,
            access_log=api.access_log_enabled,
            server_header=api.server_header_enabled,
            reload=False,
            factory=False,
            ws="none",
            # Always proxy_headers=False; proxy TLS mode wraps the app explicitly.
            **composition.security.uvicorn_kwargs(),
        )
    finally:
        if composition.declaration is not None:
            composition.declaration.retract_protocol()


__all__ = [
    "CuratorServiceComposition",
    "DevelopmentLoopbackAuthorizer",
    "KnowledgeServerRunner",
    "TrustedGatewayIntegrationRequiredError",
    "compose_curator_service",
    "serve_curator_service",
]
