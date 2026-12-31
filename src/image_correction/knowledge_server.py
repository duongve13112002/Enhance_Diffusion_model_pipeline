"""Configured runtime composition for the project-local knowledge curator service."""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any, Protocol

from image_correction.concept_model_pool import ConceptModelPool, load_concept_model_pool
from image_correction.concept_pool_binding import PoolBindingRegistry
from image_correction.concept_pool_contracts import configured_pool_version
from image_correction.concept_pool_loaders import (
    BackendFactory,
    PoolModelLender,
    PoolProfiles,
    cuda_allocated_bytes,
    default_factories,
    load_pool_profiles,
    pool_loaders,
)
from image_correction.concept_pool_service import (
    ConceptPoolService,
    PoolDigests,
    pool_profile_digest,
)
from image_correction.concept_retrieval_service import (
    ConceptRetrievalService,
    RuntimeEmbedder,
    ServiceDigests,
    profile_digest,
    stack_settings,
)
from image_correction.config import (
    KnowledgeApiSettings,
    ResolvedRuntimeSettings,
    RuntimeServiceSecretLoader,
    project_service_secret_loader,
)
from image_correction.curator_retrieval import CuratorContext, CuratorContextError
from image_correction.gpu_lease import (
    GpuLeaseManager,
    LeasedBackendFactory,
    leased_embedding_backend_factory,
)
from image_correction.knowledge_api import (
    ConceptPoolPort,
    ConceptRetrievalPort,
    GatewayAuthContext,
    GatewayPrincipal,
    KnowledgeAutoBundleService,
    KnowledgeProductionService,
    KnowledgePublicRuntimeConfig,
    ReaderBudgetTransition,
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
    KnowledgeRuntimeSettings,
    assemble_knowledge_runtime_settings,
)
from image_correction.knowledge_service_identity import KnowledgeServiceIdentityMiddleware
from image_correction.knowledge_store import KnowledgeStore
from image_correction.managed_embeddings import ManagedEmbeddingBackendFactory
from image_correction.paths import managed_environment_paths, scoped_runtime_environment
from image_correction.service_boundary import (
    GatewayKeyActorAuthorizer,
    InboundSecurity,
    ServiceBoundaryError,
    load_inbound_security,
    wrap_inbound_app,
)
from image_correction.service_drain import DrainController, draining_runner
from image_correction.service_signal_front import SignalContext
from image_correction.wait_limits import bounded_int32, bounded_wait

from .owned_service_events import LISTENER_SERVER_WORKERS, run_listener

# Decision 364(3): the curator never loads an embedding model; production binds the external
# embed-serve service through ``knowledge.embedding`` (provider openai_embeddings).
IN_PROCESS_EMBEDDING_REFUSAL = (
    "the knowledge service does not host a managed embedding model; run embed-serve and bind "
    "knowledge.embedding to it as an external openai_embeddings service"
)


@dataclass(frozen=True, slots=True)
class ConceptBackendFactories:
    """The restorer and reranker backend factories of the concept pool (None: Transformers)."""

    restorer: BackendFactory
    reranker: BackendFactory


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
    # The listener's in-process embedding declaration (None for an external binding).
    declaration: GpuLeaseManager | None = None
    # The listener's drain (S2); None only for an in-memory profile without the deadline.
    drain: DrainController | None = None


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
    concept_retrieval_service: ConceptRetrievalPort | None = None,
    concept_backend_factories: ConceptBackendFactories | None = None,
    concept_pool_service: ConceptPoolPort | None = None,
    reader_budget_transition: ReaderBudgetTransition | None = None,
) -> CuratorServiceComposition:
    """Create the configured store/API and explicitly selected production capabilities.

    With ``knowledge.auto_bundle.enabled`` the listener also authenticates the scoped
    ``correction_retrieval`` principal by its own key (R3-A2); the default is the
    concrete production service, and a disabled section leaves composition unchanged.
    With ``knowledge.concept_retrieval`` the default concept service is composed over the
    owned production embedding runtime; ``concept_retrieval_service`` replaces it (tests).
    With ``knowledge.concept_pool`` the concept-pool service is composed the same way (R3-ROUTE-A
    W1) and its binding registry is shared with the production service, which checks every
    request-v3 ``concept_id`` against it; ``concept_pool_service`` replaces the service (tests).
    """

    runtime = assemble_knowledge_runtime_settings(resolved)
    from image_correction.requirement_runtime import (
        configured_store_transfer_policy,
        configured_store_transfer_reader,
    )

    api = runtime.api
    auto = runtime.auto_bundle
    production_enabled = api.enable_index and api.enable_retrieval and api.enable_bundles
    compose_production = production_enabled and production_service is None
    transfer_reader_policy = (
        configured_store_transfer_policy(resolved, index=True) if compose_production else None
    )
    knowledge = resolved.settings.knowledge
    assert knowledge is not None
    transfer_reader_factory = None
    if transfer_reader_policy is not None and knowledge.index.verification_reader_model_id is None:
        transfer_reader_factory = partial(configured_store_transfer_reader, resolved)

    project_service_secret_loader(resolved)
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
    single_actor = (
        None if authorizer is not None else api.gateway_actor_id or api.development_actor_id
    )
    if authorizer is None and api.gateway_actor_id is not None:
        # The inbound key middleware sets this actor only after a constant-time match.
        authorizer = GatewayKeyActorAuthorizer(api.gateway_actor_id)
    if api.trusted_gateway_required and authorizer is None:
        raise TrustedGatewayIntegrationRequiredError(
            "trusted-gateway mode requires an injected authorizer"
        )
    if authorizer is None and api.development_actor_id is not None:
        authorizer = DevelopmentLoopbackAuthorizer(api.development_actor_id)
    curator_context = None
    if api.curator_context is not None:
        if authorizer is None or production_service is not None:
            raise KnowledgeRuntimeConfigurationError(
                "curator context requires an authenticated concrete knowledge service"
            )
        try:
            curator_context = CuratorContext(
                api.curator_context,
                project_root=resolved.project_paths.root,
                single_actor=single_actor,
            )
        except CuratorContextError as error:
            raise KnowledgeRuntimeConfigurationError(str(error)) from None

    store = KnowledgeStore(
        resolved.project_paths.root,
        runtime.database_path,
        runtime.blob_root,
        runtime.store_limits,
    )
    if reader_budget_transition is not None and (
        not production_enabled or production_service is not None
    ):
        raise KnowledgeRuntimeConfigurationError("index_transition_production_required")
    owned_embeddings: object = None
    concrete: ConcreteKnowledgeProductionService | None = None
    declaration: GpuLeaseManager | None = None
    pool_block = runtime.concept_pool
    pool_bindings = (
        None
        if pool_block is None
        else PoolBindingRegistry(
            max_entries=pool_block.binding_max_entries, ttl_seconds=pool_block.binding_ttl_seconds
        )
    )
    if compose_production:
        if runtime.managed_embedding is not None:
            if managed_embedding_backend_factory is None:
                raise KnowledgeRuntimeConfigurationError(IN_PROCESS_EMBEDDING_REFUSAL)
            # A test-injected in-process managed embedding still shares its GPU by lease.
            managed_embedding_backend_factory = leased_embedding_backend_factory(
                resolved, managed_embedding_backend_factory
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
            curator_context=curator_context,
            pool_bindings=pool_bindings,
            transfer_reader_policy=transfer_reader_policy,
            transfer_reader_factory=transfer_reader_factory,
            reader_budget_transition=reader_budget_transition,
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
    if runtime.concept_retrieval is None and concept_retrieval_service is not None:
        raise KnowledgeRuntimeConfigurationError(
            "a concept retrieval service was supplied for a disabled route"
        )
    shared_models: ComposedModelPool | None = None
    if runtime.concept_retrieval is not None and concept_retrieval_service is None:
        if concrete is None or owned_embeddings is None:
            raise KnowledgeRuntimeConfigurationError(
                "concept retrieval requires the owned production embedding runtime"
            )
        # A restoring pool route shares the retrieval route's model pool: one process owns one
        # pool and one GPU lease.
        shared_models = (
            compose_model_pool(
                resolved,
                runtime.concept_retrieval.model_pool_profile,
                documents_per_call=runtime.concept_retrieval.pool.documents,
                max_prompt_characters=runtime.concept_retrieval.max_prompt_characters,
                factories=concept_backend_factories,
            )
            if pool_block is not None and pool_block.restoration
            else None
        )
        concept_retrieval_service = compose_concept_retrieval_service(
            resolved,
            runtime,
            concrete,
            owned_embeddings,
            concept_backend_factories,
            shared_models,
        )
    if pool_block is None and concept_pool_service is not None:
        raise KnowledgeRuntimeConfigurationError(
            "a concept pool service was supplied for a disabled route"
        )
    # Only a pool service composed here is primed. An injected one belongs to its caller, so a set
    # priming value does nothing for it: its restorer loads on first use, and a load that fails
    # there fails that request closed instead of the start.
    startup_priming: Callable[[], Awaitable[None]] | None = None
    if pool_block is not None and concept_pool_service is None:
        if concrete is None or owned_embeddings is None or pool_bindings is None:
            raise KnowledgeRuntimeConfigurationError(
                "the concept pool requires the owned production embedding runtime"
            )
        composed_pool_service = compose_concept_pool_service(
            resolved,
            runtime,
            concrete,
            owned_embeddings,
            pool_bindings,
            concept_backend_factories,
            shared_models,
        )
        concept_pool_service = composed_pool_service
        if pool_block.restorer_priming_timeout_seconds is not None:
            startup_priming = composed_pool_service.prime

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
    signals = SignalContext.from_runtime(resolved.settings)
    app = create_knowledge_app(
        store=store,
        import_limits=runtime.import_limits,
        api_settings=api,
        public_runtime=public_runtime,
        record_scan_limit=api.record_scan_limit,
        authorizer=authorizer,
        production_service=production_service,
        lease_declaration=declaration,
        # QA round 2: an owned in-process embedding reports a stranded lease or a
        # failed backend close on /health, as ``embed-serve`` does.
        health_reason=lambda: production_embedding_health_reason(owned_embeddings),
        catalogue_health=None if concrete is None else concrete.catalogue_coverage,
        index_maintenance=None if concrete is None else concrete.index_maintenance,
        auto_bundle_service=auto_bundle_service,
        concept_retrieval_service=concept_retrieval_service,
        concept_pool_service=concept_pool_service,
        startup_priming=startup_priming,
        signals=signals,
    )
    curator_app = wrap_inbound_app(
        app,
        security,
        bearer=True,
        actor_id=api.gateway_actor_id,
        public_paths=signals.policy.public_paths,
    )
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
        drain=signals.drain,
    )


@dataclass(frozen=True)
class ComposedModelPool:
    """One on-demand model pool (restorer and reranker) and what identifies it."""

    profiles: PoolProfiles
    lender: PoolModelLender
    pool_profile_sha256: str
    restorer_identity_sha256: str


def compose_model_pool(
    resolved: ResolvedRuntimeSettings,
    profile: str,
    *,
    documents_per_call: int,
    max_prompt_characters: int,
    factories: ConceptBackendFactories | None,
) -> ComposedModelPool:
    """The pool of ``profile`` with its lender; nothing loads until a member is first used.

    One process owns one pool and one GPU lease, so the concept-retrieval and concept-pool routes
    share the pool this builds (config refuses two different pool profiles).
    """

    root = resolved.project_paths.root
    pool_settings, pool_path = load_concept_model_pool(root, Path(profile))
    profiles = load_pool_profiles(
        root,
        pool_settings,
        documents_per_call=documents_per_call,
        max_prompt_characters=max_prompt_characters,
    )
    if factories is None:
        restorer_factory, reranker_factory = default_factories(root, root)
        # Real Transformers members: the pool proves the allocator is back to zero once the
        # last one closes. Injected test factories load nothing, so there is nothing to probe.
        allocator_probe = cuda_allocated_bytes
    else:
        restorer_factory, reranker_factory = factories.restorer, factories.reranker
        allocator_probe = None

    def initialize_precision(allow_tf32: bool) -> None:
        from image_correction.resources import initialize_owned_torch_precision

        initialize_owned_torch_precision((allow_tf32,), "knowledge_server")

    loaders = pool_loaders(
        profiles,
        restorer_factory=restorer_factory,
        reranker_factory=reranker_factory,
        initialize_precision=initialize_precision,
    )
    pool = ConceptModelPool(
        pool_settings,
        resolved.project_paths,
        loaders,
        code_root=root,
        allocator_probe=allocator_probe,
    )
    restorer = profiles.restorer
    restorer_identity = hashlib.sha256(
        json.dumps(
            {
                "identity": restorer.identity.model_dump(mode="json"),
                "manifest": restorer.manifest_sha256,
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()
    return ComposedModelPool(
        profiles=profiles,
        lender=PoolModelLender(pool),
        pool_profile_sha256=hashlib.sha256(pool_path.read_bytes()).hexdigest(),
        restorer_identity_sha256=restorer_identity,
    )


def _runtime_embedder(runtime: KnowledgeRuntimeSettings, embeddings: object) -> RuntimeEmbedder:
    """The query and document embedder over the owned production embedding runtime."""

    managed = runtime.managed_embedding
    external = runtime.external_embedding
    if managed is not None:
        family = managed.family
        max_batch, max_characters = managed.max_batch_inputs, managed.max_total_characters
    elif external is not None:
        family = external.family
        max_batch, max_characters = external.config.max_batch_size, external.max_total_characters
    else:
        raise KnowledgeRuntimeConfigurationError("concept routes need an embedding provider")
    return RuntimeEmbedder(
        embeddings,
        family=family,
        model=runtime.retrieval.embedding_model,
        dimensions=runtime.retrieval.dimensions,
        max_batch_inputs=max_batch,
        max_total_characters=max_characters,
    )


def compose_concept_retrieval_service(
    resolved: ResolvedRuntimeSettings,
    runtime: KnowledgeRuntimeSettings,
    production: ConcreteKnowledgeProductionService,
    embeddings: object,
    factories: ConceptBackendFactories | None,
    models: ComposedModelPool | None = None,
) -> ConceptRetrievalService:
    """The concept service over the production embedding runtime and an on-demand pool.

    Nothing loads here: the pool loads the reranker and the restorer on first use under the
    host GPU lease, and the embedding runtime is the external ``embed-serve`` client. ``models``
    is the pool the concept-pool route shares (built from this block's pool profile).
    """

    settings = runtime.concept_retrieval
    directory = runtime.concept_catalogue_directory
    if settings is None or directory is None:
        raise KnowledgeRuntimeConfigurationError("concept retrieval is not configured")
    composed = models or compose_model_pool(
        resolved,
        settings.model_pool_profile,
        documents_per_call=settings.pool.documents,
        max_prompt_characters=settings.max_prompt_characters,
        factories=factories,
    )
    reranker = composed.profiles.reranker.service
    restorer = composed.profiles.restorer
    digests = ServiceDigests(
        reranker_identity_sha256=reranker.identity.digest(),
        restorer_identity_sha256=composed.restorer_identity_sha256,
        profile_sha256=profile_digest(
            settings,
            composed.pool_profile_sha256,
            reranker.identity.digest(),
            composed.restorer_identity_sha256,
        ),
    )
    return ConceptRetrievalService(
        settings=settings,
        retrieval=runtime.retrieval,
        catalogue_directory=directory,
        catalogue_key=production.catalogue_key,
        load_catalogue=production.load_concept_catalogue,
        embedder=_runtime_embedder(runtime, embeddings),
        models=composed.lender,
        digests=digests,
        stack=stack_settings(
            settings,
            reranker_timeout_seconds=reranker.request_timeout_seconds,
            restorer_timeout_seconds=restorer.request_timeout_seconds,
        ),
        max_document_characters=reranker.max_document_characters,
    )


def compose_concept_pool_service(
    resolved: ResolvedRuntimeSettings,
    runtime: KnowledgeRuntimeSettings,
    production: ConcreteKnowledgeProductionService,
    embeddings: object,
    bindings: PoolBindingRegistry,
    factories: ConceptBackendFactories | None,
    models: ComposedModelPool | None = None,
) -> ConceptPoolService:
    """The concept-pool service over the production embedding runtime (R3-ROUTE-A W1).

    Nothing loads here (``ConceptPoolService.prime`` runs at start-up only when the profile sets
    its deadline). With ``restoration`` on, the restorer is a member of the on-demand model pool:
    ``models`` is the pool the concept-retrieval route already owns (it closes it), else the pool
    service builds and owns its own. The service writes no file and holds no cloud credential.
    """

    settings = runtime.concept_pool
    if settings is None:
        raise KnowledgeRuntimeConfigurationError("the concept pool is not configured")
    composed: ComposedModelPool | None = None
    if settings.restoration:
        if settings.model_pool_profile is None:
            raise KnowledgeRuntimeConfigurationError("a restoring concept pool needs a model pool")
        composed = models or compose_model_pool(
            resolved,
            settings.model_pool_profile,
            documents_per_call=1,
            max_prompt_characters=settings.max_prompt_characters,
            factories=factories,
        )
    restorer_identity = None if composed is None else composed.restorer_identity_sha256
    extra = (
        ()
        if composed is None
        else (composed.pool_profile_sha256, composed.restorer_identity_sha256)
    )
    return ConceptPoolService(
        settings=settings,
        contract_version=configured_pool_version(
            has_reference_selection=runtime.reference_selection is not None
        ),
        catalogue_key=production.catalogue_key,
        load_catalogue=production.load_concept_catalogue,
        embedder=_runtime_embedder(runtime, embeddings),
        models=None if composed is None else composed.lender,
        digests=PoolDigests(
            restorer_identity_sha256=restorer_identity,
            profile_sha256=pool_profile_digest(settings, *extra),
        ),
        bindings=bindings,
        restorer_timeout_seconds=(
            None if composed is None else composed.profiles.restorer.request_timeout_seconds
        ),
        close_models=composed is not None and models is None,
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
    run_server: KnowledgeServerRunner | None = None,
    managed_embedding_backend_factory: ManagedEmbeddingBackendFactory | None = None,
    reader_budget_transition: ReaderBudgetTransition | None = None,
) -> None:
    """Run the configured single-process asynchronous curator service.

    ``run_server`` is a test seam; the default is the draining listener (S2).
    """

    # Decision 364(3) keeps production embeddings external. A test factory can inject
    # an in-process embedding. Optional concept routes own a separate model pool.
    runtime = assemble_knowledge_runtime_settings(resolved)
    if (
        runtime.managed_embedding is not None
        and managed_embedding_backend_factory is None
        and runtime.api.enable_index
        and runtime.api.enable_retrieval
        and runtime.api.enable_bundles
    ):
        raise KnowledgeRuntimeConfigurationError(IN_PROCESS_EMBEDDING_REFUSAL)
    cache = resolved.managed_paths.get("cache_root")
    temp = resolved.managed_paths.get("temp_root")
    if cache is None or temp is None:
        raise KnowledgeRuntimeConfigurationError("managed cache or temporary path is unavailable")
    environment = managed_environment_paths(resolved.project_paths.root, cache, temp, "knowledge")
    with scoped_runtime_environment(environment):
        _serve_curator_service(
            resolved,
            authorizer=authorizer,
            run_server=run_server,
            managed_embedding_backend_factory=managed_embedding_backend_factory,
            reader_budget_transition=reader_budget_transition,
        )


def _serve_curator_service(
    resolved: ResolvedRuntimeSettings,
    *,
    authorizer: TrustedGatewayAuthorizer | None,
    run_server: KnowledgeServerRunner | None,
    managed_embedding_backend_factory: ManagedEmbeddingBackendFactory | None,
    reader_budget_transition: ReaderBudgetTransition | None,
) -> None:
    composition = compose_curator_service(
        resolved,
        authorizer=authorizer,
        managed_embedding_backend_factory=managed_embedding_backend_factory,
        reader_budget_transition=reader_budget_transition,
    )
    api = composition.api_settings
    try:
        run_listener(
            draining_runner(composition.drain) if run_server is None else run_server,
            composition.app,
            host=api.bind_host,
            port=api.port,
            workers=LISTENER_SERVER_WORKERS,
            backlog=bounded_int32(api.server_backlog),
            # No uvicorn ``limit_concurrency``: it counts every open connection, signal polls
            # included, and answers a plain-text 503. The in-app admission guard is the cap.
            timeout_keep_alive=int(bounded_wait(api.keep_alive_timeout_seconds)),
            timeout_graceful_shutdown=int(bounded_wait(api.server_graceful_shutdown_seconds)),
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
    "ComposedModelPool",
    "ConceptBackendFactories",
    "CuratorServiceComposition",
    "DevelopmentLoopbackAuthorizer",
    "KnowledgeServerRunner",
    "TrustedGatewayIntegrationRequiredError",
    "compose_concept_pool_service",
    "compose_concept_retrieval_service",
    "compose_curator_service",
    "compose_model_pool",
    "serve_curator_service",
]
