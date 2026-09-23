"""Configured runtime composition for the project-local knowledge curator service."""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass
from typing import Protocol

import uvicorn
from fastapi import FastAPI

from image_correction.config import KnowledgeApiSettings, ResolvedRuntimeSettings
from image_correction.knowledge_api import (
    GatewayAuthContext,
    GatewayPrincipal,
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
)
from image_correction.knowledge_runtime import (
    KnowledgeRuntimeConfigurationError,
    assemble_knowledge_runtime_settings,
)
from image_correction.knowledge_store import KnowledgeStore
from image_correction.managed_embeddings import ManagedEmbeddingBackendFactory
from image_correction.secrets import SecretLoader


class KnowledgeServerRunner(Protocol):
    """Injected blocking ASGI runner used by the CLI and isolated unit tests."""

    def __call__(
        self,
        app: FastAPI,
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
    ) -> None: ...


class TrustedGatewayIntegrationRequiredError(KnowledgeRuntimeConfigurationError):
    """Standalone serving cannot manufacture a trusted upstream identity."""


@dataclass(frozen=True, slots=True)
class CuratorServiceComposition:
    """Live application plus its immutable resolved runtime identity."""

    app: FastAPI
    store: KnowledgeStore
    public_runtime: KnowledgePublicRuntimeConfig
    api_settings: KnowledgeApiSettings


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
) -> CuratorServiceComposition:
    """Create the configured store/API and explicitly selected production capabilities."""

    runtime = assemble_knowledge_runtime_settings(resolved)
    api = runtime.api
    if api.trusted_gateway_required and authorizer is None:
        raise TrustedGatewayIntegrationRequiredError(
            "trusted-gateway mode requires an injected authorizer"
        )
    if authorizer is None and api.development_actor_id is not None:
        authorizer = DevelopmentLoopbackAuthorizer(api.development_actor_id)
    if api.enable_asset_regions or api.enable_conflicts:
        raise ValueError("public runtime cannot enable unavailable durable curator features")

    store = KnowledgeStore(
        resolved.project_paths.root,
        runtime.database_path,
        runtime.blob_root,
        runtime.store_limits,
    )
    production_enabled = api.enable_index and api.enable_retrieval and api.enable_bundles
    if production_enabled and production_service is None:
        embeddings = compose_production_embedding_runtime(
            runtime,
            managed_backend_factory=managed_embedding_backend_factory,
            external_client_factory=external_embedding_client_factory,
            secret_loader=SecretLoader(resolved.project_paths),
        )
        production_service = ConcreteKnowledgeProductionService(
            store=store,
            runtime=runtime,
            embeddings=embeddings,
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
    app = create_knowledge_app(
        store=store,
        import_limits=runtime.import_limits,
        api_settings=api,
        public_runtime=public_runtime,
        record_scan_limit=api.record_scan_limit,
        authorizer=authorizer,
        production_service=production_service,
    )
    return CuratorServiceComposition(
        app=app,
        store=store,
        public_runtime=public_runtime,
        api_settings=api,
    )


def serve_curator_service(
    resolved: ResolvedRuntimeSettings,
    *,
    authorizer: TrustedGatewayAuthorizer | None = None,
    run_server: KnowledgeServerRunner = uvicorn.run,
) -> None:
    """Run the configured single-process asynchronous curator service."""

    composition = compose_curator_service(resolved, authorizer=authorizer)
    api = composition.api_settings
    run_server(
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
        proxy_headers=api.proxy_headers_enabled,
        server_header=api.server_header_enabled,
        reload=False,
        factory=False,
        ws="none",
    )


__all__ = [
    "CuratorServiceComposition",
    "DevelopmentLoopbackAuthorizer",
    "KnowledgeServerRunner",
    "TrustedGatewayIntegrationRequiredError",
    "compose_curator_service",
    "serve_curator_service",
]
