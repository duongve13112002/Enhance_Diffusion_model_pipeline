"""Configuration-to-runtime assembly for the knowledge and retrieval services."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

from image_correction.config import (
    KnowledgeApiSettings,
    KnowledgeAutoBundleSettings,
    ManagedEmbeddingApiSettings,
    ResolvedRuntimeSettings,
    outbound_ca_forbidden_secret_root,
)
from image_correction.knowledge_import import KnowledgeImportLimits
from image_correction.knowledge_store import KnowledgeStoreLimits
from image_correction.managed_embeddings import ManagedEmbeddingSettings
from image_correction.openai_embeddings import EmbeddingProbeEvidence, OpenAIEmbeddingConfig
from image_correction.outbound_tls import OutboundTlsError, resolve_ca_bundle
from image_correction.reference_bundles import ReferenceBundleSettings
from image_correction.reference_retrieval import HybridRetrievalSettings
from image_correction.safe_artifact_io import (
    ProjectArtifactSizeError,
    read_bounded_project_file,
)

MAX_EMBEDDING_EVIDENCE_BYTES = 1_048_576


class KnowledgeRuntimeConfigurationError(ValueError):
    """A validated profile cannot be assembled without changing its meaning."""


@dataclass(frozen=True, slots=True)
class ExternalEmbeddingRuntime:
    config: OpenAIEmbeddingConfig
    project_root: Path
    instruction: str
    credential_configured_path: str
    capability_evidence_path: Path
    capability_evidence_sha256: str
    backend_revision: str
    close_timeout_seconds: float
    max_queue_requests: int
    max_total_characters: int


@dataclass(frozen=True, slots=True)
class KnowledgeRuntimeSettings:
    database_path: Path
    blob_root: Path
    import_limits: KnowledgeImportLimits
    store_limits: KnowledgeStoreLimits
    managed_embedding: ManagedEmbeddingSettings | None
    managed_embedding_api: ManagedEmbeddingApiSettings
    external_embedding: ExternalEmbeddingRuntime | None
    build_timeout_seconds: float
    retrieval: HybridRetrievalSettings
    bundle: ReferenceBundleSettings
    api: KnowledgeApiSettings
    # R3-A2: the validated automatic-bundle section, consumed as one unit.
    auto_bundle: KnowledgeAutoBundleSettings


def assemble_knowledge_runtime_settings(
    resolved: ResolvedRuntimeSettings,
) -> KnowledgeRuntimeSettings:
    """Consume every knowledge operational setting without starting services."""

    knowledge = resolved.settings.knowledge
    if knowledge is None or not knowledge.enabled:
        raise KnowledgeRuntimeConfigurationError("knowledge service is not enabled")
    components = resolved.component_paths
    required_paths = ("knowledge_database", "knowledge_blob_root", "knowledge_index")
    if any(name not in components for name in required_paths):
        raise KnowledgeRuntimeConfigurationError("resolved knowledge paths are incomplete")

    import_limits = KnowledgeImportLimits.model_validate(
        knowledge.import_limits.model_dump(mode="python")
    )
    store_limits = KnowledgeStoreLimits(
        busy_timeout_ms=knowledge.store.busy_timeout_ms,
        max_records_per_transaction=knowledge.store.max_records_per_transaction,
        max_read_records=knowledge.store.max_read_records,
        max_read_connections=knowledge.store.max_read_connections,
        max_write_connections=knowledge.store.max_write_connections,
        failed_import_blob_policy=knowledge.store.failed_import_blob_policy,
    )
    embedding = knowledge.embedding
    managed: ManagedEmbeddingSettings | None = None
    external: ExternalEmbeddingRuntime | None = None
    retrieval_revision: str
    if embedding.provider == "managed_local":
        device_ids = embedding.device_ids
        if device_ids is None:
            raise KnowledgeRuntimeConfigurationError("managed embedding devices are unavailable")
        managed = ManagedEmbeddingSettings(
            provider="managed_local",
            model="Qwen/Qwen3-Embedding-0.6B",
            revision="97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3",
            project_root=resolved.project_paths.root,
            snapshot_path=components["knowledge_embedding_snapshot"],
            allow_download=False,
            dimensions=embedding.dimensions,
            instruction=embedding.instruction,
            device_ids=device_ids,
            dtype=_required(embedding.dtype, "managed embedding dtype"),
            attention_implementation=_required(
                embedding.attention_implementation,
                "managed embedding attention implementation",
            ),
            max_length_tokens=_required(
                embedding.max_length_tokens,
                "managed embedding token limit",
            ),
            worker_count=_required(embedding.worker_count, "managed embedding workers"),
            max_batch_inputs=embedding.max_batch_inputs,
            max_concurrent_requests=embedding.max_concurrent_requests,
            max_queue_requests=embedding.max_queue_requests,
            max_input_characters=embedding.max_input_characters,
            max_total_characters=embedding.max_total_characters,
            request_timeout_seconds=embedding.request_timeout_seconds,
            close_timeout_seconds=embedding.close_timeout_seconds,
            backend_close_timeout_seconds=_required(
                embedding.backend_close_timeout_seconds,
                "managed embedding backend close timeout",
            ),
            batch_window_seconds=_required(
                embedding.batch_window_seconds,
                "managed embedding batch window",
            ),
            idle_timeout_seconds=_required(
                embedding.idle_timeout_seconds,
                "managed embedding idle timeout",
            ),
            max_ram_bytes=_required(embedding.max_ram_bytes, "managed embedding RAM budget"),
            idle_ram_tolerance_bytes=_required(
                embedding.idle_ram_tolerance_bytes,
                "managed embedding idle RAM tolerance",
            ),
            max_vram_bytes_per_worker=_required(
                embedding.max_vram_bytes_per_worker,
                "managed embedding VRAM budget",
            ),
            resource_probe_timeout_seconds=_required(
                embedding.resource_probe_timeout_seconds,
                "managed embedding resource probe timeout",
            ),
            cache_path=components["knowledge_embedding_cache"],
            temp_path=components["knowledge_embedding_temp"],
            unload_when_idle=True,
        )
        retrieval_revision = managed.revision
    else:
        credential_path = resolved.credential_paths.get("knowledge_embedding_service")
        evidence_path = components.get("knowledge_embedding_capability_evidence")
        if credential_path is None or evidence_path is None:
            raise KnowledgeRuntimeConfigurationError(
                "external embedding credential or capability evidence path is unavailable"
            )
        external = ExternalEmbeddingRuntime(
            config=OpenAIEmbeddingConfig(
                protocol="openai_embeddings",
                protocol_revision=_required(
                    embedding.protocol_revision,
                    "external embedding protocol revision",
                ),
                endpoint_route=_required(
                    embedding.endpoint_route,
                    "external embedding endpoint route",
                ),
                base_url=_required(embedding.base_url, "external embedding base URL"),
                model=embedding.model,
                dimensions=embedding.dimensions,
                encoding_format=_required(
                    embedding.encoding_format,
                    "external embedding encoding format",
                ),
                max_batch_size=embedding.max_batch_inputs,
                max_concurrent_requests=embedding.max_concurrent_requests,
                request_timeout_seconds=embedding.request_timeout_seconds,
                max_input_characters=embedding.max_input_characters,
                max_response_bytes=_required(
                    embedding.max_response_bytes,
                    "external embedding response limit",
                ),
                transport_retries=_required(
                    embedding.transport_retries,
                    "external embedding retry policy",
                ),
                backend_extension_policy=_required(
                    embedding.backend_extension_policy,
                    "external embedding extension policy",
                ),
                tls_ca_bundle=_external_ca_bundle(resolved, embedding.tls_ca_bundle_file),
            ),
            project_root=resolved.project_paths.root,
            instruction=embedding.instruction,
            credential_configured_path=_required(
                embedding.service_api_key_file,
                "external embedding credential configuration",
            ),
            capability_evidence_path=evidence_path,
            capability_evidence_sha256=_required(
                embedding.capability_evidence_sha256,
                "external embedding evidence digest",
            ),
            backend_revision=_required(
                embedding.backend_revision,
                "external embedding backend revision",
            ),
            close_timeout_seconds=embedding.close_timeout_seconds,
            max_queue_requests=embedding.max_queue_requests,
            max_total_characters=embedding.max_total_characters,
        )
        retrieval_revision = external.backend_revision

    retrieval = HybridRetrievalSettings(
        project_root=resolved.project_paths.root,
        snapshot_path=components["knowledge_index"],
        embedding_model=embedding.model,
        embedding_revision=retrieval_revision,
        dimensions=embedding.dimensions,
        lexical_backend=knowledge.index.lexical_backend,
        dense_backend=knowledge.index.dense_backend,
        fusion_algorithm=knowledge.index.fusion_algorithm,
        lexical_weight=knowledge.index.lexical_weight,
        dense_weight=knowledge.index.dense_weight,
        candidate_limit=knowledge.index.candidate_limit,
        per_requirement_limit=knowledge.index.per_requirement_limit,
        max_query_characters=knowledge.index.max_query_characters,
        sqlite_timeout_seconds=knowledge.index.sqlite_timeout_seconds,
    )
    bundle = ReferenceBundleSettings.model_validate(knowledge.bundle.model_dump(mode="python"))
    return KnowledgeRuntimeSettings(
        database_path=components["knowledge_database"],
        blob_root=components["knowledge_blob_root"],
        import_limits=import_limits,
        store_limits=store_limits,
        managed_embedding=managed,
        managed_embedding_api=knowledge.embedding_service,
        external_embedding=external,
        build_timeout_seconds=knowledge.index.build_timeout_seconds,
        retrieval=retrieval,
        bundle=bundle,
        api=knowledge.api,
        auto_bundle=knowledge.auto_bundle,
    )


def load_external_embedding_capability_evidence(
    runtime: ExternalEmbeddingRuntime,
) -> EmbeddingProbeEvidence:
    """Load one bounded hash-bound probe without exposing its credential."""

    try:
        encoded = read_bounded_project_file(
            runtime.capability_evidence_path,
            max_bytes=MAX_EMBEDDING_EVIDENCE_BYTES,
            project_root=runtime.project_root,
        )
    except ProjectArtifactSizeError as error:
        raise KnowledgeRuntimeConfigurationError(
            "external embedding capability evidence exceeds its size limit"
        ) from error
    except (OSError, ValueError) as error:
        raise KnowledgeRuntimeConfigurationError(
            "external embedding capability evidence could not be read safely"
        ) from error
    if hashlib.sha256(encoded).hexdigest() != runtime.capability_evidence_sha256:
        raise KnowledgeRuntimeConfigurationError(
            "external embedding capability evidence hash does not match configuration"
        )
    try:
        evidence = EmbeddingProbeEvidence.model_validate_json(encoded)
    except ValueError as error:
        raise KnowledgeRuntimeConfigurationError(
            "external embedding capability evidence is invalid"
        ) from error
    config = runtime.config
    if (
        evidence.protocol != config.protocol
        or evidence.protocol_revision != config.protocol_revision
        or evidence.endpoint_route != config.endpoint_route
        or evidence.base_url != config.base_url
        or evidence.model != config.model
        or evidence.backend_revision != runtime.backend_revision
        or evidence.dimensions != config.dimensions
        or evidence.encoding_format != config.encoding_format
    ):
        raise KnowledgeRuntimeConfigurationError(
            "external embedding capability evidence does not match configuration"
        )
    return evidence


def _required[T](value: T | None, label: str) -> T:
    if value is None:
        raise KnowledgeRuntimeConfigurationError(f"{label} is unavailable")
    return value


def _external_ca_bundle(resolved: ResolvedRuntimeSettings, configured: str | None) -> Path | None:
    """Resolve the external embedding CA bundle with a redacted configuration error."""

    if configured is None:
        return None
    try:
        return resolve_ca_bundle(
            resolved.project_paths,
            configured,
            forbidden_secret_root=outbound_ca_forbidden_secret_root(resolved),
        )
    except OutboundTlsError as error:
        raise KnowledgeRuntimeConfigurationError(str(error)) from None


__all__ = [
    "ExternalEmbeddingRuntime",
    "KnowledgeRuntimeConfigurationError",
    "KnowledgeRuntimeSettings",
    "assemble_knowledge_runtime_settings",
    "load_external_embedding_capability_evidence",
]
